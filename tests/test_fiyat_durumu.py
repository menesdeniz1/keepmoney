"""T2 — fiyat durumu ve gerçek yaş her yüzde.

Kural ve metin TEK yerde (`servisler/urun.py`):
  • `fiyat_bayat_gun` — "N gün önceki fiyat"taki N, fiyatın OKUNDUĞU andan
    bu yana geçen tam 24 saatlik dilim sayısı (son kontrol günü karara
    girmez; bulgu 5); metni `fiyat_yasi_metni`.
  • `fiyat_durumu` — fiyat yok ya da kullanılamıyorsa NEDENİN kodu; metni
    `fiyat_durumu_metni` (`FIYAT_DURUMU_METNI`).
Web (API), CLI ve bot aynı metni servisten gösterir; burada üçü aynı veriyle
karşılaştırılır.
"""
from __future__ import annotations

import json
import typing
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, semalar
from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import Source, Watch
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import setler as set_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.zaman import utc_simdi
from tests.test_bayat_fiyat import ESKI, TAZE, _api_girisi, _izleme, _kullanici, _set


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


@pytest.fixture
def istemci(fabrika):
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


def _kaynak(durum, son_kontrol=datetime(2026, 12, 1, 9, 0)):
    return SimpleNamespace(durum=durum, son_kontrol=son_kontrol)


def _kaynak_durumu_yaz(db, w, durum: str) -> None:
    """İzlemenin ürününün (tek) kaynağına durum ve kontrol zamanı yazar."""
    k = db.query(Source).filter(Source.product_id == w.product_id).one()
    k.durum = durum
    k.son_kontrol = utc_simdi()
    db.commit()


# ─────────────────────────── yaş kuralı ───────────────────────────

# Bulgu 5 — N, okunduğu andan bu yana geçen TAM 24 saatlik dilim sayısı.
# 23:55 TR = 20:55 UTC; bakış anları naive UTC.
_OKUNDU = datetime(2026, 12, 2, 20, 55)


@pytest.mark.parametrize("gecen, beklenen", [
    (timedelta(minutes=10), None),             # 23:55 okundu, 00:05'te bakıldı
    (timedelta(hours=23, minutes=59), None),
    (timedelta(hours=24), 1),                  # tam 24 saat
    (timedelta(hours=30), 1),                  # worker kapalı, 30 saat
    (timedelta(hours=47), 1),
    (timedelta(hours=48), 2),
])
def test_fiyat_bayat_gun_tam_24_saatlik_dilim(gecen, beklenen):
    assert urun_svc.fiyat_bayat_gun(_OKUNDU, _OKUNDU + gecen) == beklenen


def test_fiyat_bayat_gun_gece_yarisi_takvim_gunu_saymaz():
    """23:55 TR'de okunan fiyat 00:05 TR'de (Türkiye günü değişti) taze."""
    from keepmoney.zaman import tr_gun

    bakis = _OKUNDU + timedelta(minutes=10)
    assert tr_gun(bakis) != tr_gun(_OKUNDU)
    assert urun_svc.fiyat_bayat_gun(_OKUNDU, bakis) is None


def test_fiyat_bayat_gun_bos_ve_metin():
    assert urun_svc.fiyat_bayat_gun(None, _OKUNDU) is None
    assert urun_svc.fiyat_yasi_metni(None) is None
    assert urun_svc.fiyat_yasi_metni(1) == "1 gün önceki fiyat"


def test_gece_yarisini_gecen_taze_fiyat_islenince_metinsiz(db):
    """Uçtan uca servis: okumadan 10 dk sonra (Türkiye günü değişmiş olsa
    da) `fiyat_yasini_isle` yaş metni yazmaz."""
    w = _izleme(db, "gece", okuma_once=timedelta(minutes=10),
                simdi=_OKUNDU + timedelta(minutes=10))
    urun_svc.fiyat_yasini_isle(db, [w.product], _OKUNDU + timedelta(minutes=10))
    assert w.product.fiyat_bayat_gun is None
    assert w.product.fiyat_yasi_metni is None


def test_worker_kapali_30_saat_once_okunan_bir_gun_once(db):
    """Son kontrol de fiyatla aynı anda kaldı (worker kapalı): 30 saat → 1."""
    simdi = utc_simdi()
    w = _izleme(db, "otuz", okuma_once=timedelta(hours=30), simdi=simdi)
    w.product.son_kontrol = simdi - timedelta(hours=30)
    db.commit()
    urun_svc.fiyat_yasini_isle(db, [w.product], simdi)
    assert w.product.fiyat_yasi_metni == "1 gün önceki fiyat"


def test_dun_okunan_fiyat_son_kontrol_de_dunse_bir_gun_once(db):
    """Worker kapalı: son kontrol de fiyatla aynı (dünkü) günde kaldı. B1'de
    metin yoktu (fiyat günü = son kontrol günü); T2'de "1 gün önceki fiyat"."""
    simdi = utc_simdi()
    w = _izleme(db, "dun", okuma_once=TAZE, simdi=simdi)
    w.product.son_kontrol = simdi - TAZE
    db.commit()

    urun_svc.fiyat_yasini_isle(db, [w.product], simdi)

    assert w.product.fiyat_bayat_gun == 1
    assert w.product.fiyat_yasi_metni == "1 gün önceki fiyat"
    assert w.product.fiyat_eski is False
    assert w.product.fiyat_durumu is None


# ─────────────────────────── fiyat durumu ───────────────────────────

@pytest.mark.parametrize("kaynaklar, kod", [
    ([], "bekliyor"),                                       # kaynaksız
    ([_kaynak("BEKLEMEDE", None)], "bekliyor"),             # hiç taranmadı
    ([_kaynak(None, None)], "bekliyor"),                    # durum boş
    ([_kaynak("BEKLEMEDE")], "bekliyor"),                   # teyit bekliyor
    ([_kaynak("STOKTA_YOK")], "stokta_yok"),
    ([_kaynak("ENGELLI")], "engelli"),
    ([_kaynak("OLU")], "olu"),
    ([_kaynak("HATA")], "hata"),
    ([_kaynak("OK")], "bilinmiyor"),           # okunuyor ama fiyat yok: sebep değil
    ([_kaynak("YENI_KOD")], "bilinmiyor"),     # tanınmayan kod
    # Birden çok kaynak: en son kontrol edilenin durumu.
    ([_kaynak("HATA", datetime(2026, 12, 1)), _kaynak("OLU", datetime(2026, 12, 2))],
     "olu"),
])
def test_fiyat_yokken_durum_kaynaktan(kaynaklar, kod):
    assert urun_svc.fiyat_durumu(None, False, kaynaklar) == kod
    assert urun_svc.fiyat_durumu_metni(kod) == urun_svc.FIYAT_DURUMU_METNI[kod]


def test_fiyat_varken_eski_ve_satin_alinamaz_durumlari():
    ok, stokta_yok = [_kaynak("OK")], [_kaynak("STOKTA_YOK")]
    assert urun_svc.fiyat_durumu(900.0, True, ok) == "eski"
    # Sıra `setler.uye_fiyati` ile aynı: eski, satın alınamazdan önce.
    assert urun_svc.fiyat_durumu(900.0, True, stokta_yok) == "eski"
    assert urun_svc.fiyat_durumu(900.0, False, stokta_yok) == "stokta_yok"
    assert urun_svc.fiyat_durumu(900.0, False, [_kaynak("ENGELLI")]) == "engelli"
    # Kullanılabilir fiyat → durum yok.
    assert urun_svc.fiyat_durumu(900.0, False, ok) is None
    assert urun_svc.fiyat_durumu(900.0, False, []) is None
    assert urun_svc.fiyat_durumu(900.0, False, [_kaynak("BEKLEMEDE")]) is None
    assert urun_svc.fiyat_durumu(900.0, False, stokta_yok + ok) is None
    assert urun_svc.fiyat_durumu_metni(None) is None


def test_metinler_mevcut_yuz_metinleriyle_ayni():
    """Karşılaştırma tablosunun bugüne kadarki metinleri (web
    `kaynakDurumu.ts`, CLI) korunur; tek yeni söz "fiyat eski"."""
    assert urun_svc.FIYAT_DURUMU_METNI == {
        "bekliyor": "bekliyor", "stokta_yok": "stokta yok",
        "engelli": "bot duvarı", "olu": "ölü link", "hata": "okuma hatası",
        "eski": "fiyat eski", "bilinmiyor": "fiyat bilinmiyor",
    }


def test_fiyat_durumu_literali_metin_anahtarlariyla_ayni():
    assert set(typing.get_args(semalar.FiyatDurumu)) == set(urun_svc.FIYAT_DURUMU_METNI)


def test_sema_yeni_alanlari_tasir():
    alanlar = semalar.UrunOzet.model_fields
    for ad in ("fiyat_eski", "fiyat_yasi_metni", "fiyat_durumu", "fiyat_durumu_metni"):
        assert ad in alanlar
    for ad in ("fiyat_durumu", "fiyat_durumu_metni", "fiyat_yasi_metni"):
        assert ad in semalar.KarsilastirmaSatiri.model_fields
    # Eski alanlar kalır (yalnızca ekleme).
    assert "fiyat_bayat_gun" in alanlar
    assert "fiyat_yok_sebebi" in semalar.KarsilastirmaSatiri.model_fields


# ─────────────────────────── liste ucu ───────────────────────────

def test_liste_kaynaklari_yuklemeden_detayla_ayni_durumu_verir(istemci, db):
    """`/api/izlemeler` kaynakları yüklemez; durum sorgudaki kaynak
    satırlarından hesaplanır ve detay ucuyla (yüklü kaynaklar) aynıdır."""
    b = _api_girisi(istemci)
    e = "api@ornek.com"
    engelli = _izleme(db, "engelli", fiyat=None, okuma_once=None, eposta=e)
    _kaynak_durumu_yaz(db, engelli, "ENGELLI")
    stokta_yok = _izleme(db, "stokta-yok", eposta=e)
    _kaynak_durumu_yaz(db, stokta_yok, "STOKTA_YOK")
    eski = _izleme(db, "eski", okuma_once=ESKI, eposta=e)
    taze = _izleme(db, "taze", okuma_once=timedelta(0), eposta=e)
    beklenen = {engelli.id: ("engelli", "bot duvarı", None),
                stokta_yok.id: ("stokta_yok", "stokta yok", False),
                eski.id: ("eski", "fiyat eski", True),
                taze.id: (None, None, False)}

    liste = {k["id"]: k["urun"] for k in istemci.get("/api/izlemeler", headers=b).json()}
    for i, (kod, metin, eski_mi) in beklenen.items():
        detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()["urun"]
        for urun in (liste[i], detay):
            assert (urun["fiyat_durumu"], urun["fiyat_durumu_metni"]) == (kod, metin), i
            # Fiyatlı okuması olmayan ürün eski sayılmaz (`fiyat_eski_mi`).
            assert urun["fiyat_eski"] is bool(eski_mi), i
    assert liste[taze.id]["fiyat_yasi_metni"] is None


def _liste_select_sayisi(istemci, db, b) -> int:
    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        y = istemci.get("/api/izlemeler", headers=b)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)
    assert y.status_code == 200
    return sum(1 for s in sorgular if s.lstrip().upper().startswith("SELECT"))


def test_liste_ucu_sorgu_sayisi_urun_ve_kaynak_sayisindan_bagimsiz(istemci, db):
    """Fiyat durumu kaynak bilgisini ister; ayrı ya da ürün başına bir kaynak
    sorgusu açılmaz (yaşın tek sorgusuna katılır). Sayı B1'deki sınırda."""
    b = _api_girisi(istemci)
    e = "api@ornek.com"
    ilk = _izleme(db, "ilk", eposta=e)
    tek = _liste_select_sayisi(istemci, db, b)

    for n in range(6):
        w = _izleme(db, f"u{n}", fiyat=None if n % 2 else 900.0, eposta=e)
        db.add(Source(product_id=w.product_id, url=f"https://ikinci.com/{n}",
                      host="ikinci.com", durum="ENGELLI", son_kontrol=utc_simdi()))
    db.add(Source(product_id=ilk.product_id, url="https://ikinci.com/ilk",
                  host="ikinci.com", durum="HATA"))
    db.commit()
    cok = _liste_select_sayisi(istemci, db, b)

    assert cok == tek
    # kullanıcı + izlemeler + ürünler + setler + fiyat yaşı/durumu
    assert cok <= 5


# ─────────────────── üç yüz, aynı metin ───────────────────

def _uc_yuz_verisi(db) -> dict[str, int]:
    """Hedefsiz izlemeler (hedef satırı "fiyat eski" demesin, durum tekrar
    edilmeden her yüzde görünsün)."""
    e = "api@ornek.com"
    eski = _izleme(db, "Eski", okuma_once=ESKI, hedef=None, eposta=e)
    dun = _izleme(db, "Dun", okuma_once=TAZE, hedef=None, eposta=e)
    engelli = _izleme(db, "Engelli", fiyat=None, okuma_once=None, hedef=None, eposta=e)
    _kaynak_durumu_yaz(db, engelli, "ENGELLI")
    bekliyor = _izleme(db, "Bekliyor", fiyat=None, okuma_once=None, hedef=None, eposta=e)
    k = db.query(Source).filter(Source.product_id == bekliyor.product_id).one()
    k.durum = "BEKLEMEDE"
    db.commit()
    return {"Eski": eski.id, "Dun": dun.id, "Engelli": engelli.id,
            "Bekliyor": bekliyor.id}


def test_api_cli_ve_bot_ayni_yas_ve_durum_metnini_gosterir(istemci, fabrika, db, capsys):
    b = _api_girisi(istemci)
    idler = _uc_yuz_verisi(db)

    api = {k["id"]: k["urun"] for k in istemci.get("/api/izlemeler", headers=b).json()}
    beklenen = {
        "Eski": (api[idler["Eski"]]["fiyat_yasi_metni"], "fiyat eski"),
        "Dun": ("1 gün önceki fiyat", None),
        "Engelli": (None, "bot duvarı"),
        "Bekliyor": (None, "bekliyor"),
    }
    assert beklenen["Eski"][0] and beklenen["Eski"][0].endswith(" gün önceki fiyat")
    for ad, (yas, durum) in beklenen.items():
        u = api[idler[ad]]
        assert (u["fiyat_yasi_metni"], u["fiyat_durumu_metni"]) == (yas, durum), ad

    # CLI --json: aynı alanlar, aynı değerler.
    assert cli.main(["liste", "--json"], oturum_fabrikasi=fabrika) == 0
    cli_json = {d["id"]: d["urun"] for d in json.loads(capsys.readouterr().out)}
    # CLI metin, bot `/liste` ve bot kartı: aynı metinler görünür.
    assert cli.main(["liste"], oturum_fabrikasi=fabrika) == 0
    cli_bloklari = capsys.readouterr().out.split("\n#")
    izlemeler = izleme_svc.izlemeler(db, _kullanici(db, "api@ornek.com"))
    bot_satirlari = kartlar.liste_metni(izlemeler).splitlines()

    for ad, (yas, durum) in beklenen.items():
        i = idler[ad]
        u = cli_json[i]
        assert (u["fiyat_yasi_metni"], u["fiyat_durumu_metni"]) == (yas, durum), ad
        cli_blok = next(x for x in cli_bloklari if f"{ad}\n" in x)
        bot_satiri = next(s for s in bot_satirlari if f"#{i} {ad}" in s)
        kart = kartlar.urun_karti(next(w for w in izlemeler if w.id == i), None, "")
        parcalar = [p for p in (yas, durum) if p]
        for metin in parcalar:
            assert metin in cli_blok, (ad, metin, cli_blok)
            assert metin in bot_satiri, (ad, metin, bot_satiri)
            assert metin in kart, (ad, metin, kart)
        if yas is None:
            for yuz in (cli_blok, bot_satiri, kart):
                assert "gün önceki fiyat" not in yuz, (ad, yuz)
    # Metin biçimi: CLI parantez içinde "; " ile, bot " · " ile.
    assert f"({beklenen['Eski'][0]}; fiyat eski)" in next(
        x for x in cli_bloklari if "Eski\n" in x)


def test_karsilastirma_fiyatsiz_uyede_listeyle_ayni_metin(db):
    """Set karşılaştırması da metni aynı kaynaktan alır."""
    idler = _uc_yuz_verisi(db)
    k = _kullanici(db, "api@ornek.com")
    s = _set(db, *(db.get(Watch, i) for i in idler.values()))
    satirlar = {r["izleme_id"]: r
                for r in set_svc.karsilastir(db, set_svc.getir(db, k, s.id))["uyeler"]}
    liste = {w.id: w.product for w in izleme_svc.izlemeler(db, k)}

    for ad in ("Engelli", "Bekliyor"):
        i = idler[ad]
        assert satirlar[i]["fiyat"] is None
        assert satirlar[i]["fiyat_durumu_metni"] == liste[i].fiyat_durumu_metni
        # Ham kod alanı korunur.
        assert satirlar[i]["fiyat_yok_sebebi"] == {"Engelli": "ENGELLI",
                                                  "Bekliyor": "BEKLEMEDE"}[ad]
    assert satirlar[idler["Dun"]]["fiyat_yasi_metni"] == "1 gün önceki fiyat"
