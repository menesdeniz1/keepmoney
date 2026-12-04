"""T5 — `tara` ürün başına sonuç versin.

`tara`nın JSON (`urunler`) ve düz metin çıktısında her ürün için: yeni fiyat
ya da okunamama sebebi, okuma yöntemi, sonraki deneme zamanı. Veri worker'ın
tur sırasında zaten yazdığı şeyden gelir (`_denemeyi_yaz` ile aynı sebep);
mevcut JSON alanları değişmez.

Ağ yok (sahte çekici), gerçek uyku yok, gerçek Telegram yok.
"""
from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, worker
from keepmoney.cekici import Cekim
from keepmoney.models import OkumaDenemesi, Product, Source, Watch
from keepmoney.servisler import tarama as tarama_svc
from tests.test_cli import KapanirSahteCekici, gunduz_gercek_telegram_kapali  # noqa: F401
from tests.test_m7_tara_gunluk import (
    SABIT,
    calistir,
    jcalistir,
    kullanici,
    sayfalar,
    url,
    urun,
)
from tests.test_worker import urun_sayfasi

pytestmark = pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")

FIYATSIZ = "<html><head><title>Ürün</title></head><body>fiyat yok</body></html>"

# Eski çıktının anahtarları: T5 bunlara dokunmaz, yalnızca `urunler` ekler.
ESKI_ANAHTARLAR = {"taranan_urun", "okunan_kaynak", "basarisiz_kaynak",
                   "ertelenen_kaynak", "fiyat_degisen", "uretilen_uyari",
                   "hatalar", "kirada", "silinen", "telegram"}
SATIR_ANAHTARLARI = {"urun_id", "ad", "durum", "fiyat", "eski_fiyat",
                     "fiyat_degisti", "sebep", "kaynak_id", "host", "yontem",
                     "guven", "sonraki_kontrol", "kaynaklar", "izleme_idler"}


@pytest.fixture(autouse=True)
def sabit_saat(monkeypatch):
    monkeypatch.setattr(worker, "utc_simdi", lambda: SABIT)
    monkeypatch.setattr(tarama_svc, "utc_simdi", lambda: SABIT)


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor, autoflush=False)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


def izleme(db, p: Product) -> Watch:
    return db.query(Watch).filter_by(product_id=p.id).one()


def sonraki(db, p: Product) -> str:
    db.expire_all()
    return db.get(Product, p.id).sonraki_kontrol.isoformat()


def satir(veri: dict, p: Product) -> dict:
    [s] = [u for u in veri["urunler"] if u["urun_id"] == p.id]
    assert set(s) == SATIR_ANAHTARLARI
    return s


class PatlayanCekici(KapanirSahteCekici):
    """Verilen URL'de `cek` istisna fırlatır (`kaynak_oku` → `coktu`)."""

    def __init__(self, sayfalar, patlayan: str):
        super().__init__(sayfalar)
        self.patlayan = patlayan

    def cek(self, adres, kural=None) -> Cekim:
        if adres == self.patlayan:
            self.cagrilar.append(adres)
            raise RuntimeError("sahte çöküş")
        return super().cek(adres, kural)


# ─────────────────────────── --izleme ───────────────────────────

def test_izleme_basarili_okuma_fiyat_yontem_sonraki_deneme(fabrika, db, capsys):
    u = kullanici(db)
    p = urun(db, u, 1)
    w = izleme(db, p)

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id),
                          cekici=KapanirSahteCekici(sayfalar(1)))

    assert kod == 0
    s = satir(veri, p)
    assert s["durum"] == "okundu" and s["sebep"] is None
    assert s["fiyat"] == 1000.0 and s["eski_fiyat"] is None and s["fiyat_degisti"]
    assert s["host"] == "m1.com" and s["yontem"] == "requests" and s["guven"] == "json-ld"
    assert s["sonraki_kontrol"] == sonraki(db, p)
    assert s["izleme_idler"] == [w.id] and s["ad"] == "Ürün"   # ad_gecici: sayfa başlığı
    assert [k["sebep"] for k in s["kaynaklar"]] == ["ok"]

    kod, out, _ = calistir(fabrika, capsys, "--izleme", str(w.id),
                           cekici=KapanirSahteCekici(sayfalar(1)))
    db.expire_all()
    zaman = cli._zaman(db.get(Product, p.id).sonraki_kontrol)
    assert kod == 0 and "Ürünler:" in out
    assert (f"  - Ürün (ürün {p.id}, izleme {w.id}): 1.000,00 TL okundu · m1.com"
            f" · requests · sonraki deneme {zaman}") in out
    # Mevcut özet satırları yerinde.
    assert "Taranan ürün: 1" in out and "Fiyatı değişen:" in out


def test_izleme_okunamayan_sebep_deneme_kaydiyla_ayni(fabrika, db, capsys):
    u = kullanici(db)
    p = urun(db, u, 1)
    w = izleme(db, p)
    cekici = KapanirSahteCekici({url(1): FIYATSIZ})

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id), cekici=cekici)

    s = satir(veri, p)
    assert kod == 0 and s["durum"] == "okunamadi" and s["fiyat"] is None
    assert s["sebep"] == "fiyat-yok" and s["yontem"] == "requests"
    assert s["sonraki_kontrol"] == sonraki(db, p)
    # Tek kaynak: sebep `okuma_denemeleri`ne yazılanın ta kendisi.
    assert [d.sebep for d in db.query(OkumaDenemesi)] == ["fiyat-yok"]
    assert s["sebep"] in worker.OKUMA_SEBEPLERI

    _, out, _ = calistir(fabrika, capsys, "--izleme", str(w.id),
                         cekici=KapanirSahteCekici({url(1): FIYATSIZ}))
    assert f"Ürün (ürün {p.id}, izleme {w.id}): okunamadı: fiyat-yok · m1.com" in out


def test_izleme_engel_beklemesindeki_urun_ertelendi_satiri(fabrika, db, capsys):
    """İki izleme: S5 istisnası yok, beklemedeki engelli kaynağa istek gitmez;
    ürün satırı `ertelendi` / `engel-beklemesi` ve bekleme bitişiyle görünür."""
    u = kullanici(db)
    engelde = urun(db, u, 1, kaynak_durum="ENGELLI", hata_serisi=3,
                   kaynak_son_kontrol=SABIT)
    serbest = urun(db, u, 2)
    cekici = KapanirSahteCekici(sayfalar(1, 2))

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(izleme(db, engelde).id),
                          str(izleme(db, serbest).id), cekici=cekici)

    assert kod == 0 and cekici.cagrilar == [url(2)]
    s = satir(veri, engelde)
    assert s["durum"] == "ertelendi" and s["sebep"] == "engel-beklemesi"
    assert s["yontem"] is None and s["fiyat"] is None
    bitis = s["kaynaklar"][0]["bekleme_bitisi"]
    assert bitis is not None and s["sonraki_kontrol"] == bitis == sonraki(db, engelde)
    assert satir(veri, serbest)["durum"] == "okundu"
    # Deneme değil: okuma denemesi yazılmadı.
    assert db.query(OkumaDenemesi).count() == 1

    _, out, _ = calistir(fabrika, capsys, "--izleme", str(izleme(db, engelde).id),
                         str(izleme(db, serbest).id), cekici=KapanirSahteCekici(sayfalar(1, 2)))
    assert f"Ürün 1 (ürün {engelde.id}, izleme {izleme(db, engelde).id}): " \
           f"ertelendi: engel-beklemesi · m1.com · sonraki deneme" in out


def test_izleme_kiradaki_urun_satirda_eski_kirada_alani_ayni(fabrika, db, capsys):
    u = kullanici(db)
    p = urun(db, u, 1)
    w = izleme(db, p)
    db.query(Product).filter(Product.id == p.id).update(
        {Product.kira_bitis: SABIT + timedelta(minutes=5)})
    db.commit()

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id),
                          cekici=KapanirSahteCekici(sayfalar(1)))

    assert kod == 0
    assert veri["kirada"] == [{"urun_id": p.id, "ad": "Ürün 1", "izleme_idler": [w.id]}]
    s = satir(veri, p)
    assert s["durum"] == "kirada" and s["sebep"] == "kirada"
    assert s["sonraki_kontrol"] is None and s["kaynaklar"] == []

    _, out, _ = calistir(fabrika, capsys, "--izleme", str(w.id),
                         cekici=KapanirSahteCekici(sayfalar(1)))
    assert f"Ürün 1 (ürün {p.id}, izleme {w.id}): atlandı: başka bir tarayıcıda" in out
    assert "Şu an başka bir tarayıcıda taranıyor" in out        # eski blok yerinde


def test_izleme_teyit_bekleyen(fabrika, db, capsys):
    """Son iyi fiyat 2.000, sayfa 1.000: koruma katmanı ikinci okumayı
    bekler (`beklemede`); satır okunan sayıyı kaynakta taşır, fiyat iddia
    etmez; sonraki deneme `ARALIK_MIN_DK` sonrası (M4)."""
    u = kullanici(db)
    p = urun(db, u, 1)
    db.query(Source).filter(Source.product_id == p.id).update(
        {Source.son_fiyat: 2000.0, Source.durum: "OK", Source.son_kontrol: SABIT})
    db.commit()
    w = izleme(db, p)

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id),
                          cekici=KapanirSahteCekici(sayfalar(1)))

    s = satir(veri, p)
    assert kod == 0 and s["durum"] == "teyit_bekliyor" and s["fiyat"] is None
    assert s["sebep"] == "beklemede" and s["yontem"] == "requests"
    assert s["kaynaklar"][0]["fiyat"] == 1000.0
    assert s["sonraki_kontrol"] == (SABIT + timedelta(minutes=worker.ARALIK_MIN_DK)).isoformat()

    # İkinci okuma aynı sayıyı teyit ederdi: düz metin için başa dön.
    db.query(Source).filter(Source.product_id == p.id).update(
        {Source.bekleyen_fiyat: None, Source.durum: "OK"})
    db.commit()
    _, out, _ = calistir(fabrika, capsys, "--izleme", str(w.id),
                         cekici=KapanirSahteCekici(sayfalar(1)))
    assert f"Ürün (ürün {p.id}, izleme {w.id}): teyit bekliyor" in out


# ─────────────────────── çok kaynaklı ürün ───────────────────────

def _ikinci_kaynak(db, p: Product, n: int, **alanlar) -> Source:
    k = Source(product_id=p.id, url=url(n), host=f"m{n}.com", **alanlar)
    db.add(k)
    db.commit()
    return k


def test_cok_kaynak_etkin_fiyat_en_ucuz_okunan_kaynaklar_ayri(fabrika, db, capsys):
    """Ucuz kaynak okunamadı (fiyat-yok), pahalı okundu: gösterilen kaynak
    etkin fiyatın kaynağı (pahalı); okunamayanın sebebi `kaynaklar`da."""
    u = kullanici(db)
    p = urun(db, u, 1)
    k2 = _ikinci_kaynak(db, p, 2)
    w = izleme(db, p)
    cekici = KapanirSahteCekici({url(1): FIYATSIZ, url(2): urun_sayfasi("1500")})

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id), cekici=cekici)

    s = satir(veri, p)
    assert kod == 0 and s["durum"] == "okundu" and s["fiyat"] == 1500.0
    assert s["kaynak_id"] == k2.id and s["host"] == "m2.com"
    assert {k["host"]: k["sebep"] for k in s["kaynaklar"]} == {"m1.com": "fiyat-yok",
                                                               "m2.com": "ok"}
    db.expire_all()
    assert db.get(Product, p.id).guncel_kaynak_id == s["kaynak_id"]

    _, out, _ = calistir(fabrika, capsys, "--izleme", str(w.id), cekici=KapanirSahteCekici(
        {url(1): FIYATSIZ, url(2): urun_sayfasi("1500")}))
    assert "      m1.com: fiyat-yok · requests" in out
    assert "      m2.com: ok · 1.500,00 TL · requests" in out


def test_cok_kaynak_onceki_taze_okuma_kazanirsa_onceki_fiyat(fabrika, db, capsys):
    """Ucuz kaynağın son okuması taze (OK, 500 TL) ama bu tur çöktü; pahalı
    1.500 okundu. Etkin fiyat kuralı önceki taze okumayı seçer: durum
    `onceki_fiyat`, fiyat 500, gösterilen kaynağın sebebi `coktu`."""
    u = kullanici(db)
    p = urun(db, u, 1)
    db.query(Source).filter(Source.product_id == p.id).update(
        {Source.son_fiyat: 500.0, Source.durum: "OK", Source.son_kontrol: SABIT})
    db.commit()
    k1 = db.query(Source).filter_by(product_id=p.id).one()
    _ikinci_kaynak(db, p, 2)
    w = izleme(db, p)
    cekici = PatlayanCekici({url(2): urun_sayfasi("1500")}, patlayan=url(1))

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id), cekici=cekici)

    s = satir(veri, p)
    assert kod == 0 and s["durum"] == "onceki_fiyat" and s["fiyat"] == 500.0
    assert s["kaynak_id"] == k1.id and s["sebep"] == "coktu"
    assert [k["sebep"] for k in s["kaynaklar"]] == ["coktu", "ok"]


def test_cok_kaynak_hic_okunamazsa_kaynak_basina_sebep_kaybolmaz(fabrika, db, capsys):
    u = kullanici(db)
    p = urun(db, u, 1)
    _ikinci_kaynak(db, p, 2)
    w = izleme(db, p)
    cekici = KapanirSahteCekici({url(1): FIYATSIZ, url(2): "__403__"})

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id), cekici=cekici)

    s = satir(veri, p)
    assert kod == 0 and s["durum"] == "okunamadi"
    assert s["host"] == "m1.com" and s["sebep"] == "fiyat-yok"      # ilk denenen
    assert [(k["host"], k["sebep"]) for k in s["kaynaklar"]] == [
        ("m1.com", "fiyat-yok"), ("m2.com", "engelli")]


# ─────────────────────────── --gunluk ───────────────────────────

def test_gunluk_urun_satirlari_ve_engel_beklemesindeki_secilmeyen(fabrika, db, capsys):
    u = kullanici(db)
    a = urun(db, u, 1)
    b = urun(db, u, 2)
    engelde = urun(db, u, 3, kaynak_durum="ENGELLI", hata_serisi=3,
                   kaynak_son_kontrol=SABIT)
    cekici = KapanirSahteCekici({url(1): urun_sayfasi("1000"), url(2): FIYATSIZ})

    kod, veri = jcalistir(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0 and sorted(cekici.cagrilar) == [url(1), url(2)]
    assert [x["urun_id"] for x in veri["urunler"]] == [a.id, b.id, engelde.id]
    sa = satir(veri, a)
    assert sa["durum"] == "okundu" and sa["fiyat"] == 1000.0 and sa["yontem"] == "requests"
    assert sa["sonraki_kontrol"] == sonraki(db, a)
    assert sa["izleme_idler"] == [izleme(db, a).id]
    sb = satir(veri, b)
    assert sb["durum"] == "okunamadi" and sb["sebep"] == "fiyat-yok"
    se = satir(veri, engelde)
    assert se["durum"] == "ertelendi" and se["sebep"] == "engel-beklemesi"
    assert veri["gunluk"]["engel_beklemesinde"] == [engelde.id]       # eski alan


def test_gunluk_duz_metin_urun_satirlari(fabrika, db, capsys):
    u = kullanici(db)
    a = urun(db, u, 1)
    cekici = KapanirSahteCekici(sayfalar(1))

    kod, out, _ = calistir(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0
    assert f"  - Ürün (ürün {a.id}, izleme {izleme(db, a).id}): 1.000,00 TL okundu" in out
    assert "Günlük: bugün okunmamış 1 ürün seçildi, 1 tarandı" in out   # eski özet


def test_gunluk_kirada_kalan_urun_satirda(fabrika, db, capsys, monkeypatch):
    """Seçimden sonra kirayı başka worker aldı (yarış): ürün satırı `kirada`."""
    u = kullanici(db)
    a = urun(db, u, 1)
    b = urun(db, u, 2)
    asil = worker.Tarayici._kirala

    def kirala(self, urun_id, sira_sarti=True):
        return None if urun_id == a.id else asil(self, urun_id, sira_sarti)

    monkeypatch.setattr(worker.Tarayici, "_kirala", kirala)
    cekici = KapanirSahteCekici(sayfalar(1, 2))

    kod, veri = jcalistir(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0 and cekici.cagrilar == [url(2)]
    assert satir(veri, a)["durum"] == "kirada"
    assert [x["urun_id"] for x in veri["kirada"]] == [a.id]
    assert satir(veri, b)["durum"] == "okundu"


# ───────────────────── tur kipi ve mevcut alanlar ─────────────────────

def test_tur_kipi_satir_var_izleme_idler_bilinmez(fabrika, db, capsys):
    u = kullanici(db)
    p = urun(db, u, 1)

    kod, veri = jcalistir(fabrika, capsys, cekici=KapanirSahteCekici(sayfalar(1)))

    s = satir(veri, p)
    assert kod == 0 and s["durum"] == "okundu" and s["izleme_idler"] is None


@pytest.mark.parametrize("argv", [(), ("--gunluk",), ("--izleme", "IZ")])
def test_mevcut_json_alanlari_degismedi(fabrika, db, capsys, argv):
    u = kullanici(db)
    p = urun(db, u, 1)
    argv = tuple(str(izleme(db, p).id) if x == "IZ" else x for x in argv)

    kod, veri = jcalistir(fabrika, capsys, *argv, cekici=KapanirSahteCekici(sayfalar(1)))

    assert kod == 0
    beklenen = ESKI_ANAHTARLAR | {"urunler"} | ({"gunluk"} if "--gunluk" in argv else set())
    assert set(veri) == beklenen
    assert (veri["taranan_urun"], veri["okunan_kaynak"], veri["basarisiz_kaynak"],
            veri["ertelenen_kaynak"], veri["fiyat_degisen"]) == (1, 1, 0, 0, 1)
    assert veri["hatalar"] == [] and veri["kirada"] == [] and veri["silinen"] == []
    assert veri["telegram"]["durum"] == "yapilandirilmamis"


def test_silinen_urun_satirda(fabrika, db, capsys, monkeypatch):
    """Seçimden sonra başka süreç ürünü siler: eski `silinen` alanı aynı,
    ürün satırı `silinen` (ad artık okunamaz)."""
    from sqlalchemy import delete

    u = kullanici(db)
    p = urun(db, u, 1)
    kalan = urun(db, u, 2)
    w, pid = izleme(db, p), p.id
    asil = worker.Tarayici

    class SilenTarayici(asil):
        def __init__(self, oturum, *a, **kw):
            super().__init__(oturum, *a, **kw)
            baska = fabrika()
            baska.execute(delete(Watch).where(Watch.product_id == pid))
            baska.execute(delete(Source).where(Source.product_id == pid))
            baska.execute(delete(Product).where(Product.id == pid))
            baska.commit()
            baska.close()
            oturum.expire_all()

    monkeypatch.setattr(worker, "Tarayici", SilenTarayici)
    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id), str(izleme(db, kalan).id),
                          cekici=KapanirSahteCekici(sayfalar(1, 2)))

    assert kod == 0
    assert veri["silinen"] == [{"urun_id": pid, "izleme_idler": [w.id]}]
    [s] = [x for x in veri["urunler"] if x["urun_id"] == pid]
    assert s["durum"] == "silinen" and s["sebep"] == "silinen"
    assert s["izleme_idler"] == [w.id]


def test_zamanlayici_varsayilani_urun_satiri_tutmaz(fabrika, db):
    """`urun_sonuclari` kapalı (zamanlayıcının kurduğu gibi): tur sayıları
    aynı, ürün satırı listesi boş — süreç belleğinde birikmez."""
    u = kullanici(db)
    urun(db, u, 1)

    t = worker.Tarayici(db, KapanirSahteCekici(sayfalar(1)))
    sonuc = t.tur_calistir()

    assert sonuc.taranan_urun == 1 and sonuc.urunler == []
    assert t._kaynak_sonuclari is None


# ─────────────────── geri alınan tarama (review düzeltmeleri) ───────────────────

class SilenCekici(KapanirSahteCekici):
    """`cek` sırasında başka bir süreç ürünü siler: taramanın flush'ı düşer,
    ürün geri alınır ve `_hatali_urunu_ertele` hiçbir satır bulamaz."""

    def __init__(self, sayfalar, fabrika, urun_id: int, silinecek_url: str):
        super().__init__(sayfalar)
        self.fabrika, self.urun_id, self.silinecek_url = fabrika, urun_id, silinecek_url

    def cek(self, adres, kural=None) -> Cekim:
        cekim = super().cek(adres, kural)
        if adres == self.silinecek_url:
            from sqlalchemy import delete
            baska = self.fabrika()
            baska.execute(delete(Watch).where(Watch.product_id == self.urun_id))
            baska.execute(delete(Source).where(Source.product_id == self.urun_id))
            baska.execute(delete(Product).where(Product.id == self.urun_id))
            baska.commit()
            baska.close()
        return cekim


def test_tarama_sirasinda_silinen_urun_silinen_satiri_sonraki_kontrol_yok(fabrika, db, capsys):
    """Ürün tarama sırasında silindi: erteleme UPDATE'i 0 satır eşleştirir;
    satır `silinen`, `sonraki_kontrol` None (veritabanına hiç yazılmadı).
    Eski `silinen` alanı yalnızca taramadan ÖNCE silinenleri sayar: boş."""
    u = kullanici(db)
    p = urun(db, u, 1)
    kalan = urun(db, u, 2)
    w, pid = izleme(db, p), p.id
    cekici = SilenCekici(sayfalar(1, 2), fabrika, pid, url(1))

    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id),
                          str(izleme(db, kalan).id), cekici=cekici)

    assert kod == 0 and cekici.cagrilar == [url(1), url(2)]
    db.expire_all()
    assert db.get(Product, pid) is None
    [s] = [x for x in veri["urunler"] if x["urun_id"] == pid]
    assert set(s) == SATIR_ANAHTARLARI
    assert s["durum"] == "silinen" and s["sebep"] == "silinen"
    assert s["sonraki_kontrol"] is None
    assert [k["geri_alindi"] for k in s["kaynaklar"]] == [True]
    assert veri["silinen"] == []                    # eski alanın anlamı aynı
    assert satir(veri, kalan)["durum"] == "okundu"  # tur sürdü


def test_hatali_urun_varken_erteleme_davranisi_ayni(fabrika, db, capsys, monkeypatch):
    """Ürün duruyorsa `tarama_hatasi` + yazılan `sonraki_kontrol` (eski
    davranış); geri alınan denemeler `geri_alindi: true` ile işaretli, düz
    metin alt satırda bunu söyler."""
    u = kullanici(db)
    p = urun(db, u, 1)
    w = izleme(db, p)

    def patla(self, *a, **k):
        raise RuntimeError("sahte uyarı hatası")

    monkeypatch.setattr(worker.Tarayici, "uyari_uret", patla)
    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(w.id),
                          cekici=KapanirSahteCekici(sayfalar(1)))

    s = satir(veri, p)
    assert kod == 0 and s["durum"] == "tarama_hatasi" and s["sebep"] == "RuntimeError"
    assert s["sonraki_kontrol"] == sonraki(db, p) == \
        (SABIT + timedelta(minutes=worker.ARALIK_MIN_DK)).isoformat()
    [k] = s["kaynaklar"]
    assert k["geri_alindi"] is True and k["sebep"] == "ok"
    assert db.query(OkumaDenemesi).count() == 0          # gerçekten geri alındı
    assert db.get(Product, p.id).guncel_fiyat is None

    _, out, _ = calistir(fabrika, capsys, "--izleme", str(w.id),
                         cekici=KapanirSahteCekici(sayfalar(1)))
    assert "      m1.com: ok · 1.000,00 TL · requests · geri alındı (kaydedilmedi)" in out


def test_basarili_urunde_geri_alindi_false(fabrika, db, capsys):
    u = kullanici(db)
    p = urun(db, u, 1)
    _, veri = jcalistir(fabrika, capsys, "--izleme", str(izleme(db, p).id),
                        cekici=KapanirSahteCekici(sayfalar(1)))
    assert [k["geri_alindi"] for k in satir(veri, p)["kaynaklar"]] == [False]


def test_satir_kurucu_patlarsa_tarama_ve_commit_bozulmaz(fabrika, db, capsys, monkeypatch):
    u = kullanici(db)
    a = urun(db, u, 1)
    b = urun(db, u, 2)

    def patla(self, *a, **k):
        raise RuntimeError("sahte satır hatası")

    monkeypatch.setattr(worker.Tarayici, "_urun_satiri_kur", patla)
    cekici = KapanirSahteCekici(sayfalar(1, 2))
    kod, veri = jcalistir(fabrika, capsys, "--izleme", str(izleme(db, a).id),
                          str(izleme(db, b).id), cekici=cekici)

    assert kod == 0 and cekici.cagrilar == [url(1), url(2)]
    assert veri["taranan_urun"] == 2 and veri["hatalar"] == []
    db.expire_all()
    assert db.get(Product, a.id).guncel_fiyat == 1000.0
    assert db.get(Product, b.id).guncel_fiyat == 1000.0
    assert veri["urunler"] == []                 # satırsız devam


# ─────────────── --json çıktısı tek geçerli belge kalır ───────────────

class GunlukYazanCekici(KapanirSahteCekici):
    """Çekerken structlog'la günlük yazar (gerçek çekici ve robots denetimi
    gibi). CLI günlüğü yapılandırmaz; structlog varsayılanı stdout'a basar."""

    def cek(self, adres, kural=None) -> Cekim:
        import structlog
        structlog.get_logger("sahte").info("robots_beyan_yok", taban=adres)
        return super().cek(adres, kural)


def test_tarama_sirasindaki_gunluk_json_ciktisina_karismaz(fabrika, db, capsys):
    """Gerçek `tara --gunluk --json` koşusunda `robots_beyan_yok` satırı
    JSON'un önüne düştü ve çıktı ayrıştırılamadı. Günlük stderr'e gider;
    stdout'ta yalnızca belge kalır (`jcalistir` stdout'u `json.loads` eder)."""
    u = kullanici(db)
    p = urun(db, u, 1)

    kod, veri = jcalistir(fabrika, capsys, "--gunluk",
                          cekici=GunlukYazanCekici(sayfalar(1)))

    assert kod == 0 and satir(veri, p)["durum"] == "okundu"
