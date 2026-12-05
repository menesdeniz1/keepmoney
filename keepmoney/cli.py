"""Komut satırı arayüzü — web arayüzünü ya da Telegram'ı açmadan, terminalden.

    python -m keepmoney.cli liste
    python -m keepmoney.cli detay 3 --json
    python -m keepmoney.cli ekle https://magaza.com/urun --hedef 45000
    python -m keepmoney.cli tara --izleme 3
    python -m keepmoney.cli tara --set 2
    python -m keepmoney.cli tara --gunluk --sure 20
    python -m keepmoney.cli duraklat 3 4
    python -m keepmoney.cli surdur 3
    python -m keepmoney.cli aldim 3 42.500
    python -m keepmoney.cli vazgec 3
    python -m keepmoney.cli ek-maliyet 3 500

Her komut `--json` ile TEK bir JSON belgesi basar (kodlama asistanı ya da
betik okusun diye); `--json` yoksa okunaklı Türkçe düz metin.

İŞ KURALI BURADA YOK (MİMARİ K13): web ve bot ile AYNI `servisler/*`
fonksiyonları çağrılır — kota, SSRF kapısı, kanonik URL, sahiplik süzgeci
oralarda. Yanıtlar API'nin Pydantic şemalarıyla (`semalar.py`) biçimlenir;
CLI'nin JSON'u API'nin JSON'uyla aynı alanları taşır.

YEREL YÖNETİCİ ARACIDIR — PAROLA SORMAZ. Veritabanına doğrudan erişimi olan
biri zaten her satırı okuyup yazabilir; CLI ona yeni bir yetki vermez.
Kullanıcı seçimi: `--eposta ADRES`, yoksa `KEEPMONEY_CLI_EPOSTA`, o da yoksa
veritabanında TEK kullanıcı varsa o. Birden çok kullanıcı varsa açık hata —
e-posta listesi BASILMAZ (kişisel veri).

Çıkış kodları: 0 başarı · 1 iş kuralı/doğrulama hatası · 2 kullanım hatası
(eksik/yanlış argüman; eksi ya da sıfır tutar ve aralık dışı kimlik de buraya
girer). `--json` verildiyse hata da `{"hata": "..."}` olarak stdout'a gider.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import dataclasses
import json
import os
import re
import sys
import typing
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from time import monotonic

import pydantic
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import ObjectDeletedError

from . import semalar
from .fiyat import ek_dahil_metni, eksi_tutar_mi, parse_tl, tl
from .models import Product, User, Watch
from .servisler import iletim as iletim_svc
from .servisler import izleme as izleme_svc
from .servisler import kullanici as kullanici_svc
from .servisler import ozet as ozet_svc
from .servisler import saglik as saglik_svc
from .servisler import setler as set_svc
from .servisler import tarama as tarama_svc
from .servisler import urun as urun_svc
from .servisler import uyari as uyari_svc
from .yedek import gunluk_yedek, son_yedek_tarihi
from .zaman import tr_saat

KOK = Path(__file__).resolve().parent.parent
EPOSTA_ORTAM = "KEEPMONEY_CLI_EPOSTA"

# Veri yazan komutlar: çalışmadan ÖNCE günün yedeği alınır (keepmoney/yedek.py).
# Salt-okur komutlar yedek almaz — bakmak veriyi riske atmaz.
YAZAN_KOMUTLAR = frozenset({"ekle", "hedef", "sil", "set-olustur", "set-ekle",
                            "set-cikar", "set-sil", "tara", "duraklat", "surdur",
                            "aldim", "vazgec", "kaynak-onayla", "ek-maliyet",
                            # Y4
                            "uyari-okundu", "set-guncelle", "sustur", "kaynak-ekle"})


class CliHatasi(Exception):
    """Kullanıcıya olduğu gibi gösterilecek hata (çıkış kodu 1)."""


class KullanimHatasi(CliHatasi):
    """Komut satırı argümanı geçersiz (eksi/sıfır tutar, aralık dışı kimlik):
    argparse kullanım hatasıyla aynı çıkış kodu (2). Veritabanına hiç
    dokunulmadan, yedek bile alınmadan reddedilir."""


# Veritabanı kimlikleri 32 bitlik tam sayıdır (SQLite/PostgreSQL INTEGER);
# daha büyüğü sorguda `OverflowError` ile çökerdi.
EN_BUYUK_KIMLIK = 2_147_483_647

# API'nin 4xx'e çevirdiği türler — hepsi temiz mesaj + çıkış kodu 1.
IS_HATALARI = (izleme_svc.IzlemeHatasi, set_svc.SetHatasi,
               pydantic.ValidationError, CliHatasi)


# ─────────────────────────── yardımcılar ───────────────────────────

def _kullanici(db: Session, eposta: str | None) -> User:
    eposta = eposta or os.environ.get(EPOSTA_ORTAM) or None
    if eposta:
        k = kullanici_svc.eposta_ile(db, eposta)
        if k is None:
            raise CliHatasi("Bu e-postayla kayıtlı kullanıcı yok")
        return k
    ilk_iki = db.query(User).order_by(User.id).limit(2).all()
    if not ilk_iki:
        raise CliHatasi("Veritabanında kullanıcı yok — önce web arayüzünden kayıt ol")
    if len(ilk_iki) > 1:
        raise CliHatasi(f"Birden fazla kullanıcı var; --eposta ya da "
                        f"{EPOSTA_ORTAM} ile hangisi olduğunu belirt")
    return ilk_iki[0]


def _sema(model: type[pydantic.BaseModel], veri) -> dict:
    return model.model_validate(veri).model_dump(mode="json")


def _zaman(dt) -> str:
    return tr_saat(dt).strftime("%d.%m.%Y %H:%M") if dt else "—"


def _gun(dt) -> str:
    return tr_saat(dt).strftime("%d.%m.%Y") if dt else "—"


def _hata_metni(e: Exception) -> str:
    if isinstance(e, pydantic.ValidationError):
        return "; ".join(
            f"{'.'.join(str(p) for p in h['loc']) or 'girdi'}: {h['msg']}"
            for h in e.errors())
    return str(e)


def _fiyat_yasi(u: dict, tarihli: bool = False,
                durum_metni: str | None = None) -> str:
    """" (N gün önceki fiyat; fiyat eski)" — metinler serviste
    (`fiyat_yasi_metni`; izlemenin `fiyat_durumu_gosterim`i, bulgu 6),
    burada yalnızca yan yana yazılır. `tarihli`: fiyatın okunduğu günü de
    yaz (detay). `durum_metni`: yazılacak fiyat durumu — izlemenin
    `fiyat_durumu_gosterim`i aynen (hedef eki zaten "fiyat eski" diyorsa
    servis None verir); karşılaştırma vermez (kaynağı ayrıca yazar)."""
    yas = u.get("fiyat_yasi_metni")
    if yas and tarihli and u.get("fiyat_ts"):
        yas += f", {_gun(_dt(u['fiyat_ts']))}"
    parcalar = [yas, durum_metni]
    ic = "; ".join(p for p in parcalar if p)
    return f" ({ic})" if ic else ""


def _alindi_metni(d: dict) -> str:
    """"alındı: 42.500,00 TL (03.12.2026)" — kilitli izlemede; tarih yalnızca
    `kilit_ts` biliniyorsa (E1 göçünden önce kilitlenenlerde boş)."""
    tarih = f" ({_gun(_dt(d['kilit_ts']))})" if d.get("kilit_ts") else ""
    return f"alındı: {tl(d['kilitli_fiyat'])}{tarih}"


def _hedef_eki(d: dict) -> str:
    """" (hedefte)" / " (fiyat eski, hedefte sayılmadı)" — karar serviste
    (`izleme.hedef_durumu`, F3), burada yalnızca okunur."""
    if d.get("hedefte"):
        return " (hedefte)"
    if d.get("eski_fiyatla_hedef_alti"):
        return " (fiyat eski, hedefte sayılmadı)"
    return ""


def _izleme_satiri(d: dict) -> str:
    u = d["urun"]
    ucuz = d.get("en_ucuz_kaynak")
    durum = "" if d.get("aktif", True) else "  (duraklatıldı)"
    if d.get("kilitli"):
        durum += f"  ({_alindi_metni(d)})"
    return (f"#{d['id']}  {u['ad']}{durum}\n"
            f"    fiyat {ek_dahil_metni(u['guncel_fiyat'], d.get('ek_maliyet'))}"
            f"{_fiyat_yasi(u, durum_metni=d.get('fiyat_durumu_gosterim'))}"
            f" · hedef {tl(d['hedef_fiyat'])}{_hedef_eki(d)}"
            f" · sinyal {u['sinyal'] or '—'}"
            f" · en ucuz {ucuz['host'] if ucuz else '—'}"
            f" · son kontrol {_zaman(_dt(u['son_kontrol']))}"
            # F7 — fiyatı veren kaynağın sağlık notu (cümle serviste).
            + (f"\n    ! {d['saglik_notu']}" if d.get("saglik_notu") else ""))


def _dt(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso) if iso else None


def _kilit_ts(w: Watch) -> str | None:
    # `semalar.IzlemeYaniti` artık `kilit_ts` taşıyor (ORM nesnesinden
    # okunur); elle kurulan detay sözlüğünde alan yok, orada değeri bu
    # yardımcı yazar. Biçim Pydantic'in JSON tarihiyle aynı.
    return w.kilit_ts.isoformat() if w.kilit_ts else None


def _izleme_yaniti(w: Watch) -> dict:
    """Tek izlemenin API gösterimi (`hedef`, `duraklat`, `surdur` aynı alanlar)
    + `kilit_ts`."""
    d = _sema(semalar.IzlemeYaniti, w)
    d["kilit_ts"] = _kilit_ts(w)
    return d


def _izleme_ozeti(w: Watch) -> dict:
    d = _izleme_yaniti(w)
    ucuz = urun_svc.en_ucuz_kaynak(w.product)
    d["en_ucuz_kaynak"] = (_sema(semalar.KaynakYaniti, urun_svc._kaynak(ucuz))
                           if ucuz else None)
    d["saglik_notu"] = urun_svc.urun_saglik_notu(w.product)     # F7
    return d


# ─────────────────────────── komutlar ───────────────────────────
# Her komut (JSON verisi, düz metin) döndürür.

def k_liste(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    veri = [_izleme_ozeti(w) for w in izleme_svc.izlemeler(db, k, kaynaklarla=True)]
    metin = "\n".join(_izleme_satiri(d) for d in veri) or "İzlenen ürün yok."
    return veri, metin


def k_detay(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    w = izleme_svc.izleme_getir(db, k, a.izleme_id)
    # Sözlük, API rotasındaki (`api/rotalar/izlemeler.py::detay`) ile aynı.
    # `urun_svc.detay` fiyat yaşını yazar; hedef durumu ondan SONRA (F3).
    urun = urun_svc.detay(db, w.product)
    hedef_durumu = izleme_svc.hedef_durumu(w)
    veri = _sema(semalar.IzlemeDetay, {
        "id": w.id, "hedef_fiyat": w.hedef_fiyat, "acil_fiyat": w.acil_fiyat,
        "aktif": w.aktif, "kilitli": w.kilitli, "kilitli_fiyat": w.kilitli_fiyat,
        "sustur_bitis": w.sustur_bitis, "set_idler": [s.id for s in w.setler],
        "dusus_yuzdesi": w.dusus_yuzdesi, "yeniden_kur_gun": w.yeniden_kur_gun,
        "yeniden_kur_etkin_gun": izleme_svc.yeniden_kur_etkin_gun(w),
        "son_bildirim_ts": w.son_bildirim_ts,
        "alim_sonrasi_bitis": izleme_svc.alim_sonrasi_bitisi(w),
        "urun": urun,
        "hedefte": hedef_durumu == "hedefte",
        "eski_fiyatla_hedef_alti": hedef_durumu == "eski",
        "ek_maliyet": w.ek_maliyet,
        "etkin_fiyat": izleme_svc.etkin_fiyat(w),
        "fiyat_durumu_gosterim": izleme_svc.fiyat_durumu_gosterim(w, hedef_durumu),
        "eski_fiyat_aciklamasi": izleme_svc.eski_fiyat_aciklamasi(hedef_durumu),
    })
    veri["kilit_ts"] = _kilit_ts(w)
    u, b = veri["urun"], veri["urun"]["baglam"]
    satirlar = [
        f"#{veri['id']}  {u['ad']}",
        (f"Güncel fiyat: {tl(u['guncel_fiyat'])} ({u['guncel_satici'] or '—'})"
         f"{_fiyat_yasi(u, tarihli=True, durum_metni=veri['fiyat_durumu_gosterim'])}"
         " · "
         f"son kontrol {_zaman(_dt(u['son_kontrol']))}"),
        *_ek_maliyet_satiri(veri),
        (f"Hedef: {tl(veri['hedef_fiyat'])}{_hedef_eki(veri)} · acil: {tl(veri['acil_fiyat'])} · "
         f"yüzde düşüş: {veri['dusus_yuzdesi'] or '—'} · yeniden kur: "
         f"{veri['yeniden_kur_gun'] if veri['yeniden_kur_gun'] is not None else '—'} gün"),
        (f"Aktif: {'evet' if veri['aktif'] else 'hayır'} · "
         f"susturma bitişi: {_zaman(_dt(veri['sustur_bitis']))}"),
    ]
    if veri["kilitli"]:
        satirlar.append(f"Kilit: {_alindi_metni(veri)} · fiyat uyarısı gitmez")
    satirlar.append("Kaynaklar:")
    for kn in u["kaynaklar"]:
        satirlar.append(f"  - {kn['host']}: {kn['durum']} · {tl(kn['son_fiyat'])} · "
                        f"{_zaman(_dt(kn['son_kontrol']))} · "
                        f"okuma: {kn['guven_metni'] or '—'}")
        # F7 — sağlık cümlesi serviste (`urun_svc.kaynak_saglik_cumlesi`).
        if kn["saglik_notu"]:
            satirlar.append(f"      ! {kn['saglik_notu']}")
    if any(kn["onaylanabilir"] for kn in u["kaynaklar"]):
        satirlar.append(f"  İşaret yanlışsa (aynı ürün): kaynak-onayla {veri['id']}")
    # F6 — pazar kaynağı seçimi ve cümle serviste (`urun_svc.pazar_ozeti`).
    if not_ := urun_svc.tek_satici_cumlesi(urun_svc.pazar_ozeti(w.product)):
        satirlar.append(f"Pazar: {not_}")
    if b:
        satirlar += [
            f"Analiz: {b['emoji']} {b['sinyal']} — {b['yorum']}",
            (f"  90g dip {tl(b['dip90'])} · medyan {tl(b['medyan90'])} · "
             f"yüzdelik {b['yuzdelik']} · trend {b['trend_yonu']} · "
             f"sahte indirim {'EVET' if b['sahte_indirim'] else 'hayır'}"),
        ]
    else:
        satirlar.append(f"Analiz: henüz yeterli geçmiş yok "
                        f"({u['gecmis_gun'] or 0} gün)")
    return veri, "\n".join(satirlar)


def _ek_maliyet_satiri(veri: dict) -> list[str]:
    """Detayın ek maliyet satırı (F5); ek yoksa satır yok."""
    ek = veri["ek_maliyet"]
    if ek is None:
        return []
    if veri["etkin_fiyat"] is None:
        return [f"Ek maliyet: {tl(ek)} · ürünün fiyatı henüz bilinmiyor"]
    return [(f"Ek maliyet: {tl(ek)} · ek maliyet dahil {tl(veri['etkin_fiyat'])} "
             "(hedef, acil fiyat ve set bütçesi bununla karşılaştırılır)")]


def k_ekle(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    # API ile aynı şema doğrulaması (http/https, hedef > 0); SSRF kapısı,
    # kota ve "zaten izliyorsun" servis katmanında.
    istek = semalar.IzlemeEkleIstegi(url=a.url, hedef_fiyat=a.hedef)
    w = izleme_svc.ekle(db, k, str(istek.url), istek.hedef_fiyat)
    veri = _sema(semalar.IzlemeYaniti, w)
    return veri, (f"Eklendi: #{veri['id']} {veri['urun']['ad']} "
                  f"(hedef {tl(veri['hedef_fiyat'])}). Fiyat ilk taramada okunur.")


# `parse_tl` işareti yutar ("-500" → 500) ve 0'ı None'a düşürür; ikisi de
# kullanıcıya yanlış bir mesajla (ya da hiç hatasız) dönerdi. Eksi işareti
# `eksi_tutar_mi` ile sorulur (Unicode eksi ve "₺-500" gibi önekli yazım dahil).


def _fiyat_coz(metin: str, ornek: str = "45000, 45.000,50", *,
               ad: str = "Fiyat", secenek: bool = False) -> float:
    """Komut argümanındaki fiyat (`hedef`, `aldim`, `--hedef`, `--butce`).

    Eksi ya da sıfır tutar kullanım hatasıdır (çıkış 2). Anlaşılmayan metin
    konumsal argümanda çıkış 1 (eskisi gibi); `secenek=True` (`--hedef`,
    `--butce`) ise argparse'ın eski davranışı gibi çıkış 2."""
    temiz = metin.strip()
    if eksi_tutar_mi(temiz):
        raise KullanimHatasi(
            f"{ad} sıfırdan büyük olmalı, eksi tutar olmaz: {metin!r} "
            f"(örnek: {ornek})")
    fiyat = parse_tl(temiz)
    if fiyat is None:
        # `parse_tl` yalnızca sayı bulamayınca ya da sıfır olunca None döner.
        if re.fullmatch(r"[0.,\s]*0[0.,\s]*(?:TL|₺)?", temiz, re.IGNORECASE):
            raise KullanimHatasi(
                f"{ad} sıfırdan büyük olmalı: {metin!r} (örnek: {ornek})")
        hata = KullanimHatasi if secenek else CliHatasi
        raise hata(f"Fiyat anlaşılamadı: {metin!r} (örnek: {ornek})")
    return fiyat


def k_hedef(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    if a.fiyat.strip().lower() == "yok":
        hedef = None
    else:
        hedef = _fiyat_coz(a.fiyat, "45000, 45.000,50 ya da kaldırmak için 'yok'")
    istek = semalar.IzlemeGuncelleIstegi(hedef_fiyat=hedef)
    w = izleme_svc.guncelle(db, k, a.izleme_id, **istek.model_dump(exclude_unset=True))
    veri = _izleme_yaniti(w)
    return veri, (f"#{veri['id']} hedef: {tl(veri['hedef_fiyat'])}"
                  if veri["hedef_fiyat"] is not None
                  else f"#{veri['id']} hedef temizlendi.")


def k_ek_maliyet(db: Session, a) -> tuple[object, str]:
    """F5 — ek maliyeti (kargo vb.) ayarla ya da kaldır ('yok'). Kural
    serviste (`izleme_svc.guncelle`, `etkin_fiyat`)."""
    k = _kullanici(db, a.eposta)
    if a.tutar.strip().lower() == "yok":
        ek = None
    else:
        # parse_tl işareti yutar ("-500" → 500); eksi tutar sessizce artıya
        # dönmesin (Unicode eksi ve "₺-500" dahil, bkz. `eksi_tutar_mi`).
        if eksi_tutar_mi(a.tutar):
            raise CliHatasi("Ek maliyet sıfırdan büyük olmalı; kaldırmak için 'yok'")
        ek = parse_tl(a.tutar)          # 0 da burada None'a düşer
        if ek is None:
            raise CliHatasi(f"Tutar anlaşılamadı: {a.tutar!r} "
                            "(örnek: 500, 1.250,50; kaldırmak için 'yok')")
    istek = semalar.IzlemeGuncelleIstegi(ek_maliyet=ek)
    # `exclude_unset`: açık None ("yok") korunur → alan temizlenir.
    w = izleme_svc.guncelle(db, k, a.izleme_id, **istek.model_dump(exclude_unset=True))
    veri = _izleme_yaniti(w)
    iid = veri["id"]
    if veri["ek_maliyet"] is None:
        return veri, f"#{iid} ek maliyet kaldırıldı."
    ek, fiyat = veri["ek_maliyet"], veri["urun"]["guncel_fiyat"]
    satirlar = [f"#{iid} ek maliyet: {tl(ek)} · "
                + (f"şimdi {ek_dahil_metni(fiyat, ek)}" if fiyat is not None
                   else "ürünün fiyatı henüz bilinmiyor")]
    hedef = veri["hedef_fiyat"]
    if hedef is not None:
        satir = f"Hedef {tl(hedef)}{_hedef_eki(veri)}"
        etkin = veri["etkin_fiyat"]
        if (not veri["hedefte"] and not veri["eski_fiyatla_hedef_alti"]
                and etkin is not None and etkin > hedef):
            satir += f", hedefe {tl(round(etkin - hedef, 2))} var"
        satirlar.append(satir)
    satirlar.append(
        "Not: hedef, acil fiyat ve set bütçesi artık ek maliyet dahil tutarla "
        "karşılaştırılır. Hedefi kargoyu düşerek girdiysen toplam tutara çek: "
        f"hedef {iid} <toplam>")
    if veri["kilitli"]:
        satirlar.append(
            f'Bu izleme "alındı" işaretli: ödenen tutar ({tl(veri["kilitli_fiyat"])}) '
            f"değişmedi; ek maliyeti içermiyorsa düzelt: aldim {iid} <toplam>")
    return veri, "\n".join(satirlar)


def k_aldim(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    fiyat = _fiyat_coz(a.fiyat) if a.fiyat is not None else None
    # Alım sonrası uyarı sözü yalnızca kilit BU çağrıda kurulduysa verilir:
    # zaten kilitli izlemede `aldim` yalnızca ödenen fiyatı düzeltir, alım
    # tarihi yerinde kalır; pencere dolmuş ya da uyarı gitmiş olabilir.
    yeni_kilit = not izleme_svc.izleme_getir(db, k, a.izleme_id).kilitli
    w = izleme_svc.aldim(db, k, a.izleme_id, fiyat)
    veri = _izleme_yaniti(w)
    satirlar = [
        f"#{veri['id']} {veri['urun']['ad']}: {_alindi_metni(veri)}",
        ("Not: bu izlemeye artık fiyat uyarısı gitmez; set toplamına ödenen "
         "fiyatla girer"
         + (" (ek maliyet dahil sayılır, ayrıca eklenmez)"
            if veri["ek_maliyet"] is not None else "")
         + f". Geri almak için: vazgec {veri['id']}")]
    # Söz yalnızca uyarı gerçekten mümkünse verilir (duraklatılmış ya da
    # susturulmuş izlemede worker üretmez): kural `alim_sonrasi_bitisi`de.
    if yeni_kilit and izleme_svc.alim_sonrasi_bitisi(w) is not None:
        satirlar.append(
            f"Fiyat {izleme_svc.ALIM_SONRASI_GUN} gün içinde ödediğinin altına "
            f"inerse bir kez haber verilir; istemiyorsan: duraklat {veri['id']}")
    return veri, "\n".join(satirlar)


def k_vazgec(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    w = izleme_svc.vazgec(db, k, a.izleme_id)
    veri = _izleme_yaniti(w)
    return veri, (f"#{veri['id']} {veri['urun']['ad']}: alındı işareti "
                  f"kaldırıldı (hedef {tl(veri['hedef_fiyat'])}).")


def k_kaynak_onayla(db: Session, a) -> tuple[object, str]:
    """F7 — 'ürün değişmiş olabilir' / 'okuma yöntemi zayıfladı' işaretini
    kaldırır; hangi kaynakların işaretli olduğuna servis karar verir."""
    k = _kullanici(db, a.eposta)
    kaynaklar = izleme_svc.kaynak_sagligini_onayla(db, k, a.izleme_id, a.kaynak)
    veri = [_sema(semalar.KaynakYaniti, urun_svc._kaynak(kn)) for kn in kaynaklar]
    if not veri:
        return veri, f"#{a.izleme_id}: işaretli kaynak yok; bir şey değişmedi."
    hostlar = ", ".join(kn["host"] for kn in veri)
    return veri, (f"#{a.izleme_id}: işaret kaldırıldı — {hostlar}. Şimdiki "
                  "başlık ve okuma yöntemi yeni referans.")


def _aktiflik_ayarla(db: Session, a, aktif: bool) -> list[dict]:
    """Önce TÜM id'ler doğrulanır (sahiplik süzgeci serviste): biri yoksa
    hiçbiri değişmez. Sonra her biri servis üzerinden güncellenir."""
    k = _kullanici(db, a.eposta)
    idler = list(dict.fromkeys(a.izleme_idler))     # tekrarları at, sırayı koru
    for iid in idler:
        izleme_svc.izleme_getir(db, k, iid)
    return [_izleme_yaniti(izleme_svc.guncelle(db, k, iid, aktif=aktif))
            for iid in idler]


def _aktiflik_satiri(d: dict) -> str:
    return (f"#{d['id']} {d['urun']['ad']}: "
            f"{'aktif' if d['aktif'] else 'duraklatıldı'}")


def k_duraklat(db: Session, a) -> tuple[object, str]:
    veri = _aktiflik_ayarla(db, a, aktif=False)
    return veri, "\n".join([
        *(_aktiflik_satiri(d) for d in veri),
        ("Not: duraklatılan izleme uyarı üretmez; ürünün başka aktif izlemesi "
         "yoksa taranmaz da.")])


def k_surdur(db: Session, a) -> tuple[object, str]:
    veri = _aktiflik_ayarla(db, a, aktif=True)
    return veri, "\n".join(_aktiflik_satiri(d) for d in veri)


def k_sil(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    w = izleme_svc.izleme_getir(db, k, a.izleme_id)
    ad = w.product.ad
    if not a.evet:
        if not sys.stdin.isatty():
            raise CliHatasi("Onay gerekiyor: etkileşimsiz ortamda --evet ver")
        # Soru stderr'e: `--json` çıktısı stdout'ta tek ve geçerli bir belge kalmalı.
        print(f"#{w.id} {ad} takipten çıkarılsın mı? [e/H] ",
              end="", file=sys.stderr, flush=True)
        cevap = input()
        if cevap.strip().lower() not in ("e", "evet", "y", "yes"):
            raise CliHatasi("Vazgeçildi")
    izleme_svc.sil(db, k, a.izleme_id)
    return {"silindi": a.izleme_id}, f"#{a.izleme_id} {ad} takipten çıkarıldı."


def k_firsatlar(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    veri = [_izleme_ozeti(w) for w in izleme_svc.firsatlar(db, k)]
    metin = "\n".join(_izleme_satiri(d) for d in veri) or "Şu an fırsat yok."
    return veri, metin


def _uye_eki(u: dict) -> str:
    """Set üyesi satırının eki: kilitliyse " (kilitli)"; kilitsiz ve ek
    maliyetliyse " (ek maliyet dahil)" — üye fiyatı etkin fiyattır (F5)."""
    if u["kilitli"]:
        return " (kilitli)"
    return " (ek maliyet dahil)" if u.get("ek_maliyet") is not None else ""


def k_setler(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    veri = [_sema(semalar.SetYaniti, set_svc.ozet(db, s))
            for s in set_svc.listele(db, k)]
    satirlar = []
    for s in veri:
        satirlar.append(
            f"[{s['id']}] {s['ad']} · bütçe {tl(s['hedef_butce'])} · toplam {tl(s['toplam'])}"
            f" · {'HEDEFTE' if s['hedefte'] else 'hedefte değil'}"
            f" · eksik {s['eksik_uye']}/{s['uye_sayisi']}")
        # T3 — toplama girmeyen üyede sebep metni servisten (`disarida_metni`).
        satirlar += [f"    - #{u['izleme_id']} {u['ad']}: {tl(u['fiyat'])}"
                     f"{_uye_eki(u)}"
                     f"{f' · {m}' if (m := u['disarida_metni']) else ''}"
                     for u in s["uyeler"]]
    return veri, "\n".join(satirlar) or "Set yok."


_KARSILASTIRMA_AD_UZUNLUGU = 60


def _kisalt(metin: str, uzunluk: int) -> str:
    """Terminal satırı için ad kısaltma (sonda "…")."""
    return metin if len(metin) <= uzunluk else metin[: uzunluk - 1] + "…"


def _kaynak_durum_metni(kod: str) -> str:
    """Kaynak durum kodunun metni (`urun_svc.KAYNAK_DURUM_METNI`)."""
    return urun_svc.KAYNAK_DURUM_METNI.get(kod, kod)


def _yuzde(v: float) -> str:
    return f"{v:.1f}".replace(".", ",")


def _karsilastirma_satiri(r: dict) -> str:
    """Tek adayın iki satırı. Hiçbir alan burada hesaplanmaz: hepsi
    `set_svc.karsilastir` çıktısından biçimlenir."""
    isaret = ("  (duraklatıldı)" if not r["aktif"] else "") + \
             ("  (kilitli)" if r["kilitli"] else "")
    bas = f"#{r['izleme_id']}  {_kisalt(r['ad'], _KARSILASTIRMA_AD_UZUNLUGU)}{isaret}"

    if r["fiyat"] is not None:
        parcalar = [ek_dahil_metni(r["fiyat"], r.get("ek_maliyet"))
                    + _fiyat_yasi(r)]
    else:
        # T2 — neden metni serviste (`fiyat_durumu_metni`).
        parcalar = [r["fiyat_durumu_metni"]]
    if r["satici_sayisi"]:
        pazar = f"{r['satici_sayisi']} satıcı"
        fark = r["ikinci_fark_yuzde"]
        # Yuvarlanmış fark ≥ 1: "%0 pahalı" bilgi taşımaz.
        if fark is not None and round(fark) >= 1:
            pazar += f", 2. satıcı %{round(fark)} pahalı"
        parcalar.append(pazar)
    if r["hedef_fiyat"] is not None:
        hedef = f"hedef {tl(r['hedef_fiyat'])}"
        uzak = r["hedefe_uzaklik_tl"]
        # F3 — karar serviste (`karsilastir` satırı); eski fiyat hedefte değil.
        if r["hedefte"]:
            hedef += ", hedefte"
        elif r["eski_fiyatla_hedef_alti"]:
            hedef += ", fiyat eski (hedefte sayılmadı)"
        elif uzak is not None and uzak > 0:
            yuzde = r["hedefe_uzaklik_yuzde"]
            hedef += (f", hedefe {tl(uzak)}"
                      f"{f' (%{_yuzde(yuzde)})' if yuzde is not None else ''} var")
        parcalar.append(hedef)
    # T3 / K79 — toplama girmeyen üyede sebep, `hedefte` bilgisinin yanında
    # (metin servisten; `hedefte` değişmez).
    if r["disarida_metni"]:
        parcalar.append(r["disarida_metni"])
    if r["fiyat"] is not None and r["kaynak_durumu"] not in (None, "OK"):
        parcalar.append(f"kaynak: {_kaynak_durum_metni(r['kaynak_durumu'])}")
    if r["puan"] is not None:
        puan = f"puan {_yuzde(r['puan'])}"
        if r["yorum_sayisi"]:
            puan += f" ({r['yorum_sayisi']} yorum)"
        parcalar.append(puan)
    if r["sinyal"]:
        parcalar.append(f"sinyal {r['sinyal']}")
    metin = f"{bas}\n    " + " · ".join(parcalar)
    # F6 — tek satıcı notu: karar ve cümle serviste (`urun_svc`).
    if not_ := urun_svc.tek_satici_cumlesi(r):
        metin += f"\n    {not_}"
    return metin


def k_karsilastir(db: Session, a) -> tuple[object, str]:
    """Setin adayları tek tabloda, fiyata göre sıralı (salt-okur)."""
    k = _kullanici(db, a.eposta)
    veri = set_svc.karsilastir(db, set_svc.getir(db, k, a.set_id))
    for r in veri["uyeler"]:
        for alan in ("fiyat_ts", "son_kontrol"):
            if r[alan] is not None:
                r[alan] = r[alan].isoformat()
    bas = f"[{veri['id']}] {veri['ad']} · {veri['uye_sayisi']} üye"
    if veri["hedef_butce"] is not None:
        bas += f" · bütçe {tl(veri['hedef_butce'])}"
    satirlar = [bas, *(_karsilastirma_satiri(r) for r in veri["uyeler"])]
    if not veri["uyeler"]:
        satirlar.append("Üye yok.")
    return veri, "\n".join(satirlar)


def _set_satiri(s: dict) -> str:
    return (f"[{s['id']}] {s['ad']} · bütçe {tl(s['hedef_butce'])} · "
            f"toplam {tl(s['toplam'])} · {s['uye_sayisi']} üye")


def _uyelik_metni(sonuc: dict) -> list[str]:
    satirlar = []
    if sonuc["eklendi"]:
        satirlar.append("Eklendi: " + ", ".join(f"#{i}" for i in sonuc["eklendi"]))
    satirlar += [f"Atlandı: #{k['id']} ({k['sebep']})" for k in sonuc["atlandi"]]
    return satirlar


def k_set_olustur(db: Session, a) -> tuple[object, str]:
    """Set kurar; `--izleme` verilirse üyeleri de aynı komutta ekler.

    Doğrulama API ile AYNI şemadan geçer (ad uzunluğu, bütçe sınırı): kural
    iki yüzde iki farklı yazılmasın."""
    k = _kullanici(db, a.eposta)
    istek = semalar.SetIstegi(ad=a.ad, hedef_butce=a.butce)
    s = set_svc.olustur(db, k, istek.ad, hedef_butce=istek.hedef_butce)
    uyelik = {"eklendi": [], "atlandi": []}
    if a.izleme:
        uyelik = set_svc.uyeleri_ekle(db, k, s.id, a.izleme)
    veri = _sema(semalar.SetYaniti, set_svc.ozet(db, s)) | uyelik
    return veri, "\n".join(["Set kuruldu: " + _set_satiri(veri), *_uyelik_metni(uyelik)])


def k_set_ekle(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    uyelik = set_svc.uyeleri_ekle(db, k, a.set_id, a.izleme_idler)
    s = set_svc.getir(db, k, a.set_id)
    veri = _sema(semalar.SetYaniti, set_svc.ozet(db, s)) | uyelik
    return veri, "\n".join([_set_satiri(veri), *_uyelik_metni(uyelik)])


def k_set_cikar(db: Session, a) -> tuple[object, str]:
    """Ürünleri setten çıkarır; İZLEMELER SİLİNMEZ."""
    k = _kullanici(db, a.eposta)
    cikarildi = [i for i in a.izleme_idler
                 if set_svc.uye_cikar(db, k, a.set_id, i)]
    uye_degil = [i for i in a.izleme_idler if i not in cikarildi]
    s = set_svc.getir(db, k, a.set_id)
    veri = _sema(semalar.SetYaniti, set_svc.ozet(db, s)) | {
        "cikarildi": cikarildi, "uye_degil": uye_degil}
    satirlar = [_set_satiri(veri)]
    if cikarildi:
        satirlar.append("Çıkarıldı: " + ", ".join(f"#{i}" for i in cikarildi))
    if uye_degil:
        satirlar.append("Üye değildi: " + ", ".join(f"#{i}" for i in uye_degil))
    return veri, "\n".join(satirlar)


def k_set_sil(db: Session, a) -> tuple[object, str]:
    """Seti siler; üyesi olan izlemeler DURUR, yalnızca gruplama kalkar."""
    k = _kullanici(db, a.eposta)
    s = set_svc.getir(db, k, a.set_id)
    ad = s.ad
    if not a.evet:
        if not sys.stdin.isatty():
            raise CliHatasi("Onay gerekiyor: etkileşimsiz ortamda --evet ver")
        print(f"[{s.id}] {ad} seti silinsin mi? (izlemeler kalır) [e/H] ",
              end="", file=sys.stderr, flush=True)
        if input().strip().lower() not in ("e", "evet", "y", "yes"):
            raise CliHatasi("Vazgeçildi")
    set_svc.sil(db, k, a.set_id)
    return {"silindi": a.set_id}, f"[{a.set_id}] {ad} seti silindi; izlemeler duruyor."


def k_uyarilar(db: Session, a) -> tuple[object, str]:
    k = _kullanici(db, a.eposta)
    # Y4 — `--izleme`/`--tur` süzgeçleri servis sorgusunda (API'deki
    # `watch_id`/`tur` ile aynı); başka hesabın izlemesi boş liste verir.
    veri = [_sema(semalar.UyariYaniti, u)
            for u in uyari_svc.listele(db, k, a.okunmamis, a.limit,
                                       tur=a.tur, watch_id=a.izleme_id)]
    metin = "\n".join(
        f"{'•' if not u['okundu'] else ' '} {_zaman(_dt(u['created_at']))} "
        f"[{u['tur']}] {u['baslik']} — {u['mesaj']}" for u in veri)
    return veri, metin or "Uyarı yok."


def k_uyari_okundu(db: Session, a) -> tuple[object, str]:
    """Y4 — uyarıları okundu işaretler (web: `POST /api/uyarilar/{id}/okundu`
    ve `/hepsi-okundu`). Sahiplik süzgeci serviste: başka hesabın uyarısı
    "bulunamadı" sayılır."""
    k = _kullanici(db, a.eposta)
    if a.hepsi:
        n = uyari_svc.hepsini_okundu_isaretle(db, k)
        return {"isaretlenen": n}, f"{n} uyarı okundu işaretlendi."
    idler = list(dict.fromkeys(a.uyari_idler))      # tekrarları at, sırayı koru
    isaretlenen = [i for i in idler if uyari_svc.okundu_isaretle(db, k, i)]
    bulunamadi = [i for i in idler if i not in isaretlenen]
    if not isaretlenen:
        raise CliHatasi("Uyarı bulunamadı: " + ", ".join(f"#{i}" for i in bulunamadi))
    satirlar = ["Okundu: " + ", ".join(f"#{i}" for i in isaretlenen)]
    if bulunamadi:
        satirlar.append("Bulunamadı: " + ", ".join(f"#{i}" for i in bulunamadi))
    return {"isaretlenen": isaretlenen, "bulunamadi": bulunamadi}, "\n".join(satirlar)


def k_set_guncelle(db: Session, a) -> tuple[object, str]:
    """Y4 — set adı ve/veya bütçesi (web: `PATCH /api/setler/{id}`).
    Doğrulama API ile aynı şemadan, kural `set_svc.guncelle`de; `--butce
    yok` bütçeyi kaldırır."""
    k = _kullanici(db, a.eposta)
    alanlar = {}
    if a.ad is not None:
        alanlar["ad"] = a.ad
    if a.butce is not None:
        alanlar["hedef_butce"] = None if a.butce == "yok" else a.butce
    istek = semalar.SetGuncelleIstegi(**alanlar)
    s = set_svc.guncelle(db, k, a.set_id, **istek.model_dump(exclude_unset=True))
    veri = _sema(semalar.SetYaniti, set_svc.ozet(db, s))
    return veri, "Set güncellendi: " + _set_satiri(veri)


def k_sustur(db: Session, a) -> tuple[object, str]:
    """Y4 — izlemeyi N gün susturur ya da susturmayı kaldırır ('yok').
    Web'deki "7 gün sustur" ve bottaki "1 hafta sustur" düğmesiyle aynı
    alan (`sustur_gun`) ve aynı servis (`izleme_svc.guncelle`)."""
    k = _kullanici(db, a.eposta)
    istek = semalar.IzlemeGuncelleIstegi(sustur_gun=a.gun)
    w = izleme_svc.guncelle(db, k, a.izleme_id, **istek.model_dump(exclude_unset=True))
    veri = _izleme_yaniti(w)
    bas = f"#{veri['id']} {veri['urun']['ad']}"
    if veri["sustur_bitis"] is None:
        return veri, f"{bas}: susturma kaldırıldı."
    return veri, (f"{bas}: {a.gun} gün susturuldu (bitiş "
                  f"{_zaman(_dt(veri['sustur_bitis']))}). Bu sürede bu izleme "
                  "için fiyat, set ve alım sonrası uyarısı üretilmez; tarama "
                  "sürer. Kaldırmak için: sustur "
                  f"{veri['id']} yok")


def k_kaynak_ara(db: Session, a) -> tuple[object, str]:
    """Y4 — ürünü toplayıcıda (akakçe) arar, adayları listeler. AĞA ÇIKAR,
    HİÇBİR ŞEY YAZMAZ: bağlamak kullanıcının seçimiyle `kaynak-ekle`dir
    (otomatik eşleştirme yok, bkz. `toplayici.py`). Sorgu seçimi serviste
    (`izleme_svc.urun_arama_sorgusu`), akış API'deki `kaynak-onerileri`
    ucuyla aynı."""
    from . import toplayici

    k = _kullanici(db, a.eposta)
    w = izleme_svc.izleme_getir(db, k, a.izleme_id)
    sorgu = izleme_svc.urun_arama_sorgusu(w.product, a.sorgu)
    if sorgu is None:
        raise CliHatasi("Ürün adı henüz okunmadı ve linkten arama metni "
                        "çıkarılamadı — ne arayacağını --sorgu ile yaz "
                        "(ör. marka ve model).")
    cekici = a.cekici_fabrikasi()
    try:
        # Toplayıcı ve çekici structlog'la günlük yazar; CLI günlüğü
        # yapılandırmadığı için structlog varsayılanı STDOUT'a basar ve
        # `--json` çıktısı tek geçerli belge olmaktan çıkardı. Günlük stderr'e.
        with contextlib.redirect_stdout(sys.stderr):
            oneriler = toplayici.ara(cekici, sorgu)
    except (toplayici.ErisimHatasi, toplayici.MesgulHata) as e:
        raise CliHatasi(str(e)) from e
    finally:
        kapat = getattr(cekici, "kapat", None)
        if kapat is not None:
            kapat()
    adaylar = [_sema(semalar.KaynakOnerisi, dataclasses.asdict(o)) for o in oneriler]
    veri = {"izleme_id": w.id, "sorgu": sorgu, "adaylar": adaylar}
    if not adaylar:
        return veri, f"#{w.id} için toplayıcıda eşleşme yok (arama: {sorgu!r})."
    satirlar = [(f"#{w.id} için adaylar (arama: {sorgu!r}) — aynı ürün olduğunu "
                 "kontrol et, otomatik bağlanmaz:")]
    satirlar += [f"  {n}. {o['ad']}\n     {o['url']}" for n, o in enumerate(adaylar, 1)]
    satirlar.append(f"Bağlamak için: kaynak-ekle {w.id} <url>")
    return veri, "\n".join(satirlar)


def k_kaynak_ekle(db: Session, a) -> tuple[object, str]:
    """Y4 — kullanıcının SEÇTİĞİ adresi izlenen ürüne kaynak olarak bağlar
    (web: `POST /api/izlemeler/{id}/kaynaklar`). Sahiplik, kanonik URL,
    SSRF kapısı ve "başka ürüne bağlı" kuralı `izleme_svc.kaynak_ekle`de."""
    k = _kullanici(db, a.eposta)
    istek = semalar.KaynakEkleIstegi(url=a.url)
    onceki = {kn.id for kn in izleme_svc.izleme_getir(db, k, a.izleme_id).product.sources}
    kaynak = izleme_svc.kaynak_ekle(db, k, a.izleme_id, str(istek.url))
    db.commit()                 # servis yalnızca flush eder; rota da burada commit eder
    veri = _sema(semalar.KaynakYaniti, urun_svc._kaynak(kaynak))
    if veri["id"] in onceki:
        return veri, f"#{a.izleme_id}: bu adres zaten ürünün kaynağı ({veri['host']})."
    return veri, (f"#{a.izleme_id}: kaynak eklendi — {veri['host']} "
                  f"(kaynak {veri['id']}). İlk taramada okunur.")


def _tara_sonrasi_ilet(db: Session) -> dict:
    """S7 — `tara` sonunda bekleyen uyarıları Telegram'a iletir.

    Worker'ın kullandığı yolun AYNISI (`yapilandirilmis_botla_gonder`):
    sessiz saat ertelemesi (`iletim_sonrasi`) ve K77 kuralları aynen.
    Telegram yapılandırılmamışsa sessizce atlanır (`durum`:
    "yapilandirilmamis"). İletim hatası taramanın sonucunu ve çıkış kodunu
    BOZMAZ: geri alınır, `durum`: "hata" olarak raporlanır. `bekleyen`:
    iletimden sonra hâlâ Telegram'a gidecek uyarı sayısı (gece ertelenen,
    geçici kesintide kalan); sayılamazsa None."""
    from .bot.gonderici import yapilandirilmis_botla_gonder

    sonuc: dict = {"durum": "yapildi", "gonderilen": 0, "bekleyen": None}
    try:
        iletim = asyncio.run(yapilandirilmis_botla_gonder(db))
        sonuc["gonderilen"] = iletim.gonderilen
        if not iletim.yapilandirildi:
            sonuc["durum"] = "yapilandirilmamis"
    except Exception as e:               # iletim taramayı ve çıkış kodunu bozmaz
        db.rollback()
        sonuc.update(durum="hata", hata=_hata_metni(e))
    try:
        sonuc["bekleyen"] = iletim_svc.gidecek_uyari_sayisi(db)
    except Exception:
        db.rollback()
    return sonuc


def _iletim_satiri(t: dict) -> str:
    bekleyen = (f" · {t['bekleyen']} uyarı Telegram'a gitmeyi bekliyor"
                if t.get("bekleyen") else "")
    if t["durum"] == "yapilandirilmamis":
        return ("Telegram: yapılandırılmamış (bot token yok), iletim atlandı"
                + bekleyen)
    if t["durum"] == "hata":
        return (f"Telegram: iletim başarısız ({t['hata']}); tarama sonucu "
                "etkilenmedi" + bekleyen)
    return f"Telegram: {t['gonderilen']} uyarı iletildi" + bekleyen


def k_tara(db: Session, a) -> tuple[object, str]:
    from . import hata_sayfalari
    from .worker import TaramaSonucu, Tarayici

    urunler: list[Product] = []
    izleme_idleri: dict[int, list[int]] = {}        # ürün → onu isteyen izlemeler

    def iste(w: Watch) -> None:
        if w.product not in urunler:
            urunler.append(w.product)
        idler = izleme_idleri.setdefault(w.product.id, [])
        if w.id not in idler:
            idler.append(w.id)

    # Açık istek: duraklatılmış izlemenin ürünü de taranır (tur seçimindeki
    # "en az bir aktif izleme" süzgeci burada yok); uyarı yine üretilmez.
    # --izleme ile --set birlikte verilirse birleşim: her ürün bir kez.
    acik_istek = bool(a.izleme) or a.set is not None
    if acik_istek:
        k = _kullanici(db, a.eposta)
        for iid in a.izleme or []:          # sahiplik süzgeci servis katmanında
            iste(izleme_svc.izleme_getir(db, k, iid))
        if a.set is not None:
            for w in sorted(set_svc.getir(db, k, a.set).watches, key=lambda w: w.id):
                iste(w)

    # Başka bir worker'ın o an taradığı (kirasını tuttuğu) ürünler. HATA
    # DEĞİL: ürün zaten taranıyor; çıkış kodu 0 kalır, kısmi başarı (bir ürün
    # tarandı, diğeri kirada) tek bir hata mesajına sıkışmasın. Ayırt edici
    # alan JSON'da her zaman var (tur kipinde boş liste).
    kirada: list[dict] = []
    # Seçildikten sonra, taranmadan önce BAŞKA bir süreçte silinen ürünler.
    # Hata değil: atlanır, kalanlar taranır (ayırt edici alan JSON'da her
    # zaman var).
    silinen: list[dict] = []
    # M7 — `--gunluk`: seçim servis katmanında (`bugun_okunmamis_urunler`).
    # Süre, seçimden ÖNCE başlar: komutun toplam süresi sınırlanır.
    gunluk: dict | None = None
    if a.gunluk:
        baslangic = a.saat()
        secim = tarama_svc.bugun_okunmamis_urunler(db)
        urunler = secim.urunler
        izleme_idleri = secim.izleme_idleri
        gunluk = {"secilen": len(urunler), "taranan": [], "kalan": [],
                  "durma_sebebi": None, "sure_dk": a.sure,
                  "teyit": secim.teyit,
                  "engel_beklemesinde": secim.engel_beklemesinde}
        # Ad ve kimlik seçim anında alınır: kira commit'leri nesneleri
        # expire eder, silinen ürünün adı sonradan okunamaz.
        bilgiler = [{"urun_id": u.id, "ad": u.ad,
                     "izleme_idler": izleme_idleri.get(u.id, [])}
                    for u in urunler]
    cekici = a.cekici_fabrikasi()
    # Çekici ve robots denetimi structlog'la günlük yazar; CLI günlüğü
    # yapılandırmadığı için structlog varsayılanı STDOUT'a basar ve `--json`
    # çıktısı tek geçerli belge olmaktan çıkardı (gerçek taramada
    # `robots_beyan_yok` satırı JSON'un önüne düştü). Tarama boyunca günlük
    # stderr'e (`k_kaynak_ara` ile aynı çare).
    gercek_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        # S5 — engelli kaynağın beklemesini YALNIZCA tek `--izleme <id>` aşar;
        # tur, `--set`, `--gunluk` ve çoklu istek aşmaz (kural worker'da).
        tek_izleme = a.set is None and len(a.izleme or []) == 1
        # M8 — okunamayan sayfaların HTML'i `hata_html/` altına saklanır.
        # T5 — ürün başına sonuç yalnızca burada açılır (zamanlayıcı açmaz).
        tarayici = Tarayici(db, cekici, bekleme_asilsin=tek_izleme,
                            sayfa_deposu=hata_sayfalari.varsayilan_depo(),
                            urun_sonuclari=True)
        if gunluk is not None:
            # Sıra şartı yok (24 saatlik aralıktaki ürün de bugün okunur);
            # kira şartı var. Süre ürünler ARASINDA denetlenir: başlamış
            # ürün yarıda kesilmez, süre dolunca yeni ürüne başlanmaz.
            # O2 — `--limit` öncelik sırasının ilk N ürününü SEÇER; üreteç
            # yalnızca o N ürünün SIRASINI değiştirir (diğer iki döngü gibi).
            # "Kalan" sıra numarasına değil kimliğe bağlıdır; kalanlar seçim
            # (öncelik) sırasıyla raporlanır. Eski koddaki öncelik korunur:
            # limit denetimi N. üründen SONRA, süreden önce gelirdi — dilim
            # doğal bitince süreye bakılmaz, kalan dilim dışı varsa "limit".
            sonuc = TaramaSonucu()
            bilgi = {b["urun_id"]: b for b in bilgiler}
            islenen: set[int] = set()
            with tarayici.tarama_turu("gunluk", sonuc):
                for urun in tarayici.hazir_olan_sirayla(urunler[:a.limit]):
                    if a.sure is not None and a.saat() - baslangic >= a.sure * 60:
                        gunluk["durma_sebebi"] = "sure"
                        gunluk["kalan"] = [x for x in bilgiler
                                           if x["urun_id"] not in islenen]
                        break
                    # Kimlik eşlemesinden (veritabanına gitmez).
                    uid = sa_inspect(urun).identity[0]
                    islenen.add(uid)
                    b = bilgi[uid]
                    try:
                        _ = urun.id     # expire olmuşsa yeniler; silinmişse düşer
                    except ObjectDeletedError:
                        silinen.append({"urun_id": b["urun_id"],
                                        "izleme_idler": b["izleme_idler"]})
                        tarayici.urun_atlandi(sonuc, b["urun_id"], b["ad"], "silinen")
                        continue
                    if tarayici.kirala_ve_tara(urun, sonuc, sira_sarti=False):
                        gunluk["taranan"].append(b)
                    else:
                        kirada.append(b)
                if gunluk["durma_sebebi"] is None and bilgiler[a.limit:]:
                    gunluk["durma_sebebi"] = "limit"
                    gunluk["kalan"] = bilgiler[a.limit:]
        elif not acik_istek:
            sonuc = tarayici.tur_calistir(a.limit)
        else:
            # `tur_calistir` ile AYNI yol: kirala → tara → bırak. Sıra şartı
            # yok — kullanıcı ürünü ŞİMDİ taratmak istiyor (--izleme / --set).
            # M1 — tur kaydının tetiği; ikisi birlikte verilirse "set".
            sonuc = TaramaSonucu()
            tetik = "set" if a.set is not None else "izleme"
            with tarayici.tarama_turu(tetik, sonuc):
                # O2 — `--limit` seçimi keser, sırayı "hostu hazır olan önce".
                for urun in tarayici.hazir_olan_sirayla(urunler[:a.limit]):
                    try:
                        urun_id, urun_ad = urun.id, urun.ad
                    except ObjectDeletedError:
                        # Satır gitti; kimlik oturumun kimlik eşlemesinden
                        # okunur (veritabanına gitmez).
                        kimlik = sa_inspect(urun).identity
                        urun_id = kimlik[0] if kimlik else None
                        silinen.append({"urun_id": urun_id,
                                        "izleme_idler": izleme_idleri.get(urun_id, [])})
                        tarayici.urun_atlandi(sonuc, urun_id, None, "silinen")
                        continue
                    if not tarayici.kirala_ve_tara(urun, sonuc, sira_sarti=False):
                        kirada.append({"urun_id": urun_id, "ad": urun_ad,
                                       "izleme_idler": izleme_idleri[urun_id]})
    finally:
        kapat = getattr(cekici, "kapat", None)
        if kapat is not None:
            kapat()
        sys.stdout = gercek_stdout
    if gunluk is not None:
        # Seçimde bütün kaynakları engel beklemesinde bulunan ürünler
        # taranmadı; satırları yine görünür (ad ve zaman seçimde yok).
        for uid in gunluk["engel_beklemesinde"]:
            tarayici.urun_atlandi(sonuc, uid, None, "ertelendi",
                                  sebep="engel-beklemesi")

    telegram = _tara_sonrasi_ilet(db)

    veri = dataclasses.asdict(sonuc)
    # T5 — satırlar worker'ın tur sırasında tuttuğu sonuçlardır; burada
    # yalnızca izleme kimlikleri eklenir (tur kipinde bilinmez: None) ve
    # zamanlar JSON'a çevrilir.
    bilinen = izleme_idleri if (acik_istek or gunluk is not None) else None
    veri["urunler"] = [_urun_satiri_json(u, bilinen) for u in veri["urunler"]]
    veri["kirada"] = kirada
    veri["silinen"] = silinen
    veri["telegram"] = telegram
    if gunluk is not None:
        veri["gunluk"] = gunluk
    metin = (f"Taranan ürün: {sonuc.taranan_urun}\n"
             f"Kaynak: {sonuc.okunan_kaynak} okundu · {sonuc.basarisiz_kaynak} başarısız"
             f" · {sonuc.ertelenen_kaynak} ertelendi\n"
             f"Fiyatı değişen: {sonuc.fiyat_degisen} · üretilen uyarı: {sonuc.uretilen_uyari}")
    if veri["urunler"]:
        metin += "\n" + _urun_satirlari_metni(veri["urunler"])
    if kirada:
        metin += ("\nŞu an başka bir tarayıcıda taranıyor, atlandı "
                  "(birkaç dakika sonra yeniden dene):\n"
                  + "\n".join(f"  - {u['ad']} (izleme {', '.join(map(str, u['izleme_idler']))})"
                              for u in kirada))
    if silinen:
        metin += ("\nSilinmiş, atlandı (tarama sırasında başka bir yerden "
                  "silindi):\n"
                  + "\n".join(f"  - ürün {u['urun_id']} (izleme "
                              f"{', '.join(map(str, u['izleme_idler']))})"
                              for u in silinen))
    if gunluk is not None:
        metin += "\n" + _gunluk_metni(gunluk)
    if sonuc.hatalar:
        metin += "\nHatalar:\n" + "\n".join(f"  - {h}" for h in sonuc.hatalar)
    metin += "\n" + _iletim_satiri(telegram)
    return veri, metin


def _urun_satiri_json(u: dict, izleme_idleri: dict[int, list[int]] | None) -> dict:
    """T5 — worker'ın ürün satırını JSON'a hazırlar: `izleme_idler` (tur
    kipinde None: tur bütün kullanıcıların ürünlerini tarar) ve ISO zamanlar."""
    u["izleme_idler"] = (izleme_idleri.get(u["urun_id"], [])
                         if izleme_idleri is not None else None)
    if u["sonraki_kontrol"] is not None:
        u["sonraki_kontrol"] = u["sonraki_kontrol"].isoformat()
    for k in u["kaynaklar"]:
        if k["bekleme_bitisi"] is not None:
            k["bekleme_bitisi"] = k["bekleme_bitisi"].isoformat()
    return u


def _urun_durumu_metni(u: dict) -> str:
    d, sebep = u["durum"], u["sebep"]
    if d == "okundu":
        eski = (f" (önceki {tl(u['eski_fiyat'])})"
                if u["fiyat_degisti"] and u["eski_fiyat"] is not None else "")
        return f"{tl(u['fiyat'])} okundu{eski}"
    if d == "onceki_fiyat":
        return (f"{tl(u['fiyat'])} (bu tur okunmadı, önceki taze okuma; "
                f"bu tur: {sebep})")
    if d == "teyit_bekliyor":
        return "teyit bekliyor (ikinci okuma sonraki denemede)"
    if d == "stok_yok":
        # Worker teklifsiz sayfayı stokta yok yolundan işler (MIMARI K83);
        # sebep ayırt eder.
        if sebep == "teklif-yok":
            return "öne çıkan teklif yok (ürünün fiyatı sayfada değil)"
        return "stokta yok"
    if d == "kirada":
        return "atlandı: başka bir tarayıcıda taranıyor"
    if d == "silinen":
        return "atlandı: tarama sırasında silindi"
    if d == "tarama_hatasi":
        return f"tarama hatası: {sebep}"
    return f"{'ertelendi' if d == 'ertelendi' else 'okunamadı'}: {sebep or '—'}"


def _urun_satirlari_metni(urunler: list[dict]) -> str:
    """T5 — `tara` düz metninde ürün başına satır: sonuç, gösterilen
    kaynak ve okuma yöntemi, sonraki deneme. Birden çok kaynağı olan
    üründe her kaynağın bu turki sonucu alt satırda; geri alınan üründe
    (tarama hatası / tarama sırasında silindi) tek kaynak da olsa alt satır
    yazılır ve "geri alındı" der."""
    satirlar = ["Ürünler:"]
    for u in urunler:
        kim = f"ürün {u['urun_id']}"
        if u["izleme_idler"]:
            kim += f", izleme {', '.join(map(str, u['izleme_idler']))}"
        ek = [x for x in (u["host"], u["yontem"] if u["yontem"] != "yok" else None)
              if x]
        if u["sonraki_kontrol"]:
            ek.append(f"sonraki deneme {_zaman(_dt(u['sonraki_kontrol']))}")
        satirlar.append(f"  - {u['ad'] or 'ad bilinmiyor'} ({kim}): "
                        + " · ".join([_urun_durumu_metni(u), *ek]))
        if len(u["kaynaklar"]) > 1 or any(k["geri_alindi"] for k in u["kaynaklar"]):
            for k in u["kaynaklar"]:
                parca = [f"{k['host']}: {k['sebep']}"]
                if k["fiyat"] is not None:
                    parca.append(tl(k["fiyat"]))
                if k["yontem"] and k["yontem"] != "yok":
                    parca.append(k["yontem"])
                if k["bekleme_bitisi"]:
                    parca.append(f"bekleme {_zaman(_dt(k['bekleme_bitisi']))} bitişli")
                if k["geri_alindi"]:
                    parca.append("geri alındı (kaydedilmedi)")
                satirlar.append("      " + " · ".join(parca))
    return "\n".join(satirlar)


def _gunluk_metni(g: dict) -> str:
    """`tara --gunluk` özeti: kaç ürün seçildi/tarandı, durduysa neden ve
    kalanlar (bir sonraki `--gunluk` onları seçer).

    `g['teyit']` SEÇİLEN teyit ürünleridir; sırada en sonda oldukları için
    `--sure`/`--limit` onları taranmadan bırakabilir. "Teyit okuması" sayısı
    yalnızca GERÇEKTEN taranan teyit ürünleridir (taranan ∩ teyit)."""
    teyit = set(g["teyit"])
    taranan_teyit = sum(1 for u in g["taranan"] if u["urun_id"] in teyit)
    if teyit:
        secim = (f"{g['secilen']} ürün seçildi (bugün okunmamış "
                 f"{g['secilen'] - len(teyit)}, teyit bekleyen {len(teyit)})")
    else:
        secim = f"bugün okunmamış {g['secilen']} ürün seçildi"
    satirlar = [f"Günlük: {secim}, {len(g['taranan'])} tarandı"
                + (f" ({taranan_teyit} teyit okuması)" if taranan_teyit else "")]
    if g["engel_beklemesinde"]:
        satirlar.append(f"Bütün kaynakları engel beklemesinde, seçilmedi: "
                        f"{len(g['engel_beklemesinde'])} ürün")
    if g["kalan"]:
        neden = (f"Süre doldu ({g['sure_dk']} dk)" if g["durma_sebebi"] == "sure"
                 else "Limit doldu")
        satirlar.append(f"{neden}; {len(g['kalan'])} ürün kaldı "
                        "(yeniden `tara --gunluk` onları seçer):")
        satirlar += [f"  - {u['ad']} (ürün {u['urun_id']})" for u in g["kalan"]]
    elif g["secilen"] == 0:
        satirlar.append("Bugün okunmamış ürün yok.")
    return "\n".join(satirlar)


def _goc_durumu(db: Session) -> dict:
    try:
        from alembic.config import Config
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory

        bas = set(ScriptDirectory.from_config(Config(str(KOK / "alembic.ini"))).get_heads())
        mevcut = set(MigrationContext.configure(db.connection()).get_current_heads())
    except Exception as e:                  # alembic.ini yok / okunamadı
        return {"guncel": None, "mevcut": [], "bas": [], "hata": type(e).__name__}
    return {"guncel": mevcut == bas, "mevcut": sorted(mevcut), "bas": sorted(bas)}


def maskeli_url(url) -> str:
    """Bağlantı adresi, parolası `***` ile."""
    return make_url(url).render_as_string(hide_password=True)


def _saglik_satiri(h: dict) -> str:
    hata = (f" · en sık hata: {h['en_sik_hata']} ({h['en_sik_hata_sayisi']})"
            if h["en_sik_hata"] else "")
    return (f"  {h['host']}: %{round(h['basari_orani'] * 100)} başarı "
            f"({h['deneme']} deneme) · son başarılı "
            f"{_zaman(_dt(h['son_basarili_okuma']))}{hata}")


def _hesap_ozeti_satirlari(o: dict) -> list[str]:
    """`hesap_ozeti`nin metni; sayılar yalnızca servisten okunur (T1)."""
    disarida = ozet_svc.disarida_parcalari(o)
    return [
        (f"Hesap: {o['izlenen']} izleme · hedefte {o['hedefte']} · "
         f"henüz okunamayan {o['fiyatsiz']}"),
        (f"Liste toplamı: {tl(o['liste_toplami'])} ({o['toplama_giren']} ürün)"
         + (f" · toplam dışı {o['disarida_kalan']}: {', '.join(disarida)}"
            if disarida else "")),
    ]


def k_durum(db: Session, a) -> tuple[object, str]:
    from .cekici import playwright_var_mi
    from .eposta import gonderim_yapilandirildi

    # Kurulum geneli sayımlar ve hesap özeti servisten (T1).
    kurulum = ozet_svc.kurulum_sayilari(db)
    # `durum` hesap İSTEMEZ: hesap belirlenebiliyorsa (--eposta, ortam
    # değişkeni ya da tek kullanıcı) fiyatı eski ürün sayısı o hesabınki,
    # belirlenemiyorsa None ve metinde satır yok — komut hata vermez.
    try:
        hesap = _kullanici(db, a.eposta)
    except CliHatasi:
        hesap = None
    tazelik = urun_svc.tazelik_ozeti(db, hesap)
    son = tazelik["son_basarili_okuma"]
    # M1 — kurulum geneli (kaynaklar küresel), `kaynak_durumlari` gibi.
    saglik = saglik_svc.saglik_ozeti(db)
    for h in saglik["hostlar"]:
        h["son_basarili_okuma"] = (h["son_basarili_okuma"].isoformat()
                                   if h["son_basarili_okuma"] else None)
    goc = _goc_durumu(db)
    son_yedek = son_yedek_tarihi(db.get_bind().url)
    veri = {
        "veritabani": maskeli_url(db.get_bind().url),
        "goc": goc,
        "sayilar": kurulum["sayilar"],
        "kaynak_durumlari": kurulum["kaynak_durumlari"],
        "son_basarili_okuma": son.isoformat() if son else None,
        "saglik_ozeti": saglik,
        # B1 — hesabın fiyatı 7 günden eski ürün sayısı; hesap yoksa null.
        "fiyati_eski_urun": tazelik["fiyati_eski_urun"],
        "playwright": playwright_var_mi(),
        # API'deki `/api/sistem/yapilandirma` ile aynı kaynak: SMTP yoksa
        # sıfırlama/doğrulama bağlantıları e-postayla GİTMEZ.
        "eposta_gonderimi": gonderim_yapilandirildi(),
        # Otomatik günlük yedek (yalnızca dosya tabanlı SQLite); yoksa null.
        "son_yedek": son_yedek.isoformat() if son_yedek else None,
        # T1 — hesabın özeti (`ozet.hesap_ozeti`; bot `/durum` ve web paneli
        # aynı sayıları gösterir); hesap belirlenemiyorsa null.
        "hesap_ozeti": ozet_svc.hesap_ozeti(db, hesap) if hesap else None,
    }
    g = {True: "güncel", False: "GÜNCEL DEĞİL", None: "bilinmiyor"}[goc["guncel"]]
    s = veri["sayilar"]
    metin = "\n".join([
        f"Veritabanı: {veri['veritabani']}",
        (f"Göç sürümü: {g} (mevcut {', '.join(goc['mevcut']) or '—'}; "
         f"baş {', '.join(goc['bas']) or '—'})"),
        (f"Kullanıcı {s['kullanici']} · ürün {s['urun']} · kaynak {s['kaynak']}"
         f" · izleme {s['izleme']}"),
        "Kaynak durumları: " + (", ".join(f"{k}={v}" for k, v in
                                          sorted(veri["kaynak_durumlari"].items())) or "—"),
        f"Son başarılı okuma: {_zaman(son)}",
        f"Okuma sağlığı ({saglik['pencere_gun']} gün):"
        + ("" if saglik["hostlar"] else " deneme yok"),
        *(_saglik_satiri(h) for h in saglik["hostlar"]),
        *([f"Fiyatı {urun_svc.FIYAT_ESKI_GUN} günden eski ürün: {veri['fiyati_eski_urun']}"]
          if veri["fiyati_eski_urun"] is not None else []),
        *(_hesap_ozeti_satirlari(veri["hesap_ozeti"]) if veri["hesap_ozeti"] else []),
        f"Son yedek: {son_yedek.strftime('%d.%m.%Y') if son_yedek else 'yok'}",
        f"Playwright: {'kurulu' if veri['playwright'] else 'YOK'}",
        ("E-posta gönderimi: " + ("açık (SMTP)" if veri["eposta_gonderimi"] else
                                  "KAPALI — sıfırlama/doğrulama bağlantıları "
                                  "e-postayla gönderilmez")),
    ])
    return veri, metin


# ─────────────────────────── ayrıştırıcı ───────────────────────────

def _uyari_limiti(s: str) -> int:
    try:
        n = int(s)
    except ValueError:
        n = 0
    if not 1 <= n <= uyari_svc.AZAMI_LIMIT:
        raise argparse.ArgumentTypeError(f"1 ile {uyari_svc.AZAMI_LIMIT} arasında olmalı")
    return n


# Kimlik taşıyan argümanlar (`dest` adları). Tek tek `type=` ile değil burada
# doğrulanır ki `--json` ile hata JSON dönebilsin ve veritabanına dokunulmasın.
_KIMLIK_ALANLARI = ("izleme_id", "set_id", "kaynak", "set")
_KIMLIK_LISTELERI = ("izleme_idler", "izleme", "uyari_idler")


def _kimlik_dogrula(deger) -> None:
    if not 1 <= deger <= EN_BUYUK_KIMLIK:
        raise KullanimHatasi(
            f"Kimlik 1 ile {EN_BUYUK_KIMLIK} arasında olmalı: {deger}")


def _sustur_gunu(metin: str) -> int:
    """`sustur` gün argümanı: 'yok' (ya da 0) susturmayı kaldırır. Sınırlar
    servisteki `TAMSAYI_SINIRLARI` (şemayla aynı); dışı kullanım hatası."""
    temiz = metin.strip().lower()
    if temiz == "yok":
        return 0
    alt, ust = izleme_svc.TAMSAYI_SINIRLARI["sustur_gun"]
    try:
        gun = int(temiz)
    except ValueError:
        gun = None
    if gun is None or not alt <= gun <= ust:
        raise KullanimHatasi(f"Gün {alt + 1} ile {ust} arasında tam sayı olmalı "
                             f"(kaldırmak için 'yok'): {metin!r}")
    return gun


def _argumanlari_dogrula(a) -> None:
    """Ayrıştırmadan SONRA, oturum açılmadan ÖNCE: kimlik aralığı ve tutarlar.

    Geçerli `--hedef`/`--butce` metni burada sayıya çevrilip yerine yazılır."""
    for alan in _KIMLIK_ALANLARI:
        if getattr(a, alan, None) is not None:
            _kimlik_dogrula(getattr(a, alan))
    for alan in _KIMLIK_LISTELERI:
        for deger in getattr(a, alan, None) or []:
            _kimlik_dogrula(deger)

    if a.komut == "ekle" and a.hedef is not None:
        a.hedef = _fiyat_coz(a.hedef, ad="--hedef", secenek=True)
    elif a.komut == "set-olustur" and a.butce is not None:
        a.butce = _fiyat_coz(a.butce, ad="--butce", secenek=True)
    elif a.komut == "hedef" and a.fiyat.strip().lower() != "yok":
        _fiyat_coz(a.fiyat, "45000, 45.000,50 ya da kaldırmak için 'yok'")
    elif a.komut == "aldim" and a.fiyat is not None:
        _fiyat_coz(a.fiyat)
    elif a.komut == "uyari-okundu":
        if a.hepsi == bool(a.uyari_idler):
            raise KullanimHatasi("Uyarı kimliği ya da --hepsi ver (ikisi birlikte olmaz)")
    elif a.komut == "set-guncelle":
        if a.ad is None and a.butce is None:
            raise KullanimHatasi("Değiştirilecek bir şey yok: --ad ya da --butce ver")
        if a.butce is not None:
            a.butce = ("yok" if a.butce.strip().lower() == "yok" else _fiyat_coz(
                a.butce, "45000, 45.000,50 ya da kaldırmak için 'yok'",
                ad="--butce", secenek=True))
    elif a.komut == "sustur":
        a.gun = _sustur_gunu(a.gun)
    elif a.komut == "tara":
        if a.gunluk and (a.izleme or a.set is not None):
            raise KullanimHatasi("--gunluk, --izleme ya da --set ile birlikte verilmez")
        if a.sure is not None and not a.gunluk:
            raise KullanimHatasi("--sure yalnızca --gunluk ile kullanılır")


def _pozitif(s: str) -> int:
    try:
        n = int(s)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError("pozitif tam sayı olmalı")
    return n


# argparse yalnızca "-500" ve "-1.5" gibi yazımları eksi SAYI sayar; "-45.000,50"
# seçenek sanılır ve kullanıcı "argüman eksik" gibi alakasız bir hata görürdü.
# Türkçe tutar yazımı da sayı sayılsın ki `_fiyat_coz` açık mesajı versin.
# (Matcher argparse'ın belgelenmemiş bir özniteliğidir; bulunamazsa etkisizdir.)
_EKSI_TUTAR_DESENI = re.compile(r"^-\d[\d.,]*$")


def _eksi_tutari_secenek_sayma(parser: argparse.ArgumentParser) -> None:
    parser._negative_number_matcher = _EKSI_TUTAR_DESENI


def ayristirici() -> argparse.ArgumentParser:
    ortak = argparse.ArgumentParser(add_help=False)
    ortak.add_argument("--json", action="store_true", help="tek JSON belgesi bas")
    ortak.add_argument("--eposta", help=f"kullanıcı (yoksa {EPOSTA_ORTAM} ya da tek kullanıcı)")

    p = argparse.ArgumentParser(
        prog="python -m keepmoney.cli",
        description="keepmoney — terminalden fiyat takibi (yerel yönetici aracı, parola sormaz).")
    _eksi_tutari_secenek_sayma(p)
    alt = p.add_subparsers(dest="komut", required=True, metavar="KOMUT")

    def ekle(ad, islev, yardim):
        sp = alt.add_parser(ad, parents=[ortak], help=yardim, description=yardim)
        sp.set_defaults(islev=islev)
        _eksi_tutari_secenek_sayma(sp)
        return sp

    ekle("liste", k_liste, "izlemeleri listele")
    ekle("detay", k_detay, "tek izlemenin ayrıntısı").add_argument("izleme_id", type=int)
    sp = ekle("ekle", k_ekle, "yeni ürün izle")
    sp.add_argument("url")
    sp.add_argument("--hedef", metavar="FIYAT")
    sp = ekle("hedef", k_hedef, "hedef fiyatı ayarla ya da temizle ('yok')")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("fiyat", metavar="FIYAT|yok")
    sp = ekle("duraklat", k_duraklat, "izlemeleri duraklat (uyarı üretmez; ürünün "
              "başka aktif izlemesi yoksa taranmaz da)")
    sp.add_argument("izleme_idler", type=int, nargs="+", metavar="IZLEME_ID")
    sp = ekle("surdur", k_surdur, "duraklatılmış izlemeleri sürdür")
    sp.add_argument("izleme_idler", type=int, nargs="+", metavar="IZLEME_ID")
    sp = ekle("ek-maliyet", k_ek_maliyet, "kargo gibi ek maliyeti ayarla ya da "
              "kaldır ('yok'); hedef, acil fiyat ve set bütçesi ürün fiyatı + bu "
              "tutarla karşılaştırılır")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("tutar", metavar="TUTAR|yok")
    sp = ekle("aldim", k_aldim, "'aldım' işaretle: fiyat uyarısı durur, set "
              "toplamına ödenen fiyatla girer (FIYAT = ödediğin toplam, ek "
              "maliyet dahil; verilmezse güncel fiyat + ek maliyet)")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("fiyat", nargs="?", metavar="FIYAT")
    sp = ekle("vazgec", k_vazgec, "'aldım' işaretini kaldır (hedef ve ayarlar "
              "kalır)")
    sp.add_argument("izleme_id", type=int)
    sp = ekle("kaynak-onayla", k_kaynak_onayla,
              "kaynağın 'ürün değişmiş olabilir' / 'okuma yöntemi zayıfladı' "
              "işaretini kaldır (şimdiki başlık ve okuma yöntemi referans olur); "
              "--kaynak verilmezse işaretli tüm kaynaklar")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("--kaynak", type=int, metavar="ID")
    sp = ekle("sil", k_sil, "takipten çıkar")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("--evet", action="store_true", help="onay sorma")
    ekle("firsatlar", k_firsatlar, "iyi fiyattaki izlemeler")
    ekle("setler", k_setler, "setler ve bütçe durumu")
    ekle("karsilastir", k_karsilastir, "setin adaylarını fiyata göre sıralı "
         "tek tabloda karşılaştır").add_argument("set_id", type=int)
    sp = ekle("set-olustur", k_set_olustur, "yeni set kur (isteğe bağlı üyelerle)")
    sp.add_argument("ad")
    sp.add_argument("--butce", metavar="FIYAT")
    sp.add_argument("--izleme", type=int, nargs="+", metavar="ID")
    sp = ekle("set-ekle", k_set_ekle, "sete izleme ekle")
    sp.add_argument("set_id", type=int)
    sp.add_argument("izleme_idler", type=int, nargs="+", metavar="IZLEME_ID")
    sp = ekle("set-cikar", k_set_cikar, "izlemeyi setten çıkar (izleme silinmez)")
    sp.add_argument("set_id", type=int)
    sp.add_argument("izleme_idler", type=int, nargs="+", metavar="IZLEME_ID")
    sp = ekle("set-sil", k_set_sil, "seti sil (izlemeler kalır)")
    sp.add_argument("set_id", type=int)
    sp.add_argument("--evet", action="store_true", help="onay sorma")
    sp = ekle("uyarilar", k_uyarilar, "son uyarılar")
    sp.add_argument("--okunmamis", action="store_true")
    sp.add_argument("--limit", type=_uyari_limiti, default=uyari_svc.VARSAYILAN_LIMIT)
    sp.add_argument("--izleme", dest="izleme_id", type=int, metavar="ID",
                    help="yalnızca bu izlemenin uyarıları")
    sp.add_argument("--tur", nargs="+", choices=typing.get_args(semalar.UyariTuru),
                    metavar="TUR", help="yalnızca bu tür(ler): "
                    + ", ".join(typing.get_args(semalar.UyariTuru)))
    sp = ekle("uyari-okundu", k_uyari_okundu, "uyarıları okundu işaretle "
              "(--hepsi: okunmamışların hepsi)")
    sp.add_argument("uyari_idler", type=int, nargs="*", metavar="UYARI_ID")
    sp.add_argument("--hepsi", action="store_true")
    sp = ekle("set-guncelle", k_set_guncelle, "set adını ve/veya bütçesini "
              "değiştir (--butce yok: bütçeyi kaldır)")
    sp.add_argument("set_id", type=int)
    sp.add_argument("--ad")
    sp.add_argument("--butce", metavar="FIYAT|yok")
    sp = ekle("sustur", k_sustur, "izlemeyi GUN gün sustur (fiyat, set ve alım "
              "sonrası uyarısı üretilmez; tarama sürer) ya da susturmayı "
              "kaldır ('yok'); hedef değişirse susturma da kalkar")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("gun", metavar="GUN|yok")
    sp = ekle("kaynak-ara", k_kaynak_ara, "ürünü toplayıcıda (akakçe) ara, "
              "aday kaynakları listele; AĞA ÇIKAR, hiçbir şey yazmaz")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("--sorgu", metavar="METIN",
                    help="ürün adı yerine bununla ara (2-120 karakter)")
    sp = ekle("kaynak-ekle", k_kaynak_ekle, "seçilen adresi ürüne ikinci "
              "kaynak olarak bağla (otomatik eşleştirme yok)")
    sp.add_argument("izleme_id", type=int)
    sp.add_argument("url")
    sp = ekle("tara", k_tara, "tek tarama turu çalıştır, sonunda bekleyen uyarıları Telegram'a "
              "ilet (sessiz saatte ertelenenler bekler, bot token yoksa atlanır); "
              "--izleme/--set verilmezse TÜM hesapların sırası gelen ve en az bir "
              "aktif izlemesi olan ürünleri taranır; --izleme/--set duraklatılmış "
              "izlemenin ürününü de tarar")
    sp.add_argument("--izleme", type=int, nargs="+", metavar="ID")
    sp.add_argument("--set", type=int, metavar="SET_ID", help="setin üyelerini tara")
    sp.add_argument("--gunluk", action="store_true",
                    help="bugün (Türkiye günü) okunmamış aktif ürünleri tara (tüm "
                         "hesaplar); teyit bekleyen kaynağın ürünü en az "
                         f"{int(tarama_svc.TEYIT_ARASI.total_seconds() // 60)} dk "
                         "arayla yeniden okunur; --izleme/--set ile birlikte verilmez")
    sp.add_argument("--sure", type=_pozitif, metavar="DK",
                    help="--gunluk için süre sınırı (dakika): dolunca yeni ürüne "
                         "başlanmaz, kalanlar çıktıda listelenir")
    sp.add_argument("--limit", type=_pozitif, default=100)
    ekle("durum", k_durum, "sistem özeti")
    return p


def _utf8() -> None:
    for akis in (sys.stdout, sys.stderr):
        try:
            akis.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _yedekle(db: Session) -> None:
    """Günün yedeği; alınamazsa stderr'e TEK satır, komut yine çalışır.

    stdout'a hiçbir şey yazılmaz: `--json` çıktısı tek geçerli belge kalmalı."""
    sonuc = gunluk_yedek(db.get_bind().url)
    if sonuc.durum == "hata":
        print(f"Uyarı: günlük yedek alınamadı — {sonuc.sebep}", file=sys.stderr)


def _hata_yaz(a, e: Exception) -> int:
    """Hatayı yazar (`--json` ise stdout'a JSON, değilse stderr'e düz metin) ve
    çıkış kodunu döner: kullanım hatası 2, diğerleri 1."""
    mesaj = _hata_metni(e)
    if a.json:
        print(json.dumps({"hata": mesaj}, ensure_ascii=False))
    else:
        print(f"Hata: {mesaj}", file=sys.stderr)
    return 2 if isinstance(e, KullanimHatasi) else 1


def main(argv: list[str] | None = None, *,
         oturum_fabrikasi: Callable[[], Session] | None = None,
         cekici_fabrikasi: Callable[[], object] | None = None,
         saat: Callable[[], float] | None = None) -> int:
    _utf8()
    try:
        a = ayristirici().parse_args(argv)
    except SystemExit as e:                 # --help → 0, kullanım hatası → 2
        return e.code if isinstance(e.code, int) else 2

    if cekici_fabrikasi is None:
        from .cekici import HttpCekici
        cekici_fabrikasi = HttpCekici
    a.cekici_fabrikasi = cekici_fabrikasi
    # `tara --gunluk --sure` için geçen süre ölçüsü (saniye); testler sahte
    # saat verir, gerçek uyku olmasın.
    a.saat = saat or monotonic
    try:
        _argumanlari_dogrula(a)
    except CliHatasi as e:                  # oturum açılmadan, yedek alınmadan
        return _hata_yaz(a, e)
    if oturum_fabrikasi is None:
        from .db import SessionLocal
        oturum_fabrikasi = SessionLocal

    with oturum_fabrikasi() as db:
        if a.komut in YAZAN_KOMUTLAR:
            _yedekle(db)
        try:
            veri, metin = a.islev(db, a)
        except IS_HATALARI as e:
            db.rollback()
            return _hata_yaz(a, e)
    print(json.dumps(veri, ensure_ascii=False, indent=2) if a.json else metin)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
