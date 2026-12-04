"""V1 (MIMARI K82): çok kaynaklı geçmiş — günlük seri, o gün hangi kaynak
okunduysa ona kaymaz.

Sorun: A mağazası 1000, B mağazası 1200 TL. Bir gün yalnızca B okunabildiyse
ürünün günlük serisi o gün 1200'e "zıplıyor", ertesi gün A okununca 1000'e
"düşüyordu" — olmayan bir fiyat hareketi.

Kural (K82): kaynak başına günlük en düşük tutulur; ürünün günü, o gün
fiyatı okunan kaynakların ve o gün HİÇ OKUNMAYAN kaynağın BİR ÖNCEKİ takvim
gününe ait en düşüğünün (yalnızca bir gün taşınır) en düşüğüdür. O gün
"stokta yok" okunan kaynak taşınmaz. Taşıma yeni gün yaratmaz.
"""
import random
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import analiz
from keepmoney.analiz import Okuma, gunluk_minimumlar
from keepmoney.models import PriceReading, Product, Source
from keepmoney.servisler import urun as urun_svc
from keepmoney.throttle import HostThrottle
from keepmoney.worker import Tarayici
from keepmoney.zaman import tr_gun, utc_simdi
from tests.test_worker import SahteCekici

A, B = 1, 2
BUGUN = date(2026, 8, 15)


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


def _o(gun: int, fiyat: float | None, kaynak: int | None, saat: int = 9) -> Okuma:
    """Ağustos `gun`ünde, saat `saat` (UTC; TR'de aynı gün) bir okuma."""
    return Okuma(datetime(2026, 8, gun, saat), fiyat, source_id=kaynak)


def _eski_gunluk_minimumlar(okumalar: list[Okuma]) -> dict[date, float]:
    """V1 ÖNCESİ tanımın birebir kopyası: kaynağa bakmadan günün en düşüğü.
    Tek kaynaklı üründe yeni tanım bununla AYNI sonucu vermek zorunda."""
    out: dict[date, float] = {}
    for o in okumalar:
        if o.fiyat is None or o.fiyat <= 0:
            continue
        g = tr_gun(o.ts)
        if g not in out or o.fiyat < out[g]:
            out[g] = o.fiyat
    return out


# ---------- saf katman: gunluk_minimumlar ----------

def test_okunmayan_ucuz_kaynak_seriyi_pahaliya_kaydirmaz():
    """Asıl hata: 14'ünde yalnızca B okundu → seri 1200'e zıplıyordu."""
    o = [_o(13, 1000, A), _o(13, 1200, B),
         _o(14, 1200, B),                          # A bu gün okunamadı
         _o(15, 1000, A), _o(15, 1200, B)]
    assert gunluk_minimumlar(o) == {date(2026, 8, 13): 1000,
                                    date(2026, 8, 14): 1000,
                                    date(2026, 8, 15): 1000}


def test_tasima_yalnizca_bir_gun():
    """İki gün üst üste okunamayan kaynağın fiyatı artık bilinmiyor: ikinci
    gün seri gerçekten okunan fiyata geçer (worker'ın `guncel_fiyat` için
    24 saatlik tazelik sınırının gün karşılığı)."""
    o = [_o(12, 1000, A), _o(12, 1200, B),
         _o(13, 1200, B), _o(14, 1200, B)]
    assert gunluk_minimumlar(o) == {date(2026, 8, 12): 1000,
                                    date(2026, 8, 13): 1000,
                                    date(2026, 8, 14): 1200}


def test_stokta_yok_okunan_kaynak_tasinmaz():
    """A o gün okundu ve stokta YOKTU (fiyat=None): o gün alınabilir fiyat
    B'ninkidir — seri 1200'e geçer, bu gerçek bir harekettir."""
    o = [_o(13, 1000, A), _o(13, 1200, B),
         _o(14, None, A), _o(14, 1200, B)]
    assert gunluk_minimumlar(o) == {date(2026, 8, 13): 1000,
                                    date(2026, 8, 14): 1200}


def test_tasima_yeni_gun_yaratmaz():
    """Hiçbir kaynaktan fiyat gelmeyen gün seride yine YOK: gün sayısı,
    kapsama ve seyreklik okuma günlerine göre kalır."""
    o = [_o(12, 1000, A), _o(12, 1200, B), _o(14, 1200, B)]
    assert gunluk_minimumlar(o) == {date(2026, 8, 12): 1000,
                                    date(2026, 8, 14): 1200}
    stok_yok_gunu = [_o(12, 1000, A), _o(13, None, B)]
    assert gunluk_minimumlar(stok_yok_gunu) == {date(2026, 8, 12): 1000}


def test_okunan_kaynak_o_gun_kendi_fiyatiyla_sayilir():
    """A o gün okunduysa (pahalanmış olsa da) taşıma devreye girmez: A'nın
    dünkü ucuz fiyatı bugünü aşağı çekmez."""
    o = [_o(13, 1000, A), _o(13, 1200, B),
         _o(14, 1300, A), _o(14, 1200, B)]
    assert gunluk_minimumlar(o)[date(2026, 8, 14)] == 1200


def test_cok_kaynakta_sahte_rekor_yorumu_cikmaz():
    """Kullanıcının gördüğü etki: A her gün 1000, B 1200; 8 gün önce
    yalnızca B okundu. Eski seri o günü 1200 sayıyor ve bugünkü 1000 için
    "Son 8 günün en düşüğü" diyordu — fiyat aslında hiç değişmedi."""
    o = []
    for g in range(1, 16):
        if g != 7:
            o.append(_o(g, 1000, A))
        o.append(_o(g, 1200, B))
    b = analiz.fiyat_baglami(o, 1000, BUGUN)
    assert b.en_dusuk_gun == 0
    assert "günün en düşüğü" not in analiz.yorum(b, 1000)
    assert b.dip90 == b.medyan90 == 1000


def test_tek_kaynakta_sonuc_eskisinin_aynisi():
    """Gerçek veritabanındaki ürünlerin hepsi tek kaynaklı: onlarda seri ve
    bütün bağlam V1 öncesiyle BİREBİR aynı kalmalı. Kaynak kimliği olsun ya
    da olmasın (izleme/set servisleri doldurmuyor), stokta-yok satırı
    (fiyat=None) karışsın ya da karışmasın."""
    r = random.Random(82)
    for deneme in range(200):
        kaynak = r.choice([None, 7])
        okumalar = []
        for gun in r.sample(range(1, 120), r.randint(1, 60)):
            for _ in range(r.randint(1, 3)):
                ts = datetime(2026, 4, 1) + timedelta(days=gun, hours=r.randint(0, 23))
                fiyat = r.choice([None, round(r.uniform(800, 1200), 2)])
                okumalar.append(Okuma(ts, fiyat, source_id=kaynak))
        r.shuffle(okumalar)
        assert gunluk_minimumlar(okumalar) == _eski_gunluk_minimumlar(okumalar), deneme

        bugun = date(2026, 7, 30)
        fiyatli = [o for o in okumalar if o.fiyat]
        guncel = round(r.uniform(800, 1200), 2)
        # Bağlam stokta-yok satırları hiç görmeyen eski girdiyle aynı.
        assert (analiz.fiyat_baglami(okumalar, guncel, bugun)
                == analiz.fiyat_baglami(fiyatli, guncel, bugun)), deneme


# ---------- servis: ürün grafiği ve bağlamı ----------

def _iki_kaynakli_urun(db):
    p = Product(ad="İki mağaza", izleyen_sayisi=1, guncel_fiyat=1000)
    db.add(p)
    db.commit()
    ka = Source(product_id=p.id, url="https://a.com/u", host="a.com")
    kb = Source(product_id=p.id, url="https://b.com/u", host="b.com")
    db.add_all([ka, kb])
    db.commit()
    return p, ka, kb


def _yaz(db, p, kaynak, gun_once, fiyat, stokta=True):
    db.add(PriceReading(product_id=p.id, source_id=kaynak.id, fiyat=fiyat,
                        stokta_var=stokta,
                        ts=utc_simdi() - timedelta(days=gun_once)))


def test_urun_grafigi_okunmayan_ucuz_kaynakla_zirlamaz(db):
    p, ka, kb = _iki_kaynakli_urun(db)
    for g in range(10, -1, -1):
        if g != 3:
            _yaz(db, p, ka, g, 1000)
        _yaz(db, p, kb, g, 1200)
    db.commit()

    seri = urun_svc.gunluk_seri(db, p.id)
    assert {n["fiyat"] for n in seri} == {1000}
    assert len(seri) == 11

    d = urun_svc.detay(db, p)
    assert {n["fiyat"] for n in d["gecmis"]} == {1000}
    assert d["baglam"]["medyan90"] == 1000
    # Mağaza başına çizgiler değişmez: A'nın çizgisinde 3 gün önce YOK.
    a_cizgisi = next(s for s in d["seriler"] if s["kaynak_id"] == ka.id)
    assert len(a_cizgisi["noktalar"]) == 10


def test_urun_grafigi_stokta_yok_gununde_gercek_fiyata_gecer(db):
    p, ka, kb = _iki_kaynakli_urun(db)
    _yaz(db, p, ka, 2, 1000)
    _yaz(db, p, kb, 2, 1200)
    _yaz(db, p, ka, 1, None, stokta=False)
    _yaz(db, p, kb, 1, 1200)
    db.commit()

    seri = urun_svc.gunluk_seri(db, p.id)
    assert [n["fiyat"] for n in seri] == [1000, 1200]
    # Fiyat yaşı stokta-yok satırından değil, son FİYATLI okumadan.
    d = urun_svc.detay(db, p)
    assert d["fiyat_ts"] is not None


# ---------- worker: sinyal ve uyarının girdisi ----------

def test_worker_gecmisi_okunmayan_ucuz_kaynakla_zirlamaz(db):
    p, ka, kb = _iki_kaynakli_urun(db)
    for g in range(10, 0, -1):
        if g != 3:
            _yaz(db, p, ka, g, 1000)
        _yaz(db, p, kb, g, 1200)
    db.commit()
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))

    gecmis = t._okuma_gecmisi(p.id)
    assert set(analiz.gunluk_minimumlar(gecmis).values()) == {1000}
    b = analiz.fiyat_baglami(gecmis, 1000)
    assert b.en_dusuk_gun == 0


def test_worker_sinirli_gecmisi_cok_kaynakta_tam_gecmisle_ayni(db):
    """Pencere dışı (91+ gün) geçmiş kaynak başına günde tek satıra iner;
    taşıma ve stokta-yok bilgisi orada da korunur — sonuç tam geçmişle
    birebir aynı (bkz. test_worker::test_sinirli_gecmis_...)."""
    p, ka, kb = _iki_kaynakli_urun(db)
    r = random.Random(5)
    for g in range(1, 260):
        for kaynak, taban in ((ka, 900), (kb, 1000)):
            secim = r.random()
            if secim < 0.2:
                continue                                   # okunamadı
            if secim < 0.3:
                _yaz(db, p, kaynak, g, None, stokta=False)
                continue
            for n in range(2):
                db.add(PriceReading(
                    product_id=p.id, source_id=kaynak.id,
                    fiyat=round(taban * r.uniform(1.0, 1.1), 2),
                    ts=utc_simdi() - timedelta(days=g, hours=n * 5)))
    db.commit()
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))

    satirlar = (db.query(PriceReading.ts, PriceReading.fiyat,
                         PriceReading.source_id, PriceReading.stokta_var)
                .filter(PriceReading.product_id == p.id).all())
    tam = [Okuma(ts, f, source_id=s) for ts, f, s, stokta in satirlar
           if f or not stokta]
    sinirli = t._okuma_gecmisi(p.id)

    assert len(sinirli) < len(tam)
    assert analiz.gunluk_minimumlar(sinirli) == analiz.gunluk_minimumlar(tam)
    for guncel in (880.0, 950.0, 1050.0):
        assert (analiz.fiyat_baglami(sinirli, guncel)
                == analiz.fiyat_baglami(tam, guncel))
        assert (analiz.en_dusuk_sure(sinirli, guncel)
                == analiz.en_dusuk_sure(tam, guncel))
