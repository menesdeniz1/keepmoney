"""`betikler/kaynak_dene.py` tanı aracının testi.

NEDEN TEST EDİLİYOR: Bu betik canlıya alma kararının dayanağı. "Seçiciler
çalışıyor mu" sorusunu bu araç cevaplayacak; aracın kendisi yanlışsa yanlış
bir güvenle canlıya çıkılır — en pahalı hata türü. Ayrıca betikler genelde
test edilmediği için sessizce çürür: kod tabanında bir fonksiyon adı
değişince `python betikler/...` ancak biri elle çalıştırdığında patlar.

Gerçek HTTP sunucusuna, gerçek çekme zinciriyle koşuyor (requests yolu —
tarayıcı gerekmez). Dış ağa çıkılmaz.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from typing import ClassVar

import pytest

from keepmoney import aglar

BETIK = pathlib.Path(__file__).resolve().parents[1] / "betikler" / "kaynak_dene.py"


def _betigi_yukle():
    """Betik paket içinde değil; dosya yolundan modül olarak yüklenir."""
    spec = importlib.util.spec_from_file_location("kaynak_dene", BETIK)
    modul = importlib.util.module_from_spec(spec)
    # `sys.modules`e ÖNCE eklenir: `@dataclass` sınıfın modülünü buradan
    # arıyor ve bulamazsa çözümleme sırasında patlıyor.
    sys.modules["kaynak_dene"] = modul
    spec.loader.exec_module(modul)                       # type: ignore[union-attr]
    return modul


kd = _betigi_yukle()


FIYATLI = """<!doctype html>
<html><head><title>Ekran Kartı RTX 5080</title>
<script type="application/ld+json">
{"@type":"Product","name":"Ekran Kartı RTX 5080",
 "offers":{"price":"48999.90","priceCurrency":"TRY"}}
</script></head><body><div>48.999,90 TL</div></body></html>"""

# Fiyat YOK — ne JSON-LD ne de tanınabilir bir tutar. Aracın "okunamadı"
# demesi gereken durum.
FIYATSIZ = """<!doctype html>
<html><head><title>Kampanya</title></head>
<body><p>Bu sayfada ürün yok.</p></body></html>"""


class _Islemci(BaseHTTPRequestHandler):
    sayfalar: ClassVar[dict[str, str]] = {}

    def do_GET(self):
        govde = self.sayfalar.get(self.path)
        if govde is None:
            self.send_response(404)
            self.end_headers()
            return
        ham = govde.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(ham)))
        self.end_headers()
        self.wfile.write(ham)

    def log_message(self, *a):
        pass


@pytest.fixture
def sunucu():
    _Islemci.sayfalar = {"/urun": FIYATLI, "/bos": FIYATSIZ}
    s = HTTPServer(("127.0.0.1", 0), _Islemci)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.01},
                     daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


@pytest.fixture
def yerel_ag_serbest(monkeypatch):
    """Yalnızca loopback'i 'halka açık' say — SSRF koruması kaldırılmıyor."""
    gercek = aglar._ip_halka_acik_mi
    monkeypatch.setattr(
        aglar, "_ip_halka_acik_mi",
        lambda ip: True if str(ip) == "127.0.0.1" else gercek(ip))


@pytest.fixture
def arac(monkeypatch):
    """Betiğin çalıştırıcıları — throttle beklemesi testte sıfırlanır."""
    monkeypatch.setattr(kd.HostThrottle, "bekle", lambda self, host: 0.0)
    cekici = kd.HttpCekici(zaman_asimi=10)
    yield cekici, kd.RobotsKapisi(), kd.HostThrottle()
    cekici.kapat()


# ── Tek URL denemesi ────────────────────────────────────────────
def test_fiyat_okunan_sayfa_basarili(sunucu, yerel_ag_serbest, arac):
    sonuc, html = kd._dene(*arac, f"{sunucu}/urun")
    assert sonuc.basarili
    assert sonuc.fiyat == 48999.90
    assert sonuc.guven == "json-ld"
    assert sonuc.baslik == "Ekran Kartı RTX 5080"
    assert sonuc.sorun is None
    assert html is not None


def test_fiyat_okunamayan_sayfa_sebep_veriyor(sunucu, yerel_ag_serbest, arac):
    sonuc, html = kd._dene(*arac, f"{sunucu}/bos")
    assert not sonuc.basarili
    # Sebep, düzeltmenin NEREDE yapılacağını söylemeli — "hata" demek yetmez.
    assert "fiyat okunamadı" in sonuc.sorun
    assert html is not None            # seçici yazmak için sayfa lazım


def test_olu_sayfa_basarisiz(sunucu, yerel_ag_serbest, arac):
    sonuc, _ = kd._dene(*arac, f"{sunucu}/yok-boyle-bir-sey")
    assert not sonuc.basarili


def test_robots_yasagi_ag_istegi_yapmadan_durdurur(sunucu, arac, monkeypatch):
    cekici, robots, throttle = arac
    monkeypatch.setattr(robots, "izin_var_mi", lambda url: False)
    monkeypatch.setattr(
        cekici, "cek",
        lambda *a, **k: pytest.fail("robots yasakken çekim YAPILMAMALI"))
    sonuc, html = kd._dene(cekici, robots, throttle, f"{sunucu}/urun")
    assert not sonuc.basarili
    assert "robots" in sonuc.sorun
    assert html is None


def test_ssrf_korumasi_yamasiz_calisiyor(sunucu, arac):
    """Yerel ağ yaması OLMADAN: koruma devrede, çekim reddedilir."""
    sonuc, _ = kd._dene(*arac, f"{sunucu}/urun")
    assert not sonuc.basarili


# ── Link listesi ────────────────────────────────────────────────
def test_linkler_tekillestirilir_ve_yorumlar_atlanir(tmp_path):
    dosya = tmp_path / "linkler.txt"
    dosya.write_text(
        "# yorum satırı\n"
        "https://a.com/1\n"
        "\n"
        "  https://a.com/2  \n"
        "https://a.com/1\n", encoding="utf-8")

    args = SimpleNamespace(url=["https://a.com/1"], dosya=str(dosya))
    assert kd._linkleri_oku(args) == ["https://a.com/1", "https://a.com/2"]


def test_linkler_uretimdeki_kanonik_haline_cevrilir(tmp_path):
    """Tarayıcıdan kopyalanan ham link değil, sistemin ÇEKTİĞİ URL denenmeli.

    Aynı ürüne giden iki kampanya linki tek çekime inmeli — yoksa araç aynı
    sayfayı iki kez çeker ve raporda iki satır olarak sayar.
    """
    dosya = tmp_path / "linkler.txt"
    dosya.write_text(
        "https://www.amazon.com.tr/x/dp/B01/ref=pd_lpo/262-370?pd_rd_i=B99\n"
        "https://www.amazon.com.tr/x/dp/B01\n", encoding="utf-8")

    args = SimpleNamespace(url=[], dosya=str(dosya))
    assert kd._linkleri_oku(args) == ["https://amazon.com.tr/x/dp/B01"]


# ── Uçtan uca: main() ───────────────────────────────────────────
def _ham_linkler(args) -> list[str]:
    """Kanoniklestirmeyi atlar.

    `url_normalize` şemayı `https`e zorluyor — üretimde DOĞRU davranış ama
    testin yerel HTTP sunucusuna erişilemez hale getirir. Kanoniklestirmenin
    kendisi yukarıda ayrıca test ediliyor; buradaki testler main()'in rapor
    ve çıkış kodu davranışını ölçüyor.
    """
    return list(args.url)
def test_main_hepsi_okunursa_sifir_doner(sunucu, yerel_ag_serbest, monkeypatch,
                                         capsys):
    monkeypatch.setattr(kd.HostThrottle, "bekle", lambda self, host: 0.0)
    monkeypatch.setattr(kd, "_linkleri_oku", _ham_linkler)
    monkeypatch.setattr("sys.argv", ["kaynak_dene.py", f"{sunucu}/urun"])
    assert kd.main() == 0
    cikti = capsys.readouterr().out
    assert "OKUMA ORANI: 1/1" in cikti
    assert "%100" in cikti


def test_main_okunamayan_varsa_bir_doner(sunucu, yerel_ag_serbest, monkeypatch,
                                         capsys):
    """Çıkış kodu ANLAMLI olmalı: CI'da eşik olarak kullanılabilsin."""
    monkeypatch.setattr(kd.HostThrottle, "bekle", lambda self, host: 0.0)
    monkeypatch.setattr(kd, "_linkleri_oku", _ham_linkler)
    monkeypatch.setattr(
        "sys.argv", ["kaynak_dene.py", f"{sunucu}/urun", f"{sunucu}/bos"])
    assert kd.main() == 1
    cikti = capsys.readouterr().out
    assert "OKUMA ORANI: 1/2" in cikti
    assert "DÜZELTİLECEK (gerçek iş):" in cikti
    assert f"{sunucu}/bos" in cikti


def test_main_html_kaydeder(sunucu, yerel_ag_serbest, monkeypatch, tmp_path):
    dizin = tmp_path / "hatalar"
    monkeypatch.setattr(kd.HostThrottle, "bekle", lambda self, host: 0.0)
    monkeypatch.setattr(kd, "_linkleri_oku", _ham_linkler)
    monkeypatch.setattr("sys.argv", [
        "kaynak_dene.py", f"{sunucu}/bos", "--html-kaydet", str(dizin)])
    assert kd.main() == 1
    kaydedilen = list(dizin.glob("*.html"))
    assert len(kaydedilen) == 1
    assert "Bu sayfada ürün yok" in kaydedilen[0].read_text(encoding="utf-8")


def test_main_basarili_sayfanin_htmlini_kaydetmez(sunucu, yerel_ag_serbest,
                                                  monkeypatch, tmp_path):
    """Yalnızca SORUNLU sayfa kaydedilir — çalışan siteler disk doldurmasın."""
    dizin = tmp_path / "hatalar"
    monkeypatch.setattr(kd.HostThrottle, "bekle", lambda self, host: 0.0)
    monkeypatch.setattr(kd, "_linkleri_oku", _ham_linkler)
    monkeypatch.setattr("sys.argv", [
        "kaynak_dene.py", f"{sunucu}/urun", "--html-kaydet", str(dizin)])
    assert kd.main() == 0
    assert list(dizin.glob("*.html")) == []


def test_rapor_site_basina_dokum_veriyor(sunucu, yerel_ag_serbest, monkeypatch,
                                         capsys):
    """Genel oran tek başına yetmez: hangi site kırık, görünmeli."""
    monkeypatch.setattr(kd.HostThrottle, "bekle", lambda self, host: 0.0)
    monkeypatch.setattr(kd, "_linkleri_oku", _ham_linkler)
    monkeypatch.setattr(
        "sys.argv", ["kaynak_dene.py", f"{sunucu}/urun", f"{sunucu}/bos"])
    kd.main()
    cikti = capsys.readouterr().out
    assert "Site başına:" in cikti
    assert "KISMİ" in cikti
    assert "Fiyat nereden geldi: json-ld=1" in cikti


# ── --incele: kaydedilmiş HTML'i ağa çıkmadan çözümleme ─────────
# Seçici yazarken gereken döngü budur: sayfayı bir kez kaydet, sonra ağa
# çıkmadan defalarca çözümle. Aksi halde her denemede siteye istek atılır ve
# tam da doğrulama yaparken IP yasaklanır.

AMAZON_KABUK = """<html><head><title>HyperX Cloud III S</title></head><body>
  <div id="corePriceDisplay_desktop_feature_div"></div>
  <div id="corePrice_desktop">
    <span class="a-price"><span class="a-offscreen">15.049,00\xa0TL</span></span>
  </div></body></html>"""

AMAZON_CAPTCHA = """<html><head><title>Amazon.com.tr</title></head><body>
  <form action="/errors/validateCaptcha"></form></body></html>"""


def test_incele_fiyati_bulunca_sifir_doner(tmp_path, capsys):
    dosya = tmp_path / "amazon.com.tr-1.html"
    dosya.write_text(AMAZON_KABUK, encoding="utf-8")
    assert kd.incele(dosya) == 0
    cikti = capsys.readouterr().out
    assert "15.049,00" in cikti
    assert "secici" in cikti


def test_incele_hangi_secicinin_tuttugunu_gosterir(tmp_path, capsys):
    """Asıl değeri bu: 'tutmadı' demek yetmez, HANGİSİ tutmadı belli olmalı."""
    dosya = tmp_path / "amazon.com.tr-1.html"
    dosya.write_text(AMAZON_KABUK, encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    assert "corePriceDisplay_desktop_feature_div span.a-price .a-offscreen  → 0" in cikti
    assert "+ #corePrice_desktop" in cikti


def test_incele_captcha_sayfasini_ayirt_eder(tmp_path, capsys):
    """Yanlış teşhis pahalıdır: engelli sayfada seçici aranmaz."""
    dosya = tmp_path / "amazon.com.tr-2.html"
    dosya.write_text(AMAZON_CAPTCHA, encoding="utf-8")
    assert kd.incele(dosya) == 1
    cikti = capsys.readouterr().out
    assert "BOT KORUMASI" in cikti
    assert "Güven zinciri" not in cikti      # boşuna seçici denemesin


def test_incele_site_dosya_adindan_bulunur(tmp_path, capsys):
    """Kaydedilen ad `<domain>-<hash>.html`; kural ondan çözülmeli."""
    dosya = tmp_path / "amazon.com.tr-94749959.html"
    dosya.write_text(AMAZON_KABUK, encoding="utf-8")
    kd.incele(dosya)
    assert "Site  : amazon.com.tr" in capsys.readouterr().out


def test_incele_fiyat_tasiyan_elemanlari_listeler(tmp_path, capsys):
    """Seçici tutmadığında bir sonraki adımı SÖYLEMELİ: fiyat nerede duruyor."""
    dosya = tmp_path / "bilinmeyen.com-1.html"
    dosya.write_text(
        '<html><head><title>X</title></head><body>'
        '<div id="urun-kutusu"><span class="price-now">2.499,00 TL</span></div>'
        '</body></html>', encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    assert "2,499.00" in cikti
    assert "urun-kutusu" in cikti


def test_incele_aga_cikmaz(tmp_path, monkeypatch):
    """Çözümleme tamamen çevrimdışı olmalı."""
    monkeypatch.setattr(
        kd.HttpCekici, "cek",
        lambda *a, **k: pytest.fail("--incele ağa ÇIKMAMALI"))
    dosya = tmp_path / "amazon.com.tr-1.html"
    dosya.write_text(AMAZON_KABUK, encoding="utf-8")
    kd.incele(dosya)


# ── Sponsorlu kutu uyarısı ──────────────────────────────────────
# Gerçek bir Amazon sayfasında ana fiyat JS ile geliyordu ve HTML'deki TEK
# fiyatlar `sp_detail_<ASIN>` reklam kutularındaydı. O listeye bakıp seçici
# yazmak, 15.049 TL'lik bir reklamı bu ürünün fiyatı sanmak demekti — ve hata
# SESSİZ olurdu: fiyat okunur, grafik çizilir, "dibe vurdu" uyarısı gider.

AMAZON_SADECE_SPONSORLU = """<html><head><title>HyperX Cloud III S</title></head>
<body><div id="sp_detail">
  <div id="sp_detail_B09ZLRD7Z9"><span class="a-price-whole">15.049,00 TL</span></div>
  <div id="sp_detail_B08TTZVNNH"><span class="a-price-whole">1.099,00 TL</span></div>
</div></body></html>"""


def test_incele_sponsorlu_kutuyu_isaretler(tmp_path, capsys):
    dosya = tmp_path / "amazon.com.tr-3.html"
    dosya.write_text(AMAZON_SADECE_SPONSORLU, encoding="utf-8")
    assert kd.incele(dosya) == 1
    cikti = capsys.readouterr().out
    assert cikti.count("BAŞKA ÜRÜN") == 2
    assert "TÜM fiyatlar sponsorlu" in cikti


def test_incele_gercek_fiyati_yabanci_saymaz(tmp_path, capsys):
    """Yanlış pozitif olmamalı: ana fiyat kutusu uyarı almamalı."""
    dosya = tmp_path / "amazon.com.tr-4.html"
    dosya.write_text(AMAZON_KABUK, encoding="utf-8")
    kd.incele(dosya)
    assert "BAŞKA ÜRÜN" not in capsys.readouterr().out


@pytest.mark.parametrize(("kimlik", "atalar", "beklenen"), [
    ("a-price-whole", ["sp_detail_B09Z", "sp_detail"], True),
    ("price", ["sponsored-products"], True),
    ("fiyat", ["benzer-urunler"], True),
    ("a-offscreen", ["corePrice_desktop"], False),
    ("price-current", ["urun-detay"], False),
])
def test_yabanci_kutu_tespiti(kimlik, atalar, beklenen):
    assert kd._baska_urun_mu(kimlik, atalar) is beklenen


# ── Toplayıcıda pazar derinliği doğrulaması ─────────────────────
# Bu seçiciler çalışmazsa koruma katmanının "tek satıcı aykırı ucuz" ölçütü
# SESSİZCE devre dışı kalır ve geçmişi olmayan ürün savunmasız olur. Tanı
# aracı bunu göstermezse kimse fark etmez.

AKAKCE = """<html><head><title>RTX 5070 Ti fiyatları</title></head><body>
<span class="pt_v8">38.999,00 TL</span>
<ul id="PL">
  <li><img alt="UcuzSepet"><span class="pt_v8">38.999,00 TL</span></li>
  <li><img alt="Vatan"><span class="pt_v8">41.500,00 TL</span></li>
</ul></body></html>"""


def test_incele_pazar_derinligini_gosterir(tmp_path, capsys):
    dosya = tmp_path / "akakce.com-1.html"
    dosya.write_text(AKAKCE, encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    assert "Pazar derinliği" in cikti
    assert "UcuzSepet" in cikti
    assert "41.500,00" in cikti


def test_incele_kirik_satici_secicisini_uyarir(tmp_path, capsys):
    """Sessiz devre dışı kalma en kötüsü — açıkça söylenmeli."""
    dosya = tmp_path / "akakce.com-2.html"
    dosya.write_text(AKAKCE.replace('id="PL"', 'id="degisti"'), encoding="utf-8")
    kd.incele(dosya)
    assert "koruma ölçütü devre dışı" in capsys.readouterr().out


def test_incele_toplayici_olmayanda_pazar_bolumu_cikmaz(tmp_path, capsys):
    dosya = tmp_path / "amazon.com.tr-9.html"
    dosya.write_text(AMAZON_KABUK, encoding="utf-8")
    kd.incele(dosya)
    assert "Pazar derinliği" not in capsys.readouterr().out


# ── Kapsam ve stok: sessiz devre dışı kalmayı görünür kıl ───────
# `metin_alani` iki korumanın kapsamı: regex son çaresinin ve "stokta yok"
# metin aramasının. Sayfada tutmazsa ikisi de sessizce kapanır. Amazon düzeni
# A/B test ettiği için `#centerCol` bir gün kaybolabilir; o gün fiyat
# okunamayan sayfa "ayıklayıcı bozuk" gibi görünür, oysa ürün tükenmiştir.


def test_incele_metin_alanini_dogrular(tmp_path, capsys):
    dosya = tmp_path / "amazon.com.tr-10.html"
    dosya.write_text(
        AMAZON_KABUK.replace("<body>", '<body><div id="centerCol">gövde</div>'),
        encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    assert "#centerCol" in cikti and "var (" in cikti
    assert "DEVRE DIŞI" not in cikti


def test_incele_kirik_metin_alanini_uyarir(tmp_path, capsys):
    """AMAZON_KABUK'ta `#centerCol` yok — kapsam kaybı söylenmeli."""
    dosya = tmp_path / "amazon.com.tr-11.html"
    dosya.write_text(AMAZON_KABUK, encoding="utf-8")
    kd.incele(dosya)
    assert "DEVRE DIŞI" in capsys.readouterr().out


def test_incele_stok_beyanini_gosterir(tmp_path, capsys):
    """"Fiyat okunamadı" ile "ürün tükendi" aynı görünür — ayrılmalı."""
    dosya = tmp_path / "bilinmeyen.com-20.html"
    dosya.write_text(
        '<html><head><title>Ürün</title></head><body>'
        '<link itemprop="availability" href="https://schema.org/OutOfStock">'
        '</body></html>', encoding="utf-8")
    kd.incele(dosya)
    assert "STOKTA YOK" in capsys.readouterr().out


# ── Öğüt listeyle çelişmemeli ───────────────────────────────────
# Araç bir satır önce "bu kutulardan seçici YAZMA" deyip hemen ardından
# "seçici yaz" diyordu. Okuyan kişi sponsorlu kutudan seçici yazar ve sistem
# başka bir ürünün fiyatını bu ürüne kaydeder — hata sessizdir.


def test_incele_hepsi_yabanciyken_secici_yazdirmaz(tmp_path, capsys):
    dosya = tmp_path / "amazon.com.tr-12.html"
    dosya.write_text(AMAZON_SADECE_SPONSORLU, encoding="utf-8")
    assert kd.incele(dosya) == 1
    cikti = capsys.readouterr().out
    assert "`fiyat_secici` yaz" not in cikti
    assert "seçici YAZMA" in cikti


def test_incele_render_aciksa_render_onermez(tmp_path, capsys):
    """amazon.com.tr'de `render: true` zaten açık; öğüt bunu bilmeli."""
    dosya = tmp_path / "amazon.com.tr-13.html"
    dosya.write_text(AMAZON_SADECE_SPONSORLU, encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    assert "`render: true` zaten açık" in cikti
    assert "koyup tekrar" not in cikti


def test_incele_fiyatsiz_sayfada_render_onerir(tmp_path, capsys):
    """Hiç fiyat taşıyan eleman yoksa sorun seçici değil, JS'tir."""
    dosya = tmp_path / "bilinmeyen.com-21.html"
    dosya.write_text(
        '<html><head><title>Ürün</title></head><body>'
        '<div id="app"></div></body></html>', encoding="utf-8")
    assert kd.incele(dosya) == 1
    cikti = capsys.readouterr().out
    assert "render: true" in cikti
    assert "`fiyat_secici` yaz" not in cikti


def test_incele_gecerli_aday_varken_secici_yazdirir(tmp_path, capsys):
    """Karşı test: sayfada ürünün KENDİ fiyatı varsa öğüt eski öğüt olmalı."""
    dosya = tmp_path / "amazon.com.tr-14.html"
    dosya.write_text(
        '<html><head><title>Ürün</title></head><body>'
        # `priceBox`: aday listesine girer ama GENEL_SECICILER'e takılmaz,
        # yani sayfada gerçek fiyat DURUYOR ve yine de okunamıyor — öğüdün
        # "seçici yaz" demesi gereken tek durum tam olarak budur.
        '<div id="urunFiyatKutusu"><div class="priceBox">2.499,00 TL</div></div>'
        '</body></html>', encoding="utf-8")
    assert kd.incele(dosya) == 1
    cikti = capsys.readouterr().out
    assert "`fiyat_secici` yaz" in cikti


# ── Dosya adı güvenliği (Windows CI'da yakalandı) ────────────────

@pytest.mark.parametrize(("domain", "yasak"), [
    ("127.0.0.1:61749", ":"),          # port — NTFS'te alternate data stream
    ("mağaza.com", "ğ"),               # ASCII dışı
    ("a/b\\c.com", "/"),               # yol ayracı
    ('a"b<c>d|e.com', '"'),            # Windows'ta yasak karakterler
])
def test_dosya_adi_tehlikeli_karakter_tasimaz(domain, yasak):
    """Dış girdiden doğrudan dosya adı üretmek platforma bağlı olarak
    SESSİZCE bozuluyor: Windows'ta `host:port.html` içerik `host` dosyasının
    gizli bir akışına yazılıyor — hata yok, 'kaydedildi' yazıyor, dosya yok."""
    ad = kd._dosya_adi(domain, "https://x/y")
    assert yasak not in ad
    assert ad.endswith(".html")


def test_dosya_adi_ayirt_edici_kalir():
    """Temizleme aşırıya kaçıp iki farklı sitenin adını AYNI yapmamalı."""
    a = kd._dosya_adi("magaza.com", "https://magaza.com/1")
    b = kd._dosya_adi("magaza.com", "https://magaza.com/2")
    assert a != b                      # farklı URL → farklı dosya
    assert "magaza.com" in a


def test_dosya_adi_uzunlugu_sinirli():
    """Çok uzun host, dosya sistemi sınırını aşmamalı."""
    ad = kd._dosya_adi("a" * 300, "https://x/y")
    assert len(ad) < 100


# ── Çıktı kodlaması (Windows CI'da yakalandı) ────────────────────

def test_arac_cp1252_ortaminda_da_calisir():
    """Aracın çıktısının TAMAMI Türkçe. Windows'ta Python, terminale
    yazmıyorsa (boru hattı, `> rapor.txt`) yerel kod sayfasını kullanıyor ve
    "ı, ş, —" karakterleri kodlanamıyor — program `--help`te bile çöküyor.

    Ayrı süreçte koşuyor: kodlama süreç açılışında belirleniyor, aynı süreç
    içinden taklit edilemez.
    """
    import os
    import subprocess

    ortam = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    sonuc = subprocess.run(
        [sys.executable, str(BETIK), "--help"],
        capture_output=True, env=ortam, timeout=60, check=False)

    assert sonuc.returncode == 0, sonuc.stderr.decode("utf-8", "replace")
    assert b"kaynak_dene.py" in sonuc.stdout


# ── Pazar derinliği NORMAL koşuda görünür ───────────────────────
# Önce yalnızca `--incele` modunda gösteriliyordu; yani kimsenin bakmadığı
# yere konmuştu. Bu seçiciler sessizce kırılırsa koruma katmanının "tek
# satıcı aykırı ucuz" ölçütü devre dışı kalır ve geçmişi olmayan ürün
# savunmasız olur — sessiz kalmak en kötü seçenek.

def test_normal_koşuda_pazar_satiri_yazilir(capsys):
    s = kd.Sonuc(url="x", domain="akakce.com", fiyat=25999.0, guven="json-ld",
                 satici_adi="Vatan", satici_sayisi=14, ikinci_fiyat=27400.0)
    kd._satir_yaz(s)
    cikti = capsys.readouterr().out
    assert "14 satıcı" in cikti
    assert "Vatan" in cikti
    assert "27.400,00" in cikti


def test_aykiri_fiyat_satirda_uyarilir(capsys):
    kd._satir_yaz(kd.Sonuc(url="x", domain="akakce.com", fiyat=4000.0,
                           guven="json-ld", satici_sayisi=9,
                           ikinci_fiyat=52000.0))
    assert "TEK SATICI AYKIRI UCUZ" in capsys.readouterr().out


def test_toplayicida_pazar_okunamazsa_uyarilir(capsys):
    """Fiyat geldi ama satıcı listesi okunamadı: koruma ölçütü devre dışı."""
    kd._satir_yaz(kd.Sonuc(url="x", domain="akakce.com", fiyat=25999.0,
                           guven="json-ld"))
    assert "pazar derinliği OKUNAMADI" in capsys.readouterr().out


def test_toplayici_olmayanda_pazar_satiri_cikmaz(capsys):
    """Mağaza sayfasında 'pazar' kavramı yok; boş satır gürültüdür."""
    kd._satir_yaz(kd.Sonuc(url="x", domain="magaza.com", fiyat=100.0,
                           guven="secici"))
    cikti = capsys.readouterr().out
    assert "🏪" not in cikti
    assert "OKUNAMADI" not in cikti


# ── Seçicisi olan sitede regex = seçici KIRIK ───────────────────
# "Okundu" görünen ama arıza olan durum: altı seçicinin altısı da tutmamış,
# fiyat sayfadaki ilk TL kalıbından gelmiş. Gerçek bir koşuda aynı kulaklık
# için Amazon'dan 9.999,23 okunurken akakçe 6.370 diyordu. Özet "TAMAM"
# derse kimse bakmaz — sessiz başarı, sessiz hatadan beterdir.

def test_secicisi_olan_sitede_regex_uyarilir(capsys):
    kd._satir_yaz(kd.Sonuc(url="x", domain="amazon.com.tr", fiyat=9999.23,
                           guven="regex"))
    cikti = capsys.readouterr().out
    assert "seçici tutmadı" in cikti


def test_secicisiz_sitede_regex_kirik_secici_demez(capsys):
    """Kural dosyası olmayan sitede regex beklenen davranış — arıza değil."""
    kd._satir_yaz(kd.Sonuc(url="x", domain="bilinmeyen.com", fiyat=100.0,
                           guven="regex"))
    assert "seçici tutmadı" not in capsys.readouterr().out


def test_rapor_zayif_okumayi_iki_gruba_ayirir(capsys):
    """İki ayrı arıza, iki ayrı iş — tek öğüt yanlış iş gösteriyordu."""
    kd._rapor([
        kd.Sonuc(url="a", domain="amazon.com.tr", fiyat=1.0, guven="regex"),
        kd.Sonuc(url="b", domain="bilinmeyen.com", fiyat=2.0, guven="regex"),
    ])
    cikti = capsys.readouterr().out
    assert "seçicisi VAR ama tutmadı" in cikti and "amazon.com.tr" in cikti
    assert "henüz yazılmamış" in cikti and "bilinmeyen.com" in cikti


def test_rapor_site_satirinda_zayif_okuma_gorunur(capsys):
    """Hepsi okundu ama hepsi regex: 'TAMAM' tek başına yanıltıcı."""
    kd._rapor([kd.Sonuc(url="a", domain="amazon.com.tr", fiyat=1.0,
                        guven="regex")])
    assert "1 zayıf okuma" in capsys.readouterr().out


# ── Eksik bağımlılık mesajı ─────────────────────────────────────
# Gerçek kullanımda yaşandı: yeni bir PowerShell penceresinde `.venv` aktive
# edilmemişti ve ekranda yalnızca
#     ModuleNotFoundError: No module named 'yaml'
# yığın izi vardı. Mesaj kullanıcıyı YANLIŞ yöne gönderiyor — hata koddaymış
# gibi görünüyor, oysa yapılacak tek şey ortamı etkinleştirmek.

def test_bagimlilik_uyarisi_komut_verir():
    metin = kd._bagimlilik_uyarisi(ImportError("No module named 'yaml'"),
                                   windows=False, venv_var=True)
    assert "No module named 'yaml'" in metin        # gerçek hata gizlenmiyor
    assert "source .venv/bin/activate" in metin


def test_bagimlilik_uyarisi_windowsta_windows_komutu_verir():
    """`source` ve `python3` Windows'ta YOK; yanlış komut vermek işe yaramaz."""
    metin = kd._bagimlilik_uyarisi(ImportError("No module named 'yaml'"),
                                   windows=True, venv_var=True)
    assert r".venv\Scripts\python.exe" in metin
    assert "Activate.ps1" not in metin, "yürütme politikasına takılan komut önerilmemeli"
    assert "source " not in metin


@pytest.mark.parametrize("windows", [True, False])
def test_bagimlilik_uyarisi_venv_yoksa_kurulum_anlatir(windows):
    """Sanal ortam hiç yoksa "etkinleştir" demek çıkmaz sokak."""
    metin = kd._bagimlilik_uyarisi(ImportError("No module named 'yaml'"),
                                   windows=windows, venv_var=False)
    assert "pip install -r requirements.txt" in metin
    assert "venv .venv" in metin


# ── Tanı aracı bilmediği sebebi SÖYLEMEMELİ ─────────────────────
# `render` zaten açıkken fiyat okunamıyorsa sebep BİLİNMİYOR. Eskiden
# koşulsuz "`fiyat_secici` güncellenmeli" deniyordu ve gerçek bir koşuda bu
# yanlıştı: Amazon'daki bir monitörde sayfadaki tüm fiyatlar sponsorlu
# kutulardaydı, yani yazılacak bir seçici YOKTU. Araç, bilen komuta
# yönlendirmeli.

def test_render_aciksa_secici_yaz_demez(capsys):
    sonuc = kd.Sonuc(url="https://amazon.com.tr/dp/B0BSLHZKB6",
                     domain="amazon.com.tr",
                     sorun="fiyat okunamadı — sebebi için `--incele` çalıştır")
    kd._satir_yaz(sonuc)
    cikti = capsys.readouterr().out
    assert "--incele" in cikti
    assert "`fiyat_secici` güncellenmeli" not in cikti


def test_denenen_katmanlar_satirda_gorunur(capsys):
    """Satırdaki tek "requests" kelimesi, tarayıcının hiç denenmediğini
    sandırıyordu."""
    kd._satir_yaz(kd.Sonuc(
        url="x", domain="shop.nurus.com", sorun="bot koruması sayfası",
        yontem="requests",
        denenenler=("requests", "cloudscraper", "playwright")))
    cikti = capsys.readouterr().out
    assert "denenen katmanlar: requests → cloudscraper → playwright" in cikti


def test_basarili_satirda_katman_listesi_gurultu_yapmaz(capsys):
    kd._satir_yaz(kd.Sonuc(url="x", domain="magaza.com", fiyat=100.0,
                           guven="secici", yontem="playwright",
                           denenenler=("requests", "playwright")))
    assert "denenen katmanlar" not in capsys.readouterr().out


# ── Fiyat yoksa KANIT göster ────────────────────────────────────
# Gerçek bir vakada araç tam şuraya kadar gelip duruyordu: sayfa 1451 KB,
# başlık doğru, `#centerCol` VAR ama yalnızca 1134 karakter (buybox'lı normal
# bir sayfada binlerce olur), tüm fiyat adayları sponsorlu kutu. Cevap o 1134
# karakterin içindeydi — "ürün satışta değil" mi, "JS yüklenmedi" mi. Araç
# metni göstermediği için karar verilemedi.

AMAZON_TUKENMIS = """<html><head><title>MSI Monitör</title></head><body>
<div id="centerCol"><h1 id="productTitle">MSI Monitör</h1>
  <div id="availability">Bu ürün şu anda satın alınamıyor.</div></div>
<div id="anonCarousel1">
  <div id="sp_detail_B0G1MXRSZ4"><span class="a-price-whole">37.899,00 TL</span></div>
</div></body></html>"""


def test_incele_fiyat_yoksa_kapsam_metnini_basar(tmp_path, capsys):
    dosya = tmp_path / "amazon.com.tr-30.html"
    dosya.write_text(AMAZON_TUKENMIS, encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    assert "Ürün kolonunun metni" in cikti
    assert "şu anda satın alınamıyor" in cikti


def test_incele_fiyat_varken_kanit_bolumu_cikmaz(tmp_path, capsys):
    """Fiyat okunduysa bu bölüm gürültüdür."""
    dosya = tmp_path / "amazon.com.tr-31.html"
    dosya.write_text(
        AMAZON_KABUK.replace("<body>", '<body><div id="centerCol">gövde</div>'),
        encoding="utf-8")
    kd.incele(dosya)
    assert "Ürün kolonunun metni" not in capsys.readouterr().out


def test_incele_bos_kapsami_ayirt_eder(tmp_path, capsys):
    """Boş `#centerCol`, dolu ama stok metni olmayandan FARKLI bir teşhis."""
    dosya = tmp_path / "amazon.com.tr-32.html"
    dosya.write_text(
        '<html><head><title>X</title></head><body>'
        '<div id="centerCol"></div></body></html>', encoding="utf-8")
    kd.incele(dosya)
    assert "buybox hiç render edilmemiş" in capsys.readouterr().out


# ── Hüküm TÜM adaylara dayanmalı, kesik listeye değil ───────────
# Kendi tanı aracımdaki hata: döngü 8'de kesiliyor, "TÜM fiyatlar sponsorlu"
# hükmü o kesik liste üzerinden veriliyordu. Amazon'da sponsorlu karusel DOM'da
# erken geldiği için sekiz yeri de o doldurur; ürünün KENDİ fiyatı dokuzuncu
# sırada olsa görünmez ve araç yine "bu ürünün fiyatı sayfada yok" derdi.
# Eksik kanıttan kesin hüküm — düzeltmeye çalıştığım hatanın ta kendisi.

def _sponsorlu_karusel(adet: int) -> str:
    kutular = "".join(
        f'<div id="sp_detail_B0{i:08d}">'
        f'<span class="a-price-whole">{10 + i}.000,00 TL</span></div>'
        for i in range(adet))
    return f'<div id="anonCarousel1">{kutular}</div>'


def test_gercek_fiyat_dokuzuncu_sirada_olsa_da_gorunur(tmp_path, capsys):
    dosya = tmp_path / "amazon.com.tr-40.html"
    dosya.write_text(
        '<html><head><title>MSI Monitör</title></head><body>'
        + _sponsorlu_karusel(12) +
        '<div id="corePrice_desktop"><span class="a-price">25.999,00 TL</span>'
        '</div></body></html>', encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    # Gerçek fiyat listenin BAŞINDA: sponsorlu kutular onu ekrandan itemiyor.
    ilk_satir = next(s for s in cikti.splitlines() if "25,999.00" in s)
    assert "BAŞKA ÜRÜN" not in ilk_satir
    assert "TÜM fiyatlar sponsorlu" not in cikti      # hüküm de düzeldi
    # 12 sponsorlu + gerçek fiyat (kapsayıcı ve iç eleman ayrı sayılır) = 14
    assert "toplam 14 aday (2 bu ürüne ait olabilir, 12 yabancı kutuda)" in cikti


def test_hepsi_yabanciysa_hukum_tum_sayiyla_verilir(tmp_path, capsys):
    """Karşı test: gerçekten hepsi sponsorluysa uyarı DURMALI."""
    dosya = tmp_path / "amazon.com.tr-41.html"
    dosya.write_text(
        '<html><head><title>MSI Monitör</title></head><body>'
        + _sponsorlu_karusel(12) + '</body></html>', encoding="utf-8")
    kd.incele(dosya)
    cikti = capsys.readouterr().out
    assert "TÜM fiyatlar sponsorlu" in cikti
    assert "12 adayın 12'i" in cikti


# ── Okunamayan her satır BİR ARIZA DEĞİL ────────────────────────
# Rapor hepsini "Düzeltilecekler" altında topluyordu. 18 linklik gerçek bir
# denemede 5 satır çıkınca ürün beş yerinden bozukmuş gibi görünüyordu; oysa
# biri kullanıcının verdiği ÖLÜ linkti, üçü tasarım gereği toplayıcıya
# yönlendirilecek bot duvarıydı, yalnızca biri gerçekten bakılacak işti.
# Yanlış önceliklendirme pahalı: düzeltilemeyecek şeylerle uğraşılırken
# düzeltilebilecek olan sırada bekler.

def test_rapor_basarisizliklari_turune_gore_ayirir(capsys):
    kd._rapor([
        kd.Sonuc(url="https://magaza.com/a", domain="magaza.com",
                 sorun="fiyat okunamadı — sebebi için `--incele` çalıştır"),
        kd.Sonuc(url="https://hepsiburada.com/b", domain="hepsiburada.com",
                 sorun="engellendi (HTTP 403)"),
        kd.Sonuc(url="https://shop.nurus.com/c", domain="shop.nurus.com",
                 sorun="bot koruması sayfası"),
        kd.Sonuc(url="https://vatanbilgisayar.com/d", domain="vatanbilgisayar.com",
                 sorun="ürün yok / sayfa ölü"),
    ])
    cikti = capsys.readouterr().out
    assert "DÜZELTİLECEK (gerçek iş)" in cikti
    assert "BOT DUVARI" in cikti and "toplayıcıya yönlendir" in cikti
    assert "ÖLÜ LİNK" in cikti and "listeden çıkar" in cikti
    assert "Özet: 1 gerçek iş · 2 bot duvarı · 1 ölü link" in cikti


def test_gercek_is_yoksa_o_baslik_hic_cikmaz(capsys):
    """Yapılacak iş yokken "Düzeltilecekler" başlığı görmek moral bozar."""
    kd._rapor([kd.Sonuc(url="https://vatanbilgisayar.com/d",
                        domain="vatanbilgisayar.com",
                        sorun="ürün yok / sayfa ölü")])
    cikti = capsys.readouterr().out
    assert "DÜZELTİLECEK (gerçek iş)" not in cikti
    assert "Özet: 0 gerçek iş" in cikti
