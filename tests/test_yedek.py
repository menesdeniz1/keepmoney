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
    yol = tmp_path / "km.sqlite"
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
