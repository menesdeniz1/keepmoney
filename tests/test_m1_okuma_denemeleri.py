"""M1 — okuma denemeleri ve tarama turları kalıcı kaydedilir.

- Denenen her kaynağa bir `okuma_denemeleri` satırı (yöntem, HTTP kodu,
  sebep, süre, tur). Geri çekilme / engel beklemesi yüzünden HİÇ istek
  atılmayan kaynak satır bırakmaz.
- Ürün tarayan her tura bir `tarama_turlari` satırı; boş tur yazılmaz.
  CLI `tara --izleme/--set` aynı yoldan geçer ve tetiği yazar.
- 90 günden eski denemeler ve turlar tur sonunda budanır.
- `durum --json` → `saglik_ozeti` (servis: `servisler/saglik.py`).
"""
from __future__ import annotations

import json
import time
from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, worker
from keepmoney.cekici import Cekim
from keepmoney.models import (
    OkumaDenemesi,
    Product,
    Source,
    TaramaTuru,
    User,
    Watch,
    WatchSet,
)
from keepmoney.servisler import saglik as saglik_svc
from keepmoney.throttle import HostThrottle
from keepmoney.worker import KAYIT_SAKLAMA_GUN, OKUMA_SEBEPLERI, TETIKLER, Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_worker import _gunduz, urun_sayfasi  # noqa: F401

GUN = timedelta(days=1)
SAAT = timedelta(hours=1)

URUN = urun_sayfasi("100")
FIYATSIZ = ("<html><head><title>Ürün sayfası</title></head>"
            "<body><h1>Ürün sayfası</h1><p>Açıklama</p></body></html>")


class Cekici:
    """URL → `Cekim`. Gerçek ağa çıkmaz; `yavas` URL'de çekim ~30 ms sürer
    (süre ölçümü sınansın)."""

    def __init__(self, yanitlar: dict[str, Cekim], yavas: str | None = None):
        self.yanitlar = yanitlar
        self.yavas = yavas
        self.cagrilar: list[str] = []

    def cek(self, url, kural=None):
        self.cagrilar.append(url)
        if url == self.yavas:
            # 30 ms yetmiyordu: Windows'ta `monotonic` ~15,6 ms adımlarla
            # ilerler, 30 ms'lik uyku 15 ms ölçülebiliyor ve `sure_ms >= 25`
            # beklentisi ara sıra düşüyordu (400 ölçümde 27 kez).
            time.sleep(0.08)
        return self.yanitlar[url]

    def kapat(self):
        pass


def _ok(html=URUN, yontem="requests"):
    return Cekim(html=html, http_kodu=200, yontem=yontem)


@pytest.fixture
def db_uretim(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def _kullanici(db, eposta="a@x.com"):
    u = db.query(User).filter(User.email == eposta).one_or_none()
    if u is None:
        u = User(email=eposta, password_hash="x")
        db.add(u)
        db.commit()
    return u


def _urun(db, ad: str, kaynaklar: list[dict], izle: bool = True):
    """Ürün + kaynaklar (`{"url":..., "host":..., ...}`) + aktif izleme."""
    p = Product(ad=ad, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    ks = [Source(product_id=p.id, **k) for k in kaynaklar]
    db.add_all(ks)
    w = None
    if izle:
        w = Watch(user_id=_kullanici(db).id, product_id=p.id)
        db.add(w)
    db.commit()
    return p, ks, w


def _k(host: str, **alanlar) -> dict:
    return {"url": f"https://{host}/urun", "host": host, **alanlar}


def _denemeler(db) -> dict[str, OkumaDenemesi]:
    """host → deneme (testlerde her host tek deneme alır)."""
    satirlar = (db.query(OkumaDenemesi, Source.host)
                .join(Source, Source.id == OkumaDenemesi.source_id).all())
    sonuc = {}
    for d, host in satirlar:
        assert host not in sonuc, f"{host} iki deneme aldı"
        sonuc[host] = d
    return sonuc


# ─────────────────────────── yazım ───────────────────────────

def test_tur_her_denemeye_ve_tura_bir_satir_yazar(db_uretim, monkeypatch):
    db = db_uretim
    p1, _, _ = _urun(db, "Bir", [_k("iyi.com"), _k("fiyatsiz.com")])
    _urun(db, "İki", [_k("engelli.com"), _k("bes.com"), _k("ag.com"),
                      _k("robots.com"),
                      # Engel beklemesinde: istek atılmaz → satır YOK.
                      _k("bekleyen.com", durum="ENGELLI", hata_serisi=3,
                         son_kontrol=utc_simdi() - SAAT)])
    c = Cekici({
        "https://iyi.com/urun": _ok(),
        "https://fiyatsiz.com/urun": _ok(FIYATSIZ, yontem="playwright"),
        "https://engelli.com/urun": Cekim(html="Forbidden", http_kodu=403,
                                          yontem="requests"),
        "https://bes.com/urun": Cekim(html="<h1>Hata</h1>", http_kodu=503,
                                      yontem="requests"),
        "https://ag.com/urun": Cekim(hata="ConnectionError", yontem="playwright"),
    }, yavas="https://iyi.com/urun")
    t = Tarayici(db, c, HostThrottle(min_gap=0))
    gercek = t.robots.izin_var_mi
    monkeypatch.setattr(t.robots, "izin_var_mi",
                        lambda url: "robots.com" not in url and gercek(url))

    baslangic = utc_simdi()
    sonuc = t.tur_calistir()

    assert "https://bekleyen.com/urun" not in c.cagrilar
    d = _denemeler(db)
    assert set(d) == {"iyi.com", "fiyatsiz.com", "engelli.com", "bes.com",
                      "ag.com", "robots.com"}
    ozet = {h: (x.sebep, x.yontem, x.http_kodu) for h, x in d.items()}
    assert ozet == {
        "iyi.com": ("ok", "requests", 200),
        "fiyatsiz.com": ("fiyat-yok", "playwright", 200),
        "engelli.com": ("engelli", "requests", 403),
        "bes.com": ("sunucu-hatasi", "requests", 503),
        "ag.com": ("hata", "playwright", None),
        "robots.com": ("robots", None, None),       # istek atılmadı
    }
    assert all(x.sebep in OKUMA_SEBEPLERI for x in d.values())
    # Süre: çekilen her kaynakta dolu; robots reddinde çekim yok.
    assert d["robots.com"].sure_ms is None
    assert all(d[h].sure_ms is not None and d[h].sure_ms >= 0
               for h in ozet if h != "robots.com")
    assert d["iyi.com"].sure_ms >= 25

    tur = db.query(TaramaTuru).one()
    assert tur.tetik == "tur"
    assert baslangic <= tur.baslangic <= tur.bitis <= utc_simdi()
    assert all(x.tur_id == tur.id for x in d.values())
    assert all(baslangic <= x.ts <= tur.bitis for x in d.values())
    assert (tur.taranan_urun, tur.okunan_kaynak, tur.basarisiz_kaynak,
            tur.ertelenen_kaynak, tur.fiyat_degisen, tur.uretilen_uyari,
            tur.hata_sayisi) == (
        sonuc.taranan_urun, sonuc.okunan_kaynak, sonuc.basarisiz_kaynak,
        sonuc.ertelenen_kaynak, sonuc.fiyat_degisen, sonuc.uretilen_uyari,
        len(sonuc.hatalar))
    assert (sonuc.taranan_urun, sonuc.okunan_kaynak, sonuc.basarisiz_kaynak,
            sonuc.ertelenen_kaynak, sonuc.fiyat_degisen) == (2, 6, 5, 1, 1)
    db.refresh(p1)
    assert p1.guncel_fiyat == 100.0              # tarama davranışı değişmedi


def test_beklemede_okuma_reddedildi_yerine_alt_sebebiyle_yazilir(db_uretim):
    """Fiyat sıçradı → ikinci okuma teyidi (`beklemede`): domain sağlığı
    "reddedildi" görür, deneme satırı alt sebebi."""
    db = db_uretim
    p, (k,), _ = _urun(db, "Sıçrayan", [_k("sicra.com", son_fiyat=1000.0,
                                               durum="OK")])
    t = Tarayici(db, Cekici({k.url: _ok(urun_sayfasi("100"))}),
                 HostThrottle(min_gap=0))
    t.urun_tara(p)
    d = _denemeler(db)["sicra.com"]
    assert d.sebep == "beklemede"
    assert d.tur_id is None                       # tur dışı tarama


def test_host_geri_cekilmesinde_satir_yazilmaz(db_uretim):
    db = db_uretim
    _p, (k,), _ = _urun(db, "Ceza", [_k("ceza.com")])
    th = HostThrottle(min_gap=0)
    th.cezalandir("ceza.com")
    c = Cekici({k.url: _ok()})
    sonuc = Tarayici(db, c, th).tur_calistir()
    assert c.cagrilar == [] and sonuc.ertelenen_kaynak == 1
    assert db.query(OkumaDenemesi).count() == 0
    # Ürün yine de tarandı (kiralandı): tur satırı var, denemesi yok.
    assert db.query(TaramaTuru).one().ertelenen_kaynak == 1


def test_bos_tur_satir_yazmaz(db_uretim):
    db = db_uretim
    # İzlenmeyen ürün seçilmez; izlenen ürünün sırası gelmemiş.
    _urun(db, "İzlenmeyen", [_k("a.com")], izle=False)
    p, _, _ = _urun(db, "Sırası gelmemiş", [_k("b.com")])
    p.sonraki_kontrol = utc_simdi() + SAAT
    db.commit()
    c = Cekici({})
    sonuc = Tarayici(db, c, HostThrottle(min_gap=0)).tur_calistir()
    assert sonuc.taranan_urun == 0 and c.cagrilar == []
    assert db.query(TaramaTuru).count() == 0
    assert db.query(OkumaDenemesi).count() == 0


def test_kirasi_alinamayan_urun_tur_satiri_acmaz(db_uretim):
    db = db_uretim
    p, _, _ = _urun(db, "Kirada", [_k("a.com")])
    p.kira_bitis = utc_simdi() + SAAT            # başka bir worker'da
    db.commit()
    t = Tarayici(db, Cekici({}), HostThrottle(min_gap=0))
    sonuc = t.tur_calistir()
    assert sonuc.taranan_urun == 0
    assert db.query(TaramaTuru).count() == 0


def test_hatali_urunde_tur_satiri_kalir_ve_tur_surer(db_uretim, monkeypatch):
    """Ürün taraması patlayıp geri alınsa da tur satırı (ayrı işlemde
    açıldı) durur; hata sayısı yazılır. Patlayan ürünün denemesi ürünün
    işlemiyle birlikte geri alınır (domain sağlığı gibi)."""
    db = db_uretim
    patlak, _, _ = _urun(db, "Patlak", [_k("patlak.com")])
    patlak_id = patlak.id
    _urun(db, "Sağlam", [_k("saglam.com")])
    c = Cekici({"https://patlak.com/urun": _ok(), "https://saglam.com/urun": _ok()})
    t = Tarayici(db, c, HostThrottle(min_gap=0))
    gercek = t._okuma_gecmisi

    def patlat(urun_id):
        if urun_id == patlak_id:
            raise RuntimeError("bozuk geçmiş")
        return gercek(urun_id)

    monkeypatch.setattr(t, "_okuma_gecmisi", patlat)
    sonuc = t.tur_calistir()
    assert len(sonuc.hatalar) == 1
    tur = db.query(TaramaTuru).one()
    assert tur.hata_sayisi == 1 and tur.bitis is not None
    assert set(_denemeler(db)) == {"saglam.com"}


def test_tur_kaydi_yazilamazsa_tarama_surer(db_uretim, monkeypatch):
    db = db_uretim
    p, _, _ = _urun(db, "Bir", [_k("iyi.com")])
    t = Tarayici(db, Cekici({"https://iyi.com/urun": _ok()}), HostThrottle(min_gap=0))

    def bozuk_tur(**_):
        raise RuntimeError("tablo yok")

    # `_turu_ac` hatayı yutar; tur kaydsız sürer.
    monkeypatch.setattr(worker, "TaramaTuru", bozuk_tur)
    sonuc = t.tur_calistir()
    assert sonuc.taranan_urun == 1 and not sonuc.hatalar
    db.refresh(p)
    assert p.guncel_fiyat == 100.0
    assert db.query(TaramaTuru).count() == 0
    assert db.query(OkumaDenemesi).one().tur_id is None


def test_bilinmeyen_tetik_reddedilir(db_uretim):
    t = Tarayici(db_uretim, Cekici({}), HostThrottle(min_gap=0))
    assert set(TETIKLER) == {"tur", "izleme", "set", "gunluk"}
    with pytest.raises(ValueError), t.tarama_turu("elle", None):
        pass


# ─────────────────────────── CLI ───────────────────────────

@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


def _cli(fabrika, capsys, *argv, cekici=None):
    kod = cli.main([*argv, "--json"], oturum_fabrikasi=fabrika,
                   cekici_fabrikasi=lambda: cekici)
    return kod, json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("kip", ["izleme", "set", "tur", "ikisi"])
def test_cli_tara_tetigi_dogru_yazar(fabrika, capsys, kip):
    db = fabrika()
    _p, (k,), w = _urun(db, "SSD", [_k("magaza.com")])
    s = WatchSet(user_id=w.user_id, ad="Masa")
    s.watches.append(w)
    db.add(s)
    db.commit()
    argv = {"izleme": ["--izleme", str(w.id)],
            "set": ["--set", str(s.id)],
            "tur": [],
            "ikisi": ["--izleme", str(w.id), "--set", str(s.id)]}[kip]
    c = Cekici({k.url: _ok()})
    kod, veri = _cli(fabrika, capsys, "tara", *argv, cekici=c)
    assert kod == 0 and veri["taranan_urun"] == 1

    db = fabrika()
    tur = db.query(TaramaTuru).one()
    assert tur.tetik == {"izleme": "izleme", "set": "set", "tur": "tur",
                         "ikisi": "set"}[kip]
    assert (tur.taranan_urun, tur.okunan_kaynak) == (1, 1)
    deneme = db.query(OkumaDenemesi).one()
    assert (deneme.tur_id, deneme.sebep) == (tur.id, "ok")


def test_cli_kiradaki_urunde_tur_satiri_yok(fabrika, capsys):
    db = fabrika()
    p, (k,), w = _urun(db, "SSD", [_k("magaza.com")])
    p.kira_bitis = utc_simdi() + SAAT
    db.commit()
    kod, veri = _cli(fabrika, capsys, "tara", "--izleme", str(w.id),
                     cekici=Cekici({k.url: _ok()}))
    assert kod == 0 and veri["kirada"]
    assert fabrika().query(TaramaTuru).count() == 0


# ─────────────────────────── budama ───────────────────────────

def test_doksan_gunden_eski_kayitlar_budanir(db_uretim):
    db = db_uretim
    _p, (k,), _ = _urun(db, "Bir", [_k("iyi.com")])
    simdi = utc_simdi()
    eski = simdi - timedelta(days=KAYIT_SAKLAMA_GUN, hours=1)
    yeni = simdi - timedelta(days=KAYIT_SAKLAMA_GUN - 1)
    eski_tur = TaramaTuru(tetik="tur", baslangic=eski, bitis=eski)
    yeni_tur = TaramaTuru(tetik="izleme", baslangic=yeni, bitis=yeni)
    # Sınırı aşan tur: 90 günden eski başladı, denemesi sınırın içinde.
    sinirdaki_tur = TaramaTuru(tetik="tur", baslangic=eski, bitis=yeni)
    db.add_all([eski_tur, yeni_tur, sinirdaki_tur])
    db.flush()
    db.add_all([
        OkumaDenemesi(source_id=k.id, tur_id=eski_tur.id, ts=eski, sebep="ok"),
        OkumaDenemesi(source_id=k.id, tur_id=yeni_tur.id, ts=yeni, sebep="engelli"),
        OkumaDenemesi(source_id=k.id, tur_id=sinirdaki_tur.id, ts=yeni, sebep="hata"),
    ])
    db.commit()
    yeni_tur_id = yeni_tur.id

    Tarayici(db, Cekici({k.url: _ok()}), HostThrottle(min_gap=0)).tur_calistir()

    kalan = sorted((d.sebep, d.tur_id) for d in db.query(OkumaDenemesi))
    # Bu turun denemesi (ok) + yeni deneme; sınırdaki turun denemesi kaldı,
    # bağı koptu (ON DELETE SET NULL).
    bu_tur = db.query(TaramaTuru).filter(TaramaTuru.baslangic >= simdi).one()
    assert kalan == sorted([("engelli", yeni_tur_id), ("hata", None),
                            ("ok", bu_tur.id)])
    assert {t.id for t in db.query(TaramaTuru)} == {yeni_tur_id, bu_tur.id}


def test_bos_turda_budama_calismaz_ama_veri_durur(db_uretim):
    """Budama ürün tarayan turun sonunda koşar; boş tur hiçbir şeye dokunmaz."""
    db = db_uretim
    _p, (k,), _ = _urun(db, "Bir", [_k("iyi.com")], izle=False)
    eski = utc_simdi() - timedelta(days=KAYIT_SAKLAMA_GUN + 5)
    db.add(OkumaDenemesi(source_id=k.id, ts=eski, sebep="ok"))
    db.commit()
    Tarayici(db, Cekici({}), HostThrottle(min_gap=0)).tur_calistir()
    assert db.query(OkumaDenemesi).count() == 1


def test_kaynak_silinince_denemeleri_gider(db_uretim):
    db = db_uretim
    _p, (k, diger), _ = _urun(db, "Bir", [_k("iyi.com"), _k("diger.com")])
    for kaynak in (k, diger):
        db.add(OkumaDenemesi(source_id=kaynak.id, ts=utc_simdi(), sebep="ok"))
    db.commit()
    diger_id = diger.id
    db.delete(k)
    db.commit()
    assert [d.source_id for d in db.query(OkumaDenemesi)] == [diger_id]


# ─────────────────────────── sağlık özeti ───────────────────────────

def _deneme_yaz(db, kaynak, sebep, once: timedelta):
    db.add(OkumaDenemesi(source_id=kaynak.id, ts=utc_simdi() - once,
                         sebep=sebep, yontem="requests"))


def _saglik_verisi(db):
    _, (a1, a2), _ = _urun(db, "A", [_k("a.com"), {"url": "https://a.com/iki",
                                                    "host": "a.com"}])
    _, (b,), _ = _urun(db, "B", [_k("b.com")])
    _, (c,), _ = _urun(db, "C", [_k("c.com")])
    # a.com: iki kaynak, 7 günde 4 deneme (3 başarılı: ok, stok_yok, beklemede).
    _deneme_yaz(db, a1, "ok", 2 * SAAT)
    _deneme_yaz(db, a2, "stok_yok", GUN)
    _deneme_yaz(db, a1, "beklemede", 3 * GUN)
    _deneme_yaz(db, a2, "fiyat-yok", 4 * GUN)
    # b.com: 7 günde yalnızca hata; son başarı 20 gün önce (pencere dışı).
    _deneme_yaz(db, b, "engelli", SAAT)
    _deneme_yaz(db, b, "engelli", 2 * GUN)
    _deneme_yaz(db, b, "hata", 3 * GUN)
    _deneme_yaz(db, b, "ok", 20 * GUN)
    # c.com: yalnızca pencere dışında deneme → özette yok.
    _deneme_yaz(db, c, "ok", 8 * GUN)
    db.commit()


def test_saglik_ozeti_servis(db_uretim):
    db = db_uretim
    _saglik_verisi(db)
    ozet = saglik_svc.saglik_ozeti(db)
    assert ozet["pencere_gun"] == 7
    hostlar = {h["host"]: h for h in ozet["hostlar"]}
    assert [h["host"] for h in ozet["hostlar"]] == ["b.com", "a.com"]  # sorunlu önce
    a, b = hostlar["a.com"], hostlar["b.com"]
    assert (a["deneme"], a["basarili"], a["basari_orani"]) == (4, 3, 0.75)
    assert (a["en_sik_hata"], a["en_sik_hata_sayisi"]) == ("fiyat-yok", 1)
    assert abs(a["son_basarili_okuma"] - (utc_simdi() - 2 * SAAT)) < timedelta(minutes=1)
    assert (b["deneme"], b["basarili"], b["basari_orani"]) == (3, 0, 0.0)
    assert (b["en_sik_hata"], b["en_sik_hata_sayisi"]) == ("engelli", 2)
    assert abs(b["son_basarili_okuma"] - (utc_simdi() - 20 * GUN)) < timedelta(minutes=1)


def test_saglik_ozeti_bos(db_uretim):
    assert saglik_svc.saglik_ozeti(db_uretim) == {"pencere_gun": 7, "hostlar": []}


def test_durum_json_saglik_ozeti(fabrika, capsys):
    db = fabrika()
    _saglik_verisi(db)
    # İkinci kullanıcı: özet hesaba göre süzülmez (kurulum geneli).
    _kullanici(db, "b@x.com")
    kod, veri = _cli(fabrika, capsys, "durum")
    assert kod == 0
    ozet = veri["saglik_ozeti"]
    assert ozet["pencere_gun"] == 7
    assert [h["host"] for h in ozet["hostlar"]] == ["b.com", "a.com"]
    a = ozet["hostlar"][1]
    assert set(a) == {"host", "deneme", "basarili", "basari_orani",
                      "son_basarili_okuma", "en_sik_hata", "en_sik_hata_sayisi"}
    assert (a["deneme"], a["basarili"], a["basari_orani"],
            a["en_sik_hata"], a["en_sik_hata_sayisi"]) == (4, 3, 0.75, "fiyat-yok", 1)
    assert isinstance(a["son_basarili_okuma"], str)
    assert ozet["hostlar"][0]["en_sik_hata"] == "engelli"


def test_durum_metni_saglik_satirlari(fabrika, capsys):
    db = fabrika()
    _saglik_verisi(db)
    kod = cli.main(["durum"], oturum_fabrikasi=fabrika)
    metin = capsys.readouterr().out
    assert kod == 0
    assert "Okuma sağlığı (7 gün):" in metin
    assert "b.com: %0 başarı (3 deneme)" in metin
    assert "en sık hata: engelli (2)" in metin
    assert "a.com: %75 başarı (4 deneme)" in metin


def test_durum_metni_denemesiz(fabrika, capsys):
    kod = cli.main(["durum"], oturum_fabrikasi=fabrika)
    assert kod == 0
    assert "Okuma sağlığı (7 gün): deneme yok" in capsys.readouterr().out


# ─────────────────────────── çöken okuma ───────────────────────────

def test_ayiklayici_cokunce_coktu_satiri_yazilir_ve_basarisiz_sayilir(
        db_uretim, monkeypatch):
    """İstek atıldıktan sonra `kaynak_oku` çökerse (ayıklayıcı istisnası)
    deneme `coktu` sebebiyle yazılır; yöntem/kod/süre bu noktada bilinmez.
    Domain sağlığı ve hata serisi eskisi gibi kalır (davranış değişmedi)."""
    from keepmoney import ayikla
    from keepmoney.models import DomainHealth

    db = db_uretim
    _p, (k,), _ = _urun(db, "Çöken", [_k("coken.com")])

    def patla(*a, **kw):
        raise RuntimeError("ayıklayıcı bozuk")

    monkeypatch.setattr(ayikla, "cikar", patla)
    c = Cekici({k.url: _ok()})
    sonuc = Tarayici(db, c, HostThrottle(min_gap=0)).tur_calistir()

    assert c.cagrilar == [k.url]
    assert sonuc.basarisiz_kaynak == 1 and sonuc.hatalar
    d = _denemeler(db)["coken.com"]
    assert d.sebep == "coktu" and "coktu" in OKUMA_SEBEPLERI
    assert (d.yontem, d.http_kodu, d.sure_ms) == (None, None, None)
    assert d.tur_id == db.query(TaramaTuru).one().id
    db.refresh(k)
    assert k.hata_serisi == 1
    assert db.query(DomainHealth).count() == 0      # bu dal eskisi gibi yazmaz

    h = saglik_svc.saglik_ozeti(db)["hostlar"][0]
    assert (h["host"], h["deneme"], h["basarili"], h["basari_orani"]) == (
        "coken.com", 1, 0, 0.0)
    assert (h["en_sik_hata"], h["son_basarili_okuma"]) == ("coktu", None)


def test_saglik_ozeti_teklif_yok_basarili_sayilir(db_uretim):
    """K84 — `teklif-yok` (sayfa sağlam, öne çıkan teklif yok) worker'da
    başarılı okumadır; sağlık özeti de hata saymaz."""
    db = db_uretim
    _, (a,), _ = _urun(db, "A", [_k("a.com")])
    _deneme_yaz(db, a, "teklif-yok", SAAT)
    _deneme_yaz(db, a, "fiyat-yok", GUN)
    db.commit()
    [h] = saglik_svc.saglik_ozeti(db)["hostlar"]
    assert (h["deneme"], h["basarili"]) == (2, 1)
    assert h["en_sik_hata"] == "fiyat-yok"
    assert abs(h["son_basarili_okuma"] - (utc_simdi() - SAAT)) < timedelta(minutes=1)
