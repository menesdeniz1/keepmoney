"""F5 — kargo / ek maliyet alanı.

Kural (`servisler/izleme.py::etkin_fiyat`): ek maliyet izleme başına
(`watches.ek_maliyet`). Hedefle ya da bütçeyle yapılan her karşılaştırma
ETKİN fiyatla (ürün fiyatı + ek): hedef/acil, set toplamı, karşılaştırma
sırası ve uzaklığı, ALIM_SONRASI, tarama sıklığındaki hedefe yakınlık.
Fiyat hareketi (seri, sinyal, YUZDE, DIP, fırsatlar, koruma katmanı) ham
kalır. `kilitli_fiyat` ödenen toplamdır, ek bir daha eklenmez. 0
reddedilir, kaldırmak için None.
"""
from __future__ import annotations

import json
import math
from datetime import timedelta

import pydantic
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import analiz, cli, semalar
from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import PARA_UST_SINIR, Alert, PriceReading
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import setler as set_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.throttle import HostThrottle
from keepmoney.worker import ARALIK_MIN_DK, Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_bayat_fiyat import ESKI, TAZE, _api_girisi, _izleme, _kullanici, _set
from tests.test_bot import _v1_temiz
from tests.test_worker import SahteCekici, urun_sayfasi


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


@pytest.fixture
def db_uretim(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


@pytest.fixture
def istemci(fabrika):
    app = uygulama_olustur()

    def test_db():
        s = fabrika()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c


def _cli(fabrika, capsys, *argv):
    kod = cli.main(list(argv), oturum_fabrikasi=fabrika)
    c = capsys.readouterr()
    return kod, c.out, c.err


# ─────────────────────────── servis ───────────────────────────

@pytest.mark.parametrize("fiyat, ek, okuma_once, beklenen", [
    (17900.0, None, TAZE, "hedefte"),
    (17900.0, 500.0, TAZE, "uzak"),        # ham hedefin altında, etkin üstünde
    (17400.0, 500.0, TAZE, "hedefte"),
    (17400.0, 500.0, ESKI, "eski"),
    (17900.0, 500.0, ESKI, "uzak"),        # etkin üstündeyse yaş sorulmaz
])
def test_hedef_durumu_ek_maliyetle(db, fiyat, ek, okuma_once, beklenen):
    w = _izleme(db, "Ürün", fiyat=fiyat, okuma_once=okuma_once, hedef=18000.0,
                ek_maliyet=ek)
    izleme_svc.izlemeleri_isle(db, [w])
    assert izleme_svc.hedef_durumu(w) == beklenen


def test_hedef_durumu_sinirda_yuvarlama(db):
    """18999.9 + 0.2 ham toplamı 19000.100000000002: yuvarlanmasa 19.000,10
    hedefi "uzak" kalırdı."""
    w = _izleme(db, "Sınır", fiyat=18999.9, hedef=19000.1, ek_maliyet=0.2)
    izleme_svc.izlemeleri_isle(db, [w])
    assert izleme_svc.etkin_fiyat(w) == 19000.1
    assert izleme_svc.hedef_durumu(w) == "hedefte"


def test_izlemeleri_isle_etkin_fiyat_yazar_yanit_zorunlu(db):
    w = _izleme(db, "Ürün", fiyat=17400.0, hedef=18000.0, ek_maliyet=500.0)
    izleme_svc.izlemeleri_isle(db, [w])
    assert w.etkin_fiyat == 17900.0

    d = semalar.IzlemeYaniti.model_validate(w).model_dump()
    assert (d["ek_maliyet"], d["etkin_fiyat"]) == (500.0, 17900.0)
    del d["etkin_fiyat"]
    with pytest.raises(pydantic.ValidationError):
        semalar.IzlemeYaniti.model_validate(d)


def test_guncelle_ek_koyar_none_ile_kaldirir(db):
    w = _izleme(db, "Ürün", fiyat=900.0)
    k = _kullanici(db)

    w = izleme_svc.guncelle(db, k, w.id, ek_maliyet=500)
    assert (w.ek_maliyet, w.etkin_fiyat) == (500.0, 1400.0)

    w = izleme_svc.guncelle(db, k, w.id, ek_maliyet=None)
    assert (w.ek_maliyet, w.etkin_fiyat) == (None, 900.0)


@pytest.mark.parametrize("deger", [
    0, -1, math.inf, math.nan, True, PARA_UST_SINIR + 0.01])
def test_guncelle_ek_gecersiz_degerler(db, deger):
    w = _izleme(db, "Ürün", ek_maliyet=300.0)
    k = _kullanici(db)
    with pytest.raises(izleme_svc.GecersizDeger):
        izleme_svc.guncelle(db, k, w.id, ek_maliyet=deger)
    db.rollback()
    db.expire_all()
    assert izleme_svc.izleme_getir(db, k, w.id).ek_maliyet == 300.0


def test_ek_degisimi_bildirim_gecmisi_ve_susturmayi_korur(db):
    simdi = utc_simdi().replace(microsecond=0)
    w = _izleme(db, "Ürün", son_bildirim_ts=simdi, son_bildirim_fiyat=850.0,
                sustur_bitis=simdi + timedelta(days=3))
    w = izleme_svc.guncelle(db, _kullanici(db), w.id, ek_maliyet=200)
    assert (w.son_bildirim_ts, w.son_bildirim_fiyat, w.sustur_bitis) == (
        simdi, 850.0, simdi + timedelta(days=3))


def test_firsatlar_ek_maliyetten_etkilenmez(db):
    eksiz = _izleme(db, "Eksiz", sinyal="dip").id
    ekli = _izleme(db, "Ekli", sinyal="dip", ek_maliyet=5000.0).id
    bulunan = {w.id for w in izleme_svc.firsatlar(db, _kullanici(db))}
    assert bulunan == {eksiz, ekli}


# ─────────────────────────── kilit ───────────────────────────

def test_aldim_fiyatsiz_ek_dahil_sabitler(db):
    w = _izleme(db, "Ürün", fiyat=18499.0, ek_maliyet=500.0)
    w = izleme_svc.aldim(db, _kullanici(db), w.id)
    assert w.kilitli_fiyat == 18999.0


def test_aldim_fiyatli_tutari_aynen_yazar(db):
    w = _izleme(db, "Ürün", fiyat=18499.0, ek_maliyet=500.0)
    w = izleme_svc.aldim(db, _kullanici(db), w.id, 18000.0)
    assert w.kilitli_fiyat == 18000.0


def test_patch_ayni_istekte_kilit_ve_ek(db):
    w = _izleme(db, "Ürün", fiyat=900.0)
    w = izleme_svc.guncelle(db, _kullanici(db), w.id, kilitli=True, ek_maliyet=300)
    assert w.kilitli_fiyat == 1200.0


def test_kilitliyken_ek_degisimi_kilitli_fiyati_degistirmez(db):
    w = _izleme(db, "Ürün", fiyat=900.0)
    k = _kullanici(db)
    izleme_svc.aldim(db, k, w.id)
    w = izleme_svc.guncelle(db, k, w.id, ek_maliyet=500)
    assert (w.kilitli_fiyat, w.ek_maliyet) == (900.0, 500.0)


def test_vazgec_ek_maliyeti_korur(db):
    w = _izleme(db, "Ürün", fiyat=900.0, ek_maliyet=150.0)
    k = _kullanici(db)
    izleme_svc.aldim(db, k, w.id)
    w = izleme_svc.vazgec(db, k, w.id)
    assert (w.kilitli, w.kilitli_fiyat, w.ek_maliyet) == (False, None, 150.0)


# ─────────────────────────── set ───────────────────────────

def test_uye_fiyati(db):
    kilitsiz = _izleme(db, "Kilitsiz", fiyat=900.0, ek_maliyet=500.0)
    kilitli = _izleme(db, "Kilitli", fiyat=900.0, kilitli=True,
                      kilitli_fiyat=1000.0, ek_maliyet=500.0)
    eski = _izleme(db, "Eski", fiyat=900.0, okuma_once=ESKI, ek_maliyet=500.0)
    alinamaz = _izleme(db, "Alınamaz", fiyat=900.0, ek_maliyet=500.0)
    alinamaz.product.sources[0].durum = "STOKTA_YOK"
    db.commit()
    urun_svc.fiyat_yasini_isle(
        db, [w.product for w in (kilitsiz, kilitli, eski, alinamaz)])

    assert set_svc.uye_fiyati(kilitsiz) == 1400.0
    assert set_svc.uye_fiyati(kilitli) == 1000.0       # ek ikinci kez eklenmez
    assert set_svc.uye_fiyati(eski) is None
    assert set_svc.uye_fiyati(alinamaz) is None


def test_set_ozet_ham_butce_altinda_etkin_ustunde_hedefte_degil(db):
    a = _izleme(db, "A", fiyat=900.0, ek_maliyet=200.0)
    b = _izleme(db, "B", fiyat=800.0)
    c = _izleme(db, "C", fiyat=700.0, kilitli=True, kilitli_fiyat=500.0,
                ek_maliyet=100.0)
    # Ham toplam 900 + 800 + 500 = 2200 ≤ 2300; etkin 1100 + 800 + 500 = 2400.
    s = _set(db, a, b, c, butce=2300.0)

    o = set_svc.ozet(db, s)

    assert o["toplam"] == 2400.0
    assert o["hedefte"] is False
    uyeler = {u["izleme_id"]: u for u in o["uyeler"]}
    assert sum(u["fiyat"] for u in o["uyeler"]) == o["toplam"]
    assert (uyeler[a.id]["fiyat"], uyeler[a.id]["ek_maliyet"]) == (1100.0, 200.0)
    assert (uyeler[c.id]["fiyat"], uyeler[c.id]["ek_maliyet"]) == (500.0, None)
    semalar.SetYaniti.model_validate(o)                # şemaya uyar


def test_karsilastir_ek_dahil_siralar(db):
    a = _izleme(db, "A", fiyat=18000.0, hedef=18500.0, ek_maliyet=1000.0)
    b = _izleme(db, "B", fiyat=18500.0, hedef=None)
    c = _izleme(db, "C", fiyat=19000.0, hedef=None, kilitli=True,
                kilitli_fiyat=18700.0, ek_maliyet=300.0)
    s = _set(db, a, b, c)

    veri = set_svc.karsilastir(db, set_svc.getir(db, _kullanici(db), s.id))

    assert [r["izleme_id"] for r in veri["uyeler"]] == [b.id, c.id, a.id]
    satir = {r["izleme_id"]: r for r in veri["uyeler"]}
    assert (satir[a.id]["fiyat"], satir[a.id]["etkin_fiyat"]) == (18000.0, 19000.0)
    assert satir[a.id]["hedefe_uzaklik_tl"] == 500.0
    assert satir[a.id]["hedefte"] is False
    assert (satir[c.id]["etkin_fiyat"], satir[c.id]["ek_maliyet"]) == (18700.0, None)
    for r in veri["uyeler"]:
        semalar.KarsilastirmaSatiri.model_validate(r)


def test_set_gecmisi_ek_maliyeti_her_gune_ekler_kilitliye_eklemez(db):
    a = _izleme(db, "A", fiyat=900.0, ek_maliyet=100.0)
    b = _izleme(db, "B", fiyat=900.0, kilitli=True, kilitli_fiyat=500.0,
                ek_maliyet=50.0)
    s = _set(db, a, b)

    noktalar = set_svc.gecmis(db, _kullanici(db), s.id)

    assert [n["toplam"] for n in noktalar] == [1500.0]
    assert noktalar[-1]["toplam"] == set_svc.ozet(db, s)["toplam"]


# ─────────────────────────── API ───────────────────────────

def test_api_patch_ek_maliyet(istemci, db):
    b = _api_girisi(istemci)
    w = _izleme(db, "Ürün", fiyat=900.0, eposta="api@ornek.com").id

    y = istemci.patch(f"/api/izlemeler/{w}", headers=b, json={"ek_maliyet": 500})
    assert y.status_code == 200
    assert (y.json()["ek_maliyet"], y.json()["etkin_fiyat"]) == (500.0, 1400.0)

    for gecersiz in (0, -5):
        y = istemci.patch(f"/api/izlemeler/{w}", headers=b,
                          json={"ek_maliyet": gecersiz})
        assert y.status_code == 422

    y = istemci.patch(f"/api/izlemeler/{w}", headers=b, json={"ek_maliyet": None})
    assert y.status_code == 200
    assert (y.json()["ek_maliyet"], y.json()["etkin_fiyat"]) == (None, 900.0)


def test_api_detay_ek_alanlari(istemci, db):
    b = _api_girisi(istemci)
    w = _izleme(db, "Ürün", fiyat=900.0, ek_maliyet=500.0, eposta="api@ornek.com").id
    d = istemci.get(f"/api/izlemeler/{w}", headers=b).json()
    assert (d["ek_maliyet"], d["etkin_fiyat"]) == (500.0, 1400.0)
    liste = istemci.get("/api/izlemeler", headers=b).json()
    assert (liste[0]["ek_maliyet"], liste[0]["etkin_fiyat"]) == (500.0, 1400.0)


def test_cli_detay_ek_alanlari(fabrika, db, capsys):
    w = _izleme(db, "Ürün", fiyat=900.0, ek_maliyet=500.0).id
    kod, out, _ = _cli(fabrika, capsys, "detay", str(w), "--json")
    assert kod == 0
    d = json.loads(out)
    assert (d["ek_maliyet"], d["etkin_fiyat"]) == (500.0, 1400.0)


# ─────────────────────────── worker ───────────────────────────

def _uyar(db, w, fiyat, gecmis=None) -> list[Alert]:
    """Ürünün fiyatını `fiyat` yapıp uyarı üretir; izlemenin uyarıları."""
    urun = w.product
    urun.guncel_fiyat = fiyat
    t = Tarayici(db, SahteCekici({}), HostThrottle(min_gap=0))
    t.uyari_uret(urun, None, gecmis=gecmis if gecmis is not None else [])
    db.commit()
    return (db.query(Alert).filter(Alert.watch_id == w.id)
            .order_by(Alert.id).all())


def test_worker_hedef_etkin_fiyatla(db_uretim):
    db = db_uretim
    w = _izleme(db, "Ürün", fiyat=17900.0, okuma_once=None, hedef=18000.0,
                ek_maliyet=500.0)

    assert _uyar(db, w, 17900.0) == []               # etkin 18.400 > hedef

    uyarilar = _uyar(db, w, 17400.0)
    assert [u.tur for u in uyarilar] == ["HEDEF"]
    assert uyarilar[0].mesaj.startswith(
        "17.400,00 TL + 500,00 TL ek maliyet = 17.900,00 TL (hedef 18.000,00 TL) · ")
    assert w.son_bildirim_fiyat == 17400.0            # fren HAM fiyatla


def test_worker_hedef_metni_eksiz_degismedi(db_uretim):
    w = _izleme(db_uretim, "Ürün", fiyat=17900.0, okuma_once=None, hedef=18000.0)
    uyarilar = _uyar(db_uretim, w, 17400.0)
    assert uyarilar[0].mesaj.startswith("17.400,00 TL (hedef 18.000,00 TL) · ")


def test_worker_acil_etkin_fiyatla(db_uretim):
    db = db_uretim
    hedef = _izleme(db, "Hedef", fiyat=18500.0, okuma_once=None, hedef=18000.0,
                    acil_fiyat=17500.0, ek_maliyet=500.0)
    acil = _izleme(db, "Acil", fiyat=18500.0, okuma_once=None, hedef=18000.0,
                   acil_fiyat=17500.0, ek_maliyet=500.0)

    # 17.200 + 500 = 17.700: hedefin altında, acilin üstünde.
    assert _uyar(db, hedef, 17200.0)[0].baslik.startswith("🎯")
    # 16.900 + 500 = 17.400: acilin altında.
    assert _uyar(db, acil, 16900.0)[0].baslik.startswith("🚨 ACİL")


def test_worker_yuzde_ve_dip_ek_maliyetten_etkilenmez(db_uretim):
    db = db_uretim
    simdi = utc_simdi()
    gecmis = [analiz.Okuma(ts=simdi - timedelta(days=g), fiyat=20000.0)
              for g in range(1, 11)]
    eksiz = _izleme(db, "Eksiz", fiyat=20000.0, okuma_once=None, hedef=None,
                    dusus_yuzdesi=15)
    ekli = _izleme(db, "Ekli", fiyat=20000.0, okuma_once=None, hedef=None,
                   dusus_yuzdesi=15, ek_maliyet=5000.0)

    turler_eksiz = [u.tur for u in _uyar(db, eksiz, 16000.0, gecmis)]
    turler_ekli = [u.tur for u in _uyar(db, ekli, 16000.0, gecmis)]

    assert "YUZDE" in turler_eksiz
    assert turler_ekli == turler_eksiz


def test_worker_set_hedef_etkin_toplamla(db_uretim):
    db = db_uretim
    a = _izleme(db, "A", fiyat=900.0, hedef=None, ek_maliyet=200.0)
    b = _izleme(db, "B", fiyat=800.0, hedef=None)
    c = _izleme(db, "C", fiyat=700.0, hedef=None, kilitli=True,
                kilitli_fiyat=100.0, ek_maliyet=50.0)
    # Ham 900 + 800 + 100 = 1800 ≤ 1850; etkin 1100 + 800 + 100 = 2000.
    _set(db, a, b, c, butce=1850.0)

    assert _uyar(db, a, 900.0) == []

    # 650 + 200 + 800 + 100 = 1750 (kilitliye ek eklenseydi 1800).
    uyarilar = _uyar(db, a, 650.0)
    assert [u.tur for u in uyarilar] == ["SET_HEDEF"]
    mesaj = uyarilar[0].mesaj
    assert mesaj.startswith("Toplam 1.750,00 TL (bütçe 1.850,00 TL)")
    assert "  • A: 850₺ (ek maliyet dahil)" in mesaj
    assert "  • C: 100₺\n" in mesaj + "\n"


def test_worker_alim_sonrasi_etkin_fiyatla(db_uretim):
    db = db_uretim
    w = _izleme(db, "Ürün", fiyat=19000.0, okuma_once=None, hedef=None,
                kilitli=True, kilitli_fiyat=18999.0, ek_maliyet=500.0,
                kilit_ts=utc_simdi() - timedelta(days=1))

    assert _uyar(db, w, 18700.0) == []               # etkin 19.200 ≥ ödenen

    uyarilar = _uyar(db, w, 18400.0)
    assert [u.tur for u in uyarilar] == ["ALIM_SONRASI"]
    assert ("Ödediğin 18.999,00 TL, şimdi 18.900,00 TL (ek maliyet dahil) "
            "(99,00 TL daha ucuz)") in uyarilar[0].mesaj


def test_sonraki_aralik_etkin_hedefe_yakinlik(db_uretim):
    db = db_uretim
    w = _izleme(db, "Ürün", fiyat=20000.0, okuma_once=None, hedef=23000.0)
    t = Tarayici(db, SahteCekici({}), HostThrottle(min_gap=0))
    assert t._sonraki_aralik(w.product, gecmis=[]) == 180      # %15 uzak

    w.ek_maliyet = 2500.0                                      # etkin 22.500
    db.commit()
    assert t._sonraki_aralik(w.product, gecmis=[]) == ARALIK_MIN_DK


def test_ek_maliyet_fiyat_serisine_yazilmaz(db_uretim):
    db = db_uretim
    w = _izleme(db, "Ürün", fiyat=None, okuma_once=None, hedef=None,
                ek_maliyet=500.0)
    url = w.product.sources[0].url
    t = Tarayici(db, SahteCekici({url: urun_sayfasi("17400")}), HostThrottle(min_gap=0))

    t.urun_tara(w.product)
    db.commit()

    assert [r.fiyat for r in db.query(PriceReading).all()] == [17400.0]
    assert w.product.guncel_fiyat == 17400.0


def test_koruma_hedefi_ek_maliyetten_etkilenmez(db_uretim):
    w = _izleme(db_uretim, "Ürün", hedef=18000.0, ek_maliyet=5000.0)
    t = Tarayici(db_uretim, SahteCekici({}), HostThrottle(min_gap=0))
    assert t._en_dusuk_hedef(w.product_id) == 18000.0


# ─────────────────────────── CLI ───────────────────────────

def test_cli_ek_maliyet_yazar_kaldirir(fabrika, db, capsys):
    assert "ek-maliyet" in cli.YAZAN_KOMUTLAR
    w = _izleme(db, "Ürün", fiyat=18499.0, hedef=18000.0).id

    kod, out, _ = _cli(fabrika, capsys, "ek-maliyet", str(w), "500")
    assert kod == 0
    assert out.splitlines() == [
        (f"#{w} ek maliyet: 500,00 TL · şimdi 18.499,00 TL + 500,00 TL ek maliyet "
         "= 18.999,00 TL"),
        "Hedef 18.000,00 TL, hedefe 999,00 TL var",
        ("Not: hedef, acil fiyat ve set bütçesi artık ek maliyet dahil tutarla "
         "karşılaştırılır. Hedefi kargoyu düşerek girdiysen toplam tutara çek: "
         f"hedef {w} <toplam>"),
    ]

    kod, out, _ = _cli(fabrika, capsys, "ek-maliyet", str(w), "250", "--json")
    assert kod == 0
    d = json.loads(out)
    assert (d["ek_maliyet"], d["etkin_fiyat"]) == (250.0, 18749.0)

    kod, out, _ = _cli(fabrika, capsys, "ek-maliyet", str(w), "yok")
    assert (kod, out.strip()) == (0, f"#{w} ek maliyet kaldırıldı.")

    for gecersiz in ("0", "abc"):
        kod, out, err = _cli(fabrika, capsys, "ek-maliyet", str(w), gecersiz)
        assert kod == 1
        assert "Tutar anlaşılamadı" in out + err
    db.expire_all()
    assert izleme_svc.izleme_getir(db, _kullanici(db), w).ek_maliyet is None


def test_cli_ek_maliyet_eksi_tutari_reddeder(fabrika, db, capsys):
    """parse_tl işareti yutar; "-500" sessizce 500 olarak yazılmamalı."""
    w = _izleme(db, "Ürün", fiyat=18499.0).id
    kod, _, _ = _cli(fabrika, capsys, "ek-maliyet", str(w), "300")
    assert kod == 0

    for eksi in ("-500", " -1.250,50"):
        kod, out, err = _cli(fabrika, capsys, "ek-maliyet", str(w), eksi)
        assert kod == 1
        assert "sıfırdan büyük olmalı" in out + err
    db.expire_all()
    assert izleme_svc.izleme_getir(db, _kullanici(db), w).ek_maliyet == 300.0


def test_cli_ek_maliyet_kilitli_izlemede_odeneni_hatirlatir(fabrika, db, capsys):
    w = _izleme(db, "Ürün", fiyat=900.0, hedef=None, kilitli=True,
                kilitli_fiyat=900.0).id
    kod, out, _ = _cli(fabrika, capsys, "ek-maliyet", str(w), "100")
    assert kod == 0
    assert out.splitlines()[-1] == (
        'Bu izleme "alındı" işaretli: ödenen tutar (900,00 TL) değişmedi; ek '
        f"maliyeti içermiyorsa düzelt: aldim {w} <toplam>")


def test_cli_satirlari_ek_yokken_degismez_varken_ek_metni(fabrika, db, capsys):
    eksiz = _izleme(db, "Eksiz", fiyat=900.0)
    ekli = _izleme(db, "Ekli", fiyat=900.0, ek_maliyet=100.0)
    kilitli = _izleme(db, "Kilitli", fiyat=900.0, kilitli=True,
                      kilitli_fiyat=950.0, ek_maliyet=50.0)
    s = _set(db, eksiz, ekli, kilitli)

    _, liste, _ = _cli(fabrika, capsys, "liste")
    yas = " (1 gün önceki fiyat)"            # `_izleme`nin okuması 1 gün önce
    assert f"    fiyat 900,00 TL{yas} · hedef" in liste
    assert f"    fiyat 900,00 TL + 100,00 TL ek maliyet = 1.000,00 TL{yas} · hedef" in liste

    _, detay, _ = _cli(fabrika, capsys, "detay", str(ekli.id))
    assert ("Ek maliyet: 100,00 TL · ek maliyet dahil 1.000,00 TL (hedef, acil "
            "fiyat ve set bütçesi bununla karşılaştırılır)") in detay
    _, detay, _ = _cli(fabrika, capsys, "detay", str(eksiz.id))
    assert "Ek maliyet" not in detay

    _, setler, _ = _cli(fabrika, capsys, "setler")
    assert f"    - #{eksiz.id} Eksiz: 900,00 TL\n" in setler + "\n"
    assert f"    - #{ekli.id} Ekli: 1.000,00 TL (ek maliyet dahil)" in setler
    assert f"    - #{kilitli.id} Kilitli: 950,00 TL (kilitli)" in setler

    _, karsi, _ = _cli(fabrika, capsys, "karsilastir", str(s.id))
    assert "    900,00 TL + 100,00 TL ek maliyet = 1.000,00 TL" in karsi
    assert "    950,00 TL" in karsi                    # kilitli: ödenen, ek yok
    assert "950,00 TL + " not in karsi


def test_cli_aldim_ek_notu(fabrika, db, capsys):
    ekli = _izleme(db, "Ekli", fiyat=900.0, ek_maliyet=100.0).id
    eksiz = _izleme(db, "Eksiz", fiyat=900.0).id

    _, out, _ = _cli(fabrika, capsys, "aldim", str(ekli))
    assert ("set toplamına ödenen fiyatla girer (ek maliyet dahil sayılır, "
            f"ayrıca eklenmez). Geri almak için: vazgec {ekli}") in out
    assert "alındı: 1.000,00 TL" in out

    _, out, _ = _cli(fabrika, capsys, "aldim", str(eksiz))
    assert ("set toplamına ödenen fiyatla girer. Geri almak için: "
            f"vazgec {eksiz}") in out


# ─────────────────────────── bot ───────────────────────────

def test_bot_liste_ek_isareti_ve_kalan(db):
    w = _izleme(db, "Ekli", fiyat=17900.0, hedef=18000.0, ek_maliyet=500.0)
    metin = kartlar.liste_metni(izleme_svc.izlemeler(db, _kullanici(db)))
    satir = next(s for s in metin.splitlines() if "Ekli" in s)
    # T2 — okuma dün (`TAZE`): yaş metni servisten satırın sonuna eklenir.
    assert satir == f"• #{w.id} Ekli — *17.900,00 TL* (+500₺ ek) → 400₺ · 1 gün önceki fiyat"
    assert "-" not in satir


def test_bot_kart_ek_satiri_ve_kalan(db):
    ekli = _izleme(db, "Ekli", fiyat=17900.0, hedef=18000.0, ek_maliyet=500.0)
    eksiz = _izleme(db, "Eksiz", fiyat=17900.0, hedef=17000.0)
    izleme_svc.izlemeleri_isle(db, [ekli, eksiz])

    kart = kartlar.urun_karti(ekli, None, "yorum")
    assert "➕ 500,00 TL ek maliyet → 18.400,00 TL" in kart
    assert "🎯 Hedefin: 18.000,00 TL (400₺ kaldı)" in kart

    kart = kartlar.urun_karti(eksiz, None, "yorum")
    assert "➕" not in kart
    assert "🎯 Hedefin: 17.000,00 TL (900₺ kaldı)" in kart


def test_bot_kart_ek_satiri_v1_temiz(db):
    w = _izleme(db, "Kingston_Fury *RGB*", fiyat=17900.0, ek_maliyet=500.0)
    izleme_svc.izlemeleri_isle(db, [w])
    duz, _ = _v1_temiz(kartlar.urun_karti(w, None, "yorum"))
    assert "➕ 500,00 TL ek maliyet → 18.400,00 TL" in duz


def test_hedef_kondu_metni_etkin(db):
    uzak = _izleme(db, "Uzak", fiyat=17900.0, hedef=18000.0, ek_maliyet=500.0)
    eski = _izleme(db, "Eski", fiyat=17000.0, okuma_once=ESKI, hedef=18000.0,
                   ek_maliyet=500.0)
    izleme_svc.izlemeleri_isle(db, [uzak, eski])

    assert "Şu an 18.400,00 TL (ek maliyet dahil) — 400₺ kaldı" in (
        kartlar.hedef_kondu_metni(uzak, 18000.0))
    assert "Şu an 17.500,00 TL (ek maliyet dahil) — fiyat eski, hedefte sayılmadı" in (
        kartlar.hedef_kondu_metni(eski, 18000.0))


def test_hedef_secim_klavyesi_etkin_taban(db):
    w = _izleme(db, "Ürün", fiyat=17900.0, ek_maliyet=500.0)
    satirlar = kartlar.hedef_secim_klavyesi(w.id, izleme_svc.etkin_fiyat(w))
    assert satirlar[1][0]["text"] == "%5 altı → 17.480₺"
