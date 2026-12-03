"""izleme kilit zamanı ("aldım" tarihi)

`watches.kilit_ts`: izlemenin kilitlendiği ("aldım" dendiği) an. Kural
servis katmanında (`servisler/izleme.py::guncelle`): kilit kapalıdan açığa
geçerken yazılır, kilit açılınca silinir, yeniden kilitlemede değişmez.
Nullable, FK'siz, indekssiz.

BACKFILL YOK: alım tarihi sonradan kurulamaz; göçten önce kilitlenmiş
satırlarda `kilit_ts` NULL kalır ("tarihi bilinmiyor").

BATCH_ALTER_TABLE KULLANILMADI — `d8a4e2c6f1b7` ile aynı gerekçe: SQLite'ın
yerel `ALTER TABLE ADD/DROP COLUMN`u tabloyu yeniden kurmuyor; batch
`watches`ı DROP+CREATE ederdi ve bağlı uyarılar/set üyelikleri yabancı
anahtar kurallarından etkilenirdi (DEVIR §5.19).

Revision ID: e1a7c3d9b524
Revises: d8a4e2c6f1b7
Create Date: 2026-12-03 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'e1a7c3d9b524'
down_revision: str | Sequence[str] | None = 'd8a4e2c6f1b7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("watches",
                  sa.Column("kilit_ts", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("watches", "kilit_ts")
