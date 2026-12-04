"""M8/V4/V5 — gerçek mağaza sayfalarından küçültülmüş örnekler (`tests/sayfalar/`).

Örnekler `hata_html/` altındaki GERÇEK sayfalardan (Aralık 2026) kesildi:
yalnızca ayıklayıcının baktığı bölümler (başlık, fiyat kutusu, JSON-LD, stok
göstergesi, bot duvarı imzası) kaldı; çerez/oturum kimlikleri, tıklama
parametreleri, adres/konum, IP, yorum yazarları, script ve stil gövdeleri
çıkarıldı (karar S4: depo herkese açık).

Bu testler sentetik HTML'in ölçemediği şeyi ölçer: kural dosyaları ve
ayıklayıcı, sitenin GERÇEKTE döndürdüğü biçim karşısında ne yapıyor.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import ayikla, siteler

# Şema `motor` fikstüründe kurulur; modeller ondan ÖNCE içe aktarılmalı.
from keepmoney.models import PriceReading, Product, Source, User, Watch
from keepmoney.throttle import HostThrottle
from keepmoney.worker import Tarayici
from tests.test_worker import SahteCekici

SAYFALAR = Path(__file__).resolve().parent / "sayfalar"


def _cikar(dosya: str, host: str) -> ayikla.Cikarim:
    html = (SAYFALAR / dosya).read_text(encoding="utf-8")
    return ayikla.cikar(html, siteler.kural(host))


# ── V5 — Amazon: öne çıkan teklif (buybox) olmayan sayfa ──────────────────

def test_amazon_teklifsiz_sayfada_karusel_fiyati_okunmaz():
    """DEVIR §4.3 imzası: `#centerCol` kısa, fiyat kutusu boş, buybox'ta
    yalnızca "Satın Alma Seçeneklerini Gör". Ürünün kendi fiyatı sayfada
    YOK (31 gerçek sayfada gömülü JSON ve veri öznitelikleri dahil arandı).
    Sayfadaki tek fiyat sponsorlu karuseldedir ve okunmamalıdır."""
    c = _cikar("amazon_teklifsiz.html", "amazon.com.tr")
    assert c.fiyat is None
    assert c.guven == "yok"
    assert not c.engelli and not c.olu and not c.stok_yok
    assert c.baslik.startswith("MSI 26.5 MAG 271QP QD-OLED X24")


def test_amazon_stokta_yok_sayfasi_stok_yok_siniflanir():
    c = _cikar("amazon_stok_yok.html", "amazon.com.tr")
    assert c.fiyat is None
    assert c.stok_yok
    assert c.baslik.startswith("WD_BLACK SN850X NVMe SSD 2 TB")


def test_amazon_captcha_kabugu_engel_sayilir():
    assert _cikar("amazon_captcha.html", "amazon.com.tr").engelli


# ── V4 — sinerji.gen.tr: ilk gerçek sayfalar ──────────────────────────────

def test_sinerji_stoktaki_urun_json_ld_fiyatini_okur():
    """Sayfanın JSON-LD'si `{...};` biçiminde (sonda `;`) — eskiden blok
    düşüyordu. Okunan fiyat, sayfada görünen "₺ 35.132,72" ile aynı."""
    c = _cikar("sinerji_stokta.html", "sinerji.gen.tr")
    assert (c.fiyat, c.guven) == (35132.72, "json-ld")
    assert not c.stok_yok
    assert c.baslik == ("Kingston 32GB(2x16) Beast RGB 6000Mhz CL30 DDR5 EXPO "
                        "Ram (KF560C30BBEAK2-32TR)")


def _ld_ve_meta_fiyatsiz(dosya: str) -> str:
    html = (SAYFALAR / dosya).read_text(encoding="utf-8")
    html = re.sub(r"<script type=\"application/ld\+json\">.*?</script>", "",
                  html, flags=re.DOTALL)
    return re.sub(r"<meta[^>]*price[^>]*>", "", html)


# Fiyat kutusundan ÖNCE gelen, farklı fiyatlı bir `span.price` (ör. öneri
# kartı). Gerçek sayfada yok — sentetik tuzak: genel `span.price` seçicisi
# (`ayikla.GENEL_SECICILER`) belge sırasıyla ÖNCE bunu yakalar. Yalnızca
# kural seçicisi (`.priceWrapper span.price`) doğru kutuyu seçer.
_TUZAK = '<div class="oneri"><span class="price">₺ 99,00</span></div>'


def test_sinerji_kural_secicisi_dogru_fiyat_kutusunu_secer():
    """JSON-LD ve meta olmadan fiyatı KURAL seçicisi okur (eski
    `.product-price` gerçek sayfada HİÇ yoktu; fiyat genel `span.price`'tan
    tesadüfen geliyordu). Tuzak, kural seçicisi bozulur ya da silinirse bu
    testi kırmızıya çevirir."""
    html = _ld_ve_meta_fiyatsiz("sinerji_stokta.html").replace(
        '<div class="productInfo">', _TUZAK + '<div class="productInfo">')
    kural_ = siteler.kural("sinerji.gen.tr")
    assert ayikla.fiyat_ayikla(html, kural_) == (35132.72, "secici")
    # Kanıt: kural seçicisi olmadan (ya da eskisiyle) aynı sayfa tuzağı okur.
    kuralsiz = {k: v for k, v in kural_.items() if k != "fiyat_secici"}
    assert ayikla.fiyat_ayikla(html, kuralsiz) == (99.0, "secici")
    assert ayikla.fiyat_ayikla(
        html, {**kural_, "fiyat_secici": ".product-price"}) == (99.0, "secici")


def test_sinerji_tukenmis_urunun_yer_tutucu_fiyati_stok_yok_olur():
    """Tükenmiş üründe sayfa `product:price:amount=1.00` taşıyor. Eskiden
    bu 1,00 TL ürün fiyatı diye okunuyordu (JSON-LD bozuk sayılıp
    düşürüldüğü için `OutOfStock` beyanı görülmüyordu)."""
    c = _cikar("sinerji_tukendi.html", "sinerji.gen.tr")
    assert c.stok_yok
    assert c.baslik.startswith("Lian Li Lancool 217 INF ARGB Siyah")


def _ld_bozuk(dosya: str) -> str:
    """Ürün adına kaçışsız `"` sokar: JSON-LD hiç ayrışmaz."""
    html = (SAYFALAR / dosya).read_text(encoding="utf-8")
    bozuk = html.replace('"name": "', '"name": "17" "', 1)
    assert bozuk != html
    assert ayikla._ld_bloklari(ayikla._corba(bozuk)) == []
    return bozuk


def test_sinerji_tukenmis_json_ld_bozuksa_da_dom_kanitiyla_stok_yok():
    """1,00 TL koruması yalnızca JSON-LD'ye bağlı kalmamalı. JSON-LD
    ayrışmasa da "Stoğa Gelince Haber Ver" düğmesi (`tukendi_secici`)
    ürünü tükenmiş yapar; worker `stok_yok`ta fiyat yazmaz."""
    html = _ld_bozuk("sinerji_tukendi.html")
    kural_ = siteler.kural("sinerji.gen.tr")
    assert ayikla.cikar(html, kural_).stok_yok
    # Kanıt: kural anahtarı olmadan aynı sayfa 1,00 TL'yi satılık okurdu.
    kuralsiz = {k: v for k, v in kural_.items() if k != "tukendi_secici"}
    c = ayikla.cikar(html, kuralsiz)
    assert (c.fiyat, c.guven, c.stok_yok) == (1.0, "meta", False)


def test_sinerji_stoktaki_urun_tukendi_kanitindan_etkilenmez():
    """Stoktaki gerçek sayfada `.productActions` var ama `.stockAlert`
    yok; JSON-LD bozuk olsa da fiyat okunur, stok_yok değil."""
    for html in ((SAYFALAR / "sinerji_stokta.html").read_text(encoding="utf-8"),
                 _ld_bozuk("sinerji_stokta.html")):
        c = ayikla.cikar(html, siteler.kural("sinerji.gen.tr"))
        assert c.fiyat == 35132.72 and not c.stok_yok


def test_tukendi_secici_fiyat_yokken_de_stok_yok_der():
    html = '<div class="productActions"><a class="stockAlert">Haber ver</a></div>'
    assert ayikla.stok_yok_mu(html, {"tukendi_secici": ".stockAlert"})
    assert not ayikla.stok_yok_mu(html, {})


def test_worker_tukenmis_sinerji_sayfasinda_fiyat_yazmaz(motor):
    """`cikar` tükenmiş sayfada da `fiyat=1.0` döndürür; fiyatın YAZILMAMASI
    worker'ın `stok_yok` dalına bağlı. Uçtan uca: sahte çekiciyle gerçek
    örnek okunur, kaynak STOKTA_YOK olur, hiçbir yere 1,00 yazılmaz."""
    url = ("https://www.sinerji.gen.tr/"
           "lian-li-lancool-217-inf-argb-siyah-usb-32-e-atx-mid-tower-kasa-p-57222")
    db = sessionmaker(bind=motor)()
    try:
        u = User(email="a@x.com", password_hash="x")
        p = Product(ad="Lian Li Lancool 217", izleyen_sayisi=1)
        db.add_all([u, p])
        db.commit()
        s = Source(product_id=p.id, url=url, host="sinerji.gen.tr")
        db.add_all([s, Watch(user_id=u.id, product_id=p.id)])
        db.commit()
        # JSON-LD sağlam ve bozuk: iki yoldan da sonuç aynı olmalı.
        for html in ((SAYFALAR / "sinerji_tukendi.html").read_text(encoding="utf-8"),
                     _ld_bozuk("sinerji_tukendi.html")):
            t = Tarayici(db, SahteCekici({url: html}), HostThrottle(min_gap=0))
            t.urun_tara(p)
            db.refresh(s)
            db.refresh(p)
            assert s.durum == "STOKTA_YOK"
            assert s.son_fiyat is None
            assert p.guncel_fiyat is None
            okumalar = db.query(PriceReading).filter_by(source_id=s.id).all()
            assert okumalar and all(o.fiyat is None and o.stokta_var is False
                                    for o in okumalar)
    finally:
        db.close()


def test_incele_tukenmis_urunun_sayfadaki_fiyatini_okunmus_saymaz(
        tmp_path, monkeypatch, capsys):
    """`kaynak_dene --incele <klasör>` sınıfı `sonuc`tan yazar: tükenmiş
    üründe sayfada fiyat dursa da worker onu yazmaz. Eskiden satır
    "+ 1,00 TL" diye, sayfa "okundu" diye sayılıyordu."""
    from tests.test_m8_hata_sayfalari import _ag_yasak, _betik
    _ag_yasak(monkeypatch)
    (tmp_path / "sinerji.gen.tr-1.html").write_bytes(
        (SAYFALAR / "sinerji_tukendi.html").read_bytes())
    kod, cikti = _betik(monkeypatch, capsys, "--incele", str(tmp_path))
    assert kod == 1
    assert "OKUMA: 0/1" in cikti and "stok_yok=1" in cikti
    assert "1,00" not in cikti


def test_json_ld_sonundaki_noktali_virgul_blogu_dusurmez():
    html = ('<script type="application/ld+json">{"@type":"Product",'
            '"offers":{"price":"10.00","priceCurrency":"TRY"}};</script>')
    assert ayikla.fiyat_ayikla(html) == (10.0, "json-ld")


def test_json_ld_bozuk_kuyrukta_ilk_gecerli_nesne_alinir_gerisi_tahmin_edilmez():
    html = ('<script type="application/ld+json">{"@type":"Product",'
            '"offers":{"price":"10.00"}} ; {"price": 99 </script>')
    assert ayikla.fiyat_ayikla(html) == (10.0, "json-ld")
    tamamen_bozuk = ('<script type="application/ld+json">{"price": 99 </script>'
                     "<body>12,00 TL</body>")
    assert ayikla.fiyat_ayikla(tamamen_bozuk) == (12.0, "regex")


# ── Diğer hostlar: bot duvarları, yumuşak 404, kuralsız meta okuması ──────

def test_pttavm_cloudflare_engeli():
    assert _cikar("pttavm_cloudflare.html", "pttavm.com").engelli


def test_vatanbilgisayar_yumusak_404_olu():
    assert _cikar("vatanbilgisayar_yumusak_404.html", "vatanbilgisayar.com").olu


def test_hepsiburada_bot_duvarinda_fiyat_uydurulmaz():
    c = _cikar("hepsiburada_bot_duvari.html", "hepsiburada.com")
    assert c.fiyat is None and not c.stok_yok


def test_hepsiburada_bot_duvari_engel_sayilir():
    """Akamai duvarı (`HBBlockandCaptcha` iframe'i, başlık 'Hepsiburada |
    Güvenlik'): 10/10 gerçek sayfa eskiden 'fiyat-yok' sınıflanıyordu."""
    assert _cikar("hepsiburada_bot_duvari.html", "hepsiburada.com").engelli
    # İmza siteye bağlı değil, yapısal: kural verilmese de engel.
    html = (SAYFALAR / "hepsiburada_bot_duvari.html").read_text(encoding="utf-8")
    assert ayikla.guclu_engel_mi(html)


@pytest.mark.parametrize("dosya, host, fiyat, baslik", [
    ("wraithesports_meta.html", "wraithesports.com", 2399.0,
     "VXE Dragonfly R1 Wireless Mouse"),
    ("nurus_meta.html", "shop.nurus.com", 26200.0,
     "U-DO Yükseklik Ayarlı HDF Toz Boya Çalışma Masası"),
])
def test_kural_dosyasi_olmayan_magaza_meta_etiketinden(dosya, host, fiyat, baslik):
    assert "domain" not in siteler.kural(host)
    c = _cikar(dosya, host)
    assert (c.fiyat, c.guven, c.baslik) == (fiyat, "meta", baslik)


# ── Örnek klasörünün kendisi: küçük ve kişisel veriden arınmış ────────────

BOYUT_TAVANI = 8 * 1024

KISISEL_VERI_KALIPLARI = {
    "e-posta": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "oturum kimliği": re.compile(r"session-?id|ubid|csrf", re.IGNORECASE),
    "tıklama parametresi": re.compile(r"srsltid|[?&/]ref=|gclid|fbclid", re.IGNORECASE),
    "IP adresi": re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
    "çerez": re.compile(r"document\.cookie|set-cookie", re.IGNORECASE),
}


def _ornekler() -> list[Path]:
    return sorted(SAYFALAR.glob("*"))


def test_ornek_klasoru_bos_degil():
    assert len(_ornekler()) >= 5


@pytest.mark.parametrize("dosya", _ornekler(), ids=lambda p: p.name)
def test_ornek_boyut_tavaninin_altinda(dosya):
    assert dosya.suffix == ".html"
    assert dosya.stat().st_size <= BOYUT_TAVANI, (
        f"{dosya.name}: {dosya.stat().st_size} bayt — örnek küçültülmeli")


@pytest.mark.parametrize("dosya", _ornekler(), ids=lambda p: p.name)
def test_ornekte_kisisel_veri_kalibi_yok(dosya):
    metin = dosya.read_text(encoding="utf-8")
    for ad, kalip in KISISEL_VERI_KALIPLARI.items():
        bulunan = kalip.search(metin)
        assert bulunan is None, f"{dosya.name}: {ad} → {bulunan.group(0)!r}"


@pytest.mark.parametrize("dosya", _ornekler(), ids=lambda p: p.name)
def test_ornekte_yalniz_okunan_gomulu_veri_betigi_ve_yorum_yok(dosya):
    """Betik gövdesi yalnızca ayıklayıcının okuduğu gömülü veri olabilir:
    JSON-LD ya da kural dosyasındaki `gomulu_fiyat.betik_oneki` (n11)."""
    metin = dosya.read_text(encoding="utf-8")
    assert "<!--" not in metin
    assert "<style" not in metin.lower()
    onekler = {k["gomulu_fiyat"]["betik_oneki"] for k in
               (siteler.kural(d) for d in siteler.tanimli_siteler())
               if k.get("gomulu_fiyat")}
    for etiket, govde in re.findall(r"(<script[^>]*>)(.*?)</script>", metin,
                                    flags=re.IGNORECASE | re.DOTALL):
        if 'type="application/ld+json"' in etiket:
            continue
        assert any(govde.strip().startswith(o) for o in onekler), etiket
