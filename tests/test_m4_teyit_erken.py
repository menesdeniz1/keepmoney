"""M4 — teyit okuması daha erken, ama aynı turda değil.

Koruma katmanı şüpheli bir fiyat sıçramasını "beklemede" bırakır
(`karar.dogrula` → `(False, "beklemede")`): fiyat okundu, ikinci okumayla
teyit bekleniyor. Eskiden ürün yine olağan aralığa (3 saat, sabit fiyatta 24
saat) kuruluyordu; kısa açık kalan worker'da teyit çoğu zaman hiç gelmiyordu.

- Kaynaklardan biri BU TURDA beklemede kaldıysa ürün `ARALIK_MIN_DK` sonraya
  kurulur.
- Teyit zamanla ayrışır: aynı tur içinde aynı kaynağa ikinci çekim yapılmaz
  (aynı sayfa saniyeler sonra aynı ayıklayıcıdan geçerse yanlış okuma kendini
  teyit eder; bkz. `karar.asiri_supheli` belge metni).
- Teyit gelince ya da sapma geri dönünce aralık olağana döner; beklemede
  kaynağı olmayan ürünün aralığı değişmez.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney.models import PriceReading, Product, Source, User, Watch
from keepmoney.throttle import HostThrottle
from keepmoney.worker import ARALIK_MAKS_DK, ARALIK_MIN_DK, Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_worker import SahteCekici, _gunduz, urun_sayfasi  # noqa: F401

URL = "https://magaza.com/ssd"
URL2 = "https://baska.com/ssd"
FIYAT = 50000.0
NORMAL = urun_sayfasi("50000")
SICRAMA = urun_sayfasi("20000")        # %60 düşüş → `fiyat_supheli` → beklemede


@pytest.fixture
def db_uretim(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def _sabit_fiyatli_urun(db, *urller: str) -> tuple[Product, list[Source]]:
    """On gündür aynı fiyatta duran, hedefi çok uzak ürün: olağan aralığı
    `ARALIK_MAKS_DK` (24 saat)."""
    u = User(email="a@x.com", password_hash="x")
    p = Product(ad="SSD", izleyen_sayisi=1, guncel_fiyat=FIYAT)
    db.add_all([u, p])
    db.commit()
    ks = []
    for url in urller or (URL,):
        k = Source(product_id=p.id, url=url, host=url.split("/")[2],
                   son_fiyat=FIYAT, durum="OK")
        db.add(k)
        ks.append(k)
    db.add(Watch(user_id=u.id, product_id=p.id, hedef_fiyat=1.0))
    db.commit()
    for gun in range(10, 0, -1):
        db.add(PriceReading(product_id=p.id, source_id=ks[0].id, fiyat=FIYAT,
                            ts=utc_simdi() - timedelta(days=gun)))
    db.commit()
    return p, ks


def _tarayici(db, sayfalar):
    c = SahteCekici(dict(sayfalar))
    return Tarayici(db, c, HostThrottle(min_gap=0)), c


def _yakin(a, b, tolerans=timedelta(minutes=2)) -> bool:
    return abs(a - b) <= tolerans


# ─────────────────────────── aralık ───────────────────────────

def test_beklemede_kalan_kaynagin_urunu_30_dk_sonraya_kurulur(db_uretim):
    db = db_uretim
    p, (k,) = _sabit_fiyatli_urun(db)
    t, _c = _tarayici(db, {URL: SICRAMA})
    t.urun_tara(p)
    db.refresh(p)
    db.refresh(k)
    assert k.durum == "BEKLEMEDE" and k.bekleyen_fiyat == 20000
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK
    assert _yakin(p.sonraki_kontrol, utc_simdi() + timedelta(minutes=ARALIK_MIN_DK))


def test_coklu_kaynakta_biri_beklemedeyse_30_dk(db_uretim):
    """Diğer kaynak temiz okunsa da teyit bekleyen kaynak ürünü öne çeker."""
    db = db_uretim
    p, (_k1, k2) = _sabit_fiyatli_urun(db, URL, URL2)
    t, _c = _tarayici(db, {URL: NORMAL, URL2: SICRAMA})
    t.urun_tara(p)
    db.refresh(p)
    db.refresh(k2)
    assert k2.durum == "BEKLEMEDE"
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK


def test_teyit_gelince_aralik_olagana_doner(db_uretim):
    db = db_uretim
    p, (k,) = _sabit_fiyatli_urun(db)
    t, _c = _tarayici(db, {URL: SICRAMA})
    t.urun_tara(p)
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK

    t, _c = _tarayici(db, {URL: SICRAMA})            # ikinci tur, aynı fiyat
    t.urun_tara(p)
    db.refresh(p)
    db.refresh(k)
    assert k.durum == "OK" and k.son_fiyat == 20000 and k.bekleyen_fiyat is None
    assert p.guncel_fiyat == 20000
    olagan = t._sonraki_aralik(p)
    assert olagan > ARALIK_MIN_DK
    assert p.kontrol_araligi_dk == olagan


def test_teyit_gelmezse_aralik_olagana_doner(db_uretim):
    """İkinci turda sapma geri döndü (sayfa eski fiyatı gösteriyor): bekleyen
    fiyat düşer, ürün olağan (sabit fiyat → 24 saat) aralığına döner."""
    db = db_uretim
    p, (k,) = _sabit_fiyatli_urun(db)
    t, _c = _tarayici(db, {URL: SICRAMA})
    t.urun_tara(p)
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK

    t, _c = _tarayici(db, {URL: NORMAL})
    t.urun_tara(p)
    db.refresh(p)
    db.refresh(k)
    assert k.durum == "OK" and k.bekleyen_fiyat is None
    assert p.guncel_fiyat == FIYAT
    assert p.kontrol_araligi_dk == ARALIK_MAKS_DK


def test_beklemede_kaynagi_olmayan_urunun_araligi_degismez(db_uretim):
    db = db_uretim
    p, _ks = _sabit_fiyatli_urun(db, URL, URL2)
    t, _c = _tarayici(db, {URL: NORMAL, URL2: NORMAL})
    t.urun_tara(p)
    db.refresh(p)
    assert p.kontrol_araligi_dk == ARALIK_MAKS_DK


def test_onceki_turdan_beklemede_ama_bu_tur_temiz_okunan_kaynak_sayilmaz(db_uretim):
    """Kural "bu turda beklemede kaldı"ya bakar, kayıtlı `durum`a değil."""
    db = db_uretim
    p, (k,) = _sabit_fiyatli_urun(db)
    k.durum = "BEKLEMEDE"
    db.commit()
    t, _c = _tarayici(db, {URL: NORMAL})
    t.urun_tara(p)
    db.refresh(p)
    assert p.kontrol_araligi_dk == ARALIK_MAKS_DK


# ─────────────────────────── aynı turda değil ───────────────────────────

def test_ayni_tur_icinde_beklemedeki_kaynaga_ikinci_cekim_yapilmaz(db_uretim):
    db = db_uretim
    _p, (k1, _k2) = _sabit_fiyatli_urun(db, URL, URL2)
    t, c = _tarayici(db, {URL: SICRAMA, URL2: NORMAL})
    sonuc = t.tur_calistir()
    db.refresh(k1)
    assert sonuc.taranan_urun == 1
    assert k1.durum == "BEKLEMEDE"
    assert c.cagrilar.count(URL) == 1
    assert c.cagrilar.count(URL2) == 1

    # Hemen ardından gelen tur da ürünü seçmez: teyit 30 dk sonraya kaldı.
    sonuc = t.tur_calistir()
    assert sonuc.taranan_urun == 0
    assert c.cagrilar.count(URL) == 1


def test_otuz_dakika_dolunca_sonraki_tur_teyit_eder(db_uretim):
    db = db_uretim
    p, (k,) = _sabit_fiyatli_urun(db)
    t, c = _tarayici(db, {URL: SICRAMA})
    t.tur_calistir()
    db.refresh(p)
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK

    p.sonraki_kontrol = utc_simdi() - timedelta(seconds=1)   # 30 dk geçti
    db.commit()
    sonuc = t.tur_calistir()
    db.refresh(k)
    assert sonuc.taranan_urun == 1
    assert c.cagrilar == [URL, URL]
    assert k.durum == "OK" and k.son_fiyat == 20000
