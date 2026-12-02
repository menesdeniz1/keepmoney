"""para sütunları ondalık: PostgreSQL'de NUMERIC(12,2)

TL tutarı taşıyan 12 sütun PostgreSQL'de `FLOAT` (double precision) yerine
`NUMERIC(12, 2)` saklanır (bkz. models.py `Para`, MIMARI K68). Uygulama
tarafında değerler `float` gelmeye devam eder (`asdecimal=False`).
`products.puan` para değil, FLOAT kalır.

YALNIZCA POSTGRESQL'DE ÇALIŞIR — SQLite'ta bilinçli olarak HİÇBİR ŞEY YAPMAZ:

  * SQLite `ALTER COLUMN ... TYPE` desteklemiyor; tip değiştirmenin tek yolu
    `batch_alter_table` ile tabloyu DROP+CREATE etmek. Yabancı anahtarlar
    açıkken (db.py) bu, bağlı satırlarda ON DELETE kurallarını tetikleyen
    tuzaktır (DEVIR §5.19, `a3c81f47b2d9`). `products` ve `watches` tam da
    çok sayıda bağlı tablosu olan tablolar.
  * Kazanç da yok: SQLite dinamik tipli, `NUMERIC` bildirilmiş sütuna bile
    ondalıklı değeri REAL olarak yazar.
  * Model bu ayrımı birebir yansıtıyor (`Float().with_variant(Numeric,
    "postgresql")`), bu yüzden `alembic check` iki motorda da fark görmez:
    SQLite'ta model de veritabanı da FLOAT, PostgreSQL'de ikisi de NUMERIC.

PostgreSQL'de dikkat:
  * `ALTER COLUMN TYPE` tabloyu YENİDEN YAZAR ve sürdükçe ACCESS EXCLUSIVE
    kilit tutar — en büyük tablo `price_readings`. Göç, worker ve API
    durdurulmuşken koşmalı.
  * Değerler kuruşa YUVARLANIR (`::numeric(12,2)`); 10 milyar TL ve üstü
    bir değer varsa göç "numeric field overflow" ile durur ve işlem geri
    alınır (yarım kalmaz — PostgreSQL DDL'i işlem içindedir).
  * downgrade `double precision`a döner; kuruşa yuvarlanmış değerler öyle
    kalır (kayıp geri gelmez, ama zaten kuruş altı anlamsızdı).

Revision ID: 8f3a6c2d1e95
Revises: 5d2e8b1c9a47
Create Date: 2026-12-02 16:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '8f3a6c2d1e95'
down_revision: str | Sequence[str] | None = '5d2e8b1c9a47'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (tablo, sütun) — models.py'de `Para` tipli sütunlarla BİREBİR aynı olmalı
# (`tests/test_gocler.py` bunu denetliyor). Hepsi nullable.
PARA_SUTUNLARI = (
    ("products", "guncel_fiyat"),
    ("products", "dip90"),
    ("products", "medyan90"),
    ("sources", "son_fiyat"),
    ("sources", "ikinci_fiyat"),
    ("sources", "bekleyen_fiyat"),
    ("price_readings", "fiyat"),
    ("watch_sets", "hedef_butce"),
    ("watches", "hedef_fiyat"),
    ("watches", "acil_fiyat"),
    ("watches", "kilitli_fiyat"),
    ("watches", "son_bildirim_fiyat"),
)

# Göç dosyası modelden içe aktarmaz: model ileride değişirse geçmiş göç
# değişmemeli. Değerler `models.Para`nın PostgreSQL varyantıyla aynı.
ONDALIK = sa.Numeric(12, 2, asdecimal=False)


def _postgresql_mi() -> bool:
    # `op.get_bind()` çevrimdışı (`--sql`) modda yok; bağlam her iki modda var.
    return op.get_context().dialect.name == "postgresql"


def upgrade() -> None:
    if not _postgresql_mi():
        return
    for tablo, sutun in PARA_SUTUNLARI:
        op.alter_column(
            tablo, sutun,
            type_=ONDALIK, existing_type=sa.Float(), existing_nullable=True,
            postgresql_using=f"{sutun}::numeric(12, 2)")


def downgrade() -> None:
    if not _postgresql_mi():
        return
    for tablo, sutun in reversed(PARA_SUTUNLARI):
        op.alter_column(
            tablo, sutun,
            type_=sa.Float(), existing_type=ONDALIK, existing_nullable=True,
            postgresql_using=f"{sutun}::double precision")
