"""Kimlik rotaları."""
from __future__ import annotations

from fastapi import (
    APIRouter,
    BackgroundTasks,
    HTTPException,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse

from ... import semalar
from ...ayarlar import ayarlar
from ...eposta import postaci
from ...guvenlik import jwt_uret
from ...servisler import kullanici as svc
from ...zaman import tr_bugun
from ..deps import DB, Kullanici, oturum_cerezi_sil, oturum_cerezi_yaz
from ..koruma import (
    dogrulama_gonderim_kontrol,
    giris_basarili,
    giris_basarisiz,
    giris_denemesi_kontrol,
    hesap_silme_basarili,
    hesap_silme_basarisiz,
    hesap_silme_kontrol,
    kayit_kontrol,
    sifirlama_kontrol,
)

router = APIRouter(prefix="/api/auth", tags=["kimlik"])


def _yanit(k) -> dict:
    return {
        "id": k.id,
        "email": k.email,
        "telegram_bagli": bool(k.telegram_chat_id),
        "eposta_dogrulandi": bool(k.eposta_dogrulandi),
        "created_at": k.created_at,
    }


@router.post("/kayit", response_model=semalar.KullaniciYaniti,
             status_code=status.HTTP_201_CREATED)
def kayit(istek: semalar.KayitIstegi, http: Request, arka: BackgroundTasks,
          db: DB):
    # Hesap açma spam'i: tek IP'den saatte sınırlı sayıda kayıt.
    kayit_kontrol(http)
    try:
        k = svc.kayit(db, istek.eposta, istek.parola)
    except svc.KimlikHatasi as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e

    # Doğrulama bağlantısı ARKA PLANDA gider: SMTP yavaşsa kullanıcı kayıt
    # ekranında beklemesin. E-posta ulaşmazsa yeniden istenebilir.
    token = svc.dogrulama_tokeni_uret(db, k)
    arka.add_task(_dogrulama_epostasi, k.email, token)
    return _yanit(k)


@router.post("/giris", response_model=semalar.TokenYaniti)
def giris(istek: semalar.GirisIstegi, http: Request, yanit: Response, db: DB):
    """Token'ı HEM httpOnly çerez olarak kurar HEM gövdede döner.

    Tarayıcı istemcisi gövdeyi yok sayar (token'a hiç dokunmaz); programatik
    istemciler gövdedeki token'ı Bearer olarak kullanır.
    """
    # Brute force freni — 401 dönmeden ÖNCE kontrol et.
    giris_denemesi_kontrol(http, istek.eposta)
    try:
        token = svc.giris(db, istek.eposta, istek.parola)
    except svc.KimlikHatasi as e:
        giris_basarisiz(http, istek.eposta)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, str(e),
            headers={"WWW-Authenticate": "Bearer"}) from e

    giris_basarili(http, istek.eposta)      # meşru kullanıcı cezalanmasın
    oturum_cerezi_yaz(yanit, token)
    return {"erisim_tokeni": token}


@router.post("/cikis", status_code=status.HTTP_204_NO_CONTENT)
def cikis(yanit: Response):
    """Çerezi siler. Token'ın kendisi süresi dolana kadar geçerli kalır —
    gerçek iptal için kara liste gerekir; kullanıcı sayısı anlamlı olunca
    eklenecek (şimdi kullanılmayan altyapı olurdu)."""
    oturum_cerezi_sil(yanit)


@router.get("/ben", response_model=semalar.KullaniciYaniti)
def ben(k: Kullanici):
    return _yanit(k)


@router.post("/telegram/baglanti", response_model=semalar.TelegramBaglamaYaniti)
def telegram_baglanti(k: Kullanici, db: DB):
    """Tek kullanımlık deep-link üretir. Kullanıcı chat ID kopyalamaz."""
    a = ayarlar()
    if not a.telegram_bot_token:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Sunucuda Telegram botu yapılandırılmamış")
    # Bot ADI token'dan türetilemez (token sayısal ID taşır), ayrı ayarlanır.
    # Sabit yazılıydı: başka adla kayıtlı bir bot kullanıldığında deep-link
    # yanlış hesaba gidiyor ve bağlama sessizce çalışmıyordu.
    baglanti, omur = svc.telegram_baglantisi(db, k, a.telegram_bot_adi)
    return {"baglanti": baglanti, "gecerlilik_dk": omur}


@router.delete("/telegram", status_code=status.HTTP_204_NO_CONTENT)
def telegram_kaldir(k: Kullanici, db: DB):
    svc.telegram_kaldir(db, k)


# ─────────────────── e-posta gönderim yardımcıları ───────────────────
#
# Metinler burada, rotanın yanında: gönderilen içerik API sözleşmesinin
# parçasıdır ve değiştiğinde rotayla birlikte gözden geçirilmelidir.


def _dogrulama_epostasi(alici: str, token: str) -> None:
    a = ayarlar()
    baglanti = f"{a.site_adresi.rstrip('/')}/eposta-dogrula?token={token}"
    postaci().gonder(
        alici,
        "KeepMoney — e-posta adresini doğrula",
        f"Merhaba,\n\n"
        f"KeepMoney hesabını doğrulamak için:\n{baglanti}\n\n"
        f"Bağlantı {a.eposta_dogrulama_omru_saat} saat geçerli.\n"
        f"Bu hesabı sen açmadıysan bu e-postayı yok sayabilirsin.\n",
    )


def _sifirlama_epostasi(alici: str, token: str) -> None:
    a = ayarlar()
    baglanti = f"{a.site_adresi.rstrip('/')}/parola-sifirla?token={token}"
    postaci().gonder(
        alici,
        "KeepMoney — parola sıfırlama",
        f"Merhaba,\n\n"
        f"Parolanı sıfırlamak için:\n{baglanti}\n\n"
        f"Bağlantı {a.parola_sifirlama_omru_dk} dakika geçerli ve yalnızca "
        f"bir kez kullanılabilir.\n"
        f"Bu isteği sen yapmadıysan hiçbir şey yapmana gerek yok — parolan "
        f"değişmedi.\n",
    )


# ─────────────────── parola sıfırlama ───────────────────


@router.post("/parola/sifirlama-iste", status_code=status.HTTP_202_ACCEPTED)
def parola_sifirlama_iste(istek: semalar.ParolaSifirlamaIstegi,
                          http: Request, arka: BackgroundTasks, db: DB):
    """Sıfırlama bağlantısı gönderir.

    HESAP SAYIMI SIZMASIN: e-posta kayıtlı olsa da olmasa da AYNI cevap
    döner. Farklı cevap vermek, saldırgana hangi adreslerin sistemde
    olduğunu söyler ve o liste kimlik avı için doğrudan kullanılır.

    Hız sınırı ayrıca gerekli: bu uç kimlik doğrulaması istemiyor ve
    sınırsız bırakılırsa bir hesabın kutusuna e-posta bombardımanı
    yapılabilir.
    """
    sifirlama_kontrol(http, istek.eposta)
    sonuc = svc.parola_sifirlama_iste(db, istek.eposta)
    if sonuc is not None:
        k, token = sonuc
        arka.add_task(_sifirlama_epostasi, k.email, token)
    return {"durum": "Bu adres kayıtlıysa sıfırlama bağlantısı gönderildi"}


@router.post("/parola/sifirla", response_model=semalar.KullaniciYaniti)
def parola_sifirla(istek: semalar.ParolaSifirlamaUygulaIstegi,
                   yanit: Response, db: DB):
    """Token'ı harcar, parolayı değiştirir ve kullanıcıyı oturum açtırır."""
    try:
        k = svc.parola_sifirla(db, istek.token, istek.parola)
    except svc.KimlikHatasi as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e

    # Sıfırlamadan sonra doğrudan oturum: kullanıcı yeni parolayı bir daha
    # yazmak zorunda kalmasın.
    # Sayaç yeni artmış durumda; token ONUNLA üretilmeli, yoksa
    # kullanıcı parolasını sıfırlar sıfırlamaz kendi oturumu düşer.
    oturum_cerezi_yaz(yanit, jwt_uret(k.id, k.oturum_surumu or 0))
    return _yanit(k)


# ─────────────────── e-posta doğrulama ───────────────────


@router.post("/eposta/dogrula", response_model=semalar.KullaniciYaniti)
def eposta_dogrula(istek: semalar.TokenIstegi, db: DB):
    try:
        return _yanit(svc.epostayi_dogrula(db, istek.token))
    except svc.KimlikHatasi as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.post("/eposta/dogrulama-gonder", status_code=status.HTTP_202_ACCEPTED)
def dogrulama_yeniden_gonder(k: Kullanici, arka: BackgroundTasks, db: DB):
    """Doğrulama e-postası ulaşmadıysa yeniden ister. Oturum gerektirir.

    Kullanıcı başına saatte sınırlı (bkz. koruma.DOGRULAMA_LIMITI): sınırsız
    bırakıldığında 15 çağrı 15 e-posta demekti — SMTP kotası ve gönderen
    itibarı oturumu olan herkesin elindeydi (ÖLÇÜLDÜ)."""
    if k.eposta_dogrulandi:
        return {"durum": "Adres zaten doğrulanmış"}
    dogrulama_gonderim_kontrol(k.id)
    token = svc.dogrulama_tokeni_uret(db, k)
    arka.add_task(_dogrulama_epostasi, k.email, token)
    return {"durum": "Doğrulama bağlantısı gönderildi"}


# ─────────────────── veri dışa aktarma (KVKK) ───────────────────


@router.get("/verilerim")
def verilerim(k: Kullanici, db: DB):
    """Kullanıcının kendisiyle ilgili sakladığımız her şey — tek JSON.

    KVKK m.11 erişme ve taşınabilirlik haklarının teknik karşılığı. Silme
    hakkı (`DELETE /hesap`) zaten vardı, erişme hakkının karşılığı yoktu.

    `Content-Disposition: attachment`: tarayıcı sekmede JSON göstermek
    yerine indirsin — bu bir dosya, bir API cevabı değil.

    `no-store`: kişisel verinin tamamı tek yanıtta; ara belleklerde ve
    tarayıcı disk önbelleğinde kalmasının hiçbir faydası yok.
    """
    veri = svc.kisisel_verileri_disa_aktar(db, k)
    ad = f"keepmoney-verilerim-{tr_bugun().isoformat()}.json"
    return JSONResponse(
        content=veri,
        headers={"Content-Disposition": f'attachment; filename="{ad}"',
                 "Cache-Control": "no-store"},
    )


# ─────────────────── hesap silme (KVKK) ───────────────────


@router.delete("/hesap", status_code=status.HTTP_204_NO_CONTENT)
def hesabi_sil(istek: semalar.HesapSilmeIstegi, yanit: Response,
               k: Kullanici, db: DB):
    """Hesabı ve kişisel verileri siler (KVKK/GDPR: silme hakkı).

    Küresel fiyat geçmişi SİLİNMEZ — kişisel veri değildir ve diğer
    kullanıcıların hafızasıdır (bkz. servis katmanı).

    Parola denemesi giriş freniyle aynı limitte frenlenir (anahtar:
    kullanıcı kimliği) — oturumu ele geçiren biri burada sınırsız parola
    deneyemesin. Kontrol 403 dönmeden ÖNCE yapılır.
    """
    hesap_silme_kontrol(k.id)
    kullanici_id = k.id
    try:
        svc.hesabi_sil(db, k, istek.parola)
    except svc.KimlikHatasi as e:
        hesap_silme_basarisiz(kullanici_id)
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e)) from e
    hesap_silme_basarili(kullanici_id)
    oturum_cerezi_sil(yanit)
