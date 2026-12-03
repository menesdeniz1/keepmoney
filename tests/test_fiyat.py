"""TL parse testleri — Türk e-ticaret sitelerinden toplanmış gerçek biçimler."""
import pytest

from keepmoney.fiyat import kisa_tl, parse_tl, tl, yuzde


@pytest.mark.parametrize("girdi,beklenen", [
    ("53.599 TL", 53599.0),          # nokta = binlik
    ("53.599,50 TL", 53599.5),       # virgül = ondalık
    ("599.5 TL", 599.5),             # nokta = ondalık (3 hane değil)
    ("2.798,80 ₺", 2798.80),
    ("2,399.00 TL", 2399.00),        # EN yerelli site
    ("1.053.599", 1053599.0),
    ("1,053,599", 1053599.0),
    ("53599,50", 53599.5),
    ("53,599", 53599.0),             # virgül + 3 hane = binlik
    ("14799.0", 14799.0),
    ("  1.299,00 TL  ", 1299.0),
    ("Fiyat: 4.750 TL (KDV dahil)", 4750.0),
    (1499, 1499.0),
    (1499.9, 1499.9),
])
def test_gecerli_fiyatlar(girdi, beklenen):
    assert parse_tl(girdi) == pytest.approx(beklenen)


@pytest.mark.parametrize("girdi", [
    None, "", "   ", "TL", "fiyat yok", "—", "abc",
    0, -100, 999_999_999_999,        # makul aralık dışı
])
def test_gecersiz_fiyatlar(girdi):
    assert parse_tl(girdi) is None


# ── Metindeki fiyat olmayan sayılar fiyata yapışmamalı ──────────
# Eskiden rakam dışı her şey silinip kalanlar birleştiriliyordu:
# '%15 indirim 1.299 TL' → 151299.0 — geçmişe yazılan zehirli değer.

@pytest.mark.parametrize("girdi,beklenen", [
    ("1.299 TL (KDV %20 dahil)", 1299.0),     # yüzde fiyat değildir
    ("%15 indirim 1.299 TL", 1299.0),
    ("Sepette 1.299 TL 3 taksit", 1299.0),    # TL'ye bitişik olan seçilir
    ("1.299,90 TL", 1299.9),
    ("₺1.299,90", 1299.9),
    ("Fiyat: 1 299,90 TL", 1299.9),           # boşluklu binlik korunur
    ("20% indirimle 2.499 ₺", 2499.0),
])
def test_metindeki_diger_sayilar_fiyata_yapismaz(girdi, beklenen):
    assert parse_tl(girdi) == pytest.approx(beklenen)


@pytest.mark.parametrize("girdi", [
    # Taksit tutarı ürün fiyatı değildir (433 × 3 = 1299); hangisinin
    # kastedildiği belli değil → None.
    "3 x 433,00 TL",
    "3 × 433,00 TL",
    # İki aday da TL'ye bitişik ya da hiçbiri değil → belirsiz.
    "1.299 TL yerine 999 TL",
    "1.299 ve 999",
])
def test_belirsiz_coklu_sayi_none_doner(girdi):
    assert parse_tl(girdi) is None


# ── Kuruşu ayrı etikette duran fiyat ────────────────────────────
# `52.999<sup>,90</sup> TL` → get_text(" ") → '52.999 ,90 TL'. Kuruş aynı
# fiyatın parçasıdır; fiyatın YALNIZ kuruşu (90.0) asla dönmemeli.

@pytest.mark.parametrize("girdi,beklenen", [
    ("1.299 ,90 TL", 1299.9),
    ("1.299, 90 TL", 1299.9),
    ("1.299 , 90 TL", 1299.9),
    ("1.299, 90", 1299.9),
    ("52.999 ,90 TL", 52999.9),
    ("52.999 ,90 TL", 52999.9),     # NBSP ile
    (".99", 0.99),                            # tam kısmı olmayan
])
def test_bosluklu_kurus_ayni_fiyatin_parcasidir(girdi, beklenen):
    assert parse_tl(girdi) == pytest.approx(beklenen)


@pytest.mark.parametrize("girdi", [
    "108,25 TL x 12",                         # ters yazımlı taksit
    "108,25 TL × 12",
    "12 x ₺108,25",
])
def test_ters_yazimli_carpim_none_doner(girdi):
    assert parse_tl(girdi) is None


def test_tl_bicimleme():
    assert tl(26450.5) == "26.450,50 TL"
    assert tl(None) == "—"


def test_kisa_tl_ondaliksiz():
    assert kisa_tl(26450.5) == "26.450₺"
    assert kisa_tl(None) == "—"


def test_yuzde_yon_isareti():
    assert yuzde(-4.23) == "↓%4,2"
    assert yuzde(2.1) == "↑%2,1"


def test_kurus_alti_hane_yuvarlanir():
    """Site `149.985` verirse veritabanı 149.99 saklar; karşılaştırmalar da
    aynı değeri görmeli (yoksa değişmeyen fiyat "düştü" sayılır)."""
    assert parse_tl(149.985000001) == 149.99
    assert parse_tl("149,985001 TL") == 149.99
    assert parse_tl(0.004) is None                   # yuvarlanınca 0: fiyat değil


# ── F5: ek maliyet (kargo vb.) ──

def test_ek_maliyetle():
    from keepmoney.fiyat import ek_maliyetle

    assert ek_maliyetle(None, 500) is None                 # fiyat yok
    assert ek_maliyetle(1234.5678, None) == 1234.5678      # ek yok: yuvarlanmaz
    assert 18999.9 + 0.2 != 19000.1                        # ham toplam kayar
    assert ek_maliyetle(18999.9, 0.2) == 19000.1           # kuruşa yuvarlı


def test_ek_dahil_metni():
    from keepmoney.fiyat import ek_dahil_metni

    assert ek_dahil_metni(18499.0, None) == "18.499,00 TL"      # bugünkü metin
    assert ek_dahil_metni(None, None) == "—"
    assert ek_dahil_metni(None, 500.0) == "— (+500,00 TL ek maliyet)"
    assert ek_dahil_metni(18499.0, 500.0) == (
        "18.499,00 TL + 500,00 TL ek maliyet = 18.999,00 TL")
