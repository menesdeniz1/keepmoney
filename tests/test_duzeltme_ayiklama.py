"""Ayıklama, robots, SSRF kapısı ve site kuralı yükleyicisindeki doğrulanmış
hataların regresyon testleri (kod analizi, 3 Aralık 2026).

Her test, düzeltmeden ÖNCE başarısız olacak biçimde yazıldı.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from keepmoney.ayikla import (
    cikar,
    engel_mi,
    fiyat_ayikla,
    puan_ayikla,
    stok_yok_mu,
)
from keepmoney.fiyat import parse_tl
from keepmoney.robots import RobotsKapisi

# conftest'teki `_robots_ag_yok` yalnızca `test_robots.py`yi dışarıda bırakır;
# burada gerçek indirme adımı (HTTP seviyesinde sahtelenerek) sınanıyor. Sınıf
# özniteliği testten ÖNCE yamalanır, bu yüzden gerçeği içe aktarma anında alınır.
_GERCEK_OKU = RobotsKapisi._oku


def sayfa(govde: str = "", ust: str = "", baslik: str = "Ürün Sayfası") -> str:
    return (f"<html><head><title>{baslik}</title>{ust}</head>"
            f"<body>{govde}</body></html>")


def ld(icerik) -> str:
    ham = icerik if isinstance(icerik, str) else json.dumps(icerik)
    return f'<script type="application/ld+json">{ham}</script>'


def urun(fiyat: str = "45999", **ek) -> dict:
    return {"@context": "https://schema.org", "@type": "Product", "name": "X",
            "offers": {"@type": "Offer", "price": fiyat,
                       "priceCurrency": "TRY"}, **ek}


# ── 1) Cloudflare JS-algılama betiği normal sayfayı engelli yapmamalı ──

JSD_ETIKETI = ('<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js">'
               '</script>')
JSD_SATIRICI = ("<script>(function(){var s=document.createElement('script');"
                "s.src='/cdn-cgi/challenge-platform/h/b/scripts/jsd/abc/main.js';"
                "document.body.appendChild(s)})();</script>")


@pytest.mark.parametrize("betik", [JSD_ETIKETI, JSD_SATIRICI])
def test_cloudflare_jsd_betigi_normal_sayfayi_engellemez(betik):
    html = sayfa("<h1>X</h1>", ust=ld(urun()) + betik)
    assert engel_mi(html) is False
    sonuc = cikar(html)
    assert sonuc.engelli is False
    assert sonuc.fiyat == 45999.0


def test_cloudflare_meydan_okuma_sayfasi_engelli_kalir():
    """Gerçek meydan okuma imzası (orchestrate) jsd betiğiyle yan yana olsa
    da engel sayılır."""
    html = sayfa(
        '<script src="/cdn-cgi/challenge-platform/h/b/orchestrate"></script>'
        + JSD_ETIKETI)
    assert engel_mi(html) is True
    assert cikar(html).engelli is True


# ── 2) Ham satır sonu içeren JSON-LD ──

def test_jsonld_ham_satir_sonu_atilmaz():
    ham = ('{"@type":"Product","name":"Y","description":"satir1\nsatir2",'
           '"offers":{"@type":"Offer","price":"1299.90","priceCurrency":"TRY"}}')
    assert fiyat_ayikla(sayfa(ust=ld(ham))) == (1299.9, "json-ld")


# ── 3) metin_alani varsa genel seçiciler yalnızca o alanda arar ──

KARUSEL = ("<div id='anaKolon'><h1>Ana</h1><p>Tükendi</p></div>"
           "<div class='karusel'><span class='product-price'>99,90 TL</span>"
           "</div>")


def test_genel_secici_metin_alani_disina_cikmaz():
    assert fiyat_ayikla(sayfa(KARUSEL), {"metin_alani": "#anaKolon"}) == (
        None, "yok")


def test_genel_secici_metin_alani_icinde_calisir():
    html = sayfa("<div id='anaKolon'><span class='product-price'>1.499,00 TL"
                 "</span></div><div class='karusel'>"
                 "<span class='product-price'>99,90 TL</span></div>")
    assert fiyat_ayikla(html, {"metin_alani": "#anaKolon"}) == (
        1499.0, "secici")


def test_metin_alani_sayfada_yoksa_genel_secici_eski_gibi_calisir():
    """Alan bulunamazsa mevcut davranış korunur: genel seçiciler tüm belgede."""
    html = sayfa("<span class='product-price'>1.499,00 TL</span>")
    assert fiyat_ayikla(html, {"metin_alani": "#yok"}) == (1499.0, "secici")


def test_metin_alani_yokken_genel_secici_tum_belgede():
    html = sayfa("<span class='product-price'>1.499,00 TL</span>")
    assert fiyat_ayikla(html) == (1499.0, "secici")


# ── 4) parse_tl: nokta yalnızca geçerli binlik gruplamasında binliktir ──

@pytest.mark.parametrize("girdi,beklenen", [
    ("1299.990", 1299.99),
    ("1.299", 1299.0),
    ("12.999.000", 12999000.0),
    ("1299.90", 1299.9),
    ("1.299,90", 1299.9),
    ("45999", 45999.0),
    ("53599.000", 53599.0),        # ilk grup 5 hane: nokta ondalık
])
def test_parse_tl_nokta_binlik_mi_ondalik_mi(girdi, beklenen):
    assert parse_tl(girdi) == pytest.approx(beklenen)


def test_parse_tl_sifirla_baslayan_ilk_grup_binlik_degildir():
    """'0.001' eskiden 1.0 (0 + '001' → '0001') dönüyordu: sıfırla başlayan
    ilk grup binlik gruplaması olamaz, nokta ondalıktır."""
    from keepmoney.fiyat import _binlik_gruplamasi_mi

    assert parse_tl("0.5") == 0.5
    assert parse_tl("0.999") == 1.0       # 0.999 → kuruşa yuvarlı (999 DEĞİL)
    assert parse_tl("0.001") is None      # 0.001 → kuruşa yuvarlanınca 0
    for ham in ("0.001", "0.5", "0.999", "0.500"):
        assert _binlik_gruplamasi_mi(ham) is False
    # Geçerli gruplamalar aynen kalır
    assert parse_tl("1.299") == 1299.0
    assert parse_tl("12.999.000") == 12999000.0


@pytest.mark.parametrize("girdi,beklenen", [
    ("1299,990", 1299.99),       # ilk grup 4 hane: virgül ondalık (Türkçe)
    ("0,500", 0.5),              # ilk grup 0 ile başlıyor: ondalık
    ("1,299", 1299.0),           # geçerli gruplama: bugünkü davranış
    ("53,599", 53599.0),
    ("1,053,599", 1053599.0),
    ("53599,50", 53599.5),
])
def test_parse_tl_virgul_binlik_mi_ondalik_mi(girdi, beklenen):
    assert parse_tl(girdi) == pytest.approx(beklenen)


def test_parse_tl_gecersiz_coklu_virgul_none():
    """'1,2,3': ne geçerli binlik ne ondalık — tahmin yok."""
    assert parse_tl("1,2,3") is None


def test_jsonld_dize_fiyat_uc_haneli_ondalik():
    html = sayfa(ust=ld(urun("1299.990")))
    assert fiyat_ayikla(html) == (1299.99, "json-ld")


def test_parse_tl_gecersiz_coklu_nokta_none():
    """'1.2.3': ne geçerli binlik ne ondalık — tahmin yok."""
    assert parse_tl("1.2.3") is None


# ── 5) stok_yok_mu yalnızca ana ürünün teklifine bakar ──

def _oneri_listesi(durum: str) -> dict:
    return {"@type": "ItemList", "itemListElement": [
        {"@type": "ListItem", "item": {
            "@type": "Product", "name": "Kablo",
            "offers": {"@type": "Offer", "availability": durum}}}]}


def test_stok_yok_oneri_listesindeki_outofstock_ana_urunu_etkilemez():
    ana = {"@type": "Product", "name": "ana",
           "offers": {"@type": "Offer", "priceCurrency": "TRY"}}
    html = sayfa("<h1>ana</h1>", ust=ld([
        ana, _oneri_listesi("https://schema.org/OutOfStock")]))
    assert stok_yok_mu(html) is False
    assert cikar(html).stok_yok is False


def test_stok_yok_ana_urun_outofstock_ise_true():
    ana = {"@type": "Product", "name": "ana", "offers": {
        "@type": "Offer", "availability": "https://schema.org/OutOfStock"}}
    html = sayfa(ust=ld([ana, _oneri_listesi("https://schema.org/InStock")]))
    assert stok_yok_mu(html) is True


# ── 6) puan_ayikla: ana ürünün puanı, güvenli sayı okuma ──

def test_puan_oneri_urunun_puanini_almaz():
    bloklar = [
        {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": {
            "@type": "Product", "name": "kablo",
            "aggregateRating": {"ratingValue": "2.1", "reviewCount": "5"}}}]},
        {"@type": "Product", "name": "gpu",
         "aggregateRating": {"ratingValue": "4.8", "reviewCount": "900"}},
    ]
    assert puan_ayikla(sayfa(ust=ld(bloklar))) == (4.8, 900)


def test_puan_ana_urunde_yoksa_oneri_puani_alinmaz():
    bloklar = [
        {"@type": "Product", "name": "gpu"},
        {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": {
            "@type": "Product", "name": "kablo",
            "aggregateRating": {"ratingValue": "2.1", "reviewCount": "5"}}}]},
    ]
    assert puan_ayikla(sayfa(ust=ld(bloklar))) == (None, None)


def test_puan_ayri_product_blogunda_ise_geri_dusulur():
    """Fiyat bir Product bloğunda, aggregateRating aynı ürünün ayrı ikinci
    Product bloğunda: ana ürün düğümünde puan yoksa ItemList DIŞINDAKİ öbür
    düğümlere dönülür (main'de (4.6, 120) okunuyordu)."""
    bloklar = [
        {"@type": "Product", "name": "X", "offers": {"price": "100"}},
        {"@type": "Product", "name": "X",
         "aggregateRating": {"ratingValue": 4.6, "reviewCount": 120}},
    ]
    assert puan_ayikla(sayfa(ust=ld(bloklar[0]) + ld(bloklar[1]))) == (4.6, 120)


def test_puan_ana_urun_puani_geri_dusmeden_once_gelir():
    bloklar = [
        {"@type": "Product", "name": "X", "offers": {"price": "100"},
         "aggregateRating": {"ratingValue": 4.0, "reviewCount": 10}},
        {"@type": "Product", "name": "Y",
         "aggregateRating": {"ratingValue": 2.0, "reviewCount": 5}},
    ]
    assert puan_ayikla(sayfa(ust=ld(bloklar[0]) + ld(bloklar[1]))) == (4.0, 10)


def test_puan_geri_dusmede_oneri_listesi_hala_atlanir():
    bloklar = [
        {"@type": "Product", "name": "X", "offers": {"price": "100"}},
        {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": {
            "@type": "Product", "name": "kablo",
            "aggregateRating": {"ratingValue": "2.1", "reviewCount": "5"}}}]},
    ]
    assert puan_ayikla(sayfa(ust=ld(bloklar[0]) + ld(bloklar[1]))) == (
        None, None)


def _agg(**kw) -> str:
    return sayfa(ust=ld({"@type": "Product", "aggregateRating": kw}))


def test_yorum_sayisi_ondalikli_dize_on_kat_olmaz():
    assert puan_ayikla(_agg(ratingValue=4.5, reviewCount="1234.0")) == (4.5, 1234)
    assert puan_ayikla(_agg(ratingValue=4.5, reviewCount=1234.0)) == (4.5, 1234)


def test_yorum_sayisi_binlik_ayiracli_dize_korunur():
    assert puan_ayikla(_agg(ratingValue="4.5", reviewCount="1.284")) == (4.5, 1284)
    assert puan_ayikla(_agg(ratingValue="4.5", reviewCount="1,284")) == (4.5, 1284)


@pytest.mark.parametrize("deger", ["nan", "NaN", "inf", "-inf", "Infinity"])
def test_puan_nan_ve_sonsuz_none(deger):
    puan, _ = puan_ayikla(_agg(ratingValue=deger, reviewCount=3))
    assert puan is None
    puan, _ = puan_ayikla(_agg(ratingValue=deger, bestRating="10"))
    assert puan is None


@pytest.mark.parametrize("deger", ["nan", "inf", "-inf", -5])
def test_yorum_sayisi_nan_sonsuz_negatif_none(deger):
    puan, sayi = puan_ayikla(_agg(ratingValue=4.5, reviewCount=deger))
    assert puan == 4.5
    assert sayi is None


# ── 7) robots: RFC 9309 eşleştirme ──

def _kapi(metin: str, kod: int = 200):
    import keepmoney.robots as modul

    k = modul.RobotsKapisi()
    gercek = modul.requests.get

    def sahte_get(url, **kwargs):
        govde = metin.encode()
        return SimpleNamespace(
            status_code=kod, govde=govde, okunan=0, headers={},
            is_redirect=False, is_permanent_redirect=False,
            iter_content=lambda chunk_size=1: iter([govde]),
            close=lambda: None)

    modul.requests.get = sahte_get
    return k, lambda: setattr(modul.requests, "get", gercek)


@pytest.fixture
def robots(monkeypatch):
    monkeypatch.setattr(RobotsKapisi, "_oku", _GERCEK_OKU)
    geri = []

    def olustur(metin: str, kod: int = 200):
        k, geri_al = _kapi(metin, kod)
        geri.append(geri_al)
        return k

    yield olustur
    for g in geri:
        g()


def test_robots_joker_yildiz_desteklenir(robots):
    k = robots("User-agent: *\nDisallow: /*?sort=\n")
    assert k.izin_var_mi("https://a.com/x?sort=1") is False
    assert k.izin_var_mi("https://a.com/x?renk=1") is True


def test_robots_satir_sonu_dolar_desteklenir(robots):
    k = robots("User-agent: *\nDisallow: /*.pdf$\n")
    assert k.izin_var_mi("https://a.com/belge.pdf") is False
    assert k.izin_var_mi("https://a.com/belge.pdf?x=1") is True
    assert k.izin_var_mi("https://a.com/belge.pdfx") is True


def test_robots_en_uzun_eslesen_kural_kazanir(robots):
    k = robots("User-agent: *\nDisallow: /urun/\nAllow: /urun/acik\n")
    assert k.izin_var_mi("https://a.com/urun/acik") is True
    assert k.izin_var_mi("https://a.com/urun/acik/x") is True
    assert k.izin_var_mi("https://a.com/urun/gizli") is False


def test_robots_sira_onemsiz_en_uzun_kazanir(robots):
    k = robots("User-agent: *\nAllow: /urun/acik\nDisallow: /urun/\n")
    assert k.izin_var_mi("https://a.com/urun/acik") is True
    assert k.izin_var_mi("https://a.com/urun/gizli") is False


def test_robots_esit_uzunlukta_allow_kazanir(robots):
    k = robots("User-agent: *\nDisallow: /urun\nAllow: /urun\n")
    assert k.izin_var_mi("https://a.com/urun/x") is True


def test_robots_joker_ve_allow_uzunluk_karsilastirmasi(robots):
    k = robots("User-agent: *\nDisallow: /*/sepet\nAllow: /tr/sepet\n")
    assert k.izin_var_mi("https://a.com/tr/sepet") is True
    assert k.izin_var_mi("https://a.com/en/sepet") is False


def test_robots_bos_disallow_her_seye_izin_verir(robots):
    k = robots("User-agent: *\nDisallow:\n")
    assert k.izin_var_mi("https://a.com/x") is True


def test_robots_ozel_grup_genel_gruptan_once_gelir(robots):
    k = robots("User-agent: *\nDisallow: /\n\n"
               "User-agent: KeepMoneyBot\nAllow: /\n")
    assert k.izin_var_mi("https://a.com/x") is True


def test_robots_ayni_ajan_gruplari_birlestirilir(robots):
    k = robots("User-agent: KeepMoneyBot\nDisallow: /a\n\n"
               "User-agent: KeepMoneyBot\nDisallow: /b\n")
    assert k.izin_var_mi("https://a.com/a") is False
    assert k.izin_var_mi("https://a.com/b") is False
    assert k.izin_var_mi("https://a.com/c") is True


def test_robots_birden_cok_ajan_satiri_tek_grup(robots):
    k = robots("User-agent: BaskaBot\nUser-agent: KeepMoneyBot\nDisallow: /x\n")
    assert k.izin_var_mi("https://a.com/x") is False


def test_robots_yorum_ve_buyuk_kucuk_harf(robots):
    k = robots("USER-AGENT: *   # herkes\nDISALLOW: /gizli # not\n")
    assert k.izin_var_mi("https://a.com/gizli") is False


def test_robots_yuzde_kodlu_yol_ayni_sayilir(robots):
    k = robots("User-agent: *\nDisallow: /a b\n")
    assert k.izin_var_mi("https://a.com/a%20b") is False


# RFC 9309 §2.2.3: kuraldaki KODLU %24 / %2A, URL'deki harfi harfine `$` / `*`
# ile eşleşir; kural sözdizimi yalnızca kodlanmamış `*` ve sondaki `$`'dır.

def test_robots_kodlu_dolar_harfi_harfine_eslesir(robots):
    k = robots("User-agent: *\nDisallow: /x%24\n")
    assert k.izin_var_mi("https://a.com/x%24y") is False
    assert k.izin_var_mi("https://a.com/x$y") is False
    assert k.izin_var_mi("https://a.com/xy") is True


def test_robots_kodlu_yildiz_joker_degil_harfi_harfine(robots):
    k = robots("User-agent: *\nDisallow: /a%2Ab\n")
    assert k.izin_var_mi("https://a.com/a-b") is True
    assert k.izin_var_mi("https://a.com/a*b") is False
    assert k.izin_var_mi("https://a.com/a%2Ab") is False


def test_robots_kodlu_dolar_satir_sonu_capasi_degil(robots):
    k = robots("User-agent: *\nDisallow: /x%24\n")
    # '%24' sonda olsa da çapa değil: '/x$' ile BAŞLAYAN yollar eşleşir
    assert k.izin_var_mi("https://a.com/x$/devam") is False


def test_robots_kodsuz_joker_ve_dolar_calismaya_devam_eder(robots):
    k = robots("User-agent: *\nDisallow: /a*b$\n")
    assert k.izin_var_mi("https://a.com/a-xx-b") is False
    assert k.izin_var_mi("https://a.com/a-xx-b/") is True


# 429 ve 5xx: kısa önbellek

def test_robots_429_en_cok_bir_saat_onbelleklenir(robots):
    import keepmoney.robots as modul

    k = robots("", kod=429)
    assert k.izin_var_mi("https://a.com/x") is True
    assert k._onbellek["https://a.com"][2] <= 3600
    assert k._onbellek["https://a.com"][2] < modul.ONBELLEK_OMRU_SN


@pytest.mark.parametrize("kod", [500, 502, 503])
def test_robots_5xx_en_cok_bir_saat_onbelleklenir(robots, kod):
    k = robots("", kod=kod)
    assert k.izin_var_mi("https://a.com/x") is True
    assert k._onbellek["https://a.com"][2] <= 3600


def test_robots_404_uzun_onbelleklenir(robots):
    """4xx (429 hariç) 'beyan yok': günlük önbellek korunur."""
    import keepmoney.robots as modul

    k = robots("", kod=404)
    k.izin_var_mi("https://a.com/x")
    assert k._onbellek["https://a.com"][2] == modul.ONBELLEK_OMRU_SN


# ── 8) aglar: site-local IPv6 ──

@pytest.mark.parametrize("adres", [
    "http://[fec0::1]/", "http://[feff::1]/", "http://[fec0:0:0:1::5]/x"])
def test_site_local_ipv6_engellenir(adres):
    from keepmoney.aglar import url_sorunu
    assert url_sorunu(adres) is not None


def test_halka_acik_ipv6_gecer():
    from keepmoney.aglar import url_sorunu
    assert url_sorunu("http://[2606:4700:4700::1111]/") is None


# ── 9) siteler: dict olmayan YAML dosyası yükleyiciyi çökertmez ──

@pytest.mark.parametrize("icerik", ["- a\n- b\n", "sadece bir dize\n", "42\n"])
def test_siteler_dict_olmayan_yaml_atlanir(tmp_path, monkeypatch, icerik):
    from keepmoney import siteler

    # Günlükçü sahtelenir: structlog günlükçüyü İLK kullanımda önbelleğe alır;
    # bu testte gerçek günlükçüyü kullanmak, `test_siteler.py` içindeki
    # `capture_logs` testini sıraya bağımlı biçimde bozardı.
    kayitlar: list[tuple[str, dict]] = []
    sahte = SimpleNamespace(
        warning=lambda olay, **kw: kayitlar.append((olay, kw)),
        error=lambda olay, **kw: kayitlar.append((olay, kw)))
    monkeypatch.setattr(siteler, "logger", sahte)

    (tmp_path / "bozuk.yaml").write_text(icerik, encoding="utf-8")
    (tmp_path / "iyi.yaml").write_text(
        "domain: ornek.com\nfiyat_secici: .p\n", encoding="utf-8")
    monkeypatch.setattr(siteler, "SITELER_DIZINI", tmp_path)
    siteler._tum_kurallar.cache_clear()
    try:
        kurallar = siteler._tum_kurallar()
        assert list(kurallar) == ["ornek.com"]
        assert ("site_kurali_sozluk_degil", "bozuk.yaml") in [
            (olay, kw.get("dosya")) for olay, kw in kayitlar]
    finally:
        siteler._tum_kurallar.cache_clear()
