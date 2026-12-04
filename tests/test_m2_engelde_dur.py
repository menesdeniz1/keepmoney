"""M2 — engelde dur, kalıcı geri çekil (kararlar S1, S5).

- S1: engel (403/429 ya da güçlü engel imzası) görülünce zincir üst katmana
  tırmanmaz. cloudscraper zincirden çıktı. Üst katmana (Playwright) yalnızca
  sayfa işe yaramadığında ama engel görülmediğinde geçilir.
- Kaynak bazında kalıcı bekleme: ENGELLI kaynak
  `son_kontrol + min(2^(hata_serisi−3) gün, 7 gün)` dolmadan okunmaz. Bekleme
  veritabanı alanlarından hesaplanır: yeni `Tarayici` örneği de uyar.
- Ürünün bütün kaynakları beklemedeyse ürün aralığı en erken bitişe kurulur.
- S5: bekleme yalnızca tek `tara --izleme <id>` isteğinde aşılır; host başına
  en az 1 saat ara (`DomainHealth.son_kontrol`) kalır.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import ayikla, cli, karar
from keepmoney.cekici import Cekim, HttpCekici
from keepmoney.models import DomainHealth, Product, Source, User, Watch, WatchSet
from keepmoney.throttle import HostThrottle
from keepmoney.worker import ARALIK_MIN_DK, Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_worker import SahteCekici, _gunduz, urun_sayfasi  # noqa: F401

URL = "https://magaza.com/ssd"
HOST = "magaza.com"
GUN = timedelta(days=1)
SAAT = timedelta(hours=1)

URUN = urun_sayfasi("12999")
# Güçlü engel imzaları (bkz. `ayikla.guclu_engel_mi`).
CF_DUVARI = ("<html><head><title>Just a moment...</title></head>"
             "<body>Checking your browser before accessing</body></html>")
DATADOME = ('<html><head><title>Mağaza</title></head><body>'
            '<script src="https://ct.captcha-delivery.com/c.js"></script>'
            '</body></html>')
# Cloudflare'in JS-algılama betiği normal sayfalarda da bulunur (#62).
CF_JSD_SAYFA = ('<html><head><title>Ürün</title>'
                '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js">'
                '</script><script type="application/ld+json">{"@type":"Product",'
                '"offers":{"price":"12999.00","priceCurrency":"TRY"}}</script>'
                '</head><body><h1>Samsung 990 Pro 1TB</h1></body></html>')
# Gömülü reCAPTCHA + fiyat okunamıyor: sayfa geldi ama fiyat yok.
RECAPTCHA_FIYATSIZ = ("<html><head><title>Ürün</title></head><body>"
                      "<div class='g-recaptcha' data-sitekey='x'></div>"
                      "<div id='fiyat'></div></body></html>")


# ─────────────────────────── S1: zincir ───────────────────────────

def _zincir(monkeypatch, requests: Cekim, playwright: Cekim | None = None):
    h = HttpCekici()
    cagrilar: list[str] = []

    def kat(ad, yanit):
        def _f(*a, **kw):
            cagrilar.append(ad)
            return yanit
        return _f

    monkeypatch.setattr(h, "_requests", kat("requests", requests))
    monkeypatch.setattr(h, "_playwright", kat(
        "playwright", playwright or Cekim(html=URUN, http_kodu=200,
                                          yontem="playwright")))
    return h, cagrilar


@pytest.mark.parametrize("yanit", [
    Cekim(html="Forbidden", http_kodu=403, yontem="requests"),
    Cekim(html=None, http_kodu=403, yontem="requests"),
    Cekim(html="Too Many Requests", http_kodu=429, yontem="requests"),
    Cekim(html=CF_DUVARI, http_kodu=200, yontem="requests"),
    Cekim(html=DATADOME, http_kodu=200, yontem="requests"),
    Cekim(html=CF_DUVARI, http_kodu=503, yontem="requests"),
], ids=["403", "403-govdesiz", "429", "cf-duvari-200", "datadome-200",
        "cf-duvari-503"])
def test_engelde_tek_katman_cagrilir(monkeypatch, yanit):
    h, cagrilar = _zincir(monkeypatch, yanit)
    sonuc = h.cek(URL, {})
    assert cagrilar == ["requests"]
    assert sonuc.http_kodu == yanit.http_kodu and sonuc.html == yanit.html
    assert sonuc.denenenler == ("requests",)


@pytest.mark.parametrize("kod", [403, 429])
def test_render_kuralinda_playwright_engelde_durur(monkeypatch, kod):
    """`render: true` sitede ilk katman Playwright; engel görülünce requests'e
    de inilmez."""
    h, cagrilar = _zincir(
        monkeypatch, Cekim(html=URUN, http_kodu=200, yontem="requests"),
        Cekim(html="engel", http_kodu=kod, yontem="playwright"))
    sonuc = h.cek(URL, {"render": True})
    assert cagrilar == ["playwright"]
    assert sonuc.http_kodu == kod


def test_cloudscraper_zincirde_yok():
    assert not hasattr(HttpCekici, "_cloudscraper_cek")
    assert not hasattr(HttpCekici(), "_cloudscraper")


def test_fiyatsiz_sayfa_ust_katmana_gecer(monkeypatch):
    """Sayfa geldi ama fiyat yok (gömülü reCAPTCHA, fiyat okunamıyor):
    JS gerekebilir — Playwright eskisi gibi denenir."""
    assert not ayikla.guclu_engel_mi(RECAPTCHA_FIYATSIZ)
    assert ayikla.engel_mi(RECAPTCHA_FIYATSIZ)
    h, cagrilar = _zincir(
        monkeypatch, Cekim(html=RECAPTCHA_FIYATSIZ, http_kodu=200,
                           yontem="requests"))
    sonuc = h.cek(URL, {})
    assert cagrilar == ["requests", "playwright"]
    assert sonuc.yontem == "playwright" and "12999" in sonuc.html


def test_govdesiz_yanitta_ust_katmana_gecer(monkeypatch):
    """Ağ hatası / boş gövde engel değildir: eskisi gibi Playwright denenir."""
    h, cagrilar = _zincir(monkeypatch, Cekim(hata="ConnectionError",
                                             yontem="requests"))
    assert h.cek(URL, {}).yontem == "playwright"
    assert cagrilar == ["requests", "playwright"]


def test_render_kuralinda_playwright_cokerse_requests_denenir(monkeypatch):
    h, cagrilar = _zincir(
        monkeypatch, Cekim(html=URUN, http_kodu=200, yontem="requests"),
        Cekim(hata="TimeoutError", yontem="playwright"))
    assert h.cek(URL, {"render": True}).yontem == "requests"
    assert cagrilar == ["playwright", "requests"]


def test_temiz_sayfada_tek_katman(monkeypatch):
    h, cagrilar = _zincir(monkeypatch, Cekim(html=URUN, http_kodu=200,
                                             yontem="requests"))
    assert h.cek(URL, {}).yontem == "requests"
    assert cagrilar == ["requests"]


def test_cloudflare_jsd_betikli_normal_sayfa_engel_sayilmaz(monkeypatch):
    assert ayikla.engel_mi(CF_JSD_SAYFA) is False
    h, cagrilar = _zincir(monkeypatch, Cekim(html=CF_JSD_SAYFA, http_kodu=200,
                                             yontem="requests"))
    assert h.cek(URL, {}).yontem == "requests"
    assert cagrilar == ["requests"]


# ─────────────────────────── bekleme kuralı (saf) ───────────────────────────

@pytest.mark.parametrize(("seri", "gun"), [
    (3, 1), (4, 2), (5, 4), (6, 7), (7, 7), (30, 7), (10**9, 7)])
def test_engel_beklemesi_gun_olcegi_ve_tavan(seri, gun):
    assert karar.engel_beklemesi(seri) == timedelta(days=gun)


@pytest.mark.parametrize("seri", [None, 0, 1, 2])
def test_engel_beklemesi_seri_ucten_kucukse_yok(seri):
    assert karar.engel_beklemesi(seri) is None


def test_engel_beklemesi_bitisi():
    an = utc_simdi()
    assert karar.engel_beklemesi_bitisi(an, 4) == an + 2 * GUN
    assert karar.engel_beklemesi_bitisi(an, 2) is None
    assert karar.engel_beklemesi_bitisi(None, 5) is None


# ─────────────────────────── worker ───────────────────────────

@pytest.fixture
def db_uretim(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def _urun(db, *kaynaklar: dict):
    p = Product(ad="SSD", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    ks = []
    for i, alanlar in enumerate(kaynaklar or ({},)):
        alanlar = {"url": URL if i == 0 else f"{URL}-{i}", "host": HOST,
                   **alanlar}
        k = Source(product_id=p.id, **alanlar)
        db.add(k)
        ks.append(k)
    db.commit()
    return p, ks


def _tarayici(db, sayfalar=None, **kw):
    """Her çağrıda YENİ örnek: süreç içi host cezası taşınmaz (CLI gibi)."""
    c = SahteCekici(dict(sayfalar or {}))
    return Tarayici(db, c, HostThrottle(min_gap=0), **kw), c


def _engelli(seri: int, once: timedelta) -> dict:
    return {"durum": "ENGELLI", "hata_serisi": seri,
            "son_kontrol": utc_simdi() - once}


@pytest.mark.parametrize(("seri", "gun"), [(3, 1), (4, 2), (5, 4), (6, 7), (20, 7)])
def test_engelli_kaynak_bekleme_dolmadan_okunmaz(db_uretim, seri, gun):
    db = db_uretim
    _p, (k,) = _urun(db, _engelli(seri, timedelta(days=gun) - SAAT))
    t, c = _tarayici(db, {URL: URUN})
    assert t.kaynak_oku(k) is None
    assert c.cagrilar == []
    assert k.durum == "ENGELLI" and k.hata_serisi == seri      # dokunulmadı


@pytest.mark.parametrize(("seri", "gun"), [(3, 1), (4, 2), (5, 4), (6, 7), (20, 7)])
def test_engelli_kaynak_bekleme_dolunca_okunur(db_uretim, seri, gun):
    db = db_uretim
    _p, (k,) = _urun(db, _engelli(seri, timedelta(days=gun) + SAAT))
    t, c = _tarayici(db, {URL: URUN})
    assert t.kaynak_oku(k) is not None
    assert c.cagrilar == [URL]


def test_yedi_gunu_asmaz(db_uretim):
    db = db_uretim
    _p, (k,) = _urun(db, _engelli(50, timedelta(days=7, minutes=1)))
    t, c = _tarayici(db, {URL: URUN})
    t.kaynak_oku(k)
    assert c.cagrilar == [URL]


@pytest.mark.parametrize("durum", ["HATA", "OK", "BEKLEMEDE", "STOKTA_YOK", "OLU"])
def test_bekleme_yalnizca_engelli_durumda(db_uretim, durum):
    db = db_uretim
    _p, (k,) = _urun(db, {"durum": durum, "hata_serisi": 5,
                         "son_kontrol": utc_simdi() - SAAT})
    t, c = _tarayici(db, {URL: URUN})
    t.kaynak_oku(k)
    assert c.cagrilar == [URL]


def test_uc_engelden_sonra_yeni_tarayici_da_cagirmaz(db_uretim):
    db = db_uretim
    p, (k,) = _urun(db)
    for beklenen_seri in (1, 2, 3):
        t, c = _tarayici(db, {URL: "__403__"})
        t.urun_tara(p)
        db.refresh(k)
        assert c.cagrilar == [URL]
        assert k.durum == "ENGELLI" and k.hata_serisi == beklenen_seri
    t, c = _tarayici(db, {URL: URUN})                  # YENİ örnek
    t.urun_tara(p)
    assert c.cagrilar == []
    db.refresh(k)
    assert k.hata_serisi == 3


def test_basarili_okuma_seriyi_sifirlar(db_uretim):
    db = db_uretim
    p, (k,) = _urun(db, _engelli(5, timedelta(days=5)))
    t, c = _tarayici(db, {URL: URUN})
    t.urun_tara(p)
    db.refresh(k)
    assert c.cagrilar == [URL]
    assert k.durum == "OK" and k.hata_serisi == 0
    # Seri sıfırlandı: bir sonraki engel beklemeye düşürmez.
    t, c = _tarayici(db, {URL: "__403__"})
    t.urun_tara(p)
    db.refresh(k)
    assert k.durum == "ENGELLI" and k.hata_serisi == 1
    t, c = _tarayici(db, {URL: URUN})
    t.urun_tara(p)
    assert c.cagrilar == [URL]


def test_tur_beklemeyi_asmaz(db_uretim):
    db = db_uretim
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    db.commit()
    p, (_k,) = _urun(db, _engelli(3, 2 * SAAT))
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()
    t, c = _tarayici(db, {URL: URUN})
    sonuc = t.tur_calistir()
    assert sonuc.taranan_urun == 1 and sonuc.ertelenen_kaynak == 1
    assert c.cagrilar == []


# ─────────────────────────── ürün aralığı ───────────────────────────

def _yakin(a, b, tolerans=timedelta(minutes=2)) -> bool:
    return abs(a - b) <= tolerans


def test_tum_kaynaklar_beklemedeyse_aralik_en_erken_bitise(db_uretim):
    db = db_uretim
    p, ks = _urun(db, _engelli(3, 20 * SAAT),          # bitiş: +4 saat
                  _engelli(4, GUN))                    # bitiş: +1 gün
    bitis = ks[0].son_kontrol + GUN
    t, c = _tarayici(db, {})
    t.urun_tara(p)
    db.refresh(p)
    assert c.cagrilar == []
    assert _yakin(p.sonraki_kontrol, bitis)
    assert p.kontrol_araligi_dk > ARALIK_MIN_DK


def test_bu_tur_beklemeye_dusen_kaynak_da_sayilir(db_uretim):
    db = db_uretim
    p, (k,) = _urun(db, {"durum": "ENGELLI", "hata_serisi": 2})
    t, _c = _tarayici(db, {URL: "__403__"})
    t.urun_tara(p)
    db.refresh(p)
    db.refresh(k)
    assert k.hata_serisi == 3
    assert _yakin(p.sonraki_kontrol, k.son_kontrol + GUN)


def test_beklemede_olmayan_kaynak_varsa_eski_30_dk(db_uretim):
    db = db_uretim
    p, ks = _urun(db, _engelli(5, SAAT),
                  {"durum": "HATA", "hata_serisi": 5})   # beklemede değil
    t, c = _tarayici(db, {})
    t.urun_tara(p)
    db.refresh(p)
    assert c.cagrilar == [ks[1].url]
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK


def test_seri_ucten_kucukken_eski_30_dk(db_uretim):
    db = db_uretim
    p, (_k,) = _urun(db)
    t, _c = _tarayici(db, {URL: "__403__"})
    t.urun_tara(p)
    db.refresh(p)
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK


# ─────────────────────────── S5: açık istek ───────────────────────────

def test_bekleme_asilinca_tek_istek(db_uretim):
    db = db_uretim
    p, (k,) = _urun(db, _engelli(5, 2 * SAAT))
    t, c = _tarayici(db, {URL: "__403__"}, bekleme_asilsin=True)
    t.urun_tara(p)
    db.refresh(k)
    assert c.cagrilar == [URL]
    assert k.durum == "ENGELLI" and k.hata_serisi == 6


@pytest.mark.parametrize(("once", "cagrilir"), [
    (timedelta(minutes=30), False), (timedelta(minutes=59), False),
    (timedelta(minutes=61), True)])
def test_bekleme_asiminda_host_basina_bir_saat(db_uretim, once, cagrilir):
    db = db_uretim
    p, (_k,) = _urun(db, _engelli(5, 2 * SAAT))
    db.add(DomainHealth(domain=HOST, basarili=0, basarisiz=1,
                        son_kontrol=utc_simdi() - once))
    db.commit()
    t, c = _tarayici(db, {URL: URUN}, bekleme_asilsin=True)
    t.urun_tara(p)
    assert c.cagrilar == ([URL] if cagrilir else [])


def test_bekleme_asiminda_ayni_hostun_ikinci_kaynagi_bekler(db_uretim):
    """Aynı istekte aynı hosttaki ikinci kaynak: ilk okuma host kaydını
    tazeledi, 1 saatlik ara ikinciyi bekletir."""
    db = db_uretim
    p, ks = _urun(db, _engelli(5, 2 * SAAT), _engelli(5, 2 * SAAT))
    t, c = _tarayici(db, {URL: URUN, ks[1].url: URUN}, bekleme_asilsin=True)
    t.urun_tara(p)
    assert len(c.cagrilar) == 1


# ── CLI ──

class _Cekici(SahteCekici):
    def kapat(self):
        pass


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


def _cli(fabrika, capsys, cekici, *argv):
    kod = cli.main(["tara", *argv, "--json"], oturum_fabrikasi=fabrika,
                   cekici_fabrikasi=lambda: cekici)
    return kod, json.loads(capsys.readouterr().out)


def _cli_kur(db, n=1):
    """`n` ürün, her biri AYRI hostta tek ENGELLI (beklemede) kaynak."""
    u = db.query(User).one_or_none() or User(email="a@x.com", password_hash="x")
    db.add(u)
    db.commit()
    izlemeler, urller = [], []
    for i in range(n):
        p = Product(ad=f"Ürün {i}", izleyen_sayisi=1)
        db.add(p)
        db.commit()
        url = f"https://magaza{i}.com/urun"
        db.add(Source(product_id=p.id, url=url, host=f"magaza{i}.com",
                      **_engelli(5, 2 * SAAT)))
        w = Watch(user_id=u.id, product_id=p.id)
        db.add(w)
        db.commit()
        izlemeler.append(w)
        urller.append(url)
    return u, izlemeler, urller


def test_cli_tek_izleme_beklemeyi_asar_tek_istek(fabrika, motor, capsys):
    db = fabrika()
    _, (w,), (url,) = _cli_kur(db)
    c = _Cekici({url: "__403__"})
    kod, veri = _cli(fabrika, capsys, c, "--izleme", str(w.id))
    assert kod == 0 and c.cagrilar == [url]
    assert veri["ertelenen_kaynak"] == 0


def test_cli_cok_izleme_beklemeyi_asmaz(fabrika, capsys):
    db = fabrika()
    _, ws, urller = _cli_kur(db, 2)
    c = _Cekici(dict.fromkeys(urller, URUN))
    kod, veri = _cli(fabrika, capsys, c, "--izleme", *(str(w.id) for w in ws))
    assert kod == 0 and c.cagrilar == []
    assert veri["ertelenen_kaynak"] == 2


def test_cli_set_beklemeyi_asmaz(fabrika, capsys):
    db = fabrika()
    u, (w,), (url,) = _cli_kur(db)
    s = WatchSet(user_id=u.id, ad="Masa")
    s.watches.append(w)
    db.add(s)
    db.commit()
    c = _Cekici({url: URUN})
    kod, _veri = _cli(fabrika, capsys, c, "--set", str(s.id))
    assert kod == 0 and c.cagrilar == []


def test_cli_izleme_ve_set_birlikte_beklemeyi_asmaz(fabrika, capsys):
    db = fabrika()
    u, (w,), (url,) = _cli_kur(db)
    s = WatchSet(user_id=u.id, ad="Masa")
    s.watches.append(w)
    db.add(s)
    db.commit()
    c = _Cekici({url: URUN})
    kod, _ = _cli(fabrika, capsys, c, "--izleme", str(w.id), "--set", str(s.id))
    assert kod == 0 and c.cagrilar == []


def test_cli_tur_beklemeyi_asmaz(fabrika, capsys):
    db = fabrika()
    _, _, (url,) = _cli_kur(db)
    c = _Cekici({url: URUN})
    kod, veri = _cli(fabrika, capsys, c)
    assert kod == 0 and c.cagrilar == []
    assert veri["taranan_urun"] == 1
