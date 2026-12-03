"""uyarı iletim ertelemesi (sessiz saat iletimi yönetir)

`alerts.iletim_sonrasi`: uyarı bu andan ÖNCE Telegram'a iletilmez (bkz.
models.py ve `bot/gonderici.bekleyenleri_gonder`). Sessiz saat artık uyarının
yazılmasını değil iletimini erteliyor. Nullable, FK'siz, indekssiz.

BACKFILL YOK: NULL "hemen ilet" demek; mevcut bekleyen uyarılar göçten sonra
bugünkü gibi gönderilir.

BATCH_ALTER_TABLE KULLANILMADI — `b6d1f4a8c3e2` ile aynı gerekçe: SQLite'ın
yerel `ALTER TABLE ADD/DROP COLUMN`u tabloyu yeniden kurmuyor; batch
`alerts`ı DROP+CREATE ederdi (DEVIR §5.19).

Revision ID: d8a4e2c6f1b7
Revises: b6d1f4a8c3e2
Create Date: 2026-12-03 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'd8a4e2c6f1b7'
down_revision: str | Sequence[str] | None = 'b6d1f4a8c3e2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("alerts",
                  sa.Column("iletim_sonrasi", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("alerts", "iletim_sonrasi")
