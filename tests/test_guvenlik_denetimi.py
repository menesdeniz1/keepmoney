"""Canlı kod denetiminde ÖLÇÜLEREK bulunan üç açığın testleri.

Üçü de "belgede doğru yazıyordu ama kod öyle davranmıyordu" türünden.
Her testin başındaki not, açığın nasıl ölçüldüğünü söylüyor — bu dosyanın
değeri, bir daha aynı yere düşülmemesi.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney.api.app import uygulama_olustur
from keepmoney.ayarlar import ayarlar
from keepmoney.db import get_db
from keepmoney.models import User
from keepmoney.servisler import kullanici as ksvc


@pytest.fixture
def oturum_fabrikasi(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def istemci(oturum_fabrikasi):
    app = uygulama_olustur()

    def test_db():
        db = oturum_fabrikasi()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(oturum_fabrikasi):
    s = oturum_fabrikasi()
    yield s
    s.close()


@pytest.fixture
def ayar_sifirla():
    """`ayarlar()` lru_cache'li; test içinde değiştirilen ortam değişkeni
    ancak önbellek temizlenirse görülür."""
    ayarlar.cache_clear()
    yield
    ayarlar.cache_clear()


def kayit_ol(istemci, eposta="a@ornek.com", parola="parola1234") -> dict:
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": parola})
    y = istemci.post("/api/auth/giris",
                     json={"eposta": eposta, "parola": parola})
    return {"Authorization": f"Bearer {y.json()['erisim_tokeni']}"}


# ══════════ 1. X-Forwarded-For ile hız sınırı atlatma ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): her istekte farklı bir XFF başlığıyla 40
# başarısız giriş denemesinin 40'ı da 401 döndü, tek bir 429 çıkmadı —
# limit 8 iken. `istemci_ip` başlığı KOŞULSUZ kullanıyordu, oysa başlığı
# istemcinin kendisi yazabilir. `compose.yaml` de konteynerin 8000'ini
# doğrudan yayınlıyor: "önünde başlığı ezen bir vekil var" varsayımı
# hiçbir yerde kurulu değildi.

def test_sahte_xff_hiz_sinirini_atlatamiyor(istemci):
    """Asıl regresyon testi: vekil TANIMLI DEĞİLKEN başlık yok sayılmalı."""
    istemci.post("/api/auth/kayit",
                 json={"eposta": "kurban@ornek.com", "parola": "parola1234"})

    kodlar = []
    for i in range(20):
        y = istemci.post("/api/auth/giris",
                         json={"eposta": "kurban@ornek.com",
                               "parola": f"yanlis{i}"},
                         headers={"X-Forwarded-For": f"10.0.{i // 256}.{i % 256}"})
        kodlar.append(y.status_code)

    assert 429 in kodlar, (
        "sahte X-Forwarded-For ile hız sınırı atlatılabiliyor: "
        f"{kodlar.count(401)} deneme 401 döndü, hiç 429 yok")


def test_vekil_tanimsizken_xff_yok_sayiliyor(istemci):
    """Aynı kullanıcı, farklı XFF: hepsi AYNI kovaya düşmeli."""
    from keepmoney.api.koruma import sinirlayicilar

    istemci.post("/api/auth/kayit",
                 json={"eposta": "k2@ornek.com", "parola": "parola1234"})
    for i in range(ayarlar().giris_limiti):
        istemci.post("/api/auth/giris",
                     json={"eposta": "k2@ornek.com", "parola": f"x{i}"},
                     headers={"X-Forwarded-For": f"203.0.113.{i}"})

    y = istemci.post("/api/auth/giris",
                     json={"eposta": "k2@ornek.com", "parola": "baska"},
                     headers={"X-Forwarded-For": "198.51.100.7"})
    assert y.status_code == 429
    sinirlayicilar.sifirla()


def test_guvenilen_vekil_arkasinda_xff_kullaniliyor(monkeypatch, ayar_sifirla):
    """Ters vekil arkasında başlık GEREKLİ: kullanılmazsa tüm istekler
    vekilin IP'sinden geliyormuş gibi görünür ve IP başına sayan limitler
    (kayıt) tüm kullanıcılar için tek kovaya düşer."""
    from starlette.datastructures import Headers

    from keepmoney.api.koruma import istemci_ip

    monkeypatch.setenv("KEEPMONEY_GUVENILEN_VEKILLER", "10.0.0.0/8")
    ayarlar.cache_clear()

    class SahteIstek:
        def __init__(self, es, xff):
            self.client = type("C", (), {"host": es})()
            self.headers = Headers({"x-forwarded-for": xff} if xff else {})

    # Vekil güvenilir → zincirdeki gerçek istemci alınır.
    assert istemci_ip(SahteIstek("10.0.0.1", "203.0.113.9")) == "203.0.113.9"
    # Vekil güvenilir DEĞİL → başlık yok sayılır, bağlanan adres kullanılır.
    assert istemci_ip(SahteIstek("203.0.113.9", "1.2.3.4")) == "203.0.113.9"


def test_xff_zinciri_SAGDAN_yurunuyor(monkeypatch, ayar_sifirla):
    """Zincirin SOL ucunu istemci uydurabilir; sağ uç bizim vekilimizin
    YAZDIĞI değerdir. Soldan almak, atlatmayı geri getirirdi."""
    from starlette.datastructures import Headers

    from keepmoney.api.koruma import istemci_ip

    monkeypatch.setenv("KEEPMONEY_GUVENILEN_VEKILLER", "10.0.0.0/8")
    ayarlar.cache_clear()

    class SahteIstek:
        client = type("C", (), {"host": "10.0.0.1"})()
        # Saldırgan "1.1.1.1" yazdı; vekilimiz gerçek adresi (203.0.113.9)
        # sağa ekledi. Doğru cevap sağdaki güvenilmeyen ilk adres.
        headers = Headers({"x-forwarded-for": "1.1.1.1, 203.0.113.9, 10.0.0.2"})

    assert istemci_ip(SahteIstek()) == "203.0.113.9"


def test_bozuk_vekil_tanimi_acilista_patliyor(monkeypatch, ayar_sifirla):
    """Sessizce atlansaydı: limit çalışıyor görünür, yanlış anahtarla sayar."""
    monkeypatch.setenv("KEEPMONEY_GUVENILEN_VEKILLER", "10.0.0.0/33")
    ayarlar.cache_clear()
    with pytest.raises(RuntimeError, match="GUVENILEN_VEKILLER"):
        ayarlar()


# ══════════ 2. Parola değişince oturumlar düşmüyordu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): parola sıfırlandıktan sonra ESKİ token
# `/api/auth/ben`den 200 almaya devam ediyordu. Yani hesabı ele geçirilmiş
# kullanıcının parolasını değiştirmesi saldırganı DIŞARI ATMIYORDU — oysa
# insanların bu işlemden beklediği tam olarak budur (OWASP ASVS 3.3.x).

def test_parola_sifirlaninca_eski_oturum_dusuyor(istemci, db):
    basliklar = kayit_ol(istemci, "kurban@ornek.com", "eskiparola1")
    assert istemci.get("/api/auth/ben", headers=basliklar).status_code == 200

    sonuc = ksvc.parola_sifirlama_iste(db, "kurban@ornek.com")
    assert sonuc is not None
    ksvc.parola_sifirla(db, sonuc[1], "yeniparola9")

    y = istemci.get("/api/auth/ben", headers=basliklar)
    assert y.status_code == 401, (
        "parola değişti ama eski token hâlâ geçerli — sıfırlama saldırganı "
        "dışarı atmıyor")


def test_sifirlamadan_sonra_verilen_oturum_calisiyor(istemci, db):
    """Sayacın KENDİ kullanıcısını dışarı atmaması da bir kabul ölçütü:
    sıfırlama ucu, sayaç artırıldıktan SONRA yeni sürümle token üretmeli.
    Eski sürümle üretseydi kullanıcı parolasını değiştirir değiştirmez
    kendi oturumu düşerdi."""
    istemci.post("/api/auth/kayit",
                 json={"eposta": "k3@ornek.com", "parola": "eskiparola1"})
    sonuc = ksvc.parola_sifirlama_iste(db, "k3@ornek.com")
    assert sonuc is not None

    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": sonuc[1], "parola": "yeniparola9"})
    assert y.status_code == 200
    # Uç çerezi kurdu; TestClient onu taşır.
    assert istemci.get("/api/auth/ben").status_code == 200


def test_parola_degismemis_kullanicinin_oturumu_dusmuyor(istemci):
    """Sayaç 0 = "hiç parola değiştirilmemiş". Göç kimsenin oturumunu
    kapatmamalı."""
    basliklar = kayit_ol(istemci, "k4@ornek.com")
    assert istemci.get("/api/auth/ben", headers=basliklar).status_code == 200


def test_ver_tasimayan_eski_token_gocten_sonra_calisiyor(istemci, db):
    """Bu değişiklik dağıtıldığı gün kimsenin oturumu düşmemeli: `ver`
    taşımayan token 0 sayılır ve sayaç da 0'dan başlar."""
    import jwt as pyjwt

    kayit_ol(istemci, "k5@ornek.com")
    k = db.query(User).filter(User.email == "k5@ornek.com").one()
    a = ayarlar()
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi
    eski = pyjwt.encode(
        {"sub": str(k.id), "iat": utc_simdi(),
         "exp": utc_simdi() + timedelta(days=1)},
        a.jwt_gizli_anahtar, algorithm=a.jwt_algoritma)
    y = istemci.get("/api/auth/ben",
                    headers={"Authorization": f"Bearer {eski}"})
    assert y.status_code == 200


def test_ver_tasimayan_token_sifirlamadan_sonra_dusuyor(istemci, db):
    """Ama muafiyet KALICI DEĞİL: ilk sıfırlamada sayaç 1 olur ve `ver`
    taşımayan token tam o anda geçersizleşir. Aksi hâlde 0-muafiyeti
    kontrolü baştan etkisiz kılardı."""
    from datetime import timedelta

    import jwt as pyjwt

    from keepmoney.zaman import utc_simdi

    kayit_ol(istemci, "k6@ornek.com")
    k = db.query(User).filter(User.email == "k6@ornek.com").one()
    a = ayarlar()
    eski = pyjwt.encode(
        {"sub": str(k.id), "iat": utc_simdi(),
         "exp": utc_simdi() + timedelta(days=1)},
        a.jwt_gizli_anahtar, algorithm=a.jwt_algoritma)
    assert istemci.get("/api/auth/ben",
                       headers={"Authorization": f"Bearer {eski}"}).status_code == 200

    sonuc = ksvc.parola_sifirlama_iste(db, "k6@ornek.com")
    assert sonuc is not None
    ksvc.parola_sifirla(db, sonuc[1], "yeniparola9")

    assert istemci.get("/api/auth/ben",
                       headers={"Authorization": f"Bearer {eski}"}).status_code == 401


def test_iki_kez_sifirlama_ilk_sifirlamanin_oturumunu_da_dusuruyor(istemci, db):
    """Sayaç monoton artıyor: her sıfırlama bir öncekinin verdiği oturumu da
    kapatır. Zaman damgası yaklaşımında bu, saat çözünürlüğüne bağlıydı."""
    istemci.post("/api/auth/kayit",
                 json={"eposta": "k7@ornek.com", "parola": "parola1234"})
    for _ in range(2):
        sonuc = ksvc.parola_sifirlama_iste(db, "k7@ornek.com")
        k = ksvc.parola_sifirla(db, sonuc[1], "parola1234")
    assert k.oturum_surumu == 2


# ══════════ Parola sınırı KARAKTER değil BAYT ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): şema 72 KARAKTER sayıyordu, `parola_hashle`
# 72 BAYTta `ParolaCokUzun` fırlatıyordu ve bunu kimse yakalamıyordu. 40 adet
# 'ş' (40 karakter, 80 bayt) ile kayıt → 500.

_UZUN_TURKCE_PAROLA = "ş" * 40          # 40 karakter, 80 bayt


def test_80_baytlik_turkce_parolayla_kayit_422(istemci):
    assert len(_UZUN_TURKCE_PAROLA.encode("utf-8")) == 80
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "uzun@ornek.com",
                           "parola": _UZUN_TURKCE_PAROLA})
    assert y.status_code == 422, f"{y.status_code}: {y.text}"
    assert "bayt" in y.text


def test_72_baytlik_turkce_parola_kabul_ediliyor(istemci):
    """Sınır tam 72 bayt: 36 'ş' geçer, bir fazlası değil."""
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "sinir@ornek.com", "parola": "ş" * 36})
    assert y.status_code in (200, 201), f"{y.status_code}: {y.text}"


def test_80_baytlik_turkce_parolayla_sifirlama_422(istemci, db):
    istemci.post("/api/auth/kayit",
                 json={"eposta": "s8@ornek.com", "parola": "parola1234"})
    sonuc = ksvc.parola_sifirlama_iste(db, "s8@ornek.com")
    assert sonuc is not None
    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": sonuc[1], "parola": _UZUN_TURKCE_PAROLA})
    assert y.status_code == 422, f"{y.status_code}: {y.text}"


def test_80_baytlik_turkce_parolayla_giris_500_vermiyor(istemci):
    """Doğrulayan şemalar: `parola_dogrula` 72 baytı aşan girdide False
    döndüğü için sıradan bir yanlış parola gibi 401 alınır."""
    istemci.post("/api/auth/kayit",
                 json={"eposta": "g8@ornek.com", "parola": "parola1234"})
    y = istemci.post("/api/auth/giris",
                     json={"eposta": "g8@ornek.com",
                           "parola": _UZUN_TURKCE_PAROLA})
    assert y.status_code == 401


# ══════════ 3. /metrics kimliksiz açıktı ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): token'sız `GET /metrics` 200 döndü. Sızan şey
# parola değil ama keşif bilgisi: hangi uçlar var, hangi hızda çağrılıyor,
# hata oranı, hangi mağazalardan fiyat okunabiliyor.

def test_gelistirmede_metrics_acik(istemci):
    """Yerelde pano kurmak kolay kalsın — ortam 'test'."""
    assert istemci.get("/metrics").status_code == 200


def test_token_tanimliysa_metrics_token_istiyor(istemci, monkeypatch,
                                                ayar_sifirla):
    monkeypatch.setenv("KEEPMONEY_METRIK_TOKENI", "m-gizli-token-123456")
    ayarlar.cache_clear()

    assert istemci.get("/metrics").status_code == 404
    assert istemci.get("/metrics",
                       headers={"Authorization": "Bearer yanlis"}
                       ).status_code == 404
    y = istemci.get("/metrics",
                    headers={"Authorization": "Bearer m-gizli-token-123456"})
    assert y.status_code == 200
    assert b"keepmoney_http_istek_toplam" in y.content


def test_ascii_disi_metrics_tokeni_500_degil_404(istemci, monkeypatch,
                                                ayar_sifirla):
    """ÖLÇÜLDÜ (düzeltmeden önce): başlıkta `é` gibi ASCII dışı bir karakter
    gelince `secrets.compare_digest(str, str)` TypeError fırlatıp 500
    döndürüyordu. Yanlış token yanlış token'dır: diğerleri gibi 404."""
    monkeypatch.setenv("KEEPMONEY_METRIK_TOKENI", "m-gizli-token-123456")
    ayarlar.cache_clear()

    # httpx str başlığı ASCII'ye zorluyor; ham bayt verip sunucuya ASCII
    # dışı başlık ulaştırıyoruz (Starlette latin-1 çözer → 'Ã©').
    y = istemci.get("/metrics",
                    headers={"Authorization": "Bearer é".encode()})
    assert y.status_code == 404
    y = istemci.get("/metrics",
                    headers={"Authorization": "Bearer ş".encode()})
    assert y.status_code == 404


def test_uretimde_tokensiz_metrics_kapali(istemci, monkeypatch, ayar_sifirla):
    """Açık bırakmaktansa kapalı. Operatör açılışta uyarılıyor."""
    monkeypatch.setenv("KEEPMONEY_ORTAM", "uretim")
    monkeypatch.setenv("KEEPMONEY_METRIK_TOKENI", "")
    monkeypatch.setenv("KEEPMONEY_CORS_KAYNAKLARI", "https://ornek.test")
    ayarlar.cache_clear()

    assert istemci.get("/metrics").status_code == 404


def test_saglik_ucu_her_zaman_acik(istemci):
    """Yük dengeleyici token taşımaz; sağlık ucu korumaya girmemeli."""
    assert istemci.get("/saglik").status_code == 200


# ══════════ 4. Parola sıfırlama token'ı loga sızıyordu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): `KEEPMONEY_ORTAM=uretim` + SMTP tanımsızken
# `postaci()` geliştirme postacısına düşüyor ve e-posta GÖVDESİNİ loga
# yazıyordu — gövde sıfırlama bağlantısını, bağlantı da ham token'ı taşır.
#
# Token'lar veritabanında HASH'Lİ saklanıyor (guvenlik.token_hashle) tam da
# "yedek sızarsa hesap devralınmasın" diye. Ham token'ı loga yazmak o
# korumayı anlamsız kılıyordu, üstelik daha geniş erişimli bir yere: loglar
# çoğu kurulumda merkezî toplayıcıya akar.
#
# Bu yapılandırma yalnızca UYARI veriyor, açılışı ENGELLEMİYOR — yani
# gerçekten oluşabilir.

def _postaci_loglari(monkeypatch, ortam: str) -> list[tuple[str, dict]]:
    from keepmoney import eposta

    monkeypatch.setenv("KEEPMONEY_ORTAM", ortam)
    monkeypatch.setenv("KEEPMONEY_SMTP_SUNUCU", "")
    if ortam == "uretim":
        monkeypatch.setenv("KEEPMONEY_CORS_KAYNAKLARI", "https://ornek.test")
    ayarlar.cache_clear()

    kayit: list[tuple[str, dict]] = []

    class Yakala:
        def info(self, olay, **kw):
            kayit.append((olay, kw))

        def warning(self, olay, **kw):
            kayit.append((olay, kw))

    monkeypatch.setattr(eposta, "logger", Yakala())
    eposta.postaci().gonder(
        "kurban@ornek.com", "Parola sıfırlama",
        "Bağlantı:\nhttps://site/parola-sifirla?token=GIZLI_TOKEN_123")
    return kayit


def test_uretimde_sifirlama_tokeni_loga_YAZILMIYOR(monkeypatch, ayar_sifirla):
    kayit = _postaci_loglari(monkeypatch, "uretim")
    assert kayit, "eksik yapılandırma en azından loglanmalı"
    assert not any("GIZLI_TOKEN_123" in str(kw) for _, kw in kayit), (
        "parola sıfırlama token'ı düz metin olarak loga yazıldı — "
        "log erişimi olan herkes hesabı devralabilir")
    assert not any("govde" in kw for _, kw in kayit), "gövde loglanmamalı"


def test_uretimde_gonderilemeyen_eposta_BASARILI_sayilmiyor(monkeypatch,
                                                            ayar_sifirla):
    """`True` dönmek "gönderildi" demektir; gönderilmedi."""
    from keepmoney import eposta

    monkeypatch.setenv("KEEPMONEY_ORTAM", "uretim")
    monkeypatch.setenv("KEEPMONEY_SMTP_SUNUCU", "")
    monkeypatch.setenv("KEEPMONEY_CORS_KAYNAKLARI", "https://ornek.test")
    ayarlar.cache_clear()
    assert eposta.postaci().gonder("a@b.c", "k", "g") is False


def test_gelistirmede_baglanti_HALA_loglaniyor(monkeypatch, ayar_sifirla):
    """Geliştirme kolaylığı KORUNMALI: SMTP kurmadan akışı denemenin tek
    yolu log satırındaki bağlantı."""
    kayit = _postaci_loglari(monkeypatch, "gelistirme")
    assert any("GIZLI_TOKEN_123" in str(kw) for _, kw in kayit)


# ══════════ 5. Sağlık ucu DB düşükken "sağlıklı" diyordu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): veritabanı erişilemezken `/saglik` gövdesinde
# `"veritabani": "erisilemiyor"` yazıyor ama HTTP **200** dönüyordu.
# Gövdeye bakan yok: Dockerfile'ın `curl -fsS`i, yük dengeleyici ve k8s
# probe'u yalnızca HTTP durumuna bakar. Yani hiçbir isteğe cevap veremeyen
# bir instance "sağlıklı" sayılıp trafik almaya devam ederdi — bu ucun var
# oluş sebebi tam olarak bunu önlemek.

class _OluOturum:
    def execute(self, *a, **k):
        raise RuntimeError("veritabanına erişilemiyor")

    def close(self):
        pass


@pytest.fixture
def db_kesintili(oturum_fabrikasi):
    """DB'yi düşürüp geri getirebilen uygulama."""
    from keepmoney.api.app import uygulama_olustur

    kesinti = {"var": False}
    app = uygulama_olustur()

    def test_db():
        if kesinti["var"]:
            yield _OluOturum()
            return
        d = oturum_fabrikasi()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c, kesinti


def test_saglik_db_dusukken_503_donuyor(db_kesintili):
    c, kesinti = db_kesintili
    assert c.get("/saglik").status_code == 200

    kesinti["var"] = True
    y = c.get("/saglik")
    assert y.status_code == 503, (
        "DB erişilemezken 200 dönüyor — Docker healthcheck ve yük "
        "dengeleyici bu instance'ı sağlıklı sayıp trafik yollamaya devam eder")
    assert y.json()["veritabani"] == "erisilemiyor"
    assert y.json()["durum"] == "bozuk"


def test_saglik_db_donunce_yeniden_200(db_kesintili):
    """Kalıcı bozuk kalmamalı: kesinti bitince uç normale dönmeli, yoksa
    yük dengeleyici düzelen instance'ı geri almaz."""
    c, kesinti = db_kesintili
    kesinti["var"] = True
    assert c.get("/saglik").status_code == 503
    kesinti["var"] = False
    y = c.get("/saglik")
    assert y.status_code == 200
    assert y.json()["veritabani"] == "ayakta"


def test_saglik_govdesi_503te_de_sebebi_soyluyor(db_kesintili):
    """503'ün sebebini söyleyen tek şey gövde; boş bir 503 teşhis
    edilemez."""
    c, kesinti = db_kesintili
    kesinti["var"] = True
    d = c.get("/saglik").json()
    assert set(d) == {"durum", "veritabani", "ortam"}


# ══════════ 6. Giriş/sıfırlama freni: dağıtık deneme ve püskürtme ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): anahtar yalnızca `IP|eposta` idi. Yorum
# "birçok IP'den tek hesaba saldırıyı da yavaşlatır" diyordu ama her IP ayrı
# kovaya düştüğü için dağıtık deneme SINIRSIZDI; tek IP de binlerce farklı
# e-postaya 8'er deneme yapabiliyordu (parola püskürtme).

class _SahteIstek:
    """`istemci_ip` için en küçük istek: yalnızca bağlanan adres."""

    def __init__(self, ip: str):
        from starlette.datastructures import Headers

        self.client = type("C", (), {"host": ip})()
        self.headers = Headers({})


def _429_mu(fn, *a) -> bool:
    from fastapi import HTTPException

    try:
        fn(*a)
    except HTTPException as e:
        return e.status_code == 429
    return False


def test_bircok_ipden_tek_hesaba_deneme_frenleniyor():
    from keepmoney.api import koruma

    limit = ayarlar().giris_limiti * koruma.HESAP_KOVASI_KATSAYISI
    for i in range(limit):
        istek = _SahteIstek(f"10.1.{i // 256}.{i % 256}")
        assert not _429_mu(koruma.giris_denemesi_kontrol, istek, "kurban@ornek.com")
        koruma.giris_basarisiz(istek, "kurban@ornek.com")

    assert _429_mu(koruma.giris_denemesi_kontrol,
                   _SahteIstek("198.51.100.200"), "KURBAN@ornek.com"), (
        "her deneme farklı IP'den gelince hesap başına fren yok")


def test_tek_ipden_parola_puskurtme_frenleniyor():
    from keepmoney.api import koruma

    istek = _SahteIstek("203.0.113.50")
    limit = ayarlar().giris_limiti * koruma.IP_KOVASI_KATSAYISI
    for i in range(limit):
        assert not _429_mu(koruma.giris_denemesi_kontrol, istek, f"h{i}@ornek.com")
        koruma.giris_basarisiz(istek, f"h{i}@ornek.com")

    assert _429_mu(koruma.giris_denemesi_kontrol, istek, "yeni@ornek.com"), (
        "tek IP her denemede farklı hesaba giderek frenden kaçıyor")


def test_basarili_giris_yalniz_kendi_bilesik_kovasini_sifirlar():
    """Bir IP'den doğru parola, başka IP'lerden gelen denemelerin hesap
    kovasını SİLMEMELİ — yoksa saldırgan, kurbanın girişini bekleyerek
    dağıtık denemenin sayacını temizletmiş olurdu."""
    from keepmoney.api import koruma

    limit = ayarlar().giris_limiti * koruma.HESAP_KOVASI_KATSAYISI
    for i in range(limit):
        koruma.giris_basarisiz(_SahteIstek(f"10.2.0.{i}"), "k@ornek.com")
    koruma.giris_basarili(_SahteIstek("10.2.0.0"), "k@ornek.com")
    assert _429_mu(koruma.giris_denemesi_kontrol,
                   _SahteIstek("10.9.9.9"), "k@ornek.com")


def test_sifirlama_istegi_bircok_ipden_tek_adrese_frenleniyor():
    """E-posta bombardımanı: her istek farklı IP'den gelse bile tek kutuya
    sınırsız bağlantı gönderilmemeli."""
    from keepmoney.api import koruma

    limit = ayarlar().sifirlama_limiti * koruma.HESAP_KOVASI_KATSAYISI
    for i in range(limit):
        assert not _429_mu(koruma.sifirlama_kontrol,
                           _SahteIstek(f"10.3.0.{i}"), "kutu@ornek.com")
    assert _429_mu(koruma.sifirlama_kontrol,
                   _SahteIstek("10.3.1.1"), "kutu@ornek.com")


def test_sifirlama_istegi_tek_ipden_bircok_adrese_frenleniyor():
    from keepmoney.api import koruma

    istek = _SahteIstek("203.0.113.60")
    limit = ayarlar().sifirlama_limiti * koruma.IP_KOVASI_KATSAYISI
    for i in range(limit):
        assert not _429_mu(koruma.sifirlama_kontrol, istek, f"s{i}@ornek.com")
    assert _429_mu(koruma.sifirlama_kontrol, istek, "son@ornek.com")


# ══════════ 7. Hız sınırlayıcı belleği sınırsız büyüyordu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): `defaultdict` yüzünden yalnızca `asildi_mi`
# bile kayıt açıyordu ve boşalan kuyruk hiç silinmiyordu — 100.000 farklı
# e-postayla gelen kimliksiz istek 100.000 kalıcı kayıt bırakıyordu.

@pytest.fixture
def sahte_saat(monkeypatch):
    from types import SimpleNamespace

    from keepmoney.api import koruma

    an = [1000.0]
    monkeypatch.setattr(koruma, "time", SimpleNamespace(monotonic=lambda: an[0]))
    return an


def test_kontrol_anahtar_olusturmuyor():
    from keepmoney.api.koruma import HizSinirlayici

    s = HizSinirlayici(3, 60)
    for i in range(1000):
        assert s.asildi_mi(f"yok{i}") is False
    assert len(s._olaylar) == 0


def test_bosalan_kuyruk_siliniyor(sahte_saat):
    from keepmoney.api.koruma import HizSinirlayici

    s = HizSinirlayici(3, 60)
    s.kaydet("a")
    sahte_saat[0] += 61
    assert s.asildi_mi("a") is False
    assert "a" not in s._olaylar


def test_anahtar_sayisi_ust_sinirli(sahte_saat):
    from keepmoney.api.koruma import HizSinirlayici

    s = HizSinirlayici(3, 60, azami_anahtar=100)
    for i in range(1000):
        s.kaydet(f"k{i}")
    assert len(s._olaylar) <= 100
    # Doluyken EN ESKİ atılır, en yeni korunur.
    assert "k999" in s._olaylar
    assert "k0" not in s._olaylar


def test_dolunca_once_suresi_dolanlar_supuruluyor(sahte_saat):
    from keepmoney.api.koruma import HizSinirlayici

    s = HizSinirlayici(3, 60, azami_anahtar=100)
    for i in range(100):
        s.kaydet(f"eski{i}")
    sahte_saat[0] += 30
    s.kaydet("taze")               # dolu, süresi dolan yok → en eski atılır
    assert "taze" in s._olaylar and "eski0" not in s._olaylar
    sahte_saat[0] += 31            # eskilerin hepsi pencere dışında
    s.kaydet("yeni")
    assert set(s._olaylar) == {"taze", "yeni"}


# ══════════ 8. Olmayan kullanıcıda bcrypt çalışmıyordu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): var olan hesaba yanlış parola ≈187 ms, olmayan
# hesaba ≈4 ms. Aynı hata mesajına rağmen süre farkı hesabın varlığını
# söylüyordu (zamanlama ile hesap numaralandırma).

def test_olmayan_kullanicida_da_parola_dogrulaniyor(db, monkeypatch):
    cagrilar = []
    gercek = ksvc.parola_dogrula

    def casus(parola, hash_):
        cagrilar.append(hash_)
        return gercek(parola, hash_)

    monkeypatch.setattr(ksvc, "parola_dogrula", casus)
    with pytest.raises(ksvc.KimlikHatasi, match="E-posta veya parola hatalı"):
        ksvc.giris(db, "hic-olmayan@ornek.com", "parola1234")
    assert cagrilar == [ksvc._SAHTE_HASH], (
        "kullanıcı yokken bcrypt çalışmadı — süre farkı hesabı ele veriyor")


# conftest.py testlerde bcrypt maliyetini düşürür (hız). Aşağıdaki iki test o
# kısayolun iki ucunu tutar: üretim maliyeti düşmedi, ve sahte hash gerçek
# hash'lerle aynı maliyette kaldı (yoksa yukarıdaki süre eşitliği bozulur).

def test_uretimde_bcrypt_maliyeti_dusmedi(monkeypatch):
    import bcrypt

    from keepmoney import guvenlik
    from tests.conftest import BCRYPT_ASIL_GENSALT

    monkeypatch.setattr(bcrypt, "gensalt", BCRYPT_ASIL_GENSALT)
    h = guvenlik.parola_hashle("dogru-parola-123")

    assert int(h.split("$")[2]) >= 12, "üretimde bcrypt maliyeti 12'nin altına indi"
    assert guvenlik.parola_dogrula("dogru-parola-123", h)


def test_testlerde_sahte_hash_gercek_hashle_ayni_maliyette():
    from keepmoney import guvenlik
    from tests.conftest import BCRYPT_TEST_TURU

    gercek = guvenlik.parola_hashle("parola1234")

    assert int(gercek.split("$")[2]) == BCRYPT_TEST_TURU
    assert ksvc._SAHTE_HASH.split("$")[2] == gercek.split("$")[2], (
        "sahte hash başka maliyette — conftest'teki sıra bozulmuş olabilir")


# ══════════ 9. Hesap silme ucunda parola deneme freni yoktu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): oturumu ele geçiren biri `DELETE /api/auth/hesap`
# ile sınırsız parola deneyebiliyordu — 20 yanlış denemede tek 429 yok.

def test_hesap_silmede_parola_denemesi_frenleniyor(istemci, db):
    b = kayit_ol(istemci, "sil@ornek.com", "parola1234")
    limit = ayarlar().giris_limiti
    for i in range(limit):
        y = istemci.request("DELETE", "/api/auth/hesap", headers=b,
                            json={"parola": f"yanlis{i}"})
        assert y.status_code == 403
    y = istemci.request("DELETE", "/api/auth/hesap", headers=b,
                        json={"parola": "parola1234"})
    assert y.status_code == 429
    assert "Retry-After" in y.headers
    assert db.query(User).count() == 1


def test_hesap_silme_freni_dogru_parolayla_sifirlaniyor():
    from keepmoney.api import koruma

    limit = ayarlar().giris_limiti
    for _ in range(limit - 1):
        koruma.hesap_silme_basarisiz(7)
    koruma.hesap_silme_basarili(7)
    for _ in range(limit - 1):
        koruma.hesap_silme_basarisiz(7)
    assert not _429_mu(koruma.hesap_silme_kontrol, 7)


# ══════════ 10. Doğrulama e-postası sınırsız yeniden gönderiliyordu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): 15 çağrı → 15 e-posta. SMTP kotası ve
# gönderen itibarı oturumu olan herkesin elindeydi.

def test_dogrulama_yeniden_gonderme_sinirli(istemci, monkeypatch):
    from keepmoney.api import koruma
    from keepmoney.api.rotalar import auth as auth_rota

    giden = []
    monkeypatch.setattr(auth_rota, "_dogrulama_epostasi",
                        lambda alici, token: giden.append(alici))
    b = kayit_ol(istemci, "dogrula@ornek.com")
    giden.clear()

    kodlar = [istemci.post("/api/auth/eposta/dogrulama-gonder",
                           headers=b).status_code for _ in range(6)]
    limit = koruma.DOGRULAMA_LIMITI
    assert kodlar == [202] * limit + [429] * (6 - limit)
    assert len(giden) == limit


# ══════════ 11. Üretimde API belgeleri açıktı ══════════

def test_uretimde_api_belgeleri_kapali(monkeypatch, ayar_sifirla):
    monkeypatch.setenv("KEEPMONEY_ORTAM", "uretim")
    monkeypatch.setenv("KEEPMONEY_CORS_KAYNAKLARI", "https://ornek.test")
    ayarlar.cache_clear()
    c = TestClient(uygulama_olustur())
    for yol in ("/docs", "/redoc", "/openapi.json"):
        y = c.get(yol)
        assert y.status_code == 404, f"{yol} üretimde açık ({y.status_code})"


def test_gelistirmede_api_belgeleri_acik(istemci):
    for yol in ("/docs", "/redoc", "/openapi.json"):
        assert istemci.get(yol).status_code == 200, yol


# ══════════ 12. X-Request-ID doğrulanmadan yansıtılıyordu ══════════
#
# ÖLÇÜLDÜ (düzeltmeden önce): 4000 karakterlik başlık log bağlamına, yanıt
# başlığına ve 500 gövdesine aynen giriyordu.

@pytest.mark.parametrize("deger", ["a" * 4000, "<script>x</script>",
                                   "kimlik boslukla", "a" * 65],
                         ids=["4000_karakter", "isaretleme", "bosluklu",
                              "65_karakter"])
def test_gecersiz_istek_kimligi_yok_sayiliyor(istemci, deger):
    import re

    y = istemci.get("/saglik", headers={"X-Request-ID": deger})
    gelen = y.headers["X-Request-ID"]
    assert gelen != deger
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,64}", gelen)


def test_gecerli_istek_kimligi_korunuyor(istemci):
    deger = "Ab_9-" + "x" * 59            # tam 64 karakter
    y = istemci.get("/saglik", headers={"X-Request-ID": deger})
    assert y.headers["X-Request-ID"] == deger


# ══════════ 13. Şema sınırları ══════════

def test_set_sablonu_uzunluk_sinirli(istemci):
    b = kayit_ol(istemci, "sablon@ornek.com")
    y = istemci.post("/api/setler", headers=b,
                     json={"ad": "s", "sablon": "x" * 1_000_000})
    assert y.status_code == 422
    y = istemci.post("/api/setler", headers=b, json={"ad": "s", "sablon": "x" * 65})
    assert y.status_code == 422
    y = istemci.post("/api/setler", headers=b, json={"ad": "s", "sablon": "pc_toplama"})
    assert y.status_code == 201
    y = istemci.patch(f"/api/setler/{y.json()['id']}", headers=b,
                      json={"sablon": "x" * 65})
    assert y.status_code == 422


def test_set_idler_adet_sinirli(istemci):
    b = kayit_ol(istemci, "setidler@ornek.com")
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a",
                           "set_idler": list(range(1, 102))})
    assert y.status_code == 422
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/b"}).json()["id"]
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"set_idler": list(range(1, 102))})
    assert y.status_code == 422


@pytest.mark.parametrize("alan", ["hedef_fiyat", "acil_fiyat", "kilitli_fiyat"])
@pytest.mark.parametrize("deger", ["Infinity", "NaN"])
def test_izleme_fiyatinda_sonsuz_ve_nan_reddediliyor(istemci, alan, deger):
    b = kayit_ol(istemci, "inf@ornek.com")
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/c"}).json()["id"]
    y = istemci.patch(f"/api/izlemeler/{i}",
                      headers={**b, "Content-Type": "application/json"},
                      content=f'{{"{alan}": {deger}}}')
    assert y.status_code == 422, f"{alan}={deger} → {y.status_code}"


@pytest.mark.parametrize("deger", ["Infinity", "NaN"])
def test_set_butcesi_ve_yeni_izleme_fiyatinda_sonsuz_reddediliyor(istemci, deger):
    b = kayit_ol(istemci, "butce@ornek.com")
    y = istemci.post("/api/setler",
                     headers={**b, "Content-Type": "application/json"},
                     content=f'{{"ad": "s", "hedef_butce": {deger}}}')
    assert y.status_code == 422
    y = istemci.post("/api/izlemeler",
                     headers={**b, "Content-Type": "application/json"},
                     content=f'{{"url": "https://magaza.com/d", "hedef_fiyat": {deger}}}')
    assert y.status_code == 422


def test_kapali_kume_yanit_alanlari_semada_enum(istemci):
    """Arayüz bu alanlarla dallanıyor; sözleşmede kapalı küme olmalı."""
    semalar = istemci.get("/openapi.json").json()["components"]["schemas"]
    assert set(semalar["UyariYaniti"]["properties"]["tur"]["enum"]) == {
        "HEDEF", "YUZDE", "DIP", "SAHTE_INDIRIM", "SET_HEDEF", "KAYNAK_BOZUK",
        "ALIM_SONRASI"}
    baglam = semalar["BaglamYaniti"]["properties"]
    assert set(baglam["sinyal"]["enum"]) == {"dip", "ucuz", "pahali"}
    assert set(baglam["trend_yonu"]["enum"]) == {"dusuyor", "yukseliyor", "sabit"}


def test_dolu_sayac_uydurma_anahtarlarla_tahliye_edilemez():
    """Sözlük dolunca önce limiti DOLMAMIŞ anahtarlar atılır. Yalnızca "en
    eski" atılsaydı saldırgan uydurma anahtarlarla hedefin dolmuş sayacını
    sildirip freni sıfırlayabilirdi."""
    from keepmoney.api.koruma import HizSinirlayici

    s = HizSinirlayici(2, 300, azami_anahtar=5)
    s.kaydet("kurban")
    s.kaydet("kurban")
    assert s.asildi_mi("kurban")

    for i in range(20):
        s.kaydet(f"uydurma-{i}")

    assert s.asildi_mi("kurban"), "dolmuş sayaç tahliyeyle sıfırlandı"
