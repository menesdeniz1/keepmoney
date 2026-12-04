"""Sistem uçları: sağlık, ölçümler, scraper durumu."""
from __future__ import annotations

import secrets

from fastapi import APIRouter, HTTPException, Request, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict

from ... import semalar
from ...ayarlar import ayarlar
from ...eposta import gonderim_yapilandirildi
from ...models import DomainHealth
from ...servisler import ozet as ozet_svc
from ...servisler import urun as urun_svc
from ..deps import DB, Kullanici

router = APIRouter(tags=["sistem"])


class DomainSagligi(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    domain: str
    basarili: int
    basarisiz: int
    son_durum: str | None = None
    son_kontrol: str | None = None
    basari_orani: float = 0.0


@router.get("/saglik")
def saglik(db: DB, yanit: Response):
    """Yük dengeleyici/konteyner sağlık kontrolü.

    Veritabanına GERÇEKTEN dokunur: yalnızca 'ayakta' dönen bir uç, DB
    düşmüşken de sağlıklı görünür ve trafiği ölü instance'a yollar.

    DB ERİŞİLEMEZKEN 503 DÖNER — 200 DEĞİL. Gövdede "erisilemiyor" yazmak
    YETMİYORDU: ÖLÇÜLDÜ, veritabanı düşükken uç gövdesinde durumu doğru
    bildiriyor ama HTTP 200 dönüyordu. Bu ucu okuyan hiçbir otomatik
    tüketici gövdeye bakmaz:
      • Dockerfile'daki `curl -fsS` yalnızca HTTP durumuna bakar → sağlıklı,
      • yük dengeleyici / k8s probe → sağlıklı,
      • yani hiçbir şeye hizmet veremeyen bir instance'a trafik akmaya
        devam ederdi.
    Tam olarak bu ucun önlemek için var olduğu durum.

    Gövde KORUNUYOR: 503'ün sebebini söyleyen tek şey o.
    """
    from sqlalchemy import text

    try:
        db.execute(text("SELECT 1"))
        vt = "ayakta"
    except Exception:
        vt = "erisilemiyor"
        yanit.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"durum": "ayakta" if vt == "ayakta" else "bozuk",
            "veritabani": vt, "ortam": ayarlar().ortam}


@router.get("/metrics", include_in_schema=False)
def metrics(istek: Request) -> Response:
    """Prometheus çekme ucu — üretimde token ister.

    ESKİDEN KİMLİKSİZ AÇIKTI (ölçüldü: token'sız istek 200 döndü) ve
    `compose.yaml` konteynerin 8000'ini doğrudan yayınlıyor. Dışarı sızan
    şey parola değil ama az da değil: hangi uçlar var, hangi hızda
    çağrılıyor, hata oranı ne, hangi mağazalardan fiyat okunabiliyor,
    kaç uyarı üretiliyor. Bu, saldırganın keşif işini bizim yapmamızdır.

    ÜÇ DURUM:
      • token tanımlı  → `Authorization: Bearer <token>` zorunlu,
      • token yok + üretim → uç KAPALI (404),
      • token yok + geliştirme → açık (yerelde pano kurmak kolay kalsın).

    401 DEĞİL 404: yanlış/eksik token'da ucun VAR OLDUĞUNU bile söylemeye
    gerek yok. Uygulamanın başka yerlerinde de aynı tercih var (bkz.
    `rotalar/disa_aktar.py` — başkasının izlemesinde 403 değil 404).

    `compare_digest`: token karşılaştırması sabit zamanlı olmalı, yoksa
    yanıt süresinden karakter karakter tahmin edilebilir. İki taraf BAYTA
    çevrilerek karşılaştırılır: `compare_digest(str, str)` ASCII dışı
    karakterde TypeError fırlatır — başlıkta `é` gelince 500 dönüyordu.
    """
    a = ayarlar()
    if a.metrik_tokeni:
        gelen = istek.headers.get("authorization", "").encode()
        beklenen = f"Bearer {a.metrik_tokeni}".encode()
        if not secrets.compare_digest(gelen, beklenen):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")
    elif a.uretim_mi:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Bulunamadı")

    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class SistemYapilandirmasi(BaseModel):
    """Kimliksiz okunabilen kurulum bilgisi — YALNIZCA boolean'lar.

    Alan eklerken ölçüt: kullanıcıya özgü olmamalı ve bir saldırgana
    keşif bilgisi vermemeli. SMTP sunucu adı/kullanıcısı burada YOK;
    "gönderim var mı" dışında bir şey söylemek gerekmiyor.
    """

    eposta_gonderimi: bool


@router.get("/api/sistem/yapilandirma", response_model=SistemYapilandirmasi)
def yapilandirma():
    """Bu kurulumda e-posta gönderimi yapılandırılmış mı?

    KİMLİK İSTEMEZ: en çok ihtiyaç duyulan yer "parolamı unuttum" ekranı ve
    orada oturum yok. SMTP'siz kurulumda sıfırlama/doğrulama bağlantıları
    e-postayla gitmez (bkz. `eposta.GunlukPostaci`); arayüz bunu bilmeden
    "gönderildi" diyor, kendi sunucusunu kuran kişi e-postayı boşuna
    bekliyordu.

    Hesap sayımı sızmaz: yanıt kuruluma ait, hangi adresin kayıtlı olduğuyla
    ilgisi yok; sıfırlama ucunun tekdüze yanıtı da değişmedi.
    """
    return SistemYapilandirmasi(eposta_gonderimi=gonderim_yapilandirildi())


@router.get("/api/sistem/domainler", response_model=list[DomainSagligi])
def domain_sagligi(k: Kullanici, db: DB):
    """Hangi mağazadan fiyat okunabiliyor?

    Kullanıcıya da açık: "neden bu ürünün fiyatı güncellenmiyor" sorusunun
    cevabı çoğu zaman burada. Şeffaflık destek yükünü azaltır.
    """
    _ = k
    kayitlar = db.query(DomainHealth).order_by(DomainHealth.domain).all()
    out = []
    for d in kayitlar:
        toplam = (d.basarili or 0) + (d.basarisiz or 0)
        out.append(DomainSagligi(
            domain=d.domain,
            basarili=d.basarili or 0,
            basarisiz=d.basarisiz or 0,
            son_durum=d.son_durum,
            son_kontrol=d.son_kontrol.isoformat() if d.son_kontrol else None,
            basari_orani=round((d.basarili or 0) / toplam * 100, 1) if toplam else 0.0,
        ))
    return out


@router.get("/api/sistem/ozet", response_model=semalar.SistemOzeti)
def ozet(k: Kullanici, db: DB):
    """Tarama kapsamı — kullanıcının "sistem çalışıyor mu" sorusuna cevap —
    ve hesap özeti (T1: panel kutusu; CLI `durum` ve bot `/durum` ile aynı
    servis)."""
    return {
        # B1 — tazelik: kural serviste (CLI `durum` de aynı fonksiyonu kullanır).
        **urun_svc.tazelik_ozeti(db, k),
        "toplam_urun": ozet_svc.urun_sayisi(db),
        # Zamanlayıcının `bayat_urun` ölçümüyle AYNI fonksiyon: son 24 saatte
        # BAŞARILI okuması olmayan, en az bir aktif izlemesi olan ürün.
        "bayat_urun": urun_svc.bayat_urun_sayisi(db),
        "hesap": ozet_svc.hesap_ozeti(db, k),
        "fiyat_eski_gun": urun_svc.FIYAT_ESKI_GUN,
        # EN SONDA: okunamazsa None döner, uç düşmez (bkz. servis).
        "tarayici_calisiyor": ozet_svc.tarayici_calisiyor_mu(db),
    }
