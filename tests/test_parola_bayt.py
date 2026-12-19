"""Parola uzunluk sınırı BAYTLA ölçülür, karakterle değil.

ÖLÇÜLDÜ (düzeltmeden önce): şemalar `Field(max_length=72)` ile KARAKTER
sayıyordu, `parola_hashle` ise bcrypt sınırı yüzünden 72 BAYTI aşanı
reddediyordu. Türkçe harfler (ğ, ş, ı, ö…) UTF-8'de 2 bayt: 40 tane "ğ"
şemadan geçiyor, hash aşamasında `ParolaCokUzun` fırlıyor ve rota bunu
yakalamadığı için kullanıcı 500 alıyordu — "sunucu çöktü", oysa sorun
girdisindeydi.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney.api.app import uygulama_olustur
from keepmoney.db import get_db
from keepmoney.guvenlik import MAKS_PAROLA_BAYT, ParolaCokUzun
from keepmoney.servisler import kullanici as ksvc

# 2 baytlık harf: karakter sayısı bayt sayısının yarısı.
UZUN_TURKCE = "ğ" * 40           # 40 karakter, 80 bayt
TAM_SINIR = "ğ" * 36             # 36 karakter, 72 bayt


@pytest.fixture
def oturum_fabrikasi(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def istemci(oturum_fabrikasi):
    # Sunucu hatasını istisna olarak değil, YANIT olarak görmek istiyoruz:
    # kullanıcının gördüğü durum kodu tam da sınanan şey.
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


@pytest.fixture
def db(oturum_fabrikasi):
    s = oturum_fabrikasi()
    yield s
    s.close()


def test_sabitler_varsayimi_tutuyor():
    assert len(UZUN_TURKCE) < 72 < len(UZUN_TURKCE.encode("utf-8"))
    assert len(TAM_SINIR.encode("utf-8")) == MAKS_PAROLA_BAYT


# ─────────────────────────── kayıt ───────────────────────────

def test_kayit_72_bayti_asan_turkce_parola_422(istemci):
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "a@ornek.com", "parola": UZUN_TURKCE})
    assert y.status_code == 422, y.text
    assert "bayt" in y.text


def test_kayit_tam_72_bayt_kabul_edilir(istemci):
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "a@ornek.com", "parola": TAM_SINIR})
    assert y.status_code == 201, y.text
    # Kaydedilen parola gerçekten çalışıyor (kesilmeden hash'lendi).
    y = istemci.post("/api/auth/giris",
                     json={"eposta": "a@ornek.com", "parola": TAM_SINIR})
    assert y.status_code == 200


def test_kayit_ascii_73_karakter_422(istemci):
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "a@ornek.com", "parola": "a" * 73})
    assert y.status_code == 422


# ─────────────────────────── sıfırlama ───────────────────────────

def _sifirlama_tokeni(istemci, db, eposta="s@ornek.com") -> str:
    istemci.post("/api/auth/kayit",
                 json={"eposta": eposta, "parola": "eskiparola1"})
    sonuc = ksvc.parola_sifirlama_iste(db, eposta)
    assert sonuc is not None
    return sonuc[1]


def test_sifirlama_72_bayti_asan_turkce_parola_422(istemci, db):
    token = _sifirlama_tokeni(istemci, db)
    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": token, "parola": UZUN_TURKCE})
    assert y.status_code == 422, y.text
    assert "bayt" in y.text


def test_sifirlama_tam_72_bayt_kabul_edilir(istemci, db):
    token = _sifirlama_tokeni(istemci, db)
    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": token, "parola": TAM_SINIR})
    assert y.status_code == 200, y.text


def test_sifirlama_ascii_73_karakter_422(istemci, db):
    token = _sifirlama_tokeni(istemci, db)
    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": token, "parola": "a" * 73})
    assert y.status_code == 422


# ─────────────────────────── savunma katmanı ───────────────────────────
#
# Şema ileride gevşetilse ya da servis başka bir yoldan çağrılsa bile
# `ParolaCokUzun` 500'e dönüşmemeli.

def test_servisten_gelen_parola_cok_uzun_kayitta_422(istemci, monkeypatch):
    def patlat(*a, **kw):
        raise ParolaCokUzun("Parola en fazla 72 bayt olabilir")

    monkeypatch.setattr(ksvc, "kayit", patlat)
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "a@ornek.com", "parola": "parola1234"})
    assert y.status_code == 422, y.text


def test_servisten_gelen_parola_cok_uzun_sifirlamada_422(istemci, monkeypatch):
    def patlat(*a, **kw):
        raise ParolaCokUzun("Parola en fazla 72 bayt olabilir")

    monkeypatch.setattr(ksvc, "parola_sifirla", patlat)
    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": "x" * 32, "parola": "parola1234"})
    assert y.status_code == 422, y.text
