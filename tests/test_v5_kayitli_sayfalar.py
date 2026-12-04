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

from keepmoney import ayikla, siteler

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


def test_sinerji_fiyat_kutusu_seciciyle_de_ayni_fiyat():
    """JSON-LD olmasa da kural dosyasındaki seçici görünen fiyatı okur
    (eski `.product-price` seçicisi gerçek sayfada HİÇ yoktu)."""
    html = (SAYFALAR / "sinerji_stokta.html").read_text(encoding="utf-8")
    html = re.sub(r"<script type=\"application/ld\+json\">.*?</script>", "",
                  html, flags=re.DOTALL)
    html = re.sub(r"<meta[^>]*price[^>]*>", "", html)
    assert ayikla.fiyat_ayikla(html, siteler.kural("sinerji.gen.tr")) == (
        35132.72, "secici")


def test_sinerji_tukenmis_urunun_yer_tutucu_fiyati_stok_yok_olur():
    """Tükenmiş üründe sayfa `product:price:amount=1.00` taşıyor. Eskiden
    bu 1,00 TL ürün fiyatı diye okunuyordu (JSON-LD bozuk sayılıp
    düşürüldüğü için `OutOfStock` beyanı görülmüyordu). Şimdi beyan
    okunur: `stok_yok` → worker fiyat YAZMAZ."""
    c = _cikar("sinerji_tukendi.html", "sinerji.gen.tr")
    assert c.stok_yok
    assert c.baslik.startswith("Lian Li Lancool 217 INF ARGB Siyah")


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


@pytest.mark.xfail(strict=True, reason=(
    "ÖNERİ, uygulanmadı: Hepsiburada'nın Akamai duvarı (`HBBlockandCaptcha` "
    "iframe'i, başlık 'Hepsiburada | Güvenlik') hiçbir engel imzasına "
    "uymuyor; 10/10 gerçek sayfa 'fiyat-yok' sınıflanıyor"))
def test_hepsiburada_bot_duvari_engel_sayilmali():
    assert _cikar("hepsiburada_bot_duvari.html", "hepsiburada.com").engelli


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
def test_ornekte_yalniz_json_ld_betigi_ve_yorum_yok(dosya):
    metin = dosya.read_text(encoding="utf-8")
    assert "<!--" not in metin
    assert "<style" not in metin.lower()
    for etiket in re.findall(r"<script[^>]*>", metin, flags=re.IGNORECASE):
        assert 'type="application/ld+json"' in etiket, etiket
