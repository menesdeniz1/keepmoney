"""SQLite eşzamanlılık ayarları (WAL + kilit beklemesi).

NEDEN VAR: API, tarayıcı ve bot ayrı süreçlerde aynı dosyayı kullanıyor.
Rollback günlüğünde uzun bir okuma (ör. gece yedeği) yazarı 5 sn bekletip
"database is locked" ile düşürüyordu. Bu testler ayarın gerçekten HER
bağlantıda — yalnızca uygulama motorunda değil, testlerin ve Alembic'in
kurduğu motorlarda da — uygulandığını ve WAL'ın vaat ettiği şeyi (okuyucu
yazarı bekletmez) yaptığını doğrular.
"""
from __future__ import annotations

import time

import sqlalchemy as sa
from sqlalchemy.pool import NullPool

from keepmoney import db  # noqa: F401 — `connect` dinleyicisi kaydolsun
from keepmoney.db import SQLITE_KILIT_BEKLEME_MS


def _motor(yol) -> sa.Engine:
    # NullPool: her `connect()` gerçekten yeni bir SQLite bağlantısı açsın,
    # yani iki bağlantı iki ayrı süreç gibi davransın.
    return sa.create_engine(f"sqlite:///{yol}", poolclass=NullPool)


def test_dosya_veritabani_wal_ve_kilit_beklemesiyle_acilir(tmp_path):
    motor = _motor(tmp_path / "wal.sqlite")
    with motor.connect() as b:
        assert b.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert b.exec_driver_sql("PRAGMA busy_timeout").scalar() == SQLITE_KILIT_BEKLEME_MS
        # Aynı dinleyicideki eski ayar bozulmamış olmalı.
        assert b.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1


def test_bellek_ici_veritabani_etkilenmez():
    """`:memory:` WAL desteklemez; dinleyici hata vermeden geçmeli."""
    motor = sa.create_engine("sqlite://")
    with motor.connect() as b:
        assert b.exec_driver_sql("PRAGMA journal_mode").scalar() == "memory"
        assert b.exec_driver_sql("PRAGMA busy_timeout").scalar() == SQLITE_KILIT_BEKLEME_MS
        assert b.exec_driver_sql("SELECT 1").scalar() == 1


def test_acik_okuma_islemi_yazari_bekletmez(tmp_path):
    """Rollback günlüğünde bu senaryo yazarı okuma bitene kadar bekletir;
    WAL'da yazar hemen commit eder, okuyucu kendi anlık görüntüsünü görür."""
    yol = tmp_path / "eszamanli.sqlite"
    motor = _motor(yol)
    with motor.begin() as b:
        b.exec_driver_sql("CREATE TABLE t (x INTEGER)")
        b.exec_driver_sql("INSERT INTO t VALUES (1)")

    okuyucu = motor.raw_connection()
    try:
        ham = okuyucu.driver_connection
        ham.execute("BEGIN")
        assert ham.execute("SELECT count(*) FROM t").fetchone()[0] == 1

        with _motor(yol).connect() as yazar:
            # Bekleme SIFIR: kilit beklenseydi test 15 sn sonra değil, HEMEN
            # "database is locked" ile kırılsın.
            yazar.exec_driver_sql("PRAGMA busy_timeout=0")
            t0 = time.monotonic()
            yazar.exec_driver_sql("INSERT INTO t VALUES (2)")
            yazar.commit()
            assert time.monotonic() - t0 < 1.0

        # Okuyucu işlemi açıkken eski anlık görüntüyü görmeye devam eder.
        assert ham.execute("SELECT count(*) FROM t").fetchone()[0] == 1
        ham.execute("COMMIT")
        assert ham.execute("SELECT count(*) FROM t").fetchone()[0] == 2
    finally:
        okuyucu.close()
