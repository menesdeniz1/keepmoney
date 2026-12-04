"""Göç testlerinin ortak yardımcıları.

KULLANIM: Yeni bir Alembic göçünün testi `tests/gocler/test_<rev>.py`
adıyla bu dizine yazılır (tek göç, tek dosya). Bu dizindeki dosyalar
`gecici_veritabani` fikstürünü doğrudan parametre olarak alır; düz
yardımcılar içe aktarılır:

    from alembic import command
    from tests.gocler.conftest import sqlite_motoru, sutunlar

    def test_x_gocu_sutunu_ekler_veriye_dokunmaz(gecici_veritabani):
        cfg, yol = gecici_veritabani
        command.upgrade(cfg, "<bir önceki rev>")
        motor = sqlite_motoru(yol)
        ...                                  # önceki şemaya veri yaz
        command.upgrade(cfg, "<rev>")
        assert "yeni_sutun" in sutunlar(motor, "tablo")
        ...                                  # veri yerinde mi; downgrade da dene
        motor.dispose()

Göç testi GERÇEK VERİYLE koşar: önceki revizyonda satır yaz, yükselt, satırın
durduğunu doğrula; geri almayı da veri varken dene (neden: bkz.
`tests/test_gocler.py` başı ve `a3c81f47b2d9` göçü). Eski göç testleri
`tests/test_gocler.py`de kalır ve aynı yardımcıları buradan alır.
"""
from __future__ import annotations

import logging
import pathlib

import pytest
import sqlalchemy as sa
from alembic.config import Config

KOK = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _gunlukleri_koru():
    """`migrations/env.py`nin `fileConfig`i o an var olan bütün logger'ları
    KAPATIYOR (`disable_existing_loggers`) ve kök işleyicileri değiştiriyor.
    Bu dizin alfabetik olarak `test_ayarlar.py`den ÖNCE koşuyor; durum geri
    yüklenmezse oradaki `caplog` testleri uyarıyı göremiyordu. Göç testleri
    eskiden yalnızca sonda koşan `test_gocler.py`de olduğu için görünmüyordu."""
    yonetici = logging.Logger.manager
    once = {ad: g.disabled for ad, g in yonetici.loggerDict.items()
            if isinstance(g, logging.Logger)}
    kok = logging.getLogger()
    seviye, isleyiciler = kok.level, list(kok.handlers)
    yield
    for ad, g in yonetici.loggerDict.items():
        if isinstance(g, logging.Logger):
            g.disabled = once.get(ad, False)
    kok.setLevel(seviye)
    kok.handlers[:] = isleyiciler


@pytest.fixture
def gecici_veritabani(tmp_path, monkeypatch):
    """Boş bir SQLite dosyası + o dosyaya bakan alembic yapılandırması.

    Ayarlar `lru_cache`li ve `migrations/env.py` adresi ORADAN okuyor; bu
    yüzden ortam değişkeni ayarlanıp önbellek temizleniyor. Gerçek
    veritabanına dokunmamak kritik: göç testi tabloları yeniden kuruyor.
    """
    from keepmoney.ayarlar import ayarlar

    yol = tmp_path / "goc-denemesi.sqlite"
    monkeypatch.setenv("KEEPMONEY_VERITABANI_URL", f"sqlite:///{yol}")
    ayarlar.cache_clear()

    cfg = Config(str(KOK / "alembic.ini"))
    yield cfg, yol

    ayarlar.cache_clear()


def sqlite_motoru(yol) -> sa.Engine:
    """`gecici_veritabani`nın dosyasına bakan motor; testin sonunda `dispose()`."""
    return sa.create_engine(f"sqlite:///{yol}")


def indeksler(motor, tablo: str) -> dict[str, list[str]]:
    return {i["name"]: i["column_names"]
            for i in sa.inspect(motor).get_indexes(tablo)}


def sutunlar(motor, tablo: str) -> list[str]:
    return [c["name"] for c in sa.inspect(motor).get_columns(tablo)]


def sema(motor) -> list[tuple]:
    """SQLite'ın sakladığı şema metni — tablo yeniden kurulursa ya da bir
    sütunun tipi değişirse bu değişir."""
    with motor.begin() as b:
        return list(b.execute(sa.text(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE name != 'alembic_version' ORDER BY type, name")))
