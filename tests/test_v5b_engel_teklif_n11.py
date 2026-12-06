"""V5 devamı — Hepsiburada bot duvarı, Amazon "öne çıkan teklif yok"
(MIMARI K83) ve n11'in gömülü sayfa verisi. Örnekler `tests/sayfalar/`
altında, gerçek sayfalardan küçültülmüş (bkz. test_v5_kayitli_sayfalar)."""
from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import ayikla, siteler

# Şema `motor` fikstüründe kurulur; modeller ondan ÖNCE içe aktarılmalı.
from keepmoney.cli import _urun_durumu_metni
from keepmoney.hata_sayfalari import SayfaDeposu, klasoru_incele
from keepmoney.models import (
    Alert,
    OkumaDenemesi,
    PriceReading,
    Product,
    Source,
    User,
    Watch,
)
from keepmoney.throttle import HostThrottle
from keepmoney.worker import OKUMA_SEBEPLERI, SAKLANAN_SEBEPLER, Tarayici
from tests.test_worker import SahteCekici

SAYFALAR = Path(__file__).resolve().parent / "sayfalar"
AMAZON = siteler.kural("amazon.com.tr")


def _oku(dosya: str) -> str:
    return (SAYFALAR / dosya).read_text(encoding="utf-8")


# ── Amazon: ayıklayıcı düzeyi ─────────────────────────────────────────────

def test_amazon_teklifsiz_sayfa_teklif_yok_olur():
    c = ayikla.cikar(_oku("amazon_teklifsiz.html"), AMAZON)
    assert c.teklif_yok
    assert c.fiyat is None and not c.stok_yok and not c.engelli and not c.olu


def test_teklifsiz_secici_tanimsizsa_davranis_degismez():
    kuralsiz = {k: v for k, v in AMAZON.items() if k != "teklifsiz_secici"}
    c = ayikla.cikar(_oku("amazon_teklifsiz.html"), kuralsiz)
    assert c.fiyat is None and not c.teklif_yok


def test_fiyat_okunan_sayfada_dugme_olsa_da_fiyat_kazanir():
    """Satıcı atanmış sayfada da "Satın Alma Seçeneklerini Gör" bulunabilir;
    fiyat okunduysa `teklif_yok` asla True olmaz."""
    html = ('<html><body><div id="centerCol"><span id="productTitle">Ürün</span>'
            '<div id="corePrice_desktop"><span class="a-price">'
            '<span class="a-offscreen">1.299,00 TL</span></span></div></div>'
            '<div id="desktop_buybox"><span id="buybox-see-all-buying-choices">'
            'Satın Alma Seçeneklerini Gör</span></div></body></html>')
    c = ayikla.cikar(html, AMAZON)
    assert (c.fiyat, c.guven) == (1299.0, "secici")
    assert not c.teklif_yok


def test_captcha_hala_engelli_stoksuz_hala_stok_yok():
    captcha = ayikla.cikar(_oku("amazon_captcha.html"), AMAZON)
    assert captcha.engelli and not captcha.teklif_yok
    stoksuz = ayikla.cikar(_oku("amazon_stok_yok.html"), AMAZON)
    assert stoksuz.stok_yok and not stoksuz.teklif_yok


def test_klasor_incelemesi_teklif_yok_yazar(tmp_path):
    depo = SayfaDeposu(tmp_path)
    depo.sakla("amazon.com.tr", _oku("amazon_teklifsiz.html"))
    depo.sakla("amazon.com.tr", _oku("amazon_stok_yok.html"))
    depo.sakla("hepsiburada.com", _oku("hepsiburada_bot_duvari.html"))
    sonuclar = sorted(s.sonuc for s in klasoru_incele(tmp_path))
    assert sonuclar == ["engelli", "stok_yok", "teklif-yok"]


# ── Amazon: worker düzeyi ─────────────────────────────────────────────────

URL = "https://www.amazon.com.tr/dp/B0BSLHZKB6"


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


def _kur(db, html: str, **kaynak_alanlari):
    u = User(email="a@x.com", password_hash="x")
    p = Product(ad="MSI MAG 271QP", izleyen_sayisi=1)
    db.add_all([u, p])
    db.commit()
    s = Source(product_id=p.id, url=URL, host="amazon.com.tr", **kaynak_alanlari)
    db.add_all([s, Watch(user_id=u.id, product_id=p.id, hedef_fiyat=100000)])
    db.commit()
    t = Tarayici(db, SahteCekici({URL: html}), HostThrottle(min_gap=0),
                 urun_sonuclari=True)
    return p, s, t


def test_worker_teklifsiz_sayfa_stok_yok_yolundan_isler(db):
    """K83: kaynak STOKTA_YOK, fiyat yazılmaz, hata serisi sıfırlanır,
    KAYNAK_BOZUK/uyarı yok, host cezası yok; deneme sebebi `teklif-yok`."""
    p, s, t = _kur(db, _oku("amazon_teklifsiz.html"),
                   hata_serisi=7, bozuk_uyarildi=True)
    from keepmoney.worker import TaramaSonucu
    sonuc = TaramaSonucu()
    t.urun_tara(p, sonuc)
    db.commit()

    assert s.durum == "STOKTA_YOK"
    assert s.hata_serisi == 0 and not s.bozuk_uyarildi
    assert s.son_fiyat is None and p.guncel_fiyat is None
    okumalar = db.query(PriceReading).all()
    assert len(okumalar) == 1
    assert okumalar[0].fiyat is None and okumalar[0].stokta_var is False
    assert db.query(Alert).count() == 0
    assert t.throttle.ceza_durumu("amazon.com.tr") == 0
    denemeler = db.query(OkumaDenemesi).all()
    assert [d.sebep for d in denemeler] == ["teklif-yok"]
    assert "teklif-yok" in OKUMA_SEBEPLERI
    # M8: stok_yok gibi "okunamayan" SAYILMAZ, sayfası saklanmaz.
    assert "teklif-yok" not in SAKLANAN_SEBEPLER
    # T5 ürün satırı: durum stok_yok (yeni durum kodu yok), sebep ayırt eder.
    (satir,) = sonuc.urunler
    assert (satir["durum"], satir["sebep"]) == ("stok_yok", "teklif-yok")
    assert _urun_durumu_metni(satir).startswith("öne çıkan teklif yok")
    assert _urun_durumu_metni({**satir, "sebep": "stok_yok"}) == "stokta yok"


def test_worker_teklifsiz_sayfa_saklanmaz(db, tmp_path):
    p, _, t = _kur(db, _oku("amazon_teklifsiz.html"))
    t.sayfa_deposu = SayfaDeposu(tmp_path)
    t.urun_tara(p)
    assert t.sayfa_deposu.dosyalar() == []


# ── Hepsiburada ───────────────────────────────────────────────────────────

def test_hepsiburada_duvari_kuralsiz_da_engel():
    assert ayikla.cikar(_oku("hepsiburada_bot_duvari.html")).engelli


# ── n11: gömülü sayfa verisi ──────────────────────────────────────────────

N11 = siteler.kural("n11.com")


def test_n11_fiyat_kutusu_bosken_ana_urunun_gomulu_fiyati_okunur():
    """`.newPrice` boş; `window.model.product.skuUrl` yolu kanonik yolla
    aynı → ana ürün. Gösterilen fiyat (`displayPrice`) okunur, sepet fiyatı
    (`finalPrice` 2.543,80) okunmaz. Güven seçiciden zayıf: "meta"."""
    c = ayikla.cikar(_oku("n11_gomulu_fiyat.html"), N11)
    assert (c.fiyat, c.guven) == (2765.0, "meta")
    assert not c.stok_yok and not c.teklif_yok


def test_n11_kategori_sayfasinda_fiyat_okunmaz():
    c = ayikla.cikar(_oku("n11_kategori.html"), N11)
    assert c.fiyat is None and c.guven == "yok"


def test_n11_nesne_baska_urune_aitse_okunmaz():
    html = _oku("n11_gomulu_fiyat.html").replace(
        '"skuUrl": "/urun/aula-f87', '"skuUrl": "/urun/baska-urun-aula-f87')
    assert ayikla.fiyat_ayikla(html, N11) == (None, "yok")


def test_n11_kanonik_yoksa_okunmaz():
    html = _oku("n11_gomulu_fiyat.html")
    html = html[:html.index('<link rel="canonical"')] + html[html.index("</head>"):]
    assert ayikla.fiyat_ayikla(html, N11) == (None, "yok")


def test_n11_fiyat_dizesi_tl_tasimiyorsa_okunmaz():
    html = _oku("n11_gomulu_fiyat.html").replace(
        '"displayPrice": "2.765 TL", "displayPriceNumber"',
        '"displayPrice": "2.765 USD", "displayPriceNumber"')
    assert ayikla.fiyat_ayikla(html, N11) == (None, "yok")


def test_gomulu_fiyat_yalniz_kurali_olan_sitede_calisir():
    """Genel ayıklayıcının diğer sitelerdeki davranışı değişmez."""
    assert ayikla.fiyat_ayikla(_oku("n11_gomulu_fiyat.html")) == (None, "yok")
    assert ayikla.fiyat_ayikla(_oku("n11_gomulu_fiyat.html"), AMAZON) == (None, "yok")


def test_n11_fiyat_kutusu_doluysa_secici_kazanir():
    html = _oku("n11_gomulu_fiyat.html").replace(
        '<div class="newPrice"><ins></ins></div>',
        '<div class="newPrice"><ins>2.799,00 TL</ins></div>')
    assert ayikla.fiyat_ayikla(html, N11) == (2799.0, "secici")


# ── Sağlamlık: bozuk girdi okumayı çökertmez ──────────────────────────────

def test_n11_kanonikte_dengesiz_koseli_parantez_fiyatsiz_doner():
    """`urlparse` dengesiz `[` için ValueError ("Invalid IPv6 URL") atar;
    kanıt yok sayılır, fiyat okunmaz, istisna sızmaz."""
    html = _oku("n11_gomulu_fiyat.html").replace(
        'href="https://www.n11.com/urun/', 'href="http://[bozuk/urun/')
    assert ayikla.fiyat_ayikla(html, N11) == (None, "yok")
    assert ayikla.cikar(html, N11).fiyat is None


def test_n11_gomulu_urlde_dengesiz_koseli_parantez_fiyatsiz_doner():
    html = _oku("n11_gomulu_fiyat.html").replace(
        '"skuUrl": "/urun/', '"skuUrl": "http://[bozuk/urun/')
    assert ayikla.fiyat_ayikla(html, N11) == (None, "yok")
    assert ayikla.cikar(html, N11).fiyat is None


DERIN = "[" * 200_000


def test_n11_asiri_derin_gomulu_betik_fiyatsiz_doner():
    html = _oku("n11_gomulu_fiyat.html").replace(
        '<script>window.model = {"product"',
        '<script>window.model = {"a": ' + DERIN + '</script>'
        '<script>window.yok = {"product"')
    assert ayikla.fiyat_ayikla(html, N11) == (None, "yok")
    assert ayikla.cikar(html, N11).fiyat is None


def _ld_sayfa(blok: str) -> str:
    return ('<html><head><script type="application/ld+json">' + blok
            + '</script></head><body><p>Ürün</p></body></html>')


LD_URUN = ('{"@type": "Product", "name": "X", "offers": {"@type": "Offer",'
           ' "price": "1299.90", "priceCurrency": "TRY"}}')


def test_asiri_derin_json_ld_blogu_duser():
    """`json.loads` yolu: RecursionError yakalanır, blok düşer."""
    html = _ld_sayfa('{"a": ' + DERIN)
    assert ayikla.fiyat_ayikla(html) == (None, "yok")
    assert ayikla.cikar(html).fiyat is None


def test_ardisik_degerlerde_asiri_derin_deger_duser_oncekiler_kalir():
    """`_ld_ardisik_degerler` yolu (bozuk blok → değer değer çözme): derin
    değer düşer, ondan önce çözülen ürün kalır."""
    assert len(ayikla._ld_ardisik_degerler(LD_URUN + ";" + DERIN)) == 1
    html = _ld_sayfa(LD_URUN + ";" + '{"a": ' + DERIN)
    assert ayikla.fiyat_ayikla(html) == (1299.9, "json-ld")


# ── n11: ana ürün nesnesinin kendi stok beyanı ────────────────────────────

def _n11_beyanli(beyan: str, baska_urun: bool = False) -> str:
    html = _oku("n11_gomulu_fiyat.html")
    if baska_urun:
        html = html.replace('"skuUrl": "/urun/', '"skuUrl": "/urun/baska-urun-')
    return html.replace('"displayPriceNumber": 2765,',
                        '"displayPriceNumber": 2765, ' + beyan + ",")


@pytest.mark.parametrize("beyan", [
    '"outOfStock": true, "availableToBuy": true',
    '"outOfStock": false, "availableToBuy": false',
])
def test_n11_tukenmis_nesne_fiyat_okunmaz_stok_yok(beyan):
    """Sayfada metin sinyali YOK; nesnenin kendi beyanı yeter."""
    html = _n11_beyanli(beyan)
    c = ayikla.cikar(html, N11)
    assert c.fiyat is None and c.stok_yok and not c.teklif_yok
    assert ayikla.stok_yok_mu(html, N11)


def test_n11_stoktaki_nesne_etkilenmez():
    """Gerçek sayfalardaki değerler: `outOfStock: false`,
    `availableToBuy: true`, `stock: 43`."""
    html = _n11_beyanli('"outOfStock": false, "availableToBuy": true, "stock": 43')
    c = ayikla.cikar(html, N11)
    assert (c.fiyat, c.guven, c.stok_yok) == (2765.0, "meta", False)


def test_n11_tukendi_kuralda_tanimsizsa_davranis_degismez():
    kural = {**N11, "gomulu_fiyat": {
        k: v for k, v in N11["gomulu_fiyat"].items() if k != "tukendi"}}
    html = _n11_beyanli('"outOfStock": true, "availableToBuy": false')
    c = ayikla.cikar(html, kural)
    assert (c.fiyat, c.guven, c.stok_yok) == (2765.0, "meta", False)


def _kutu_dolu(html: str) -> str:
    return html.replace('<div class="newPrice"><ins></ins></div>',
                        '<div class="newPrice"><ins>2.799,00 TL</ins></div>')


@pytest.mark.parametrize("beyan", [
    '"outOfStock": true, "availableToBuy": true',
    '"outOfStock": false, "availableToBuy": false',
])
def test_n11_kutu_doluyken_tukenmis_nesne_stok_yok_sayilir(beyan):
    """Fiyat seçiciyle okunsa da nesnenin kendi "tükendi" beyanı kazanır:
    sayfada duran fiyat satın alınabilir fiyat değildir."""
    c = ayikla.cikar(_kutu_dolu(_n11_beyanli(beyan)), N11)
    assert c.guven == "secici" and c.stok_yok


def test_n11_kutu_doluyken_stoktaki_nesne_fiyatli_kalir():
    html = _kutu_dolu(_n11_beyanli('"outOfStock": false, "availableToBuy": true'))
    c = ayikla.cikar(html, N11)
    assert (c.fiyat, c.guven, c.stok_yok) == (2799.0, "secici", False)


def test_n11_kutu_doluyken_baska_urunun_tukendi_beyani_etkisiz():
    html = _kutu_dolu(_n11_beyanli('"outOfStock": true', baska_urun=True))
    c = ayikla.cikar(html, N11)
    assert (c.fiyat, c.stok_yok) == (2799.0, False)


N11_URL = "https://www.n11.com/urun/aula-f87"


def test_n11_kutu_doluyken_tukenmis_nesne_worker_fiyat_yazmaz(db):
    """Worker düzeyi: kaynak STOKTA_YOK olur, fiyatlı okuma yazılmaz."""
    html = _kutu_dolu(_n11_beyanli('"outOfStock": true'))
    u = User(email="a@x.com", password_hash="x")
    p = Product(ad="Aula F87", izleyen_sayisi=1)
    db.add_all([u, p])
    db.commit()
    s = Source(product_id=p.id, url=N11_URL, host="n11.com")
    db.add_all([s, Watch(user_id=u.id, product_id=p.id, hedef_fiyat=100000)])
    db.commit()
    t = Tarayici(db, SahteCekici({N11_URL: html}), HostThrottle(min_gap=0))
    t.urun_tara(p)
    db.commit()
    assert s.durum == "STOKTA_YOK"
    assert s.son_fiyat is None and p.guncel_fiyat is None
    assert not db.query(PriceReading).filter(PriceReading.fiyat.isnot(None)).count()


def test_n11_baska_urunun_tukendi_beyani_stok_yok_saymaz():
    """Yol eşleşmesini geçemeyen nesnenin beyanı ana ürüne ait değildir."""
    html = _n11_beyanli('"outOfStock": true', baska_urun=True)
    c = ayikla.cikar(html, N11)
    assert c.fiyat is None and not c.stok_yok


# ── Hepsiburada: imza yapısal (iframe + içeriksiz sayfa) ──────────────────

def test_hb_imzasini_betikte_anan_fiyatli_sayfa_engelli_degil():
    html = ('<html><head><title>X Fiyatı</title>'
            '<script type="application/ld+json">' + LD_URUN + '</script>'
            '<script>var duvar = "https://static.hepsiburada.net/security/'
            'HBBlockandCaptcha.html";</script></head>'
            '<body><h1>X</h1></body></html>')
    assert not ayikla.guclu_engel_mi(html)
    c = ayikla.cikar(html)
    assert not c.engelli and (c.fiyat, c.guven) == (1299.9, "json-ld")


def test_hb_iframe_olsa_da_icerikli_sayfa_guclu_engel_degil():
    html = ('<html><head><title>X</title></head><body>'
            '<iframe src="https://static.hepsiburada.net/security/'
            'HBBlockandCaptcha.html"></iframe>'
            '<p>' + "Ürün açıklaması uzun metin. " * 40 + '</p></body></html>')
    assert not ayikla.guclu_engel_mi(html)


def test_hb_gercek_duvar_ornegi_hala_guclu_engel():
    assert ayikla.guclu_engel_mi(_oku("hepsiburada_bot_duvari.html"))
