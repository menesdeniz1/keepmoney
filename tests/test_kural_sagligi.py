"""F7 — kural sağlığı: okuma yöntemi zayıflaması ve "ürün değişmiş olabilir".

Kurallar `karar.py`'de (saf), gösterim kararı ve cümleler
`servisler/urun.py`'de (tek yer); web, CLI, bot ve uyarı gövdesi onu çağırır.
Yalnızca İŞARET: okuma reddedilmez, yeni uyarı türü ya da yolu yok — worker'ın
ürettiği uyarıların sayısı ve türleri aynı kalır, yalnızca fiyat uyarılarının
gövdesine tek satır sağlık notu eklenir.
"""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import ayikla, cli, karar
from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import Alert, PriceReading, Product, Source, User, Watch
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.throttle import HostThrottle
from keepmoney.worker import Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_bot import _v1_temiz
from tests.test_tek_satici import _kullanici, _urun, _uyari_kurulumu
from tests.test_worker import (  # noqa: F401 — `_gunduz` autouse fikstürü
    SahteCekici,
    _gunduz,
)

A = "Samsung 990 Pro 1TB NVMe SSD"
A_BENZER = "SAMSUNG 990 PRO 1TB NVMe SSD Siyah"
B = "Logitech G502 Hero Kablolu Oyuncu Mouse"
C = "Kingston Fury Beast 32GB DDR5 Ram"


@pytest.fixture
def db_uretim(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def sayfa(fiyat: float = 12999.0, *, baslik: str = A, yontem: str = "json-ld") -> str:
    """`yontem` ile okunacak ürün sayfası; başlık görünür `<h1>`de."""
    metin = f"{fiyat:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if yontem == "json-ld":
        govde = ""
        bas = ('<script type="application/ld+json">{"@type":"Product","offers":'
               f'{{"price":"{fiyat:.2f}","priceCurrency":"TRY"}}}}</script>')
    elif yontem == "secici":
        bas, govde = "", f'<span class="product-price">{metin} TL</span>'
    else:                                       # regex: yalnızca sayfa metni
        bas, govde = "", f"<p>{metin} TL</p>"
    return (f"<html><head><title>Ürün</title>{bas}</head>"
            f"<body><h1>{baslik}</h1>{govde}</body></html>")


# ─────────────────────────── saf kurallar: okuma yöntemi ───────────────────

def test_guven_ilk_fiyatli_okuma_referansi_kurar():
    assert karar.guven_izle(None, None, "json-ld", 0) == ("json-ld", 0)
    assert karar.guven_izle(None, None, "regex", 0) == ("regex", 0)


def test_guven_tek_turluk_dusus_isaretlenmez():
    ref, seri = karar.guven_izle("json-ld", "json-ld", "secici", 0)
    assert (ref, seri) == ("json-ld", 1)
    assert karar.guven_dustu_mu(ref, "secici", seri) is False


def test_guven_iki_ardisik_dusus_isaretlenir():
    ref, seri = karar.guven_izle("json-ld", "json-ld", "secici", 0)
    ref, seri = karar.guven_izle(ref, "secici", "regex", seri)
    assert (ref, seri) == ("json-ld", 2)
    assert karar.guven_dustu_mu(ref, "regex", seri) is True


def test_guven_seviye_donunce_seri_sifirlanir():
    assert karar.guven_izle("json-ld", "secici", "json-ld", 2) == ("json-ld", 0)
    assert karar.guven_dustu_mu("json-ld", "json-ld", 0) is False


def test_guven_tek_yukselis_referansi_degistirmez_iki_ardisik_degistirir():
    assert karar.guven_izle("secici", "secici", "json-ld", 0) == ("secici", 0)
    assert karar.guven_izle("secici", "json-ld", "json-ld", 0) == ("json-ld", 0)


@pytest.mark.parametrize("yeni", ["yok", None, "bilinmeyen"])
def test_guven_yok_ve_none_durumu_degistirmez(yeni):
    assert karar.guven_izle("json-ld", "secici", yeni, 1) == ("json-ld", 1)
    assert karar.guven_izle(None, None, yeni, 0) == (None, 0)


def test_guven_dalgalanma_isaret_uretmez():
    ref, onceki, seri = None, None, 0
    for yeni in ["json-ld", "secici"] * 3:
        ref, seri = karar.guven_izle(ref, onceki, yeni, seri)
        onceki = yeni
        assert karar.guven_dustu_mu(ref, yeni, seri) is False
    assert ref == "json-ld"


# ─────────────────────────── saf kurallar: başlık ───────────────────────────

@pytest.mark.parametrize(("ref", "yeni"), [
    ("SAMSUNG 990 PRO 1TB İÇ SSD", "Samsung 990 Pro 1TB iç ssd"),
    ("Logitech MX Master 3S Kablosuz Mouse", "Kablosuz Mouse Logitech MX Master 3S"),
    ("Logitech MX Master 3S Kablosuz Mouse",
     ("Logitech MX Master 3S Kablosuz Mouse + Kampanyalı Ücretsiz Kargo "
      "(Stokta Son 3 Ürün) %20 İndirimli")),
    ("Logitech MX Master 3S Kablosuz Mouse",
     "Logitech MX Master 3S Kablosuz Mouse - 12.999,00 TL"),
    ("Philips Airfryer XXL HD9650 (34 yorum)", "Philips Airfryer XXL HD9650 (35 yorum)"),
    ("Dyson V15 Detect Süpürge 23 satıcı", "Dyson V15 Detect Süpürge 25 satıcı"),
    ("Asus TUF Gaming F15 Laptop Fiyatları ve Özellikleri",
     "Asus TUF Gaming F15 Laptop Fiyatları, Özellikleri ve Yorumları"),
    ("Apple AirPods Pro 2. Nesil MagSafe USB-C Şarj Kutulu", "Apple AirPods Pro 2. Nesil"),
    ("Asus RTX4070 Dual 16GB", "Asus RTX 4070 Dual 16 GB"),
    ("Ücretsiz Kargo %20 İndirim", "Samsung Galaxy S24 Ultra"),      # yalnız gürültü
    ("Monitör", "Logitech G502 Hero Mouse"),                         # tek sözcük
])
def test_baslik_degismedi(ref, yeni):
    assert karar.baslik_degisti_mi(ref, yeni) is False
    assert karar.baslik_degisti_mi(yeni, ref) is False


@pytest.mark.parametrize(("ref", "yeni"), [
    ("MSI GeForce RTX 4070 Ventus 2X 12G OC", "MSI GeForce RTX 4060 Ventus 2X 8G OC"),
    ("Apple iPhone 15 128 GB Siyah", "Apple iPhone 15 256 GB Siyah"),
    ("Samsung 990 Pro 1TB NVMe SSD", "Samsung 990 Pro 2TB NVMe SSD"),
    ("Samsung Galaxy S23 Ultra 256 GB", "Samsung Galaxy S24 Ultra 256 GB"),
    ("MSI GeForce RTX 4070 Ventus 2X 12G OC", "Ekran Kartları"),
    ("MSI MAG 274QRF QD 27 inç Oyuncu Monitörü", "Logitech G502 Hero Kablolu Oyuncu Mouse"),
])
def test_baslik_degisti(ref, yeni):
    assert karar.baslik_degisti_mi(ref, yeni) is True


def test_baslik_kirpilmis_son_belirtec_sayi_degisimi_sayilmaz():
    """120 karakterde kırpılan başlığın son sözcüğü yarım olabilir ("512" →
    "51"): sayı değişimi sanılmamalı."""
    bas = "Samsung Galaxy Tab S9 FE Wifi Tablet Gri Paket"
    dolgu = " " + "K" * (117 - len(bas) - 1)
    kirpik = bas + dolgu + " 51"
    assert len(kirpik) == karar.BASLIK_AZAMI_UZUNLUK
    assert "51" not in karar.baslik_belirtecleri(kirpik)
    assert karar.baslik_degisti_mi(kirpik, bas + " 512") is False


def test_baslik_azami_uzunluk_ayikla_ile_ayni():
    assert len(ayikla._baslik_temizle("a" * 300)) == karar.BASLIK_AZAMI_UZUNLUK


def test_baslik_izle_referans_kurar_ve_sabit_kalir():
    assert karar.baslik_izle(None, A, 0) == (A, 0)
    assert karar.baslik_izle(A, A_BENZER, 0) == (A, 0)      # benzer: referans kalır
    assert karar.baslik_izle(A, B, 0) == (A, 1)
    assert karar.baslik_izle(A, B, 1) == (A, 2)
    assert karar.urun_degismis_olabilir(1) is False
    assert karar.urun_degismis_olabilir(2) is True


def test_baslik_kayma_referansa_gore_isaretlenir():
    """Küçük adımlarla değişen başlık: her adım bir öncekine benzer, ama
    referans kaymadığı için toplam değişim yakalanır."""
    ilk = "Kingston Fury Beast 16GB DDR5 5600MHz Ram"
    ara = "Kingston Fury Beast DDR5 Ram"
    son = "Kingston Fury Beast 32GB DDR5 6000MHz Ram"
    assert karar.baslik_degisti_mi(ara, son) is False
    assert karar.baslik_izle(ilk, ara, 0) == (ilk, 0)
    assert karar.baslik_izle(ilk, son, 0) == (ilk, 1)


@pytest.mark.parametrize("yeni", [None, ""])
def test_baslik_izle_none_durumu_degistirmez(yeni):
    assert karar.baslik_izle(A, yeni, 1) == (A, 1)
    assert karar.baslik_izle(None, yeni, 0) == (None, 0)


# ─────────────────────────── worker ───────────────────────────

URL = "https://magaza.com/ssd"


def _kur(db, *, hedef=None):
    u = _kullanici(db)
    p = Product(ad="SSD", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    k = Source(product_id=p.id, url=URL, host="magaza.com")
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef)
    db.add_all([k, w])
    db.commit()
    cekici = SahteCekici({})
    return p, k, w, cekici, Tarayici(db, cekici, HostThrottle(min_gap=0))


def _tur(db, t, cekici, p, k, html):
    if html is None:
        cekici.sayfalar.pop(URL, None)
    else:
        cekici.sayfalar[URL] = html
    t.urun_tara(p)
    db.commit()
    db.refresh(k)


def test_worker_guven_dususu_iki_okumada_isaretlenir_donunce_kalkar(db_uretim):
    db = db_uretim
    p, k, _, c, t = _kur(db)
    for _ in range(2):
        _tur(db, t, c, p, k, sayfa(yontem="json-ld"))
    assert (k.guven_referans, k.guven_dusuk_seri) == ("json-ld", 0)

    _tur(db, t, c, p, k, sayfa(yontem="secici"))
    assert k.durum == "OK" and k.guven_dusuk_seri == 1
    assert urun_svc.kaynak_sagligi(k)["guven_dustu"] is False

    _tur(db, t, c, p, k, sayfa(yontem="secici"))
    s = urun_svc.kaynak_sagligi(k)
    assert s["guven_dustu"] is True and s["onaylanabilir"] is True
    assert s["guven_referans"] == "json-ld" and s["guven_metni"] == "sayfa seçicisi"

    _tur(db, t, c, p, k, sayfa(yontem="json-ld"))
    assert k.guven_dusuk_seri == 0
    assert urun_svc.kaynak_sagligi(k)["guven_dustu"] is False


def test_worker_beklemedeki_regex_okuma_seriyi_artirir(db_uretim):
    """Reddedilen (beklemedeki) okuma da yöntemin zayıfladığını gösterir."""
    db = db_uretim
    p, k, _, c, t = _kur(db)
    _tur(db, t, c, p, k, sayfa(yontem="json-ld"))
    _tur(db, t, c, p, k, sayfa(9999.0, yontem="regex"))
    assert k.durum == "BEKLEMEDE"
    assert (k.son_guven, k.guven_referans, k.guven_dusuk_seri) == ("regex", "json-ld", 1)
    assert k.son_fiyat == 12999.0                      # okuma kullanılmadı


def test_worker_stok_yok_basligi_isler_guvene_dokunmaz(db_uretim):
    db = db_uretim
    p, k, _, c, t = _kur(db)
    _tur(db, t, c, p, k, sayfa(yontem="json-ld"))
    stok_yok = ('<html><head><title>Ürün</title><script type="application/ld+json">'
                '{"@type":"Product","offers":{"availability":'
                '"https://schema.org/OutOfStock"}}</script></head>'
                f'<body><h1>{B}</h1></body></html>')
    _tur(db, t, c, p, k, stok_yok)
    assert k.durum == "STOKTA_YOK"
    assert (k.son_baslik, k.baslik_referans, k.baslik_farkli_seri) == (B, A, 1)
    assert (k.son_guven, k.guven_referans, k.guven_dusuk_seri) == ("json-ld", "json-ld", 0)


@pytest.mark.parametrize(("html", "durum"), [
    ("__403__", "ENGELLI"),
    (None, "HATA"),
    ("__404__", "OLU"),
])
def test_worker_engel_hata_olu_turlari_alanlara_dokunmaz(db_uretim, html, durum):
    db = db_uretim
    p, k, _, c, t = _kur(db)
    _tur(db, t, c, p, k, sayfa(yontem="json-ld"))
    once = (k.son_guven, k.guven_referans, k.guven_dusuk_seri,
            k.son_baslik, k.baslik_referans, k.baslik_farkli_seri)
    _tur(db, t, c, p, k, html)
    assert k.durum == durum
    assert (k.son_guven, k.guven_referans, k.guven_dusuk_seri,
            k.son_baslik, k.baslik_referans, k.baslik_farkli_seri) == once


def test_worker_baslik_iki_ardisik_farkliysa_isaret_ama_uyari_yok(db_uretim):
    db = db_uretim
    p, k, _, c, t = _kur(db)
    _tur(db, t, c, p, k, sayfa(baslik=A))
    uyari_sayisi = db.query(Alert).count()

    _tur(db, t, c, p, k, sayfa(baslik=B))
    assert k.baslik_farkli_seri == 1
    assert urun_svc.kaynak_sagligi(k)["urun_degismis_olabilir"] is False

    _tur(db, t, c, p, k, sayfa(baslik=B))
    s = urun_svc.kaynak_sagligi(k)
    assert s["urun_degismis_olabilir"] is True and s["onaylanabilir"] is True
    assert (s["baslik_referans"], s["son_baslik"]) == (A, B)
    assert s["saglik_notu"].startswith("Ürün değişmiş olabilir (magaza.com)")

    _tur(db, t, c, p, k, sayfa(baslik=B))
    assert db.query(Alert).count() == uyari_sayisi          # yeni uyarı yolu yok


def test_worker_benzer_basliga_donunce_isaret_kalkar(db_uretim):
    db = db_uretim
    p, k, _, c, t = _kur(db)
    for baslik in (A, B, B):
        _tur(db, t, c, p, k, sayfa(baslik=baslik))
    assert urun_svc.kaynak_sagligi(k)["urun_degismis_olabilir"] is True

    _tur(db, t, c, p, k, sayfa(baslik=A_BENZER))
    assert (k.baslik_referans, k.baslik_farkli_seri) == (A, 0)
    assert urun_svc.kaynak_sagligi(k)["urun_degismis_olabilir"] is False
    assert db.query(Alert).count() == 0


def test_worker_onaydan_sonra_yeni_degisim_yeniden_isaretlenir(db_uretim):
    db = db_uretim
    p, k, w, c, t = _kur(db)
    for baslik in (A, B, B):
        _tur(db, t, c, p, k, sayfa(baslik=baslik))
    u = db.get(User, w.user_id)

    assert izleme_svc.kaynak_sagligini_onayla(db, u, w.id) == [k]
    db.refresh(k)
    assert (k.baslik_referans, k.baslik_farkli_seri) == (B, 0)

    _tur(db, t, c, p, k, sayfa(baslik=B))                  # yeni referansla aynı
    assert urun_svc.kaynak_sagligi(k)["urun_degismis_olabilir"] is False
    for _ in range(2):
        _tur(db, t, c, p, k, sayfa(baslik=C))
    s = urun_svc.kaynak_sagligi(k)
    assert s["urun_degismis_olabilir"] is True
    assert (s["baslik_referans"], s["son_baslik"]) == (B, C)
    assert db.query(Alert).count() == 0


# ─────────────────────────── uyarı gövdesi ───────────────────────────

def _isaretle(db, p: Product) -> str:
    """Fiyatı veren kaynağın okuma yöntemini "düşmüş" yapar; beklenen sağlık
    satırını döner."""
    k = p.sources[0]
    k.son_guven, k.guven_referans, k.guven_dusuk_seri = "secici", "json-ld", 2
    p.guncel_kaynak_id = k.id
    db.commit()
    not_ = urun_svc.urun_saglik_notu(p)
    assert not_ and not_.startswith("Fiyat okuma yöntemi zayıfladı (akakce.com)")
    return f"⚠️ {not_}"


@pytest.mark.parametrize("tur", ["HEDEF", "YUZDE", "DIP", "ALIM_SONRASI"])
@pytest.mark.parametrize("notlu", [True, False])
def test_fiyat_uyarilarinda_saglik_notu(db_uretim, tur, notlu):
    db = db_uretim
    p, _, t = _uyari_kurulumu(db, tur, notlu)
    satir = _isaretle(db, p)

    uretilen = t.uyari_uret(p, eski_fiyat=None)
    db.commit()

    assert uretilen == 1                       # not uyarı sayısını değiştirmez
    uyari = db.query(Alert).one()
    assert uyari.tur == tur
    satirlar = uyari.mesaj.split("\n")
    if notlu:                                  # F6 notu hâlâ son satır
        assert satirlar[-1] == urun_svc.tek_satici_cumlesi(urun_svc.pazar_ozeti(p))
        assert satirlar[-2] == satir
    else:
        assert satirlar[-1] == satir
    assert uyari.mesaj.count("⚠️") == 1


def test_sahte_indirim_govdesinde_saglik_notu_son_satir(db_uretim):
    db = db_uretim
    u = _kullanici(db)
    p = _urun(db, fiyat=1200.0, pazarlar=((5, 1400.0),))
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()
    kaynak, simdi = p.sources[0], utc_simdi()
    for gun in range(10, 2, -1):
        db.add(PriceReading(source_id=kaynak.id, product_id=p.id, fiyat=1000.0,
                            ts=simdi - timedelta(days=gun)))
    for gun in (2, 1):
        db.add(PriceReading(source_id=kaynak.id, product_id=p.id, fiyat=1500.0,
                            ts=simdi - timedelta(days=gun)))
    db.commit()
    satir = _isaretle(db, p)
    t = Tarayici(db, SahteCekici({}), HostThrottle(min_gap=0))

    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()

    uyari = db.query(Alert).filter(Alert.tur == "SAHTE_INDIRIM").one()
    assert uyari.mesaj.split("\n")[-1] == satir


def test_saglikli_kaynakta_not_yok(db_uretim):
    db = db_uretim
    p, _, t = _uyari_kurulumu(db, "HEDEF", notlu=False)
    k = p.sources[0]
    k.son_guven, k.guven_referans = "json-ld", "json-ld"
    p.guncel_kaynak_id = k.id
    db.commit()
    assert urun_svc.urun_saglik_notu(p) is None

    assert t.uyari_uret(p, eski_fiyat=None) == 1
    db.commit()
    assert "⚠️" not in db.query(Alert).one().mesaj


def test_uyari_mesajinda_dis_baslik_kacislanir(db_uretim):
    """Sağlık cümlesi kazınmış başlık taşır; Telegram'a giden mesaj v1'de
    biçim ya da köprü üretmemeli."""
    db = db_uretim
    p, _, t = _uyari_kurulumu(db, "HEDEF", notlu=False)
    k = p.sources[0]
    kotu = "Kingston_Fury [tıkla](https://kotu.example) *ucuz* `kod`"
    k.baslik_referans, k.son_baslik, k.baslik_farkli_seri = A, kotu, 2
    p.guncel_kaynak_id = k.id
    db.commit()

    t.uyari_uret(p, eski_fiyat=None)
    db.commit()

    duz, _ = _v1_temiz(kartlar.uyari_mesaji(db.query(Alert).one()))
    assert "Ürün değişmiş olabilir" in duz and "Kingston_Fury" in duz


# ─────────────────────────── servis ───────────────────────────

def _kaynak(**ek):
    taban = {"id": 1, "host": "magaza.com", "durum": "OK", "son_guven": "json-ld",
             "guven_referans": "json-ld", "guven_dusuk_seri": 0, "son_baslik": A,
             "baslik_referans": A, "baslik_farkli_seri": 0}
    return SimpleNamespace(**(taban | ek))


def test_saglik_cumlesi_onceligi():
    k = _kaynak(son_guven="regex", guven_dusuk_seri=2, son_baslik=B,
                baslik_farkli_seri=2)
    assert urun_svc.kaynak_saglik_cumlesi(k) == (
        f'Ürün değişmiş olabilir (magaza.com): sayfadaki ad "{A}" iken şimdi '
        f'"{B}". Bu fiyat başka bir ürüne ait olabilir; linki kontrol et.')
    k.baslik_farkli_seri = 0
    assert urun_svc.kaynak_saglik_cumlesi(k) == (
        "Fiyat okuma yöntemi zayıfladı (magaza.com): önceden yapısal veri, artık "
        "sayfa metni. Site sayfasını değiştirmiş olabilir; fiyatı mağazada teyit et.")
    k.guven_dusuk_seri = 1
    assert urun_svc.kaynak_saglik_cumlesi(k) == (
        "Fiyat magaza.com sayfasının metninden okunuyor (düşük güven); "
        "fiyatı mağazada teyit et.")
    assert urun_svc.kaynak_saglik_cumlesi(_kaynak()) is None


def test_uzun_baslik_cumlede_kirpilir():
    uzun = "Samsung " + "Ç" * 100
    k = _kaynak(son_baslik=uzun, baslik_referans=B, baslik_farkli_seri=2)
    cumle = urun_svc.kaynak_saglik_cumlesi(k)
    assert uzun not in cumle and f'"{uzun[:59]}…"' in cumle


def test_engelli_kaynakta_guven_gizli_olu_kaynakta_baslik_isareti_gizli():
    engelli = urun_svc.kaynak_sagligi(_kaynak(durum="ENGELLI", son_guven="regex",
                                              guven_dusuk_seri=2))
    assert (engelli["guven"], engelli["guven_metni"], engelli["guven_dustu"],
            engelli["saglik_notu"]) == (None, None, False, None)
    olu = urun_svc.kaynak_sagligi(_kaynak(durum="OLU", son_baslik=B,
                                          baslik_farkli_seri=2))
    assert olu["urun_degismis_olabilir"] is False and olu["onaylanabilir"] is False


def test_sahte_nesnede_alanlar_yoksa_patlamaz():
    """Bot testlerinin sahte nesneleri F7 alanlarını taşımıyor."""
    k = SimpleNamespace(id=1, host="magaza.com", durum="OK")
    assert urun_svc.kaynak_saglik_cumlesi(k) is None
    assert urun_svc.urun_saglik_notu(SimpleNamespace(sources=[k])) is None
    assert urun_svc.urun_guven_metni(SimpleNamespace(sources=[k])) is None


def _db_kaynak(db, p: Product, url: str, **ek) -> Source:
    k = Source(product_id=p.id, url=url, host="magaza.com", durum="OK", **ek)
    db.add(k)
    db.commit()
    return k


def test_onay_referanslari_sifirlar_regex_notu_kalir(db_uretim):
    db = db_uretim
    u = _kullanici(db)
    p = Product(ad="SSD", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    k = _db_kaynak(db, p, URL, son_guven="regex", guven_referans="json-ld",
                   guven_dusuk_seri=3, son_baslik=B, baslik_referans=A,
                   baslik_farkli_seri=2)
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()

    assert izleme_svc.kaynak_sagligini_onayla(db, u, w.id, k.id) == [k]

    db.refresh(k)
    assert (k.guven_referans, k.guven_dusuk_seri) == ("regex", 0)
    assert (k.baslik_referans, k.baslik_farkli_seri) == (B, 0)
    s = urun_svc.kaynak_sagligi(k)
    assert s["onaylanabilir"] is False
    assert s["saglik_notu"].startswith("Fiyat magaza.com sayfasının metninden")


def test_onay_kaynak_idsiz_yalnizca_isaretlileri_isler(db_uretim):
    db = db_uretim
    u = _kullanici(db)
    p = Product(ad="SSD", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    isaretli = _db_kaynak(db, p, URL, son_guven="secici", guven_referans="json-ld",
                          guven_dusuk_seri=2)
    tek_tur = _db_kaynak(db, p, URL + "-2", son_guven="secici",
                         guven_referans="json-ld", guven_dusuk_seri=1)
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()

    assert izleme_svc.kaynak_sagligini_onayla(db, u, w.id) == [isaretli]

    db.refresh(tek_tur)
    assert (tek_tur.guven_referans, tek_tur.guven_dusuk_seri) == ("json-ld", 1)
    # İkinci çağrı: işlenecek kaynak yok (idempotent).
    assert izleme_svc.kaynak_sagligini_onayla(db, u, w.id) == []


# ─────────────────────────── API ───────────────────────────

@pytest.fixture
def istemci(motor):
    fabrika = sessionmaker(bind=motor)
    app = uygulama_olustur()

    def test_db():
        s = fabrika()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c


def _api_kurulum(istemci, db):
    eposta, parola = "api@ornek.com", "parola1234"
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": parola})
    tok = istemci.post("/api/auth/giris", json={"eposta": eposta, "parola": parola}
                       ).json()["erisim_tokeni"]
    u = db.query(User).filter(User.email == eposta).one()
    p = Product(ad="SSD", izleyen_sayisi=1, guncel_fiyat=12999.0)
    db.add(p)
    db.commit()
    k = _db_kaynak(db, p, URL, son_fiyat=12999.0, son_guven="secici",
                   guven_referans="json-ld", guven_dusuk_seri=2)
    p.guncel_kaynak_id = k.id
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()
    return {"Authorization": f"Bearer {tok}"}, w, k


def test_api_detay_saglik_alanlari_ve_onay(istemci, db_uretim):
    db = db_uretim
    b, w, k = _api_kurulum(istemci, db)

    y = istemci.get(f"/api/izlemeler/{w.id}", headers=b)
    assert y.status_code == 200
    urun = y.json()["urun"]
    kaynak = urun["kaynaklar"][0]
    assert {a: kaynak[a] for a in ("guven", "guven_metni", "guven_zayif", "guven_dustu",
                                   "guven_referans", "urun_degismis_olabilir",
                                   "onaylanabilir")} == {
        "guven": "secici", "guven_metni": "sayfa seçicisi", "guven_zayif": False,
        "guven_dustu": True, "guven_referans": "json-ld",
        "urun_degismis_olabilir": False, "onaylanabilir": True}
    assert kaynak["saglik_notu"].startswith("Fiyat okuma yöntemi zayıfladı")
    assert urun["saglik_notu"] == kaynak["saglik_notu"]

    y = istemci.post(f"/api/izlemeler/{w.id}/kaynaklar/{k.id}/saglik-onayla", headers=b)
    assert y.status_code == 200
    assert (y.json()["guven_dustu"], y.json()["onaylanabilir"],
            y.json()["saglik_notu"]) == (False, False, None)
    assert istemci.get(f"/api/izlemeler/{w.id}", headers=b).json()["urun"][
        "saglik_notu"] is None


def test_api_onay_baskasinin_izlemesi_ve_baska_urunun_kaynagi_404(istemci, db_uretim):
    db = db_uretim
    b, w, _ = _api_kurulum(istemci, db)
    baskasi = _kullanici(db, "baska@ornek.com")
    p2 = Product(ad="Mouse", izleyen_sayisi=1)
    db.add(p2)
    db.commit()
    k2 = _db_kaynak(db, p2, "https://magaza.com/mouse", son_guven="secici",
                    guven_referans="json-ld", guven_dusuk_seri=2)
    w2 = Watch(user_id=baskasi.id, product_id=p2.id)
    db.add(w2)
    db.commit()

    y = istemci.post(f"/api/izlemeler/{w2.id}/kaynaklar/{k2.id}/saglik-onayla", headers=b)
    assert y.status_code == 404
    y = istemci.post(f"/api/izlemeler/{w.id}/kaynaklar/{k2.id}/saglik-onayla", headers=b)
    assert y.status_code == 404
    db.refresh(k2)
    assert k2.guven_dusuk_seri == 2                     # dokunulmadı


# ─────────────────────────── CLI ───────────────────────────

def _cli(motor, capsys, *argv):
    kod = cli.main(list(argv), oturum_fabrikasi=sessionmaker(bind=motor))
    return kod, capsys.readouterr().out


def _cli_kurulum(db, **kaynak_alanlari):
    u = _kullanici(db)
    p = Product(ad="SSD", izleyen_sayisi=1, guncel_fiyat=12999.0)
    db.add(p)
    db.commit()
    alanlar = {"son_fiyat": 12999.0, "son_guven": "json-ld", "guven_referans": "json-ld",
               "son_baslik": A, "baslik_referans": A} | kaynak_alanlari
    k = _db_kaynak(db, p, URL, **alanlar)
    p.guncel_kaynak_id = k.id
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()
    return w, k


def test_cli_yazan_komut():
    assert "kaynak-onayla" in cli.YAZAN_KOMUTLAR


def test_cli_saglikli_kaynakta_okuma_yontemi_not_yok(motor, db_uretim, capsys):
    w, _ = _cli_kurulum(db_uretim)
    kod, out = _cli(motor, capsys, "detay", str(w.id))
    assert kod == 0 and "· okuma: yapısal veri" in out
    assert "      ! " not in out and "kaynak-onayla" not in out
    kod, out = _cli(motor, capsys, "liste")
    assert kod == 0 and "    ! " not in out


def test_cli_isaretli_kaynak_detay_liste_ve_onay(motor, db_uretim, capsys):
    w, k = _cli_kurulum(db_uretim, son_baslik=B, baslik_farkli_seri=2)
    not_ = urun_svc.kaynak_saglik_cumlesi(k)

    kod, out = _cli(motor, capsys, "detay", str(w.id))
    assert kod == 0
    assert f"      ! {not_}" in out
    assert f"  İşaret yanlışsa (aynı ürün): kaynak-onayla {w.id}" in out

    kod, out = _cli(motor, capsys, "liste")
    assert kod == 0 and f"\n    ! {not_}" in out
    kod, out = _cli(motor, capsys, "liste", "--json")
    assert json.loads(out)[0]["saglik_notu"] == not_

    kod, out = _cli(motor, capsys, "kaynak-onayla", str(w.id))
    assert kod == 0
    assert out.strip() == (f"#{w.id}: işaret kaldırıldı — magaza.com. Şimdiki başlık "
                           "ve okuma yöntemi yeni referans.")

    kod, out = _cli(motor, capsys, "kaynak-onayla", str(w.id))
    assert kod == 0
    assert out.strip() == f"#{w.id}: işaretli kaynak yok; bir şey değişmedi."


def test_cli_kaynak_onayla_json_ve_kaynak_secimi(motor, db_uretim, capsys):
    w, k = _cli_kurulum(db_uretim, son_guven="secici", guven_dusuk_seri=2)

    kod, out = _cli(motor, capsys, "kaynak-onayla", str(w.id), "--kaynak", "999")
    assert kod != 0

    kod, out = _cli(motor, capsys, "kaynak-onayla", str(w.id), "--kaynak", str(k.id),
                    "--json")
    assert kod == 0
    veri = json.loads(out)
    assert [v["id"] for v in veri] == [k.id]
    assert (veri[0]["guven_dustu"], veri[0]["onaylanabilir"]) == (False, False)

    kod, out = _cli(motor, capsys, "kaynak-onayla", str(w.id), "--json")
    assert kod == 0 and json.loads(out) == []


# ─────────────────────────── bot ───────────────────────────

def _kart(**ek) -> str:
    k = _kaynak(satici_sayisi=None, ikinci_fiyat=None, son_fiyat=12999.0, **ek)
    u = SimpleNamespace(ad="SSD", guncel_fiyat=12999.0, guncel_satici=None, puan=None,
                        yorum_sayisi=None, sources=[k], guncel_kaynak_id=k.id)
    w = SimpleNamespace(product=u, hedef_fiyat=None, ek_maliyet=None)
    return kartlar.urun_karti(w, None, "yorum")


def test_bot_kartta_okuma_yontemi():
    metin = _kart()
    assert "🔎 Fiyat okuma: yapısal veri" in metin
    assert "⚠️" not in metin


def test_bot_isaretliyken_not_var_okuma_satiri_yok():
    metin = _kart(son_guven="secici", guven_dusuk_seri=2)
    assert "⚠️ Fiyat okuma yöntemi zayıfladı (magaza.com)" in metin
    assert "🔎" not in metin


def test_bot_dis_baslik_v1_ile_temiz():
    kotu = "Kingston_Fury [tıkla](https://kotu.example) *ucuz*"
    duz, _ = _v1_temiz(_kart(son_baslik=kotu, baslik_farkli_seri=2))
    assert f'şimdi "{kotu}"' in duz


def test_bot_sahte_urunde_satir_yok():
    """Alanları olmayan sahte ürün (test_bot `_SahteUrun` gibi) kırılmaz."""
    u = SimpleNamespace(ad="SSD", guncel_fiyat=1.0, guncel_satici=None, puan=None,
                        yorum_sayisi=None, sources=[])
    w = SimpleNamespace(product=u, hedef_fiyat=None, ek_maliyet=None)
    metin = kartlar.urun_karti(w, None, "y")
    assert "🔎" not in metin and "⚠️" not in metin
