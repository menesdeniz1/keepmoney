"""yabanci anahtar indeksleri

Beş yabancı anahtar sütununa indeks (denetim 3. tur):

    watches.product_id     worker'ın "bu ürünü kim izliyor" sorgusu;
                           `uix_watch_user_product` `user_id` ile BAŞLIYOR,
                           `product_id` ile arama onu kullanamaz.
    sources.product_id     ürün detayı ve her tarama turu kaynakları ürüne
                           göre çekiyor.
    watch_sets.user_id     kullanıcının setleri.
    set_uyeleri.set_id     birincil anahtar `watch_id` ile BAŞLIYOR; "bu setin
                           üyeleri" ve set silinince CASCADE taraması onu
                           kullanamaz.
    alerts.watch_id        izleme silinince ON DELETE SET NULL bu sütunu
                           tarıyor.

Önce mevcutlar kontrol edildi: bu sütunlarla BAŞLAYAN indeks ya da kısıt
yoktu (`ix_alerts_user_created` `user_id` ile, `ix_price_readings_product_ts`
başka tabloda).

BATCH KULLANILMIYOR — bkz. `c5f2a71e8d40`'ın gerekçesi: `batch_alter_table`
SQLite'ta tabloyu DROP+yeniden kuruyor ve gerçek veri varken yabancı anahtar
kısıtları patlıyor (ya da ON DELETE kuralları sessizce tetikleniyor). Düz
`CREATE INDEX`/`DROP INDEX` iki motorda da tabloyu yeniden kurmadan çalışır.

Revision ID: ffefea117eb9
Revises: 846b4730b906
Create Date: 2026-12-02 12:00:00.000000

"""
from collections.abc import Sequence

from alembic import op

revision: str = 'ffefea117eb9'
down_revision: str | Sequence[str] | None = '846b4730b906'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (indeks adı, tablo, sütun) — adlar `index=True`nun ürettiği `ix_<tablo>_<sütun>`
# düzeninde; modelle (models.py) birebir aynı olmalı.
INDEKSLER = (
    ("ix_watches_product_id", "watches", "product_id"),
    ("ix_sources_product_id", "sources", "product_id"),
    ("ix_watch_sets_user_id", "watch_sets", "user_id"),
    ("ix_set_uyeleri_set_id", "set_uyeleri", "set_id"),
    ("ix_alerts_watch_id", "alerts", "watch_id"),
)


def upgrade() -> None:
    for ad, tablo, sutun in INDEKSLER:
        op.create_index(ad, tablo, [sutun], unique=False)


def downgrade() -> None:
    for ad, tablo, _ in reversed(INDEKSLER):
        op.drop_index(ad, table_name=tablo)
