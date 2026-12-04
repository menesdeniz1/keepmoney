"""Bulgu 6 — "hedef zaten 'fiyat eski' diyorsa fiyat durumu tekrarlanmaz"
kuralı TEK yerde: `servisler/izleme.py::fiyat_durumu_gosterim`.

İzleme düzeyindeki `fiyat_durumu_gosterim` alanı: hedef satırı "fiyat eski"
dediğinde None, aksi hâlde ürünün `fiyat_durumu_metni`. Bot, CLI ve web bu
alanı aynen yazar; yüzlerde ayrı bastırma koşulu kalmaz.
"""
from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, semalar
from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import Source
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.zaman import utc_simdi
from tests.test_bayat_fiyat import ESKI, _api_girisi, _izleme, _kullanici

KOK = Path(__file__).resolve().parent.parent
E = "api@ornek.com"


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


def _stokta_yok(db, w) -> None:
    k = db.query(Source).filter(Source.product_id == w.product_id).one()
    k.durum = "STOKTA_YOK"
    k.son_kontrol = utc_simdi()
    db.commit()


def _dort_durum(db) -> dict[str, int]:
    """eski+hedef altı · eski, hedefsiz · stokta yok (hedef uzak) ·
    kullanılabilir (taze, hedef uzak)."""
    eski_hedefli = _izleme(db, "EskiHedefli", fiyat=900.0, okuma_once=ESKI,
                           hedef=1000.0, eposta=E)
    eski_hedefsiz = _izleme(db, "EskiHedefsiz", okuma_once=ESKI, hedef=None, eposta=E)
    stoksuz = _izleme(db, "Stoksuz", fiyat=900.0, okuma_once=timedelta(hours=1),
                      hedef=500.0, eposta=E)
    _stokta_yok(db, stoksuz)
    taze = _izleme(db, "Taze", fiyat=900.0, okuma_once=timedelta(hours=1),
                   hedef=500.0, eposta=E)
    return {"EskiHedefli": eski_hedefli.id, "EskiHedefsiz": eski_hedefsiz.id,
            "Stoksuz": stoksuz.id, "Taze": taze.id}


BEKLENEN = {"EskiHedefli": None, "EskiHedefsiz": "fiyat eski",
            "Stoksuz": "stokta yok", "Taze": None}


# ─────────────────────────── servis ───────────────────────────

def test_servis_alani_dort_durum(db):
    idler = _dort_durum(db)
    izlemeler = {w.id: w for w in izleme_svc.izlemeler(db, _kullanici(db, E))}
    for ad, beklenen in BEKLENEN.items():
        w = izlemeler[idler[ad]]
        assert izleme_svc.fiyat_durumu_gosterim(w) == beklenen, ad
        # `izlemeleri_isle` aynı değeri niteliğe yazar.
        assert w.fiyat_durumu_gosterim == beklenen, ad
    # Ürün düzeyindeki alan değişmedi: eski+hedef altında da "fiyat eski".
    assert izlemeler[idler["EskiHedefli"]].product.fiyat_durumu_metni == "fiyat eski"


def test_servis_alani_yas_islenmeden_sorulursa_hata(db):
    """`hedef_durumu` gibi: yaş hesaplanmadan sessizce taze sayılmaz."""
    w = _izleme(db, "islenmemis", fiyat=900.0, okuma_once=ESKI, hedef=1000.0)
    db.expire_all()
    with pytest.raises(urun_svc.FiyatYasiBilinmiyor):
        izleme_svc.fiyat_durumu_gosterim(db.get(type(w), w.id))


def test_sema_alani_var_ve_urun_alanlari_kalir():
    assert "fiyat_durumu_gosterim" in semalar.IzlemeYaniti.model_fields
    assert semalar.IzlemeYaniti.model_fields["fiyat_durumu_gosterim"].is_required()
    for ad in ("fiyat_durumu", "fiyat_durumu_metni"):
        assert ad in semalar.UrunOzet.model_fields


# ─────────────────────────── API ve CLI --json ───────────────────────────

def test_api_liste_detay_ve_cli_json_ayni_alan(istemci, fabrika, db, capsys):
    b = _api_girisi(istemci)
    idler = _dort_durum(db)

    liste = {k["id"]: k for k in istemci.get("/api/izlemeler", headers=b).json()}
    assert cli.main(["liste", "--json"], oturum_fabrikasi=fabrika) == 0
    cli_liste = {d["id"]: d for d in json.loads(capsys.readouterr().out)}
    for ad, beklenen in BEKLENEN.items():
        i = idler[ad]
        detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()
        assert cli.main(["detay", str(i), "--json"], oturum_fabrikasi=fabrika) == 0
        cli_detay = json.loads(capsys.readouterr().out)
        for kayit in (liste[i], detay, cli_liste[i], cli_detay):
            assert kayit["fiyat_durumu_gosterim"] == beklenen, (ad, kayit)
    # PATCH yanıtı da (`IzlemeYaniti`) alanı taşır.
    y = istemci.patch(f"/api/izlemeler/{idler['EskiHedefli']}", headers=b,
                      json={"hedef_fiyat": 950}).json()
    assert y["fiyat_durumu_gosterim"] is None


# ─────────────────────────── üç yüz ───────────────────────────

def test_bot_ve_cli_ayni_veride_ayni_metni_gosterir(fabrika, db, capsys):
    idler = _dort_durum(db)
    izlemeler = izleme_svc.izlemeler(db, _kullanici(db, E))
    bot_satirlari = kartlar.liste_metni(izlemeler).splitlines()
    assert cli.main(["liste"], oturum_fabrikasi=fabrika) == 0
    cli_bloklari = capsys.readouterr().out.split("\n#")

    for ad, beklenen in BEKLENEN.items():
        i = idler[ad]
        w = next(x for x in izlemeler if x.id == i)
        kart = kartlar.urun_karti(w, None, "")
        bot = next(s for s in bot_satirlari if f"#{i} {ad}" in s)
        cli_blok = next(x for x in cli_bloklari if f"{ad}\n" in x)
        if beklenen is None:
            assert "ℹ️" not in kart, (ad, kart)
        else:
            assert f"ℹ️ {beklenen}" in kart, (ad, kart)
            assert f" · {beklenen}" in bot, (ad, bot)
            assert beklenen in cli_blok, (ad, cli_blok)

    # Eski + hedef altı: "fiyat eski" her yüzde YALNIZCA hedef kısmında, bir kez.
    i = idler["EskiHedefli"]
    w = next(x for x in izlemeler if x.id == i)
    assert kartlar.urun_karti(w, None, "").count("fiyat eski") == 1
    assert next(s for s in bot_satirlari if f"#{i} " in s).count("fiyat eski") == 1
    assert next(x for x in cli_bloklari if "EskiHedefli\n" in x).count("fiyat eski") == 1


# ─────────────────────────── koruma ───────────────────────────

def _metin(*yollar: str) -> str:
    return "\n".join((KOK / y).read_text(encoding="utf-8") for y in yollar)


def test_yuzlerde_ayri_bastirma_kosulu_kalmadi():
    """Kural servisten başka yerde yeniden yazılmasın: bot, CLI ve web
    kaynaklarında `eskiSoylendi` ya da "hedef eski ise durumu bastır"
    türü koşul yok."""
    py = _metin("keepmoney/bot/kartlar.py", "keepmoney/cli.py")
    assert not re.search(r"hedef_durumu\s*!=\s*[\"']eski[\"']", py)
    assert "durumlu" not in py
    # İzlemeli yollarda durum metni ürün alanından okunmaz (izleme alanı yazılır).
    assert not re.search(r"getattr\(\w+, [\"']fiyat_durumu_metni", py)
    assert not re.search(r"\.get\([\"']fiyat_durumu_metni", py)

    web = "\n".join(p.read_text(encoding="utf-8")
                    for p in (KOK / "arayuz" / "src").rglob("*.tsx")
                    if "__tests__" not in p.parts)
    assert "eskiSoylendi" not in web
    notu = _metin("arayuz/src/bilesenler/FiyatDurumuNotu.tsx")
    assert "fiyat_durumu" not in notu.replace("fiyat_durumu_gosterim", "")
