"""Tarama motoru testleri — uçtan uca, sahte çekiciyle (gerçek ağ yok)."""
import time
from datetime import datetime, timedelta
from datetime import time as dtime

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney.cekici import Cekim
from keepmoney.models import Alert, PriceReading, Product, Source, User, Watch, WatchSet
from keepmoney.throttle import HostThrottle
from keepmoney.worker import ARALIK_MAKS_DK, ARALIK_MIN_DK, Tarayici
from keepmoney.zaman import utc_simdi


class SahteCekici:
    """URL → HTML eşlemesi. Testler ağ olmadan tüm zinciri çalıştırır."""

    def __init__(self, sayfalar: dict[str, str] | None = None):
        self.sayfalar = sayfalar or {}
        self.cagrilar: list[str] = []

    def cek(self, url: str, kural: dict | None = None) -> Cekim:
        self.cagrilar.append(url)
        icerik = self.sayfalar.get(url)
        if icerik is None:
            return Cekim(html=None, http_kodu=500, hata="sahte: sayfa yok")
        if icerik == "__403__":
            return Cekim(html="engellendi", http_kodu=403)
        if icerik == "__404__":
            return Cekim(html="<html><head><title>Sayfa bulunamadı</title></head></html>",
                         http_kodu=404)
        return Cekim(html=icerik, http_kodu=200, yontem="requests")


def urun_sayfasi(fiyat: str, puan: str | None = None) -> str:
    agg = f',"aggregateRating":{{"ratingValue":"{puan}","reviewCount":"120"}}' if puan else ""
    return (f'<html><head><title>Ürün</title>'
            f'<script type="application/ld+json">'
            f'{{"@type":"Product","offers":{{"price":"{fiyat}","priceCurrency":"TRY"}}{agg}}}'
            f'</script></head><body>ürün</body></html>')


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


# Sessiz saatler (00:00-08:00 TR) NORMAL alarmın Telegram iletimini
# erteliyor (K69) — gerçek ve istenen bir davranış. Ama uyarı testleri saati sabitlemiyordu: paket her gece
# 00:00-08:00 arasında KIRMIZIYA dönüyordu ve bu, gerçek koşuda yakalandı
# (yerel saat 00:04'te altı test birden düştü). CI için de geçerli — 21:00-05:00
# UTC arasında tetiklenen her koşu rastgele kırılırdı.
#
# Çözüm saatin SABİTLENMESİ, kuralın kapatılması değil: gerçek `sessiz_saat_mi`
# çağrılmaya devam ediyor, yalnızca "şimdi"nin yerine sabit bir öğle vakti
# konuyor. Kuralın kendisi aşağıda ayrıca test ediliyor.
OGLE_UTC = datetime(2026, 8, 15, 11, 0)      # naive UTC → 14:00 Türkiye


def _saati_sabitle(monkeypatch, an):
    from keepmoney import uyari_uretimi
    from keepmoney.zaman import sessiz_saat_mi as gercek

    monkeypatch.setattr(
        uyari_uretimi, "sessiz_saat_mi",
        lambda baslangic, bitis, dt=None: gercek(baslangic, bitis, dt or an))


@pytest.fixture(autouse=True)
def _gunduz(monkeypatch):
    _saati_sabitle(monkeypatch, OGLE_UTC)


def _bugun_tr(saat: int, dakika: int = 0) -> datetime:
    """Bugünün (Türkiye takvimi) `saat:dakika` TR anı, naive UTC olarak."""
    from keepmoney.zaman import tr_bugun

    return datetime.combine(tr_bugun(), dtime(saat, dakika)) - timedelta(hours=3)


def _tr_saatine_sabitle(monkeypatch, saat: int, dakika: int = 0) -> datetime:
    """Worker'ın BÜTÜN saatini (hem `sessiz_saat_mi` hem `utc_simdi`) BUGÜNÜN
    Türkiye takvimindeki `saat:dakika`sına sabitler; naive UTC anı döner.

    Sessiz saat ertelemesi (`iletim_sonrasi`) geçişin `simdi`'sinden
    hesaplandığı için yalnızca `sessiz_saat_mi`'yi sabitlemek yetmez. Tarih
    bilerek BUGÜN: geçmiş yardımcıları (`_sabit_medyan_gecmisi` vb.) okumaları
    gerçek "şimdi"ye göre yazıyor, analiz de gerçek `tr_bugun()`'e bakıyor —
    sabit bir eski tarih o hesapları kaydırırdı. Türkiye sabit UTC+3."""
    from keepmoney import uyari_uretimi
    from keepmoney import worker as w

    an = _bugun_tr(saat, dakika)
    monkeypatch.setattr(w, "utc_simdi", lambda: an)
    monkeypatch.setattr(uyari_uretimi, "utc_simdi", lambda: an)
    _saati_sabitle(monkeypatch, an)
    return an


def kur(db, fiyat="50000", url="https://magaza.com/urun", hedef=None,
        puan=None, ad="Test Ürün"):
    """Kullanıcı + ürün + kaynak + izleme kurar."""
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    p = Product(ad=ad, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    s = Source(product_id=p.id, url=url, host="magaza.com")
    db.add(s)
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef)
    db.add(w)
    db.commit()
    cekici = SahteCekici({url: urun_sayfasi(fiyat, puan)})
    return u, p, s, w, Tarayici(db, cekici, HostThrottle(min_gap=0))


def _aktif_izle(db, *urunler, eposta="izleyici@x.com", **alanlar):
    """Her ürüne AKTİF bir izleme ekler (hedefsiz, setsiz — odak değil).

    Tarama seçimi yalnızca en az bir aktif izlemesi olan ürünü alır; sıra/kira
    testleri izlemesiz `Product` satırlarıyla kurulmuştu, onlara bu eklenir.
    Dönen izlemeler `urunler` sırasındadır."""
    u = db.query(User).filter(User.email == eposta).one_or_none()
    if u is None:
        u = User(email=eposta, password_hash="x")
        db.add(u)
        db.commit()
    izlemeler = [Watch(user_id=u.id, product_id=p.id, **alanlar) for p in urunler]
    db.add_all(izlemeler)
    db.commit()
    return izlemeler


# ---------- temel tarama ----------

def test_tarama_fiyati_yazar_ve_gecmise_ekler(db):
    _, p, s, _, t = kur(db, fiyat="52999.90")
    t.urun_tara(p)

    assert p.guncel_fiyat == 52999.90
    assert s.durum == "OK"
    assert s.son_guven == "json-ld"
    assert db.query(PriceReading).count() == 1


def test_puan_ve_yorum_urune_islenir(db):
    _, p, _, _, t = kur(db, fiyat="1000", puan="4.4")
    t.urun_tara(p)
    assert p.puan == 4.4
    assert p.yorum_sayisi == 120


def test_engelli_kaynak_isaretlenir_ve_ceza_alir(db):
    _, p, s, _, t = kur(db)
    t.cekici.sayfalar[s.url] = "__403__"
    t.urun_tara(p)

    assert s.durum == "ENGELLI"
    assert t.throttle.ceza_durumu("magaza.com") > 0
    assert p.guncel_fiyat is None


def test_olu_kaynak_isaretlenir(db):
    _, p, s, _, t = kur(db)
    t.cekici.sayfalar[s.url] = "__404__"
    t.urun_tara(p)
    assert s.durum == "OLU"


def test_geri_cekilmedeki_host_atlanir(db):
    _, p, _, _, t = kur(db)
    t.throttle.cezalandir("magaza.com")           # 5 dk ceza
    t.urun_tara(p)
    assert t.cekici.cagrilar == []                # hiç istek gitmedi


# ---------- bağlam sütunları: sinyal artık atılmıyor (BACKLOG A2) ----------

def _gecmis_ekle(db, p, s, gun_sayisi, guncel_fiyat=1000):
    """`gun_sayisi` FARKLI güne yayılan okuma ekler (bugün HARİÇ — bugünkü
    okuma taramanın kendisinden gelecek). MIN_GUN=5 eşiğini geçmek/geçmemek
    için testler bu sayıyı seçiyor."""
    simdi = utc_simdi()
    for gun in range(gun_sayisi, 0, -1):
        db.add(PriceReading(source_id=s.id, product_id=p.id,
                            fiyat=guncel_fiyat + gun, ts=simdi - timedelta(days=gun)))
    db.commit()


def test_yeterli_gecmiste_bir_tur_sonrasi_baglam_doluyor(db):
    """MIN_GUN (5) eşiğini geçen ürün: bir taramadan sonra sinyal VE
    baglam_ts dolu olmalı — artık hesaplanıp atılmıyor."""
    _, p, s, _, t = kur(db, fiyat="1000")
    _gecmis_ekle(db, p, s, gun_sayisi=6)          # + bugünkü okuma = 7 gün

    t.urun_tara(p)

    assert p.sinyal in ("dip", "ucuz", "pahali")
    assert p.dip90 is not None
    assert p.medyan90 is not None
    assert p.yuzdelik is not None
    assert p.baglam_ts is not None
    assert p.gecmis_gun == 7


def test_yetersiz_gecmiste_sinyal_bos_ama_gecmis_gun_ilerliyor(db):
    """3 günlük geçmiş MIN_GUN (5) altında — `analiz.fiyat_baglami` None
    döner, sinyal boş kalmalı. Ama `gecmis_gun` yine de yazılmalı: A7'nin
    "3/7 gün — geçmiş biriktiriliyor" göstergesi tam bu sayıya dayanıyor,
    sinyal daha hesaplanamıyor olsa bile ilerleme gösterilebilmeli."""
    _, p, s, _, t = kur(db, fiyat="1000")
    _gecmis_ekle(db, p, s, gun_sayisi=2)          # + bugünkü okuma = 3 gün

    t.urun_tara(p)

    assert p.sinyal is None
    assert p.dip90 is None
    assert p.gecmis_gun == 3
    assert p.baglam_ts is not None                # bu tur gerçekten okundu


def test_okunamayan_turda_eski_baglam_korunur(db):
    """İkinci turda kaynak tamamen okunamazsa (`en_iyi is None`, taze fiyat
    yok) altı bağlam sütununa da DOKUNULMAMALI. `uyari_uret` yine de
    `urun.guncel_fiyat` (bayat, önceki tur) ile çağrılır ve teorik olarak
    aynı baglam'ı yeniden üretebilirdi — ama bunu Product'a yazmak "az önce
    doğrulandı" yanılsaması verirdi. Ölçüt: değerler birebir AYNI kalmalı."""
    _, p, s, _, t = kur(db, fiyat="1000")
    _gecmis_ekle(db, p, s, gun_sayisi=6)

    t.urun_tara(p)
    assert p.sinyal is not None                   # önkoşul: ilk tur doldurdu
    eski = (p.sinyal, p.dip90, p.medyan90, p.yuzdelik, p.gecmis_gun, p.baglam_ts)

    t.cekici.sayfalar.pop(s.url)                  # ikinci turda kaynak "yok"
    t.urun_tara(p)

    assert (p.sinyal, p.dip90, p.medyan90, p.yuzdelik,
            p.gecmis_gun, p.baglam_ts) == eski


# ---------- çoklu kaynak ----------

def test_en_ucuz_kaynak_secilir(db):
    u = User(email="a@x.com", password_hash="x")
    p = Product(ad="Ürün", izleyen_sayisi=1)
    db.add_all([u, p])
    db.commit()
    db.add_all([
        Source(product_id=p.id, url="https://a.com/u", host="a.com"),
        Source(product_id=p.id, url="https://b.com/u", host="b.com"),
    ])
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()

    t = Tarayici(db, SahteCekici({
        "https://a.com/u": urun_sayfasi("1200"),
        "https://b.com/u": urun_sayfasi("1100"),
    }), HostThrottle(min_gap=0))
    t.urun_tara(p)
    assert p.guncel_fiyat == 1100


def test_bir_kaynagin_hatasi_digerini_iptal_etmez(db):
    u = User(email="a@x.com", password_hash="x")
    p = Product(ad="Ürün", izleyen_sayisi=1)
    db.add_all([u, p])
    db.commit()
    db.add_all([
        Source(product_id=p.id, url="https://olu.com/u", host="olu.com"),
        Source(product_id=p.id, url="https://iyi.com/u", host="iyi.com"),
    ])
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()

    t = Tarayici(db, SahteCekici({
        "https://olu.com/u": "__404__",
        "https://iyi.com/u": urun_sayfasi("900"),
    }), HostThrottle(min_gap=0))
    t.urun_tara(p)
    assert p.guncel_fiyat == 900


# ---------- koruma katmanı entegrasyonu ----------

def test_supheli_fiyat_gecmise_yazilmaz(db):
    """Ani %90 düşüş: ilk okumada kabul edilmez, ikinci okuma bekler."""
    _, p, s, _, t = kur(db, fiyat="50000")
    t.urun_tara(p)
    assert db.query(PriceReading).count() == 1

    t.cekici.sayfalar[s.url] = urun_sayfasi("2000")
    t.urun_tara(p)

    assert db.query(PriceReading).count() == 1     # yazılmadı
    assert s.bekleyen_fiyat == 2000
    assert p.guncel_fiyat == 50000                 # eski fiyat korundu


def test_ikinci_tutarli_okuma_dogrular(db):
    _, p, s, _, t = kur(db, fiyat="50000")
    t.urun_tara(p)
    t.cekici.sayfalar[s.url] = urun_sayfasi("2000")
    t.urun_tara(p)
    t.urun_tara(p)                                 # aynı değer tekrar

    assert p.guncel_fiyat == 2000
    assert s.bekleyen_fiyat is None
    assert db.query(PriceReading).count() == 2


# ---------- uyarılar ----------

def test_hedef_uyarisi_uretilir(db):
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)
    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "HEDEF").one()
    assert "45.000,00 TL" in uyari.mesaj
    assert w.son_bildirim_ts is not None


def test_hedef_ustundeyse_uyari_yok(db):
    _, p, _, _, t = kur(db, fiyat="55000", hedef=50000)
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 0


def test_cooldown_mukerrer_uyariyi_engeller(db):
    _, p, _, _, t = kur(db, fiyat="45000", hedef=50000)
    t.urun_tara(p)
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1


def test_ek_dusus_cooldownu_deler(db):
    """Cooldown içinde olsa da fiyat %3+ daha düşerse yeniden bildir."""
    _, p, s, _, t = kur(db, fiyat="45000", hedef=50000)
    t.urun_tara(p)
    t.cekici.sayfalar[s.url] = urun_sayfasi("43000")
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 2


def test_susturulmus_izleme_uyari_almaz(db):
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)
    w.sustur_bitis = utc_simdi() + timedelta(days=7)
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).count() == 0


def test_pasif_izleme_uyari_almaz(db):
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)
    w.aktif = False
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).count() == 0


def test_iki_kullanici_farkli_hedef_farkli_uyari(db):
    """Aynı fiyat düşüşü kişiye göre alarm ya da sessizlik."""
    a = User(email="a@x.com", password_hash="x")
    b = User(email="b@x.com", password_hash="x")
    p = Product(ad="Ürün", izleyen_sayisi=2)
    db.add_all([a, b, p])
    db.commit()
    db.add(Source(product_id=p.id, url="https://m.com/u", host="m.com"))
    db.add_all([Watch(user_id=a.id, product_id=p.id, hedef_fiyat=50000),
                Watch(user_id=b.id, product_id=p.id, hedef_fiyat=40000)])
    db.commit()

    t = Tarayici(db, SahteCekici({"https://m.com/u": urun_sayfasi("45000")}), HostThrottle(min_gap=0))
    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.user_id == a.id).count() == 1
    assert db.query(Alert).filter(Alert.user_id == b.id).count() == 0


# ---------- yüzde uyarısı (BACKLOG E2) ----------

def _sabit_medyan_gecmisi(db, p, s, gun_sayisi=6, taban_fiyat=1000.0):
    """`gun_sayisi` FARKLI günde AYNI `taban_fiyat` okuması ekler (bugün
    HARİÇ — o taramanın kendisinden gelecek). `_gecmis_ekle`'nin aksine
    (orada her gün FARKLI bir fiyat, `+gun` kayması) burada TÜM geçmiş
    SABİT — medyan90'ı bugünkü taranan fiyattan BAĞIMSIZ, kontrollü bir
    sayıya (`taban_fiyat`) sabitlemek için: 6 sabit okuma + 1 (düşük)
    bugünkü okuma sıralandığında medyan (7 değerin 4.'sü) hep
    `taban_fiyat` kalır — yüzde eşiği sınır testleri (%14,9 / %15,1) tam
    sayı üzerinden yürüsün diye."""
    simdi = utc_simdi()
    for gun in range(gun_sayisi, 0, -1):
        db.add(PriceReading(source_id=s.id, product_id=p.id,
                            fiyat=taban_fiyat, ts=simdi - timedelta(days=gun)))
    db.commit()


def test_yuzde_esik_altinda_uyari_uretmez(db):
    """Kabul ölçütü: %15 eşiğinde %14,9 düşüş uyarı üretmiyor.

    Medyan 1.000 (sabitlendi), %14,9 düşüş = 851,00 — eşik fiyatı (850,00)
    henüz GEÇMEDİ (851 > 850)."""
    _, p, s, w, t = kur(db, fiyat="851.00")
    w.dusus_yuzdesi = 15
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "YUZDE").count() == 0


def test_yuzde_esik_ustunde_uyari_uretir(db):
    """Kabul ölçütü: %15 eşiğinde %15,1 düşüş uyarı üretiyor.

    Medyan 1.000 (sabitlendi), %15,1 düşüş = 849,00 — eşik fiyatını
    (850,00) GEÇTİ (849 <= 850)."""
    _, p, s, w, t = kur(db, fiyat="849.00")
    w.dusus_yuzdesi = 15
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "YUZDE").one()
    assert "849,00 TL" in uyari.mesaj
    assert w.son_bildirim_ts is not None


def test_hem_hedef_hem_yuzde_saglaninca_yalniz_hedef_cikar(db):
    """Kabul ölçütü: hem hedef hem yüzde sağlanınca yalnızca hedef uyarısı
    çıkıyor — sıra acil → hedef → yüzde → dip, `elif` zinciri ikinci
    uyarıyı BASTIRIR."""
    _, p, s, w, t = kur(db, fiyat="849.00", hedef=900)
    w.dusus_yuzdesi = 15                      # %15,1 düşüş de sağlanıyor
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1
    assert db.query(Alert).filter(Alert.tur == "YUZDE").count() == 0


def test_yuzde_yedi_gunden_az_gecmiste_hic_uretilmez(db):
    """Kabul ölçütü: 7 günden az geçmişte hiç çıkmıyor — medyan az veriyle
    güvenilmez. 5 geçmiş gün + bugün = 6 gün (< 7); fiyat eşiğin ÇOK
    altına (medyanın yarısına) düşse bile YUZDE hiç üretilmemeli."""
    _, p, s, w, t = kur(db, fiyat="500.00")
    w.dusus_yuzdesi = 15
    db.commit()
    _sabit_medyan_gecmisi(db, p, s, gun_sayisi=5)   # 5 + bugün = 6 gün

    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "YUZDE").count() == 0


def test_yuzde_sessiz_saatte_ertelenir(db, monkeypatch):
    """Sessiz saat kuralı yüzde uyarısı için de AYNEN geçerli (BACKLOG E2,
    K69): uyarı YAZILIR, Telegram iletimi sessiz saatin bitişine ertelenir;
    bekleme sayacı da işler (HEDEF'teki aynı davranış,
    `test_sessiz_saatte_normal_alarm_ertelenir`)."""
    an = _tr_saatine_sabitle(monkeypatch, 3, 30)
    _, p, s, w, t = kur(db, fiyat="849.00")
    w.dusus_yuzdesi = 15
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "YUZDE").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)       # aynı gün TR 08:00
    assert w.son_bildirim_ts == an


def test_yuzde_ve_dip_ayni_anda_saglaninca_yalniz_yuzde_cikar(db):
    """Sıra yüzde → dip: ikisi de aynı taramada sağlanabilir (aşırı bir
    düşüş hem yüzde eşiğini geçer hem tüm zamanların dibini kırar) ama
    `elif` zinciri yalnızca YUZDE'yi üretmeli."""
    _, p, s, w, t = kur(db, fiyat="500.00")       # medyanın YARISI — hem
    w.dusus_yuzdesi = 15                          # %15 eşiğini aşıyor hem
    db.commit()                                   # tüm zamanların dibini kırıyor
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "YUZDE").count() == 1
    assert db.query(Alert).filter(Alert.tur == "DIP").count() == 0


# ---------- yeniden kurma / rearm (BACKLOG E4) ----------
# `utc_simdi()` GERÇEK saati döner (bu dosyada yalnızca `sessiz_saat_mi`
# sabitleniyor, bkz. `_gunduz`) — bu yüzden "N gün geçti" GERÇEK zamanı
# ileri sarmak yerine `son_bildirim_ts`i GEÇMİŞE elle çekerek simüle
# ediliyor. Aynı tekniğin `test_ek_dusus_cooldownu_deler` ile ortak
# noktası: ikisi de gerçek "şimdi" ile geçmiş bir zaman damgası
# arasındaki FARKI test ediyor, zamanın kendisini değil.

def test_yeniden_kur_suresi_dolunca_tekrar_uyari_cikar(db):
    """Kabul ölçütü: süre dolunca aynı ürün için tekrar uyarı çıkıyor."""
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)
    w.yeniden_kur_gun = 3
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1

    w.son_bildirim_ts = utc_simdi() - timedelta(days=4)   # 3 günlük eşiği aştı
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 2


def test_yeniden_kur_suresi_dolmadan_tekrar_uyari_cikmaz(db):
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)
    w.yeniden_kur_gun = 7
    db.commit()
    t.urun_tara(p)

    w.son_bildirim_ts = utc_simdi() - timedelta(days=2)   # 7 günlük eşiğin İÇİNDE
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1


def test_yeniden_kur_gun_bos_ise_varsayilan_yedi_gun_kullanilir(db):
    """`yeniden_kur_gun` hiç seçilmediyse (`None`) E1'in şema yorumunda
    yazılı varsayılan (7 gün) uygulanır."""
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)
    t.urun_tara(p)

    w.son_bildirim_ts = utc_simdi() - timedelta(days=6)
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1  # 6 < 7, henüz değil

    w.son_bildirim_ts = utc_simdi() - timedelta(days=8)
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 2  # 8 > 7


def test_yeniden_kur_gun_hic_secilirse_bir_daha_uyari_cikmaz(db):
    """Kabul ölçütü: 'hiç' (0) seçilirse bir daha çıkmıyor — EK DÜŞÜŞ
    İSTİSNASI DAHİL (kullanıcı açıkça "rahatsız etme" dedi), süre ne kadar
    geçerse geçsin ve fiyat ne kadar düşerse düşsün."""
    _, p, s, w, t = kur(db, fiyat="45000", hedef=50000)
    w.yeniden_kur_gun = 0
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1

    w.son_bildirim_ts = utc_simdi() - timedelta(days=365)
    db.commit()
    t.cekici.sayfalar[s.url] = urun_sayfasi("10000")      # büyük ek düşüş
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1  # hâlâ 1


# ---------- set bütçe uyarısı ----------

def test_set_toplami_butcenin_altina_inince_uyarir(db):
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    db.commit()
    s = WatchSet(user_id=u.id, ad="PC Toplama", hedef_butce=100000)
    db.add(s)
    db.commit()

    urunler = []
    for ad, fiyat in [("CPU", "30000"), ("GPU", "60000")]:
        p = Product(ad=ad, izleyen_sayisi=1)
        db.add(p)
        db.commit()
        db.add(Source(product_id=p.id, url=f"https://m.com/{ad}", host="m.com"))
        db.add(Watch(user_id=u.id, product_id=p.id, setler=[s]))
        db.commit()
        urunler.append((p, fiyat))

    t = Tarayici(db, SahteCekici({
        f"https://m.com/{p.ad}": urun_sayfasi(f) for p, f in urunler}), HostThrottle(min_gap=0))
    for p, _ in urunler:
        t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").first()
    assert uyari is not None
    assert "90.000,00 TL" in uyari.mesaj


def test_eksik_uyeli_set_uyari_uretmez(db):
    """Bir üyenin fiyatı bilinmiyorsa toplam güvenilmez — sessiz kal."""
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    db.commit()
    s = WatchSet(user_id=u.id, ad="Set", hedef_butce=100000)
    db.add(s)
    db.commit()

    p1 = Product(ad="CPU", izleyen_sayisi=1)
    p2 = Product(ad="GPU", izleyen_sayisi=1)     # hiç taranmayacak
    db.add_all([p1, p2])
    db.commit()
    db.add(Source(product_id=p1.id, url="https://m.com/cpu", host="m.com"))
    # Üyelik ÖNCE değil SONRA kuruluyor: `setler=[s]` iki nesneyi birden
    # `add_all` ederken, ikincisi işlenirken `s.watches` tembel yüklemesi
    # autoflush tetikliyor ve SQLAlchemy "add operation won't proceed" diye
    # uyarıyordu. Ölçüldü — üyelikler yine de yazılıyor, yani uyarı yanlış
    # alarm; ama gürültü gerçek bir uyarıyı gizler.
    w1 = Watch(user_id=u.id, product_id=p1.id)
    w2 = Watch(user_id=u.id, product_id=p2.id)
    db.add_all([w1, w2])
    db.commit()
    s.watches.extend([w1, w2])
    db.commit()
    # TESTİN KENDİ ÖNKOŞULU: set boş kalsaydı uyarı yine çıkmazdı (boş set
    # hedefte sayılmaz) ve test doğru sebepten değil, yanlış sebepten geçerdi.
    assert len(s.watches) == 2

    t = Tarayici(db, SahteCekici({"https://m.com/cpu": urun_sayfasi("30000")}), HostThrottle(min_gap=0))
    t.urun_tara(p1)
    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 0


def _masa_seti_duraklatilmis_uyeyle(db, kilitli=False):
    """"Masa" seti (bütçe 60.000): A aktif; B duraklatılmış, ürünü 20.000'de
    DONMUŞ (artık taranmıyor — mağazada 30.000 olsa da bilmiyoruz)."""
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    db.commit()
    s = WatchSet(user_id=u.id, ad="Masa", hedef_butce=60000)
    pa = Product(ad="Masa A", izleyen_sayisi=1)
    pb = Product(ad="Masa B", izleyen_sayisi=1, guncel_fiyat=20000.0)
    db.add_all([s, pa, pb])
    db.commit()
    db.add_all([
        Source(product_id=pa.id, url="https://m.com/a", host="m.com"),
        Source(product_id=pb.id, url="https://m.com/b", host="m.com",
               durum="OK", son_fiyat=20000.0),
    ])
    wa = Watch(user_id=u.id, product_id=pa.id)
    wb = Watch(user_id=u.id, product_id=pb.id, aktif=False, kilitli=kilitli,
               kilitli_fiyat=20000.0 if kilitli else None)
    db.add_all([wa, wb])
    db.commit()
    s.watches.extend([wa, wb])
    db.commit()
    assert len(s.watches) == 2                  # önkoşul: set boş değil
    t = Tarayici(db, SahteCekici({"https://m.com/a": urun_sayfasi("39000")}),
                 HostThrottle(min_gap=0))
    return pa, wb, t


def test_duraklatilmis_kilitsiz_uyeli_set_uyari_uretmez(db):
    """Hesaplanan toplam 59.000 < 60.000 ama B'nin fiyatı donmuş: gerçek
    toplam bilinmiyor — yanlış "Set hedefte" yerine sessizlik."""
    pa, _, t = _masa_seti_duraklatilmis_uyeyle(db)
    t.urun_tara(pa)
    assert pa.guncel_fiyat == 39000.0           # A gerçekten okundu
    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 0


def test_duraklatilmis_uye_kilitliyse_set_uyarisi_gider(db):
    """Kilitli üye sabit fiyatla girer, taramaya bağlı değil."""
    pa, _, t = _masa_seti_duraklatilmis_uyeyle(db, kilitli=True)
    t.urun_tara(pa)
    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    assert "59.000,00 TL" in uyari.mesaj


def test_duraklatilmis_uye_surdurulunce_set_uyarisi_yeniden_uretilir(db):
    pa, wb, t = _masa_seti_duraklatilmis_uyeyle(db)
    t.urun_tara(pa)
    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 0

    wb.aktif = True                             # fiyatı biliniyor (20.000)
    db.commit()
    t.urun_tara(pa)
    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    assert "59.000,00 TL" in uyari.mesaj


def test_duraklatilmis_kilitsiz_uye_set_ozetinde_de_toplama_girmez(db):
    """Ekran ile uyarı aynı kuraldan: worker SET_HEDEF yazmıyorsa set özeti
    de "bütçe altında" demez; üye satırı sebebi söyler. Eskiden duraklatma
    kuralı yalnızca worker'daydı ve özet fiyatı taze üyeyi toplama katıyordu."""
    from keepmoney.servisler import setler as set_svc

    pa, wb, t = _masa_seti_duraklatilmis_uyeyle(db)
    # B'nin fiyatı TAZE (dünkü okuma): eski/fiyatsız sayılmasın, toplama
    # girmemesinin tek sebebi duraklatma olsun.
    kb = db.query(Source).filter(Source.product_id == wb.product_id).one()
    db.add(PriceReading(product_id=wb.product_id, source_id=kb.id,
                        fiyat=20000, ts=utc_simdi() - timedelta(days=1)))
    db.commit()
    t.urun_tara(pa)
    s = db.query(WatchSet).one()

    ozet = set_svc.ozet(db, s)
    satir = next(u for u in ozet["uyeler"] if u["izleme_id"] == wb.id)
    assert (satir["toplama_girer"], satir["disarida_sebebi"],
            satir["disarida_metni"]) == (
        False, "duraklatildi", "duraklatıldı, toplama girmiyor")
    assert ozet["hedefte"] is False
    assert ozet["disarida_ozeti"] == "1 üye duraklatıldı, toplama girmiyor"
    assert set_svc.uye_fiyati(wb) is None
    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 0


# ---------- sıra seçimi ve uyarlanabilir aralık ----------

def test_hic_taranmamis_urun_siraya_girer(db):
    _, p, _, _, t = kur(db)
    assert p in t.taranacak_urunler()


def test_yeni_taranmis_urun_siraya_girmez(db):
    _, p, _, _, t = kur(db)
    p.son_kontrol = utc_simdi()
    p.kontrol_araligi_dk = 180
    p.sonraki_kontrol = utc_simdi() + timedelta(minutes=180)
    db.commit()
    assert t.taranacak_urunler() == []


def test_vakti_gelen_urun_siraya_girer(db):
    _, p, _, _, t = kur(db)
    p.sonraki_kontrol = utc_simdi() - timedelta(minutes=1)
    db.commit()
    assert p in t.taranacak_urunler()


def test_tarama_sonrasi_sira_zamani_yazilir(db):
    """Kuyruğun ilerlemesi buna bağlı: yazılmazsa ürün her turda yeniden
    taranır ve tarayıcı tek ürüne kilitlenir."""
    _, p, _, _, t = kur(db)
    t.urun_tara(p)
    assert p.sonraki_kontrol is not None
    beklenen = utc_simdi() + timedelta(minutes=p.kontrol_araligi_dk)
    assert abs((p.sonraki_kontrol - beklenen).total_seconds()) < 60
    assert t.taranacak_urunler() == []


def test_secim_tum_tabloyu_belege_cekmez(db):
    """Süzme SQL'de olmalı. Python'da süzülürse limit'in bir anlamı kalmaz
    ve her tur tam tablo taraması olur."""
    urunler = [Product(ad=f"U{n}", izleyen_sayisi=1) for n in range(30)]
    db.add_all(urunler)
    db.commit()
    _aktif_izle(db, *urunler)
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))

    sorgular = []
    from sqlalchemy import event
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, params, *a, **kw):
        sorgular.append((ifade, params))

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        secilen = t.taranacak_urunler(limit=5)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)

    assert len(secilen) == 5
    assert any("LIMIT" in i.upper() for i, _ in sorgular), sorgular


def test_cok_izlenen_urun_once_taranir(db):
    az = Product(ad="Az izlenen", izleyen_sayisi=1)
    cok = Product(ad="Çok izlenen", izleyen_sayisi=50)
    db.add_all([az, cok])
    db.commit()
    _aktif_izle(db, az, cok)
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))
    assert t.taranacak_urunler()[0].ad == "Çok izlenen"


def test_hedefe_yakin_urun_sik_taranir(db):
    _, p, _, _, t = kur(db, fiyat="52000", hedef=50000)   # %4 yakın
    t.urun_tara(p)
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK


def test_hareketsiz_urun_seyrek_taranir(db):
    _, p, s, _, t = kur(db, fiyat="50000", hedef=10000)   # hedef çok uzak
    for gun in range(10, 0, -1):
        db.add(PriceReading(product_id=p.id, source_id=s.id, fiyat=50000,
                            ts=utc_simdi() - timedelta(days=gun)))
    db.commit()
    t.urun_tara(p)
    assert p.kontrol_araligi_dk == ARALIK_MAKS_DK


def test_okunamayan_urun_sik_denenir(db):
    _, p, s, _, t = kur(db)
    t.cekici.sayfalar[s.url] = "__403__"
    t.urun_tara(p)
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK


# ---------- tur ----------

def test_tur_calistir_ozet_dondurur(db):
    _, _p, _, _, t = kur(db, fiyat="1000", hedef=2000)
    sonuc = t.tur_calistir()
    assert sonuc.taranan_urun == 1
    assert sonuc.okunan_kaynak == 1
    assert sonuc.uretilen_uyari == 1


# ---------- gözlemlenebilirlik ----------

def test_basarili_okuma_domain_sagligina_yazilir(db):
    from keepmoney.models import DomainHealth
    _, p, _, _, t = kur(db, fiyat="1000")
    t.urun_tara(p)

    d = db.query(DomainHealth).filter(DomainHealth.domain == "magaza.com").one()
    assert d.basarili == 1
    assert d.basarisiz == 0
    assert d.son_durum == "OK"


def test_engelli_okuma_basarisiz_sayilir(db):
    from keepmoney.models import DomainHealth
    _, p, s, _, t = kur(db)
    t.cekici.sayfalar[s.url] = "__403__"
    t.urun_tara(p)

    d = db.query(DomainHealth).filter(DomainHealth.domain == "magaza.com").one()
    assert d.basarisiz == 1
    assert d.son_durum == "ENGELLI"


def test_olu_kaynak_domain_sagligina_yansir(db):
    from keepmoney.models import DomainHealth
    _, p, s, _, t = kur(db)
    t.cekici.sayfalar[s.url] = "__404__"
    t.urun_tara(p)
    assert db.query(DomainHealth).one().son_durum == "OLU"


# ---------- bozuk kaynak bildirimi (KAYNAK_BOZUK) ----------

def test_ust_uste_hata_kullaniciya_bildirilir(db):
    """Bir dönem bu uyarı HİÇ üretilmiyordu: `karar.dogrula` "bozuk" diyor,
    `hata_serisi` artıyor, arayüzde etiketi bile hazır — ama Alert satırı
    hiç yazılmıyordu. Kaynak sessizce ölünce kullanıcı bayat fiyata bakıyordu.
    """
    _, p, _s, _, t = kur(db)
    t.cekici.sayfalar.clear()            # her tur "sayfa yok" → hata

    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    for _ in range(BOZUK_HATA_ESIGI):
        t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").all()
    assert len(uyari) == 1
    assert "okunamıyor" in uyari[0].baslik
    assert db.query(Source).one().bozuk_uyarildi is True


def test_esik_altinda_bildirim_gitmez(db):
    """Tek turluk arıza gürültüdür — site bakımda olabilir."""
    _, p, _s, _, t = kur(db)
    t.cekici.sayfalar.clear()
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 0


def test_ayni_ariza_icin_tek_bildirim(db):
    """Kaynak günlerce bozuk kalabilir; her turda bildirim spam olur."""
    _, p, _s, _, t = kur(db)
    t.cekici.sayfalar.clear()
    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    for _ in range(BOZUK_HATA_ESIGI + 4):
        t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 1


def test_kaynak_duzelince_bayrak_dusr(db):
    """Düzelip yeniden bozulan kaynak için tekrar haber verilebilmeli."""
    url = "https://magaza.com/urun"
    _, p, _s, _, t = kur(db, url=url)
    t.cekici.sayfalar.clear()
    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    for _ in range(BOZUK_HATA_ESIGI):
        t.urun_tara(p)
    assert db.query(Source).one().bozuk_uyarildi is True

    t.cekici.sayfalar[url] = urun_sayfasi("50000")
    t.urun_tara(p)
    kaynak = db.query(Source).one()
    assert kaynak.bozuk_uyarildi is False
    assert kaynak.hata_serisi == 0


def test_calisan_kaynak_varsa_bildirim_gitmez(db):
    """Ürünün başka kaynağı fiyat veriyorsa kullanıcının umurunda değil —
    doğru fiyatı görmeye devam ediyor. Gürültü üretme."""
    iyi = "https://iyi.com/urun"
    kotu = "https://kotu.com/urun"
    _, p, _s, _, t = kur(db, url=kotu)
    db.add(Source(product_id=p.id, url=iyi, host="iyi.com"))
    db.commit()
    t.cekici.sayfalar = {iyi: urun_sayfasi("50000")}   # kotu.com hep hata

    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    for _ in range(BOZUK_HATA_ESIGI + 2):
        t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 0
    assert db.query(Product).one().guncel_fiyat == 50000


def test_olu_sayfa_hemen_bildirilir(db):
    """404 kalıcıdır — eşik beklemeye gerek yok."""
    url = "https://magaza.com/urun"
    _, p, _s, _, t = kur(db, url=url)
    t.cekici.sayfalar[url] = "__404__"
    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").one()
    assert "kaldırılmış" in uyari.mesaj


def test_bozuk_bildirimi_tum_izleyenlere_gider(db):
    _, p, _s, _, t = kur(db)
    ikinci = User(email="b@x.com", password_hash="x")
    db.add(ikinci)
    db.commit()
    db.add(Watch(user_id=ikinci.id, product_id=p.id))
    db.commit()

    t.cekici.sayfalar.clear()
    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    for _ in range(BOZUK_HATA_ESIGI):
        t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 2


def test_gecmis_urun_basina_tek_kez_okunur(db):
    """`uyari_uret` ve `_sonraki_aralik` ayrı ayrı tüm fiyat geçmişini
    çekiyordu — ürün başına iki tam tablo taraması."""
    _, p, s, _, t = kur(db)
    for gun in range(5):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=50000,
                            ts=utc_simdi() - timedelta(days=gun)))
    db.commit()

    cagrilar = []
    gercek = t._okuma_gecmisi
    t._okuma_gecmisi = lambda pid: (cagrilar.append(pid), gercek(pid))[1]

    t.urun_tara(p)
    assert len(cagrilar) == 1, f"{len(cagrilar)} kez okundu"


def test_tarama_ayni_hosta_aralik_birakir(db):
    """Throttle çağrılıyor mu? Bir dönem hiç çağrılmıyordu: tarayıcı bir
    turda aynı siteye tüm istekleri arka arkaya atıp IP'yi yaktırırdı."""
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    p = Product(ad="Ürün", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    sayfalar = {}
    for n in range(3):
        url = f"https://magaza.com/u{n}"
        db.add(Source(product_id=p.id, url=url, host="magaza.com"))
        sayfalar[url] = urun_sayfasi("1000")
    db.commit()

    throttle = HostThrottle(min_gap=0)
    beklenenler = []
    gercek = throttle.bekle
    throttle.bekle = lambda h: (beklenenler.append(h), gercek(h))[1]

    Tarayici(db, SahteCekici(sayfalar), throttle).urun_tara(p)
    assert beklenenler == ["magaza.com"] * 3


def test_geri_cekilmedeki_host_bekletilmez(db):
    """Cezalı host atlanmalı, sırasını BEKLEMEMELİ — beklerse worker
    slotu dakikalarca işgal edilir ve tüm tarama kilitlenir."""
    _, p, _s, _, t = kur(db)
    t.throttle.cezalandir("magaza.com")
    # Kanıt uykunun YOKLUĞU: `bekle` hiç çağrılmaz. Eskiden "1 sn'den kısa
    # sürdü" diye ölçülüyordu; yavaş CI koşucusunda 1,44 sn sürüp düştü.
    # Süre sınırı yalnızca kaba bir emniyet (ceza tabanı dakikalar).
    beklenenler = []
    t.throttle.bekle = lambda h: beklenenler.append(h)

    basla = time.monotonic()
    t.urun_tara(p)
    assert beklenenler == []
    assert time.monotonic() - basla < 30
    assert t.cekici.cagrilar == []


def test_robots_yasakliysa_taranmaz(db):
    """Site sahibinin iradesi. Yok saymak IP'nin kalıcı engellenmesine ve
    savunulabilir bir konumun kaybına mal olur."""
    _, p, _s, _, t = kur(db)

    class YasakKapi:
        def izin_var_mi(self, url):
            return False

    t.robots = YasakKapi()
    t.urun_tara(p)

    assert t.cekici.cagrilar == []            # sayfaya HİÇ gidilmedi
    assert db.query(Source).one().durum == "ENGELLI"


def test_robots_izin_verince_taranir(db):
    _, p, _s, _, t = kur(db)
    t.urun_tara(p)
    assert len(t.cekici.cagrilar) == 1
    assert db.query(Product).one().guncel_fiyat == 50000


# ── Stokta yok: arıza değil, olgu ────────────────────────────────
# Gerçek denemede 13 linkin 2'si stoktan düşmüştü. Fiyatın okunamaması iki
# apayrı şey olabilir: ayıklayıcı bozulmuş olabilir ya da ürünün o an fiyatı
# yoktur. Birincisi düzeltilecek arıza, ikincisi kullanıcıya söylenecek olgu.

STOK_YOK_SAYFASI = (
    '<html><head><title>Ürün</title>'
    '<script type="application/ld+json">'
    '{"@type":"Product","offers":'
    '{"availability":"https://schema.org/OutOfStock"}}'
    '</script></head><body>ürün</body></html>')


def _stok_yok_kur(db):
    u = User(email="s@x.com", password_hash="x")
    db.add(u)
    prd = Product(ad="Tükenen Ürün", izleyen_sayisi=1)
    db.add(prd)
    db.commit()
    s = Source(product_id=prd.id, url="https://magaza.com/tukendi",
               host="magaza.com")
    db.add(s)
    db.add(Watch(user_id=u.id, product_id=prd.id))
    db.commit()
    cekici = SahteCekici({"https://magaza.com/tukendi": STOK_YOK_SAYFASI})
    return s, Tarayici(db, cekici, HostThrottle(min_gap=0))


def test_stok_yok_ayri_durum_olarak_kaydedilir(db):
    kaynak, t = _stok_yok_kur(db)
    t.kaynak_oku(kaynak)
    assert kaynak.durum == "STOKTA_YOK"
    assert kaynak.son_kontrol is not None


def test_stok_yok_hata_sayacini_sifirlar(db):
    """Haftalarca stokta olmayan bir ürün yüzünden 'fiyatını okuyamıyorum'
    uyarısı gitmemeli."""
    kaynak, t = _stok_yok_kur(db)
    kaynak.hata_serisi = 2
    t.kaynak_oku(kaynak)
    assert kaynak.hata_serisi == 0
    assert Tarayici._kaynak_bozuk_mu(kaynak) is False


def test_stok_yok_fiyatsiz_ama_isaretli_satir_yazar(db):
    """BACKLOG B4 — eskiden STOKTA_YOK hiç satır yazmazdı: "tarandı, stokta
    yoktu" ile "hiç taranmadı" grafikte AYNI görünüyordu (ikisi de boşluk).
    Şimdi `fiyat=None, stokta_var=False` ile İŞARETLİ bir satır yazılır —
    uydurma bir FİYAT değeri hâlâ YOK (`okumalar()`in `if f` süzgeci bu
    satırı istatistikten dışlar), ama grafiğin çizgiyi KESEBİLMESİ için
    gereken sinyal artık var."""
    kaynak, t = _stok_yok_kur(db)
    okuma = t.kaynak_oku(kaynak)
    assert okuma.fiyat is None
    assert okuma.ekstra["stok_yok"] is True

    satir = db.query(PriceReading).one()
    assert satir.fiyat is None
    assert satir.stokta_var is False
    assert satir.source_id == kaynak.id


# ---------- sessiz saatler ----------

def test_sessiz_saatte_normal_alarm_ertelenir(db, monkeypatch):
    """00:00-08:00 arası normal alarm Telegram'a GİTMEZ ama YAZILIR (K69).

    Eskiden uyarı hiç yazılmıyordu ("`son_bildirim_ts` güncellenmediği için
    sabah ilk turda kendiliğinden tetiklenir"); worker sabah açık değilse
    olay kayboluyordu. Şimdi satır hemen yazılır (web/CLI'da görünür),
    iletimi aynı gün TR 08:00'e (UTC 05:00) ertelenir; bekleme sayacı da
    işler ki sabah aynı olay için ikinci uyarı çıkmasın.
    """
    an = _tr_saatine_sabitle(monkeypatch, 2)
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)

    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "HEDEF").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)
    assert uyari.iletim_sonrasi == an + timedelta(hours=6)
    assert uyari.created_at == an
    assert w.son_bildirim_ts == an


def test_sessiz_saatte_acil_esigi_deler(db, monkeypatch):
    """ACİL fiyat, sessiz saati DELER — kullanıcı bu eşiği tam da bunun için
    koyuyor. Uyarı yine HEDEF türünde çıkar; aciliyet başlıkta belirtilir.
    Erteleme YOK: `iletim_sonrasi` NULL, hemen iletilir."""
    _tr_saatine_sabitle(monkeypatch, 2)
    _, p, _, w, t = kur(db, fiyat="45000", hedef=50000)
    w.acil_fiyat = 46000
    db.commit()

    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "HEDEF").one()
    assert "ACİL" in uyari.baslik
    assert uyari.iletim_sonrasi is None


def test_sessiz_saat_disinda_iletim_ertelenmez(db, monkeypatch):
    _tr_saatine_sabitle(monkeypatch, 14)
    _, p, _, _, t = kur(db, fiyat="45000", hedef=50000)

    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "HEDEF").one().iletim_sonrasi is None


def test_sessiz_saatte_yazilan_uyari_sabah_ikinci_kez_cikmaz(db, monkeypatch):
    """Bekleme kuralı değişmedi: TR 02:00'de yazılan HEDEF uyarısından sonra
    aynı fiyatla TR 02:30 ve TR 09:00 taramaları ikinci uyarı üretmez."""
    _tr_saatine_sabitle(monkeypatch, 2)
    _, p, _, _, t = kur(db, fiyat="45000", hedef=50000)
    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1

    for saat, dakika in ((2, 30), (9, 0)):
        _tr_saatine_sabitle(monkeypatch, saat, dakika)
        t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1
    assert db.query(Alert).count() == 1


def test_sessiz_saatte_ayni_taramada_tek_fiyat_uyarisi(db, monkeypatch):
    """`elif` zinciri sessiz saatte de geçerli: hem hedef hem yüzde
    sağlanınca yalnızca HEDEF yazılır (ertelenmiş olarak)."""
    _tr_saatine_sabitle(monkeypatch, 2)
    _, p, s, w, t = kur(db, fiyat="849.00", hedef=900)
    w.dusus_yuzdesi = 15
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "YUZDE").count() == 0
    assert db.query(Alert).filter(Alert.tur == "DIP").count() == 0
    uyari = db.query(Alert).filter(Alert.tur == "HEDEF").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)


def test_sessiz_saatte_dip_yazilir_ve_ertelenir(db_uretim, monkeypatch):
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 2)
    _, p, s, _, t = kur(db, fiyat="900.00")             # hedef/yüzde yok
    _sabit_medyan_gecmisi(db, p, s)                     # 6 gün 1000 + bugün

    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "DIP").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)


def test_sessiz_saatte_dip_freni_sabah_da_isler(db_uretim, monkeypatch):
    """DIP'in 24 saatlik freni gece yazılan uyarıyı da sayar: sabah aynı dip
    için ikinci uyarı yok."""
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 2)
    _, p, s, _, t = kur(db, fiyat="900.00")
    _sabit_medyan_gecmisi(db, p, s)
    t.urun_tara(p)

    _tr_saatine_sabitle(monkeypatch, 9)
    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "DIP").count() == 1


def test_sessiz_saatte_sahte_indirim_yazilir_ve_ertelenir(db, monkeypatch):
    """Şişirilmiş fiyattan "indirim": 90 günün medyanı 1.000, son günlerde
    1.500 görülmüş, fiyat 1.500 → 1.200'e düşüyor (medyanın %20 üstü).
    `uyari_uret` doğrudan çağrılır — koruma katmanını aradan çıkarmak için."""
    an = _tr_saatine_sabitle(monkeypatch, 2)
    _, p, s, _, t = kur(db, fiyat="1200")
    for gun in range(10, 2, -1):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1000.0,
                            ts=an - timedelta(days=gun)))
    for gun in (2, 1):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1500.0,
                            ts=an - timedelta(days=gun)))
    p.guncel_fiyat = 1200.0
    db.commit()

    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()

    uyari = db.query(Alert).filter(Alert.tur == "SAHTE_INDIRIM").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)


def _iki_uyeli_set_kur(db):
    u = User(email="set@x.com", password_hash="x")
    db.add(u)
    db.commit()
    s = WatchSet(user_id=u.id, ad="PC Toplama", hedef_butce=100000)
    db.add(s)
    db.commit()
    urunler = []
    for ad, fiyat in [("CPU", "30000"), ("GPU", "60000")]:
        p = Product(ad=ad, izleyen_sayisi=1)
        db.add(p)
        db.commit()
        db.add(Source(product_id=p.id, url=f"https://m.com/{ad}", host="m.com"))
        db.add(Watch(user_id=u.id, product_id=p.id, setler=[s]))
        db.commit()
        urunler.append((p, fiyat))
    t = Tarayici(db, SahteCekici({
        f"https://m.com/{p.ad}": urun_sayfasi(f) for p, f in urunler}),
        HostThrottle(min_gap=0))
    return s, [p for p, _ in urunler], t


def test_sessiz_saatte_set_uyarisi_yazilir_ve_ertelenir(db, monkeypatch):
    an = _tr_saatine_sabitle(monkeypatch, 2)
    s, urunler, t = _iki_uyeli_set_kur(db)
    for p in urunler:
        t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)
    assert s.son_bildirim_ts == an                    # 4 saatlik fren işler


def test_sessiz_saatte_fiyat_okunamayan_turda_set_uyarisi_ertelenir(
        db_uretim, monkeypatch):
    """`fiyat_okundu=False` dalı: bayat fiyatla fiyat uyarısı yok, set
    uyarısı (kilitli üyeyle hedefte) yazılır ve sabaha ertelenir."""
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 2)
    _, p, w, _, t = _stokta_yok_set_kur(db)
    w.kilitli = True
    w.kilitli_fiyat = 800.0
    db.commit()

    t.urun_tara(p)

    assert p.sources[0].durum == "STOKTA_YOK"           # önkoşul
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 0
    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)


# ---------- ACİL ile ertelenmiş uyarılar (K69) ----------
# Gece yazılan normal HEDEF de `son_bildirim_ts`i günceller. ACİL'in 3 saatlik
# freni onu sayarsa 03:00'teki ACİL bastırılır ve gece hiçbir şey gitmez;
# 08:00'de eski fiyatlı mesaj gider. Fren kullanıcıya henüz ulaşmamış
# bildirimi saymaz; ACİL yazılınca o izlemenin ertelenmişleri serbest kalır.

def _acil_kur(db, fiyat="45000"):
    _, p, s, w, t = kur(db, fiyat=fiyat, hedef=50000)
    w.acil_fiyat = 40000
    db.commit()
    return p, s, w, t


def _hedefler(db):
    return (db.query(Alert).filter(Alert.tur == "HEDEF")
            .order_by(Alert.created_at, Alert.id).all())


def test_gece_ertelenmis_hedeften_sonra_acil_hemen_yazilir(db_uretim, monkeypatch):
    """02:00 normal HEDEF (ertelenmiş) → 03:00 acil eşiğin altı: ACİL
    beklemeden yazılır, hemen iletilir; 02:00 uyarısı da serbest kalır."""
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 2)
    p, s, _, t = _acil_kur(db)
    t.urun_tara(p)
    assert [h.iletim_sonrasi for h in _hedefler(db)] == [_bugun_tr(8)]

    t.cekici.sayfalar[s.url] = urun_sayfasi("39000")
    _tr_saatine_sabitle(monkeypatch, 3)
    t.urun_tara(p)

    gece, acil = _hedefler(db)
    assert "ACİL" in acil.baslik and "39.000" in acil.mesaj
    assert acil.iletim_sonrasi is None
    assert gece.iletim_sonrasi is None, "02:00 uyarısı serbest bırakılmadı"


def test_acilden_sonraki_taramada_yeni_acil_cikmaz(db_uretim, monkeypatch):
    """ACİL yazılıp iletilebilir olunca 3 saatlik fren yeniden işler."""
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 2)
    p, s, _, t = _acil_kur(db)
    t.urun_tara(p)
    t.cekici.sayfalar[s.url] = urun_sayfasi("39000")
    _tr_saatine_sabitle(monkeypatch, 3)
    t.urun_tara(p)
    assert len(_hedefler(db)) == 2                     # önkoşul

    _tr_saatine_sabitle(monkeypatch, 3, 30)
    t.urun_tara(p)

    assert len(_hedefler(db)) == 2


def test_gunduz_iletilmis_hedeften_bir_saat_sonra_acil_bastirilir(
        db_uretim, monkeypatch):
    """Normal fren değişmedi: kullanıcıya ULAŞMIŞ bir HEDEF'ten 1 saat
    sonra ACİL 3 saatlik frene takılır."""
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 14)
    p, s, _, t = _acil_kur(db)
    t.urun_tara(p)
    (ilk,) = _hedefler(db)
    assert ilk.iletim_sonrasi is None
    ilk.telegram_gonderildi = True
    db.commit()

    t.cekici.sayfalar[s.url] = urun_sayfasi("39000")
    _tr_saatine_sabitle(monkeypatch, 15)
    t.urun_tara(p)

    assert len(_hedefler(db)) == 1


def test_iletilmis_acilden_sonra_araya_giren_ertelenmis_dip_freni_delmez(
        db_uretim, monkeypatch):
    """Kural "en son HEDEF/YUZDE uyarısı ertelenmiş mi": 02:00'de ACİL
    iletildi, 02:30'da ertelenmiş bir DIP yazıldı → 03:00'te (3 saat
    içinde) yeni ACİL ÇIKMAZ ve DIP serbest kalmaz."""
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 2)
    p, _, w, t = _acil_kur(db, fiyat="39000")
    t.urun_tara(p)
    (acil,) = _hedefler(db)
    assert "ACİL" in acil.baslik and acil.iletim_sonrasi is None
    acil.telegram_gonderildi = True
    db.add(Alert(user_id=w.user_id, watch_id=w.id, tur="DIP", baslik="d",
                 mesaj="m", created_at=_bugun_tr(2, 30),
                 iletim_sonrasi=_bugun_tr(8)))
    db.commit()

    _tr_saatine_sabitle(monkeypatch, 3)
    t.urun_tara(p)

    assert len(_hedefler(db)) == 1
    dip = db.query(Alert).filter(Alert.tur == "DIP", Alert.baslik == "d").one()
    assert dip.iletim_sonrasi == _bugun_tr(8)


def test_acil_baska_izlemenin_ertelenmis_uyarisini_serbest_birakmaz(
        db_uretim, monkeypatch):
    db = db_uretim
    _tr_saatine_sabitle(monkeypatch, 2)
    p, s, w, t = _acil_kur(db)
    baska_urun = Product(ad="Başka", izleyen_sayisi=1)
    db.add(baska_urun)
    db.commit()
    baska = Watch(user_id=w.user_id, product_id=baska_urun.id)
    db.add(baska)
    db.commit()
    db.add(Alert(user_id=w.user_id, watch_id=baska.id, tur="DIP", baslik="b",
                 mesaj="m", created_at=_bugun_tr(1),
                 iletim_sonrasi=_bugun_tr(8)))
    db.commit()
    t.urun_tara(p)

    t.cekici.sayfalar[s.url] = urun_sayfasi("39000")
    _tr_saatine_sabitle(monkeypatch, 3)
    t.urun_tara(p)

    assert all(h.iletim_sonrasi is None for h in _hedefler(db))
    diger = db.query(Alert).filter(Alert.watch_id == baska.id).one()
    assert diger.iletim_sonrasi == _bugun_tr(8)


# ---------- çoklu set üyeliği ----------


def test_ayni_urun_iki_sette_iki_ayri_uyari_uretir(db):
    """Bir ürün birden çok sette olabilir ve HER SET kendi bütçesini ayrı
    takip eder.

    Eskiden `Watch.set_id` tek sütundu: kullanıcı aynı ekran kartını hem
    "PC Toplama" hem "Kara Cuma" listesine koyamıyordu. İkisi de bütçe altına
    inerse İKİ uyarı gitmeli — farklı bütçelerin tutması ayrı bilgidir.
    """
    from keepmoney.models import WatchSet

    u = db.query(User).first()
    if u is None:
        u = User(email="a@x.com", password_hash="x")
        db.add(u)
        db.commit()

    s1 = WatchSet(user_id=u.id, ad="PC Toplama", hedef_butce=50000)
    s2 = WatchSet(user_id=u.id, ad="Kara Cuma", hedef_butce=60000)
    db.add_all([s1, s2])
    db.commit()

    p = Product(ad="Ekran Kartı", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url="https://m.com/gpu", host="m.com"))
    db.add(Watch(user_id=u.id, product_id=p.id, setler=[s1, s2]))
    db.commit()

    t = Tarayici(db, SahteCekici({"https://m.com/gpu": urun_sayfasi("45000")}),
                 HostThrottle(min_gap=0))
    t.urun_tara(p)

    uyarilar = db.query(Alert).filter(Alert.tur == "SET_HEDEF").all()
    basliklar = " | ".join(a.baslik for a in uyarilar)
    assert len(uyarilar) == 2, f"iki set için iki uyarı bekleniyordu: {basliklar}"
    assert "PC Toplama" in basliklar
    assert "Kara Cuma" in basliklar


def test_butcesi_asan_set_icin_uyari_gitmez(db):
    """Ürün iki sette ama biri bütçeyi aşıyorsa YALNIZCA diğeri uyarır."""
    from keepmoney.models import WatchSet

    u = db.query(User).first()
    if u is None:
        u = User(email="a@x.com", password_hash="x")
        db.add(u)
        db.commit()

    ucuz = WatchSet(user_id=u.id, ad="Bol bütçe", hedef_butce=50000)
    dar = WatchSet(user_id=u.id, ad="Dar bütçe", hedef_butce=10000)
    db.add_all([ucuz, dar])
    db.commit()

    p = Product(ad="Ekran Kartı", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url="https://m.com/gpu2", host="m.com"))
    db.add(Watch(user_id=u.id, product_id=p.id, setler=[ucuz, dar]))
    db.commit()

    t = Tarayici(db, SahteCekici({"https://m.com/gpu2": urun_sayfasi("45000")}),
                 HostThrottle(min_gap=0))
    t.urun_tara(p)

    uyarilar = db.query(Alert).filter(Alert.tur == "SET_HEDEF").all()
    assert len(uyarilar) == 1
    assert "Bol bütçe" in uyarilar[0].baslik


def test_setten_cikarilan_urun_digerinde_kalir(db):
    """Bir setten çıkarmak diğer üyelikleri etkilememeli."""
    from keepmoney.models import WatchSet
    from keepmoney.servisler import setler as set_svc

    u = db.query(User).first()
    if u is None:
        u = User(email="a@x.com", password_hash="x")
        db.add(u)
        db.commit()

    s1 = WatchSet(user_id=u.id, ad="Bir")
    s2 = WatchSet(user_id=u.id, ad="İki")
    db.add_all([s1, s2])
    db.commit()

    p = Product(ad="Ürün", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    w = Watch(user_id=u.id, product_id=p.id, setler=[s1, s2])
    db.add(w)
    db.commit()

    assert set_svc.uye_cikar(db, u, s1.id, w.id) is True
    db.refresh(w)
    assert [s.id for s in w.setler] == [s2.id]


# ── Sessiz bozulma: sayfa açılıyor ama fiyat okunamıyor ──────────
#
# ÜRÜNÜN EN OLASI ÜRETİM ARIZASI BUDUR: mağaza HTML'ini haber vermeden
# değiştirir, seçici tutmaz, fiyat çıkmaz. Sayfa 200 döner, "ölü" değildir,
# "stokta yok" değildir, bot koruması da yoktur.
#
# ÖLÇÜLDÜ (düzeltmeden önce): 5 tur üst üste böyle bir sayfa okundu ve
#   • `hata_serisi` 0'da kaldı (artıran tek yer "sayfa hiç inmedi" dalıydı),
#   • `durum` BEKLEMEDE'ye düştü — arayüzde "bekliyor" diye görünür,
#   • `_kaynak_bozuk_mu` hiç tetiklenmedi, KAYNAK_BOZUK uyarısı ÜRETİLMEDİ,
#   • `son_kontrol` her turda tazelendi.
# Yani kullanıcı haftalarca eski bir fiyata, "az önce kontrol edildi"
# etiketiyle bakmaya devam ediyordu. Bu üründe güven tam da o etikete
# dayanıyor.
#
# Kök sebep: `karar.dogrula` bu durumda "fiyat-yok" diyor ama worker onu
# "beklemede" ile aynı kefeye koyuyordu — oysa "beklemede" fiyatın OKUNDUĞU
# (ikinci teyit beklenen) hâldir ve sayaç orada artmamalıdır.

FIYATSIZ_SAYFA = ('<html><head><title>Ürün</title></head><body>'
                  '<h1>Ürün</h1><div id="app">Yükleniyor…</div>'
                  '<p>Stoklarımızda! Hemen sepete ekleyin.</p></body></html>')


def _fiyatsiz_kurulum(db):
    u = User(email="a@x.com", password_hash="x")
    p = Product(ad="Ürün", izleyen_sayisi=1)
    db.add_all([u, p])
    db.commit()
    url = "https://magaza.com/u"
    s = Source(product_id=p.id, url=url, host="magaza.com")
    db.add(s)
    db.add(Watch(user_id=u.id, product_id=p.id, hedef_fiyat=1.0))
    db.commit()
    cekici = SahteCekici({url: FIYATSIZ_SAYFA})
    return p, s, Tarayici(db, cekici, HostThrottle(min_gap=0))


def test_fiyat_okunamayinca_hata_serisi_artiyor(db):
    """Asıl regresyon. `BEKLEMEDE` bırakılırsa sayaç hiç artmaz ve kaynak
    sonsuza kadar "bekliyor" görünür."""
    p, s, t = _fiyatsiz_kurulum(db)

    t.urun_tara(p)
    assert s.durum == "HATA", "sayfa indi ama fiyat yok — bu bir okuma hatasıdır"
    assert s.hata_serisi == 1

    t.urun_tara(p)
    assert s.hata_serisi == 2


def test_ucuncu_basarisiz_okumada_kullanici_haber_aliyor(db):
    """Kabul ölçütü: sessiz kalmasın. `BOZUK_HATA_ESIGI` (3) turda
    KAYNAK_BOZUK uyarısı üretilmeli."""
    p, _, t = _fiyatsiz_kurulum(db)

    for _ in range(2):
        t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 0

    t.urun_tara(p)                       # 3. başarısız okuma → eşik
    uyarilar = db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").all()
    assert len(uyarilar) == 1
    assert "fiyat okunamıyor" in uyarilar[0].baslik


def test_bozuk_kaynak_uyarisi_her_turda_TEKRARLANMIYOR(db):
    """Bildirim yorgunluğu: aynı arıza için tek uyarı yeter. `bozuk_uyarildi`
    bayrağı bunu sağlıyor — beş tur daha koşuyoruz."""
    p, _, t = _fiyatsiz_kurulum(db)
    for _ in range(8):
        t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 1


def test_kaynak_bozuk_uyarisi_sessiz_saatte_ertelenir(db, monkeypatch):
    """K69: KAYNAK_BOZUK acil değil — sessiz saatte yazılır, Telegram
    iletimi sessiz saatin bitişine ertelenir. Eskiden `iletim_sonrasi`
    boş kalıyordu ve uyarı gece hemen gidiyordu."""
    an = _tr_saatine_sabitle(monkeypatch, 3, 30)
    p, _, t = _fiyatsiz_kurulum(db)
    for _ in range(3):
        t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)       # aynı gün TR 08:00
    assert uyari.created_at == an


def test_kaynak_bozuk_uyarisi_gunduz_hemen_iletilir(db):
    p, _, t = _fiyatsiz_kurulum(db)
    for _ in range(3):
        t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").one()
    assert uyari.iletim_sonrasi is None


def test_fiyat_okunamayinca_ESKI_FIYAT_ve_gecmis_korunuyor(db):
    """Okunamayan tarama geçmişi BOZMAMALI: ne satır yazılmalı ne de
    ekrandaki fiyat sıfırlanmalı."""
    p, _, t = _fiyatsiz_kurulum(db)
    p.guncel_fiyat = 45999.90
    db.commit()

    for _ in range(4):
        t.urun_tara(p)

    assert p.guncel_fiyat == 45999.90
    assert db.query(PriceReading).count() == 0


def test_kaynak_duzelince_sayac_sifirlaniyor(db):
    """Geçici arıza kalıcı sayılmamalı: fiyat yeniden okunduğunda sayaç
    sıfırlanır ve bir dahaki bozulmada kullanıcı YENİDEN uyarılabilir."""
    p, s, t = _fiyatsiz_kurulum(db)
    for _ in range(3):
        t.urun_tara(p)
    assert s.hata_serisi >= 3
    assert s.bozuk_uyarildi is True

    t.cekici.sayfalar["https://magaza.com/u"] = urun_sayfasi("42000")
    t.urun_tara(p)

    assert s.durum == "OK"
    assert s.hata_serisi == 0
    assert s.bozuk_uyarildi is False
    assert p.guncel_fiyat == 42000.0


def test_beklemede_hali_sayaci_ARTIRMIYOR(db):
    """Ayrımın diğer yarısı. "beklemede" fiyatın OKUNDUĞU ama ikinci teyidin
    beklendiği hâldir; orada sayaç artsaydı sağlam bir kaynak üç turda
    "bozuk" ilan edilirdi. `%60 düşüş` şüpheli sayılıp teyit bekletir."""
    u = User(email="b@x.com", password_hash="x")
    p = Product(ad="Ürün", izleyen_sayisi=1, guncel_fiyat=50000.0)
    db.add_all([u, p])
    db.commit()
    url = "https://magaza.com/v"
    s = Source(product_id=p.id, url=url, host="magaza.com", son_fiyat=50000.0,
               durum="OK")
    db.add(s)
    db.add(Watch(user_id=u.id, product_id=p.id, hedef_fiyat=1.0))
    db.commit()

    t = Tarayici(db, SahteCekici({url: urun_sayfasi("20000")}),
                 HostThrottle(min_gap=0))
    t.urun_tara(p)

    assert s.durum == "BEKLEMEDE", "şüpheli fiyat teyit bekliyor"
    assert s.hata_serisi == 0, "teyit bekleyen okuma HATA sayılmamalı"


def test_bozuk_sebebi_erisim_ile_ayristirma_hatasini_AYIRIYOR(db):
    """Kullanıcıya doğru yeri göstermek: "sayfaya erişilemiyor" mesajı,
    sayfa açılıyorken yanlış yönlendirir."""
    p, _, t = _fiyatsiz_kurulum(db)
    for _ in range(3):
        t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").one()
    assert "fiyat bulunamıyor" in uyari.mesaj
    assert "sayfaya erişilemiyor" not in uyari.mesaj


# ── Üretim oturumu: autoflush=False ──────────────────────────────
#
# `db.SessionLocal` `autoflush=False` ile kuruluyor; bu dosyanın `db`
# fikstürü ise varsayılan (autoflush=True) oturum açıyor. Aşağıdaki hataların
# bir kısmı YALNIZCA üretim ayarında görünüyordu: bekleyen (henüz flush
# edilmemiş) satır sorguya görünmüyor. Bu testler üretimdeki oturumu kurar.

@pytest.fixture
def db_uretim(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def test_tur_flush_hatasinda_kalan_urunlerle_devam_eder(db_uretim):
    """Bir üründe flush patlayınca (IntegrityError) `except` bloğu geri
    almadan ÖNCE ORM nesnesine dokunuyordu → `PendingRollbackError` turdan
    dışarı sızıyor, kalan ürünler taranmıyordu. Ayrıca geri alma
    `sonraki_kontrol`'ü de geri sardığından hatalı ürün her tur yeniden ilk
    sıraya geliyordu."""
    from keepmoney.models import DomainHealth
    from keepmoney.worker import ARALIK_MIN_DK as MIN_DK

    db = db_uretim
    db.add(DomainHealth(domain="patlak.com", basarili=0, basarisiz=0))
    patlak = Product(ad="Patlak", izleyen_sayisi=9)       # önce taranır
    saglam = Product(ad="Sağlam", izleyen_sayisi=1)
    db.add_all([patlak, saglam])
    db.commit()
    db.add_all([
        Source(product_id=patlak.id, url="https://patlak.com/u", host="patlak.com"),
        Source(product_id=saglam.id, url="https://magaza.com/s", host="magaza.com"),
    ])
    db.commit()
    _aktif_izle(db, patlak, saglam)
    patlak_id, saglam_id = patlak.id, saglam.id

    t = Tarayici(db, SahteCekici({"https://patlak.com/u": urun_sayfasi("100"),
                                  "https://magaza.com/s": urun_sayfasi("200")}),
                 HostThrottle(min_gap=0))
    gercek_oku = t.kaynak_oku

    def patlatan_oku(kaynak):
        if kaynak.host == "patlak.com":
            # Var olan domain için İKİNCİ satır → flush'ta UNIQUE ihlali
            db.add(DomainHealth(domain="patlak.com", basarili=0, basarisiz=0))
        return gercek_oku(kaynak)

    t.kaynak_oku = patlatan_oku

    once = utc_simdi()
    sonuc = t.tur_calistir()

    assert any(h.startswith("Patlak: IntegrityError") for h in sonuc.hatalar), \
        sonuc.hatalar
    assert db.get(Product, saglam_id).guncel_fiyat == 200.0   # tur devam etti

    p = db.get(Product, patlak_id)
    assert p.sonraki_kontrol is not None
    fark = (p.sonraki_kontrol - once).total_seconds()
    assert abs(fark - MIN_DK * 60) < 60
    assert patlak_id not in [u.id for u in t.taranacak_urunler()]


def test_ayni_yeni_hosttan_iki_kaynak_domain_sagligini_tek_satira_yazar(db_uretim):
    """autoflush=False'ta ikinci kaynak bekleyen `DomainHealth` satırını
    göremiyor, ikinci satır ekleniyor ve flush `UNIQUE constraint failed:
    domain_health.domain` ile patlıyordu."""
    from keepmoney.models import DomainHealth

    db = db_uretim
    p = Product(ad="İki kaynaklı", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add_all([
        Source(product_id=p.id, url="https://yeni.com/a", host="yeni.com"),
        Source(product_id=p.id, url="https://yeni.com/b", host="yeni.com"),
    ])
    db.commit()

    t = Tarayici(db, SahteCekici({"https://yeni.com/a": urun_sayfasi("100"),
                                  "https://yeni.com/b": urun_sayfasi("110")}),
                 HostThrottle(min_gap=0))
    t.urun_tara(p)

    d = db.query(DomainHealth).filter(DomainHealth.domain == "yeni.com").one()
    assert d.basarili == 2


def test_dip_uyarisi_ayni_fiyatta_her_turda_tekrarlanmaz(db_uretim):
    """`dip_kirildi` gün boyunca True kalıyor ve DIP dalının bekleme süresi
    yoktu: fiyat değişmeden 3 tur → 3 DIP uyarısı. Son 24 saatte DIP gittiyse
    yenisi üretilmemeli."""
    db = db_uretim
    _, p, s, _, t = kur(db, fiyat="900.00")             # hedef/yüzde yok
    _sabit_medyan_gecmisi(db, p, s)                     # 6 gün 1000 + bugün

    for _ in range(3):
        t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == "DIP").count() == 1


def test_dip_uyarisi_24_saat_sonra_yeniden_uretilebilir(db_uretim):
    """Fren kalıcı değil: önceki DIP 24 saatten eskiyse yeni DIP çıkabilir."""
    db = db_uretim
    _, p, s, _, t = kur(db, fiyat="900.00")
    _sabit_medyan_gecmisi(db, p, s)
    t.urun_tara(p)
    eski = db.query(Alert).filter(Alert.tur == "DIP").one()
    eski.created_at = utc_simdi() - timedelta(hours=25)
    db.commit()

    t.urun_tara(p)
    assert db.query(Alert).filter(Alert.tur == "DIP").count() == 2


def _stokta_yok_set_kur(db):
    """Yeniden üretim senaryosu: tek kaynak STOKTA_YOK, bayat guncel_fiyat
    900, hedef 1000, son bildirim 8 gün önce, set bütçesi 950."""
    u = User(email="sy@x.com", password_hash="x")
    p = Product(ad="Tükenen", izleyen_sayisi=1, guncel_fiyat=900.0)
    db.add_all([u, p])
    db.commit()
    url = "https://magaza.com/tukenen"
    db.add(Source(product_id=p.id, url=url, host="magaza.com", durum="OK",
                  son_fiyat=900.0))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=1000,
              son_bildirim_ts=utc_simdi() - timedelta(days=8),
              son_bildirim_fiyat=950.0)
    db.add(w)
    db.commit()
    s = WatchSet(user_id=u.id, ad="Tek parça", hedef_butce=950)
    db.add(s)
    db.commit()
    s.watches.append(w)
    db.commit()
    t = Tarayici(db, SahteCekici({url: STOK_YOK_SAYFASI}), HostThrottle(min_gap=0))
    return u, p, w, s, t


def test_okunamayan_urune_bayat_fiyatla_hedef_ve_set_uyarisi_gitmez(db_uretim):
    db = db_uretim
    _, p, _, _, t = _stokta_yok_set_kur(db)
    t.urun_tara(p)

    assert p.sources[0].durum == "STOKTA_YOK"           # önkoşul
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 0
    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 0


def test_satin_alinamayan_uyeli_set_ozette_hedefte_degil(db_uretim):
    """Worker uyarısıyla AYNI kural (`setler.uye_fiyati`): stokta olmayan
    üye "eksik üye" sayılır."""
    from keepmoney.servisler import setler as set_svc

    db = db_uretim
    _, p, _, s, t = _stokta_yok_set_kur(db)
    t.urun_tara(p)

    oz = set_svc.ozet(db, s)
    assert oz["hedefte"] is False
    assert oz["eksik_uye"] == 1


def test_kilitli_uye_stokta_olmasa_da_toplama_katilir(db_uretim):
    """Kilitli üye ("bunu aldım/ayırdım") mağazanın durumundan bağımsız:
    kaynağı stokta olmasa da `kilitli_fiyat` toplama girer."""
    from keepmoney.servisler import setler as set_svc

    db = db_uretim
    _, p, w, s, t = _stokta_yok_set_kur(db)
    w.kilitli = True
    w.kilitli_fiyat = 800.0
    db.commit()
    t.urun_tara(p)

    oz = set_svc.ozet(db, s)
    assert oz["eksik_uye"] == 0
    assert oz["toplam"] == 800.0
    assert oz["hedefte"] is True


def test_uyeleri_ekle_tekrar_eden_kimligi_zaten_uye_sayar(db_uretim):
    """`[5, 5]` gelince aynı üye iki kez ekleniyor, commit `UNIQUE
    (watch_id, set_id)` ile patlıyordu (API'de 500)."""
    from keepmoney.servisler import setler as set_svc

    db = db_uretim
    u, _, _, w, _ = kur(db)
    s = WatchSet(user_id=u.id, ad="Set")
    db.add(s)
    db.commit()

    sonuc = set_svc.uyeleri_ekle(db, u, s.id, [w.id, w.id])

    assert sonuc["eklendi"] == [w.id]
    assert sonuc["atlandi"] == [{"id": w.id, "sebep": "zaten_uye"}]
    db.refresh(s)
    assert [x.id for x in s.watches] == [w.id]


# ═══════════════ Denetim 4. tur: tarama motoru düzeltmeleri ═══════════════

# ---------- seçim sırası: önce hiç taranmamış, sonra en çok geciken ----------

def test_hic_taranmamis_urun_cok_izlenen_vadesi_gelmisten_once_gelir(db):
    """Docstring "hiç taranmamışlar önce" diyordu ama sıra yalnızca
    `izleyen_sayisi`'ydi: yeni eklenen ürün, çok izlenen vadesi gelmiş
    ürünler kotayı doldurdukça bekliyordu."""
    urunler = [
        Product(ad="Çok izlenen", izleyen_sayisi=50,
                sonraki_kontrol=utc_simdi() - timedelta(minutes=5)),
        Product(ad="Yeni", izleyen_sayisi=1),
    ]
    db.add_all(urunler)
    db.commit()
    _aktif_izle(db, *urunler)
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))
    assert [u.ad for u in t.taranacak_urunler(limit=1)] == ["Yeni"]


def test_en_cok_geciken_urun_once_taranir(db):
    """Az izlenen ürün, çok izlenenler her tur vadesi gelerek kotayı
    doldurdukça süresiz aç kalıyordu. Gecikme önce gelir."""
    simdi = utc_simdi()
    urunler = [
        Product(ad="Çok izlenen", izleyen_sayisi=50,
                sonraki_kontrol=simdi - timedelta(minutes=1)),
        Product(ad="Az izlenen", izleyen_sayisi=1,
                sonraki_kontrol=simdi - timedelta(days=3)),
    ]
    db.add_all(urunler)
    db.commit()
    _aktif_izle(db, *urunler)
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))
    assert [u.ad for u in t.taranacak_urunler()] == ["Az izlenen", "Çok izlenen"]


def test_esit_gecikmede_cok_izlenen_once_null_sayac_sifir_sayilir(db):
    """NULL `izleyen_sayisi` Postgres'te DESC sıralamada BAŞA, SQLite'ta
    SONA düşüyordu: iki motorda farklı sıra. NULL = 0 sayılır."""
    vade = utc_simdi() - timedelta(hours=1)
    urunler = [
        Product(ad="Sayaç NULL", izleyen_sayisi=None, sonraki_kontrol=vade),
        Product(ad="Sayaç 0", izleyen_sayisi=0, sonraki_kontrol=vade),
        Product(ad="Sayaç 3", izleyen_sayisi=3, sonraki_kontrol=vade),
    ]
    db.add_all(urunler)
    db.commit()
    # Sayaç bilerek sapık bırakılır (NULL/0 ama gerçekte izleniyor): seçim
    # `watches` tablosuna bakar, sıralama sayacın NULL'unu 0 sayar.
    _aktif_izle(db, *urunler)
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))
    assert [u.ad for u in t.taranacak_urunler()] == ["Sayaç 3", "Sayaç NULL", "Sayaç 0"]


# ---------- kalıcı engel / çöken okuma da "bozuk" sayılır ----------

class _YasakKapi:
    def izin_var_mi(self, url):
        return False


def test_robots_reddi_ust_uste_kaynak_bozuk_uyarisi_uretir(db):
    """robots reddi `hata_serisi`'ni artırmıyordu: tek kaynağı yasaklı
    üründe KAYNAK_BOZUK hiç gitmiyor, bayat fiyat sonsuza kadar duruyordu."""
    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    _, p, s, _, t = kur(db)
    t.robots = _YasakKapi()
    for _ in range(BOZUK_HATA_ESIGI):
        t.urun_tara(p)

    assert s.hata_serisi == BOZUK_HATA_ESIGI
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 1


def test_bot_korumasi_ust_uste_kaynak_bozuk_uyarisi_uretir(db):
    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    _, p, s, _, t = kur(db)
    t.cekici.sayfalar[s.url] = "__403__"
    for _ in range(BOZUK_HATA_ESIGI):
        # Ceza süresi atlanır: her tur kaynak GERÇEKTEN denensin.
        t.throttle = HostThrottle(min_gap=0)
        t.urun_tara(p)

    assert s.durum == "ENGELLI"
    assert s.hata_serisi == BOZUK_HATA_ESIGI
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 1


def test_kaynak_okurken_istisna_hata_serisini_artirir(db):
    """`kaynak_oku` içinde patlayan kaynak (çekici/ayrıştırıcı hatası) sayaca
    hiç girmiyordu — her tur çöken kaynak hiç "bozuk" sayılmıyordu."""
    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    _, p, s, _, t = kur(db)

    def patlayan(url, kural=None):
        raise RuntimeError("ayrıştırıcı çöktü")

    t.cekici.cek = patlayan
    for _ in range(BOZUK_HATA_ESIGI):
        t.urun_tara(p)

    assert s.hata_serisi == BOZUK_HATA_ESIGI
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 1


def test_ertelenen_kaynak_basarisizlik_sayilmaz(db):
    """Throttle yüzünden HİÇ DENENMEYEN kaynak arızalı değildir."""
    from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
    _, p, s, _, t = kur(db)
    t.throttle.cezalandir("magaza.com")
    for _ in range(BOZUK_HATA_ESIGI + 1):
        t.urun_tara(p)

    assert t.cekici.cagrilar == []
    assert (s.hata_serisi or 0) == 0
    assert db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").count() == 0


def test_engelden_sonra_basarili_okuma_sayaci_sifirlar(db):
    _, p, s, _, t = kur(db)
    t.cekici.sayfalar[s.url] = "__403__"
    for _ in range(2):
        t.throttle = HostThrottle(min_gap=0)
        t.urun_tara(p)
    assert s.hata_serisi == 2

    t.throttle = HostThrottle(min_gap=0)
    t.cekici.sayfalar[s.url] = urun_sayfasi("50000")
    t.urun_tara(p)
    assert s.durum == "OK"
    assert s.hata_serisi == 0


# ---------- en ucuz: bu tur okunamayan ama taze kaynak da aday ----------

def _iki_magazali_kur(db, onceki_okuma):
    """A (100) ucuz, B (120) pahalı; ikisi de daha önce OK okunmuş, ürünün
    güncel fiyatı A'dan gelen 100."""
    u = User(email="iki@x.com", password_hash="x")
    p = Product(ad="İki mağaza", izleyen_sayisi=1, guncel_fiyat=100.0,
                guncel_satici="A Mağaza")
    db.add_all([u, p])
    db.commit()
    a = Source(product_id=p.id, url="https://a.com/u", host="a.com", durum="OK",
               son_fiyat=100.0, son_kontrol=onceki_okuma)
    b = Source(product_id=p.id, url="https://b.com/u", host="b.com", durum="OK",
               son_fiyat=120.0, son_kontrol=onceki_okuma)
    db.add_all([a, b])
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()
    p.guncel_kaynak_id = a.id
    db.commit()
    t = Tarayici(db, SahteCekici({"https://a.com/u": urun_sayfasi("100"),
                                  "https://b.com/u": urun_sayfasi("120")}),
                 HostThrottle(min_gap=0))
    return p, a, b, t


def test_ertelenen_ucuz_kaynak_en_ucuz_adayi_olarak_kalir(db):
    """A bu tur ertelendi, B okundu: `guncel_fiyat` 120'ye "yükseliyor",
    sonraki tur 100'e "düşüyordu" — sahte bir düşüş (DIP/SAHTE_INDIRIM/
    YUZDE) kaynağı."""
    p, a, _, t = _iki_magazali_kur(db, utc_simdi() - timedelta(hours=1))
    t.throttle.cezalandir("a.com")                 # A bu tur ertelenir

    t.urun_tara(p)

    assert t.cekici.cagrilar == ["https://b.com/u"]
    assert p.guncel_fiyat == 100.0
    assert p.guncel_kaynak_id == a.id
    assert p.guncel_satici == "A Mağaza"


def test_kazanan_onceki_okumaysa_fiyat_uyarisi_ve_baglam_yazilmaz(db):
    """İnceleme bulgusu: A (50.000) ertelendi, yalnızca B (60.000) okundu.
    Kazanan A'nın ESKİ fiyatı — bu tur okunmadı. "50.000 TL (hedef 52.000)"
    HEDEF uyarısı gidiyordu; "fiyat bu tur okunmadıysa fiyat uyarısı yok"
    kuralı delinmişti. Fiyat yerinde kalmalı ama uyarı ve "az önce
    doğrulandı" anlamlı bağlam sütunları yazılmamalı."""
    p, a, _, t = _iki_magazali_kur(db, utc_simdi() - timedelta(hours=1))
    a.son_fiyat = 50000.0
    b = db.query(Source).filter(Source.host == "b.com").one()
    b.son_fiyat = 60000.0
    p.guncel_fiyat = 50000.0
    eski_baglam_ts = utc_simdi() - timedelta(hours=2)
    p.baglam_ts = eski_baglam_ts
    w = db.query(Watch).filter(Watch.product_id == p.id).one()
    w.hedef_fiyat = 52000
    db.commit()
    t.cekici.sayfalar["https://a.com/u"] = urun_sayfasi("50000")
    t.cekici.sayfalar["https://b.com/u"] = urun_sayfasi("60000")
    t.throttle.cezalandir("a.com")

    t.urun_tara(p)

    assert t.cekici.cagrilar == ["https://b.com/u"]
    assert p.guncel_fiyat == 50000.0
    assert p.guncel_kaynak_id == a.id
    assert p.baglam_ts == eski_baglam_ts
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 0
    assert w.son_bildirim_ts is None


def test_okunan_kaynak_kazanirsa_hedef_uyarisi_uretilir(db):
    """Kazanan BU TUR okunan kaynaksa davranış aynı: uyarı ve bağlam."""
    p, _, b, t = _iki_magazali_kur(db, utc_simdi() - timedelta(days=3))
    w = db.query(Watch).filter(Watch.product_id == p.id).one()
    w.hedef_fiyat = 130
    db.commit()
    t.throttle.cezalandir("a.com")

    t.urun_tara(p)

    assert p.guncel_kaynak_id == b.id
    assert p.baglam_ts is not None
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 1


def test_onceki_okumasi_kazanan_toplayicida_gercek_satici_adi_kalir(db):
    """Toplayıcıda kuralın `satici`'si "Cimri"; gerçek mağaza adı kaynağın
    kendi `satici`'sinde. Önceki okuma kazanınca "Cimri" yazılıyordu."""
    p, a, _, t = _iki_magazali_kur(db, utc_simdi() - timedelta(hours=1))
    a.url = "https://www.cimri.com/u"
    a.host = "www.cimri.com"
    a.satici = "Gerçek Mağaza"
    a.satici_sayisi = 4
    p.guncel_kaynak_id = None
    p.guncel_satici = None
    db.commit()
    t.throttle.cezalandir("www.cimri.com")

    t.urun_tara(p)

    assert p.guncel_kaynak_id == a.id
    assert p.guncel_satici == "Gerçek Mağaza"


def test_bayat_onceki_okuma_en_ucuz_adayi_sayilmaz(db):
    """Tazelik eşiğinden eski okuma "şu anki fiyat" sayılamaz."""
    p, _, b, t = _iki_magazali_kur(db, utc_simdi() - timedelta(days=3))
    t.throttle.cezalandir("a.com")

    t.urun_tara(p)

    assert p.guncel_fiyat == 120.0
    assert p.guncel_kaynak_id == b.id


def test_bu_tur_engellenen_kaynagin_onceki_fiyati_aday_sayilmaz(db):
    """Durumu OK olmayan (bu tur engellenen) kaynağın eski fiyatı aday değil."""
    p, _, b, t = _iki_magazali_kur(db, utc_simdi() - timedelta(hours=1))
    t.cekici.sayfalar["https://a.com/u"] = "__403__"

    t.urun_tara(p)

    assert p.guncel_fiyat == 120.0
    assert p.guncel_kaynak_id == b.id


@pytest.mark.parametrize("ariza", ["engelli", "ertelendi"])
def test_hicbir_kaynak_okunamazsa_son_kontrol_yazilmaz_ve_kisa_aralik(db, ariza):
    """Okunamayan turda `son_kontrol` "şimdi" yazılıyordu (arayüzde "az önce
    kontrol edildi") ve bayat fiyatla normal (3 saatlik) aralık seçiliyordu."""
    _, p, s, _, t = kur(db, hedef=1000)            # hedef fiyattan çok uzak
    once = utc_simdi() - timedelta(hours=5)
    p.son_kontrol = once
    p.guncel_fiyat = 50000.0
    db.commit()
    if ariza == "engelli":
        t.cekici.sayfalar[s.url] = "__403__"
    else:
        t.throttle.cezalandir("magaza.com")

    t.urun_tara(p)

    assert p.son_kontrol == once
    assert p.kontrol_araligi_dk == ARALIK_MIN_DK
    assert p.sonraki_kontrol <= utc_simdi() + timedelta(minutes=ARALIK_MIN_DK)


def test_okunan_turda_son_kontrol_yazilir(db):
    _, p, _, _, t = kur(db)
    once = utc_simdi() - timedelta(hours=5)
    p.son_kontrol = once
    db.commit()
    t.urun_tara(p)
    assert p.son_kontrol > once


# ---------- geçmiş sorgusu: pencereyle sınırlı, sonuç aynı ----------

def _uzun_gecmis_kur(db, gunler, gunluk_okuma=3, tohum=7):
    """`gunler`: {kaç_gün_önce: taban_fiyat}. Her güne `gunluk_okuma` kadar
    (farklı saatlerde, tabana yakın) okuma yazar."""
    import random
    r = random.Random(tohum)
    p = Product(ad="Uzun geçmiş", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    s = Source(product_id=p.id, url="https://m.com/uzun", host="m.com")
    db.add(s)
    db.commit()
    simdi = utc_simdi()
    for gun, taban in gunler.items():
        for n in range(gunluk_okuma):
            db.add(PriceReading(
                source_id=s.id, product_id=p.id,
                fiyat=round(taban * r.uniform(1.0, 1.05), 2),
                ts=simdi - timedelta(days=gun, hours=n * 5, minutes=r.randint(0, 50))))
    db.commit()
    return p


def _tam_gecmis(db, product_id):
    from keepmoney import analiz
    satirlar = (db.query(PriceReading.ts, PriceReading.fiyat)
                .filter(PriceReading.product_id == product_id)
                .order_by(PriceReading.ts).all())
    return [analiz.Okuma(ts=ts, fiyat=f) for ts, f in satirlar if f]


def _analiz_ciktilari(gecmis, guncel):
    from keepmoney import analiz
    return (analiz.fiyat_baglami(gecmis, guncel),
            len(analiz.gunluk_minimumlar(gecmis)),
            analiz.dip_kirildi_mi(gecmis, guncel),
            analiz.en_dusuk_sure(gecmis, guncel))


def test_gecmis_sorgusu_pencere_disini_ham_satir_olarak_cekmez(db):
    """Her taramada TÜM geçmiş belleğe çekiliyordu. Pencere dışı (91+ gün)
    geçmiş gün başına tek satıra iner."""
    gunler = dict.fromkeys(range(1, 31), 1000)          # pencere içi: 30 gün
    gunler.update(dict.fromkeys(range(120, 420), 900))  # pencere dışı: 300 gün
    p = _uzun_gecmis_kur(db, gunler, gunluk_okuma=4)
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))

    gecmis = t._okuma_gecmisi(p.id)

    assert len(gecmis) <= 30 * 4 + 300 + 2, len(gecmis)
    assert len(gecmis) < len(_tam_gecmis(db, p.id))


@pytest.mark.parametrize("senaryo",
                         ["eski_dip", "uzun_rekor", "seyrek_pencere", "yalniz_pencere"])
def test_sinirli_gecmis_analiz_sonuclarini_degistirmez(db, senaryo):
    """Bağlam (dip90, medyan, yüzdelik, tüm zamanların dibi ve tarihi,
    trend, "son N günün en düşüğü"), gün sayısı ve dip kırılması — hepsi
    tam geçmişle BİREBİR aynı çıkmalı."""
    if senaryo == "eski_dip":                 # tüm zamanların dibi 300 gün önce
        gunler = {g: 1000 + g for g in range(1, 60)}
        gunler.update(dict.fromkeys(range(250, 320), 700))
        guncel = 1010.0
    elif senaryo == "uzun_rekor":             # pencerenin tamamından ucuz → geriye yürür
        gunler = dict.fromkeys(range(1, 91), 1000)
        gunler.update(dict.fromkeys(range(95, 200), 1100))
        gunler.update(dict.fromkeys(range(200, 260), 800))
        guncel = 950.0
    elif senaryo == "seyrek_pencere":         # pencerede 5 gün: trend eski günlere uzanır
        gunler = {g: 1000 + 10 * g for g in (1, 5, 20, 40, 80)}
        gunler.update({g: 1500 - g for g in range(100, 140, 3)})
        guncel = 990.0
    else:
        gunler = {g: 1000 - g for g in range(1, 40)}
        guncel = 960.0
    p = _uzun_gecmis_kur(db, gunler)
    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))

    beklenen = _analiz_ciktilari(_tam_gecmis(db, p.id), guncel)
    gercek = _analiz_ciktilari(t._okuma_gecmisi(p.id), guncel)

    assert gercek == beklenen
    assert beklenen[0] is not None


# ---------- en düşük hedef: ürün başına tek sorgu, pasif izleme yok ----------

def test_en_dusuk_hedef_pasif_izlemeyi_saymaz(db):
    """Duraklatılmış izlemenin hedefi koruma eşiğini belirlememeli."""
    _, p, _, _, t = kur(db, hedef=1000)
    ikinci = User(email="pasif@x.com", password_hash="x")
    db.add(ikinci)
    db.commit()
    db.add(Watch(user_id=ikinci.id, product_id=p.id, hedef_fiyat=100, aktif=False))
    db.commit()

    assert t._en_dusuk_hedef(p.id) == 1000


def test_en_dusuk_hedef_kaynak_basina_sorgulanmaz(db):
    """Her KAYNAK için ayrı `watches` sorgusu atılıyordu."""
    from sqlalchemy import event

    u = User(email="a@x.com", password_hash="x")
    p = Product(ad="Üç kaynaklı", izleyen_sayisi=1)
    db.add_all([u, p])
    db.commit()
    sayfalar = {}
    for n in range(3):
        url = f"https://m{n}.com/u"
        db.add(Source(product_id=p.id, url=url, host=f"m{n}.com"))
        sayfalar[url] = urun_sayfasi("1000")
    db.add(Watch(user_id=u.id, product_id=p.id, hedef_fiyat=900))
    db.commit()
    t = Tarayici(db, SahteCekici(sayfalar), HostThrottle(min_gap=0))

    okurken = []
    bayrak = {"ic": False}
    gercek_oku = t.kaynak_oku

    def izlenen_oku(kaynak):
        bayrak["ic"] = True
        try:
            return gercek_oku(kaynak)
        finally:
            bayrak["ic"] = False

    def yakala(conn, cursor, ifade, params, *a, **kw):
        if bayrak["ic"] and "watches" in ifade:
            okurken.append(ifade)

    t.kaynak_oku = izlenen_oku
    motor = db.get_bind()
    event.listen(motor, "before_cursor_execute", yakala)
    try:
        t.urun_tara(p)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)

    assert okurken == [], f"{len(okurken)} izleme sorgusu kaynak okurken atıldı"
    assert p.guncel_fiyat == 1000


# ---------- bayat ürün metriği: yalnızca başarılı okuma tazeler ----------

def test_bayat_urun_metrigi_basarisiz_okumayi_tazelik_saymaz(db):
    """`son_kontrol` okuma başarısız olsa da yenilendiği için metrik sessiz
    bozulmayı hiç göstermiyordu."""
    from keepmoney import zamanlayici as zm
    from keepmoney.olcumler import bayat_urun

    simdi = utc_simdi()
    sessiz = Product(ad="Sessizce bozulan", son_kontrol=simdi)
    taze = Product(ad="Taze", son_kontrol=simdi)
    tukenen = Product(ad="Stokta yok", son_kontrol=simdi)
    hic = Product(ad="Hiç okunmamış")
    db.add_all([sessiz, taze, tukenen, hic])
    db.commit()
    # Sayaç yalnızca TARANAN (aktif izlemesi olan) ürünü sayar (B1); tanımın
    # kendisi `test_api.py::test_bayat_urun_yalnizca_aktif_izlemeli_urunu_sayar`.
    _aktif_izle(db, sessiz, taze, tukenen, hic)
    kaynaklar = {}
    for urun in (sessiz, taze, tukenen):
        k = Source(product_id=urun.id, url=f"https://m.com/{urun.id}", host="m.com")
        db.add(k)
        db.commit()
        kaynaklar[urun.id] = k
    db.add_all([
        PriceReading(source_id=kaynaklar[sessiz.id].id, product_id=sessiz.id,
                     fiyat=100.0, ts=simdi - timedelta(days=3)),
        PriceReading(source_id=kaynaklar[taze.id].id, product_id=taze.id,
                     fiyat=100.0, ts=simdi - timedelta(hours=1)),
        # Stokta yok da BAŞARILI bir okumadır (sayfa sağlam okundu).
        PriceReading(source_id=kaynaklar[tukenen.id].id, product_id=tukenen.id,
                     fiyat=None, stokta_var=False, ts=simdi - timedelta(hours=1)),
    ])
    db.commit()

    zm.Zamanlayici._olcumleri_guncelle(None, db)

    assert bayat_urun._value.get() == 2           # sessizce bozulan + hiç okunmamış


# ---------- nazik kapanma: tur, ürün aralarında durur ----------

def test_durdurma_olayi_set_edilince_tur_kalan_urunleri_taramaz(db):
    import threading

    olay = threading.Event()
    birinci = Product(ad="Bir", izleyen_sayisi=2)
    ikinci = Product(ad="İki", izleyen_sayisi=1)
    db.add_all([birinci, ikinci])
    db.commit()
    db.add_all([Source(product_id=birinci.id, url="https://m.com/1", host="m.com"),
                Source(product_id=ikinci.id, url="https://m.com/2", host="m.com")])
    db.commit()
    _aktif_izle(db, birinci, ikinci)

    class DurduranCekici(SahteCekici):
        def cek(self, url, kural=None):
            olay.set()                          # ilk ürün taranırken SIGTERM
            return super().cek(url, kural)

    cekici = DurduranCekici({"https://m.com/1": urun_sayfasi("100"),
                             "https://m.com/2": urun_sayfasi("200")})
    t = Tarayici(db, cekici, HostThrottle(min_gap=0), durdurma=olay)
    sonuc = t.tur_calistir()

    assert sonuc.taranan_urun == 1
    assert cekici.cagrilar == ["https://m.com/1"]
    assert ikinci.sonraki_kontrol is None       # sırası korunur, sonra taranır


def test_durdurma_olayi_verilmezse_eski_cagri_calisir(db):
    _, _p, _, _, t = kur(db)
    assert t.tur_calistir().taranan_urun == 1


def test_zamanlayici_kapanista_tarama_turunu_durdurur(motor, monkeypatch):
    """SIGTERM yalnızca bir sonraki uykuyu kesiyordu; thread'de koşan tur
    durdurma isteğine hiç bakmıyordu."""
    import asyncio

    from keepmoney import zamanlayici as zm
    from keepmoney.worker import TaramaSonucu

    yakalanan = {}

    class SahteTarayici:
        def __init__(self, db, cekici, throttle=None, robots=None, durdurma=None):
            yakalanan["durdurma"] = durdurma

        def tur_calistir(self, limit=100):
            return TaramaSonucu()

    async def _iletme(self, db):
        return None

    monkeypatch.setattr(zm, "Tarayici", SahteTarayici)
    monkeypatch.setattr(zm, "SessionLocal", sessionmaker(bind=motor, autoflush=False))
    monkeypatch.setattr(zm.Zamanlayici, "_uyarilari_ilet", _iletme)

    z = zm.Zamanlayici()
    asyncio.run(z.tur())
    olay = yakalanan["durdurma"]
    assert olay is not None
    assert not olay.is_set()

    z.durdur()
    assert olay.is_set()


# ---------- set bildirimi: satırlar toplamı tutar ----------

def test_set_bildirimi_kilitli_uyede_toplama_giren_fiyati_gosterir(db):
    """Kilitli üye için satırda güncel fiyat, toplamda kilitli fiyat
    kullanılıyordu: satırların toplamı yazan toplamı tutmuyordu."""
    from keepmoney.fiyat import kisa_tl

    u = User(email="set@x.com", password_hash="x")
    db.add(u)
    db.commit()
    s = WatchSet(user_id=u.id, ad="Kurulum", hedef_butce=1000)
    db.add(s)
    db.commit()
    taranan = Product(ad="Fare", izleyen_sayisi=1)
    kilitli = Product(ad="Klavye", izleyen_sayisi=1, guncel_fiyat=900.0)
    db.add_all([taranan, kilitli])
    db.commit()
    db.add(Source(product_id=taranan.id, url="https://m.com/fare", host="m.com"))
    w1 = Watch(user_id=u.id, product_id=taranan.id)
    w2 = Watch(user_id=u.id, product_id=kilitli.id, kilitli=True, kilitli_fiyat=800.0)
    db.add_all([w1, w2])
    db.commit()
    s.watches.extend([w1, w2])
    db.commit()

    t = Tarayici(db, SahteCekici({"https://m.com/fare": urun_sayfasi("100")}),
                 HostThrottle(min_gap=0))
    t.urun_tara(taranan)

    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    satir = next(x for x in uyari.mesaj.splitlines() if "Klavye" in x)
    assert kisa_tl(800.0) in satir, uyari.mesaj
    assert kisa_tl(900.0) not in satir


# ---------- çoklu worker: ürün kirası ----------
#
# Üretim oturumu (`autoflush=False`) ile: kira ayrı bir commit'te alınıp
# bırakılıyor ve bu commit'ler oturumdaki nesneleri expire ediyor — tam da
# üretimde olan.

def _kiralik_urun(db, kira_bitis=None, url="https://m.com/k", fiyat="100"):
    p = Product(ad="Kiralık", izleyen_sayisi=1, kira_bitis=kira_bitis)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url=url, host="m.com"))
    db.commit()
    _aktif_izle(db, p)      # seçim yalnızca aktif izlemesi olan ürünü alır
    return p.id, SahteCekici({url: urun_sayfasi(fiyat)})


def _kira(motor, urun_id):
    """Kirayı AYRI bir oturumdan okur: başka bir worker'ın gördüğü değer."""
    s = sessionmaker(bind=motor)()
    try:
        return s.get(Product, urun_id).kira_bitis
    finally:
        s.close()


def test_kirasi_suren_urun_secilmez_ve_taranmaz(db_uretim, motor):
    from keepmoney.worker import KIRA_SURESI_DK

    db = db_uretim
    baskasinin = utc_simdi() + timedelta(minutes=KIRA_SURESI_DK - 1)
    urun_id, cekici = _kiralik_urun(db, kira_bitis=baskasinin)
    t = Tarayici(db, cekici, HostThrottle(min_gap=0))

    assert urun_id not in [u.id for u in t.taranacak_urunler()]
    sonuc = t.tur_calistir()

    assert sonuc.taranan_urun == 0
    assert cekici.cagrilar == []
    assert _kira(motor, urun_id) == baskasinin, "başkasının kirasına dokunuldu"


def test_kirasi_dolmus_urun_yeniden_alinir(db_uretim, motor):
    """Kirayı tutan worker çöktü: süre dolunca ürün başka worker'a geçer."""
    db = db_uretim
    urun_id, cekici = _kiralik_urun(
        db, kira_bitis=utc_simdi() - timedelta(minutes=1))
    t = Tarayici(db, cekici, HostThrottle(min_gap=0))

    assert urun_id in [u.id for u in t.taranacak_urunler()]
    sonuc = t.tur_calistir()

    assert sonuc.taranan_urun == 1
    assert cekici.cagrilar == ["https://m.com/k"]
    assert db.get(Product, urun_id).guncel_fiyat == 100.0
    assert _kira(motor, urun_id) is None


def test_tarama_suresince_kira_tutulur_bitince_kalkar(db_uretim, motor):
    from keepmoney.worker import KIRA_SURESI_DK

    db = db_uretim
    urun_id, _ = _kiralik_urun(db)
    tarama_sirasinda = {}

    class KirayiGorenCekici(SahteCekici):
        def cek(self, url, kural=None):
            # Kira tarama başlamadan COMMIT edilmiş olmalı: diğer worker'lar
            # onu ancak öyle görür.
            tarama_sirasinda["kira"] = _kira(motor, urun_id)
            return super().cek(url, kural)

    once = utc_simdi()
    t = Tarayici(db, KirayiGorenCekici({"https://m.com/k": urun_sayfasi("100")}),
                 HostThrottle(min_gap=0))
    sonuc = t.tur_calistir()

    assert sonuc.taranan_urun == 1 and not sonuc.hatalar
    kira = tarama_sirasinda["kira"]
    assert kira is not None, "kira tarama sırasında görünmüyor"
    assert abs((kira - once).total_seconds() - KIRA_SURESI_DK * 60) < 60
    assert _kira(motor, urun_id) is None, "başarılı taramadan sonra kira kalmış"


def test_hatali_taramadan_sonra_da_kira_kalkar(db_uretim, motor):
    """Hatalı ürün yine ertelenir (eski davranış) ve kirası bırakılır —
    bırakılmasaydı ürün ertelemeden sonra da KIRA_SURESI_DK boyunca
    hiçbir worker'a görünmezdi (zararsız ama gereksiz gecikme)."""
    db = db_uretim
    urun_id, cekici = _kiralik_urun(db)
    t = Tarayici(db, cekici, HostThrottle(min_gap=0))

    def patlat(urun, sonuc=None):
        raise RuntimeError("sahte arıza")

    t.urun_tara = patlat
    once = utc_simdi()
    sonuc = t.tur_calistir()

    assert sonuc.hatalar == ["Kiralık: RuntimeError: sahte arıza"]
    assert _kira(motor, urun_id) is None, "hatalı taramadan sonra kira kalmış"
    p = db.get(Product, urun_id)
    assert abs((p.sonraki_kontrol - once).total_seconds() - ARALIK_MIN_DK * 60) < 60


def test_iki_tarayici_ayni_urunu_ayni_anda_kiralayamaz(db_uretim, motor):
    db_b = sessionmaker(bind=motor, autoflush=False)()
    try:
        urun_id, cekici = _kiralik_urun(db_uretim)
        a = Tarayici(db_uretim, cekici, HostThrottle(min_gap=0))
        b = Tarayici(db_b, cekici, HostThrottle(min_gap=0))

        kira_a = a._kirala(urun_id)
        assert kira_a is not None
        assert b._kirala(urun_id) is None, "ikinci UPDATE satır etkiledi"
        assert _kira(motor, urun_id) == kira_a
    finally:
        db_b.close()


def test_eski_listeyle_gelen_tarayici_kiralanmis_urunu_taramaz(db_uretim, motor):
    """Asıl yarış: B ürünü SEÇTİ, sonra A kiraladı. Seçim süzgeci bunu
    göremez; koşullu UPDATE görür."""
    db_b = sessionmaker(bind=motor, autoflush=False)()
    try:
        urun_id, cekici = _kiralik_urun(db_uretim)
        a = Tarayici(db_uretim, cekici, HostThrottle(min_gap=0))
        b = Tarayici(db_b, cekici, HostThrottle(min_gap=0))
        eski_liste = b.taranacak_urunler()
        assert [u.id for u in eski_liste] == [urun_id]

        assert a._kirala(urun_id) is not None
        b.taranacak_urunler = lambda limit=100: eski_liste
        sonuc = b.tur_calistir()

        assert sonuc.taranan_urun == 0
        assert cekici.cagrilar == []
    finally:
        db_b.close()


def test_tarayip_kirayi_birakan_urunu_eski_listeli_tarayici_yeniden_taramaz(
        db_uretim, motor):
    """A ve B aynı listeyi seçti; A taradı ve kirayı BIRAKTI. B'nin UPDATE'i
    kirasız satır görür — `sonraki_kontrol` şartı olmasa ürün aynı turda
    ikinci kez taranırdı."""
    db_b = sessionmaker(bind=motor, autoflush=False)()
    try:
        _, cekici = _kiralik_urun(db_uretim)
        a = Tarayici(db_uretim, cekici, HostThrottle(min_gap=0))
        b = Tarayici(db_b, cekici, HostThrottle(min_gap=0))
        eski_liste = b.taranacak_urunler()

        assert a.tur_calistir().taranan_urun == 1
        b.taranacak_urunler = lambda limit=100: eski_liste
        assert b.tur_calistir().taranan_urun == 0
        assert cekici.cagrilar == ["https://m.com/k"]       # tek okuma
    finally:
        db_b.close()


def test_suresi_asilan_kirayi_birakmak_yeni_sahibinin_kirasini_silmez(
        db_uretim, motor, monkeypatch):
    import keepmoney.worker as worker_modulu

    db_b = sessionmaker(bind=motor, autoflush=False)()
    try:
        urun_id, cekici = _kiralik_urun(db_uretim)
        a = Tarayici(db_uretim, cekici, HostThrottle(min_gap=0))
        b = Tarayici(db_b, cekici, HostThrottle(min_gap=0))
        kira_a = a._kirala(urun_id)

        # A'nın taraması kira süresini aştı: süre doldu, B ürünü aldı.
        # Saat GERÇEKTEN ileri alınır: kiranın kimliği bitiş zamanıdır ve iki
        # kira aynı anda alınmış gibi görünürse (Windows saatinin ~15 ms
        # çözünürlüğünde ardışık iki çağrı aynı değeri döndürebiliyor) test
        # olmayacak bir durumu sınardı. Gerçekte B en erken 10 dk sonra alır.
        sonra = utc_simdi() + timedelta(minutes=worker_modulu.KIRA_SURESI_DK + 1)
        monkeypatch.setattr(worker_modulu, "utc_simdi", lambda: sonra)
        kira_b = b._kirala(urun_id)
        assert kira_b is not None and kira_b != kira_a

        a._kirayi_birak(urun_id, kira_a)
        assert _kira(motor, urun_id) == kira_b
    finally:
        db_b.close()


def test_kirala_ve_tara_kiradaysa_false_doner_hatada_true(db_uretim, motor):
    """`tur_calistir` ve CLI'nin ortak yolu: False = başka worker'da (hiç
    taranmadı); True = kira alındı — tarama hatayla bitse de."""
    from keepmoney.worker import KIRA_SURESI_DK, TaramaSonucu

    db = db_uretim
    baskasinin = utc_simdi() + timedelta(minutes=KIRA_SURESI_DK - 1)
    urun_id, cekici = _kiralik_urun(db, kira_bitis=baskasinin)
    t = Tarayici(db, cekici, HostThrottle(min_gap=0))
    sonuc = TaramaSonucu()

    assert t.kirala_ve_tara(db.get(Product, urun_id), sonuc) is False
    assert cekici.cagrilar == [] and sonuc.hatalar == []

    db.query(Product).filter(Product.id == urun_id).update({Product.kira_bitis: None})
    db.commit()

    def patlat(urun, sonuc=None):
        raise RuntimeError("sahte arıza")

    t.urun_tara = patlat
    assert t.kirala_ve_tara(db.get(Product, urun_id), sonuc) is True
    assert sonuc.hatalar == ["Kiralık: RuntimeError: sahte arıza"]
    assert _kira(motor, urun_id) is None


# ═══════════════ A2: odak taraması; duraklatma taramayı da durdurur ═══════════════

def _secilen_idler(t):
    return [u.id for u in t.taranacak_urunler()]


def test_tum_izlemeleri_duraklatilmis_urun_secilmez_surdurulunce_secilir(db):
    _, p, _, w, t = kur(db)
    ikinci, = _aktif_izle(db, p, eposta="b@x.com")
    w.aktif = False
    ikinci.aktif = False
    db.commit()
    assert p.id not in _secilen_idler(t)

    ikinci.aktif = True
    db.commit()
    assert p.id in _secilen_idler(t)


def test_izleyeni_olmayan_urun_secilmez(db):
    """Sayaç 1 dese bile: süzgeç `watches` tablosuna bakar, sayaca değil."""
    _, izlenen, _, _, t = kur(db)
    yetim = Product(ad="Yetim", izleyen_sayisi=1)
    db.add(yetim)
    db.commit()
    assert _secilen_idler(t) == [izlenen.id]


def test_birinin_duraklatmasi_urunu_secimden_cikarmaz_digerinin_uyarisini_etkilemez(db):
    a, p, _, wa, t = kur(db, fiyat="45000", hedef=50000)
    b = User(email="b@x.com", password_hash="x")
    db.add(b)
    db.commit()
    db.add(Watch(user_id=b.id, product_id=p.id, hedef_fiyat=50000))
    wa.aktif = False
    db.commit()

    assert p.id in _secilen_idler(t)
    sonuc = t.tur_calistir()

    assert sonuc.taranan_urun == 1
    assert db.query(Alert).filter(Alert.user_id == b.id, Alert.tur == "HEDEF").count() == 1
    assert db.query(Alert).filter(Alert.user_id == a.id).count() == 0


def _ayni_gecikmede_urunler(db, *adlar):
    vade = utc_simdi() - timedelta(hours=1)
    urunler = [Product(ad=ad, izleyen_sayisi=1, sonraki_kontrol=vade) for ad in adlar]
    db.add_all(urunler)
    db.commit()
    return urunler


def test_hedefli_ve_set_uyesi_urun_ayni_gecikmedeki_siradan_urunden_once_gelir(db):
    # id sırası bilerek ters: odak olmasa "Sıradan" önce gelirdi.
    siradan, hedefli, setli = _ayni_gecikmede_urunler(db, "Sıradan", "Hedefli", "Setli")
    _aktif_izle(db, siradan)
    _aktif_izle(db, hedefli, hedef_fiyat=100)
    w_set, = _aktif_izle(db, setli)
    s = WatchSet(user_id=w_set.user_id, ad="Masa")
    s.watches.append(w_set)
    db.add(s)
    db.commit()

    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))
    assert [u.ad for u in t.taranacak_urunler()] == ["Hedefli", "Setli", "Sıradan"]


def test_odak_urun_hic_taranmamis_siradan_urunden_de_once_gelir(db):
    """Odak, sıranın İLK anahtarı: hiç taranmamış olmak bile onu geçemez."""
    hedefli, = _ayni_gecikmede_urunler(db, "Hedefli")
    yeni = Product(ad="Yeni", izleyen_sayisi=1)
    db.add(yeni)
    db.commit()
    _aktif_izle(db, hedefli, hedef_fiyat=100)
    _aktif_izle(db, yeni)

    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))
    assert [u.ad for u in t.taranacak_urunler()] == ["Hedefli", "Yeni"]


def test_duraklatilmis_izlemenin_hedefi_ve_set_uyeligi_oncelik_vermez(db):
    siradan, pasif_hedefli, pasif_setli = _ayni_gecikmede_urunler(
        db, "Sıradan", "Pasif hedefli", "Pasif setli")
    _aktif_izle(db, siradan, pasif_hedefli, pasif_setli)          # aktif, hedefsiz
    _aktif_izle(db, pasif_hedefli, eposta="b@x.com", hedef_fiyat=100, aktif=False)
    w_set, = _aktif_izle(db, pasif_setli, eposta="b@x.com", aktif=False)
    s = WatchSet(user_id=w_set.user_id, ad="Masa")
    s.watches.append(w_set)
    db.add(s)
    db.commit()

    t = Tarayici(db, SahteCekici(), HostThrottle(min_gap=0))
    assert [u.ad for u in t.taranacak_urunler()] == ["Sıradan", "Pasif hedefli", "Pasif setli"]


def test_tur_calistir_duraklatilmis_urunu_taramaz(db):
    _, p, _, w, t = kur(db)
    w.aktif = False
    db.commit()

    sonuc = t.tur_calistir()

    assert sonuc.taranan_urun == 0
    assert t.cekici.cagrilar == []
    assert p.sonraki_kontrol is None


def test_penceresi_bosalan_urunde_gosterge_ve_rozet_temizlenir(db_uretim):
    """D2: 100+ gün önce 6 okuma günü, son 90 günde yalnızca bugünkü okuma.
    Gösterge tüm zamanları değil sinyal kapısının penceresini sayar (1) ve
    bağlam hesaplanamadığı için önceden yazılmış rozet silinir."""
    db = db_uretim
    _, p, s, _, t = kur(db, fiyat="1000")
    simdi = utc_simdi()
    for gun in range(105, 99, -1):                # 105..100 gün önce
        db.add(PriceReading(source_id=s.id, product_id=p.id,
                            fiyat=1100, ts=simdi - timedelta(days=gun)))
    p.sinyal, p.dip90, p.medyan90, p.yuzdelik = "dip", 900, 1000, 95
    p.gecmis_gun = 6
    db.commit()

    t.urun_tara(p)
    db.commit()

    assert p.gecmis_gun == 1
    assert p.sinyal is None
    assert (p.dip90, p.medyan90, p.yuzdelik) == (None, None, None)
    assert p.baglam_ts is not None


# ── "Aldım" (E1): kilitli izlemeye fiyat uyarısı yok, set uyarısı sürer ──

def _aldim_seti_kur(db):
    """"PC" seti (bütçe 100.000): CPU (hedef 50.000, taranacak, 45.000'e
    inecek) ve GPU (60.000, kaynağı OK). Kilitsiz toplam 105.000 > bütçe;
    CPU 30.000'e "alındı" denirse 90.000 ≤ bütçe."""
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    db.commit()
    s = WatchSet(user_id=u.id, ad="PC", hedef_butce=100000)
    pc = Product(ad="CPU", izleyen_sayisi=1)
    pg = Product(ad="GPU", izleyen_sayisi=1, guncel_fiyat=60000.0)
    db.add_all([s, pc, pg])
    db.commit()
    db.add_all([
        Source(product_id=pc.id, url="https://m.com/cpu", host="m.com"),
        Source(product_id=pg.id, url="https://m.com/gpu", host="m.com",
               durum="OK", son_fiyat=60000.0),
    ])
    wc = Watch(user_id=u.id, product_id=pc.id, hedef_fiyat=50000.0)
    wg = Watch(user_id=u.id, product_id=pg.id)
    db.add_all([wc, wg])
    db.commit()
    s.watches.extend([wc, wg])
    db.commit()
    assert len(s.watches) == 2                  # önkoşul: set boş değil
    t = Tarayici(db, SahteCekici({"https://m.com/cpu": urun_sayfasi("45000")}),
                 HostThrottle(min_gap=0))
    return u, pc, wc, t


def test_aldim_denen_izlemeye_hedef_uyarisi_gitmez_set_uyarisi_gider(db_uretim):
    from keepmoney.servisler import izleme as izleme_svc

    db = db_uretim
    u, pc, wc, t = _aldim_seti_kur(db)
    izleme_svc.aldim(db, u, wc.id, 30000.0)

    t.urun_tara(pc)

    assert pc.guncel_fiyat == 45000.0           # hedefin (50.000) altında
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 0
    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    assert uyari.watch_id == wc.id
    assert "90.000,00 TL" in uyari.mesaj        # CPU ödenen fiyatla girdi
    assert ": 30.000" in uyari.mesaj            # satırda da ödenen fiyat
    assert wc.son_bildirim_ts is None           # fiyat uyarısı freni işlemedi


def test_vazgec_sonrasi_sonraki_taramada_hedef_uyarisi_yeniden_uretilir(db_uretim):
    from keepmoney.servisler import izleme as izleme_svc

    db = db_uretim
    u, pc, wc, t = _aldim_seti_kur(db)
    izleme_svc.aldim(db, u, wc.id, 30000.0)
    t.urun_tara(pc)
    assert db.query(Alert).filter(Alert.tur == "HEDEF").count() == 0

    izleme_svc.vazgec(db, u, wc.id)
    t.urun_tara(pc)

    uyari = db.query(Alert).filter(Alert.tur == "HEDEF").one()
    assert "45.000,00 TL" in uyari.mesaj
    # Kilitsiz toplam 105.000 > bütçe: ikinci set uyarısı yok.
    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 1


@pytest.mark.parametrize(("fiyat", "dusus_yuzdesi"), [
    ("849.00", 15),          # kilitsizken YUZDE çıkardı
    ("900.00", None),        # kilitsizken DIP çıkardı
])
def test_kilitli_izlemeye_yuzde_ve_dip_uyarisi_gitmez(db_uretim, fiyat,
                                                     dusus_yuzdesi):
    db = db_uretim
    _, p, s, w, t = kur(db, fiyat=fiyat)
    w.dusus_yuzdesi = dusus_yuzdesi
    w.kilitli, w.kilitli_fiyat = True, 950.0
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    assert p.guncel_fiyat == float(fiyat)
    assert db.query(Alert).count() == 0


@pytest.mark.parametrize(("fiyat", "dusus_yuzdesi", "tur"), [
    ("849.00", 15, "YUZDE"),
    ("900.00", None, "DIP"),
])
def test_kilitsiz_ayni_kurulum_fiyat_uyarisi_uretir(db_uretim, fiyat,
                                                     dusus_yuzdesi, tur):
    """Yukarıdaki testin karşı örneği: kilit olmasa uyarı çıkardı — test
    doğru sebepten geçiyor."""
    db = db_uretim
    _, p, s, w, t = kur(db, fiyat=fiyat)
    w.dusus_yuzdesi = dusus_yuzdesi
    db.commit()
    _sabit_medyan_gecmisi(db, p, s)

    t.urun_tara(p)

    assert db.query(Alert).filter(Alert.tur == tur).count() == 1


def test_kilitli_izlemeye_sahte_indirim_uyarisi_gitmez(db_uretim):
    db = db_uretim
    _, p, s, w, t = kur(db, fiyat="1200")
    simdi = utc_simdi()
    for gun in range(10, 2, -1):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1000.0,
                            ts=simdi - timedelta(days=gun)))
    for gun in (2, 1):
        db.add(PriceReading(source_id=s.id, product_id=p.id, fiyat=1500.0,
                            ts=simdi - timedelta(days=gun)))
    p.guncel_fiyat = 1200.0
    w.kilitli, w.kilitli_fiyat = True, 1400.0
    db.commit()

    assert t.uyari_uret(p, eski_fiyat=1500.0) == 0
    db.commit()
    assert db.query(Alert).count() == 0


# ── ALIM_SONRASI (E1): alımdan sonraki 14 gün içinde ucuzlarsa tek uyarı ──

def _alimli_kur(db, fiyat="900", gun_once=3.0, odenen=1000.0, kilit_ts=True):
    """1000'e "alınmış" izleme; `gun_once` gün önce kilitlenmiş. Hedef ve
    yüzde eşiği de kurulu: kilit olmasa HEDEF çıkardı — kilitli izlemede
    yalnızca ALIM_SONRASI çıkabildiği bu sayede sınanır."""
    _, p, s, w, t = kur(db, fiyat=fiyat, hedef=950.0)
    w.dusus_yuzdesi = 5
    w.kilitli, w.kilitli_fiyat = True, odenen
    w.kilit_ts = (utc_simdi() - timedelta(days=gun_once)) if kilit_ts else None
    db.commit()
    return p, s, w, t


def _alim_sonrasi(db):
    return db.query(Alert).filter(Alert.tur == "ALIM_SONRASI").all()


def test_alim_sonrasi_ayni_gun_sifir_gun_gecti_demez(db_uretim, monkeypatch):
    db = db_uretim
    an = _tr_saatine_sabitle(monkeypatch, 15)
    p, _, w, t = _alimli_kur(db)
    w.kilit_ts = an - timedelta(hours=3)          # bugün 12:00 (Türkiye)
    db.commit()

    t.urun_tara(p)

    (u,) = _alim_sonrasi(db)
    assert "Bugün aldın;" in u.mesaj
    assert "0 gün" not in u.mesaj


def test_alim_sonrasi_gun_takvim_gunudur_dun_aksam_bugun_degil(
        db_uretim, monkeypatch):
    """Dün 22:00'de alınıp bu sabah 09:00'da okunan düşüş: aradan 24 saat
    geçmedi ama alım BUGÜN değil."""
    db = db_uretim
    an = _tr_saatine_sabitle(monkeypatch, 9)
    p, _, w, t = _alimli_kur(db)
    w.kilit_ts = an - timedelta(hours=11)         # dün 22:00 (Türkiye)
    db.commit()

    t.urun_tara(p)

    (u,) = _alim_sonrasi(db)
    assert "Alımın üzerinden 1 gün geçti;" in u.mesaj
    assert "Bugün" not in u.mesaj


def test_alim_sonrasi_ucuzlayinca_tek_uyari_frene_dokunmaz(db_uretim):
    db = db_uretim
    p, s, w, t = _alimli_kur(db)
    _sabit_medyan_gecmisi(db, p, s)              # kilitsizken YUZDE/DIP olurdu
    eski_ts = utc_simdi() - timedelta(days=30)
    w.son_bildirim_ts, w.son_bildirim_fiyat = eski_ts, 1234.0
    db.commit()

    t.urun_tara(p)

    uyarilar = _alim_sonrasi(db)
    assert len(uyarilar) == 1
    u = uyarilar[0]
    assert u.watch_id == w.id
    assert u.baslik == "🧾 Ürün aldıktan sonra ucuzladı"
    assert "Ödediğin 1.000,00 TL, şimdi 900,00 TL (100,00 TL daha ucuz)" in u.mesaj
    assert "Alımın üzerinden 3 gün geçti" in u.mesaj
    assert u.iletim_sonrasi is None                       # gündüz: hemen
    assert (w.son_bildirim_ts, w.son_bildirim_fiyat) == (eski_ts, 1234.0)
    assert db.query(Alert).filter(
        Alert.tur.in_(("HEDEF", "YUZDE", "DIP", "SAHTE_INDIRIM"))).count() == 0


def test_alim_sonrasi_ikinci_dususte_ikinci_uyari_yok(db_uretim):
    db = db_uretim
    p, s, _, t = _alimli_kur(db)
    t.urun_tara(p)
    t.cekici.sayfalar[s.url] = urun_sayfasi("850")
    t.urun_tara(p)

    assert p.guncel_fiyat == 850.0
    assert len(_alim_sonrasi(db)) == 1


@pytest.mark.parametrize("fiyat", ["1000", "1100"])
def test_alim_sonrasi_odenene_esit_ya_da_ustunde_uyari_yok(db_uretim, fiyat):
    db = db_uretim
    p, _, _, t = _alimli_kur(db, fiyat=fiyat)
    t.urun_tara(p)
    assert _alim_sonrasi(db) == []
    assert db.query(Alert).count() == 0


@pytest.mark.parametrize(("gun_once", "beklenen"), [(15, 0), (14, 1)])
def test_alim_sonrasi_on_dort_gun_siniri_dahil(db_uretim, monkeypatch,
                                               gun_once, beklenen):
    from keepmoney import uyari_uretimi

    db = db_uretim
    an = utc_simdi()
    monkeypatch.setattr(uyari_uretimi, "utc_simdi", lambda: an)    # sınır tam otursun
    p, _, w, t = _alimli_kur(db)
    w.kilit_ts = an - timedelta(days=gun_once)
    db.commit()

    t.urun_tara(p)

    assert len(_alim_sonrasi(db)) == beklenen


def test_alim_sonrasi_kilit_zamani_bilinmeyen_kilitte_uyari_yok(db_uretim):
    db = db_uretim
    p, _, _, t = _alimli_kur(db, kilit_ts=False)
    t.urun_tara(p)
    assert db.query(Alert).count() == 0


def test_alim_sonrasi_fiyat_okunamayan_turda_uyari_yok(db_uretim):
    db = db_uretim
    p, _, _, t = _alimli_kur(db)
    p.guncel_fiyat = 900.0                       # bayat fiyat ödenenin altında
    db.commit()

    assert t.uyari_uret(p, eski_fiyat=None, fiyat_okundu=False) == 0
    db.commit()
    assert _alim_sonrasi(db) == []


def test_alim_sonrasi_susturulmus_izlemeye_uyari_yok(db_uretim):
    db = db_uretim
    p, _, w, t = _alimli_kur(db)
    w.sustur_bitis = utc_simdi() + timedelta(days=7)
    db.commit()
    t.urun_tara(p)
    assert db.query(Alert).count() == 0


def test_alim_sonrasi_duraklatilmis_izlemeye_uyari_yok(db_uretim):
    """Kapatma yolu: duraklatılan izleme uyarı almaz (ürün açıkça taransa
    bile)."""
    db = db_uretim
    p, _, w, t = _alimli_kur(db)
    w.aktif = False
    db.commit()
    t.urun_tara(p)
    assert p.guncel_fiyat == 900.0
    assert db.query(Alert).count() == 0


def test_alim_sonrasi_vazgec_ve_yeniden_aldim_yeni_pencere_acar(db_uretim,
                                                                monkeypatch):
    from keepmoney import uyari_uretimi
    from keepmoney.servisler import izleme as izleme_svc

    db = db_uretim
    u, p, _, w, t = kur(db, fiyat="900")
    izleme_svc.aldim(db, u, w.id, 1000.0)
    t.urun_tara(p)
    assert len(_alim_sonrasi(db)) == 1

    # Saat ilerlesin: yeni kilit eski uyarıdan SONRA (Windows saat çözünürlüğü
    # iki anı eşitleyebilir; pencere sınırı `created_at >= kilit_ts`).
    ileri = utc_simdi() + timedelta(minutes=1)
    monkeypatch.setattr(izleme_svc, "utc_simdi", lambda: ileri)
    monkeypatch.setattr(uyari_uretimi, "utc_simdi", lambda: ileri)
    izleme_svc.vazgec(db, u, w.id)
    izleme_svc.aldim(db, u, w.id, 1000.0)
    assert w.kilit_ts == ileri
    t.urun_tara(p)

    assert len(_alim_sonrasi(db)) == 2


def test_alim_sonrasi_sessiz_saatte_yazilir_ve_ertelenir(db_uretim, monkeypatch):
    db = db_uretim
    an = _tr_saatine_sabitle(monkeypatch, 2)
    p, _, w, t = _alimli_kur(db)
    w.kilit_ts = an - timedelta(days=1)
    db.commit()

    t.urun_tara(p)

    uyari = db.query(Alert).filter(Alert.tur == "ALIM_SONRASI").one()
    assert uyari.iletim_sonrasi == _bugun_tr(8)
    assert "Alımın üzerinden 1 gün geçti" in uyari.mesaj


def test_alim_sonrasi_ve_set_uyarisi_ayni_geciste(db_uretim):
    """CPU 50.000'e alındı, şimdi 45.000: ALIM_SONRASI. Set (bütçe 120.000)
    toplamı ödenen fiyatla 50.000 + 60.000 = 110.000: SET_HEDEF. Dönüş
    değeri ikisinin toplamı."""
    from keepmoney.servisler import izleme as izleme_svc

    db = db_uretim
    u, pc, wc, t = _aldim_seti_kur(db)
    wc.setler[0].hedef_butce = 120000
    db.commit()
    izleme_svc.aldim(db, u, wc.id, 50000.0)
    pc.guncel_fiyat, pc.guncel_satici = 45000.0, "Mağaza"
    db.commit()

    assert t.uyari_uret(pc, eski_fiyat=None) == 2
    db.commit()

    assert len(_alim_sonrasi(db)) == 1
    uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    assert "110.000,00 TL" in uyari.mesaj
