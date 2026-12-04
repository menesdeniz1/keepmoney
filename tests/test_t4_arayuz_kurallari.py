"""T4 — arayüzün kendi hesapladığı kurallar servise.

Arayüz bazı kuralları kendisi hesaplıyordu; bot ve CLI aynı cevabı
veremiyordu. Her kural artık servis çıktısında ALAN; arayüz yalnızca
gösterir:

  • `UrunOzet.medyan_farki_yuzde` — güncel fiyatın 90 günlük medyana göre
    farkı (`analiz.medyan_farki_yuzde`, yuvarlanmaz: arayüzün eski hesabıyla
    birebir aynı sayı, sıralama ve gösterim değişmez).
  • `KaynakYaniti.tek_satici_belirgin_ucuz` — F6'nın güçlü uyarısı: ikinci
    en ucuz, en ucuzun 1,5 katından FAZLA (`karar.ikinci_orantisiz_mi`; bot
    kartı aynı fonksiyonu çağırır).
  • `UrunOzet.yuzde_uyarisi_kullanilabilir` / `yuzde_uyarisi_kalan_gun` —
    yüzde düşüş uyarısının istediği en az okuma günü
    (`analiz.UYARI_EN_AZ_GUN`).
  • `UrunOzet.firsat_icin_kalan_gun` — Fırsatlar listesinin varsayılan
    eşiğine (`izleme.FIRSAT_VARSAYILAN_EN_AZ_GUN`) kalan gün.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import analiz, cli, semalar
from keepmoney.api.app import uygulama_olustur
from keepmoney.db import get_db
from keepmoney.models import Product, Source
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import urun as urun_svc
from tests.test_bayat_fiyat import _api_girisi, _izleme

KOK = Path(__file__).resolve().parents[1]
ARAYUZ_SRC = KOK / "arayuz" / "src"
# `urun_svc.detay`in grafik noktası farkı eklenmeden önce bu veriyle ölçülen
# sorgu sayısı: fark bellekte hesaplanır, sorgu eklenmez.
DETAY_SORGU_SAYISI = 4


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


@pytest.fixture
def istemci(fabrika):
    app = uygulama_olustur()

    def test_db():
        s = fabrika()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c


# ─────────────────────────── medyan farkı ───────────────────────────

@pytest.mark.parametrize(("fiyat", "medyan", "beklenen"), [
    (900.0, 1000.0, -10.0),
    (1001.0, 3000.0, -66.63333333333334),   # yuvarlanmaz: arayüzün eski sayısı (JS)
    (1000.0, 1000.0, 0.0),
    (None, 1000.0, None),                    # fiyat yok
    (900.0, None, None),                     # medyan yok
    (900.0, 0.0, None),                      # medyan 0: bölme yok
])
def test_medyan_farki_yuzde_sinir_durumlari(fiyat, medyan, beklenen):
    assert analiz.medyan_farki_yuzde(fiyat, medyan) == beklenen


def test_medyan_farki_arayuzun_eski_formuluyle_ayni_sayi():
    """Arayüz `((g - m) / m) * 100` hesaplıyordu; aynı işlem sırası aynı
    kayan noktayı verir (sıralama ve `toFixed(1)` gösterimi değişmez)."""
    for g, m in [(1234.56, 999.99), (17.3, 19.9), (45999.0, 47250.5)]:
        assert analiz.medyan_farki_yuzde(g, m) == ((g - m) / m) * 100


# ─────────────────────── en az gün eşikleri ───────────────────────

@pytest.mark.parametrize(("gecmis_gun", "kalan", "kullanilabilir"), [
    (None, None, False),
    (0, 7, False),
    (6, 1, False),
    (7, 0, True),
    (30, 0, True),
])
def test_yuzde_uyarisi_esigi(gecmis_gun, kalan, kullanilabilir):
    u = SimpleNamespace(guncel_fiyat=None, medyan90=None, gecmis_gun=gecmis_gun)
    urun_svc.ozet_alanlarini_yaz(u)
    assert u.yuzde_uyarisi_kalan_gun == kalan
    assert u.yuzde_uyarisi_kullanilabilir is kullanilabilir


@pytest.mark.parametrize(("gecmis_gun", "kalan"), [
    (None, 7), (0, 7), (3, 4), (7, 0), (20, 0),
])
def test_firsat_icin_kalan_gun(gecmis_gun, kalan):
    u = SimpleNamespace(guncel_fiyat=None, medyan90=None, gecmis_gun=gecmis_gun)
    urun_svc.ozet_alanlarini_yaz(u)
    assert u.firsat_icin_kalan_gun == kalan


def test_firsat_esigi_firsatlar_ucunun_varsayilaniyla_ayni():
    u = SimpleNamespace(guncel_fiyat=None, medyan90=None, gecmis_gun=0)
    urun_svc.ozet_alanlarini_yaz(u)
    assert u.firsat_icin_kalan_gun == izleme_svc.FIRSAT_VARSAYILAN_EN_AZ_GUN


def test_yuzde_esigi_uyari_uretimiyle_tek_sabit():
    """Worker'ın yüzde ve dip kuralı (`uyari_uretimi.py`) aynı sabiti
    kullanır; orada sayı olarak yazılmış bir gün eşiği kalmaz."""
    kaynak = (KOK / "keepmoney" / "uyari_uretimi.py").read_text(encoding="utf-8")
    assert re.findall(r"gun_sayisi\s*>=\s*\d", kaynak) == []
    assert len(re.findall(r"gun_sayisi\s*>=\s*analiz\.UYARI_EN_AZ_GUN", kaynak)) == 2
    assert analiz.UYARI_EN_AZ_GUN == 7


# ─────────────────────── tek satıcı (F6) güçlü uyarı ───────────────────────

@pytest.mark.parametrize(("son", "ikinci", "beklenen"), [
    (1000.0, 1500.0, False),        # tam 1,5 kat: güçlü uyarı yok
    (1000.0, 1500.01, True),        # 1,5 katın üstü
    (1000.0, None, False),
    (None, 1500.01, False),
    (0.0, 10.0, False),             # en ucuz 0: oran yok
])
def test_kaynak_tek_satici_belirgin_ucuz(son, ikinci, beklenen):
    k = SimpleNamespace(id=1, url="https://akakce.com/x", host="akakce.com",
                        satici=None, son_fiyat=son, durum="OK", son_kontrol=None,
                        satici_sayisi=4, ikinci_fiyat=ikinci, son_guven=None,
                        guven_referans=None, baslik_referans=None, son_baslik=None)
    assert urun_svc._kaynak(k)["tek_satici_belirgin_ucuz"] is beklenen


def test_semalar_yeni_alanlari_tasir():
    alanlar = semalar.UrunOzet.model_fields
    for ad in ("medyan_farki_yuzde", "yuzde_uyarisi_kullanilabilir",
               "yuzde_uyarisi_kalan_gun", "firsat_icin_kalan_gun"):
        assert ad in alanlar
    assert "tek_satici_belirgin_ucuz" in semalar.KaynakYaniti.model_fields
    # Eski alanlar kalır (yalnızca ekleme).
    for ad in ("medyan90", "guncel_fiyat", "gecmis_gun"):
        assert ad in alanlar
    assert "tek_satici_notu" in semalar.KaynakYaniti.model_fields


# ─────────────────────── API ve CLI aynı alanları verir ───────────────────────

def _veri(db) -> dict[str, int]:
    e = "api@ornek.com"
    medyanli = _izleme(db, "Medyanli", fiyat=900.0, hedef=None, eposta=e,
                       sinyal="ucuz")          # gecmis_gun=10
    p = db.get(Product, medyanli.product_id)
    p.medyan90 = 1000.0
    k = db.query(Source).filter(Source.product_id == p.id).one()
    k.satici_sayisi, k.ikinci_fiyat = 3, 1400.0          # %55,6: belirgin
    yeni = _izleme(db, "Yeni", fiyat=900.0, hedef=None, eposta=e)
    p2 = db.get(Product, yeni.product_id)
    p2.gecmis_gun = 3
    db.commit()
    return {"medyanli": medyanli.id, "yeni": yeni.id}


BEKLENEN = {
    "medyanli": {"medyan_farki_yuzde": -10.0, "yuzde_uyarisi_kullanilabilir": True,
                 "yuzde_uyarisi_kalan_gun": 0, "firsat_icin_kalan_gun": 0},
    "yeni": {"medyan_farki_yuzde": None, "yuzde_uyarisi_kullanilabilir": False,
             "yuzde_uyarisi_kalan_gun": 4, "firsat_icin_kalan_gun": 4},
}


def _alanlar(urun: dict) -> dict:
    return {a: urun[a] for a in BEKLENEN["medyanli"]}


def test_api_liste_detay_ve_firsatlar_yeni_alanlari_tasir(istemci, db):
    b = _api_girisi(istemci)
    idler = _veri(db)
    liste = {k["id"]: k["urun"] for k in istemci.get("/api/izlemeler", headers=b).json()}
    for ad, i in idler.items():
        detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()["urun"]
        assert _alanlar(liste[i]) == BEKLENEN[ad], ad
        assert _alanlar(detay) == BEKLENEN[ad], ad
    detay = istemci.get(f"/api/izlemeler/{idler['medyanli']}", headers=b).json()["urun"]
    assert [k["tek_satici_belirgin_ucuz"] for k in detay["kaynaklar"]] == [True]
    # Eski alanlar değişmeden yanında.
    assert detay["kaynaklar"][0]["tek_satici_notu"] is True
    firsat = {k["id"]: k["urun"] for k in istemci.get("/api/firsatlar", headers=b).json()}
    assert _alanlar(firsat[idler["medyanli"]]) == BEKLENEN["medyanli"]


def test_cli_json_yeni_alanlari_tasir(fabrika, db, capsys):
    idler = _veri(db)
    assert cli.main(["liste", "--json"], oturum_fabrikasi=fabrika) == 0
    liste = {d["id"]: d["urun"] for d in json.loads(capsys.readouterr().out)}
    for ad, i in idler.items():
        assert _alanlar(liste[i]) == BEKLENEN[ad], ad
    assert cli.main(["detay", str(idler["medyanli"]), "--json"],
                    oturum_fabrikasi=fabrika) == 0
    detay = json.loads(capsys.readouterr().out)["urun"]
    assert _alanlar(detay) == BEKLENEN["medyanli"]
    assert detay["kaynaklar"][0]["tek_satici_belirgin_ucuz"] is True


# ─────────────────────── koruma: arayüzde kopya kalmasın ───────────────────────

def _arayuz_kaynaklari():
    for yol in sorted(ARAYUZ_SRC.rglob("*.ts*")):
        if "__tests__" in yol.parts or ".test." in yol.name:
            continue
        yield yol, yol.read_text(encoding="utf-8")


@pytest.mark.parametrize(("kalip", "kural"), [
    (r"guncel_fiyat\s*-\s*[\w.]*medyan90", "medyan farkı (`medyan_farki_yuzde`)"),
    # Grafik ipucu (`tooltipVerisi.ts`): noktanın fiyatı ile medyan.
    (r"\.fiyat\s*-\s*[\w.?]*medyan90|/\s*[\w.?]*medyan90\b",
     "nokta başına medyan farkı (`FiyatNoktasi.medyan_farki_yuzde`)"),
    (r"\*\s*1\.5\b", "F6 güçlü tek satıcı eşiği (`tek_satici_belirgin_ucuz`)"),
    (r"YUZDE_ESIGI_GUN|FIRSAT_ESIGI_GUN", "en az gün eşikleri (T4 alanları)"),
    # Kontrol noktası 2 — "fiyat eski" eşiği (`urun.FIYAT_ESKI_GUN`): sayı
    # sunucudan (`SistemOzeti.fiyat_eski_gun`, `Izleme.eski_fiyat_aciklamasi`).
    (r"\d+\s*günden eski", '"N günden eski" eşiği (`fiyat_eski_gun` / `eski_fiyat_aciklamasi`)'),
    # Kontrol noktası 2 — yeniden kurma varsayılanı (`analiz.
    # YENIDEN_KUR_VARSAYILAN_GUN`): arayüz `yeniden_kur_etkin_gun`ü kullanır.
    (r"YENIDEN_KUR_VARSAYILAN|yeniden_kur_gun\s*\?\?",
     "yeniden kurma varsayılanı (`yeniden_kur_etkin_gun`)"),
])
def test_arayuzde_tasinan_kural_kalmadi(kalip, kural):
    isabetler = [f"{yol.relative_to(KOK)}:{n}"
                 for yol, metin in _arayuz_kaynaklari()
                 for n, satir in enumerate(metin.splitlines(), 1)
                 if re.search(kalip, satir)]
    assert isabetler == [], f"{kural} arayüzde yeniden hesaplanıyor: {isabetler}"


# ─────────────────────── grafik noktası: medyan farkı ───────────────────────
#
# Grafik ipucu eskiden noktanın fiyatını detayın CANLI bağlamındaki medyanla
# (`UrunDetay.baglam.medyan90`; `FiyatGrafigi` → `tooltipVerisi`) arayüzde
# karşılaştırıyordu. Artık sunucu aynı medyanla noktaya yazar.

def _grafikli_urun(db, kaynak_sayisi: int = 2) -> Product:
    from datetime import timedelta

    from keepmoney.models import PriceReading
    from keepmoney.zaman import utc_simdi

    simdi = utc_simdi()
    p = Product(ad="Grafikli", guncel_fiyat=900.0, son_kontrol=simdi)
    db.add(p)
    db.commit()
    kaynaklar = []
    for n in range(kaynak_sayisi):
        k = Source(product_id=p.id, url=f"https://m{n}.com/u", host=f"m{n}.com",
                   durum="OK", son_fiyat=900.0 + n)
        db.add(k)
        kaynaklar.append(k)
    db.commit()
    for gun in range(10):
        for n, k in enumerate(kaynaklar):
            db.add(PriceReading(source_id=k.id, product_id=p.id,
                                fiyat=900.0 + gun * 37.5 + n * 11,
                                ts=simdi - timedelta(days=gun, hours=1)))
    db.commit()
    return p


def _noktalar(d: dict):
    yield from d["gecmis"]
    for s in d["seriler"]:
        yield from s["noktalar"]


def test_grafik_noktasi_medyan_farki_baglamin_medyaniyla(db):
    """İpucundaki sayı taşımadan öncekiyle aynı: noktanın fiyatı, detayın
    `baglam.medyan90`ı ile arayüzün eski `((f - m) / m) * 100` formülü."""
    d = urun_svc.detay(db, _grafikli_urun(db))
    medyan = d["baglam"]["medyan90"]
    assert medyan
    noktalar = list(_noktalar(d))
    assert len(d["seriler"]) == 2 and len(noktalar) > 20
    for n in noktalar:
        eski = ((n["fiyat"] - medyan) / medyan) * 100 if n["fiyat"] is not None else None
        assert n["medyan_farki_yuzde"] == eski, n


def test_grafik_noktasi_baglam_yoksa_fark_yok(db):
    p = _grafikli_urun(db)
    p.guncel_fiyat = None          # bağlam hesaplanmaz
    db.commit()
    d = urun_svc.detay(db, p)
    assert d["baglam"] is None
    assert [n["medyan_farki_yuzde"] for n in _noktalar(d)] == [None] * len(list(_noktalar(d)))


def test_grafik_noktasi_yeni_alani_tasir_eski_alanlar_ayni():
    assert set(semalar.FiyatNoktasi.model_fields) == {"gun", "fiyat", "stokta",
                                                       "medyan_farki_yuzde"}


def test_detay_sorgu_sayisi_degismedi(db):
    from sqlalchemy import event

    p = _grafikli_urun(db)
    sorgular: list[str] = []

    def yakala(conn, cursor, ifade, *a, **kw):
        sorgular.append(ifade)

    motor = db.get_bind()
    event.listen(motor, "before_cursor_execute", yakala)
    try:
        urun_svc.detay(db, p)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)
    assert len(sorgular) == DETAY_SORGU_SAYISI, sorgular


def test_api_ve_cli_detay_grafik_noktasinda_farki_tasir(istemci, fabrika, db, capsys):
    from keepmoney.models import User, Watch

    b = _api_girisi(istemci)
    p = _grafikli_urun(db)
    k = db.query(User).filter(User.email == "api@ornek.com").one()
    w = Watch(user_id=k.id, product_id=p.id)
    db.add(w)
    db.commit()
    api = istemci.get(f"/api/izlemeler/{w.id}", headers=b).json()["urun"]
    assert cli.main(["detay", str(w.id), "--json"], oturum_fabrikasi=fabrika) == 0
    cli_urun = json.loads(capsys.readouterr().out)["urun"]
    for urun in (api, cli_urun):
        m = urun["baglam"]["medyan90"]
        for n in _noktalar(urun):
            assert n["medyan_farki_yuzde"] == pytest.approx(
                ((n["fiyat"] - m) / m) * 100), n
