"""kaynak kural sağlığı (okuma yöntemi ve başlık referansları)

`sources` tablosuna F7 sütunları: okuma yöntemi referansı ve düşük okuma
serisi, son başlık, başlık referansı ve farklı başlık serisi (kurallar
`karar.guven_izle` / `karar.baslik_izle`). Yalnızca işaret için; uyarı
üretilmez.

BATCH_ALTER_TABLE KULLANILMADI — `e1a7c3d9b524` / `846b4730b906` ile aynı
gerekçe: SQLite'ın yerel `ALTER TABLE ADD/DROP COLUMN`u tabloyu yeniden
kurmuyor; batch `sources`ı DROP+CREATE ederdi ve bağlı `price_readings`
satırları yabancı anahtar kurallarından etkilenirdi (DEVIR §5.19).

BACKFILL YOK: başlık ve okuma yöntemi geçmişi hiç saklanmadı; referanslar
ilk taramada kurulur, göçten önceki değişimler görünmez. Sayaçlar
`server_default="0"` ile mevcut satırlarda 0.

Revision ID: f7b3c1d9e2a4
Revises: e1a7c3d9b524
Create Date: 2026-12-04 10:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'f7b3c1d9e2a4'
down_revision: str | Sequence[str] | None = 'e1a7c3d9b524'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SUTUNLAR = ("guven_referans", "guven_dusuk_seri", "son_baslik",
            "baslik_referans", "baslik_farkli_seri")


def upgrade() -> None:
    op.add_column("sources", sa.Column("guven_referans", sa.String(), nullable=True))
    op.add_column("sources", sa.Column("guven_dusuk_seri", sa.Integer(),
                                       nullable=False, server_default="0"))
    op.add_column("sources", sa.Column("son_baslik", sa.String(), nullable=True))
    op.add_column("sources", sa.Column("baslik_referans", sa.String(), nullable=True))
    op.add_column("sources", sa.Column("baslik_farkli_seri", sa.Integer(),
                                       nullable=False, server_default="0"))


def downgrade() -> None:
    for ad in reversed(SUTUNLAR):
        op.drop_column("sources", ad)
