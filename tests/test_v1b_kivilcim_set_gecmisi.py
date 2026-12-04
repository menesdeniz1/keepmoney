"""V1b (MIMARI K82): izleme kıvılcımı ve set geçmişi de çok kaynaklı
üründe kaynak başına günlük en düşükten kurulur.

V1 detay grafiğini ve worker'ı K82'ye bağladı; `izleme.kivilcimlar` ve
`setler.gecmis` okumaları kaynak kimliği ve stokta-yok bilgisi olmadan
kurduğu için çok kaynaklı üründe eski zıplamayı gösteriyor, aynı gün için
detay grafiğinden farklı değer veriyordu.
"""
import random
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from keepmoney import analiz
from keepmoney.models import PriceReading, Product, Source, User, Watch, WatchSet
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import setler as set_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.zaman import tr_gun, tr_gun_baslangici, utc_simdi


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


def _kullanici(db):
    u = User(email="v1b@ornek.com", password_hash="x")
    db.add(u)
    db.commit()
    return u


def _urun(db, u, ad, hostlar):
    p = Product(ad=ad, izleyen_sayisi=1, guncel_fiyat=1000)
    db.add(p)
    db.commit()
    kaynaklar = [Source(product_id=p.id, url=f"https://{h}/{p.id}", host=h)
                 for h in hostlar]
    db.add_all(kaynaklar)
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()
    return p, kaynaklar, w


def _set(db, u, izlemeler):
    s = WatchSet(user_id=u.id, ad="Set")
    s.watches.extend(izlemeler)
    db.add(s)
    db.commit()
    return s


def _yaz(db, p, kaynak, gun_once, fiyat, stokta=True, saat=0):
    db.add(PriceReading(product_id=p.id, source_id=kaynak.id, fiyat=fiyat,
                        stokta_var=stokta,
                        ts=utc_simdi() - timedelta(days=gun_once, hours=saat)))


def _detay_gunleri(db, p) -> dict[date, float]:
    return {n["gun"]: n["fiyat"] for n in urun_svc.gunluk_seri(db, p.id)
            if n["fiyat"] is not None}


# ---------- çok kaynak: zıplama yok, üç yüz aynı değer ----------

def test_kivilcim_ve_set_gecmisi_okunmayan_ucuz_kaynakla_zirlamaz(db):
    u = _kullanici(db)
    p, (ka, kb), w = _urun(db, u, "İki mağaza", ["a.com", "b.com"])
    for g in range(10, -1, -1):
        if g not in (3, 6):
            _yaz(db, p, ka, g, 1000)
        _yaz(db, p, kb, g, 1200)
    _yaz(db, p, ka, 6, None, stokta=False)       # 6 gün önce A stokta yok
    db.commit()
    s = _set(db, u, [w])

    kivilcim = izleme_svc.kivilcimlar(db, u)[w.id]
    set_gecmisi = set_svc.gecmis(db, u, s.id)
    detay = _detay_gunleri(db, p)

    assert sorted(set(kivilcim)) == [1000, 1200]
    assert kivilcim.count(1200) == 1              # yalnızca stokta-yok günü
    assert {n["gun"]: n["toplam"] for n in set_gecmisi} == detay
    assert kivilcim == [detay[g] for g in sorted(detay)]


SIMDI = datetime(2026, 8, 15, 9, 0)          # naive UTC → 12:00 Türkiye


def test_pencerenin_ilk_gunu_de_dunku_kaynagi_tasir(db, monkeypatch):
    """Pencerenin ilk günü, pencere dışındaki dünden taşıma alır; yoksa
    yalnızca o gün zıplardı. Pencere dışındaki gün seride görünmez."""
    monkeypatch.setattr(izleme_svc, "utc_simdi", lambda: SIMDI)
    monkeypatch.setattr(set_svc, "utc_simdi", lambda: SIMDI)
    u = _kullanici(db)
    p, (ka, kb), w = _urun(db, u, "Sınır", ["a.com", "b.com"])

    # Kıvılcım (gun=7): sınır 8 Ağu 09:00 UTC; ilk gün 8 Ağu (yarım).
    for ts, kaynak, fiyat in ((datetime(2026, 8, 7, 9), ka, 1000),
                              (datetime(2026, 8, 7, 9), kb, 1200),
                              (datetime(2026, 8, 8, 10), kb, 1200)):
        db.add(PriceReading(product_id=p.id, source_id=kaynak.id, fiyat=fiyat, ts=ts))
    # Set: sınır ilk günün başı.
    ilk = tr_gun(SIMDI - timedelta(days=set_svc.GECMIS_GUN))
    oglen = tr_gun_baslangici(ilk) + timedelta(hours=12)
    for ts, kaynak, fiyat in ((oglen - timedelta(days=1), ka, 900),
                              (oglen - timedelta(days=1), kb, 1100),
                              (oglen, kb, 1100)):
        db.add(PriceReading(product_id=p.id, source_id=kaynak.id, fiyat=fiyat, ts=ts))
    db.commit()
    s = _set(db, u, [w])

    assert izleme_svc.kivilcimlar(db, u, gun=7) == {w.id: [1000.0]}
    gecmis = set_svc.gecmis(db, u, s.id)
    assert gecmis[0] == {"gun": ilk, "toplam": 900.0, "eksik": False}
    assert [n["toplam"] for n in gecmis] == [900.0, 1000.0, 1000.0]


@pytest.mark.parametrize(("a_sabah", "beklenen"), [
    (None, 1200.0),         # A ilk gün sabah stokta yok → taşınmaz
    (1100.0, 1100.0),       # A ilk gün sabah 1100 okundu → kendi fiyatı
])
def test_kivilcim_ilk_gunu_cok_kaynakta_tam_gun(db, monkeypatch, a_sabah, beklenen):
    """Kıvılcım sınırı gün ortasında (12:00 TR). Çok kaynaklı üründe ilk gün
    TAM gün sayılır: A'nın sınırdan ÖNCEKİ okuması o gün okunduğunu
    gösterir, dünkü 900 taşınmaz. Yarım günle 900 çıkıyordu — o gün hiçbir
    mağazada görülmemiş fiyat. İlk gün detay grafiğiyle aynı."""
    monkeypatch.setattr(izleme_svc, "utc_simdi", lambda: SIMDI)
    u = _kullanici(db)
    p, (ka, kb), w = _urun(db, u, "Yarım gün", ["a.com", "b.com"])
    for ts, kaynak, fiyat, stokta in (
            (datetime(2026, 8, 7, 9), ka, 900, True),
            (datetime(2026, 8, 7, 9), kb, 1200, True),
            (datetime(2026, 8, 8, 5), ka, a_sabah, a_sabah is not None),   # 08:00 TR
            (datetime(2026, 8, 8, 15), kb, 1200, True)):                   # 18:00 TR
        db.add(PriceReading(product_id=p.id, source_id=kaynak.id, fiyat=fiyat,
                            stokta_var=stokta, ts=ts))
    db.commit()

    assert izleme_svc.kivilcimlar(db, u, gun=7) == {w.id: [beklenen]}
    assert _detay_gunleri(db, p)[date(2026, 8, 8)] == beklenen


# ---------- tek kaynak: birebir aynı ----------

def _eski_kivilcim(db, u, gun):
    """V1b öncesi `kivilcimlar`'ın birebir kopyası."""
    sinir = utc_simdi() - timedelta(days=gun)
    satirlar = (db.query(Watch.id, PriceReading.ts, PriceReading.fiyat)
                .join(PriceReading, PriceReading.product_id == Watch.product_id)
                .filter(Watch.user_id == u.id, PriceReading.ts >= sinir).all())
    ham: dict[int, list] = {}
    for izleme_id, ts, fiyat in satirlar:
        if fiyat:
            ham.setdefault(izleme_id, []).append(analiz.Okuma(ts=ts, fiyat=fiyat))
    return {i: [f for _, f in sorted(analiz.gunluk_minimumlar(o).items())]
            for i, o in ham.items()}


def _eski_set_gunluk(db, izlemeler):
    """V1b öncesi `setler.gecmis`'in üye başına günlük serisi."""
    sinir = tr_gun_baslangici(tr_gun(utc_simdi() - timedelta(days=set_svc.GECMIS_GUN)))
    satirlar = (db.query(Watch.id, PriceReading.ts, PriceReading.fiyat)
                .join(PriceReading, PriceReading.product_id == Watch.product_id)
                .filter(Watch.id.in_([w.id for w in izlemeler]),
                        PriceReading.ts >= sinir).all())
    ham: dict[int, list] = {}
    for izleme_id, ts, fiyat in satirlar:
        if fiyat:
            ham.setdefault(izleme_id, []).append(analiz.Okuma(ts=ts, fiyat=fiyat))
    return {i: analiz.gunluk_minimumlar(o) for i, o in ham.items()}


@pytest.mark.parametrize("tohum", range(6))
def test_tek_kaynakta_kivilcim_ve_set_gecmisi_eskisinin_aynisi(db, tohum):
    """Gerçek veritabanındaki ürünlerin hepsi tek kaynaklı: iki uç da V1b
    öncesiyle BİREBİR aynı. Pencere sınırlarının iki yanına, stokta-yok
    satırlarına ve gün içi farklı saatlere okuma düşer."""
    r = random.Random(tohum)
    u = _kullanici(db)
    izlemeler = []
    for n in range(4):
        p, (k,), w = _urun(db, u, f"Tek {n}", [f"m{n}.com"])
        izlemeler.append(w)
        for _ in range(r.randint(5, 80)):
            gun_once = r.choice([r.randint(0, 100),
                                 r.choice([6, 7, 8, 89, 90, 91]),
                                 r.choice([set_svc.GECMIS_GUN - 1, set_svc.GECMIS_GUN,
                                           set_svc.GECMIS_GUN + 1])])
            stokta = r.random() > 0.15
            _yaz(db, p, k, gun_once, round(r.uniform(800, 1200), 2) if stokta else None,
                 stokta=stokta, saat=r.randint(0, 23))
    db.commit()

    for gun in (7, 30, 90):
        assert izleme_svc.kivilcimlar(db, u, gun=gun) == _eski_kivilcim(db, u, gun), gun

    s = _set(db, u, izlemeler)
    eski = _eski_set_gunluk(db, izlemeler)
    tum_gunler = sorted(set().union(*(g.keys() for g in eski.values())))
    beklenen = []
    for gun in tum_gunler:
        degerler = [eski.get(w.id, {}).get(gun) for w in izlemeler]
        eksik = any(v is None for v in degerler)
        beklenen.append({"gun": gun, "eksik": eksik,
                         "toplam": None if eksik else round(sum(degerler), 2)})
    assert set_svc.gecmis(db, u, s.id) == beklenen


# ---------- sorgu sayısı ----------

def _select_say(db, cagri):
    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        cagri()
    finally:
        event.remove(motor, "before_cursor_execute", yakala)
    return len([s for s in sorgular if s.lstrip().upper().startswith("SELECT")])


def test_set_gecmisi_sorgu_sayisi_artmaz(db):
    """Set ucunun sorgu sayısı testi yoktu. V1b öncesi ölçüldü: üç üyeli,
    iki kaynaklı sette `setler.gecmis` (kullanıcı yüklemesi dahil) 6 SELECT.
    Kaynak kimliği ve stok bilgisi AYNI JOIN'e sütun olarak eklendi; sayı
    artmamalı."""
    u = _kullanici(db)
    izlemeler = []
    for n in range(3):
        p, (ka, kb), w = _urun(db, u, f"Ü{n}", [f"a{n}.com", f"b{n}.com"])
        izlemeler.append(w)
        for g in range(5):
            _yaz(db, p, ka, g, 1000)
            _yaz(db, p, kb, g, 1200)
    db.commit()
    s = _set(db, u, izlemeler)
    sid, uid = s.id, u.id
    db.expire_all()

    sayi = _select_say(db, lambda: set_svc.gecmis(db, db.get(User, uid), sid))
    assert sayi <= SET_GECMISI_SELECT, sayi


# V1b öncesi `origin/main` (721ac86) üzerinde ölçüldü.
SET_GECMISI_SELECT = 6
