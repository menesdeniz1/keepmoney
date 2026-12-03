"""Tarama worker'ının uyarı üretimi ve zamanlayıcı düzeltmeleri (h2-tarama).

Her test, düzeltmeden ÖNCE kırmızıydı; ilgili madde numarası başlıkta.
"""
from datetime import timedelta

import pytest
from prometheus_client import REGISTRY
from sqlalchemy.orm import sessionmaker

from keepmoney.models import Alert, Product, Source, User, Watch
from keepmoney.throttle import HostThrottle
from keepmoney.worker import ARALIK_MIN_DK, Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_worker import (
    OGLE_UTC,
    STOK_YOK_SAYFASI,
    SahteCekici,
    _aktif_izle,
    _saati_sabitle,
    _sabit_medyan_gecmisi,
    _tr_saatine_sabitle,
    kur,
    urun_sayfasi,
)

BOS_SAYFA = "<html><body>bos</body></html>"      # fiyat yok → okuma başarısız


@pytest.fixture(autouse=True)
def _gunduz(monkeypatch):
    _saati_sabitle(monkeypatch, OGLE_UTC)


@pytest.fixture
def db(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def _turler(db, tur=None):
    q = db.query(Alert)
    if tur:
        q = q.filter(Alert.tur == tur)
    return [a.tur for a in q.order_by(Alert.id)]


# ── 1. HEDEF'ten sonra aynı düşüş için ikinci kez DIP ────────────

def test_hedeften_sonra_ayni_dusus_icin_dip_uretilmez(db):
    _, p, s, _w, t = kur(db, fiyat="900.00", hedef=950)
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)
    assert _turler(db) == ["HEDEF"]

    t.urun_tara(p)                       # aynı fiyat, HEDEF freni tutuyor
    t.urun_tara(p)
    assert _turler(db) == ["HEDEF"]


def test_hedeften_sonra_fiyat_daha_da_duserse_dip_uretilebilir(db):
    """Fiyat HEDEF'in bildirildiği fiyatın altına inerse (ama HEDEF'in ek
    düşüş eşiği %3 aşılmadan) mevcut DIP kuralı işler."""
    _, p, s, _w, t = kur(db, fiyat="900.00", hedef=950)
    _sabit_medyan_gecmisi(db, p, s)
    t.urun_tara(p)
    assert _turler(db) == ["HEDEF"]

    t.cekici.sayfalar[s.url] = urun_sayfasi("880.00")   # %2,2 daha düşük
    t.urun_tara(p)

    assert _turler(db) == ["HEDEF", "DIP"]


def test_hedeften_sonra_dip_ayni_fiyatta_ikinci_dip_de_uretilmez(db):
    """DIP'ten sonra aynı fiyatta yeni DIP yok (24 saat freni, değişmedi)."""
    _, p, s, _w, t = kur(db, fiyat="900.00", hedef=950)
    _sabit_medyan_gecmisi(db, p, s)
    t.urun_tara(p)
    t.cekici.sayfalar[s.url] = urun_sayfasi("880.00")
    t.urun_tara(p)
    t.urun_tara(p)
    t.urun_tara(p)

    assert _turler(db, "DIP") == ["DIP"]


def test_eski_hedeften_sonra_yeni_dip_uretilebilir(db):
    """HEDEF 24 saatten eski ve fiyatı daha düşük değil: bu yeni bir
    olay, DIP kuralı normal işler (fren yalnızca son 24 saati kapsar)."""
    _, p, s, w, t = kur(db, fiyat="900.00", hedef=800)    # hedefte değil
    _sabit_medyan_gecmisi(db, p, s)
    w.son_bildirim_ts = utc_simdi() - timedelta(days=3)
    w.son_bildirim_fiyat = 850
    db.commit()

    t.urun_tara(p)

    assert _turler(db) == ["DIP"]


# ── 2. stok_yok dalı bozuk_uyarildi bayrağını sıfırlamıyordu ─────

def _tek_kaynakli_urun(db, bos=BOS_SAYFA, **kaynak_alanlari):
    u = User(email="s@x.com", password_hash="x")
    db.add(u)
    prd = Product(ad="X", izleyen_sayisi=1)
    db.add(prd)
    db.commit()
    url = "https://magaza.com/t"
    s = Source(product_id=prd.id, url=url, host="magaza.com", **kaynak_alanlari)
    db.add(s)
    db.add(Watch(user_id=u.id, product_id=prd.id))
    db.commit()
    c = SahteCekici({url: bos})
    return prd, s, c, Tarayici(db, c, HostThrottle(min_gap=0))


def test_stok_yok_bozuk_uyarildi_bayragini_sifirlar(db):
    prd, s, _c, t = _tek_kaynakli_urun(
        db, STOK_YOK_SAYFASI, bozuk_uyarildi=True, hata_serisi=5, durum="HATA")

    t.urun_tara(prd)

    assert s.durum == "STOKTA_YOK"
    assert s.bozuk_uyarildi is False


def test_stok_yok_sonrasi_ikinci_ariza_haber_verilir(db):
    prd, s, c, t = _tek_kaynakli_urun(db)
    url = s.url
    for _ in range(3):
        t.urun_tara(prd)
    assert len(_turler(db, "KAYNAK_BOZUK")) == 1

    c.sayfalar[url] = STOK_YOK_SAYFASI      # site düzeldi ama ürün tükendi
    t.urun_tara(prd)
    c.sayfalar[url] = BOS_SAYFA             # tekrar bozuldu
    for _ in range(3):
        t.urun_tara(prd)

    assert len(_turler(db, "KAYNAK_BOZUK")) == 2


def test_stok_yok_asiri_supheli_seriyi_de_sifirlar_her_turda_haber_vermez(db):
    """Bayrak sıfırlanıp `asiri_supheli_seri` kalsaydı kaynak stokta yokken de
    'bozuk' sayılır, her turda yeni KAYNAK_BOZUK yazılırdı."""
    prd, s, _c, t = _tek_kaynakli_urun(
        db, STOK_YOK_SAYFASI, bozuk_uyarildi=True, asiri_supheli_seri=2)

    for _ in range(3):
        t.urun_tara(prd)

    assert s.asiri_supheli_seri == 0
    assert _turler(db, "KAYNAK_BOZUK") == []


# ── 3. ACİL, yeniden_kur_gun=0 ayarını deliyordu ─────────────────

def test_acil_yeniden_kur_gun_sifirsa_ikinci_kez_uyarmaz(db):
    _, p, _s, w, t = kur(db, fiyat="45000", hedef=50000)
    w.acil_fiyat = 46000
    w.yeniden_kur_gun = 0
    w.son_bildirim_ts = utc_simdi() - timedelta(hours=4)
    w.son_bildirim_fiyat = 45000
    db.commit()

    t.urun_tara(p)

    assert _turler(db) == []


def test_acil_yeniden_kur_gun_sifirsa_ilk_uyari_yine_gider(db):
    _, p, _s, w, t = kur(db, fiyat="45000", hedef=50000)
    w.acil_fiyat = 46000
    w.yeniden_kur_gun = 0
    db.commit()

    t.urun_tara(p)

    uyari = db.query(Alert).one()
    assert "ACİL" in uyari.baslik


def test_acil_yeniden_kur_gun_sifir_degilse_uc_saat_freniyle_gider(db):
    """Değişmeyen davranış: sıfır dışında ACİL kendi 3 saatlik freniyle çalışır."""
    _, p, _s, w, t = kur(db, fiyat="45000", hedef=50000)
    w.acil_fiyat = 46000
    w.yeniden_kur_gun = 7
    w.son_bildirim_ts = utc_simdi() - timedelta(hours=4)
    w.son_bildirim_fiyat = 45000
    db.commit()

    t.urun_tara(p)

    assert "ACİL" in db.query(Alert).one().baslik


def _acil_basliklari(db):
    return ["ACİL" in a.baslik for a in db.query(Alert).order_by(Alert.id)]


def test_hic_iken_hedef_sonrasi_acil_esigine_inince_acil_bir_kez_gider(db):
    """`yeniden_kur_gun=0`: ACİL eşiği ayrı ve bilerek konmuş; ilk geçişi
    önceki HEDEF'ten ayrı bir olay (hedef 1000, acil 750, 900'de HEDEF,
    700'de ACİL)."""
    _, p, s, w, t = kur(db, fiyat="900", hedef=1000)
    w.acil_fiyat = 750
    w.yeniden_kur_gun = 0
    db.commit()

    t.urun_tara(p)
    assert _acil_basliklari(db) == [False]            # yalnız HEDEF

    t.cekici.sayfalar[s.url] = urun_sayfasi("700")
    t.urun_tara(p)

    assert _turler(db) == ["HEDEF", "HEDEF"]
    assert _acil_basliklari(db) == [False, True]


def test_hic_iken_acil_bir_kez_gittiyse_sonraki_turlarda_tekrar_gitmez(db):
    _, p, s, w, t = kur(db, fiyat="900", hedef=1000)
    w.acil_fiyat = 750
    w.yeniden_kur_gun = 0
    db.commit()
    t.urun_tara(p)
    t.cekici.sayfalar[s.url] = urun_sayfasi("700")
    t.urun_tara(p)
    assert _acil_basliklari(db) == [False, True]

    # 3 saat sonra, aynı fiyatta ve ek düşüşle (%3'ten fazla) hâlâ yok
    for fiyat in ("700", "650", "600"):
        w.son_bildirim_ts = utc_simdi() - timedelta(hours=5)
        db.commit()
        t.cekici.sayfalar[s.url] = urun_sayfasi(fiyat)
        t.urun_tara(p)
        t.urun_tara(p)

    assert _acil_basliklari(db) == [False, True]


def test_hic_iken_acil_karari_etkin_fiyatla_karsilastirilir(db):
    """`son_bildirim_fiyat` ham yazılır: ham 660 + ek maliyet 100 = etkin 760
    acil eşiğinin (750) ÜSTÜNDE, yani önceki bildirim ACİL düzeyinde değil."""
    _, p, _s, w, t = kur(db, fiyat="640", hedef=1000)
    w.acil_fiyat = 750
    w.ek_maliyet = 100
    w.yeniden_kur_gun = 0
    w.son_bildirim_ts = utc_simdi() - timedelta(hours=1)
    w.son_bildirim_fiyat = 660
    db.commit()

    t.urun_tara(p)

    assert _acil_basliklari(db) == [True]


# ── 4. Tur sırasında silinen ürün turu düşürüyordu ───────────────

def _uc_urunlu_tur(db, motor):
    """p1 taranırken (/a okunurken) p2 başka bir oturumda silinir; p3 sırada."""
    _, _p1, _s1, _w1, t = kur(db, fiyat="100", url="https://m.com/a")
    p2 = Product(ad="Ikinci", izleyen_sayisi=1)
    p3 = Product(ad="Ucuncu", izleyen_sayisi=0)
    db.add_all([p2, p3])
    db.commit()
    db.add_all([Source(product_id=p2.id, url="https://m.com/b", host="m.com"),
                Source(product_id=p3.id, url="https://m.com/c", host="m.com")])
    db.commit()
    _aktif_izle(db, p2)
    _aktif_izle(db, p3)
    return t, p2.id, sessionmaker(bind=motor)()


def test_tur_sirasinda_silinen_urun_turu_dusurmez(db, motor):
    t, p2id, ayri = _uc_urunlu_tur(db, motor)

    class Silici(SahteCekici):
        def cek(self, url, kural=None):
            r = super().cek(url, kural)
            if url.endswith("/a"):
                ayri.query(Source).filter(Source.product_id == p2id).delete()
                ayri.query(Watch).filter(Watch.product_id == p2id).delete()
                ayri.query(Product).filter(Product.id == p2id).delete()
                ayri.commit()
            return r

    t.cekici = Silici({f"https://m.com/{h}": urun_sayfasi("100") for h in "abc"})
    t.throttle = HostThrottle(min_gap=0)

    sonuc = t.tur_calistir()

    assert "https://m.com/c" in t.cekici.cagrilar      # sonraki ürün taranıyor
    assert sonuc.taranan_urun == 2
    assert sonuc.hatalar == []
    ayri.close()


def test_tur_sirasinda_silinen_izleme_turu_dusurmez(db, motor):
    t, p2id, ayri = _uc_urunlu_tur(db, motor)

    class Silici(SahteCekici):
        def cek(self, url, kural=None):
            r = super().cek(url, kural)
            if url.endswith("/a"):
                ayri.query(Watch).filter(Watch.product_id == p2id).delete()
                ayri.commit()
            return r

    t.cekici = Silici({f"https://m.com/{h}": urun_sayfasi("100") for h in "abc"})
    t.throttle = HostThrottle(min_gap=0)

    sonuc = t.tur_calistir()

    assert "https://m.com/c" in t.cekici.cagrilar
    assert sonuc.hatalar == []
    ayri.close()


# ── 5. ACİL bayrağı, ACİL yazılmasa da gece ertelemesini kapatıyordu ──

def test_acil_freni_tutarsa_gece_diger_uyarilar_ertelenir(db, monkeypatch):
    """ACİL eşiğinde ama 3 saatlik fren yüzünden ACİL YAZILMADI; aynı
    taramada çıkan DIP gece yine de ertelenmeli (K69)."""
    an = _tr_saatine_sabitle(monkeypatch, 2)
    _, p, s, w, t = kur(db, fiyat="900.00", hedef=950)
    w.acil_fiyat = 920
    w.son_bildirim_ts = an - timedelta(hours=1)       # ACİL freni tutuyor
    w.son_bildirim_fiyat = 1000                       # bu fiyat daha yüksekti
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    assert _turler(db) == ["DIP"]
    assert db.query(Alert).one().iletim_sonrasi is not None


def test_acil_yazilirsa_gece_ertelemesi_yine_kapanir(db, monkeypatch):
    """Değişmeyen davranış: ACİL gerçekten yazıldıysa erteleme yok."""
    _tr_saatine_sabitle(monkeypatch, 2)
    _, p, _s, w, t = kur(db, fiyat="45000", hedef=50000)
    w.acil_fiyat = 46000
    db.commit()

    t.urun_tara(p)

    assert db.query(Alert).one().iletim_sonrasi is None


# ── 6. _sonraki_aralik duraklatılmış / kilitli hedefe bakıyordu ──

def test_duraklatilmis_izlemenin_hedefi_sik_taramaya_neden_olmaz(db):
    _, p, _s, _w, t = kur(db, fiyat="1000")             # aktif izleme, hedefsiz
    _aktif_izle(db, p, eposta="b@x.com", aktif=False, hedef_fiyat=1000)

    t.urun_tara(p)

    assert p.kontrol_araligi_dk != ARALIK_MIN_DK


def test_kilitli_izlemenin_hedefi_sik_taramaya_neden_olmaz(db):
    _, p, _s, _w, t = kur(db, fiyat="1000")
    _aktif_izle(db, p, eposta="b@x.com", kilitli=True, kilitli_fiyat=1000,
                hedef_fiyat=1000)

    t.urun_tara(p)

    assert p.kontrol_araligi_dk != ARALIK_MIN_DK


def test_aktif_izlemenin_hedefi_sik_taramayi_surdurur(db):
    """Değişmeyen davranış: aktif, kilitsiz izlemenin hedefe yakın fiyatı."""
    _, p, _s, _w, t = kur(db, fiyat="1000", hedef=1050)

    t.urun_tara(p)

    assert p.kontrol_araligi_dk == ARALIK_MIN_DK


# ── 7. Windows'ta nazik kapanma (add_signal_handler yok) ─────────

class _WindowsDongusu:
    """`add_signal_handler`ı olmayan (NotImplementedError) olay döngüsü."""

    def __init__(self):
        self.zamanlananlar = []

    def add_signal_handler(self, *_a, **_k):
        raise NotImplementedError

    def call_soon_threadsafe(self, fn, *args):
        self.zamanlananlar.append((fn, args))


def test_windows_gibi_add_signal_handler_yoksa_signal_signal_yedegi_kurulur(monkeypatch):
    import signal as sinyal_modulu

    from keepmoney import zamanlayici

    kayit = {}
    monkeypatch.setattr(sinyal_modulu, "signal",
                        lambda sayi, isleyici: kayit.__setitem__(sayi, isleyici))
    monkeypatch.setattr(sinyal_modulu, "SIGBREAK", 21, raising=False)
    dongu = _WindowsDongusu()
    durduruldu = []

    zamanlayici.kapanma_sinyallerini_bagla(dongu, lambda: durduruldu.append(1))

    assert set(kayit) == {sinyal_modulu.SIGINT, sinyal_modulu.SIGTERM, 21}
    # Sinyal işleyicisi doğrudan durdurmaz: olay döngüsüne thread-güvenli devreder.
    kayit[sinyal_modulu.SIGINT](sinyal_modulu.SIGINT, None)
    assert durduruldu == []
    assert len(dongu.zamanlananlar) == 1
    fn, args = dongu.zamanlananlar[0]
    fn(*args)
    assert durduruldu == [1]


def test_add_signal_handler_calisiyorsa_signal_signal_kullanilmaz(monkeypatch):
    import signal as sinyal_modulu

    from keepmoney import zamanlayici

    class _UnixDongusu:
        def __init__(self):
            self.kayit = {}

        def add_signal_handler(self, sayi, fn, *a):
            self.kayit[sayi] = fn

    cagrilar = []
    monkeypatch.setattr(sinyal_modulu, "signal", lambda *a: cagrilar.append(a))
    dongu = _UnixDongusu()

    zamanlayici.kapanma_sinyallerini_bagla(dongu, lambda: None)

    assert {sinyal_modulu.SIGINT, sinyal_modulu.SIGTERM} <= set(dongu.kayit)
    assert cagrilar == []


# ── 8. okuma_suresi gözlemleniyor ────────────────────────────────

def _okuma_suresi_sayisi(domain: str) -> float:
    return REGISTRY.get_sample_value(
        "keepmoney_okuma_suresi_saniye_count", {"domain": domain}) or 0.0


def test_kaynak_okuma_suresi_histogramina_yazilir(db):
    _, p, _s, _w, t = kur(db, fiyat="100")
    onceki = _okuma_suresi_sayisi("magaza.com")

    t.urun_tara(p)

    assert _okuma_suresi_sayisi("magaza.com") == onceki + 1
