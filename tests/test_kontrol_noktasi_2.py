"""Kontrol noktası 2 — yüzde görünen sayının tek kaynağı (Yol Haritası 2, §6).

Arayüzün kendi taşıdığı iki sunucu kuralı kopyası sunucu alanına bağlandı:

- "N günden eski" eşiği: `/api/sistem/ozet.fiyat_eski_gun` (panel tazelik
  satırı) ve izleme yanıtındaki hazır metin `eski_fiyat_aciklamasi` (kart,
  tablo ve detayda "fiyat eski" rozetinin title'ı). Sayı
  `urun.FIYAT_ESKI_GUN`dan.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import event

from keepmoney.servisler import urun as urun_svc
from keepmoney.zaman import utc_simdi
from tests.test_api import _fiyat_yasi_kur, db, istemci, kayit_ol, oturum_fabrikasi  # noqa: F401


def _select_sayisi(db, istemci, yol: str, basliklar: dict) -> int:  # noqa: F811
    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        if ifade.lstrip().upper().startswith("SELECT"):
            sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        assert istemci.get(yol, headers=basliklar).status_code == 200
    finally:
        event.remove(motor, "before_cursor_execute", yakala)
    return len(sorgular)


# ── "N günden eski" eşiği ─────────────────────────────────────────

def test_sistem_ozeti_fiyat_eski_gun_sunucu_sabitinden(istemci, monkeypatch):  # noqa: F811
    b = kayit_ol(istemci)
    assert istemci.get("/api/sistem/ozet", headers=b).json()["fiyat_eski_gun"] == 7
    monkeypatch.setattr(urun_svc, "FIYAT_ESKI_GUN", 9)
    assert istemci.get("/api/sistem/ozet", headers=b).json()["fiyat_eski_gun"] == 9


def test_eski_fiyat_aciklamasi_liste_ve_detayda(istemci, db):  # noqa: F811
    """Fiyatı eski, hedefin altında → açıklama dolu (eşik sayısıyla), liste
    ve detay aynı metin; taze ve hedefte → None."""
    b = kayit_ol(istemci)
    simdi = utc_simdi()
    eski = _fiyat_yasi_kur(istemci, db, b, "eski",
                           okumalar=[(1000.0, simdi - timedelta(days=10))],
                           son_kontrol=simdi)
    taze = _fiyat_yasi_kur(istemci, db, b, "taze",
                           okumalar=[(1000.0, simdi - timedelta(hours=1))],
                           son_kontrol=simdi)
    for i in (eski, taze):
        assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                             json={"hedef_fiyat": 1200}).status_code == 200

    beklenen = "Fiyat 7 günden eski: hedefin altında görünse de hedefte sayılmadı"
    liste = {r["id"]: r for r in istemci.get("/api/izlemeler", headers=b).json()}
    assert liste[eski]["eski_fiyatla_hedef_alti"] is True
    assert liste[eski]["eski_fiyat_aciklamasi"] == beklenen
    assert liste[taze]["hedefte"] is True
    assert liste[taze]["eski_fiyat_aciklamasi"] is None

    detay = istemci.get(f"/api/izlemeler/{eski}", headers=b).json()
    assert detay["eski_fiyat_aciklamasi"] == beklenen
    assert istemci.get(f"/api/izlemeler/{taze}",
                       headers=b).json()["eski_fiyat_aciklamasi"] is None


def test_eski_fiyat_aciklamasi_esigi_sunucu_sabitinden(istemci, db, monkeypatch):  # noqa: F811
    """Sabit değişirse metin de değişir: sayı tek yerde."""
    b = kayit_ol(istemci)
    simdi = utc_simdi()
    i = _fiyat_yasi_kur(istemci, db, b, "eski",
                        okumalar=[(1000.0, simdi - timedelta(days=10))],
                        son_kontrol=simdi)
    istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"hedef_fiyat": 1200})
    monkeypatch.setattr(urun_svc, "FIYAT_ESKI_GUN", 9)
    detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()
    assert detay["eski_fiyat_aciklamasi"].startswith("Fiyat 9 günden eski")


def test_eski_fiyat_aciklamasi_liste_sorgu_sayisini_artirmaz(istemci, db):  # noqa: F811
    """Alan bellekte üretilir: liste ucunun SELECT sayısı mevcut üst sınırda
    (`test_fiyat_yasi_liste_sorgu_sayisi_urun_sayisindan_bagimsiz`: ≤ 5)."""
    b = kayit_ol(istemci)
    simdi = utc_simdi()
    for n in range(3):
        i = _fiyat_yasi_kur(istemci, db, b, f"e-{n}",
                            okumalar=[(1000.0, simdi - timedelta(days=10))],
                            son_kontrol=simdi)
        istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"hedef_fiyat": 1200})
    assert _select_sayisi(db, istemci, "/api/izlemeler", b) <= 5
