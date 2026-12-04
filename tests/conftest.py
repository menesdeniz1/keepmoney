"""Test ortamı — uygulama modülleri import EDİLMEDEN önce çalışır.

Ayarlar `lru_cache`'li olduğu için ortam değişkenleri ilk `ayarlar()`
çağrısından önce yerinde olmalı. conftest.py pytest tarafından en başta
yüklendiğinden doğru yer burası.
"""
import os

os.environ.setdefault("KEEPMONEY_ORTAM", "test")
os.environ.setdefault(
    "KEEPMONEY_JWT_GIZLI_ANAHTAR",
    # Sabit ama gerçek CSPRNG çıktısı: testlerin tekrarlanabilir olması için
    # sabit, politikadan geçmesi için rastgele. Yalnızca test ortamı içindir.
    "kQ7vZ2xR9tL4mB6nH1wY8sJ3pD5gF0aC-eU2iO7kN4qT9rV6zX1yM8bW3hG5jS0dA")
# Testler bellek içi DB kullanır; bu değer yalnızca yanlışlıkla gerçek
# veritabanına yazılmasın diye var.
os.environ.setdefault("KEEPMONEY_VERITABANI_URL", "sqlite:///./data/test.sqlite")

# ── TESTLER GERÇEK VERİTABANINA ASLA DOKUNAMAZ ────────────────────
#
# Yukarıdaki `setdefault` bir SAVUNMA DEĞİL, yalnızca varsayılan: ortamda
# `KEEPMONEY_VERITABANI_URL` zaten tanımlıysa (kabuk, CI, IDE ya da yanlış
# yazılmış bir betik) testler O adresi kullanır. `motor` fikstürü her testte
# `drop_all` + `create_all` çağırıyor — yani yanlış adres, kullanıcının
# fiyat geçmişinin SİLİNMESİ demektir. Bu geri alınamaz: kod yeniden
# yazılır, iki yıllık fiyat hafızası yazılamaz.
#
# Gerçek bir oturumda geliştirme veritabanındaki izleme kayıtları kayboldu
# ve sebebi kesin olarak saptanamadı; olasılıklardan biri tam da buydu.
# "Muhtemelen o değildi" yeterli bir güvence değil — kapı kapatılıyor.
_ADRES = os.environ["KEEPMONEY_VERITABANI_URL"]
_YASAK = ("keepmoney.sqlite", "keepmoney.db")
if any(y in _ADRES for y in _YASAK):
    raise RuntimeError(
        f"Testler GERÇEK veritabanına yönlendirilmiş: {_ADRES}\n"
        "Her test `drop_all` çağırıyor; bu koşum fiyat geçmişini silerdi.\n"
        "KEEPMONEY_VERITABANI_URL'i temizle ya da test adresi ver:\n"
        "  set KEEPMONEY_VERITABANI_URL=            (Windows)\n"
        "  unset KEEPMONEY_VERITABANI_URL           (macOS/Linux)")

# ── Parola özeti testlerde UCUZ ───────────────────────────────────
#
# Üretim bcrypt'i varsayılan maliyetle (12 tur, bu makinede ~0,2 sn) çalıştırır.
# Testlerin çoğu kayıt + giriş yaptığı için hızlı koşunun üçte ikisi buna
# gidiyordu (ölçüldü: 1459 test 149 sn → 50 sn). Testlerde maliyet 4'e iner.
#
# ÜRETİM KODU DEĞİŞMEZ: `guvenlik.parola_hashle` hâlâ argümansız
# `bcrypt.gensalt()` çağırır; burada yalnızca o çağrının varsayılanı değişir.
# Açık `rounds` veren çağrı olduğu gibi geçer.
#
# Bu satırlar uygulama modülleri içe aktarılmadan ÖNCE durmalı:
# `servisler/kullanici.py` sahte hash'i yüklenirken BİR KEZ üretir ve gerçek
# hash'lerle aynı maliyeti taşımak zorundadır (zamanlama ile hesap
# numaralandırma koruması).
#
# Üretim maliyetinin düşmediğini asıl `gensalt` ile
# `test_guvenlik_denetimi.py::test_uretimde_bcrypt_maliyeti_dusmedi` doğrular.
import bcrypt

BCRYPT_TEST_TURU = 4
# conftest iki ayrı adla yüklenirse (ör. `tests.conftest` ve `conftest`) asıl
# fonksiyon kaybolmasın: sarmalayıcı onu üstünde taşır.
BCRYPT_ASIL_GENSALT = getattr(bcrypt.gensalt, "_asil", bcrypt.gensalt)


def _ucuz_gensalt(rounds: int = BCRYPT_TEST_TURU, prefix: bytes = b"2b") -> bytes:
    return BCRYPT_ASIL_GENSALT(rounds=rounds, prefix=prefix)


_ucuz_gensalt._asil = BCRYPT_ASIL_GENSALT
bcrypt.gensalt = _ucuz_gensalt

# ── Geliştiricinin `.env` dosyası TESTLERE KARIŞMAZ ───────────────
#
# `Ayarlar` normalde `.env` okur. O dosya CI'da YOKTUR ama geliştiricinin
# makinesinde vardır — yani aynı test paketi iki yerde farklı sonuç veriyordu.
# Gerçek koşuda ölçüldü, iki test yerelde kırmızıydı:
#   • test_uretimde_anahtarsiz_acilmaz — `monkeypatch.delenv` ile anahtarı
#     siliyor, `.env` onu geri veriyor ve beklenen hata HİÇ oluşmuyor,
#   • test_sistem_chromiumu_kullaniliyor — `.env`deki boş satır ayarı
#     None yerine "" yapıyor.
#
# Asıl tehlike ters yönde: `.env`, kırık olması gereken bir testi YEŞİL
# gösterebilir. "Her değişiklikten sonra pytest" ritüeli ancak sonuç makineye
# bağlı değilse anlamlıdır. Ayarların tek kaynağı testlerde ortam
# değişkenleri (yukarısı) ve `monkeypatch` olsun.
from keepmoney.ayarlar import Ayarlar

Ayarlar.model_config["env_file"] = None

# Günlük yedeğin ek dizini kabukta tanımlıysa, `ek_dizin` vermeyen testler
# (CLI üzerinden) test veritabanını GERÇEK ek dizine kopyalardı. Testlerde
# kapalı; ihtiyacı olan test kendi `monkeypatch.setenv`'iyle açar.
os.environ["KEEPMONEY_YEDEK_EK_DIZINI"] = ""


import pytest


@pytest.fixture(autouse=True)
def _dns_cozumlemesi_sahte(monkeypatch):
    """Testlerde DNS çözümlemesini sahteler.

    SSRF koruması (aglar.py) ad → IP çözümlemesi yapıyor. Testlerde bu:
      • gerçek DNS'e çıkar (yavaş, kırılgan, ağsız ortamda çalışmaz),
      • `magaza.com` gibi uydurma adlar çözülemediği için her şeyi engeller.

    Korumayı KAPATMIYORUZ — yalnızca ad çözümlemesini sahteliyoruz. IP
    yazılı URL'ler (127.0.0.1, 169.254.169.254) gerçek kontrolden geçmeye
    devam ediyor, yani SSRF testleri hâlâ anlamlı.
    """
    from keepmoney import aglar

    def sahte_cozumle(host: str) -> list[str]:
        # example.com'un gerçek genel IP'si — halka açık kabul edilir
        return ["93.184.216.34"]

    monkeypatch.setattr(aglar, "_cozumle", sahte_cozumle)


@pytest.fixture(autouse=True)
def _hiz_sinirlari_sifirla():
    """Hız sınırı sayaçları modül düzeyinde (süreç belleği) tutuluyor.

    Testler arası paylaşılırsa 6. test "çok fazla deneme" alır. Her test
    bağımsız bir senaryodur; sayaç sıfırlanır. Sınırın KENDİSİ ayrıca
    test_api.py'de açıkça test ediliyor.
    """
    from keepmoney.api.koruma import sinirlayicilar

    sinirlayicilar.sifirla()
    yield
    sinirlayicilar.sifirla()


# ─────────────────── veritabanı motoru ───────────────────
#
# Testler varsayılan olarak bellek içi SQLite'ta koşar (hızlı, kurulumsuz).
# `KEEPMONEY_TEST_VERITABANI_URL` verilirse GERÇEK bir veritabanına karşı
# koşar — üretimde Postgres kullanılıyor ve "SQLite'ta geçiyor" ile
# "Postgres'te çalışıyor" aynı şey değil. Aradaki farklar sessizdir:
# tarih/saat tipleri, boolean, dizi/sözlük dönüşümleri, kilitleme,
# `CASE`/`GREATEST` gibi ifade farkları.
#
#   KEEPMONEY_TEST_VERITABANI_URL=postgresql+psycopg://... pytest -q

import pytest as _pytest
from sqlalchemy import create_engine as _create_engine
from sqlalchemy.pool import StaticPool as _StaticPool


def test_veritabani_url() -> str:
    return os.environ.get("KEEPMONEY_TEST_VERITABANI_URL", "sqlite:///:memory:")


def motor_olustur():
    """Test motoru. SQLite bellek içi DB'nin tek bağlantıda paylaşılması
    gerekir (StaticPool), yoksa her oturum boş bir veritabanı görür."""
    url = test_veritabani_url()
    if url.startswith("sqlite"):
        return _create_engine(url, future=True,
                              connect_args={"check_same_thread": False},
                              poolclass=_StaticPool)
    return _create_engine(url, future=True)


@_pytest.fixture
def motor():
    """Her teste TEMİZ şema. Şemayı her testte kurup yıkmak, kimlik
    sayaçlarını da sıfırlar — testler kayıt kimliklerinin 1'den başladığını
    varsayabiliyor ve bu varsayım iki motorda da geçerli kalıyor."""
    from keepmoney.db import Base

    m = motor_olustur()
    Base.metadata.drop_all(m)
    Base.metadata.create_all(m)
    yield m
    # Testin kapatmayı unuttuğu oturumlar ÖNCE kapanır. Açık bir işlem
    # Postgres'te tabloda kilit tutar ve `DROP TABLE` onu sonsuza dek bekler:
    # M2'nin CLI testleri `fabrika()` ile açtığı oturumu kapatmıyordu, postgres
    # işi 15 dakikada zaman aşımına düşüyordu. SQLite'ta (tek bağlantı) bu
    # fark görünmez; kapıyı tek tek testlere değil buraya koymak, bir sonraki
    # unutulan oturumu da kapsar.
    from sqlalchemy.orm import close_all_sessions
    close_all_sessions()
    Base.metadata.drop_all(m)
    m.dispose()


@pytest.fixture(autouse=True)
def _robots_ag_yok(monkeypatch, request):
    """Testlerde robots.txt İNDİRİLMEZ.

    Kapının KENDİSİ devrede kalır (worker onu çağırmaya devam eder); yalnızca
    ağ adımı sahtelenir ve "kural yok" davranışına düşer — üretimdeki
    varsayılan da bu: beyan yoksa yasak yoktur.

    `test_robots.py` HARİÇTİR: orası tam da bu ağ adımının davranışını
    sınıyor. Dosyayı buradan susturmak, 401/403 politikasını sınanmamış
    bırakırdı — geçmişte tam olarak bu oldu ve iki büyük pazaryeri sessizce
    eleniyordu.
    """
    if request.node.path.name == "test_robots.py":
        return

    from keepmoney.robots import RobotsKapisi

    monkeypatch.setattr(
        RobotsKapisi, "_oku",
        lambda self, taban: (None, self.onbellek_omru))
