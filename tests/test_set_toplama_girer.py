"""T3 — set üyesi toplama giriyor mu, girmiyorsa neden?

Kural TEK yerde (`servisler/setler.py`): `uye_fiyati` ile aynı karar
adımlarından üye satırına `toplama_girer` ve `disarida_sebebi`
(`eski_fiyat` | `fiyat_yok` | `satin_alinamaz`) türetilir; insan metni
`disarida_metni` (`setler.DISARIDA_METNI`). Karşılaştırma satırında
`hedefte` DEĞİŞMEZ (K79): toplama girmeyen üyede sebep yanında gösterilir.
Web (API) ve CLI aynı metni servisten gösterir. Bot set göstermez (yalnızca
SET_HEDEF uyarısı; o uyarı yalnızca bütün üyeler toplama girince yazılır).
"""
from __future__ import annotations

import json
import typing

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, semalar
from keepmoney.api.app import uygulama_olustur
from keepmoney.db import get_db
from keepmoney.models import Source, Watch
from keepmoney.servisler import setler as set_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.zaman import utc_simdi
from tests.test_bayat_fiyat import ESKI, TAZE, _api_girisi, _izleme, _kullanici, _set

EPOSTA = "api@ornek.com"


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


def _stokta_yok_yap(db, w: Watch) -> None:
    k = db.query(Source).filter(Source.product_id == w.product_id).one()
    k.durum = "STOKTA_YOK"
    k.son_kontrol = utc_simdi()
    db.commit()


def _karisik_uyeler(db, eposta: str = EPOSTA) -> dict[str, Watch]:
    """Her dalı içeren üyeler. Fiyatlar hedefin (1000) altında: STOKTA_YOK
    üye `hedefte` iken toplama girmez (eski çelişki)."""
    uyeler = {
        "taze": _izleme(db, "Taze", fiyat=900.0, okuma_once=TAZE, eposta=eposta),
        "ekli": _izleme(db, "Ekli", fiyat=400.0, okuma_once=TAZE, eposta=eposta,
                        ek_maliyet=49.9),
        "eski": _izleme(db, "Eski", fiyat=800.0, okuma_once=ESKI, eposta=eposta),
        "fiyatsiz": _izleme(db, "Fiyatsiz", fiyat=None, okuma_once=None, eposta=eposta),
        "stoksuz": _izleme(db, "Stoksuz", fiyat=700.0, okuma_once=TAZE, eposta=eposta),
        "kilitli": _izleme(db, "Kilitli", fiyat=None, okuma_once=None, eposta=eposta,
                           kilitli=True, kilitli_fiyat=1299.9),
        "kilitli_fiyatsiz": _izleme(db, "KilitliFiyatsiz", fiyat=600.0,
                                    okuma_once=TAZE, eposta=eposta, kilitli=True),
    }
    _stokta_yok_yap(db, uyeler["stoksuz"])
    return uyeler


BEKLENEN_SEBEP = {
    "taze": None,
    "ekli": None,
    "eski": "eski_fiyat",
    "fiyatsiz": "fiyat_yok",
    "stoksuz": "satin_alinamaz",
    "kilitli": None,
    "kilitli_fiyatsiz": "fiyat_yok",
}

BEKLENEN_METIN = {
    None: None,
    "eski_fiyat": "fiyat eski, toplama girmiyor",
    "fiyat_yok": "fiyat yok, toplama girmiyor",
    "satin_alinamaz": "satın alınamıyor, toplama girmiyor",
    "duraklatildi": "duraklatıldı, toplama girmiyor",
}


# ─────────────────────────── metin ───────────────────────────

def test_disarida_metinleri_tek_yerde_ve_sema_literaliyle_ayni():
    assert {k: v for k, v in BEKLENEN_METIN.items() if k} == set_svc.DISARIDA_METNI
    assert set(typing.get_args(semalar.DisaridaSebebi)) == set(set_svc.DISARIDA_METNI)
    assert set_svc.disarida_metni(None) is None
    for kod, metin in set_svc.DISARIDA_METNI.items():
        assert set_svc.disarida_metni(kod) == metin


# ─────────────────────────── servis ───────────────────────────

def test_ozet_uye_satiri_toplama_girer_ve_disarida_sebebi(db):
    uyeler = _karisik_uyeler(db)
    s = _set(db, *uyeler.values())
    satirlar = {u["izleme_id"]: u for u in set_svc.ozet(db, s)["uyeler"]}

    for ad, w in uyeler.items():
        u = satirlar[w.id]
        sebep = BEKLENEN_SEBEP[ad]
        assert u["toplama_girer"] is (sebep is None), ad
        assert u["disarida_sebebi"] == sebep, ad
        assert u["disarida_metni"] == BEKLENEN_METIN[sebep], ad
    # Mevcut alanlar değişmez: eski ve stoksuz üyenin fiyatı yine görünür.
    assert satirlar[uyeler["eski"].id]["fiyat"] == 800.0
    assert satirlar[uyeler["stoksuz"].id]["fiyat"] == 700.0


def test_karsilastirma_satiri_sebep_tasir_hedefte_degismez(db):
    uyeler = _karisik_uyeler(db)
    k = _kullanici(db, EPOSTA)
    s = _set(db, *uyeler.values())
    satirlar = {r["izleme_id"]: r
                for r in set_svc.karsilastir(db, set_svc.getir(db, k, s.id))["uyeler"]}

    for ad, w in uyeler.items():
        r = satirlar[w.id]
        sebep = BEKLENEN_SEBEP[ad]
        assert r["toplama_girer"] is (sebep is None), ad
        assert r["disarida_sebebi"] == sebep, ad
        assert r["disarida_metni"] == BEKLENEN_METIN[sebep], ad
    # K79 — STOKTA_YOK üyede `hedefte` (fiyat hedefin altında) True KALIR;
    # toplama girmediği sebebiyle birlikte söylenir.
    stoksuz = satirlar[uyeler["stoksuz"].id]
    assert (stoksuz["hedefte"], stoksuz["toplama_girer"],
            stoksuz["disarida_sebebi"]) == (True, False, "satin_alinamaz")


@pytest.mark.parametrize("secim", [
    ("taze", "ekli", "kilitli"),                       # hepsi giriyor
    ("taze", "eski", "fiyatsiz"),
    ("ekli", "stoksuz", "kilitli", "kilitli_fiyatsiz"),
    tuple(BEKLENEN_SEBEP),                              # hepsi
    ("eski", "fiyatsiz", "stoksuz"),                   # hiçbiri girmiyor
])
def test_toplama_girenlerin_kurus_toplami_ozet_toplamina_esit(db, secim):
    """Değişmez kural (K78): `toplama_girer` üyelerin etkin fiyatları
    (ek maliyet dahil; kilitlide kilitli fiyat) kuruşla toplanınca özet
    toplamını verir; girmeyenler `eksik_uye`yi."""
    uyeler = _karisik_uyeler(db)
    s = _set(db, *(uyeler[ad] for ad in secim))
    oz = set_svc.ozet(db, s)

    girenler = [u for u in oz["uyeler"] if u["toplama_girer"]]
    assert set_svc.kurusla_topla(u["fiyat"] for u in girenler) == oz["toplam"]
    assert len(oz["uyeler"]) - len(girenler) == oz["eksik_uye"]


def test_disarida_sebebi_uye_fiyati_none_ile_tutarli(db):
    """Sebep dolu ⇔ `uye_fiyati(w) is None`; giren üyede satırdaki fiyat
    `uye_fiyati`'nın kendisi."""
    uyeler = _karisik_uyeler(db)
    s = _set(db, *uyeler.values())
    satirlar = {u["izleme_id"]: u for u in set_svc.ozet(db, s)["uyeler"]}

    for ad, w in uyeler.items():
        u = satirlar[w.id]
        fiyat = set_svc.uye_fiyati(w)
        assert (u["disarida_sebebi"] is not None) is (fiyat is None), ad
        assert u["toplama_girer"] is (fiyat is not None), ad
        if fiyat is not None:
            assert u["fiyat"] == fiyat, ad


def test_uye_fiyati_yas_islenmeden_yine_yukselir(db):
    """Tek iç fonksiyon `uye_fiyati`'nın kapısını korur: yaş yazılmamışsa
    sessizce taze sayılmaz."""
    w = _izleme(db, "Yassiz", okuma_once=TAZE)
    with pytest.raises(urun_svc.FiyatYasiBilinmiyor):
        set_svc.uye_fiyati(w)


# ─────────────────────────── yüzler ───────────────────────────

def test_sema_yeni_alanlari_tasir():
    for model in (semalar.SetUyesi, semalar.KarsilastirmaSatiri):
        alanlar = model.model_fields
        for ad in ("toplama_girer", "disarida_sebebi", "disarida_metni"):
            assert ad in alanlar, (model.__name__, ad)


def test_api_ve_cli_ayni_sebep_metnini_gosterir(istemci, fabrika, db, capsys):
    b = _api_girisi(istemci)
    uyeler = _karisik_uyeler(db)
    s = _set(db, *uyeler.values())
    idler = {ad: w.id for ad, w in uyeler.items()}
    ad_of = {w.id: w.product.ad for w in uyeler.values()}

    api_setler = istemci.get("/api/setler", headers=b).json()
    api_uye = {u["izleme_id"]: u for u in api_setler[0]["uyeler"]}
    api_tek = {u["izleme_id"]: u
               for u in istemci.get(f"/api/setler/{s.id}", headers=b).json()["uyeler"]}
    api_kars = {r["izleme_id"]: r for r in istemci.get(
        f"/api/setler/{s.id}/karsilastir", headers=b).json()["uyeler"]}

    assert cli.main(["setler", "--json"], oturum_fabrikasi=fabrika) == 0
    cli_uye = {u["izleme_id"]: u for u in json.loads(capsys.readouterr().out)[0]["uyeler"]}
    assert cli.main(["karsilastir", str(s.id), "--json"], oturum_fabrikasi=fabrika) == 0
    cli_kars = {r["izleme_id"]: r for r in json.loads(capsys.readouterr().out)["uyeler"]}
    assert cli.main(["setler"], oturum_fabrikasi=fabrika) == 0
    setler_metin = capsys.readouterr().out.splitlines()
    assert cli.main(["karsilastir", str(s.id)], oturum_fabrikasi=fabrika) == 0
    kars_bloklar = capsys.readouterr().out.split("\n#")

    for ad, i in idler.items():
        sebep = BEKLENEN_SEBEP[ad]
        metin = BEKLENEN_METIN[sebep]
        for kaynak in (api_uye, api_tek, api_kars, cli_uye, cli_kars):
            r = kaynak[i]
            assert (r["toplama_girer"], r["disarida_sebebi"], r["disarida_metni"]) == (
                sebep is None, sebep, metin), ad
        satir = next(x for x in setler_metin if f"#{i} {ad_of[i]}:" in x)
        blok = next(x for x in kars_bloklar if x.startswith(f"{i} "))
        if metin is None:
            assert "toplama girmiyor" not in satir, satir
            assert "toplama girmiyor" not in blok, blok
        else:
            assert metin in satir, satir
            assert metin in blok, blok
    # K79 — CLI karşılaştırma: STOKTA_YOK üyede "hedefte" ile sebep yan yana.
    stoksuz = next(x for x in kars_bloklar if x.startswith(f"{idler['stoksuz']} "))
    assert "hedefte · satın alınamıyor, toplama girmiyor" in stoksuz


# ─────────────────── başlık özeti (bulgu 4) ───────────────────

def test_disarida_ozeti_saf_kural():
    assert set_svc.disarida_ozeti([]) is None
    assert set_svc.disarida_ozeti([None, None]) is None
    assert set_svc.disarida_ozeti(["eski_fiyat"]) == "1 üyenin fiyatı eski, toplama girmiyor"
    assert set_svc.disarida_ozeti(["fiyat_yok", "fiyat_yok"]) == (
        "2 üyenin fiyatı yok, toplama girmiyor")
    assert set_svc.disarida_ozeti(["satin_alinamaz"]) == (
        "1 üye satın alınamıyor, toplama girmiyor")
    # Karışık: döküm karar sırasıyla (fiyat yok → eski → satın alınamaz).
    assert set_svc.disarida_ozeti(["eski_fiyat", None, "fiyat_yok", "eski_fiyat"]) == (
        "3 üye toplama girmiyor: 1 fiyat yok, 2 fiyat eski")
    assert set_svc.disarida_ozeti(["satin_alinamaz", "eski_fiyat", "fiyat_yok"]) == (
        "3 üye toplama girmiyor: 1 fiyat yok, 1 fiyat eski, 1 satın alınamıyor")


@pytest.mark.parametrize("secim, beklenen", [
    (("taze", "fiyatsiz"), "1 üyenin fiyatı yok, toplama girmiyor"),
    (("taze", "eski"), "1 üyenin fiyatı eski, toplama girmiyor"),
    (("taze", "eski", "fiyatsiz", "kilitli_fiyatsiz"),
     "3 üye toplama girmiyor: 2 fiyat yok, 1 fiyat eski"),
    (("taze", "ekli", "kilitli"), None),
])
def test_ozet_baslik_metni_sebep_dokumunden(db, secim, beklenen):
    uyeler = _karisik_uyeler(db)
    s = _set(db, *(uyeler[ad] for ad in secim))
    oz = set_svc.ozet(db, s)
    assert oz["disarida_ozeti"] == beklenen
    # Mevcut `eksik_uye` alanı ve değeri değişmez.
    assert oz["eksik_uye"] == sum(1 for ad in secim if BEKLENEN_SEBEP[ad])


def test_api_ve_cli_json_baslik_alanini_tasir(istemci, fabrika, db, capsys):
    b = _api_girisi(istemci)
    uyeler = _karisik_uyeler(db)
    s = _set(db, uyeler["taze"], uyeler["eski"])
    beklenen = "1 üyenin fiyatı eski, toplama girmiyor"

    liste = istemci.get("/api/setler", headers=b).json()[0]
    tek = istemci.get(f"/api/setler/{s.id}", headers=b).json()
    assert cli.main(["setler", "--json"], oturum_fabrikasi=fabrika) == 0
    cli_set = json.loads(capsys.readouterr().out)[0]
    for kayit in (liste, tek, cli_set):
        assert kayit["disarida_ozeti"] == beklenen
        assert kayit["eksik_uye"] == 1
    assert "disarida_ozeti" in semalar.SetYaniti.model_fields
