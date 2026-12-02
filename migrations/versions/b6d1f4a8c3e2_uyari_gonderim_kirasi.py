"""uyarı gönderim kirası (çoklu worker)

`alerts.gonderim_kira_bitis`: iki worker süreci aynı bekleyen uyarıyı
Telegram'a iki kez göndermesin diye süreli sahiplenme (bkz. models.py ve
`bot/gonderici._sahiplen`). Nullable, FK'siz, indekssiz.

BACKFILL YOK: NULL "kimse sahiplenmedi" demek; bekleyen uyarılar göçten
hemen sonra gönderilebilir.

BATCH_ALTER_TABLE KULLANILMADI — `5d2e8b1c9a47` ve `c7e5a92f1b4d` ile aynı
gerekçe: SQLite'ın yerel `ALTER TABLE ADD/DROP COLUMN`u tabloyu yeniden
kurmuyor; batch `alerts`ı DROP+CREATE ederdi (DEVIR §5.19).

Revision ID: b6d1f4a8c3e2
Revises: 8f3a6c2d1e95
Create Date: 2026-12-02 18:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b6d1f4a8c3e2'
down_revision: str | Sequence[str] | None = '8f3a6c2d1e95'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("alerts",
                  sa.Column("gonderim_kira_bitis", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("alerts", "gonderim_kira_bitis")
