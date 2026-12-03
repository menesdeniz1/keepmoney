"""H takip düzeltmeleri (kod analizi, 3 Aralık 2026).

1. Set rotalarında değer hatası 400 döner: "böyle bir set yok" (404) ya da
   yakalanmamış istisna (500) değil.
2. Set geçmişi penceresi Türkiye gününün başından başlar: ilk gün yarım
   kesilip yanlış günlük minimum üretmez.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest

from keepmoney.models import PriceReading
from keepmoney.servisler import setler
from keepmoney.zaman import tr_gun_baslangici
from tests.test_duzeltme_api import _giris, istemci, oturum_fabrikasi  # noqa: F401
from tests.test_duzeltme_servis import db, kul, set_kur, uye  # noqa: F401

# ───────────── 1. Set değer hataları: 400 ─────────────


def test_set_deger_hatasi_gecersiz_deger_ve_set_hatasinin_alt_sinifi(db):  # noqa: F811
    u = kul(db)
    assert issubclass(setler.GecersizDeger, setler.SetHatasi)
    with pytest.raises(setler.GecersizDeger):
        setler.olustur(db, u, "   ")
    with pytest.raises(setler.GecersizDeger):
        setler.olustur(db, u, "x", hedef_butce=0.001)


def test_set_guncelle_deger_hatasi_bulunamadidan_ayrilir(db):  # noqa: F811
    u = kul(db)
    s = setler.olustur(db, u, "PC")
    with pytest.raises(setler.GecersizDeger):
        setler.guncelle(db, u, s.id, ad="   ")
    db.rollback()
    with pytest.raises(setler.GecersizDeger):
        setler.guncelle(db, u, s.id, renk="mavi")          # bilinmeyen alan
    db.rollback()
    with pytest.raises(setler.GecersizDeger):
        setler.guncelle(db, u, s.id, hedef_butce=0.001)
    db.rollback()
    with pytest.raises(setler.SetHatasi) as e:
        setler.guncelle(db, u, s.id + 999, ad="X")
    assert not isinstance(e.value, setler.GecersizDeger)


def test_set_patch_servis_deger_hatasi_400_doner_404_degil(istemci, monkeypatch):  # noqa: F811
    b = _giris(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()

    def reddet(*_a, **_k):
        raise setler.GecersizDeger("Geçersiz hedef_butce: sınır dışı")

    monkeypatch.setattr(setler, "guncelle", reddet)
    r = istemci.patch(f"/api/setler/{s['id']}", headers=b, json={"ad": "Ev"})
    assert r.status_code == 400
    assert "Geçersiz hedef_butce" in r.text


def test_set_patch_ad_null_yok_sayilir_ad_degismez(istemci):  # noqa: F811
    # `ad` temizlenebilir alan değil: açık null "dokunma" sayılır (ortak kural).
    b = _giris(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    r = istemci.patch(f"/api/setler/{s['id']}", headers=b, json={"ad": None})
    assert r.status_code == 200
    assert r.json()["ad"] == "PC"


def test_set_patch_olmayan_set_404_kalir(istemci):  # noqa: F811
    b = _giris(istemci)
    r = istemci.patch("/api/setler/999", headers=b, json={"ad": "X"})
    assert r.status_code == 404


def test_set_post_servis_deger_hatasi_400_doner_500_degil(istemci, monkeypatch):  # noqa: F811
    # Şema bugün servisle aynı sınırları uyguluyor; iki kural ayrışırsa
    # servisin reddi yakalanmamış istisna (500) olmamalı.
    def reddet(*_a, **_k):
        raise setler.GecersizDeger("Set adı boş olamaz")

    monkeypatch.setattr(setler, "olustur", reddet)
    b = _giris(istemci)
    r = istemci.post("/api/setler", headers=b, json={"ad": "PC"})
    assert r.status_code == 400
    assert "Set adı boş olamaz" in r.text


# ───────────── 2. Set geçmişi: ilk gün tam gün ─────────────


def test_tr_gun_baslangici_naive_utc_doner():
    # Europe/Istanbul UTC+3: 3 Aralık'ın başı 2 Aralık 21:00 UTC.
    assert tr_gun_baslangici(date(2026, 12, 3)) == datetime(2026, 12, 2, 21, 0)


def test_set_gecmisi_ilk_gun_yarim_kesilmez(db, monkeypatch):  # noqa: F811
    simdi = datetime(2026, 12, 3, 12, 0)                  # UTC (TR 15:00)
    monkeypatch.setattr(setler, "utc_simdi", lambda: simdi)
    u = kul(db)
    w = uye(db, u, 0)                                     # okumasız üye
    kaynak_id = w.product.sources[0].id
    # Pencere sınırı anı 2025-12-03 12:00 UTC; o TR günü 2025-12-02 21:00
    # UTC'de başlar. Aynı TR gününün sabah okuması (90) sınır anından önce
    # olsa da o günün minimumudur; önceki TR gününün okuması (50) dışarıda.
    for ts, fiyat in [(datetime(2025, 12, 2, 20, 0), 50.0),
                      (datetime(2025, 12, 3, 6, 0), 90.0),
                      (datetime(2025, 12, 3, 13, 0), 100.0),
                      (datetime(2026, 12, 2, 10, 0), 110.0)]:
        db.add(PriceReading(product_id=w.product_id, source_id=kaynak_id,
                            fiyat=fiyat, ts=ts))
    s = set_kur(db, u, [w])

    noktalar = setler.gecmis(db, u, s.id)

    assert [(n["gun"], n["toplam"]) for n in noktalar] == [
        (date(2025, 12, 3), 90.0), (date(2026, 12, 2), 110.0)]
