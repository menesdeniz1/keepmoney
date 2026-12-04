"""Y2 — söz verilen süreler gerçeği söylesin.

"İlk fiyat birkaç dakika içinde okunacak" sözü yalnızca zamanlayıcı
(worker) yakın zamanda tur attıysa verilir. Bilgi `tarama_turlari`ndan
(M1) gelir ve TEK yerde üretilir: `servisler/tarama.py::tarayici_durumu`.
Süre testleri `simdi` verir, uyumaz.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney.bot import kartlar
from keepmoney.models import TaramaTuru, User
from keepmoney.servisler import tarama as tarama_svc
from tests.test_bot import izleme, urun

SIMDI = datetime(2026, 12, 4, 12, 0, 0)
SOZ = "İlk fiyat birkaç dakika içinde okunacak"


@pytest.fixture
def db(motor):
    with sessionmaker(bind=motor)() as s:
        yield s


def _tur(db, baslangic: datetime, bitis: datetime | None = "ayni",
         tetik: str = "tur") -> TaramaTuru:
    tur = TaramaTuru(tetik=tetik, baslangic=baslangic,
                     bitis=baslangic if bitis == "ayni" else bitis)
    db.add(tur)
    db.commit()
    return tur


# ── Servis: tarayici_durumu ───────────────────────────────────────

def test_hic_tur_yoksa_calismiyor_ve_soz_verilmez(db):
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.son_tur is None
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                 "(henüz hiç tarama turu yapılmadı)")


def test_yakin_turda_soz_aynen_kalir(db):
    _tur(db, SIMDI - timedelta(minutes=12), SIMDI - timedelta(minutes=10))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is True
    assert d.son_tur == SIMDI - timedelta(minutes=10)      # bitiş sayılır
    assert d.ilk_fiyat_metni == SOZ


def test_eski_turda_soz_verilmez_son_tur_zamani_soylenir(db):
    _tur(db, SIMDI - timedelta(days=3))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                 "(son tarama turu: 3 gün önce)")
    # "Kapalı" diye İDDİA edilmez: yalnızca bilinen söylenir.
    assert "kapalı" not in d.ilk_fiyat_metni


def test_eski_tur_saat_olarak_soylenir(db):
    _tur(db, SIMDI - timedelta(hours=5))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.ilk_fiyat_metni.endswith("(son tarama turu: 5 saat önce)")


def test_yarim_kalan_turda_baslangic_sayilir(db):
    """`bitis` NULL = tur yarıda öldü (ya da şu an sürüyor): bilinen son an
    başlangıçtır."""
    _tur(db, SIMDI - timedelta(minutes=20), bitis=None)
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).son_tur == SIMDI - timedelta(minutes=20)
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).calisiyor is True


def test_yarim_kalan_eski_tur_soz_vermez(db):
    _tur(db, SIMDI - timedelta(days=2), bitis=None)
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni.endswith("(son tarama turu: 2 gün önce)")


def test_esik_siniri_dahil(db):
    esik = tarama_svc.TARAYICI_CALISIYOR_ESIGI
    _tur(db, SIMDI - esik)
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).calisiyor is True
    assert tarama_svc.tarayici_durumu(
        db, simdi=SIMDI + timedelta(seconds=1)).calisiyor is False


def test_olagan_araliktaki_acik_worker_iki_satir_arasinda_calisiyor_gorunur(db):
    """Açık worker, tek ürünü olağan 180 dk aralıkta: ürün son turdan tam
    3 saat sonra sıraya girer, yeni satır ancak sonraki dakikalık tikte
    yazılır. O arada da söz verilmeli (eşikteki pay bunun için)."""
    _tur(db, SIMDI - timedelta(hours=3, minutes=1))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is True
    assert d.ilk_fiyat_metni == tarama_svc.ILK_FIYAT_SOZU


def test_elle_izleme_ve_set_taramasi_zamanlayici_sayilmaz(db):
    """`tara --izleme/--set/--gunluk` yalnızca istenen ürünleri okur; yeni
    eklenen ürünü kimse almaz. Söz yalnızca `tur` tetikli satırla verilir."""
    for tetik in ("izleme", "set", "gunluk"):
        _tur(db, SIMDI - timedelta(minutes=1), tetik=tetik)
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.son_tur is None


def test_en_yeni_tur_sayilir(db):
    _tur(db, SIMDI - timedelta(days=5))
    _tur(db, SIMDI - timedelta(minutes=30))
    _tur(db, SIMDI - timedelta(days=1))
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).son_tur == SIMDI - timedelta(minutes=30)


@pytest.mark.parametrize("once, beklenen", [
    (timedelta(seconds=30), "az önce"),
    (timedelta(minutes=4), "4 dk önce"),
    (timedelta(hours=4), "4 saat önce"),
    (timedelta(hours=47), "47 saat önce"),
    (timedelta(hours=48), "2 gün önce"),
    (timedelta(days=12), "12 gün önce"),
])
def test_goreli_zaman_arayuzle_ayni_basamaklar(once, beklenen):
    """`arayuz/src/yardimcilar/bicim.ts::goreliZaman` ile aynı basamaklar."""
    assert tarama_svc.goreli_zaman(SIMDI - once, SIMDI) == beklenen


# ── Bot: eklendi_metni (worker açık / kapalı) ─────────────────────

def test_eklendi_metni_tarayici_calisirken_soz_verir(db):
    _tur(db, SIMDI - timedelta(minutes=5))
    w = izleme(db, urun(db, "Ekran Kartı"), hedef=45000)
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    metin = kartlar.eklendi_metni(w, 45000, d.ilk_fiyat_metni)
    assert metin.splitlines()[-1] == ("İlk fiyat birkaç dakika içinde okunacak; "
                                      "hedefe düşünce haber vereceğim.")


def test_eklendi_metni_tarayici_kapaliyken_soz_vermez(db):
    _tur(db, SIMDI - timedelta(days=3))
    w = izleme(db, urun(db, "Ekran Kartı"), hedef=45000)
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    metin = kartlar.eklendi_metni(w, 45000, d.ilk_fiyat_metni)
    assert "birkaç dakika" not in metin
    assert metin.splitlines()[-1] == (
        "İlk fiyat tarayıcı çalışınca okunacak (son tarama turu: 3 gün önce); "
        "hedefe düşünce haber vereceğim.")


def test_eklendi_metni_hic_tur_yokken_soz_vermez(db):
    w = izleme(db, urun(db, "Kulaklık"))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    metin = kartlar.eklendi_metni(w, None, d.ilk_fiyat_metni)
    assert metin.splitlines()[-1] == (
        "İlk fiyat tarayıcı çalışınca okunacak (henüz hiç tarama turu "
        "yapılmadı); hedefe düşünce haber vereceğim.")


@pytest.fixture
def uyg(motor, monkeypatch):
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))
    return uygulama


async def _link_ekle(db, uyg) -> str:
    db.add(User(email="y2@o.com", password_hash="x", telegram_chat_id="99"))
    db.commit()
    cevaplar: list[str] = []

    async def cevapla(metin, **kw):
        cevaplar.append(metin)

    await uyg.link_ekle(SimpleNamespace(text="https://magaza.com/urun-1",
                                        chat=SimpleNamespace(id="99"),
                                        answer=cevapla))
    return cevaplar[0]


async def test_link_ekle_tarayici_calisirken_soz_verir(db, uyg):
    """İşleyici durumu servisten alır (gerçek saatle: tur az önce)."""
    from keepmoney.zaman import utc_simdi

    _tur(db, utc_simdi() - timedelta(minutes=2))
    metin = await _link_ekle(db, uyg)
    assert "Takibe alındı" in metin
    assert "İlk fiyat birkaç dakika içinde okunacak;" in metin


async def test_link_ekle_tur_yokken_soz_vermez(db, uyg):
    metin = await _link_ekle(db, uyg)
    assert "Takibe alındı" in metin
    assert "birkaç dakika" not in metin
    assert "henüz hiç tarama turu yapılmadı" in metin


@pytest.mark.parametrize("tur_once", [None, timedelta(minutes=5), timedelta(days=3)])
def test_eklendi_metni_uc_durumda_da_v1_ile_temiz(db, tur_once):
    """Parantez, iki nokta ve rakam eski Markdown'da biçim üretmez."""
    from tests.test_bot import _v1_temiz

    if tur_once is not None:
        _tur(db, SIMDI - tur_once)
    w = izleme(db, urun(db, "Kingston_Fury"))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    duz, _ = _v1_temiz(kartlar.eklendi_metni(w, None, d.ilk_fiyat_metni))
    assert duz.splitlines()[-1] == f"{d.ilk_fiyat_metni}; hedefe düşünce haber vereceğim."
