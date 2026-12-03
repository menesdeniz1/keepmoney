""""Aldım" (E1) — servis düzeyi: `izleme.aldim`, `izleme.vazgec` ve
`guncelle` içindeki kilit zamanı (`kilit_ts`) kuralı.

Worker tarafı (kilitli izlemeye fiyat uyarısı yok) `test_worker.py`'de,
CLI tarafı `test_cli.py`'de.
"""
from datetime import datetime

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney.models import Product, Source, User, Watch, WatchSet
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import setler

T1 = datetime(2026, 12, 1, 9, 0)
T2 = datetime(2026, 12, 3, 18, 30)


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


@pytest.fixture
def saat(monkeypatch):
    """Servisin saatini elle ilerletir: `saat(T)` → sonraki `utc_simdi` T."""
    an = {"t": T1}
    monkeypatch.setattr(izleme_svc, "utc_simdi", lambda: an["t"])

    def ayarla(t):
        an["t"] = t
    return ayarla


def kullanici(db, eposta="a@x.com") -> User:
    u = User(email=eposta, password_hash="x")
    db.add(u)
    db.commit()
    return u


def izleme(db, u, *, fiyat=45000.0, hedef=40000.0, ad="Monitör") -> Watch:
    p = Product(ad=ad, guncel_fiyat=fiyat, izleyen_sayisi=1)
    db.add(p)
    db.flush()
    db.add(Source(product_id=p.id, url=f"https://magaza.com/{ad}-{p.id}",
                  host="magaza.com", durum="OK", son_fiyat=fiyat))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef)
    db.add(w)
    db.commit()
    return w


# ─────────────────────────── aldim ───────────────────────────

def test_aldim_fiyatsiz_guncel_fiyati_ve_zamani_yazar(db, saat):
    u = kullanici(db)
    w = izleme(db, u, fiyat=45000.0)

    izleme_svc.aldim(db, u, w.id)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (True, 45000.0, T1)
    assert w.hedef_fiyat == 40000.0             # hedef yerinde


def test_aldim_fiyatla_odenen_fiyati_yazar(db, saat):
    u = kullanici(db)
    w = izleme(db, u, fiyat=45000.0)

    izleme_svc.aldim(db, u, w.id, 41999.9)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (True, 41999.9, T1)


def test_aldim_sifir_fiyat_kabul_edilir(db, saat):
    """Bedelsiz edinilmiş parça: şema ve servis `kilitli_fiyat ≥ 0`."""
    u = kullanici(db)
    w = izleme(db, u)
    izleme_svc.aldim(db, u, w.id, 0.0)
    assert (w.kilitli, w.kilitli_fiyat) == (True, 0.0)


def test_aldim_fiyatsiz_ve_guncel_fiyat_yoksa_hata_degisiklik_yok(db, saat):
    u = kullanici(db)
    w = izleme(db, u, fiyat=None)

    with pytest.raises(izleme_svc.IzlemeHatasi, match="ödediğin fiyatı yaz"):
        izleme_svc.aldim(db, u, w.id)

    db.refresh(w)
    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (False, None, None)


def test_aldim_guncel_fiyat_yokken_fiyatla_calisir(db, saat):
    u = kullanici(db)
    w = izleme(db, u, fiyat=None)
    izleme_svc.aldim(db, u, w.id, 1250.0)
    assert (w.kilitli, w.kilitli_fiyat) == (True, 1250.0)


def test_aldim_zaten_kilitliyken_fiyatla_fiyati_duzeltir_tarih_kalir(db, saat):
    u = kullanici(db)
    w = izleme(db, u, fiyat=45000.0)
    izleme_svc.aldim(db, u, w.id, 44000.0)

    saat(T2)
    izleme_svc.aldim(db, u, w.id, 43500.0)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (True, 43500.0, T1)


def test_aldim_zaten_kilitliyken_fiyatsiz_hicbir_sey_degismez(db, saat):
    """Mağaza fiyatı değişmiş olsa da ödenen fiyat ve tarih yerinde kalır;
    güncel fiyat artık bilinmese bile hata yok (ödenen fiyat zaten var)."""
    u = kullanici(db)
    w = izleme(db, u, fiyat=45000.0)
    izleme_svc.aldim(db, u, w.id, 44000.0)
    w.product.guncel_fiyat = None
    db.commit()

    saat(T2)
    izleme_svc.aldim(db, u, w.id)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (True, 44000.0, T1)


def test_aldim_baskasinin_ve_olmayan_izleme_ayni_hata(db, saat):
    a = kullanici(db, "a@x.com")
    b = kullanici(db, "b@x.com")
    w = izleme(db, a)

    with pytest.raises(izleme_svc.IzlemeHatasi, match="bulunamadı"):
        izleme_svc.aldim(db, b, w.id, 100.0)
    with pytest.raises(izleme_svc.IzlemeHatasi, match="bulunamadı"):
        izleme_svc.aldim(db, a, 9999, 100.0)
    db.refresh(w)
    assert not w.kilitli


def test_aldim_gecersiz_fiyat_reddedilir(db, saat):
    u = kullanici(db)
    w = izleme(db, u)
    with pytest.raises(izleme_svc.GecersizDeger):
        izleme_svc.aldim(db, u, w.id, -5.0)
    db.refresh(w)
    assert (w.kilitli, w.kilit_ts) == (False, None)


# ─────────────────────────── vazgec ───────────────────────────

def test_vazgec_eski_duruma_dondurur_hedef_ve_ayarlar_kalir(db, saat):
    u = kullanici(db)
    w = izleme(db, u, hedef=40000.0)
    w.dusus_yuzdesi, w.yeniden_kur_gun = 15, 3
    db.commit()
    izleme_svc.aldim(db, u, w.id, 39000.0)

    izleme_svc.vazgec(db, u, w.id)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (False, None, None)
    assert (w.hedef_fiyat, w.dusus_yuzdesi, w.yeniden_kur_gun, w.aktif) == (
        40000.0, 15, 3, True)


def test_vazgec_kilitsiz_izlemede_hata_yok_degisiklik_yok(db, saat):
    u = kullanici(db)
    w = izleme(db, u, hedef=40000.0)

    izleme_svc.vazgec(db, u, w.id)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts, w.hedef_fiyat) == (
        False, None, None, 40000.0)


def test_vazgec_sonra_yeniden_aldim_yeni_tarih_ve_guncel_fiyat(db, saat):
    u = kullanici(db)
    w = izleme(db, u, fiyat=45000.0)
    izleme_svc.aldim(db, u, w.id, 30000.0)
    izleme_svc.vazgec(db, u, w.id)

    saat(T2)
    izleme_svc.aldim(db, u, w.id)

    # Eski kilidin ödenen fiyatı geri gelmez; yeni kilit, yeni tarih.
    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (True, 45000.0, T2)


# ─────────────── kilit_ts kuralı: guncelle (API PATCH yolu) ───────────────

def test_guncelle_kilitlerken_kilit_ts_yazar(db, saat):
    u = kullanici(db)
    w = izleme(db, u, fiyat=45000.0)

    izleme_svc.guncelle(db, u, w.id, kilitli=True)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (True, 45000.0, T1)


def test_guncelle_yeniden_kilitleme_kilit_ts_degistirmez(db, saat):
    u = kullanici(db)
    w = izleme(db, u)
    izleme_svc.guncelle(db, u, w.id, kilitli=True)

    saat(T2)
    izleme_svc.guncelle(db, u, w.id, kilitli=True)
    izleme_svc.guncelle(db, u, w.id, kilitli=True, kilitli_fiyat=100.0)
    izleme_svc.guncelle(db, u, w.id, hedef_fiyat=35000.0)   # ilgisiz alan

    assert w.kilit_ts == T1
    assert w.kilitli_fiyat == 100.0


def test_guncelle_kilit_acilinca_kilit_ts_silinir(db, saat):
    u = kullanici(db)
    w = izleme(db, u)
    izleme_svc.guncelle(db, u, w.id, kilitli=True)

    izleme_svc.guncelle(db, u, w.id, kilitli=False)

    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (False, None, None)


def test_guncelle_kilitsizken_ilgisiz_alan_kilit_ts_yazmaz(db, saat):
    u = kullanici(db)
    w = izleme(db, u)
    izleme_svc.guncelle(db, u, w.id, hedef_fiyat=30000.0, aktif=False)
    assert w.kilit_ts is None


# ─────────────── set toplamı: ödenen fiyatla ───────────────

def test_alinan_urun_set_toplamina_odenen_fiyatla_girer(db, saat):
    u = kullanici(db)
    a = izleme(db, u, fiyat=45000.0, ad="Ekran")
    b = izleme(db, u, fiyat=10000.0, ad="Klavye")
    s = WatchSet(user_id=u.id, ad="Masa", hedef_butce=52000)
    s.watches.extend([a, b])
    db.add(s)
    db.commit()
    assert setler.ozet(db, s)["hedefte"] is False       # 55.000 > 52.000

    izleme_svc.aldim(db, u, a.id, 41000.0)
    o = setler.ozet(db, s)
    assert (o["toplam"], o["hedefte"]) == (51000.0, True)

    # Mağaza fiyatı sonradan değişse de toplam ödenen fiyatla kalır.
    a.product.guncel_fiyat = 60000.0
    db.commit()
    o = setler.ozet(db, s)
    assert (o["toplam"], o["hedefte"]) == (51000.0, True)
    uye = next(x for x in o["uyeler"] if x["izleme_id"] == a.id)
    assert (uye["fiyat"], uye["kilitli"]) == (41000.0, True)

    izleme_svc.vazgec(db, u, a.id)
    o = setler.ozet(db, s)
    assert (o["toplam"], o["hedefte"]) == (70000.0, False)
