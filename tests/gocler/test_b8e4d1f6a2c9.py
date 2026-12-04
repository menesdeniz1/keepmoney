"""`b8e4d1f6a2c9` — okuma_denemeleri ve tarama_turlari (M1).

Yalnızca yeni tablo kurar: mevcut tabloların şeması ve verisi iki yönde de
değişmemeli (batch yok, tablo yeniden kurulmaz). Geri alma iki tabloyu
düşürür; yeniden uygulama temiz çalışır.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import command

from tests.gocler.conftest import indeksler, sema, sqlite_motoru, sutunlar

ONCEKI = "f5a7c2e9d184"
REV = "b8e4d1f6a2c9"
YENI_TABLOLAR = ("okuma_denemeleri", "tarama_turlari")
ESKI_TABLOLAR = ("users", "products", "sources", "price_readings", "watches",
                 "watch_sets", "set_uyeleri", "alerts", "domain_health")


def _veri_kur(motor) -> None:
    """Önceki şemada gerçekçi bir kurulum: kullanıcı, ürün, iki kaynak (biri
    toplayıcı), fiyat geçmişi, izleme, set, uyarı, domain sağlığı."""
    with motor.begin() as b:
        for sql in (
            ("INSERT INTO users (id, email, password_hash, eposta_dogrulandi, "
            "oturum_surumu) VALUES (1, 'a@b.c', 'x', 1, 0)"),
            ("INSERT INTO products (id, ad, guncel_fiyat, son_kontrol) "
            "VALUES (1, 'SSD', 12999.9, '2026-12-03 10:00:00')"),
            ("INSERT INTO sources (id, product_id, url, host, durum, son_fiyat, "
            "hata_serisi, guven_dusuk_seri, baslik_farkli_seri) "
            "VALUES (1, 1, 'https://m.com/u', 'm.com', 'OK', 12999.9, 0, 0, 0)"),
            ("INSERT INTO sources (id, product_id, url, host, durum, toplayici, "
            "hata_serisi, guven_dusuk_seri, baslik_farkli_seri) "
            "VALUES (2, 1, 'https://t.com/u', 't.com', 'ENGELLI', 1, 4, 0, 0)"),
            ("INSERT INTO price_readings (id, source_id, product_id, fiyat, ts, "
            "stokta_var) VALUES (1, 1, 1, 12999.9, '2026-12-03 10:00:00', 1)"),
            ("INSERT INTO price_readings (id, source_id, product_id, fiyat, ts, "
            "stokta_var) VALUES (2, 1, 1, NULL, '2026-12-02 10:00:00', 0)"),
            ("INSERT INTO watches (id, user_id, product_id, hedef_fiyat, ek_maliyet) "
            "VALUES (1, 1, 1, 12000, 99.9)"),
            "INSERT INTO watch_sets (id, user_id, ad) VALUES (1, 1, 'Masa')",
            "INSERT INTO set_uyeleri (watch_id, set_id) VALUES (1, 1)",
            ("INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (1, 1, 1, 'KAYNAK_BOZUK', 'b', 'm')"),
            ("INSERT INTO domain_health (id, domain, basarili, basarisiz, son_durum) "
            "VALUES (1, 't.com', 3, 4, 'ENGELLI')"),
        ):
            b.execute(sa.text(sql))


def _veri(motor) -> dict[str, list]:
    with motor.begin() as b:
        return {t: list(b.execute(sa.text(f"SELECT * FROM {t} ORDER BY 1")))
                for t in ESKI_TABLOLAR}


def _eski_sema(motor) -> list[tuple]:
    return [s for s in sema(motor)
            if not any(t in s[1] for t in YENI_TABLOLAR)]


def _tablolar(motor) -> set[str]:
    return set(sa.inspect(motor).get_table_names())


def test_okuma_denemeleri_gocu_ileri_geri_ileri(gecici_veritabani):
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, ONCEKI)
    motor = sqlite_motoru(yol)
    _veri_kur(motor)
    veri_once, sema_once = _veri(motor), _eski_sema(motor)
    assert not _tablolar(motor) & set(YENI_TABLOLAR)

    # ── ileri ──
    command.upgrade(cfg, REV)
    assert set(YENI_TABLOLAR) <= _tablolar(motor)
    assert _veri(motor) == veri_once, "göç veriye dokundu"
    assert _eski_sema(motor) == sema_once, "göç mevcut tabloyu değiştirdi"
    assert sutunlar(motor, "okuma_denemeleri") == [
        "id", "source_id", "tur_id", "ts", "yontem", "http_kodu", "sebep", "sure_ms"]
    assert indeksler(motor, "okuma_denemeleri") == {
        "ix_okuma_denemeleri_source_ts": ["source_id", "ts"],
        "ix_okuma_denemeleri_tur_id": ["tur_id"],
        "ix_okuma_denemeleri_ts": ["ts"]}
    assert indeksler(motor, "tarama_turlari") == {
        "ix_tarama_turlari_baslangic": ["baslangic"]}
    fk = {f["referred_table"]: f["options"].get("ondelete")
          for f in sa.inspect(motor).get_foreign_keys("okuma_denemeleri")}
    assert fk == {"sources": "CASCADE", "tarama_turlari": "SET NULL"}

    # Yeni tablolar mevcut veriyle yazılabilir (yabancı anahtar kaynağa).
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO tarama_turlari (id, tetik, baslangic, bitis, taranan_urun, "
            "okunan_kaynak, basarisiz_kaynak, ertelenen_kaynak, fiyat_degisen, "
            "uretilen_uyari, hata_sayisi) VALUES (1, 'tur', '2026-12-04 10:00:00', "
            "'2026-12-04 10:01:00', 1, 1, 1, 1, 0, 0, 0)"))
        b.execute(sa.text(
            "INSERT INTO okuma_denemeleri (source_id, tur_id, ts, yontem, "
            "http_kodu, sebep, sure_ms) VALUES (2, 1, '2026-12-04 10:00:30', "
            "'requests', 403, 'engelli', 812)"))
        assert b.execute(sa.text(
            "SELECT count(*) FROM okuma_denemeleri")).scalar() == 1

    # ── geri ──
    command.downgrade(cfg, ONCEKI)
    assert not _tablolar(motor) & set(YENI_TABLOLAR)
    assert _veri(motor) == veri_once, "geri alma veriye dokundu"
    assert _eski_sema(motor) == sema_once, "geri alma mevcut tabloyu değiştirdi"

    # ── yeniden ileri ──
    command.upgrade(cfg, REV)
    assert set(YENI_TABLOLAR) <= _tablolar(motor)
    with motor.begin() as b:
        assert b.execute(sa.text(
            "SELECT count(*) FROM okuma_denemeleri")).scalar() == 0
    assert _veri(motor) == veri_once
    motor.dispose()
