"""V3 — `betikler/f7_olc.py` ölçüm betiğinin testi.

Saf hesap kısmının ÜRETİM kuralıyla (`karar.baslik_degisti_mi`,
`baslik_izle`, `guven_izle`) aynı kararı verdiği sınanır: betik kuralın bir
kopyasını ölçseydi ölçüm boşa giderdi. Başlıklar SENTETİK; gerçek sayfa
metni depoya girmez (YOL_HARITASI S4). Ağ yok.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

from keepmoney import karar

BETIK = pathlib.Path(__file__).resolve().parents[1] / "betikler" / "f7_olc.py"


def _betigi_yukle():
    spec = importlib.util.spec_from_file_location("f7_olc", BETIK)
    modul = importlib.util.module_from_spec(spec)
    sys.modules["f7_olc"] = modul          # @dataclass modülü buradan arar
    spec.loader.exec_module(modul)          # type: ignore[union-attr]
    return modul


f7 = _betigi_yukle()

CIFTLER = [
    ("Zorlu ZX 4070 Ekran Kartı 12 GB", "ZORLU zx 4070 ekran karti 12gb"),
    ("Zorlu ZX 4070 Ekran Kartı 12 GB", "Zorlu ZX 4060 Ekran Kartı 12 GB"),
    ("Kaya K2 Kablosuz Kulaklık Siyah", "Deniz Mutfak Robotu 1200 W"),
    ("Kaya K2 Kablosuz Kulaklık Siyah", "Kaya K2 Kablosuz Kulaklık Siyah : Mağaza.test: Ses"),
    ("Kısa Ad", "Kısa Ad - Uzun Kategori Son Eki - mgz"),
    ("Masa", "Sandalye Seti"),
    ("Lamba Beyaz Masa Tipi", "Lamba Beyaz"),
    ("Ürün 128 GB Mavi", "Ürün 256 GB Mavi"),
    (None, "Bir şey"),
]


@pytest.mark.parametrize(("a", "b"), CIFTLER)
def test_olc_bugunku_esikte_uretim_kuraliyla_ayni(a, b):
    o = f7.olc(a, b)
    assert f7.degisti_mi(o, karar.BASLIK_ORTAK_ESIK) == karar.baslik_degisti_mi(a, b)


def test_ust_kume_basligi_hicbir_esikte_yanmaz():
    # Ölçümün bulduğu kaçırma: renk/model eki eklenen varyant, örtüşme
    # katsayısında 1,0 verir. Eşik bunu çözmez.
    o = f7.olc("Kaya K2 Kulaklık Siyah Oyuncu", "Kaya K2 Kulaklık Siyah Kırmızı Oyuncu")
    assert o.oran == 1.0 and not o.rakam_catismasi
    assert not any(f7.degisti_mi(o, e) for e in f7.ESIKLER)


def test_az_belirtecte_jaccard_son_eki_cezalandirir():
    # İki belirteçli başlıkta örtüşme katsayısı değil Jaccard kullanılır;
    # temizlenmemiş son ek oranı düşürür.
    o = f7.olc("Kısa Ad", "Kısa Ad - Uzun Kategori Son Eki - mgz")
    assert o.oran is not None and o.oran < 0.5


def _sayfa(dosya, host, zaman, urun, baslik, durum="fiyat", guven="meta", **kw):
    return f7.Sayfa(dosya=dosya, host=host, zaman=zaman, durum=durum,
                    guven=guven, urun=urun, baslik=baslik, **kw)


def test_ciftleri_kur_siniflari():
    sayfalar = [
        _sayfa("a1", "m.test", 1, "A", "Kaya K2 Kulaklık Siyah",
               kaynaklar={"og": "Kaya K2 Kulaklık"}, ham_baslik="Kaya K2 Kulaklık Siyah | M"),
        _sayfa("a2", "m.test", 2, "A", "Kaya K2 Kulaklık Siyah"),
        _sayfa("b1", "m.test", 1, "B", "Deniz Mutfak Robotu 1200 W"),
        _sayfa("c1", "n.test", 1, "C", "Toprak Saksı Büyük Boy"),
        _sayfa("h1", "m.test", 3, None, None, durum="engelli", guven="yok",
               ham_baslik="Güvenlik Kontrolü"),
    ]
    ciftler = f7.ciftleri_kur(sayfalar)
    sayac = {}
    for c in ciftler:
        sayac[(c.sinif, c.alt)] = sayac.get((c.sinif, c.alt), 0) + 1
    assert sayac == {
        ("ayni", "zaman"): 1,
        ("ayni", "kaynak"): 1,
        ("ayni", "ham"): 1,
        ("farkli", "ayni-host"): 1,       # A~B
        ("farkli", "capraz-host"): 2,     # A~C, B~C
        ("hata", "ayni-host"): 2,         # engel~A, engel~B
        ("hata", "capraz-host"): 1,       # engel~C
    }
    tablo = f7.esik_tablosu(ciftler)
    assert tablo[("ayni", "zaman")][0.5] == 0
    assert tablo[("farkli", "ayni-host")][0.5] == 1
    assert tablo[("hata", "ayni-host")][0.5] == 2


def test_besleme_worker_kurali():
    assert _sayfa("x", "h", 0, "A", "t").besler
    assert _sayfa("x", "h", 0, "A", "t", durum="stok_yok").besler
    assert not _sayfa("x", "h", 0, "A", "t", durum="fiyat-yok").besler
    assert not _sayfa("x", "h", 0, None, None, durum="engelli").besler


DIZILER = [
    ["Kaya K2 Kulaklık Siyah", "Deniz Mutfak Robotu", "Deniz Mutfak Robotu",
     "Kaya K2 Kulaklık Siyah", "Deniz Mutfak Robotu", None, "Deniz Mutfak Robotu"],
    ["Kaya K2 Kulaklık Siyah", "Deniz Mutfak Robotu", "Kaya K2 Kulaklık Siyah"],
    [None, "Kaya K2 Kulaklık Siyah", "Kaya K2 Kulaklık"],
]


@pytest.mark.parametrize("dizi", DIZILER)
def test_baslik_serisi_uretim_durum_makinesiyle_ayni(dizi):
    beklenen, referans, seri = 0, None, 0
    for b in dizi:
        referans, seri = karar.baslik_izle(referans, b, seri)
        beklenen += karar.urun_degismis_olabilir(seri)
    assert f7.baslik_seri_isaretleri(dizi, karar.BASLIK_DEGISIM_ESIGI) == beklenen


def test_baslik_serisi_tek_okumalik_sapma_iki_okuma_esiginde_yanmaz():
    dizi = ["Kaya K2 Kulaklık Siyah", "Deniz Mutfak Robotu", "Kaya K2 Kulaklık Siyah"]
    assert f7.baslik_seri_isaretleri(dizi, 1) == 1
    assert f7.baslik_seri_isaretleri(dizi, 2) == 0


GUVEN_DIZILERI = [
    ["json-ld", "secici", "secici", "regex", "json-ld"],
    ["meta", "meta", "yok", "regex", "regex", "regex"],
    ["regex", "json-ld", "json-ld", "secici", "secici"],
    ["yok", "yok"],
]


@pytest.mark.parametrize("dizi", GUVEN_DIZILERI)
def test_guven_serisi_uretim_kuraliyla_ayni(dizi):
    beklenen, referans, seri, onceki = 0, None, 0, None
    for g in dizi:
        referans, seri = karar.guven_izle(referans, onceki, g, seri)
        onceki = g
        beklenen += karar.guven_dustu_mu(referans, g, seri)
    assert f7.guven_seri_isaretleri(dizi, karar.GUVEN_DUSUS_ESIGI) == beklenen


_SAYFA = """<html><head><title>{t} | Ornek Magaza</title>
<link rel="canonical" href="https://ornek.test/urun/{yol}?ref=x">
<meta property="og:title" content="{t}"></head>
<body><h1>{t}</h1><span class="price">1.299,00 TL</span></body></html>"""


def test_klasor_agsiz_okunur_ve_rapor_yazilir(tmp_path, capsys):
    (tmp_path / "ornek.test-1.html").write_text(
        _SAYFA.format(t="Kaya K2 Kablosuz Kulaklık Siyah", yol="kaya-k2"), encoding="utf-8")
    (tmp_path / "ornek.test-2.html").write_text(
        _SAYFA.format(t="Kaya K2 Kablosuz Kulaklık Siyah", yol="kaya-k2"), encoding="utf-8")
    (tmp_path / "ornek.test-3.html").write_text(
        _SAYFA.format(t="Deniz Mutfak Robotu 1200 W", yol="deniz-robot"), encoding="utf-8")

    sayfalar = f7.klasoru_oku(tmp_path)
    assert {s.urun for s in sayfalar} == {"ornek.test/urun/kaya-k2",
                                          "ornek.test/urun/deniz-robot"}
    assert all("ref=" not in (s.urun or "") for s in sayfalar)
    assert all(s.durum == "fiyat" and s.besler for s in sayfalar)

    assert f7.main([str(tmp_path)]) == 0
    cikti = capsys.readouterr().out
    assert "Sayfa: 3" in cikti
    assert "2 farklı ürün" in cikti
    assert "farkli  ayni-host" in cikti


def test_klasor_yoksa_hata(tmp_path):
    with pytest.raises(FileNotFoundError):
        f7.klasoru_oku(tmp_path / "yok")
