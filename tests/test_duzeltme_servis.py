"""Servis katmanı düzeltmeleri (H3) — kod analizi 3 Aralık 2026.

Her test, düzeltmeden ÖNCE kırmızıydı (bkz. commit mesajı). Maddeler:
set toplamı kuruş düzeyinde, Telegram devri, bozuk URL, KVKK dışa aktarma,
set adı/bütçe sınırları, fırsatlar süzmesi, `guncelle` atomikliği, `UTM_*`,
set geçmişi penceresi, kuruş altı tutar.
"""
from __future__ import annotations

import math
from datetime import timedelta

import pytest
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from keepmoney import semalar
from keepmoney.models import (
    PARA_UST_SINIR,
    Alert,
    PriceReading,
    Product,
    Source,
    User,
    Watch,
    WatchSet,
)
from keepmoney.servisler import izleme as iz
from keepmoney.servisler import kullanici as ks
from keepmoney.servisler import setler
from keepmoney.throttle import HostThrottle
from keepmoney.worker import Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_worker import SahteCekici


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


@pytest.fixture
def db_uretim(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def kul(db, eposta="a@x.com") -> User:
    u = User(email=eposta, password_hash="x")
    db.add(u)
    db.commit()
    return u


_n = {"n": 0}


def uye(db, u, fiyat, *, hedef=None, gun_once=1, **alanlar) -> Watch:
    """Ürün + tek OK kaynak + `gun_once` önce bir okuma + izleme."""
    _n["n"] += 1
    p = Product(ad=f"Ürün {_n['n']}", guncel_fiyat=fiyat, son_kontrol=utc_simdi())
    db.add(p)
    db.flush()
    k = Source(product_id=p.id, url=f"https://m.com/u{_n['n']}", host="m.com",
               durum="OK", son_fiyat=fiyat, son_kontrol=utc_simdi())
    db.add(k)
    db.flush()
    if fiyat:
        db.add(PriceReading(product_id=p.id, source_id=k.id, fiyat=fiyat,
                            ts=utc_simdi() - timedelta(days=gun_once)))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef, **alanlar)
    db.add(w)
    db.flush()
    return w


def set_kur(db, u, uyeler, butce=None, ad="Set") -> WatchSet:
    s = WatchSet(user_id=u.id, ad=ad, hedef_butce=butce)
    s.watches.extend(uyeler)
    db.add(s)
    db.commit()
    return s


class SorguSayaci:
    """`before_cursor_execute` ile gerçek SQL sayısı."""

    def __init__(self, motor):
        self.motor = motor
        self.n = 0

    def __enter__(self):
        event.listen(self.motor, "before_cursor_execute", self._say)
        return self

    def __exit__(self, *_):
        event.remove(self.motor, "before_cursor_execute", self._say)

    def _say(self, *_a, **_k):
        self.n += 1


# ───────────── 1. Set toplamı kuruş düzeyinde ─────────────

def test_kurusla_topla_float_artigi_birakmaz():
    # 1299.9 × 3 float toplamı 3899.7000000000003
    assert setler.kurusla_topla([1299.9, 1299.9, 1299.9]) == 3899.7
    assert setler.kurusla_topla([]) == 0.0
    assert setler.kurusla_topla([0.1, 0.2]) == 0.3


def test_butceyi_asmadi_mi_kurus_duzeyinde():
    assert setler.butce_icinde_mi(3899.7000000000003, 3899.7) is True
    assert setler.butce_icinde_mi(3899.71, 3899.7) is False


def test_set_toplami_butceye_tam_esitken_hedefte(db):
    u = kul(db)
    ws = [uye(db, u, 1299.9) for _ in range(3)]
    s = set_kur(db, u, ws, butce=3899.7)

    o = setler.ozet(db, setler.getir(db, u, s.id))

    assert o["toplam"] == 3899.7
    assert o["hedefte"] is True


def test_set_toplami_butceyi_bir_kurus_asinca_hedefte_degil(db):
    u = kul(db)
    ws = [uye(db, u, 1299.9) for _ in range(3)]
    s = set_kur(db, u, ws, butce=3899.69)

    o = setler.ozet(db, setler.getir(db, u, s.id))

    assert o["hedefte"] is False


def test_worker_set_toplami_butceye_esitken_uyari_uretir(db_uretim):
    db = db_uretim
    u = kul(db)
    ws = [uye(db, u, 1299.9) for _ in range(3)]
    db.commit()
    set_kur(db, u, ws, butce=3899.7)

    t = Tarayici(db, SahteCekici({}), HostThrottle(min_gap=0))
    t.uyari_uret(ws[0].product, None, gecmis=[])
    db.commit()

    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 1


# ───────────── 2. Telegram hesabı devralma ─────────────

@pytest.mark.parametrize("eski_sahip_id_buyuk", [True, False])
def test_telegram_devri_id_sirasindan_bagimsiz(db, eski_sahip_id_buyuk):
    a = kul(db, "a@x.com")
    b = kul(db, "b@x.com")                 # a.id < b.id
    yeni, eski = (a, b) if eski_sahip_id_buyuk else (b, a)
    eski.telegram_chat_id = "555"
    yeni.telegram_token = "tok"
    yeni.telegram_token_biter = utc_simdi() + timedelta(minutes=5)
    db.commit()

    k = ks.telegram_dogrula(db, "tok", "555")

    assert k is not None and k.id == yeni.id
    assert k.telegram_chat_id == "555"
    assert db.get(User, eski.id).telegram_chat_id is None


# ───────────── 3. Bozuk URL → IzlemeHatasi ─────────────

@pytest.mark.parametrize("url", ["http://[::1", "http://[abc", "https://[x/y"])
def test_ekle_bozuk_url_izleme_hatasi(db, url):
    u = kul(db)
    with pytest.raises(iz.IzlemeHatasi) as e:
        iz.ekle(db, u, url)
    assert "adres" in str(e.value).lower()


def test_kaynak_ekle_bozuk_url_izleme_hatasi(db):
    u = kul(db)
    w = uye(db, u, 100.0)
    db.commit()
    with pytest.raises(iz.IzlemeHatasi):
        iz.kaynak_ekle(db, u, w.id, "http://[::1")


# ───────────── 4. KVKK dışa aktarma: alanlar + N+1 ─────────────

def test_kvkk_disa_aktarim_kilit_ek_maliyet_ve_susturma_alanlari(db):
    u = kul(db)
    w = uye(db, u, 100.0, hedef=90.0, ek_maliyet=20.0)
    db.commit()
    iz.guncelle(db, u, w.id, sustur_gun=3)
    iz.aldim(db, u, w.id, fiyat=95.0)

    veri = ks.kisisel_verileri_disa_aktar(db, u)

    satir = veri["izlemeler"][0]
    db.refresh(w)
    assert satir["kilitli"] is True
    assert satir["kilitli_fiyat"] == 95.0
    assert satir["kilit_ts"] == w.kilit_ts.isoformat()
    assert satir["ek_maliyet"] == 20.0
    assert satir["sustur_bitis"] == w.sustur_bitis.isoformat()


def test_kvkk_disa_aktarim_kilitsiz_izlemede_bos_alanlar(db):
    u = kul(db)
    uye(db, u, 100.0)
    db.commit()

    satir = ks.kisisel_verileri_disa_aktar(db, u)["izlemeler"][0]

    assert satir["kilitli"] is False
    assert satir["kilitli_fiyat"] is None
    assert satir["kilit_ts"] is None
    assert satir["ek_maliyet"] is None
    assert satir["sustur_bitis"] is None


def test_kvkk_disa_aktarim_sorgu_sayisi_izleme_sayisindan_bagimsiz(db, motor):
    sayilar = {}
    for adet in (2, 9):
        db.rollback()
        for tablo in (Alert, PriceReading, Source, WatchSet):
            db.query(tablo).delete()
        db.query(Watch).delete()
        db.query(Product).delete()
        db.query(User).delete()
        db.commit()
        u = kul(db)
        ws = [uye(db, u, 100.0 + i) for i in range(adet)]
        set_kur(db, u, ws, butce=99999)
        uid = u.id
        db.expunge_all()
        with SorguSayaci(motor) as sayac:
            veri = ks.kisisel_verileri_disa_aktar(db, db.get(User, uid))
        assert len(veri["izlemeler"]) == adet
        assert all(len(i["urun_linkleri"]) == 1 for i in veri["izlemeler"])
        sayilar[adet] = sayac.n

    assert sayilar[2] == sayilar[9], sayilar


# ───────────── 5. Set adı ve bütçe sınırları ─────────────

def test_set_olustur_bos_ad_reddedilir(db):
    u = kul(db)
    for ad in ("", "   ", "\t\n"):
        with pytest.raises(setler.SetHatasi):
            setler.olustur(db, u, ad)
    assert db.query(WatchSet).count() == 0


def test_set_olustur_adi_kirpar(db):
    u = kul(db)
    assert setler.olustur(db, u, "  PC  ").ad == "PC"


def test_set_adi_en_cok_semadaki_uzunluk(db):
    u = kul(db)
    sema = next(m for m in semalar.SetIstegi.model_fields["ad"].metadata
                if hasattr(m, "max_length"))
    assert sema.max_length == setler.AD_EN_COK
    setler.olustur(db, u, "a" * setler.AD_EN_COK)
    with pytest.raises(setler.SetHatasi):
        setler.olustur(db, u, "a" * (setler.AD_EN_COK + 1))


def test_set_guncelle_bos_ad_reddedilir_ve_ad_degismez(db):
    u = kul(db)
    s = setler.olustur(db, u, "PC")
    with pytest.raises(setler.SetHatasi):
        setler.guncelle(db, u, s.id, ad="   ")
    db.rollback()
    assert db.get(WatchSet, s.id).ad == "PC"
    assert setler.guncelle(db, u, s.id, ad="  Ev ").ad == "Ev"


@pytest.mark.parametrize("butce", [
    float("inf"), float("-inf"), float("nan"), 1e30, -5.0, 0.0, 0.005,
    PARA_UST_SINIR + 1, True,
])
def test_set_olustur_gecersiz_butce_reddedilir(db, butce):
    u = kul(db)
    with pytest.raises(setler.SetHatasi):
        setler.olustur(db, u, "x", hedef_butce=butce)
    assert db.query(WatchSet).count() == 0


@pytest.mark.parametrize("butce", [0.01, 1500.0, PARA_UST_SINIR])
def test_set_olustur_gecerli_butce_kabul(db, butce):
    u = kul(db)
    assert setler.olustur(db, u, "x", hedef_butce=butce).hedef_butce == butce


def test_set_guncelle_gecersiz_butce_reddedilir_butce_temizlenebilir(db):
    u = kul(db)
    s = setler.olustur(db, u, "x", hedef_butce=1000.0)
    for kotu in (float("inf"), 1e30, 0.001):
        with pytest.raises(setler.SetHatasi):
            setler.guncelle(db, u, s.id, hedef_butce=kotu)
        db.rollback()
        assert db.get(WatchSet, s.id).hedef_butce == 1000.0
    assert setler.guncelle(db, u, s.id, hedef_butce=None).hedef_butce is None


# ───────────── 6. Fırsatlar: duraklatılmış ve alınmış dışarıda ─────────────

def test_firsatlar_duraklatilmis_ve_alinmis_izlemeyi_listelemez(db):
    u = kul(db)
    ws = [uye(db, u, 100.0) for _ in range(4)]
    for w in ws:
        w.product.sinyal = "dip"
        w.product.gecmis_gun = 30
        w.product.yuzdelik = 1
    ws[1].aktif = False
    ws[2].kilitli = True
    ws[2].kilitli_fiyat = 100.0
    db.commit()

    sonuc = iz.firsatlar(db, u)

    assert {w.id for w in sonuc} == {ws[0].id, ws[3].id}


# ───────────── 7. `guncelle` hata verince yarım değişiklik kalmaz ─────────────

def _degismedi(db, w, **beklenen):
    assert not db.dirty, list(db.dirty)
    db.commit()
    db.expire_all()
    w = db.get(Watch, w.id)
    for ad, deger in beklenen.items():
        assert getattr(w, ad) == deger, ad


def test_guncelle_bilinmeyen_alanla_susturmayi_yazmaz(db):
    u = kul(db)
    w = uye(db, u, 100.0, hedef=90.0)
    db.commit()

    with pytest.raises(iz.IzlemeHatasi):
        iz.guncelle(db, u, w.id, sustur_gun=5, bilinmeyen_alan=1)

    _degismedi(db, w, sustur_bitis=None, hedef_fiyat=90.0)


def test_guncelle_gecersiz_set_idyle_susturma_ve_yeniden_kurma_yazilmaz(db):
    u = kul(db)
    an = utc_simdi()
    w = uye(db, u, 100.0, hedef=90.0, son_bildirim_ts=an,
            son_bildirim_fiyat=88.0)
    db.commit()

    with pytest.raises(iz.IzlemeHatasi):
        iz.guncelle(db, u, w.id, sustur_gun=5, yeniden_kur=True,
                    set_idler=[99999])

    _degismedi(db, w, sustur_bitis=None, son_bildirim_ts=an,
               son_bildirim_fiyat=88.0)


def test_guncelle_gecersiz_degerle_hicbir_alan_yazilmaz(db):
    u = kul(db)
    w = uye(db, u, 100.0, hedef=90.0)
    db.commit()

    with pytest.raises(iz.GecersizDeger):
        iz.guncelle(db, u, w.id, sustur_gun=5, hedef_fiyat=-1.0)

    _degismedi(db, w, sustur_bitis=None, hedef_fiyat=90.0)


def test_guncelle_basarili_yolu_bozulmadi(db):
    u = kul(db)
    w = uye(db, u, 100.0)
    s = set_kur(db, u, [], butce=None)
    w = iz.guncelle(db, u, w.id, hedef_fiyat=80.0, sustur_gun=2,
                    set_idler=[s.id])
    assert w.hedef_fiyat == 80.0
    assert w.sustur_bitis is not None        # aynı istekte açık susturma kazanır
    assert w.set_idler == [s.id]
    w = iz.guncelle(db, u, w.id, hedef_fiyat=70.0)
    assert w.sustur_bitis is None            # hedef değişti: susturma kalkar


# ───────────── 8. UTM_* büyük-küçük harf duyarsız ─────────────

@pytest.mark.parametrize("ham, beklenen", [
    ("https://ornek.com/p?UTM_SOURCE=x&a=1", "https://ornek.com/p?a=1"),
    ("https://ornek.com/p?Utm_Campaign=x&a=1", "https://ornek.com/p?a=1"),
    ("https://ornek.com/p?utm_source=x&a=1", "https://ornek.com/p?a=1"),
    ("https://ornek.com/p?utm_yeni_bir_sey=x&a=1", "https://ornek.com/p?a=1"),
    # Başka parametrelere dokunulmaz (v, th, psc zaten listede; varyant kalır)
    ("https://ornek.com/p?variant=3&a=1", "https://ornek.com/p?variant=3&a=1"),
])
def test_url_normalize_utm_buyuk_kucuk_harf(ham, beklenen):
    assert iz.url_normalize(ham) == beklenen


# ───────────── 9. Set geçmişi: pencere ─────────────

def test_set_gecmisi_pencere_disindaki_okumalari_almaz(db):
    u = kul(db)
    w = uye(db, u, 100.0, gun_once=1)
    db.add(PriceReading(product_id=w.product_id, source_id=1, fiyat=500.0,
                        ts=utc_simdi() - timedelta(days=setler.GECMIS_GUN + 30)))
    s = set_kur(db, u, [w], butce=1000.0)

    noktalar = setler.gecmis(db, u, s.id)

    assert [n["toplam"] for n in noktalar] == [100.0]


def test_set_gecmisi_penceredeki_okumalar_korunur(db):
    u = kul(db)
    w = uye(db, u, 100.0, gun_once=1)
    db.add(PriceReading(product_id=w.product_id, source_id=1, fiyat=120.0,
                        ts=utc_simdi() - timedelta(days=setler.GECMIS_GUN - 5)))
    s = set_kur(db, u, [w], butce=1000.0)

    assert [n["toplam"] for n in setler.gecmis(db, u, s.id)] == [120.0, 100.0]


# ───────────── 10. Para girdileri: sonlu, kuruş altı yok ─────────────

@pytest.mark.parametrize("alan", ["hedef_fiyat", "ek_maliyet", "kilitli_fiyat"])
@pytest.mark.parametrize("deger", [0.001, 0.009, 0.0049])
def test_guncelle_kurus_alti_tutar_reddedilir(db, alan, deger):
    u = kul(db)
    w = uye(db, u, 100.0, hedef=90.0)
    db.commit()

    with pytest.raises(iz.GecersizDeger):
        iz.guncelle(db, u, w.id, **{alan: deger})

    _degismedi(db, w, hedef_fiyat=90.0)


def test_guncelle_acil_kurus_alti_reddedilir(db):
    u = kul(db)
    w = uye(db, u, 100.0, hedef=90.0)
    db.commit()
    with pytest.raises(iz.GecersizDeger):
        iz.guncelle(db, u, w.id, acil_fiyat=0.001)


def test_ekle_kurus_alti_hedef_reddedilir(db):
    u = kul(db)
    with pytest.raises(iz.GecersizDeger):
        iz.ekle(db, u, "https://m.com/yeni", hedef_fiyat=0.001)
    assert db.query(Watch).count() == 0


def test_aldim_kurus_alti_fiyat_reddedilir_sifir_kalir(db):
    u = kul(db)
    w = uye(db, u, 100.0)
    db.commit()
    with pytest.raises(iz.GecersizDeger):
        iz.aldim(db, u, w.id, fiyat=0.001)
    db.rollback()
    assert iz.aldim(db, u, w.id, fiyat=0.0).kilitli_fiyat == 0.0     # bedelsiz alım
    assert iz.aldim(db, u, w.id, fiyat=0.01).kilitli_fiyat == 0.01


def test_guncelle_kurus_siniri_ve_none_anlamlari_korunur(db):
    u = kul(db)
    w = uye(db, u, 100.0)
    db.commit()
    w = iz.guncelle(db, u, w.id, hedef_fiyat=0.01, ek_maliyet=0.01)
    assert (w.hedef_fiyat, w.ek_maliyet) == (0.01, 0.01)
    w = iz.guncelle(db, u, w.id, hedef_fiyat=None, ek_maliyet=None)
    assert (w.hedef_fiyat, w.ek_maliyet) == (None, None)
    with pytest.raises(iz.GecersizDeger):                 # ek maliyette 0 yok
        iz.guncelle(db, u, w.id, ek_maliyet=0)


@pytest.mark.parametrize("deger", [math.nan, math.inf, -math.inf])
def test_guncelle_sonlu_olmayan_tutar_reddedilir(db, deger):
    u = kul(db)
    w = uye(db, u, 100.0)
    db.commit()
    for alan in ("hedef_fiyat", "ek_maliyet", "kilitli_fiyat"):
        with pytest.raises(iz.GecersizDeger):
            iz.guncelle(db, u, w.id, **{alan: deger})


# ───────────── Ek: boş Telegram token'ı ─────────────

@pytest.mark.parametrize("token", [None, ""])
def test_telegram_dogrula_bos_token_none_doner(db, token):
    kul(db, "a@x.com")
    kul(db, "b@x.com")                    # ikisinin de token'ı yok
    assert ks.telegram_dogrula(db, token, "1") is None
    assert db.query(User).filter(User.telegram_chat_id.isnot(None)).count() == 0


# ───────────── Ek: kilitsizken tek başına `kilitli_fiyat` ─────────────

def test_guncelle_kilitsizken_kilitli_fiyat_reddedilir_hicbir_sey_yazilmaz(db):
    u = kul(db)
    w = uye(db, u, 100.0, hedef=90.0)
    db.commit()

    with pytest.raises(iz.GecersizDeger):
        iz.guncelle(db, u, w.id, kilitli_fiyat=50.0, sustur_gun=5,
                    hedef_fiyat=80.0)

    _degismedi(db, w, kilitli=False, kilitli_fiyat=None, sustur_bitis=None,
               hedef_fiyat=90.0)


def test_guncelle_kilidi_acarken_kilitli_fiyat_reddedilir(db):
    u = kul(db)
    w = uye(db, u, 100.0, kilitli=True, kilitli_fiyat=70.0)
    db.commit()

    with pytest.raises(iz.GecersizDeger):
        iz.guncelle(db, u, w.id, kilitli=False, kilitli_fiyat=60.0)

    _degismedi(db, w, kilitli=True, kilitli_fiyat=70.0)


def test_guncelle_kilitleme_ve_zaten_kilitliyken_kilitli_fiyat_serbest(db):
    u = kul(db)
    w = uye(db, u, 100.0)
    db.commit()
    w = iz.guncelle(db, u, w.id, kilitli=True, kilitli_fiyat=60.0)
    assert (w.kilitli, w.kilitli_fiyat) == (True, 60.0)
    w = iz.guncelle(db, u, w.id, kilitli_fiyat=65.0)       # ödenen düzeltme
    assert w.kilitli_fiyat == 65.0
    assert iz.aldim(db, u, w.id, fiyat=0.0).kilitli_fiyat == 0.0


def test_guncelle_kilitsizken_kilitli_fiyat_null_serbest(db):
    u = kul(db)
    w = uye(db, u, 100.0)
    db.commit()
    assert iz.guncelle(db, u, w.id, kilitli_fiyat=None).kilitli_fiyat is None
