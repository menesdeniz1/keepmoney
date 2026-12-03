"""izleme ek maliyeti (kargo vb.)

`watches.ek_maliyet`: kullanıcının elle girdiği ek maliyet (F5). Hedef/acil,
set toplamı ve ALIM_SONRASI ürün fiyatı + bu tutarla karşılaştırılır (kural
`servisler/izleme.py::etkin_fiyat`). Nullable (NULL = ek maliyet yok),
FK'siz, indekssiz. Para sütunu: PostgreSQL'de NUMERIC(12,2), SQLite'ta FLOAT
(`models.Para`).

BACKFILL YOK: hiçbir izleme için ek maliyet bilinmiyor; mevcut satırlar NULL
kalır, davranışları değişmez.

BATCH_ALTER_TABLE KULLANILMADI — `e1a7c3d9b524` ile aynı gerekçe: SQLite'ın
yerel `ALTER TABLE ADD/DROP COLUMN`u tabloyu yeniden kurmuyor; batch
`watches`ı DROP+CREATE ederdi ve bağlı uyarılar/set üyelikleri yabancı
anahtar kurallarından etkilenirdi (DEVIR §5.19).

Revision ID: f5a7c2e9d184
Revises: f7b3c1d9e2a4
Create Date: 2026-12-03 21:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'f5a7c2e9d184'
down_revision: str | Sequence[str] | None = 'f7b3c1d9e2a4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# `models.Para` ile aynı tip — modelden içe aktarılmaz (göç, modelin o anki
# hâline bağlı kalmasın).
PARA = sa.Float().with_variant(sa.Numeric(12, 2, asdecimal=False), "postgresql")

# `test_gocler`in Para sütun listesi testi bunu okur.
PARA_SUTUNLARI = (("watches", "ek_maliyet"),)


def upgrade() -> None:
    op.add_column("watches", sa.Column("ek_maliyet", PARA, nullable=True))


def downgrade() -> None:
    op.drop_column("watches", "ek_maliyet")
