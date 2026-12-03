"""M3 — sayfa sınıflandırması dürüst olsun.

- 5xx yanıtı gövdesi olsa bile OKUMA SAYILMAZ: ayıklayıcıya gitmez, "fiyat
  yok" diye kaydedilmez; ayrı sebep (`sunucu-hatasi`) ile mevcut "çekim
  başarısız" yolundan geçer. Engel değildir: host cezası, ENGELLI yok.
- F7 başlık takibi yalnızca fiyat ya da stok sinyali olan sayfada çalışır
  (`Cikarim.fiyat is not None` ya da `Cikarim.stok_yok`).
- 403/429 davranışı değişmez.
"""
from __future__ import annotations

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import ayikla, olcumler
from keepmoney.cekici import Cekim, HttpCekici
from keepmoney.models import DomainHealth, PriceReading, Product, Source
from keepmoney.throttle import HostThrottle
from keepmoney.worker import ARALIK_MIN_DK, Tarayici
from tests.test_worker import _gunduz  # noqa: F401 — autouse fikstürü

URL = "https://magaza.com/ssd"
HOST = "magaza.com"
A = "Samsung 990 Pro 1TB NVMe SSD"
B = "Logitech G502 Hero Kablolu Oyuncu Mouse"

# Gerçek bir 5xx sayfasına benzer gövde: başlık var, fiyat/stok sinyali yok.
HATA_GOVDESI = ("<html><head><title>Hizmet geçici olarak kullanılamıyor</title>"
                "</head><body><h1>Sunucu Bakım Çalışması Nedeniyle Hizmet "
                "Veremiyoruz</h1><p>Lütfen daha sonra "
                "tekrar deneyin.</p></body></html>")


def _sayfa(fiyat: float = 12999.0, baslik: str = A) -> str:
    ld = ('{"@type":"Product","offers":{"price":"' + f"{fiyat:.2f}"
          + '","priceCurrency":"TRY"}}')
    return ('<html><head><title>Ürün</title><script type="application/ld+json">'
            f'{ld}</script></head><body><h1>{baslik}</h1></body></html>')


def _sinyalsiz(baslik: str) -> str:
    """HTTP 200, başlığı olan ama fiyat da stok sinyali de taşımayan sayfa."""
    return (f"<html><head><title>Ürün</title></head><body><h1>{baslik}</h1>"
            "<p>Kategori sayfasına göz atın.</p></body></html>")


def _stok_yok(baslik: str) -> str:
    return ('<html><head><title>Ürün</title><script type="application/ld+json">'
            '{"@type":"Product","offers":{"availability":'
            '"https://schema.org/OutOfStock"}}</script></head>'
            f'<body><h1>{baslik}</h1></body></html>')


class _Cekici:
    """Sıradaki yanıtı döndüren sahte çekici (ağ yok)."""

    def __init__(self):
        self.yanit = Cekim()

    def cek(self, url, kural=None):
        return self.yanit


@pytest.fixture
def db_uretim(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


@pytest.fixture
def kurulum(db_uretim):
    db = db_uretim
    p = Product(ad="SSD", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    k = Source(product_id=p.id, url=URL, host=HOST)
    db.add(k)
    db.commit()
    c = _Cekici()
    t = Tarayici(db, c, HostThrottle(min_gap=0))
    return db, p, k, c, t


def _tur(db, t, c, p, k, yanit: Cekim):
    c.yanit = yanit
    t.urun_tara(p)
    db.commit()
    db.refresh(k)
    db.refresh(p)


def _sayac(sonuc: str) -> float:
    return olcumler.kaynak_okuma.labels(domain=HOST, sonuc=sonuc)._value.get()


@pytest.fixture
def cikar_casusu(monkeypatch):
    cagrilar = []
    gercek = ayikla.cikar

    def casus(*a, **kw):
        cagrilar.append(a)
        return gercek(*a, **kw)

    monkeypatch.setattr(ayikla, "cikar", casus)
    return cagrilar


# ─────────────────────────── (a) 5xx okuma sayılmaz ───────────────────────────

@pytest.mark.parametrize("kod", [500, 502, 503])
def test_5xx_govdesi_fiyat_yok_sayilmaz_ayiklayici_cagrilmaz(
        kurulum, cikar_casusu, kod):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html=_sayfa(), http_kodu=200, yontem="requests"))
    assert k.durum == "OK" and k.hata_serisi == 0
    cikar_casusu.clear()
    okuma_sayisi = db.query(PriceReading).count()
    reddedildi_once = _sayac("reddedildi")
    sunucu_once = _sayac("sunucu-hatasi")

    c.yanit = Cekim(html=HATA_GOVDESI, http_kodu=kod, yontem="requests")
    okuma = t.kaynak_oku(k)
    db.commit()
    db.refresh(k)

    assert cikar_casusu == []                         # ayıklayıcıya gitmedi
    assert okuma.fiyat is None
    assert okuma.ekstra.get("reddedildi") is None     # "fiyat-yok" değil
    assert okuma.ekstra.get("sebep") == "sunucu-hatasi"
    assert okuma.engelli is False and okuma.olu is False
    # "Çekim başarısız" yolu: HATA, seri artar, sayfa okunmadı.
    assert k.durum == "HATA" and k.hata_serisi == 1
    assert k.son_fiyat == 12999.0
    assert db.query(PriceReading).count() == okuma_sayisi
    sag = db.query(DomainHealth).filter(DomainHealth.domain == HOST).one()
    assert sag.son_durum == "SUNUCU-HATASI"
    assert _sayac("sunucu-hatasi") == sunucu_once + 1
    assert _sayac("reddedildi") == reddedildi_once
    # Engel DEĞİL: host cezası yok.
    assert t.throttle.ceza_durumu(HOST) == 0


def test_5xx_turunda_urun_kontrol_edilmis_sayilmaz_kisa_aralik(kurulum):
    db, p, k, c, t = kurulum
    p.ad_gecici = True
    db.commit()
    _tur(db, t, c, p, k, Cekim(html=HATA_GOVDESI, http_kodu=503))
    assert p.son_kontrol is None
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK
    # Hata sayfasının başlığı ürün adı yapılmaz.
    assert p.ad == "SSD" and p.ad_gecici is True


def test_5xx_govdesiz_de_sunucu_hatasi(kurulum, cikar_casusu):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html=None, http_kodu=502, hata="boş"))
    assert cikar_casusu == []
    assert k.durum == "HATA" and k.hata_serisi == 1
    sag = db.query(DomainHealth).filter(DomainHealth.domain == HOST).one()
    assert sag.son_durum == "SUNUCU-HATASI"


def test_ag_hatasi_eskisi_gibi_hata(kurulum):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(hata="ConnectionError: koptu"))
    assert k.durum == "HATA" and k.hata_serisi == 1
    sag = db.query(DomainHealth).filter(DomainHealth.domain == HOST).one()
    assert sag.son_durum == "HATA"


def test_5xx_bot_duvari_engel_yolundan_gecer(kurulum):
    """Bot duvarı 503 ile gelebilir (Cloudflare meydan okuması): gövdesi
    engelse eskisi gibi ENGELLI + host cezası — sunucu hatası sayılmaz."""
    db, p, k, c, t = kurulum
    duvar = ("<html><head><title>Just a moment...</title></head>"
             "<body>Checking your browser before accessing</body></html>")
    assert ayikla.engel_mi(duvar)
    _tur(db, t, c, p, k, Cekim(html=duvar, http_kodu=503))
    assert k.durum == "ENGELLI"
    assert t.throttle.ceza_durumu(HOST) > 0


# ─────────────────────────── (b) 5xx başlık serisini beslemez ─────────────────

@pytest.mark.parametrize("kod", [500, 502, 503])
def test_5xx_baslik_farkli_seriyi_artirmaz(kurulum, kod):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html=_sayfa(baslik=A), http_kodu=200))
    once = (k.son_baslik, k.baslik_referans, k.baslik_farkli_seri)
    assert once == (A, A, 0)
    for _ in range(3):
        _tur(db, t, c, p, k, Cekim(html=HATA_GOVDESI, http_kodu=kod))
        assert (k.son_baslik, k.baslik_referans, k.baslik_farkli_seri) == once


# ─────────────────────────── (c) başlık takibi yalnızca sinyalli sayfada ──────

def test_sinyalsiz_200_sayfada_baslik_takibi_calismaz(kurulum):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html=_sayfa(baslik=A), http_kodu=200))
    for _ in range(3):
        _tur(db, t, c, p, k, Cekim(html=_sinyalsiz(B), http_kodu=200))
        assert k.durum == "HATA"                     # fiyat-yok yolu değişmedi
        assert (k.son_baslik, k.baslik_referans, k.baslik_farkli_seri) == (A, A, 0)


def test_sinyalsiz_sayfa_ilk_referansi_kurmaz(kurulum):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html=_sinyalsiz(B), http_kodu=200))
    assert (k.son_baslik, k.baslik_referans, k.baslik_farkli_seri) == (None, None, 0)


def test_fiyatli_sayfada_baslik_takibi_eskisi_gibi(kurulum):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html=_sayfa(baslik=A), http_kodu=200))
    _tur(db, t, c, p, k, Cekim(html=_sayfa(baslik=B), http_kodu=200))
    assert (k.son_baslik, k.baslik_referans, k.baslik_farkli_seri) == (B, A, 1)
    _tur(db, t, c, p, k, Cekim(html=_sayfa(baslik=B), http_kodu=200))
    assert k.baslik_farkli_seri == 2


def test_stok_yok_sayfasinda_baslik_takibi_eskisi_gibi(kurulum):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html=_sayfa(baslik=A), http_kodu=200))
    _tur(db, t, c, p, k, Cekim(html=_stok_yok(B), http_kodu=200))
    assert k.durum == "STOKTA_YOK"
    assert (k.son_baslik, k.baslik_referans, k.baslik_farkli_seri) == (B, A, 1)


# ─────────────────────────── (d) 403/429 değişmedi ────────────────────────────

@pytest.mark.parametrize("kod", [403, 429])
def test_403_429_engel_yolu_degismedi(kurulum, cikar_casusu, kod):
    db, p, k, c, t = kurulum
    _tur(db, t, c, p, k, Cekim(html="engellendi", http_kodu=kod))
    assert cikar_casusu == []
    assert k.durum == "ENGELLI" and k.hata_serisi == 1
    assert t.throttle.ceza_durumu(HOST) > 0
    sag = db.query(DomainHealth).filter(DomainHealth.domain == HOST).one()
    assert sag.son_durum == "ENGELLI"


@pytest.mark.parametrize("kod", [403, 429])
def test_cekim_403_429_ozellikleri_degismedi(kod):
    c = Cekim(html="x", http_kodu=kod)
    assert c.engellendi is True and c.basarili is False
    assert c.sunucu_hatasi is False


@pytest.mark.parametrize("kod", [500, 502, 503, 599])
def test_cekim_5xx_sunucu_hatasi_engel_degil(kod):
    c = Cekim(html="x", http_kodu=kod)
    assert c.sunucu_hatasi is True and c.engellendi is False


@pytest.mark.parametrize("kod", [None, 200, 404, 499, 600])
def test_cekim_5xx_disi_sunucu_hatasi_degil(kod):
    assert Cekim(html="x", http_kodu=kod).sunucu_hatasi is False


def test_zincir_5xx_davranisi_degismedi(monkeypatch):
    """M2'ye kadar zincir 5xx'te bugünkü gibi davranır: gövdeli ve engel
    olmayan 5xx ilk katmanda kabul edilir, üst katmana tırmanılmaz."""
    h = HttpCekici()
    cagrilar = []
    monkeypatch.setattr(h, "_requests", lambda url: (
        cagrilar.append("requests"),
        Cekim(html=HATA_GOVDESI, http_kodu=503, yontem="requests"))[1])
    monkeypatch.setattr(h, "_cloudscraper_cek", lambda url: (
        cagrilar.append("cloudscraper"), Cekim(yontem="cloudscraper"))[1])
    monkeypatch.setattr(h, "_playwright", lambda url, kural: (
        cagrilar.append("playwright"), Cekim(yontem="playwright"))[1])
    sonuc = h.cek(URL, {})
    assert cagrilar == ["requests"]
    assert sonuc.http_kodu == 503 and sonuc.sunucu_hatasi
