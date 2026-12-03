"""Zaman dilimi politikası testleri.

Buradaki testler ürünün en sinsi hata kaynağını kapatıyor: gece yarısı
civarındaki okumaların YANLIŞ GÜNE yazılması. Türkiye UTC+3 olduğu için
UTC gününe göre gruplama, akşam 21:00'den sonraki her okumayı ertesi güne
kaydırırdı.
"""
from datetime import UTC, date, datetime, timedelta

from keepmoney.analiz import Okuma, gunluk_minimumlar
from keepmoney.zaman import (
    TR,
    sessiz_saat_bitisi,
    sessiz_saat_mi,
    tr_gun,
    tr_saat,
    utc_simdi,
)


def test_utc_simdi_naive_ve_utc():
    t = utc_simdi()
    assert t.tzinfo is None
    fark = abs((t - datetime.now(UTC).replace(tzinfo=None)).total_seconds())
    assert fark < 5


def test_tr_saat_naive_girdiyi_utc_kabul_eder():
    """DB'den gelen her şey naive UTC'dir."""
    tr = tr_saat(datetime(2026, 8, 15, 12, 0))
    assert tr.hour == 15          # UTC+3 (yaz/kış fark etmez, TR sabit +3)
    assert tr.tzinfo == TR


def test_tr_saat_aware_girdiyi_cevirir():
    tr = tr_saat(datetime(2026, 8, 15, 12, 0, tzinfo=UTC))
    assert tr.hour == 15


def test_tr_gun_gece_yarisi_kaymasi():
    """KRİTİK: UTC 22:00 = Türkiye'de ERTESİ GÜN 01:00.
    Bu okuma Türkiye takviminde 16 Ağustos'a aittir, 15'ine değil."""
    assert tr_gun(datetime(2026, 8, 15, 22, 0)) == date(2026, 8, 16)


def test_tr_gun_gunduz_kaymaz():
    assert tr_gun(datetime(2026, 8, 15, 9, 0)) == date(2026, 8, 15)


def test_gunluk_minimum_turkiye_gunune_gore_gruplar():
    """Aynı Türkiye gününe düşen iki okuma tek güne toplanmalı — biri UTC'de
    bir önceki güne düşse bile."""
    okumalar = [
        Okuma(datetime(2026, 8, 15, 21, 30), 1000),   # TR: 16 Ağu 00:30
        Okuma(datetime(2026, 8, 16, 6, 0), 900),      # TR: 16 Ağu 09:00
    ]
    g = gunluk_minimumlar(okumalar)
    assert g == {date(2026, 8, 16): 900}


def test_sessiz_saat_normal_aralik():
    # UTC 22:00 → TR 01:00, 0-8 aralığında
    assert sessiz_saat_mi(0, 8, datetime(2026, 8, 15, 22, 0)) is True
    # UTC 09:00 → TR 12:00, aralık dışı
    assert sessiz_saat_mi(0, 8, datetime(2026, 8, 15, 9, 0)) is False


def test_sessiz_saat_gece_yarisini_asan_aralik():
    # 23-7 aralığı: UTC 21:00 → TR 00:00 → içeride
    assert sessiz_saat_mi(23, 7, datetime(2026, 8, 15, 21, 0)) is True
    # UTC 12:00 → TR 15:00 → dışarıda
    assert sessiz_saat_mi(23, 7, datetime(2026, 8, 15, 12, 0)) is False


# ---------- sessiz saatin bitişi (iletim ertelemesi) ----------

def test_sessiz_saat_bitisi_ayni_gun_bitisi_doner():
    # UTC 23:00 (15 Ağu) → TR 02:00 (16 Ağu) → bitiş TR 08:00 = UTC 05:00 (16 Ağu)
    son = sessiz_saat_bitisi(0, 8, datetime(2026, 8, 15, 23, 0))
    assert son == datetime(2026, 8, 16, 5, 0)
    assert son.tzinfo is None, "dönüş naive UTC olmalı"


def test_sessiz_saat_bitisi_sinirlar():
    # TR 00:00 (= UTC 21:00 önceki gün) sessiz saatin İLK anı → TR 08:00
    assert sessiz_saat_bitisi(0, 8, datetime(2026, 8, 15, 21, 0)) == (
        datetime(2026, 8, 16, 5, 0))
    # TR 07:59:59 hâlâ içeride → aynı bitiş
    assert sessiz_saat_bitisi(0, 8, datetime(2026, 8, 16, 4, 59, 59)) == (
        datetime(2026, 8, 16, 5, 0))
    # TR 08:00 artık sessiz değil → None (`sessiz_saat_mi` ile tutarlı)
    assert sessiz_saat_bitisi(0, 8, datetime(2026, 8, 16, 5, 0)) is None
    # TR 23:59 (aralık 0-8, gece yarısını aşmıyor) → dışarıda
    assert sessiz_saat_bitisi(0, 8, datetime(2026, 8, 15, 20, 59)) is None


def test_sessiz_saat_bitisi_disarida_none():
    # UTC 09:00 → TR 12:00
    assert sessiz_saat_bitisi(0, 8, datetime(2026, 8, 15, 9, 0)) is None
    # Başlangıç = bitiş → hiç sessiz saat yok
    assert sessiz_saat_bitisi(8, 8, datetime(2026, 8, 15, 23, 0)) is None


def test_sessiz_saat_bitisi_gece_yarisini_asan_aralik():
    # 23-7: TR 23:30 (= UTC 20:30, 15 Ağu) → ERTESİ gün TR 07:00 = UTC 04:00 (16 Ağu)
    assert sessiz_saat_bitisi(23, 7, datetime(2026, 8, 15, 20, 30)) == (
        datetime(2026, 8, 16, 4, 0))
    # TR 03:00 (= UTC 00:00, 16 Ağu) → aynı gün TR 07:00
    assert sessiz_saat_bitisi(23, 7, datetime(2026, 8, 16, 0, 0)) == (
        datetime(2026, 8, 16, 4, 0))
    # TR 23:00 tam başlangıç → içeride
    assert sessiz_saat_bitisi(23, 7, datetime(2026, 8, 15, 20, 0)) == (
        datetime(2026, 8, 16, 4, 0))
    # TR 07:00 tam bitiş → dışarıda
    assert sessiz_saat_bitisi(23, 7, datetime(2026, 8, 16, 4, 0)) is None


def test_sessiz_saat_bitisi_yaz_kis_saati_yok():
    """Türkiye sabit UTC+3: kışın da (Ocak) yazın da (Temmuz) TR 08:00 =
    UTC 05:00. Avrupa'nın saat değiştirdiği gece de kayma yok."""
    for gun in (datetime(2026, 1, 15, 23, 0), datetime(2026, 7, 15, 23, 0),
                datetime(2026, 3, 28, 23, 0), datetime(2026, 10, 24, 23, 0)):
        son = sessiz_saat_bitisi(0, 8, gun)
        assert son == gun.replace(hour=5) + timedelta(days=1)


def test_sessiz_saat_bitisi_aware_girdiyi_kabul_eder():
    tr_0200 = datetime(2026, 8, 16, 2, 0, tzinfo=TR)
    assert sessiz_saat_bitisi(0, 8, tr_0200) == datetime(2026, 8, 16, 5, 0)


def test_sessiz_saat_bitisi_simdi_verilmezse_gercek_saat():
    """Varsayılan şimdi: sonuç ya None ya da gelecekte, en fazla bir gün."""
    son = sessiz_saat_bitisi(0, 8)
    simdi = utc_simdi()
    if sessiz_saat_mi(0, 8):
        assert son is not None and simdi < son <= simdi + timedelta(hours=8)
    else:
        assert son is None
