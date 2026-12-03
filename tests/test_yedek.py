"""Otomatik günlük yedek (keepmoney/yedek.py) testleri.

Her test kendi geçici klasöründe bir SQLite dosyası kurar; yedekler onun
yanındaki `yedekler/` klasörüne düşer — depo kökündeki `data/`ya dokunulmaz.
"""
import sqlite3
from contextlib import closing
from datetime import date, timedelta

import pytest
from sqlalchemy.engine import make_url

from keepmoney import yedek
from keepmoney.yedek import YedekSonucu, gunluk_yedek, son_yedek_tarihi

GUN = date(2026, 12, 3)


@pytest.fixture
def vt(tmp_path):
    """İçinde bir satır olan geçici SQLite dosyası."""
    # Gerçek kurulumdaki adla aynı: yedek adları `keepmoney-<gün>.sqlite`.
    yol = tmp_path / "keepmoney.sqlite"
    with closing(sqlite3.connect(yol)) as bag:
        bag.execute("CREATE TABLE fiyat (id INTEGER PRIMARY KEY, deger REAL)")
        bag.execute("INSERT INTO fiyat (deger) VALUES (45000.5)")
        bag.commit()
    return yol


def url(yol) -> str:
    return f"sqlite:///{yol}"


def yedek_al(yol, gun=GUN, **kw) -> YedekSonucu:
    return gunluk_yedek(url(yol), bugun=gun, ek_dizin=kw.pop("ek_dizin", ""), **kw)


def klasor_icerigi(yol) -> list[str]:
    klasor = yol.parent / "yedekler"
    return sorted(p.name for p in klasor.iterdir()) if klasor.is_dir() else []


def test_iki_gunde_iki_dosya(vt):
    a = yedek_al(vt, GUN)
    b = yedek_al(vt, GUN + timedelta(days=1))
    assert (a.durum, b.durum) == ("alindi", "alindi")
    assert a.yol == vt.parent / "yedekler" / "keepmoney-2026-12-03.sqlite"
    assert klasor_icerigi(vt) == ["keepmoney-2026-12-03.sqlite",
                                  "keepmoney-2026-12-04.sqlite"]


def test_ayni_gun_ikinci_cagri_vardi(vt):
    assert yedek_al(vt).durum == "alindi"
    once = klasor_icerigi(vt)
    ikinci = yedek_al(vt)
    assert ikinci.durum == "vardi" and ikinci.yol is not None
    assert klasor_icerigi(vt) == once


def test_sekizinci_gun_en_eskisi_silinir(vt):
    for i in range(8):
        assert yedek_al(vt, GUN + timedelta(days=i)).durum == "alindi"
    icerik = klasor_icerigi(vt)
    assert len(icerik) == 7
    assert "keepmoney-2026-12-03.sqlite" not in icerik
    assert icerik[-1] == "keepmoney-2026-12-10.sqlite"


def test_kaliba_uymayan_dosya_silinmez(vt):
    klasor = vt.parent / "yedekler"
    klasor.mkdir()
    elle = ["keepmoney-oncesi-a1-20260824-215247.sqlite",   # elle alınmış
            "keepmoney-20260815-033000.sqlite",             # yedekle.sh adı
            "keepmoney-2020-01-01.sqlite.bak",
            "baska-2020-01-01.sqlite",
            "keepmoney-2020-13-45.sqlite"]                  # geçersiz tarih
    for ad in elle:
        (klasor / ad).write_bytes(b"x")
    for i in range(9):
        yedek_al(vt, GUN + timedelta(days=i))
    icerik = klasor_icerigi(vt)
    assert all(ad in icerik for ad in elle)
    assert len([a for a in icerik if a not in elle]) == 7


def test_butunluk_basarisizsa_hata_ve_iz_kalmaz(vt, monkeypatch):
    monkeypatch.setattr(yedek, "_butunluk_denetimi", lambda yol: "*** bozuk sayfa")
    s = yedek_al(vt)
    assert s.durum == "hata" and "bütünlük" in s.sebep and s.yol is None
    assert klasor_icerigi(vt) == []                  # ne son dosya ne .tmp


def test_kopya_sirasinda_istisna_hataya_cevrilir(vt, monkeypatch):
    def patlat(kaynak, hedef):
        hedef.write_bytes(b"yarim")
        raise sqlite3.OperationalError("disk dolu")
    monkeypatch.setattr(yedek, "_kopyala", patlat)
    s = yedek_al(vt)
    assert s.durum == "hata" and "disk dolu" in s.sebep
    assert klasor_icerigi(vt) == []


@pytest.mark.parametrize("adres", [
    "postgresql+psycopg://ben:gizli@db:5432/km",
    "sqlite://",
    "sqlite:///:memory:",
])
def test_dosya_tabanli_olmayan_atlandi(adres):
    s = gunluk_yedek(adres, bugun=GUN, ek_dizin="")
    assert s.durum == "atlandi" and s.sebep and s.yol is None
    assert son_yedek_tarihi(adres) is None


def test_olmayan_dosya_atlandi(tmp_path):
    s = gunluk_yedek(url(tmp_path / "yok.sqlite"), bugun=GUN, ek_dizin="")
    assert s.durum == "atlandi"
    assert not (tmp_path / "yedekler").exists()


def test_sqlalchemy_url_nesnesi_kabul_edilir(vt):
    assert gunluk_yedek(make_url(url(vt)), bugun=GUN, ek_dizin="").durum == "alindi"


def test_ek_dizine_kopya(vt, tmp_path):
    ek = tmp_path / "bulut" / "km"
    s = yedek_al(vt, ek_dizin=str(ek))
    assert s.durum == "alindi" and s.sebep is None
    assert sorted(p.name for p in ek.iterdir()) == ["keepmoney-2026-12-03.sqlite"]


def test_ek_dizin_ayardan_okunur(vt, tmp_path, monkeypatch):
    from keepmoney.ayarlar import ayarlar

    ek = tmp_path / "ayardan"
    monkeypatch.setenv("KEEPMONEY_YEDEK_EK_DIZINI", str(ek))
    ayarlar.cache_clear()
    try:
        assert gunluk_yedek(url(vt), bugun=GUN).durum == "alindi"
    finally:
        ayarlar.cache_clear()
    assert (ek / "keepmoney-2026-12-03.sqlite").is_file()


def test_ek_dizin_hatasi_sonucu_bozmaz(vt, tmp_path):
    engel = tmp_path / "dosya-dizin-degil"
    engel.write_text("x")
    s = yedek_al(vt, ek_dizin=str(engel / "alt"))
    assert s.durum == "alindi" and "ek dizine" in s.sebep
    assert s.yol.is_file()


def test_alinan_yedek_acilip_okunabilir(vt):
    s = yedek_al(vt)
    with closing(sqlite3.connect(s.yol)) as bag:
        assert bag.execute("SELECT deger FROM fiyat").fetchone() == (45000.5,)


def test_son_yedek_tarihi(vt):
    assert son_yedek_tarihi(url(vt)) is None
    yedek_al(vt, GUN)
    yedek_al(vt, GUN + timedelta(days=2))
    (vt.parent / "yedekler" / "keepmoney-elle-2099-01-01.sqlite").write_bytes(b"x")
    assert son_yedek_tarihi(url(vt)) == GUN + timedelta(days=2)


def test_hicbir_senaryoda_istisna_sizmaz(vt, monkeypatch):
    for bozuk in (12345, "bu bir url değil", object()):
        assert gunluk_yedek(bozuk, bugun=GUN, ek_dizin="").durum in ("hata", "atlandi")
        assert son_yedek_tarihi(bozuk) is None

    def patlat(*a, **k):
        raise RuntimeError("beklenmeyen")
    monkeypatch.setattr(yedek, "_butunluk_denetimi", patlat)
    assert yedek_al(vt).durum == "hata"
    monkeypatch.setattr(yedek, "tr_bugun", patlat)
    assert gunluk_yedek(url(vt), ek_dizin="").durum == "hata"


def test_varsayilan_gun_turkiye_gunu(vt, monkeypatch):
    monkeypatch.setattr(yedek, "tr_bugun", lambda: date(2027, 1, 1))
    s = gunluk_yedek(url(vt), ek_dizin="")
    assert s.yol.name == "keepmoney-2027-01-01.sqlite"


@pytest.mark.parametrize(("durum", "zorunlu", "kod"), [
    ("hata", True, 1), ("hata", False, 0), ("alindi", True, 0), ("atlandi", True, 0),
])
def test_modul_cikis_kodu(monkeypatch, capsys, durum, zorunlu, kod):
    monkeypatch.setattr(yedek, "gunluk_yedek", lambda: YedekSonucu(durum, sebep="s"))
    assert yedek.main(["--zorunlu"] if zorunlu else []) == kod
    cikti = capsys.readouterr().out.strip().splitlines()
    assert len(cikti) == 1 and cikti[0].startswith(f"yedek: {durum}")


# ── Sıcak geri alma günlüğü ───────────────────────────────────────

_YARIM_ISLEM = r"""
import os, sqlite3, sys
bag = sqlite3.connect(sys.argv[1], isolation_level=None)
bag.execute("PRAGMA cache_size=5")
bag.execute("BEGIN")
for i in range(5000):
    bag.execute("INSERT INTO fiyat (deger) VALUES (?)", (-1.0 - i,))
os._exit(1)                       # commit yok: konsol penceresi kapatıldı
"""


def test_sicak_gunlukte_yedek_alinir_yarim_islem_yok(vt):
    """Yazma ortasında öldürülen süreç `-journal` bırakır; `mode=ro` onu geri
    saramaz. Yedek yine alınmalı ve yarım işlemin satırlarını içermemeli."""
    import subprocess
    import sys

    with closing(sqlite3.connect(vt)) as bag:
        assert bag.execute("PRAGMA journal_mode").fetchone() == ("delete",)
    subprocess.run([sys.executable, "-c", _YARIM_ISLEM, str(vt)], check=False)
    assert vt.with_name(vt.name + "-journal").is_file(), "sıcak günlük oluşmadı"

    s = yedek_al(vt)
    assert s.durum == "alindi", s.sebep
    with closing(sqlite3.connect(s.yol)) as bag:
        assert bag.execute("SELECT deger FROM fiyat").fetchall() == [(45000.5,)]


# ── Kilitli kaynak ────────────────────────────────────────────────

def test_kilitli_kaynakta_suresiz_beklemez(vt, monkeypatch):
    import time

    monkeypatch.setattr(yedek, "KOPYA_ZAMAN_ASIMI_SN", 1)
    kilit = sqlite3.connect(vt, isolation_level=None)
    try:
        kilit.execute("BEGIN EXCLUSIVE")
        kilit.execute("INSERT INTO fiyat (deger) VALUES (1.0)")
        bas = time.monotonic()
        s = yedek_al(vt)
        sure = time.monotonic() - bas
    finally:
        kilit.execute("ROLLBACK")
        kilit.close()
    assert s.durum == "hata" and "kilitli" in s.sebep, s.sebep
    assert sure < 5, sure
    assert klasor_icerigi(vt) == []                  # .tmp kalmadı


# ── Ad, veritabanının adını taşır ─────────────────────────────────

def _baska_vt(tmp_path, ad="test.sqlite"):
    yol = tmp_path / ad
    with closing(sqlite3.connect(yol)) as bag:
        bag.execute("CREATE TABLE t (x)")
        bag.commit()
    return yol


def test_ayni_klasorde_iki_veritabani_ayri_yedeklenir(vt, tmp_path):
    diger = _baska_vt(tmp_path)
    assert yedek_al(diger).durum == "alindi"
    assert yedek_al(vt).durum == "alindi"            # "vardi" diye atlanmadı
    assert klasor_icerigi(vt) == ["keepmoney-2026-12-03.sqlite",
                                  "test-2026-12-03.sqlite"]


def test_dondurme_baska_veritabaninin_yedeklerine_dokunmaz(vt, tmp_path):
    diger = _baska_vt(tmp_path)
    yedek_al(diger, GUN - timedelta(days=30))
    for i in range(8):
        yedek_al(vt, GUN + timedelta(days=i))
    icerik = klasor_icerigi(vt)
    assert "test-2026-11-03.sqlite" in icerik
    assert len([a for a in icerik if a.startswith("keepmoney-")]) == 7


def test_son_yedek_tarihi_yalnizca_kendi_adini_gorur(vt, tmp_path):
    diger = _baska_vt(tmp_path)
    yedek_al(diger, GUN + timedelta(days=5))
    assert son_yedek_tarihi(url(vt)) is None
    yedek_al(vt, GUN)
    assert son_yedek_tarihi(url(vt)) == GUN
    assert son_yedek_tarihi(url(diger)) == GUN + timedelta(days=5)


def test_ozel_karakterli_ad_kaliba_kacislanir(tmp_path):
    """`re.escape`: `k.m` adlı veritabanı `kXm-…` yedeklerini sayamaz."""
    vt = _baska_vt(tmp_path, "k.m.sqlite")
    (tmp_path / "yedekler").mkdir()
    (tmp_path / "yedekler" / "kXm-2099-01-01.sqlite").write_bytes(b"x")
    assert son_yedek_tarihi(url(vt)) is None
    yedek_al(vt)
    assert son_yedek_tarihi(url(vt)) == GUN
