"""V2 (MIMARI K80): seyrek veride DIP ve SAHTE_INDIRIM yazılmaz;
SAHTE_INDIRIM DIP'in gün şartı ve frenleriyle yazılır.

Kapsama karşılaştırmalarında veri AYNIDIR: bağlam gerçek okumalardan
hesaplanır, yalnızca `kapsam_gun` `dataclasses.replace` ile değiştirilir.
"""
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import analiz
from keepmoney.models import Alert, PriceReading
from keepmoney.zaman import utc_simdi
from tests.test_worker import OGLE_UTC, _saati_sabitle, kur


@pytest.fixture(autouse=True)
def _gunduz(monkeypatch):
    _saati_sabitle(monkeypatch, OGLE_UTC)


@pytest.fixture
def db_uretim(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def _say(db, tur):
    return db.query(Alert).filter(Alert.tur == tur).count()


def _baglam(t, p, **degisim):
    """Ürünün gerçek okumalarından bağlam; `degisim` yalnızca alanları ezer."""
    b = analiz.fiyat_baglami(t._okuma_gecmisi(p.id), p.guncel_fiyat)
    assert b is not None
    return replace(b, **degisim)


def _dip_kur(db, hedef=None, dusus_yuzdesi=None):
    """7 gün 1.000 + bugün 900: dip kırıldı, 8 okuma günü, kapsam 8 gün."""
    _, p, s, w, t = kur(db, fiyat="900.00", hedef=hedef)
    w.dusus_yuzdesi = dusus_yuzdesi
    simdi = utc_simdi()
    for gun in range(7, 0, -1):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1000.0,
                            ts=simdi - timedelta(days=gun)))
    db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=900.0, ts=simdi))
    p.guncel_fiyat = 900.0
    db.commit()
    return p, w, t


def _sahte_kur(db, eski_gun=8):
    """`eski_gun` gün 1.000, son iki gün 1.500, fiyat 1.500 → 1.200: medyan
    1.000'in %20 üstünde "indirim". Okuma günü = eski_gun + 2."""
    _, p, s, w, t = kur(db, fiyat="1200")
    simdi = utc_simdi()
    for gun in range(eski_gun + 2, 2, -1):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1000.0,
                            ts=simdi - timedelta(days=gun)))
    for gun in (2, 1):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1500.0,
                            ts=simdi - timedelta(days=gun)))
    p.guncel_fiyat = 1200.0
    db.commit()
    return p, w, t


# ── 1. Düşük kapsamada DIP ve SAHTE_INDIRIM yazılmaz ─────────────

def test_dusuk_kapsamada_dip_yazilmaz(db_uretim):
    db = db_uretim
    p, _, t = _dip_kur(db)
    b = _baglam(t, p, kapsam_gun=30)                     # 8/30 < 1/3
    assert b.dusuk_kapsama

    t.uyari_uret(p, eski_fiyat=1000.0, baglam=b)
    db.commit()

    assert _say(db, "DIP") == 0


def test_yeterli_kapsamada_ayni_veriyle_dip_yazilir(db_uretim):
    db = db_uretim
    p, _, t = _dip_kur(db)
    b = _baglam(t, p, kapsam_gun=24)                     # tam 1/3: düşük değil
    assert not b.dusuk_kapsama

    t.uyari_uret(p, eski_fiyat=1000.0, baglam=b)
    db.commit()

    assert _say(db, "DIP") == 1


def test_seyrek_okunan_urunde_taramada_dip_yazilmaz(db_uretim):
    """Gerçek akış: 9 günde bir okunmuş 7 gün (63 günlük kapsam) + bugünkü
    tarama. Dip kırıldı ama aradaki günlerin fiyatı görülmedi."""
    db = db_uretim
    _, p, s, _, t = kur(db, fiyat="900.00")
    simdi = utc_simdi()
    for gun in range(63, 0, -9):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1000.0,
                            ts=simdi - timedelta(days=gun)))
    db.commit()

    t.urun_tara(p)
    db.commit()

    b = analiz.fiyat_baglami(t._okuma_gecmisi(p.id), 900.0)
    assert b.dusuk_kapsama and b.gun_sayisi >= analiz.UYARI_EN_AZ_GUN
    assert analiz.dip_kirildi_mi(t._okuma_gecmisi(p.id), 900.0)[0]
    assert _say(db, "DIP") == 0


def test_dusuk_kapsamada_sahte_indirim_yazilmaz(db_uretim):
    db = db_uretim
    p, _, t = _sahte_kur(db)
    b = _baglam(t, p, kapsam_gun=40)                     # 10/40 < 1/3
    assert b.dusuk_kapsama and b.sahte_indirim

    t.uyari_uret(p, eski_fiyat=1500.0, baglam=b)
    db.commit()

    assert _say(db, "SAHTE_INDIRIM") == 0


def test_yeterli_kapsamada_ayni_veriyle_sahte_indirim_yazilir(db_uretim):
    db = db_uretim
    p, _, t = _sahte_kur(db)
    b = _baglam(t, p, kapsam_gun=30)                     # tam 1/3
    assert not b.dusuk_kapsama and b.sahte_indirim

    t.uyari_uret(p, eski_fiyat=1500.0, baglam=b)
    db.commit()

    assert _say(db, "SAHTE_INDIRIM") == 1


def test_kapsama_bilinmiyorsa_dip_ve_sahte_indirim_eskisi_gibi(db_uretim):
    """`kapsam_gun == 0` (doldurulmamış): `dusuk_kapsama` False, fren yok."""
    db = db_uretim
    p, _, t = _dip_kur(db)
    t.uyari_uret(p, eski_fiyat=1000.0, baglam=_baglam(t, p, kapsam_gun=0))
    db.commit()
    assert _say(db, "DIP") == 1


def test_kapsama_bilinmiyorsa_sahte_indirim_eskisi_gibi(db_uretim):
    db = db_uretim
    p, _, t = _sahte_kur(db)
    t.uyari_uret(p, eski_fiyat=1500.0, baglam=_baglam(t, p, kapsam_gun=0))
    db.commit()
    assert _say(db, "SAHTE_INDIRIM") == 1


@pytest.mark.parametrize(("hedef", "dusus_yuzdesi", "tur"), [
    (950.0, None, "HEDEF"),
    (None, 5, "YUZDE"),
])
def test_dusuk_kapsamada_hedef_ve_yuzde_hala_yazilir(db_uretim, hedef,
                                                    dusus_yuzdesi, tur):
    db = db_uretim
    p, _, t = _dip_kur(db, hedef=hedef, dusus_yuzdesi=dusus_yuzdesi)
    b = _baglam(t, p, kapsam_gun=30)
    assert b.dusuk_kapsama

    t.uyari_uret(p, eski_fiyat=1000.0, baglam=b)
    db.commit()

    assert _say(db, tur) == 1


# ── 2. SAHTE_INDIRIM: DIP'in gün şartı ───────────────────────────

def test_sahte_indirim_gun_sartinin_altinda_yazilmaz(db_uretim):
    db = db_uretim
    p, _, t = _sahte_kur(db, eski_gun=4)                 # 6 okuma günü
    b = _baglam(t, p)
    assert b.sahte_indirim and b.gun_sayisi == analiz.UYARI_EN_AZ_GUN - 1

    t.uyari_uret(p, eski_fiyat=1500.0, baglam=b)
    db.commit()

    assert _say(db, "SAHTE_INDIRIM") == 0


def test_sahte_indirim_gun_sartinin_sinirinda_yazilir(db_uretim):
    db = db_uretim
    p, _, t = _sahte_kur(db, eski_gun=5)                 # 7 okuma günü
    b = _baglam(t, p)
    assert b.sahte_indirim and b.gun_sayisi == analiz.UYARI_EN_AZ_GUN

    t.uyari_uret(p, eski_fiyat=1500.0, baglam=b)
    db.commit()

    assert _say(db, "SAHTE_INDIRIM") == 1


# ── 3. SAHTE_INDIRIM: DIP'in frenleri ────────────────────────────

def test_sahte_indirim_ikinci_turda_yeniden_yazilmaz(db_uretim):
    db = db_uretim
    p, _, t = _sahte_kur(db)

    for _ in range(2):
        t.uyari_uret(p, eski_fiyat=1500.0)
        db.commit()

    assert _say(db, "SAHTE_INDIRIM") == 1


def test_sahte_indirim_freni_24_saat_sonra_kalkar(db_uretim):
    db = db_uretim
    p, _, t = _sahte_kur(db)
    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()
    eski = db.query(Alert).filter(Alert.tur == "SAHTE_INDIRIM").one()
    eski.created_at = utc_simdi() - timedelta(hours=25)
    db.commit()

    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()

    assert _say(db, "SAHTE_INDIRIM") == 2


def test_sahte_indirim_dip_uyarisi_frenine_takilmaz(db_uretim):
    """Fren tür başınadır (DIP'te olduğu gibi): yakın bir DIP uyarısı
    SAHTE_INDIRIM'i durdurmaz."""
    db = db_uretim
    p, w, t = _sahte_kur(db)
    db.add(Alert(user_id=w.user_id, watch_id=w.id, tur="DIP", baslik="d",
                 mesaj="m", created_at=utc_simdi() - timedelta(hours=1)))
    db.commit()

    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()

    assert _say(db, "SAHTE_INDIRIM") == 1


@pytest.mark.parametrize(("saat_once", "bildirilen", "beklenen"), [
    (1, 1200.0, 0),       # 24 saat içinde aynı fiyat bildirildi: aynı düşüş
    (1, 1150.0, 0),       # bildirilen daha düşüktü: yine aynı düşüş
    (1, 1250.0, 1),       # fiyat bildirilenin altına indi: yeni olay
    (25, 1200.0, 1),      # bildirim 24 saatten eski: önceki olay
])
def test_sahte_indirim_ayni_dusus_hedef_bildirildiyse_yazilmaz(
        db_uretim, saat_once, bildirilen, beklenen):
    """K77 freni (DIP'teki `_ayni_fiyat_icin_bildirildi`) SAHTE_INDIRIM'de."""
    db = db_uretim
    p, w, t = _sahte_kur(db)
    w.son_bildirim_ts = utc_simdi() - timedelta(hours=saat_once)
    w.son_bildirim_fiyat = bildirilen
    db.commit()

    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()

    assert _say(db, "SAHTE_INDIRIM") == beklenen


def test_ayni_turda_hedef_yazildiysa_sahte_indirim_yazilmaz(db_uretim):
    """K77 freni HEDEF'in bu turda yazdığı `son_bildirim_*`ı da görür: aynı
    düşüş HEDEF olarak bildirildi, DIP'te olduğu gibi ikincisi yok."""
    db = db_uretim
    p, w, t = _sahte_kur(db)
    w.hedef_fiyat = 1300.0
    db.commit()

    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()

    assert _say(db, "HEDEF") == 1
    assert _say(db, "SAHTE_INDIRIM") == 0
