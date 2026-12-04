"""Y2 — söz verilen süreler gerçeği söylesin.

"İlk fiyat birkaç dakika içinde okunacak" sözü yalnızca zamanlayıcı
(worker) yakın zamanda NABIZ bıraktıysa verilir. Nabız `tarama_turlari`nda
yerinde güncellenen tek `tetik == "nabiz"` satırıdır; zamanlayıcı her
tikinde (ürün tarasa da taramasa da) yazar, tek seferlik CLI `tara` yazmaz.
Karar ve metin TEK yerde üretilir: `servisler/tarama.py::tarayici_durumu`;
parantez içi bilgi (son tarama turunun yaşı) `tur` satırlarından gelir.
Süre testleri `simdi` verir, uyumaz.
"""
from __future__ import annotations

import ast
import asyncio
import pathlib
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import worker
from keepmoney import zamanlayici as zm
from keepmoney.bot import kartlar
from keepmoney.models import Product, Source, TaramaTuru, User, Watch, WatchSet
from keepmoney.servisler import tarama as tarama_svc
from keepmoney.throttle import HostThrottle
from tests.test_bot import izleme, urun
from tests.test_cli import KapanirSahteCekici, gunduz_gercek_telegram_kapali  # noqa: F401
from tests.test_worker import SahteCekici, urun_sayfasi

SIMDI = datetime(2026, 12, 4, 12, 0, 0)
SOZ = "İlk fiyat birkaç dakika içinde okunacak"
NABIZ = tarama_svc.NABIZ_TETIGI


@pytest.fixture
def db(motor):
    with sessionmaker(bind=motor)() as s:
        yield s


@pytest.fixture
def db_uretim(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def _tur(db, baslangic: datetime, bitis: datetime | None = "ayni",
         tetik: str = "tur") -> TaramaTuru:
    tur = TaramaTuru(tetik=tetik, baslangic=baslangic,
                     bitis=baslangic if bitis == "ayni" else bitis)
    db.add(tur)
    db.commit()
    return tur


def _nabiz(db, an: datetime) -> None:
    tarama_svc.nabiz_birak(db, simdi=an)


def _nabiz_satirlari(db) -> list[TaramaTuru]:
    db.expire_all()
    return db.query(TaramaTuru).filter(TaramaTuru.tetik == NABIZ).all()


# ── Servis: tarayici_durumu ───────────────────────────────────────

def test_hic_tur_yoksa_calismiyor_ve_soz_verilmez(db):
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.son_tur is None and d.son_nabiz is None
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                 "(henüz hiç tarama turu yapılmadı)")


def test_yakin_nabizda_soz_aynen_kalir(db):
    _tur(db, SIMDI - timedelta(minutes=12), SIMDI - timedelta(minutes=10))
    _nabiz(db, SIMDI - timedelta(minutes=1))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is True
    assert d.son_tur == SIMDI - timedelta(minutes=10)      # bitiş sayılır
    assert d.son_nabiz == SIMDI - timedelta(minutes=1)
    assert d.ilk_fiyat_metni == SOZ


def test_nabiz_yoksa_yakin_tur_soz_verdirmez_yalnizca_bilgi(db):
    """Geriye uyum: nabız satırı yok (eski veritabanı / worker yeni sürümle
    açılmamış). Söz yok, "kapalı" iddiası da yok; son turun yaşı söylenir."""
    _tur(db, SIMDI - timedelta(minutes=12), SIMDI - timedelta(minutes=10))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                 "(son tarama turu: 10 dk önce)")
    assert "kapalı" not in d.ilk_fiyat_metni


def test_eski_turda_soz_verilmez_son_tur_zamani_soylenir(db):
    _tur(db, SIMDI - timedelta(days=3))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                 "(son tarama turu: 3 gün önce)")
    # "Kapalı" diye İDDİA edilmez: yalnızca bilinen söylenir.
    assert "kapalı" not in d.ilk_fiyat_metni


def test_eski_nabizda_soz_verilmez_son_tur_soylenir(db):
    _tur(db, SIMDI - timedelta(hours=5))
    _nabiz(db, SIMDI - timedelta(hours=4))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                 "(son tarama turu: 5 saat önce)")


def test_eski_nabiz_tur_yoksa_hic_tur_yapilmadi_der(db):
    _nabiz(db, SIMDI - timedelta(days=1))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                 "(henüz hiç tarama turu yapılmadı)")


def test_eski_tur_saat_olarak_soylenir(db):
    _tur(db, SIMDI - timedelta(hours=5))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.ilk_fiyat_metni.endswith("(son tarama turu: 5 saat önce)")


def test_yarim_kalan_turda_baslangic_sayilir(db):
    """`bitis` NULL = tur yarıda öldü (ya da şu an sürüyor): bilinen son an
    başlangıçtır. Karar artık nabızdan: tur satırı tek başına söz verdirmez."""
    _tur(db, SIMDI - timedelta(minutes=20), bitis=None)
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.son_tur == SIMDI - timedelta(minutes=20)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni.endswith("(son tarama turu: 20 dk önce)")


def test_yarim_kalan_eski_tur_soz_vermez(db):
    _tur(db, SIMDI - timedelta(days=2), bitis=None)
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.ilk_fiyat_metni.endswith("(son tarama turu: 2 gün önce)")


def test_esik_siniri_dahil(db):
    esik = tarama_svc.TARAYICI_CALISIYOR_ESIGI
    _nabiz(db, SIMDI - esik)
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).calisiyor is True
    assert tarama_svc.tarayici_durumu(
        db, simdi=SIMDI + timedelta(seconds=1)).calisiyor is False


def test_esik_tik_araligini_ve_bir_urun_taramasini_ortur():
    """Eşik, nabızlar arasındaki olağan boşluktan (60 sn uyku; tek ürünün
    taranması) büyük, eski "3 saat 5 dk"dan çok küçük."""
    esik = tarama_svc.TARAYICI_CALISIYOR_ESIGI
    assert timedelta(seconds=zm.TUR_ARALIGI_SN) * 5 <= esik <= timedelta(minutes=15)


def test_seyrek_araliktaki_acik_worker_calisiyor_gorunur(db):
    """Açık worker, tek ürünü olağan 180 dk (ya da 24 saat) aralıkta: son
    tur satırı saatler önce ama boş tikler nabız bırakıyor — söz verilir."""
    _tur(db, SIMDI - timedelta(hours=20))
    _nabiz(db, SIMDI - timedelta(minutes=1))
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is True
    assert d.ilk_fiyat_metni == tarama_svc.ILK_FIYAT_SOZU


def test_elle_izleme_ve_set_taramasi_zamanlayici_sayilmaz(db):
    """`tara --izleme/--set/--gunluk` yalnızca istenen ürünleri okur; yeni
    eklenen ürünü kimse almaz. Bilgi yalnızca `tur` tetikli satırdan."""
    for tetik in ("izleme", "set", "gunluk"):
        _tur(db, SIMDI - timedelta(minutes=1), tetik=tetik)
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI)
    assert d.calisiyor is False
    assert d.son_tur is None


def test_nabiz_satiri_son_tur_sayilmaz(db):
    _nabiz(db, SIMDI - timedelta(minutes=1))
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).son_tur is None


def test_en_yeni_tur_sayilir(db):
    _tur(db, SIMDI - timedelta(days=5))
    _tur(db, SIMDI - timedelta(minutes=30))
    _tur(db, SIMDI - timedelta(days=1))
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).son_tur == SIMDI - timedelta(minutes=30)


# ── Servis: nabiz_birak ───────────────────────────────────────────

def test_nabiz_tek_satiri_yerinde_gunceller(db_uretim):
    db = db_uretim
    for dk in range(5):
        _nabiz(db, SIMDI + timedelta(minutes=dk))
    [satir] = _nabiz_satirlari(db)
    assert satir.baslangic == satir.bitis == SIMDI + timedelta(minutes=4)
    assert (satir.taranan_urun, satir.okunan_kaynak, satir.hata_sayisi) == (0, 0, 0)


def test_yarista_olusan_iki_nabiz_satiri_zararsiz(db_uretim):
    """İki worker ilk nabzı aynı anda yazarsa iki satır olabilir: sonraki
    nabız hepsini tazeler, okuma en yenisini alır, satır sayısı büyümez."""
    db = db_uretim
    _tur(db, SIMDI - timedelta(hours=1), tetik=NABIZ)
    _tur(db, SIMDI - timedelta(hours=2), tetik=NABIZ)
    _nabiz(db, SIMDI)
    satirlar = _nabiz_satirlari(db)
    assert len(satirlar) == 2
    assert {s.bitis for s in satirlar} == {SIMDI}
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).calisiyor is True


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


# ── Zamanlayıcı: her tik nabız bırakır ────────────────────────────

URL1 = "https://magaza.com/bir"


def _zamanlayici(monkeypatch, motor, cekici=None, saat=SIMDI) -> zm.Zamanlayici:
    """Gerçek `Tarayici`, sahte çekici, Telegram iletimi kapalı; nabız ve
    tarama saati sabit (`saat`)."""
    async def _iletme(self, db):
        return None

    monkeypatch.setattr(zm, "SessionLocal", sessionmaker(bind=motor, autoflush=False))
    monkeypatch.setattr(zm.Zamanlayici, "_uyarilari_ilet", _iletme)
    monkeypatch.setattr(tarama_svc, "utc_simdi", lambda: saat)
    monkeypatch.setattr(worker, "utc_simdi", lambda: saat)
    z = zm.Zamanlayici()
    z.cekici = cekici or SahteCekici({})
    z.throttle = HostThrottle(min_gap=0)
    return z


def _taranacak_urun(db, url=URL1) -> Product:
    u = db.query(User).one_or_none() or User(email="y2@o.com", password_hash="x")
    p = Product(ad="Ürün", izleyen_sayisi=1)
    db.add_all([u, p])
    db.commit()
    db.add(Source(product_id=p.id, url=url, host=url.split("/")[2]))
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()
    return p


def test_yeni_kurulumda_acik_worker_ilk_urunden_once_calisiyor_gorunur(
        motor, db_uretim, monkeypatch):
    """Senaryo (a): yeni kurulum, worker açık, hiç ürün yok. Boş tik
    `tarama_turlari`na tur satırı yazmaz ama nabız bırakır: kullanıcı ilk
    ürününü eklediğinde "birkaç dakika içinde" sözü verilir."""
    asyncio.run(_zamanlayici(monkeypatch, motor).tur())

    db = db_uretim
    assert db.query(TaramaTuru).filter(TaramaTuru.tetik == "tur").count() == 0
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI + timedelta(minutes=1))
    assert d.calisiyor is True
    assert d.ilk_fiyat_metni == SOZ


def test_bos_tikler_tek_nabiz_satiri_birakir(motor, db_uretim, monkeypatch):
    """N tikten sonra nabız satırı sayısı 1 (her tikte yeni satır yazılmaz)."""
    for dk in range(4):
        asyncio.run(_zamanlayici(monkeypatch, motor,
                                 saat=SIMDI + timedelta(minutes=dk)).tur())
    [satir] = _nabiz_satirlari(db_uretim)
    assert satir.bitis == SIMDI + timedelta(minutes=3)
    assert db_uretim.query(TaramaTuru).count() == 1


def test_urun_tarayan_tik_tur_satiri_ve_tek_nabiz_birakir(motor, db_uretim, monkeypatch):
    _taranacak_urun(db_uretim)
    cekici = SahteCekici({URL1: urun_sayfasi("1000")})
    asyncio.run(_zamanlayici(monkeypatch, motor, cekici).tur())

    db = db_uretim
    db.expire_all()
    assert [t.taranan_urun for t in
            db.query(TaramaTuru).filter(TaramaTuru.tetik == "tur")] == [1]
    assert len(_nabiz_satirlari(db)) == 1


def test_tur_her_urunden_sonra_nabiz_atar(db_uretim):
    """Uzun turda nabız eskimesin: `Tarayici.nabiz` her ürünün ardından."""
    db = db_uretim
    _taranacak_urun(db, "https://m1.com/u")
    _taranacak_urun(db, "https://m2.com/u")
    cagrilar = []
    t = worker.Tarayici(db, SahteCekici({"https://m1.com/u": urun_sayfasi("100"),
                                         "https://m2.com/u": urun_sayfasi("200")}),
                        HostThrottle(min_gap=0))
    t.nabiz = lambda: cagrilar.append(1)
    assert t.tur_calistir().taranan_urun == 2
    assert len(cagrilar) == 2


def test_nabiz_yazimi_patlarsa_tur_yine_atilir(motor, db_uretim, monkeypatch):
    """Nabız yazımı worker'ın asıl işini düşürmez: hata loglanır, ürün
    taranır, tur satırı yazılır."""
    _taranacak_urun(db_uretim)
    cekici = SahteCekici({URL1: urun_sayfasi("1000")})
    z = _zamanlayici(monkeypatch, motor, cekici)

    def patla(db, simdi=None):
        raise RuntimeError("kilitli veritabanı")

    monkeypatch.setattr(tarama_svc, "nabiz_birak", patla)
    asyncio.run(z.tur())

    db = db_uretim
    db.expire_all()
    assert cekici.cagrilar == [URL1]
    assert [t.taranan_urun for t in db.query(TaramaTuru)] == [1]
    assert db.query(Product).one().guncel_fiyat == 1000.0


def test_tarayici_nabiz_tetigi_patlarsa_tur_surer(db_uretim):
    db = db_uretim
    _taranacak_urun(db, "https://m1.com/u")
    _taranacak_urun(db, "https://m2.com/u")
    t = worker.Tarayici(db, SahteCekici({"https://m1.com/u": urun_sayfasi("100"),
                                         "https://m2.com/u": urun_sayfasi("200")}),
                        HostThrottle(min_gap=0))

    def patla():
        raise RuntimeError("nabız yazılamadı")

    t.nabiz = patla
    assert t.tur_calistir().taranan_urun == 2


def test_budama_canli_nabzi_oldurmez(motor, db_uretim, monkeypatch):
    """Budama `baslangic < 90 gün önce` siler; nabız her tikte `baslangic`ını
    tazelediği için canlı worker'ın satırı kalır. 90 günlük eski tur gider."""
    db = db_uretim
    _nabiz(db, SIMDI - timedelta(days=200))       # ilk nabız çok eskiden
    _tur(db, SIMDI - timedelta(days=100))
    _taranacak_urun(db)
    asyncio.run(_zamanlayici(monkeypatch, motor,
                             SahteCekici({URL1: urun_sayfasi("1000")})).tur())

    db.expire_all()
    tetikler = sorted(t.tetik for t in db.query(TaramaTuru))
    assert tetikler == [NABIZ, "tur"]                # eski tur budandı
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).calisiyor is True


def test_budama_olu_nabzi_silerse_zararsiz(db_uretim, monkeypatch):
    """90 gündür nabız yoksa budama satırı siler: karar zaten "çalışmıyor";
    sonraki nabız tek satırı yeniden kurar."""
    db = db_uretim
    _nabiz(db, SIMDI - timedelta(days=100))
    monkeypatch.setattr(worker, "utc_simdi", lambda: SIMDI)
    worker.Tarayici(db, SahteCekici({}))._eski_kayitlari_buda()
    assert _nabiz_satirlari(db) == []
    assert tarama_svc.tarayici_durumu(db, simdi=SIMDI).calisiyor is False
    _nabiz(db, SIMDI)
    assert len(_nabiz_satirlari(db)) == 1


# ── CLI `tara` nabız bırakmaz ─────────────────────────────────────

@pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")
@pytest.mark.parametrize("bicim", ["ciplak", "izleme", "set", "gunluk"])
def test_cli_tara_nabiz_birakmaz(motor, db_uretim, monkeypatch, capsys, bicim):
    """Senaryo (b): worker KAPALI, kullanıcı bir kez `tara` çalıştırır. Tur
    satırı yazılır (bilgi) ama nabız yazılmaz: söz verilmez."""
    from keepmoney import cli

    monkeypatch.setattr(worker, "utc_simdi", lambda: SIMDI)
    monkeypatch.setattr(tarama_svc, "utc_simdi", lambda: SIMDI)
    db = db_uretim
    p = _taranacak_urun(db)
    w = db.query(Watch).filter_by(product_id=p.id).one()
    argv = {"ciplak": [], "izleme": ["--izleme", str(w.id)], "gunluk": ["--gunluk"]}
    if bicim == "set":
        s = WatchSet(user_id=w.user_id, ad="Set")
        s.watches.append(w)
        db.add(s)
        db.commit()
        argv["set"] = ["--set", str(s.id)]

    kod = cli.main(["tara", *argv[bicim]],
                   oturum_fabrikasi=sessionmaker(bind=motor, autoflush=False),
                   cekici_fabrikasi=lambda: KapanirSahteCekici({URL1: urun_sayfasi("1000")}))
    capsys.readouterr()

    assert kod == 0
    db.expire_all()
    assert db.query(TaramaTuru).count() == 1         # yalnızca tur kaydı
    assert _nabiz_satirlari(db) == []
    d = tarama_svc.tarayici_durumu(db, simdi=SIMDI + timedelta(minutes=2))
    assert d.calisiyor is False
    assert "birkaç dakika" not in d.ilk_fiyat_metni
    if bicim == "ciplak":
        assert d.ilk_fiyat_metni == ("İlk fiyat tarayıcı çalışınca okunacak "
                                     "(son tarama turu: 2 dk önce)")


def test_nabiz_tetigini_yalnizca_zamanlayici_atar():
    """`Tarayici.nabiz` ataması yalnızca `zamanlayici.py`de: CLI ve başka
    hiçbir yol tek seferlik taramaya nabız bıraktırmaz."""
    paket = pathlib.Path(worker.__file__).resolve().parent
    atayanlar = set()
    for dosya in paket.rglob("*.py"):
        for dugum in ast.walk(ast.parse(dosya.read_text(encoding="utf-8"))):
            if isinstance(dugum, ast.Assign):
                for hedef in dugum.targets:
                    if (isinstance(hedef, ast.Attribute) and hedef.attr == "nabiz"
                            and not (isinstance(hedef.value, ast.Name)
                                     and hedef.value.id == "self")):
                        atayanlar.add(dosya.name)
    assert atayanlar == {"zamanlayici.py"}


# ── Bot: eklendi_metni (worker açık / kapalı) ─────────────────────

def test_eklendi_metni_tarayici_calisirken_soz_verir(db):
    _nabiz(db, SIMDI - timedelta(minutes=1))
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
    assert len(cevaplar) == 1
    return cevaplar[0]


async def test_link_ekle_tarayici_calisirken_soz_verir(db, uyg):
    """İşleyici durumu servisten alır (gerçek saatle: nabız az önce)."""
    from keepmoney.zaman import utc_simdi

    _nabiz(db, utc_simdi() - timedelta(minutes=1))
    metin = await _link_ekle(db, uyg)
    assert "Takibe alındı" in metin
    assert "İlk fiyat birkaç dakika içinde okunacak;" in metin


async def test_link_ekle_tur_yokken_soz_vermez(db, uyg):
    metin = await _link_ekle(db, uyg)
    assert "Takibe alındı" in metin
    assert "birkaç dakika" not in metin
    assert "henüz hiç tarama turu yapılmadı" in metin


async def test_link_ekle_tarayici_durumu_patlarsa_onay_yine_gider(db, uyg, monkeypatch):
    """Bulgu 1: ürün kaydedildikten sonra durum sorgusu patlarsa (kilitli
    SQLite, `tarama_turlari` göçü uygulanmamış) onay yine gider ve söz
    VERMEYEN sabite düşer; ürün kayıtlı kalır."""
    from keepmoney.zaman import utc_simdi

    _nabiz(db, utc_simdi())            # çalışıyor olsa bile söz verilmez

    def patla(db, simdi=None):
        raise RuntimeError("no such table: tarama_turlari")

    monkeypatch.setattr(tarama_svc, "tarayici_durumu", patla)
    metin = await _link_ekle(db, uyg)
    assert "Takibe alındı" in metin
    assert "birkaç dakika" not in metin
    assert metin.splitlines()[-1] == (f"{tarama_svc.ILK_FIYAT_BEKLER}; "
                                      "hedefe düşünce haber vereceğim.")
    db.expire_all()
    assert db.query(Watch).count() == 1


@pytest.mark.parametrize("durum", [None, "nabiz", "eski_tur", "hata"])
def test_eklendi_metni_her_durumda_v1_ile_temiz(db, durum):
    """Parantez, iki nokta ve rakam eski Markdown'da biçim üretmez."""
    from tests.test_bot import _v1_temiz

    if durum == "nabiz":
        _nabiz(db, SIMDI - timedelta(minutes=5))
    elif durum == "eski_tur":
        _tur(db, SIMDI - timedelta(days=3))
    w = izleme(db, urun(db, "Kingston_Fury"))
    metin = (tarama_svc.ILK_FIYAT_BEKLER if durum == "hata"
             else tarama_svc.tarayici_durumu(db, simdi=SIMDI).ilk_fiyat_metni)
    duz, _ = _v1_temiz(kartlar.eklendi_metni(w, None, metin))
    assert duz.splitlines()[-1] == f"{metin}; hedefe düşünce haber vereceğim."
