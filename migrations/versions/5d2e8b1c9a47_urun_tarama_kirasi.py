"""ürün tarama kirası (çoklu worker)

`products.kira_bitis`: iki worker süreci aynı ürünü aynı anda taramasın diye
süreli kira (bkz. models.py ve MIMARI K67). Nullable, FK'siz, indekssiz.

BACKFILL YOK: NULL "kira yok" demek, göç sonrası her ürün hemen alınabilir.

BATCH_ALTER_TABLE KULLANILMADI — emsal `c7e5a92f1b4d`: nullable, FK'siz bir
sütunu SQLite'ın yerel `ALTER TABLE ADD/DROP COLUMN`u tabloyu yeniden
kurmadan ekleyip düşürüyor. Batch tabloyu DROP+CREATE ederdi ve yabancı
anahtarlar açıkken `products`a bağlı satırlar (kaynaklar, okumalar,
izlemeler) risk altına girerdi (DEVIR §5.19). `tests/test_gocler.py` bunu
gerçek veriyle doğruluyor.

Revision ID: 5d2e8b1c9a47
Revises: ffefea117eb9
Create Date: 2026-12-02 15:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '5d2e8b1c9a47'
down_revision: str | Sequence[str] | None = 'ffefea117eb9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("products", sa.Column("kira_bitis", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "kira_bitis")
