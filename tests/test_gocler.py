"""Göçlerin VERİYİ KORUDUĞUNU doğrulayan testler.

NEDEN VAR: `alembic check` yalnızca "model ile şema uyuşuyor mu" sorusunu
cevaplıyor — göçün veriyi taşıyıp taşımadığını değil. Aradaki fark gerçek bir
kayıpla öğrenildi:

`Watch.set_id` → `set_uyeleri` göçünün ilk hâli ara tabloyu önce kurup
satırları oraya yazıyor, sonra sütunu düşürüyordu. SQLite sütun düşürmeyi
desteklemediği için Alembic o adımda `watches` tablosunu DROP edip yeniden
kuruyor; yabancı anahtarlar açık olduğundan (bkz. db.py) `set_uyeleri`
üzerindeki ON DELETE CASCADE tetiklendi ve YENİ TAŞINAN SATIRLAR SİLİNDİ.
Göç hatasız tamamlandı, `alembic check` temiz dedi, üyelikler gitti.

Bu dosya göçü GERÇEK VERİYLE koşturur: önceki sürümde bir kayıt yaratır,
`upgrade head` yapar ve verinin karşı tarafta durduğunu doğrular.
"""
from __future__ import annotations

import pathlib

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

KOK = pathlib.Path(__file__).resolve().parents[1]

# Çoklu set üyeliğini getiren göç ve bir öncesi.
ONCEKI = "28f883ebaff7"
COKLU_SET = "a3c81f47b2d9"

# Ürün bağlam sütunlarını getiren göç (BACKLOG A1) ve bir öncesi.
BAGLAM_SUTUNLARI = "c7e5a92f1b4d"

# İzlemeye yüzde eşiği ve yeniden kurma süresi sütunlarını getiren göç
# (BACKLOG E1) — bir öncesi BAGLAM_SUTUNLARI.
YUZDE_ESIGI = "a9edb33fc2b8"

# `price_readings.fiyat`i nullable yapan + `stokta_var` ekleyen göç
# (BACKLOG B4) — bir öncesi YUZDE_ESIGI.
STOK_BOSLUKLARI = "864f6f6e8aa7"

# `users.oturum_surumu` — parola değişince eski token'ları düşüren sayaç.
# Bir öncesi STOK_BOSLUKLARI.
OTURUM_SURUMU = "c5f2a71e8d40"

# `alerts.telegram_deneme` — iletim kuyruğunun tıkanmasını önleyen sayaç.
TELEGRAM_DENEME = "846b4730b906"

# Yabancı anahtar sütunlarına eksik indeksler (denetim 3. tur).
YABANCI_ANAHTAR_INDEKSLERI = "ffefea117eb9"
BEKLENEN_INDEKSLER = {
    "watches": ("ix_watches_product_id", ["product_id"]),
    "sources": ("ix_sources_product_id", ["product_id"]),
    "watch_sets": ("ix_watch_sets_user_id", ["user_id"]),
    "set_uyeleri": ("ix_set_uyeleri_set_id", ["set_id"]),
    "alerts": ("ix_alerts_watch_id", ["watch_id"]),
}

# `products.kira_bitis` — çoklu worker için süreli ürün kirası.
URUN_KIRASI = "5d2e8b1c9a47"

# Para sütunları PostgreSQL'de NUMERIC(12,2); SQLite'ta bilinçli no-op.
PARA_ONDALIK = "8f3a6c2d1e95"

# `alerts.gonderim_kira_bitis` — çoklu worker'da çift Telegram gönderimini
# önleyen süreli sahiplenme.
UYARI_KIRASI = "b6d1f4a8c3e2"

# `alerts.iletim_sonrasi` — sessiz saat iletimi erteler (A3). Bir öncesi
# UYARI_KIRASI.
ILETIM_ERTELEMESI = "d8a4e2c6f1b7"

# `watches.kilit_ts` — "aldım" tarihi (E1). Bir öncesi ILETIM_ERTELEMESI.
KILIT_ZAMANI = "e1a7c3d9b524"

# `sources` kural sağlığı sütunları (F7). Bir öncesi KILIT_ZAMANI.
KURAL_SAGLIGI = "f7b3c1d9e2a4"

# `watches.ek_maliyet` — kargo / ek maliyet (F5). Bir öncesi KURAL_SAGLIGI.
EK_MALIYET = "f5a7c2e9d184"


@pytest.fixture
def gecici_veritabani(tmp_path, monkeypatch):
    """Boş bir SQLite dosyası + o dosyaya bakan alembic yapılandırması.

    Ayarlar `lru_cache`li ve `migrations/env.py` adresi ORADAN okuyor; bu
    yüzden ortam değişkeni ayarlanıp önbellek temizleniyor. Gerçek
    veritabanına dokunmamak kritik: göç testi tabloları yeniden kuruyor.
    """
    from keepmoney.ayarlar import ayarlar

    yol = tmp_path / "goc-denemesi.sqlite"
    monkeypatch.setenv("KEEPMONEY_VERITABANI_URL", f"sqlite:///{yol}")
    ayarlar.cache_clear()

    cfg = Config(str(KOK / "alembic.ini"))
    yield cfg, yol

    ayarlar.cache_clear()


def test_coklu_set_gocu_uyelikleri_korur(gecici_veritabani):
    """Göçten önce yazılan set üyeliği, göçten sonra ara tabloda olmalı."""
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, ONCEKI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text(
            "INSERT INTO products (id, ad) VALUES (1, 'Ekran Kartı'), "
            "(2, 'İşlemci')"))
        b.execute(sa.text(
            "INSERT INTO watch_sets (id, user_id, ad, hedef_butce) "
            "VALUES (1, 1, 'PC Toplama', 150000)"))
        # Biri sette, biri değil: göç ikisini de doğru işlemeli.
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id, set_id) "
            "VALUES (10, 1, 1, 1), (11, 1, 2, NULL)"))

    command.upgrade(cfg, COKLU_SET)

    with motor.begin() as b:
        uyelikler = list(b.execute(sa.text(
            "SELECT watch_id, set_id FROM set_uyeleri")))
        izlemeler = b.execute(sa.text("SELECT COUNT(*) FROM watches")).scalar()
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('watches')"))]
    motor.dispose()

    assert uyelikler == [(10, 1)], "set üyeliği göçte kayboldu"
    assert izlemeler == 2, "izlemeler göçte kayboldu"
    assert "set_id" not in sutunlar, "eski sütun düşürülmemiş"


def test_coklu_set_gocu_geri_alinabilir(gecici_veritabani):
    """Geri alma da veriyi taşımalı: üyelik `set_id` sütununa dönmeli.

    Çoklu üyelik tek sütuna sığmadığı için fazlası düşer — bu bilinçli ve
    göç dosyasında yazılı. Test EN AZ birinin döndüğünü doğruluyor.
    """
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, COKLU_SET)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO watch_sets (id, user_id, ad) VALUES (1, 1, 'Set'), "
            "(2, 1, 'İkinci set')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id) VALUES (10, 1, 1)"))
        # AYNI ürün İKİ sette — yeni modelin izin verdiği durum.
        b.execute(sa.text(
            "INSERT INTO set_uyeleri (watch_id, set_id) VALUES (10, 1), (10, 2)"))

    command.downgrade(cfg, ONCEKI)

    with motor.begin() as b:
        satir = b.execute(sa.text(
            "SELECT set_id FROM watches WHERE id = 10")).one()
    motor.dispose()

    assert satir[0] in (1, 2), "geri almada üyelik tamamen kayboldu"


def test_coklu_set_gocu_uyari_izleme_baglarini_korur(gecici_veritabani):
    """Göç `watches`i SQLite'ta yeniden kuruyor; `alerts.watch_id` üzerindeki
    ON DELETE SET NULL (f421f31ea3c8) o anda tetiklenirse göçten önceki
    BÜTÜN uyarıların izleme bağı sessizce NULL olur. Bağ korunmalı."""
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, ONCEKI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO watch_sets (id, user_id, ad) VALUES (1, 1, 'Set')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id, set_id) "
            "VALUES (10, 1, 1, 1)"))
        # Biri izlemeye bağlı, biri değil: göç ikisini de olduğu gibi bırakmalı.
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (1, 1, 10, 'DIP', 'b', 'm'), (2, 1, NULL, 'DIP', 'b', 'm')"))

    command.upgrade(cfg, COKLU_SET)

    with motor.begin() as b:
        uyarilar = list(b.execute(sa.text(
            "SELECT id, watch_id FROM alerts ORDER BY id")))
    motor.dispose()

    assert uyarilar == [(1, 10), (2, None)], "uyarının izleme bağı göçte kayboldu"


def test_coklu_set_gocu_geri_alinca_uyari_izleme_baglarini_korur(gecici_veritabani):
    """Aynı tuzak ters yönde: downgrade da `watches`i yeniden kuruyor."""
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, COKLU_SET)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id) VALUES (10, 1, 1)"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (1, 1, 10, 'DIP', 'b', 'm'), (2, 1, NULL, 'DIP', 'b', 'm')"))

    command.downgrade(cfg, ONCEKI)

    with motor.begin() as b:
        uyarilar = list(b.execute(sa.text(
            "SELECT id, watch_id FROM alerts ORDER BY id")))
    motor.dispose()

    assert uyarilar == [(1, 10), (2, None)], \
        "geri almada uyarının izleme bağı kayboldu"


def test_baglam_gocu_urun_ve_set_uyeligini_korur(gecici_veritabani):
    """A1 (ürün bağlam sütunları) veriyi bozmamalı — hem ürün satırını hem de
    üzerinden geçtiği `set_uyeleri` ara tablosunu.

    Bu göç `batch_alter_table` KULLANMIYOR (emsal: 9b47605c0346) — düz
    `add_column`/`drop_column`. Bilinçli seçim ama yine de gerçek veriyle
    doğrulanır: `products` tablosunu SQLite'ın tabloyu yeniden kurmadan
    değiştirdiğini varsaymak yerine ÖLÇMEK, tam da bu dosyanın var oluş
    sebebi (§5.19 — `alembic check` şemayı doğrular, veriyi değil)."""
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, COKLU_SET)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text(
            "INSERT INTO products (id, ad, guncel_fiyat) "
            "VALUES (1, 'Ekran Kartı', 45499)"))
        b.execute(sa.text(
            "INSERT INTO watch_sets (id, user_id, ad) VALUES (1, 1, 'Set')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id) VALUES (10, 1, 1)"))
        b.execute(sa.text(
            "INSERT INTO set_uyeleri (watch_id, set_id) VALUES (10, 1)"))

    command.upgrade(cfg, BAGLAM_SUTUNLARI)

    with motor.begin() as b:
        urun = b.execute(sa.text(
            "SELECT id, ad, guncel_fiyat FROM products")).one()
        uyelikler = list(b.execute(sa.text(
            "SELECT watch_id, set_id FROM set_uyeleri")))
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('products')"))]

    assert urun == (1, "Ekran Kartı", 45499), "ürün göçte bozuldu/kayboldu"
    assert uyelikler == [(10, 1)], "set üyeliği göçte kayboldu"
    for sutun in ("sinyal", "dip90", "medyan90", "yuzdelik", "gecmis_gun", "baglam_ts"):
        assert sutun in sutunlar, f"beklenen sütun eksik: {sutun}"

    command.downgrade(cfg, COKLU_SET)

    with motor.begin() as b:
        urun = b.execute(sa.text(
            "SELECT id, ad, guncel_fiyat FROM products")).one()
        uyelikler = list(b.execute(sa.text(
            "SELECT watch_id, set_id FROM set_uyeleri")))
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('products')"))]
    motor.dispose()

    assert urun == (1, "Ekran Kartı", 45499), "geri almada ürün bozuldu/kayboldu"
    assert uyelikler == [(10, 1)], "geri almada set üyeliği kayboldu"
    for sutun in ("sinyal", "dip90", "medyan90", "yuzdelik", "gecmis_gun", "baglam_ts"):
        assert sutun not in sutunlar, f"geri almada sütun düşürülmemiş: {sutun}"


def test_yuzde_esigi_gocu_izleme_verisini_korur(gecici_veritabani):
    """E1 (yüzde eşiği sütunları) `watches` tablosunu bozmamalı — ne kendi
    satırını (hedef_fiyat gibi mevcut alanlar) ne üzerinden geçtiği
    `set_uyeleri` ara tablosunu.

    `c7e5a92f1b4d` (A1) ile AYNI desen: `batch_alter_table` KULLANILMIYOR,
    düz `add_column`/`drop_column` — ama yine GERÇEK VERİYLE doğrulanır
    (§5.19 — `alembic check` şemayı doğrular, veriyi değil)."""
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, BAGLAM_SUTUNLARI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO watch_sets (id, user_id, ad) VALUES (1, 1, 'Set')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id, hedef_fiyat) "
            "VALUES (10, 1, 1, 5000)"))
        b.execute(sa.text(
            "INSERT INTO set_uyeleri (watch_id, set_id) VALUES (10, 1)"))

    command.upgrade(cfg, YUZDE_ESIGI)

    with motor.begin() as b:
        izleme = b.execute(sa.text(
            "SELECT id, hedef_fiyat FROM watches")).one()
        uyelikler = list(b.execute(sa.text(
            "SELECT watch_id, set_id FROM set_uyeleri")))
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('watches')"))]

    assert izleme == (10, 5000), "izleme göçte bozuldu/kayboldu"
    assert uyelikler == [(10, 1)], "set üyeliği göçte kayboldu"
    for sutun in ("dusus_yuzdesi", "yeniden_kur_gun"):
        assert sutun in sutunlar, f"beklenen sütun eksik: {sutun}"

    command.downgrade(cfg, BAGLAM_SUTUNLARI)

    with motor.begin() as b:
        izleme = b.execute(sa.text(
            "SELECT id, hedef_fiyat FROM watches")).one()
        uyelikler = list(b.execute(sa.text(
            "SELECT watch_id, set_id FROM set_uyeleri")))
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('watches')"))]
    motor.dispose()

    assert izleme == (10, 5000), "geri almada izleme bozuldu/kayboldu"
    assert uyelikler == [(10, 1)], "geri almada set üyeliği kayboldu"
    for sutun in ("dusus_yuzdesi", "yeniden_kur_gun"):
        assert sutun not in sutunlar, f"geri almada sütun düşürülmemiş: {sutun}"


def test_stok_bosluklari_gocu_fiyatli_okumalari_korur(gecici_veritabani):
    """B4 — göçten ÖNCE yazılmış (hepsi fiyatlı) okumalar bozulmamalı ve
    hepsi `stokta_var=True` almalı — "eski okumalar stokta sayılır" kabul
    ölçütü. `batch_alter_table` burada GEREKLİ (`fiyat`in NOT NULL kısıtı
    kaldırılıyor); testin var oluş sebebi tam da `alembic check`in bunu
    DOĞRULAMAMASI (şemayı kontrol eder, veriyi değil)."""
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, YUZDE_ESIGI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO sources (id, product_id, url, host, durum) "
            "VALUES (1, 1, 'https://m.com/u', 'm.com', 'OK')"))
        b.execute(sa.text(
            "INSERT INTO price_readings (id, source_id, product_id, fiyat, ts) "
            "VALUES (100, 1, 1, 45000, '2026-08-20 10:00:00'), "
            "(101, 1, 1, 44000, '2026-08-21 10:00:00')"))

    command.upgrade(cfg, STOK_BOSLUKLARI)

    with motor.begin() as b:
        okumalar = list(b.execute(sa.text(
            "SELECT id, fiyat, stokta_var FROM price_readings ORDER BY id")))
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('price_readings')"))]
    motor.dispose()

    assert okumalar == [(100, 45000, 1), (101, 44000, 1)], \
        "fiyatlı okumalar göçte bozuldu/kayboldu"
    assert "stokta_var" in sutunlar, "beklenen sütun eksik: stokta_var"


def test_stok_bosluklari_gocu_geri_alinca_stok_yok_satirlari_siler(gecici_veritabani):
    """Geri alma `fiyat`i yeniden NOT NULL yapıyor — göçten SONRA yazılmış
    `fiyat IS NULL` (stokta yok) satırlar bu kısıtla var olamaz, bilinçli
    olarak silinir. Fiyatlı satırlar dokunulmadan kalır."""
    cfg, yol = gecici_veritabani

    command.upgrade(cfg, STOK_BOSLUKLARI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO sources (id, product_id, url, host, durum) "
            "VALUES (1, 1, 'https://m.com/u', 'm.com', 'STOKTA_YOK')"))
        b.execute(sa.text(
            "INSERT INTO price_readings (id, source_id, product_id, fiyat, stokta_var, ts) "
            "VALUES (100, 1, 1, 45000, 1, '2026-08-20 10:00:00'), "
            "(101, 1, 1, NULL, 0, '2026-08-21 10:00:00')"))

    command.downgrade(cfg, YUZDE_ESIGI)

    with motor.begin() as b:
        kalanlar = list(b.execute(sa.text("SELECT id, fiyat FROM price_readings")))
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('price_readings')"))]
    motor.dispose()

    assert kalanlar == [(100, 45000)], "fiyatlı satır geri almada kaybolmamalı"
    assert "stokta_var" not in sutunlar, "geri almada sütun düşürülmemiş: stokta_var"


def test_oturum_surumu_gocu_kullanici_verisini_koruyor(gecici_veritabani):
    """BACKLOG dışı, güvenlik denetiminden gelen göç (users.oturum_surumu).

    Mevcut kullanıcılar 0'da başlamalı: token'ında `ver` olmayan açık
    oturumlar da 0 sayılıyor, yani göç KİMSENİN oturumunu kapatmamalı.
    """
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, STOK_BOSLUKLARI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id) VALUES (1, 1, 1)"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (1, 1, 1, 'DIP', 'b', 'm')"))

    command.upgrade(cfg, OTURUM_SURUMU)

    with motor.begin() as b:
        assert b.execute(sa.text("SELECT oturum_surumu FROM users")).scalar() == 0
        assert b.execute(sa.text("SELECT count(*) FROM watches")).scalar() == 1
        assert b.execute(sa.text("SELECT count(*) FROM alerts")).scalar() == 1
    motor.dispose()


def test_oturum_surumu_gocu_veri_varken_geri_alinabiliyor(gecici_veritabani):
    """BU TEST BİR ARIZADAN DOĞDU — ölçüldü.

    Göçün ilk hâli `op.batch_alter_table` kullanıyordu. Batch SQLite'ta
    tabloyu YENİDEN KURUYOR (`DROP TABLE users`) ve `PRAGMA foreign_keys=ON`
    (db.py) altında, `users`a bağlı GERÇEK SATIRLAR varken geri alma şununla
    patlıyor:

        sqlite3.IntegrityError: FOREIGN KEY constraint failed

    Boş veritabanında hiç görünmüyor — bu yüzden test veriyi ÖNCE yazıyor.
    Göç artık iki yönde de yerel `ALTER TABLE` kullanıyor (SQLite 3.35+),
    tablo yeniden kurulmadığı için hiçbir yabancı anahtar tetiklenmiyor.
    """
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, OTURUM_SURUMU)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi) "
            "VALUES (1, 'a@b.c', 'x', 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id) VALUES (1, 1, 1)"))
        b.execute(sa.text(
            "INSERT INTO watch_sets (id, user_id, ad) VALUES (1, 1, 'Set')"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (1, 1, 1, 'DIP', 'b', 'm')"))

    command.downgrade(cfg, STOK_BOSLUKLARI)

    with motor.begin() as b:
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('users')"))]
        assert "oturum_surumu" not in sutunlar
        # Asıl mesele: geri alma HİÇBİR SATIRI götürmemeli.
        assert b.execute(sa.text("SELECT count(*) FROM users")).scalar() == 1
        assert b.execute(sa.text("SELECT count(*) FROM watches")).scalar() == 1
        assert b.execute(sa.text("SELECT count(*) FROM watch_sets")).scalar() == 1
        assert b.execute(sa.text("SELECT count(*) FROM alerts")).scalar() == 1
    motor.dispose()


def test_telegram_deneme_gocu_bekleyen_uyarilari_dusurmuyor(gecici_veritabani):
    """Sayaç 0'dan başlamalı: göç, o an kuyrukta bekleyen bildirimlerin
    hiçbirini iptal etmemeli."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, OTURUM_SURUMU)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi, "
            "oturum_surumu) VALUES (1, 'a@b.c', 'x', 0, 0)"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, tur, baslik, mesaj, "
            "telegram_gonderildi) VALUES (1, 1, 'DIP', 'b', 'm', 0)"))

    command.upgrade(cfg, TELEGRAM_DENEME)

    with motor.begin() as b:
        satir = b.execute(sa.text(
            "SELECT telegram_deneme, telegram_gonderildi FROM alerts")).one()
    motor.dispose()
    assert satir == (0, 0), "bekleyen uyarı göçte bırakılmış sayılmamalı"


def test_telegram_deneme_gocu_veri_varken_geri_alinabiliyor(gecici_veritabani):
    """`c5f2a71e8d40` ile aynı tuzak: batch modu `alerts` tablosunu yeniden
    kurmaya kalkarsa gerçek veri varken patlar. Yerel ALTER kullanılıyor."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, TELEGRAM_DENEME)

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi, "
            "oturum_surumu) VALUES (1, 'a@b.c', 'x', 0, 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id) VALUES (1, 1, 1)"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (1, 1, 1, 'DIP', 'b', 'm')"))

    command.downgrade(cfg, OTURUM_SURUMU)

    with motor.begin() as b:
        sutunlar = [r[1] for r in b.execute(sa.text("PRAGMA table_info('alerts')"))]
        assert "telegram_deneme" not in sutunlar
        assert b.execute(sa.text("SELECT count(*) FROM alerts")).scalar() == 1
        assert b.execute(sa.text("SELECT count(*) FROM watches")).scalar() == 1
        assert b.execute(sa.text("SELECT count(*) FROM users")).scalar() == 1
    motor.dispose()


def _indeksler(motor, tablo: str) -> dict[str, list[str]]:
    return {i["name"]: i["column_names"]
            for i in sa.inspect(motor).get_indexes(tablo)}


def _indeks_verisi_kur(motor) -> None:
    with motor.begin() as b:
        b.execute(sa.text(
            "INSERT INTO users (id, email, password_hash, eposta_dogrulandi, "
            "oturum_surumu) VALUES (1, 'a@b.c', 'x', 0, 0)"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (1, 'Ürün')"))
        b.execute(sa.text(
            "INSERT INTO sources (id, product_id, url, host, durum) "
            "VALUES (1, 1, 'https://m.com/u', 'm.com', 'OK')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id) VALUES (1, 1, 1)"))
        b.execute(sa.text(
            "INSERT INTO watch_sets (id, user_id, ad) VALUES (1, 1, 'Set')"))
        b.execute(sa.text(
            "INSERT INTO set_uyeleri (watch_id, set_id) VALUES (1, 1)"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (1, 1, 1, 'DIP', 'b', 'm')"))


def _satir_sayilari(motor) -> dict[str, int]:
    with motor.begin() as b:
        return {t: b.execute(sa.text(f"SELECT count(*) FROM {t}")).scalar()
                for t in BEKLENEN_INDEKSLER}


def test_yabanci_anahtar_indeksleri_gocu_indeksleri_kuruyor(gecici_veritabani):
    """Beş yabancı anahtar sütununa indeks: `watches.product_id` (worker'ın
    ürün → izleyenler sorgusu), `sources.product_id`, `watch_sets.user_id`,
    `set_uyeleri.set_id` (birincil anahtar `watch_id` ile BAŞLIYOR, `set_id`
    ile arama onu kullanamaz), `alerts.watch_id` (izleme silinince ON DELETE
    SET NULL bu sütunu tarıyor). Göç veriye dokunmamalı."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, TELEGRAM_DENEME)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _indeks_verisi_kur(motor)
    for tablo, (ad, _) in BEKLENEN_INDEKSLER.items():
        assert ad not in _indeksler(motor, tablo), f"{ad} göçten önce var"

    command.upgrade(cfg, YABANCI_ANAHTAR_INDEKSLERI)

    for tablo, (ad, sutunlar) in BEKLENEN_INDEKSLER.items():
        assert _indeksler(motor, tablo).get(ad) == sutunlar, f"{ad} kurulmamış"
    assert set(_satir_sayilari(motor).values()) == {1}, "göç veriye dokundu"
    motor.dispose()


def test_yabanci_anahtar_indeksleri_gocu_veri_varken_geri_alinabiliyor(
        gecici_veritabani):
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, YABANCI_ANAHTAR_INDEKSLERI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _indeks_verisi_kur(motor)

    command.downgrade(cfg, TELEGRAM_DENEME)

    for tablo, (ad, _) in BEKLENEN_INDEKSLER.items():
        assert ad not in _indeksler(motor, tablo), f"{ad} geri almada kalmış"
    assert set(_satir_sayilari(motor).values()) == {1}, \
        "geri alma veriye dokundu"
    motor.dispose()


def test_head_indeksleri_modelle_birebir(gecici_veritabani):
    """Model ↔ göç tutarlılığı: `upgrade head` sonrası bu beş tablodaki
    indeksler (ad + sütun) modelin (`Base.metadata`) tanımıyla AYNI olmalı.
    Biri modele eklenip göçü unutulursa `create_all` kullanan testler
    yeşil kalır ama üretim şemasında indeks olmaz."""
    from keepmoney import models  # noqa: F401 — metadata dolsun
    from keepmoney.db import Base

    cfg, yol = gecici_veritabani
    command.upgrade(cfg, "head")

    motor = sa.create_engine(f"sqlite:///{yol}")
    for tablo in BEKLENEN_INDEKSLER:
        model = {i.name: [c.name for c in i.columns]
                 for i in Base.metadata.tables[tablo].indexes}
        assert _indeksler(motor, tablo) == model, f"{tablo}: model ≠ göç"
    motor.dispose()

def _urun_verisi_kur(motor) -> None:
    """`products`a bağlı her tablodan bir satır: tablo yeniden kurulursa
    (batch) yabancı anahtar kuralları bunları etkiler — §5.19."""
    _indeks_verisi_kur(motor)
    with motor.begin() as b:
        b.execute(sa.text(
            "UPDATE products SET guncel_fiyat = 45499.9 WHERE id = 1"))
        b.execute(sa.text(
            "UPDATE watches SET hedef_fiyat = 40000 WHERE id = 1"))
        b.execute(sa.text(
            "INSERT INTO price_readings (id, source_id, product_id, fiyat, ts) "
            "VALUES (1, 1, 1, 45499.9, '2026-12-01 10:00:00')"))


def _urun_satirlari(motor) -> dict[str, list]:
    with motor.begin() as b:
        return {
            "products": list(b.execute(sa.text(
                "SELECT id, ad, guncel_fiyat FROM products"))),
            "watches": list(b.execute(sa.text(
                "SELECT id, product_id, hedef_fiyat FROM watches"))),
            "price_readings": list(b.execute(sa.text(
                "SELECT id, product_id, fiyat FROM price_readings"))),
            "sources": list(b.execute(sa.text("SELECT id, product_id FROM sources"))),
            "set_uyeleri": list(b.execute(sa.text(
                "SELECT watch_id, set_id FROM set_uyeleri"))),
            "alerts": list(b.execute(sa.text("SELECT id, watch_id FROM alerts"))),
        }


def _sutunlar(motor, tablo: str) -> list[str]:
    return [c["name"] for c in sa.inspect(motor).get_columns(tablo)]


def test_urun_kirasi_gocu_sutunu_ekler_veriye_dokunmaz(gecici_veritabani):
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, YABANCI_ANAHTAR_INDEKSLERI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _urun_verisi_kur(motor)
    once = _urun_satirlari(motor)

    command.upgrade(cfg, URUN_KIRASI)

    assert "kira_bitis" in _sutunlar(motor, "products")
    assert _urun_satirlari(motor) == once, "göç veriye dokundu"
    with motor.begin() as b:
        assert b.execute(sa.text(
            "SELECT kira_bitis FROM products")).scalar() is None

    command.downgrade(cfg, YABANCI_ANAHTAR_INDEKSLERI)

    assert "kira_bitis" not in _sutunlar(motor, "products")
    assert _urun_satirlari(motor) == once, "geri alma veriye dokundu"
    motor.dispose()


def _sema(motor) -> list[tuple]:
    """SQLite'ın sakladığı şema metni — tablo yeniden kurulursa ya da bir
    sütunun tipi değişirse bu değişir."""
    with motor.begin() as b:
        return list(b.execute(sa.text(
            "SELECT type, name, sql FROM sqlite_master "
            "WHERE name != 'alembic_version' ORDER BY type, name")))


def test_para_ondalik_gocu_sqlitede_sema_ve_veriye_dokunmaz(gecici_veritabani):
    """NUMERIC(12,2) yalnızca PostgreSQL'de uygulanır. SQLite'ta tip
    değiştirmenin tek yolu tabloyu yeniden kurmak (§5.19 tuzağı) — göç
    burada iki yönde de HİÇBİR ŞEY yapmamalı."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, URUN_KIRASI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _urun_verisi_kur(motor)
    sema, veri = _sema(motor), _urun_satirlari(motor)

    command.upgrade(cfg, PARA_ONDALIK)
    assert _sema(motor) == sema, "göç SQLite şemasını değiştirdi"
    assert _urun_satirlari(motor) == veri, "göç veriye dokundu"

    command.downgrade(cfg, URUN_KIRASI)
    assert _sema(motor) == sema, "geri alma SQLite şemasını değiştirdi"
    assert _urun_satirlari(motor) == veri, "geri alma veriye dokundu"
    motor.dispose()


def test_para_sutun_listeleri_modelle_birebir():
    """Göçlerin listeleri ile modelde `Para` tipli sütunlar aynı olmalı:
    modele yeni bir para sütunu eklenip göçe yazılmazsa PostgreSQL'de o sütun
    `alembic check`te fark verir; tersi de (göçte olup modelde Float kalan)
    aynı farkı verir. Para sütunu ekleyen her göç (`PARA_ONDALIK` sonrası)
    kendi `PARA_SUTUNLARI`nı taşır; geçmiş göç değiştirilmez."""
    import importlib.util

    from keepmoney import models
    from keepmoney.db import Base

    sutunlar = []
    for kimlik in (PARA_ONDALIK, EK_MALIYET):
        dosya = next((KOK / "migrations" / "versions").glob(f"{kimlik}_*.py"))
        spec = importlib.util.spec_from_file_location(f"para_gocu_{kimlik}", dosya)
        goc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(goc)
        sutunlar += list(goc.PARA_SUTUNLARI)

    modeldeki = {(t.name, c.name)
                 for t in Base.metadata.tables.values() for c in t.columns
                 if c.type is models.Para}
    assert set(sutunlar) == modeldeki
    assert len(sutunlar) == len(set(sutunlar))


def test_head_sqlitede_modelle_sema_farki_yok(gecici_veritabani):
    """CI'daki `alembic upgrade head && alembic check`in SQLite yarısı,
    test paketinin içinde: modeldeki `Para` tipi SQLite'ta FLOAT'a
    çözülmeli ki göçün SQLite'ta hiçbir şey yapmaması fark üretmesin."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from keepmoney import models  # noqa: F401 — metadata dolsun
    from keepmoney.db import Base

    cfg, yol = gecici_veritabani
    command.upgrade(cfg, "head")

    motor = sa.create_engine(f"sqlite:///{yol}")
    with motor.connect() as b:
        farklar = compare_metadata(MigrationContext.configure(b), Base.metadata)
    motor.dispose()
    assert farklar == []


def test_uyari_kirasi_gocu_sutunu_ekler_bekleyen_uyarilara_dokunmaz(gecici_veritabani):
    """Göç sonrası bekleyen uyarılar kirasız (NULL) olmalı — hemen
    gönderilebilsinler; ne bayrak ne sayaç değişmeli. Geri alma da tabloyu
    yeniden kurmadan sütunu düşürmeli (bağlı `watches` satırı durur)."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, PARA_ONDALIK)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _urun_verisi_kur(motor)
    with motor.begin() as b:
        b.execute(sa.text(
            "UPDATE alerts SET telegram_deneme = 2, telegram_gonderildi = 0"))
    once = _urun_satirlari(motor)

    command.upgrade(cfg, UYARI_KIRASI)

    assert "gonderim_kira_bitis" in _sutunlar(motor, "alerts")
    with motor.begin() as b:
        assert b.execute(sa.text(
            "SELECT telegram_gonderildi, telegram_deneme, gonderim_kira_bitis "
            "FROM alerts")).one() == (0, 2, None)
    assert _urun_satirlari(motor) == once, "göç veriye dokundu"

    command.downgrade(cfg, PARA_ONDALIK)

    assert "gonderim_kira_bitis" not in _sutunlar(motor, "alerts")
    assert _urun_satirlari(motor) == once, "geri alma veriye dokundu"
    motor.dispose()


def test_iletim_ertelemesi_gocu_sutunu_ekler_bekleyen_uyarilara_dokunmaz(
        gecici_veritabani):
    """Göç sonrası mevcut uyarılar ertelenmemiş (NULL = hemen) olmalı; ne
    bayrak ne sayaç ne kira değişmeli. Geri alma tabloyu yeniden kurmadan
    sütunu düşürmeli (bağlı `watches` satırı ve uyarılar durur)."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, UYARI_KIRASI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _urun_verisi_kur(motor)
    with motor.begin() as b:
        b.execute(sa.text(
            "UPDATE alerts SET telegram_deneme = 2, telegram_gonderildi = 0, "
            "gonderim_kira_bitis = '2026-12-03 10:00:00'"))
    once = _urun_satirlari(motor)
    sema_once = _sema(motor)

    command.upgrade(cfg, ILETIM_ERTELEMESI)

    assert "iletim_sonrasi" in _sutunlar(motor, "alerts")
    with motor.begin() as b:
        assert b.execute(sa.text(
            "SELECT telegram_gonderildi, telegram_deneme, gonderim_kira_bitis, "
            "iletim_sonrasi FROM alerts")).one() == (
                0, 2, "2026-12-03 10:00:00", None)
    assert _urun_satirlari(motor) == once, "göç veriye dokundu"

    command.downgrade(cfg, UYARI_KIRASI)

    assert "iletim_sonrasi" not in _sutunlar(motor, "alerts")
    assert _urun_satirlari(motor) == once, "geri alma veriye dokundu"
    with motor.begin() as b:
        assert b.execute(sa.text(
            "SELECT telegram_gonderildi, telegram_deneme, gonderim_kira_bitis "
            "FROM alerts")).one() == (0, 2, "2026-12-03 10:00:00")
    # Yerel DROP COLUMN: şema iki yönden sonra göç öncesiyle aynı (batch
    # tabloyu yeniden kursaydı CREATE metni değişirdi).
    assert _sema(motor) == sema_once
    motor.dispose()


def _kilitli_izlemeler(motor) -> list[tuple]:
    with motor.begin() as b:
        return list(b.execute(sa.text(
            "SELECT id, kilitli, kilitli_fiyat, hedef_fiyat FROM watches "
            "ORDER BY id")))


def test_kilit_zamani_gocu_sutunu_ekler_kilitli_satirlar_bos_kalir(
        gecici_veritabani):
    """Göçten önce kilitlenmiş izlemenin alım tarihi bilinmiyor: `kilit_ts`
    NULL kalır (backfill yok). Bağlı uyarılar ve set üyelikleri, satır
    sayıları iki yönde de korunur; geri alma tabloyu yeniden kurmadan
    sütunu düşürür."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, ILETIM_ERTELEMESI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _urun_verisi_kur(motor)
    with motor.begin() as b:
        b.execute(sa.text(
            "UPDATE watches SET kilitli = 1, kilitli_fiyat = 41000 WHERE id = 1"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (2, 'İkinci')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id, kilitli) "
            "VALUES (2, 1, 2, 0)"))
        b.execute(sa.text(
            "INSERT INTO set_uyeleri (watch_id, set_id) VALUES (2, 1)"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (2, 1, 2, 'HEDEF', 'b', 'm')"))
    once = _urun_satirlari(motor)
    izlemeler_once = _kilitli_izlemeler(motor)
    sayilar_once = _satir_sayilari(motor)
    sema_once = _sema(motor)
    assert sayilar_once["watches"] == 2 and sayilar_once["alerts"] == 2

    command.upgrade(cfg, KILIT_ZAMANI)

    assert "kilit_ts" in _sutunlar(motor, "watches")
    with motor.begin() as b:
        assert list(b.execute(sa.text(
            "SELECT id, kilit_ts FROM watches ORDER BY id"))) == [
                (1, None), (2, None)]
        # Yeni sütun yazılabilir (göç sonrası ilk "aldım").
        b.execute(sa.text(
            "UPDATE watches SET kilit_ts = '2026-12-03 18:00:00' WHERE id = 2"))
    assert _urun_satirlari(motor) == once, "göç veriye dokundu"
    assert _kilitli_izlemeler(motor) == izlemeler_once
    assert _satir_sayilari(motor) == sayilar_once

    command.downgrade(cfg, ILETIM_ERTELEMESI)

    assert "kilit_ts" not in _sutunlar(motor, "watches")
    assert _urun_satirlari(motor) == once, "geri alma veriye dokundu"
    assert _kilitli_izlemeler(motor) == izlemeler_once
    assert _satir_sayilari(motor) == sayilar_once
    assert _sema(motor) == sema_once            # tablo yeniden kurulmadı
    motor.dispose()


KURAL_SAGLIGI_SUTUNLARI = ("guven_referans", "guven_dusuk_seri", "son_baslik",
                           "baslik_referans", "baslik_farkli_seri")


def test_kural_sagligi_gocu_sutunlari_ekler_kaynak_verisine_dokunmaz(
        gecici_veritabani):
    """F7 — beş sütun yerinde eklenir (batch yok, tablo yeniden kurulmaz):
    sayaçlar 0, metinler NULL (backfill yok; referans ilk okumada kurulur).
    Kaynağın mevcut verisi ve bağlı satırlar iki yönde de korunur."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, KILIT_ZAMANI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _urun_verisi_kur(motor)
    with motor.begin() as b:
        b.execute(sa.text("UPDATE sources SET son_guven = 'json-ld' WHERE id = 1"))
    once = _urun_satirlari(motor)
    sayilar_once = _satir_sayilari(motor)
    sema_once = _sema(motor)

    command.upgrade(cfg, KURAL_SAGLIGI)

    sutunlar = _sutunlar(motor, "sources")
    assert all(s in sutunlar for s in KURAL_SAGLIGI_SUTUNLARI)
    with motor.begin() as b:
        assert list(b.execute(sa.text(
            "SELECT son_guven, guven_referans, guven_dusuk_seri, son_baslik, "
            "baslik_referans, baslik_farkli_seri FROM sources"))) == [
                ("json-ld", None, 0, None, None, 0)]
    assert _urun_satirlari(motor) == once, "göç veriye dokundu"
    assert _satir_sayilari(motor) == sayilar_once

    command.downgrade(cfg, KILIT_ZAMANI)

    sutunlar = _sutunlar(motor, "sources")
    assert not [s for s in KURAL_SAGLIGI_SUTUNLARI if s in sutunlar]
    assert _urun_satirlari(motor) == once, "geri alma veriye dokundu"
    assert _satir_sayilari(motor) == sayilar_once
    with motor.begin() as b:
        assert b.execute(sa.text("SELECT son_guven FROM sources")).scalar() == "json-ld"
    assert _sema(motor) == sema_once            # tablo yeniden kurulmadı
    motor.dispose()


def test_ek_maliyet_gocu_sutunu_ekler_izlemelere_dokunmaz(gecici_veritabani):
    """F5 — `watches.ek_maliyet`: mevcut izlemelerde NULL (backfill yok).
    Kilitli izleme, ikinci izleme, set üyeliği ve uyarılar iki yönde de
    korunur; geri alma tabloyu yeniden kurmadan sütunu düşürür."""
    cfg, yol = gecici_veritabani
    command.upgrade(cfg, KURAL_SAGLIGI)

    motor = sa.create_engine(f"sqlite:///{yol}")
    _urun_verisi_kur(motor)
    with motor.begin() as b:
        b.execute(sa.text(
            "UPDATE watches SET kilitli = 1, kilitli_fiyat = 41000, "
            "kilit_ts = '2026-12-03 18:00:00' WHERE id = 1"))
        b.execute(sa.text("INSERT INTO products (id, ad) VALUES (2, 'İkinci')"))
        b.execute(sa.text(
            "INSERT INTO watches (id, user_id, product_id, kilitli) "
            "VALUES (2, 1, 2, 0)"))
        b.execute(sa.text(
            "INSERT INTO set_uyeleri (watch_id, set_id) VALUES (2, 1)"))
        b.execute(sa.text(
            "INSERT INTO alerts (id, user_id, watch_id, tur, baslik, mesaj) "
            "VALUES (2, 1, 2, 'HEDEF', 'b', 'm')"))
    once = _urun_satirlari(motor)
    izlemeler_once = _kilitli_izlemeler(motor)
    sayilar_once = _satir_sayilari(motor)
    sema_once = _sema(motor)
    assert sayilar_once["watches"] == 2 and sayilar_once["alerts"] == 2

    command.upgrade(cfg, EK_MALIYET)

    assert "ek_maliyet" in _sutunlar(motor, "watches")
    with motor.begin() as b:
        assert list(b.execute(sa.text(
            "SELECT id, ek_maliyet FROM watches ORDER BY id"))) == [
                (1, None), (2, None)]
        # Yeni sütun yazılabilir (göç sonrası ilk `ek-maliyet`).
        b.execute(sa.text("UPDATE watches SET ek_maliyet = 499.9 WHERE id = 2"))
        assert b.execute(sa.text(
            "SELECT ek_maliyet FROM watches WHERE id = 2")).scalar() == 499.9
    assert _urun_satirlari(motor) == once, "göç veriye dokundu"
    assert _kilitli_izlemeler(motor) == izlemeler_once
    assert _satir_sayilari(motor) == sayilar_once

    command.downgrade(cfg, KURAL_SAGLIGI)

    assert "ek_maliyet" not in _sutunlar(motor, "watches")
    assert _urun_satirlari(motor) == once, "geri alma veriye dokundu"
    assert _kilitli_izlemeler(motor) == izlemeler_once
    assert _satir_sayilari(motor) == sayilar_once
    assert _sema(motor) == sema_once            # tablo yeniden kurulmadı
    motor.dispose()
