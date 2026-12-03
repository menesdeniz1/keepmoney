"""HTTP API düzeltmeleri (H4) — her madde için bir regresyon testi.

Kod analizi (3 Aralık 2026) doğrulanmış hataları: boş karakterli yol, int4
taşması, 500 yanıtında eksik başlıklar, `exp`'siz token, ölçüm etiketi
kardinalitesi, kuruş altı para, boşluk-adlı set, önbellek başlığı ve
e-posta başlıkları.
"""
from __future__ import annotations

import smtplib
from datetime import timedelta
from typing import ClassVar

import jwt
import pytest
from fastapi.testclient import TestClient
from prometheus_client import generate_latest
from sqlalchemy.orm import sessionmaker

from keepmoney.api.app import uygulama_olustur
from keepmoney.ayarlar import ayarlar
from keepmoney.db import get_db
from keepmoney.eposta import SmtpPostaci
from keepmoney.guvenlik import jwt_kimlik, jwt_uret
from keepmoney.zaman import utc_simdi

DEV = 99_999_999_999_999_999_999          # int4'e de int8'e de sığmaz
INT4_UST = 2_147_483_647


@pytest.fixture
def oturum_fabrikasi(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def istemci(oturum_fabrikasi):
    app = uygulama_olustur()

    def test_db():
        db = oturum_fabrikasi()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _giris(istemci, eposta="a@ornek.com", parola="parola1234") -> dict:
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": parola})
    y = istemci.post("/api/auth/giris",
                     json={"eposta": eposta, "parola": parola})
    return {"Authorization": f"Bearer {y.json()['erisim_tokeni']}"}


def _token(yuk: dict) -> dict:
    a = ayarlar()
    return {"Authorization": "Bearer " + jwt.encode(
        yuk, a.jwt_gizli_anahtar, algorithm=a.jwt_algoritma)}


# ───────────────── 1. boş karakterli yol ─────────────────

@pytest.mark.parametrize("yol", ["/a%00b", "/izleme/%00", "/%00"])
def test_bos_karakterli_yol_404_doner(istemci, yol):
    # Arayüz dizini yoksa zaten 404; asıl savunma `statik.py`de. Dizin
    # varken de 500 olmamalı — ayrıca doğrudan test edilir.
    assert istemci.get(yol).status_code == 404


def test_bos_karakterli_yol_arayuz_varken_404_doner(tmp_path, oturum_fabrikasi):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    from fastapi import FastAPI

    from keepmoney.api.statik import arayuzu_bagla

    app = FastAPI()
    assert arayuzu_bagla(app, tmp_path) is True
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.get("/a%00b").status_code == 404
        assert c.get("/izleme/12").status_code == 200       # SPA bozulmadı


# ───────────────── 2. int4 sınırı ─────────────────

@pytest.mark.parametrize("yol", [
    f"/api/izlemeler/{DEV}",
    f"/api/izlemeler/{INT4_UST + 1}",
    "/api/izlemeler/0",
    "/api/izlemeler/-1",
    f"/api/setler/{DEV}",
    f"/api/setler/{DEV}/karsilastir",
    f"/api/setler/{DEV}/gecmis",
    f"/api/izlemeler/{DEV}/gecmis.csv",
    f"/api/izlemeler/{DEV}/kaynak-onerileri",
    f"/api/uyarilar?offset={DEV}",
    "/api/uyarilar?offset=-1",
    f"/api/uyarilar?watch_id={DEV}",
])
def test_dev_ya_da_gecersiz_kimlik_get_422_doner(istemci, yol):
    b = _giris(istemci)
    assert istemci.get(yol, headers=b).status_code == 422


@pytest.mark.parametrize(("yontem", "yol"), [
    ("DELETE", f"/api/izlemeler/{DEV}"),
    ("DELETE", f"/api/setler/{DEV}"),
    ("DELETE", f"/api/setler/1/uyeler/{DEV}"),
    ("POST", f"/api/uyarilar/{DEV}/okundu"),
    ("POST", f"/api/izlemeler/{DEV}/aldim"),
    ("POST", f"/api/izlemeler/{DEV}/vazgec"),
    ("POST", f"/api/izlemeler/1/kaynaklar/{DEV}/saglik-onayla"),
])
def test_dev_kimlik_yazan_uclarda_422_doner(istemci, yontem, yol):
    b = _giris(istemci)
    assert istemci.request(yontem, yol, headers=b).status_code == 422


def test_dev_set_idler_gövdede_422_doner(istemci):
    b = _giris(istemci)
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/u/1", "set_idler": [DEV]})
    assert y.status_code == 422
    y = istemci.patch("/api/izlemeler/1", headers=b, json={"set_idler": [DEV]})
    assert y.status_code == 422
    y = istemci.patch("/api/izlemeler/1", headers=b, json={"set_idler": [0]})
    assert y.status_code == 422
    y = istemci.post("/api/setler/1/uyeler", headers=b,
                     json={"izleme_idler": [DEV]})
    assert y.status_code == 422


def test_sinir_icindeki_kimlik_404_doner_422_degil(istemci):
    b = _giris(istemci)
    assert istemci.get(f"/api/izlemeler/{INT4_UST}", headers=b).status_code == 404
    assert istemci.get("/api/izlemeler/1", headers=b).status_code == 404


@pytest.mark.parametrize("sub", [str(DEV), str(INT4_UST + 1), "0", "-3",
                                 "abc", "4.5", " 1", True, 1.5, None])
def test_jwt_sub_int4_disinda_ya_da_bozuksa_gecersiz(sub):
    simdi = utc_simdi()
    yuk = {"sub": sub, "ver": 0, "iat": simdi, "exp": simdi + timedelta(hours=1)}
    a = ayarlar()
    tok = jwt.encode(yuk, a.jwt_gizli_anahtar, algorithm=a.jwt_algoritma)
    assert jwt_kimlik(tok) is None


def test_jwt_sub_dev_ise_401_doner_500_degil(istemci):
    simdi = utc_simdi()
    y = istemci.get("/api/auth/ben", headers=_token(
        {"sub": str(DEV), "ver": 0, "exp": simdi + timedelta(hours=1)}))
    assert y.status_code == 401


def test_jwt_sub_sinir_degeri_kabul_edilir():
    assert jwt_kimlik(jwt_uret(INT4_UST)) == (INT4_UST, 0)
    assert jwt_kimlik(jwt_uret(1, 3)) == (1, 3)


# ───────────────── 3. 500 yanıtında başlıklar ─────────────────

def test_500_yanitinda_guvenlik_ve_cors_basliklari_var():
    app = uygulama_olustur()

    def patlayan_db():
        raise RuntimeError("iç ayrıntı")

    app.dependency_overrides[get_db] = patlayan_db
    origin = ayarlar().cors_kaynaklari[0]
    with TestClient(app, raise_server_exceptions=False) as c:
        y = c.get("/api/izlemeler", headers={
            "Authorization": "Bearer x", "Origin": origin})
    assert y.status_code == 500
    assert y.headers["X-Content-Type-Options"] == "nosniff"
    assert y.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in y.headers["Content-Security-Policy"]
    assert y.headers["Access-Control-Allow-Origin"] == origin
    assert y.headers["Access-Control-Allow-Credentials"] == "true"
    assert y.headers["X-Request-ID"] == y.json()["istek_kimligi"]


def test_500_yanitinda_yabanci_origin_cors_basligi_almaz():
    app = uygulama_olustur()

    def patlayan_db():
        raise RuntimeError("iç ayrıntı")

    app.dependency_overrides[get_db] = patlayan_db
    with TestClient(app, raise_server_exceptions=False) as c:
        y = c.get("/api/izlemeler", headers={
            "Authorization": "Bearer x", "Origin": "https://kotu.example"})
    assert y.status_code == 500
    assert "Access-Control-Allow-Origin" not in y.headers
    assert y.headers["X-Content-Type-Options"] == "nosniff"


# ───────────────── 4. JWT exp / sub / ver ─────────────────

def test_expsiz_token_reddedilir(istemci):
    b = _giris(istemci)
    assert istemci.get("/api/auth/ben", headers=b).status_code == 200
    assert istemci.get("/api/auth/ben", headers=_token(
        {"sub": "1", "ver": 0})).status_code == 401


def test_subsuz_token_reddedilir(istemci):
    _giris(istemci)
    simdi = utc_simdi()
    assert istemci.get("/api/auth/ben", headers=_token(
        {"ver": 0, "exp": simdi + timedelta(hours=1)})).status_code == 401


@pytest.mark.parametrize("ver", [0.9, 1.0, True, False, "0", None, [0]])
def test_ver_yalniz_tam_sayi_olabilir(istemci, ver):
    _giris(istemci)
    simdi = utc_simdi()
    y = istemci.get("/api/auth/ben", headers=_token(
        {"sub": "1", "ver": ver, "exp": simdi + timedelta(hours=1)}))
    assert y.status_code == 401


def test_ver_yoksa_sifir_sayilir_gecis_davranisi_korunur():
    simdi = utc_simdi()
    a = ayarlar()
    tok = jwt.encode({"sub": "5", "exp": simdi + timedelta(hours=1)},
                     a.jwt_gizli_anahtar, algorithm=a.jwt_algoritma)
    assert jwt_kimlik(tok) == (5, 0)


# ───────────────── 5. ölçüm etiketi kardinalitesi ─────────────────

def test_bilinmeyen_http_yontemi_tek_etikete_duser(istemci):
    for m in ("ZZUNO", "ZZDOS", "ZZTRES"):
        istemci.request(m, "/api/izlemeler")
    metin = generate_latest().decode()
    assert "ZZUNO" not in metin
    assert "ZZDOS" not in metin
    assert 'yontem="DIGER"' in metin


def test_bilinen_yontemler_kendi_etiketini_korur(istemci):
    istemci.get("/api/izlemeler")
    istemci.request("OPTIONS", "/api/izlemeler")
    metin = generate_latest().decode()
    assert 'yontem="GET"' in metin


# ───────────────── 6. para ve set adı ─────────────────

@pytest.mark.parametrize("alan", ["hedef_fiyat", "acil_fiyat"])
def test_kurus_alti_izleme_fiyati_422(istemci, alan):
    b = _giris(istemci)
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/u/1", alan: 0.001})
    assert y.status_code == 422


@pytest.mark.parametrize("alan", ["hedef_fiyat", "acil_fiyat", "ek_maliyet"])
def test_kurus_alti_guncelleme_422(istemci, alan):
    b = _giris(istemci)
    y = istemci.patch("/api/izlemeler/1", headers=b, json={alan: 0.001})
    assert y.status_code == 422


def test_kurus_alti_set_butcesi_422(istemci):
    b = _giris(istemci)
    assert istemci.post("/api/setler", headers=b, json={
        "ad": "x", "hedef_butce": 0.001}).status_code == 422
    assert istemci.patch("/api/setler/1", headers=b, json={
        "hedef_butce": 0.001}).status_code == 422


def test_bir_kurus_kabul_edilir_ve_sifir_ek_maliyet_reddedilir(istemci):
    b = _giris(istemci)
    y = istemci.post("/api/setler", headers=b,
                     json={"ad": "x", "hedef_butce": 0.01})
    assert y.status_code == 201
    assert y.json()["hedef_butce"] == 0.01
    # ek_maliyet 0 zaten reddediliyordu (kaldırmak için null): değişmedi.
    y = istemci.patch("/api/izlemeler/1", headers=b, json={"ek_maliyet": 0})
    assert y.status_code == 422


@pytest.mark.parametrize("ham", ["Infinity", "NaN", "-Infinity"])
def test_para_alaninda_sonsuz_ve_nan_422(istemci, ham):
    b = _giris(istemci)
    y = istemci.post(
        "/api/setler", headers={**b, "Content-Type": "application/json"},
        content='{"ad": "x", "hedef_butce": ' + ham + "}")
    assert y.status_code == 422


@pytest.mark.parametrize("ad", ["   ", " \t ", "\n"])
def test_yalniz_bosluktan_olusan_set_adi_422(istemci, ad):
    b = _giris(istemci)
    assert istemci.post("/api/setler", headers=b,
                        json={"ad": ad}).status_code == 422
    assert istemci.patch("/api/setler/1", headers=b,
                         json={"ad": ad}).status_code == 422


def test_set_adi_kirpilarak_saklanir(istemci):
    b = _giris(istemci)
    y = istemci.post("/api/setler", headers=b, json={"ad": "  PC toplama  "})
    assert y.status_code == 201
    assert y.json()["ad"] == "PC toplama"
    sid = y.json()["id"]
    y = istemci.patch(f"/api/setler/{sid}", headers=b, json={"ad": "  Ev  "})
    assert y.status_code == 200
    assert y.json()["ad"] == "Ev"


# ───────────────── 7. Cache-Control ─────────────────

def test_api_yanitlari_no_store_tasir(istemci):
    b = _giris(istemci)
    for yol in ("/api/izlemeler", "/api/auth/ben", "/api/uyarilar",
                "/api/setler"):
        y = istemci.get(yol, headers=b)
        assert y.status_code == 200
        assert y.headers["Cache-Control"] == "no-store", yol


def test_api_hata_yanitlari_da_no_store_tasir(istemci):
    assert istemci.get("/api/auth/ben").headers["Cache-Control"] == "no-store"
    y = istemci.get("/api/izlemeler/99", headers=_giris(istemci))
    assert y.status_code == 404
    assert y.headers["Cache-Control"] == "no-store"
    assert istemci.get("/api/olmayan-uc").headers["Cache-Control"] == "no-store"


def test_statik_dosyalarin_onbellek_basligina_dokunulmaz(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "a-1.js").write_text("1", encoding="utf-8")
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    app = uygulama_olustur()
    from keepmoney.api.statik import arayuzu_bagla

    assert arayuzu_bagla(app, tmp_path) is True
    with TestClient(app, raise_server_exceptions=False) as c:
        y = c.get("/izleme/12")
        assert y.headers["Cache-Control"] == "no-cache"
        assert "no-store" not in c.get("/assets/a-1.js").headers.get(
            "Cache-Control", "")


# ───────────────── 8. e-posta başlıkları ─────────────────

class _SahteSmtp:
    gonderilen: ClassVar[list] = []

    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, **kw):
        pass

    def login(self, *a):
        pass

    def send_message(self, mesaj):
        _SahteSmtp.gonderilen.append(mesaj)


def test_giden_epostada_date_ve_message_id_var(monkeypatch):
    _SahteSmtp.gonderilen = []
    monkeypatch.setattr(smtplib, "SMTP", _SahteSmtp)
    p = SmtpPostaci()
    p.sunucu, p.port, p.kullanici = "smtp.ornek.com", 587, ""
    p.gonderen = "KeepMoney <bot@ornek.com>"
    assert p.gonder("a@b.com", "konu", "govde") is True
    m = _SahteSmtp.gonderilen[0]
    assert m["Date"]
    assert m["Date"].endswith("-0000")             # UTC (localtime=False)
    assert m["Message-ID"].startswith("<")
    assert m["Message-ID"].endswith("@ornek.com>")


def test_message_id_her_gonderimde_benzersiz(monkeypatch):
    _SahteSmtp.gonderilen = []
    monkeypatch.setattr(smtplib, "SMTP", _SahteSmtp)
    p = SmtpPostaci()
    p.sunucu, p.port, p.kullanici = "smtp.ornek.com", 587, ""
    p.gonderen = "bot@ornek.com"
    p.gonder("a@b.com", "k", "g")
    p.gonder("a@b.com", "k", "g")
    a, b = _SahteSmtp.gonderilen
    assert a["Message-ID"] != b["Message-ID"]
