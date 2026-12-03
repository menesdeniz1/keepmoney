"""Doğrulanmış veri/ayar hatalarının düzeltme testleri (H3).

Her test, kod analizinde (3 Aralık 2026) yeniden üretilmiş bir hatayı kilitler:
sırların `repr`e sızması, sayısal ayarlarda alt sınır olmaması, eşzamanlı
yedekte ortak `.tmp` çakışması, ek yedek dizininin budanmaması, ileri tarihli
kayıtta negatif "en düşük süre" ve SQLite `busy_timeout`.
"""
import sqlite3
import threading
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from keepmoney import yedek
from keepmoney.analiz import Okuma, en_dusuk_sure
from keepmoney.ayarlar import Ayarlar
from keepmoney.yedek import SAKLANAN_YEDEK, gunluk_yedek

# ── 1. Sırlar repr/str'a sızmaz ───────────────────────────────────

_SAHTE_SIRLAR = {
    "jwt_gizli_anahtar": "SAHTE-JWT-ANAHTARI-aB3dE5gH7jK9mN1pQ3sT5vX7zA9cE1gI3kM5oQ7",
    "smtp_parola": "SAHTE-SMTP-PAROLASI-4711",
    "telegram_bot_token": "123456:SAHTE-TELEGRAM-TOKENI",
    "metrik_tokeni": "SAHTE-METRIK-TOKENI-0815",
    "veritabani_url": "postgresql+psycopg://km:SAHTE-DB-PAROLASI-42@db:5432/km",
}


def test_sirlar_repr_ve_str_ciktisinda_gorunmez():
    a = Ayarlar(_env_file=None, **_SAHTE_SIRLAR)
    for cikti in (repr(a), str(a)):
        for alan, deger in _SAHTE_SIRLAR.items():
            assert deger not in cikti, f"{alan} çıktıya sızdı"
        assert "SAHTE-DB-PAROLASI" not in cikti


def test_sirlar_yine_de_kullanilabilir_kalir():
    """repr gizlemesi tipi/değeri değiştirmez: kullanım yerleri bozulmasın."""
    a = Ayarlar(_env_file=None, **_SAHTE_SIRLAR)
    assert a.jwt_gizli_anahtar == _SAHTE_SIRLAR["jwt_gizli_anahtar"]
    assert a.smtp_parola == _SAHTE_SIRLAR["smtp_parola"]
    assert a.telegram_bot_token == _SAHTE_SIRLAR["telegram_bot_token"]
    assert a.metrik_tokeni == _SAHTE_SIRLAR["metrik_tokeni"]


# ── 2. Sayısal ayarlarda alt sınır ────────────────────────────────

_POZITIF_ALANLAR = [
    "jwt_omur_dk", "smtp_port", "parola_sifirlama_omru_dk",
    "eposta_dogrulama_omru_saat", "telegram_baglama_omru_dk",
    "giris_limiti", "giris_penceresi_sn", "kayit_limiti",
    "kayit_penceresi_sn", "sifirlama_limiti", "sifirlama_penceresi_sn",
    "kullanici_basina_izleme_limiti", "tarayici_metrik_portu",
]


@pytest.mark.parametrize("alan", _POZITIF_ALANLAR)
def test_sayisal_ayar_eksi_deger_kabul_etmez(alan):
    with pytest.raises(ValidationError):
        Ayarlar(_env_file=None, **{alan: -5})


@pytest.mark.parametrize("alan", [a for a in _POZITIF_ALANLAR
                                  if a not in ("tarayici_metrik_portu",
                                               "kullanici_basina_izleme_limiti")])
def test_sayisal_ayar_sifir_kabul_etmez(alan):
    """0 bu alanlarda "kapalı" anlamı taşımıyor: süre/pencere 0 anında dolan
    token, limit 0 ilk denemeden sonra kilit demek."""
    with pytest.raises(ValidationError):
        Ayarlar(_env_file=None, **{alan: 0})


def test_sifirin_kapali_oldugu_alanlar_sifiri_kabul_eder():
    """Metrik portu 0 = kapalı (zamanlayici.py `port <= 0`); kota 0 = hiç
    izleme eklenemez (servisler/izleme.py `mevcut >= limit`)."""
    a = Ayarlar(_env_file=None, tarayici_metrik_portu=0,
                kullanici_basina_izleme_limiti=0)
    assert a.tarayici_metrik_portu == 0
    assert a.kullanici_basina_izleme_limiti == 0


@pytest.mark.parametrize("alan", ["smtp_port", "tarayici_metrik_portu"])
def test_port_ust_siniri(alan):
    assert getattr(Ayarlar(_env_file=None, **{alan: 65535}), alan) == 65535
    with pytest.raises(ValidationError):
        Ayarlar(_env_file=None, **{alan: 65536})


def test_varsayilanlar_yeni_sinirlarla_gecerli():
    Ayarlar(_env_file=None)


def test_env_example_yeni_sinirlarla_yuklenir(monkeypatch):
    """Gerçek `.env` DEĞİL, depodaki örnek dosya: kullanıcı kopyalayınca
    açılışta patlamamalı."""
    for ad in list(__import__("os").environ):
        if ad.startswith("KEEPMONEY_"):
            monkeypatch.delenv(ad)
    ornek = Path(__file__).resolve().parent.parent / ".env.example"
    assert ornek.is_file()
    a = Ayarlar(_env_file=ornek)
    assert a.jwt_omur_dk == 10080
    assert a.smtp_port == 587
    assert a.tarayici_metrik_portu == 9100


# ── 3a. Eşzamanlı günlük yedek ────────────────────────────────────

GUN = date(2026, 12, 3)


@pytest.fixture
def vt(tmp_path):
    yol = tmp_path / "keepmoney.sqlite"
    with closing(sqlite3.connect(yol)) as bag:
        bag.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, b BLOB)")
        bag.executemany("INSERT INTO t (b) VALUES (randomblob(50000))",
                        [()] * 100)
        bag.commit()
    return yol


def _url(yol) -> str:
    return f"sqlite:///{yol}"


def test_es_zamanli_yedekte_kaybeden_taraf_hata_donmez(vt, monkeypatch):
    """Ortak `.tmp` adı yüzünden kaybeden taraf `hata` dönüyordu. Her çağrı
    kendi geçici dosyasına yazmalı; hepsi aynı anda kopyalamaya girer."""
    n = 4
    bariyer = threading.Barrier(n, timeout=20)
    asil = yedek._kopyala
    gecicilar: list[Path] = []
    kilit = threading.Lock()

    def bariyerli(kaynak, hedef):
        with kilit:
            gecicilar.append(hedef)
        bariyer.wait()
        asil(kaynak, hedef)

    monkeypatch.setattr(yedek, "_kopyala", bariyerli)
    sonuclar = []

    def calis():
        sonuclar.append(gunluk_yedek(_url(vt), bugun=GUN, ek_dizin=""))

    isler = [threading.Thread(target=calis) for _ in range(n)]
    for i in isler:
        i.start()
    for i in isler:
        i.join(60)

    assert len(sonuclar) == n
    assert [s.durum for s in sonuclar if s.durum not in ("alindi", "vardi")] == [], \
        [s.sebep for s in sonuclar]
    assert len(set(gecicilar)) == n, "geçici dosya adları çağrı başına benzersiz olmalı"
    klasor = vt.parent / "yedekler"
    assert sorted(p.name for p in klasor.iterdir()) == ["keepmoney-2026-12-03.sqlite"]
    assert yedek._butunluk_denetimi(klasor / "keepmoney-2026-12-03.sqlite") == "ok"


def test_yarida_kalmis_eski_gecici_dosya_temizlenir(vt):
    """Benzersiz adlı geçici dosyalar çöküşte kalırsa birikmesin: bir saatten
    eski artık silinir, yeni olana (başka süreç yazıyor olabilir) dokunulmaz."""
    import os
    import time

    klasor = vt.parent / "yedekler"
    klasor.mkdir()
    eski = klasor / "keepmoney-2026-12-03.sqlite.abc123.tmp"
    yeni = klasor / "keepmoney-2026-12-03.sqlite.def456.tmp"
    eski.write_bytes(b"x")
    yeni.write_bytes(b"x")
    gecmis = time.time() - 2 * 3600
    os.utime(eski, (gecmis, gecmis))

    assert gunluk_yedek(_url(vt), bugun=GUN, ek_dizin="").durum == "alindi"
    assert not eski.exists()
    assert yeni.exists()


# ── 3b. Ek yedek dizini budanır ───────────────────────────────────

def test_ek_dizin_de_saklama_politikasina_uyar(vt, tmp_path):
    ek = tmp_path / "bulut"
    for i in range(SAKLANAN_YEDEK + 3):
        s = gunluk_yedek(_url(vt), bugun=GUN + timedelta(days=i), ek_dizin=str(ek))
        assert s.durum == "alindi", s.sebep
    ekteki = sorted(p.name for p in ek.iterdir())
    assert len(ekteki) == SAKLANAN_YEDEK
    assert ekteki[0] == "keepmoney-2026-12-06.sqlite"
    assert ekteki[-1] == "keepmoney-2026-12-12.sqlite"


def test_ek_dizinde_kaliba_uymayan_dosyaya_dokunulmaz(vt, tmp_path):
    ek = tmp_path / "bulut"
    ek.mkdir()
    (ek / "tatil-fotolari.zip").write_bytes(b"x")
    (ek / "baska-2020-01-01.sqlite").write_bytes(b"x")
    for i in range(SAKLANAN_YEDEK + 2):
        gunluk_yedek(_url(vt), bugun=GUN + timedelta(days=i), ek_dizin=str(ek))
    ekteki = {p.name for p in ek.iterdir()}
    assert {"tatil-fotolari.zip", "baska-2020-01-01.sqlite"} <= ekteki
    assert len(ekteki) == SAKLANAN_YEDEK + 2


# ── 4. en_dusuk_sure ileri tarihli kayıtta negatif dönmez ─────────

def test_en_dusuk_sure_ileri_tarihli_kayitta_negatif_olmaz():
    bugun = date(2026, 12, 3)

    def ok(gun_once, fiyat):
        d = bugun - timedelta(days=gun_once)
        return Okuma(datetime(d.year, d.month, d.day, 9), fiyat)

    okumalar = [ok(5, 900.0), ok(4, 900.0), ok(0, 900.0),
                Okuma(datetime(2026, 12, 4, 9, 0), 1000.0)]   # yarın, pahalı
    assert en_dusuk_sure(okumalar, 900.0, bugun) == 0


# ── 5. SQLite busy_timeout ────────────────────────────────────────

def test_sqlite_baglantisi_busy_timeout_5000(tmp_path):
    """Sürücünün varsayılanına (ya da `timeout=0` gibi bir bağlantı
    argümanına) bırakılmaz; bağlanınca açıkça 5000 ms kurulur."""
    import keepmoney.db  # noqa: F401 — Engine dinleyicisi kaydolsun

    motor = create_engine(f"sqlite:///{tmp_path / 'x.sqlite'}",
                          connect_args={"timeout": 0})
    try:
        with motor.connect() as bag:
            assert bag.execute(text("PRAGMA busy_timeout")).scalar() == 5000
    finally:
        motor.dispose()
