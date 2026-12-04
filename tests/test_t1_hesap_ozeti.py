"""T1 — Tek hesap özeti.

"Kaç izleme, kaçı hedefte, toplam ne?" sorusunun TEK cevabı
`servisler/ozet.py::hesap_ozeti`. CLI `durum --json` (`hesap_ozeti`), bot
`/durum` kartı ve web panelinin ucu (`/api/sistem/ozet` → `hesap`) aynı veriyle
aynı sayıları verir. Duraklatılmış ve fiyatı eski (bayat) izlemeler — ve
alınmış ("aldım") ile fiyatsız olanlar — liste toplamına girmez; dışarıda
kalanların sayısı ayrıca verilir. Botta yerel sayım/toplam kalmadı.
"""
from __future__ import annotations

import ast
import inspect
import json
import re
import textwrap
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import cli
from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import PriceReading, Product, Source, User, Watch
from keepmoney.servisler import ozet as ozet_svc
from keepmoney.servisler import setler as set_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.zaman import utc_simdi

EPOSTA, PAROLA, CHAT = "t1@ornek.com", "parola1234", "4242"
TAZE = timedelta(days=1)
ESKI = timedelta(days=urun_svc.FIYAT_ESKI_GUN + 1)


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


def _izleme(db, u: User, ad: str, fiyat: float | None, okuma_once=TAZE,
            **alanlar) -> Watch:
    """Ürün + OK kaynak + (`okuma_once` önce) fiyatlı okuma + izleme."""
    simdi = utc_simdi()
    p = Product(ad=ad, guncel_fiyat=fiyat, son_kontrol=simdi, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    k = Source(product_id=p.id, url=f"https://magaza.com/{p.id}", host="magaza.com",
               durum="OK", son_fiyat=fiyat)
    db.add(k)
    db.commit()
    if fiyat is not None and okuma_once is not None:
        db.add(PriceReading(source_id=k.id, product_id=p.id, fiyat=fiyat,
                            ts=simdi - okuma_once))
    w = Watch(user_id=u.id, product_id=p.id, **alanlar)
    db.add(w)
    db.commit()
    return w


def _veri_seti(db, u: User) -> None:
    """Bitti ölçütündeki karışım: her türden bir izleme."""
    _izleme(db, u, "hedefte", 1299.9, hedef_fiyat=1300.0)              # aktif+hedefte
    _izleme(db, u, "uzak", 1500.2, hedef_fiyat=1000.0)                 # aktif+hedef dışı
    _izleme(db, u, "duraklatilmis", 700.0, aktif=False)                # duraklatılmış
    _izleme(db, u, "bayat", 400.0, okuma_once=ESKI, hedef_fiyat=1000.0)  # fiyatı eski
    _izleme(db, u, "fiyatsiz", None)                                   # fiyatsız
    _izleme(db, u, "alinmis", 300.0, kilitli=True, kilitli_fiyat=250.0,
            kilit_ts=utc_simdi())                                      # alınmış


BEKLENEN = {
    "izlenen": 6, "aktif": 5, "duraklatilmis": 1, "alinmis": 1,
    "hedefte": 1, "fiyatsiz": 1, "fiyati_eski": 1,
    # Yalnızca "hedefte" + "uzak": kuruşla 1299,90 + 1500,20.
    "liste_toplami": 2800.1, "toplama_giren": 2,
    "disarida_kalan": 4, "disarida_duraklatilmis": 1, "disarida_alinmis": 1,
    "disarida_fiyatsiz": 1, "disarida_fiyati_eski": 1,
}


def _kayit(istemci) -> dict:
    istemci.post("/api/auth/kayit", json={"eposta": EPOSTA, "parola": PAROLA})
    y = istemci.post("/api/auth/giris", json={"eposta": EPOSTA, "parola": PAROLA})
    return {"Authorization": f"Bearer {y.json()['erisim_tokeni']}"}


def _bot_sayilari(metin: str) -> dict:
    """Bot kartındaki sayılar → `hesap_ozeti` alan adları."""
    def sayi(desen: str) -> int:
        return int(re.search(desen, metin).group(1))

    tutar = re.search(r"Liste toplamı: ([\d.,]+) TL \((\d+) ürün\)", metin)
    out = {
        "izlenen": sayi(r"İzlenen ürün: (\d+)"),
        "hedefte": sayi(r"Hedefte: (\d+)"),
        "fiyatsiz": sayi(r"Henüz okunamayan: (\d+)"),
        "liste_toplami": float(tutar.group(1).replace(".", "").replace(",", ".")),
        "toplama_giren": int(tutar.group(2)),
        "disarida_kalan": 0,
    }
    disari = re.search(r"Toplam dışı: (\d+) \((.*)\)", metin)
    if disari:
        out["disarida_kalan"] = int(disari.group(1))
        for parca in disari.group(2).split(", "):
            n, ad = parca.split(" ", 1)
            alan = {v: k for k, v in ozet_svc._NEDEN_METNI.items()}[ad]
            out[f"disarida_{alan}"] = int(n)
    return out


# ─────────────────────────── servis ───────────────────────────

def test_hesap_ozeti_alanlari_ve_sayilari(db):
    u = User(email=EPOSTA, password_hash="x")
    db.add(u)
    db.commit()
    _veri_seti(db, u)
    assert ozet_svc.hesap_ozeti(db, u) == BEKLENEN


def test_bayat_ve_duraklatilmis_toplam_disinda_disarida_kalan_ayri(db):
    u = User(email=EPOSTA, password_hash="x")
    db.add(u)
    db.commit()
    _izleme(db, u, "taze", 100.0)
    _izleme(db, u, "bayat", 10_000.0, okuma_once=ESKI)
    _izleme(db, u, "duraklatilmis", 20_000.0, aktif=False)
    # Hem duraklatılmış hem bayat: öncelik sırasıyla tek nedenle sayılır.
    _izleme(db, u, "ikisi", 40_000.0, okuma_once=ESKI, aktif=False)
    o = ozet_svc.hesap_ozeti(db, u)

    assert o["liste_toplami"] == 100.0 and o["toplama_giren"] == 1
    assert o["disarida_kalan"] == 3
    assert (o["disarida_duraklatilmis"], o["disarida_fiyati_eski"]) == (2, 1)
    assert sum(o[f"disarida_{n}"] for n in ozet_svc.TOPLAM_DISI_NEDENLER) == 3
    assert o["toplama_giren"] + o["disarida_kalan"] == o["izlenen"] == 4
    # "Fiyatı eski" sayısı tazelik özetindekiyle aynı tanım (iki bayat).
    assert o["fiyati_eski"] == urun_svc.tazelik_ozeti(db, u)["fiyati_eski_urun"] == 2


def test_toplam_kurusla(db):
    """K78 — float artığı toplamı bozmaz (1299,9 × 3 = 3899,7)."""
    u = User(email=EPOSTA, password_hash="x")
    db.add(u)
    db.commit()
    for i in range(3):
        _izleme(db, u, f"u{i}", 1299.9)
    o = ozet_svc.hesap_ozeti(db, u)
    assert o["liste_toplami"] == 3899.7 == set_svc.kurusla_topla([1299.9] * 3)


def test_bos_hesap(db):
    u = User(email=EPOSTA, password_hash="x")
    db.add(u)
    db.commit()
    o = ozet_svc.hesap_ozeti(db, u)
    assert o["izlenen"] == o["toplama_giren"] == o["disarida_kalan"] == 0
    assert o["liste_toplami"] == 0
    assert ozet_svc.disarida_parcalari(o) == []


# ─────────────────────────── üç yüz ───────────────────────────

async def test_uc_yuz_ayni_veriyle_ayni_sayilari_verir(istemci, fabrika, db, capsys,
                                                       monkeypatch):
    from keepmoney.bot import uygulama

    basliklar = _kayit(istemci)
    u = db.query(User).filter(User.email == EPOSTA).one()
    u.telegram_chat_id = CHAT
    db.commit()
    _veri_seti(db, u)

    # Web paneli: `/api/sistem/ozet` → `hesap`.
    api = istemci.get("/api/sistem/ozet", headers=basliklar).json()["hesap"]

    # CLI: tek hesap → `durum --json` hesabı kendisi bulur.
    kod = cli.main(["durum", "--json"], oturum_fabrikasi=fabrika)
    assert kod == 0
    cli_ozet = json.loads(capsys.readouterr().out)["hesap_ozeti"]

    # Bot: gerçek `/durum` handler'ı, kendi oturumuyla.
    monkeypatch.setattr(uygulama, "SessionLocal", fabrika)
    cevaplar: list[str] = []

    async def cevapla(metin, parse_mode=None):
        cevaplar.append(metin)

    await uygulama.durum(SimpleNamespace(chat=SimpleNamespace(id=CHAT),
                                         answer=cevapla))
    (bot_metni,) = cevaplar
    bot = _bot_sayilari(bot_metni)

    assert api == BEKLENEN
    assert cli_ozet == BEKLENEN
    assert bot == {k: BEKLENEN[k] for k in bot}
    # Botun gösterdiği alanlar: sayımlar, toplam ve dökümün tamamı.
    assert set(bot) >= {"izlenen", "hedefte", "fiyatsiz", "liste_toplami",
                        "toplama_giren", "disarida_kalan",
                        *(f"disarida_{n}" for n in ozet_svc.TOPLAM_DISI_NEDENLER)}

    # CLI metni de aynı sayıları yazar.
    cli.main(["durum"], oturum_fabrikasi=fabrika)
    metin = capsys.readouterr().out
    assert "Hesap: 6 izleme · hedefte 1 · henüz okunamayan 1" in metin
    assert ("Liste toplamı: 2.800,10 TL (2 ürün) · toplam dışı 4: 1 duraklatılmış, "
            "1 alınmış, 1 fiyatsız, 1 fiyatı eski") in metin


def test_cli_durum_hesap_belirlenemezse_hesap_ozeti_null(fabrika, db, capsys):
    for e in ("a@x.com", "b@x.com"):
        db.add(User(email=e, password_hash="x"))
    db.commit()
    kod = cli.main(["durum", "--json"], oturum_fabrikasi=fabrika)
    veri = json.loads(capsys.readouterr().out)
    assert kod == 0 and veri["hesap_ozeti"] is None
    cli.main(["durum"], oturum_fabrikasi=fabrika)
    assert "Liste toplamı" not in capsys.readouterr().out


# ─────────────────────── botta yerel toplam yok ───────────────────────

def test_bot_durum_metni_yalnizca_ozeti_gosterir():
    """Kart, verilen özetin sayılarını yazar; izleme listesi almaz, saymaz."""
    o = dict(BEKLENEN, izlenen=99, hedefte=7, fiyatsiz=5, liste_toplami=12.34,
             toplama_giren=3)
    metin = kartlar.durum_metni(o)
    assert "İzlenen ürün: 99\n" in metin and "Hedefte: 7\n" in metin
    assert "Henüz okunamayan: 5\n" in metin
    assert "Liste toplamı: 12,34 TL (3 ürün)" in metin
    assert metin.endswith("Toplam dışı: 4 (1 duraklatılmış, 1 alınmış, "
                          "1 fiyatsız, 1 fiyatı eski)")
    # Dışarıda kalan yoksa satır yok.
    assert "Toplam dışı" not in kartlar.durum_metni(
        dict(o, disarida_kalan=0, **{f"disarida_{n}": 0
                                     for n in ozet_svc.TOPLAM_DISI_NEDENLER}))


def test_bot_durum_metninde_sayim_ya_da_toplam_kodu_yok():
    """AST: `durum_metni` döngü/üreteç kurmaz, `sum`/`len` çağırmaz, servisin
    hedef/fiyat kurallarına gitmez — sayı üretmek yerine özetten okur."""
    agac = ast.parse(textwrap.dedent(inspect.getsource(kartlar.durum_metni)))
    yasak = []
    for d in ast.walk(agac):
        if isinstance(d, ast.For | ast.comprehension | ast.While):
            yasak.append(type(d).__name__)
        if isinstance(d, ast.Call):
            ad = d.func.id if isinstance(d.func, ast.Name) else getattr(d.func, "attr", "")
            if ad in {"sum", "len", "hedefte_mi", "hedef_durumu", "etkin_fiyat",
                      "fiyati_eski_mi", "kurusla_topla"}:
                yasak.append(ad)
    assert yasak == []
    # İmza da değişti: artık izleme listesi değil özet sözlüğü alır.
    assert list(inspect.signature(kartlar.durum_metni).parameters) == ["ozet"]


async def test_bot_toplami_bayat_duraklatilmis_ve_alinmisi_katmaz(fabrika, db, monkeypatch):
    """Davranış değişikliği: eskiden bot hepsini katıp 12.400 TL derdi."""
    from keepmoney.bot import uygulama

    u = User(email=EPOSTA, password_hash="x", telegram_chat_id=CHAT)
    db.add(u)
    db.commit()
    _izleme(db, u, "taze", 100.0)
    _izleme(db, u, "bayat", 1_000.0, okuma_once=ESKI)
    _izleme(db, u, "duraklatilmis", 2_000.0, aktif=False)
    _izleme(db, u, "alinmis", 9_300.0, kilitli=True, kilitli_fiyat=9_000.0)

    monkeypatch.setattr(uygulama, "SessionLocal", fabrika)
    cevaplar: list[str] = []

    async def cevapla(metin, parse_mode=None):
        cevaplar.append(metin)

    await uygulama.durum(SimpleNamespace(chat=SimpleNamespace(id=CHAT), answer=cevapla))
    assert "Liste toplamı: 100,00 TL (1 ürün)" in cevaplar[0]
    assert "Toplam dışı: 3 (1 duraklatılmış, 1 alınmış, 1 fiyatı eski)" in cevaplar[0]


# ─────────────────────── kullanıcılar arası sızıntı ───────────────────────

def _kayit_ol(istemci, eposta: str) -> dict:
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": PAROLA})
    y = istemci.post("/api/auth/giris", json={"eposta": eposta, "parola": PAROLA})
    return {"Authorization": f"Bearer {y.json()['erisim_tokeni']}"}


def test_api_hesap_ozeti_baska_kullanicinin_izlemelerini_saymaz(istemci, db):
    """`/api/sistem/ozet` → `hesap` yalnızca istekte bulunanın izlemeleri:
    B'nin izlemeleri (A ile ORTAK ürün üzerindeki duraklatılmış izleme dahil)
    A'nın sayılarına ve toplamına girmez."""
    a = _kayit_ol(istemci, "a@ornek.com")
    b = _kayit_ol(istemci, "b@ornek.com")
    ua = db.query(User).filter(User.email == "a@ornek.com").one()
    ub = db.query(User).filter(User.email == "b@ornek.com").one()

    ortak = _izleme(db, ua, "ortak", 100.0, hedef_fiyat=200.0)
    _izleme(db, ua, "a-uzak", 300.0, hedef_fiyat=100.0)
    # B: aynı ürünü duraklatılmış izliyor + kendi karışımı.
    db.add(Watch(user_id=ub.id, product_id=ortak.product_id, aktif=False))
    db.commit()
    _izleme(db, ub, "b-hedefte", 50.0, hedef_fiyat=60.0)
    _izleme(db, ub, "b-bayat", 5_000.0, okuma_once=ESKI)
    _izleme(db, ub, "b-fiyatsiz", None)
    _izleme(db, ub, "b-alinmis", 70.0, kilitli=True, kilitli_fiyat=65.0)

    ha = istemci.get("/api/sistem/ozet", headers=a).json()["hesap"]
    hb = istemci.get("/api/sistem/ozet", headers=b).json()["hesap"]

    assert ha == {
        "izlenen": 2, "aktif": 2, "duraklatilmis": 0, "alinmis": 0,
        "hedefte": 1, "fiyatsiz": 0, "fiyati_eski": 0,
        "liste_toplami": 400.0, "toplama_giren": 2,
        "disarida_kalan": 0, "disarida_duraklatilmis": 0, "disarida_alinmis": 0,
        "disarida_fiyatsiz": 0, "disarida_fiyati_eski": 0,
    }
    assert hb == {
        "izlenen": 5, "aktif": 4, "duraklatilmis": 1, "alinmis": 1,
        "hedefte": 1, "fiyatsiz": 1, "fiyati_eski": 1,
        "liste_toplami": 50.0, "toplama_giren": 1,
        "disarida_kalan": 4, "disarida_duraklatilmis": 1, "disarida_alinmis": 1,
        "disarida_fiyatsiz": 1, "disarida_fiyati_eski": 1,
    }
    # Servisle aynı: yüz kendi sayımını yapmıyor.
    db.expire_all()
    assert ha == ozet_svc.hesap_ozeti(db, ua)
    assert hb == ozet_svc.hesap_ozeti(db, ub)
