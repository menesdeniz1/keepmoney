"""Veritabanı bağlantısı.

Bağlantı adresi TEK kaynaktan gelir: `ayarlar().veritabani_url`.

Bu dosya bir zamanlar `os.environ["DATABASE_URL"]`i kendisi okuyordu; ayarlar
modülü eklendiğinde iki ayrı doğruluk kaynağı oluştu ve CI bunu yakaladı:
testler bir dosyaya, Alembic başka bir dosyaya yazıyordu. Bağlantı adresini
buradan başka hiçbir yerde okuma.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .ayarlar import ayarlar

VERITABANI_URL = ayarlar().veritabani_url

# check_same_thread: tarama worker'ı ayrı thread'lerden aynı oturumu kullanır.
_baglanti_args = (
    {"check_same_thread": False} if VERITABANI_URL.startswith("sqlite") else {}
)

engine = create_engine(VERITABANI_URL, connect_args=_baglanti_args, future=True)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


@event.listens_for(Engine, "connect")
def _sqlite_yabanci_anahtar(dbapi_baglanti, _):
    """SQLite'ta yabancı anahtar kısıtlarını AÇ.

    SQLite bunu varsayılan olarak KAPALI tutar — yani `ON DELETE` kuralları
    hiç çalışmaz ve bozuk referanslar sessizce kabul edilir. Postgres ise
    zorlar. Bu fark, "testler yeşil ama üretimde 500" üreten en sinsi
    kaynaklardan biri: uyarısı olan bir izlemeyi silmek Postgres'te yabancı
    anahtar ihlaliyle patlarken SQLite'ta sorunsuz görünüyordu ve o hâliyle
    337 test bunu göremiyordu.

    Dinleyici TEK BİR motora değil, `Engine` sınıfına bağlı: testler kendi
    motorlarını kuruyor ve yalnızca uygulama motoruna bağlansaydı testler
    yine gevşek kurallarla koşardı — yani düzeltme, düzeltmek istediği
    boşluğu kapatmazdı.

    Geliştirme veritabanı üretimle aynı katılıkta davranmalı.

    Aynı dinleyici SQLite eşzamanlılık ayarlarını da yapar
    (bkz. `_sqlite_eszamanlilik`). Alembic (`migrations/env.py`) kendi
    motorunu kuruyor ama `keepmoney.db`yi import ettiği için o motor da
    buradan geçer.
    """
    if isinstance(dbapi_baglanti, sqlite3.Connection):
        imlec = dbapi_baglanti.cursor()
        imlec.execute("PRAGMA foreign_keys=ON")
        imlec.close()
        _sqlite_eszamanlilik(dbapi_baglanti)


# Kilit beklemesi (ms). Python'un varsayılanı 5 sn (`sqlite3.connect`
# timeout=5.0; SQLAlchemy pysqlite lehçesi bunu değiştirmiyor). WAL ile
# okuyucular yazarı artık bloklamıyor; geriye yalnızca yazar-yazar sırası
# kalıyor ve bizdeki yazma işlemleri milisaniyeler sürüyor. 15 sn, yükte
# yavaşlamış bir diskte bile "database is locked" yerine beklemeyi seçer;
# ama sonsuz değil: gerçekten takılmış bir kilit, botun olay döngüsünü
# dakikalarca dondurmak yerine hata olarak görünür olsun.
SQLITE_KILIT_BEKLEME_MS = 15_000


def _sqlite_eszamanlilik(dbapi_baglanti: sqlite3.Connection) -> None:
    """WAL + açık kilit beklemesi.

    NEDEN: API, tarayıcı (zamanlayıcı) ve Telegram botu AYRI SÜREÇLER olarak
    aynı dosyayı kullanıyor. Varsayılan rollback günlüğünde bir OKUYUCU,
    yazarın commit'ini okuma bitene kadar bekletir. ÖLÇÜLDÜ: 6 sn süren bir
    okuma işlemi (ör. yavaş bir hedefe gece yedeği — `yedekle.sh` tek adımlı
    `backup` ile kaynağı baştan sona okur) sırasında başka süreçteki yazar
    5,4 sn sonra "database is locked" aldı; WAL'da aynı yazma 0,00 sn sürdü.
    WAL'da okuyucular anlık görüntüden okur, yazarı hiç bekletmez.

    SIRA ÖNEMLİ: önce `busy_timeout` — rollback'ten WAL'a ilk geçiş kısa bir
    özel kilit ister; başka süreç o an yazıyorsa hemen hata vermek yerine
    beklesin.

    `synchronous` BİLEREK varsayılanda (FULL) bırakıldı: NORMAL yalnızca
    commit başına bir fsync kazandırır, bizde commit sıklığı (ürün başına bir)
    bunu önemsiz kılıyor; karşılığında elektrik kesintisinde son işlemler
    kaybolabilir. Ürünün tek geri getirilemez varlığı fiyat geçmişi.

    `:memory:` veritabanında WAL olmaz; SQLite isteği hata vermeden "memory"
    döndürür, yani testlerin bellek içi motorları etkilenmez.
    """
    imlec = dbapi_baglanti.cursor()
    try:
        imlec.execute(f"PRAGMA busy_timeout={SQLITE_KILIT_BEKLEME_MS}")
        try:
            imlec.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError as e:
            # Geçiş 15 sn içinde kilit alamadıysa bağlantıyı DÜŞÜRME: bu
            # bağlantı eski kipte doğru çalışır, bir sonraki bağlantı
            # yeniden dener. Uygulamanın açılmaması, WAL'sız açılmasından kötü.
            logging.getLogger("keepmoney.db").warning(
                "SQLite WAL kipine geçilemedi, rollback günlüğüyle devam: %s", e)
    finally:
        imlec.close()


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI bağımlılığı. Testler bunu kendi oturumlarıyla değiştirir."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def sqlite_dizinini_hazirla(url: str = VERITABANI_URL) -> None:
    """SQLite dosya yolunun dizini yoksa oluşturur."""
    if not url.startswith("sqlite:///"):
        return
    yol = Path(url.removeprefix("sqlite:///"))
    if str(yol.parent) not in (".", ""):
        os.makedirs(yol.parent, exist_ok=True)


def init_db() -> None:
    """Tabloları doğrudan modelden oluşturur.

    SADECE geliştirme ve testler için. Üretimde şema `alembic upgrade head`
    ile yönetilir (bkz. docs/MIMARI.md K15) — `create_all` var olan tabloyu
    GÜNCELLEMEZ, sessizce eski şemayla devam eder.
    """
    from . import models  # noqa: F401 — modeller metadata'ya kaydolsun

    sqlite_dizinini_hazirla()
    Base.metadata.create_all(bind=engine)
