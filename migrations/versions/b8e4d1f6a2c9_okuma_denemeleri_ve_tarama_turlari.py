"""okuma denemeleri ve tarama turlari

M1 — iki yeni tablo:

    tarama_turlari     ürün tarayan her tura bir satır: tetik (tur / izleme /
                       set / gunluk), başlangıç, bitiş, `TaramaSonucu`
                       sayıları.
    okuma_denemeleri   her kaynak okuma denemesine bir satır: kaynak, zaman,
                       yöntem (çekim katmanı), HTTP kodu, sebep, süre, tur.

Yabancı anahtarlar: `okuma_denemeleri.source_id` → `sources.id` ON DELETE
CASCADE (deneme kaynağın parçası); `okuma_denemeleri.tur_id` →
`tarama_turlari.id` ON DELETE SET NULL (tur budanırken deneme kalsın).

YALNIZCA YENİ TABLO KURULUR: mevcut tablolara dokunulmaz, `batch_alter_table`
yok (DEVIR §5.19 tuzağı burada doğmaz). Geri alma iki tabloyu düşürür; içindeki
gözlem verisi gider, başka tabloya dokunulmaz. BACKFILL YOK: geçmiş denemeler
hiçbir yerde tutulmuyordu.

Revision ID: b8e4d1f6a2c9
Revises: f5a7c2e9d184
Create Date: 2026-12-04 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'b8e4d1f6a2c9'
down_revision: str | Sequence[str] | None = 'f5a7c2e9d184'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tarama_turlari",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tetik", sa.String(), nullable=False),
        sa.Column("baslangic", sa.DateTime(), nullable=False),
        sa.Column("bitis", sa.DateTime(), nullable=True),
        sa.Column("taranan_urun", sa.Integer(), nullable=False),
        sa.Column("okunan_kaynak", sa.Integer(), nullable=False),
        sa.Column("basarisiz_kaynak", sa.Integer(), nullable=False),
        sa.Column("ertelenen_kaynak", sa.Integer(), nullable=False),
        sa.Column("fiyat_degisen", sa.Integer(), nullable=False),
        sa.Column("uretilen_uyari", sa.Integer(), nullable=False),
        sa.Column("hata_sayisi", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tarama_turlari_baslangic", "tarama_turlari",
                    ["baslangic"], unique=False)

    op.create_table(
        "okuma_denemeleri",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("tur_id", sa.Integer(), nullable=True),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("yontem", sa.String(), nullable=True),
        sa.Column("http_kodu", sa.Integer(), nullable=True),
        sa.Column("sebep", sa.String(), nullable=False),
        sa.Column("sure_ms", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tur_id"], ["tarama_turlari.id"],
                                ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_okuma_denemeleri_source_ts", "okuma_denemeleri",
                    ["source_id", "ts"], unique=False)
    op.create_index("ix_okuma_denemeleri_tur_id", "okuma_denemeleri",
                    ["tur_id"], unique=False)
    op.create_index("ix_okuma_denemeleri_ts", "okuma_denemeleri",
                    ["ts"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_okuma_denemeleri_ts", table_name="okuma_denemeleri")
    op.drop_index("ix_okuma_denemeleri_tur_id", table_name="okuma_denemeleri")
    op.drop_index("ix_okuma_denemeleri_source_ts", table_name="okuma_denemeleri")
    op.drop_table("okuma_denemeleri")
    op.drop_index("ix_tarama_turlari_baslangic", table_name="tarama_turlari")
    op.drop_table("tarama_turlari")
