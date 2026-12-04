"""Komut satırı (keepmoney/cli.py) testleri — bellek içi veritabanı, ağ yok.

CLI'nin kendi iş kuralı yok; burada sınanan şey servis katmanına doğru
bağlandığı, çıktının (özellikle `--json`) ayrışabildiği ve çıkış kodlarının
sözleşmeye uyduğu.
"""
import json
from datetime import datetime

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli
from keepmoney.models import Alert, Product, Source, User, Watch, WatchSet
from tests.test_worker import SahteCekici, urun_sayfasi

URL = "https://magaza.com/urun-123"


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


def kullanici(db, eposta="a@x.com") -> User:
    u = User(email=eposta, password_hash="x")
    db.add(u)
    db.commit()
    return u


def calistir(fabrika, capsys, *argv, cekici=None):
    """CLI'yi çalıştırır → (çıkış kodu, stdout, stderr)."""
    kod = cli.main(list(argv), oturum_fabrikasi=fabrika,
                   cekici_fabrikasi=(lambda: cekici) if cekici else None)
    c = capsys.readouterr()
    return kod, c.out, c.err


def jcalistir(fabrika, capsys, *argv, **kw):
    kod, out, _ = calistir(fabrika, capsys, *argv, "--json", **kw)
    return kod, json.loads(out)


# ─────────────────────────── liste / ekle ───────────────────────────

def test_liste_json_bos(fabrika, db, capsys):
    kullanici(db)
    assert jcalistir(fabrika, capsys, "liste") == (0, [])


def test_ekle_sonra_liste_json_dolu(fabrika, db, capsys):
    kullanici(db)
    kod, eklenen = jcalistir(fabrika, capsys, "ekle", URL, "--hedef", "45.000")
    assert kod == 0
    assert eklenen["hedef_fiyat"] == 45000.0

    kod, liste = jcalistir(fabrika, capsys, "liste")
    assert kod == 0
    assert [d["id"] for d in liste] == [eklenen["id"]]
    assert liste[0]["urun"]["ad"]                       # URL'den geçici ad
    assert "en_ucuz_kaynak" in liste[0]


def test_liste_duz_metin_en_ucuz_magaza(fabrika, db, capsys):
    u = kullanici(db)
    p = Product(ad="Kulaklık ₺ 🎧", guncel_fiyat=1500.0, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url=URL, host="magaza.com", durum="OK",
                  son_fiyat=1500.0))
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()

    kod, out, _ = calistir(fabrika, capsys, "liste")
    assert kod == 0
    assert "Kulaklık" in out and "1.500,00 TL" in out and "magaza.com" in out


def test_ekle_ssrf_kapisi_servis_katmaninda(fabrika, db, capsys):
    kullanici(db)
    kod, veri = jcalistir(fabrika, capsys, "ekle", "http://127.0.0.1/admin")
    assert kod == 1
    assert "izlenemez" in veri["hata"]
    assert db.query(Watch).count() == 0


def test_ekle_ayni_urun_ikinci_kez_hata(fabrika, db, capsys):
    kullanici(db)
    assert jcalistir(fabrika, capsys, "ekle", URL)[0] == 0
    kod, veri = jcalistir(fabrika, capsys, "ekle", URL + "?utm_source=x")
    assert kod == 1 and "zaten" in veri["hata"]


def test_ekle_gecersiz_sema_hata(fabrika, db, capsys):
    kullanici(db)
    kod, out, err = calistir(fabrika, capsys, "ekle", "ftp://magaza.com/x")
    assert kod == 1 and out == "" and err.startswith("Hata:")


# ─────────────────────────── hedef / sil / detay ───────────────────────────

def test_hedef_ayarla_ve_temizle(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL)

    kod, veri = jcalistir(fabrika, capsys, "hedef", str(w["id"]), "42.500")
    assert kod == 0 and veri["hedef_fiyat"] == 42500.0

    kod, veri = jcalistir(fabrika, capsys, "hedef", str(w["id"]), "yok")
    assert kod == 0 and veri["hedef_fiyat"] is None
    db.expire_all()
    assert db.get(Watch, w["id"]).hedef_fiyat is None


def test_hedef_anlasilmayan_fiyat(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL)
    kod, veri = jcalistir(fabrika, capsys, "hedef", str(w["id"]), "bedava")
    assert kod == 1 and "hata" in veri


def test_sil_evet_ile_siler(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL)
    kod, veri = jcalistir(fabrika, capsys, "sil", str(w["id"]), "--evet")
    assert (kod, veri) == (0, {"silindi": w["id"]})
    assert db.query(Watch).count() == 0


def test_sil_onaysiz_etkilesimsiz_silmez(fabrika, db, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL)
    kod, _, err = calistir(fabrika, capsys, "sil", str(w["id"]))
    assert kod == 1 and "--evet" in err
    assert db.query(Watch).count() == 1


def test_detay_olmayan_id(fabrika, db, capsys):
    kullanici(db)
    kod, veri = jcalistir(fabrika, capsys, "detay", "999")
    assert kod == 1 and veri == {"hata": "İzleme bulunamadı"}


def test_detay_baskasinin_izlemesi_gorunmez(fabrika, db, capsys):
    kullanici(db, "a@x.com")
    kullanici(db, "b@x.com")
    _, w = jcalistir(fabrika, capsys, "ekle", URL, "--eposta", "a@x.com")
    kod, _ = jcalistir(fabrika, capsys, "detay", str(w["id"]), "--eposta", "b@x.com")
    assert kod == 1


def test_detay_json_ve_metin(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL, "--hedef", "100")
    kod, veri = jcalistir(fabrika, capsys, "detay", str(w["id"]))
    assert kod == 0
    assert veri["hedef_fiyat"] == 100.0
    assert [k["host"] for k in veri["urun"]["kaynaklar"]] == ["magaza.com"]
    assert "baglam" in veri["urun"]

    kod, out, _ = calistir(fabrika, capsys, "detay", str(w["id"]))
    assert kod == 0 and "Kaynaklar:" in out and "Hedef: 100,00 TL" in out


# ─────────────────────────── aldim / vazgec (E1) ───────────────────────────

def test_aldim_fiyatla_json_ve_veritabani(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL, "--hedef", "40.000")

    kod, veri = jcalistir(fabrika, capsys, "aldim", str(w["id"]), "38.499,90")

    assert kod == 0
    assert (veri["kilitli"], veri["kilitli_fiyat"]) == (True, 38499.9)
    assert veri["hedef_fiyat"] == 40000.0
    assert datetime.fromisoformat(veri["kilit_ts"])     # ayrışabilir tarih
    db.expire_all()
    izl = db.get(Watch, w["id"])
    assert (izl.kilitli, izl.kilitli_fiyat) == (True, 38499.9)
    assert izl.kilit_ts is not None


def test_aldim_fiyatsiz_guncel_fiyat_metin(fabrika, db, capsys):
    u = kullanici(db)
    p = Product(ad="Kulaklık", guncel_fiyat=1500.0, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()

    kod, out, _ = calistir(fabrika, capsys, "aldim", str(w.id))

    assert kod == 0
    assert f"#{w.id} Kulaklık: alındı: 1.500,00 TL (" in out
    assert "fiyat uyarısı gitmez" in out and f"vazgec {w.id}" in out
    assert ("Fiyat 14 gün içinde ödediğinin altına inerse bir kez haber "
            f"verilir; istemiyorsan: duraklat {w.id}") in out

    # Zaten kilitliyken (ödenen fiyatı düzeltme) alım sonrası sözü verilmez:
    # alım tarihi değişmedi; pencere dolmuş ya da uyarı gitmiş olabilir.
    kod, out, _ = calistir(fabrika, capsys, "aldim", str(w.id), "1400")
    assert kod == 0 and "alındı: 1.400,00 TL (" in out
    assert "fiyat uyarısı gitmez" in out and "haber verilir" not in out

    # JSON çıktısı yalnızca izleme gösterimi; not yok.
    kod, veri = jcalistir(fabrika, capsys, "aldim", str(w.id))
    assert kod == 0 and "duraklat" not in json.dumps(veri, ensure_ascii=False)


def test_aldim_duraklatilmis_izlemede_haber_verilir_sozu_yok(fabrika, db, capsys):
    """Duraklatılmış izlemeyi worker taramaz, alım sonrası uyarı üretmez:
    "haber verilir; istemiyorsan: duraklat" sözü yanlış olurdu."""
    u = kullanici(db)
    p = Product(ad="Kulaklık", guncel_fiyat=1500.0, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    w = Watch(user_id=u.id, product_id=p.id, aktif=False)
    db.add(w)
    db.commit()

    kod, out, _ = calistir(fabrika, capsys, "aldim", str(w.id))
    assert kod == 0 and "alındı: 1.500,00 TL (" in out
    assert "fiyat uyarısı gitmez" in out
    assert "haber verilir" not in out and "duraklat" not in out


def test_detay_json_alim_sonrasi_bitis(fabrika, db, capsys):
    u = kullanici(db)
    p = Product(ad="Kulaklık", guncel_fiyat=1500.0, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()

    _, veri = jcalistir(fabrika, capsys, "detay", str(w.id))
    assert veri["alim_sonrasi_bitis"] is None
    jcalistir(fabrika, capsys, "aldim", str(w.id))
    _, veri = jcalistir(fabrika, capsys, "detay", str(w.id))
    bitis = datetime.fromisoformat(veri["alim_sonrasi_bitis"])
    assert (bitis - datetime.fromisoformat(veri["kilit_ts"])).days == 14


def test_aldim_fiyatsiz_urunde_fiyat_istenir(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL)      # henüz taranmadı
    kod, veri = jcalistir(fabrika, capsys, "aldim", str(w["id"]))
    assert kod == 1 and "ödediğin fiyatı yaz" in veri["hata"]
    db.expire_all()
    assert not db.get(Watch, w["id"]).kilitli


def test_aldim_anlasilmayan_fiyat(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL)
    kod, out, err = calistir(fabrika, capsys, "aldim", str(w["id"]), "bedava")
    assert kod == 1 and out == "" and "Fiyat anlaşılamadı" in err


def test_aldim_vazgec_olmayan_ve_baskasinin_izlemesi(fabrika, db, capsys):
    kullanici(db, "a@x.com")
    kullanici(db, "b@x.com")
    _, w = jcalistir(fabrika, capsys, "ekle", URL, "--eposta", "a@x.com")
    for komut in (["aldim", "100"], ["vazgec"]):
        kod, veri = jcalistir(fabrika, capsys, komut[0], str(w["id"]),
                              *komut[1:], "--eposta", "b@x.com")
        assert kod == 1 and veri == {"hata": "İzleme bulunamadı"}
        kod, veri = jcalistir(fabrika, capsys, komut[0], "999", *komut[1:],
                              "--eposta", "a@x.com")
        assert kod == 1 and veri == {"hata": "İzleme bulunamadı"}
    db.expire_all()
    assert not db.get(Watch, w["id"]).kilitli


def test_vazgec_json_ve_metin(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL, "--hedef", "40.000")
    jcalistir(fabrika, capsys, "aldim", str(w["id"]), "38.000")

    kod, veri = jcalistir(fabrika, capsys, "vazgec", str(w["id"]))
    assert kod == 0
    assert (veri["kilitli"], veri["kilitli_fiyat"], veri["kilit_ts"]) == (
        False, None, None)
    assert veri["hedef_fiyat"] == 40000.0

    # Kilitsiz izlemede tekrar: hata yok.
    kod, out, _ = calistir(fabrika, capsys, "vazgec", str(w["id"]))
    assert kod == 0
    assert "alındı işareti kaldırıldı (hedef 40.000,00 TL)" in out


def test_liste_ve_detay_alindi_gosterir(fabrika, db, capsys):
    kullanici(db)
    _, w = jcalistir(fabrika, capsys, "ekle", URL, "--hedef", "40.000")
    _, izlem = jcalistir(fabrika, capsys, "aldim", str(w["id"]), "38.000")
    tarih = cli._gun(datetime.fromisoformat(izlem["kilit_ts"]))

    kod, out, _ = calistir(fabrika, capsys, "liste")
    assert kod == 0 and f"(alındı: 38.000,00 TL ({tarih}))" in out
    kod, out, _ = calistir(fabrika, capsys, "detay", str(w["id"]))
    assert kod == 0 and f"Kilit: alındı: 38.000,00 TL ({tarih})" in out

    _, liste = jcalistir(fabrika, capsys, "liste")
    assert liste[0]["kilit_ts"] == izlem["kilit_ts"]
    _, detay = jcalistir(fabrika, capsys, "detay", str(w["id"]))
    assert detay["kilit_ts"] == izlem["kilit_ts"]


def test_kilit_tarihi_bilinmeyen_eski_kilit_tarihsiz_gosterilir(fabrika, db,
                                                                capsys):
    """E1 göçünden önce kilitlenmiş izleme: `kilit_ts` boş, tarih yazılmaz."""
    u = kullanici(db)
    p = Product(ad="Eski", guncel_fiyat=900.0, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add(Watch(user_id=u.id, product_id=p.id, kilitli=True, kilitli_fiyat=850.0))
    db.commit()

    kod, out, _ = calistir(fabrika, capsys, "liste")
    assert kod == 0 and "(alındı: 850,00 TL)\n" in out
    _, liste = jcalistir(fabrika, capsys, "liste")
    assert liste[0]["kilit_ts"] is None


def test_aldim_vazgec_yazan_komut():
    assert {"aldim", "vazgec"} <= cli.YAZAN_KOMUTLAR


# ─────────────────── fiyatın yaşı (B1) ───────────────────

def _fiyatli_izleme(db, u, url, fiyat_gun_once, son_kontrol_gun_once=0):
    """Ürün + kaynak + izleme; `fiyat_gun_once` gün önce fiyatlı okuma,
    `son_kontrol` ise `son_kontrol_gun_once` gün önce. İzleme id'si döner."""
    from datetime import timedelta

    from keepmoney.models import PriceReading
    from keepmoney.zaman import utc_simdi

    simdi = utc_simdi()
    p = Product(ad=url.rsplit("/", 1)[-1], guncel_fiyat=1500.0, izleyen_sayisi=1,
                son_kontrol=simdi - timedelta(days=son_kontrol_gun_once))
    db.add(p)
    db.commit()
    k = Source(product_id=p.id, url=url, host="magaza.com", durum="OK",
               son_fiyat=1500.0)
    db.add(k)
    db.commit()
    db.add(PriceReading(product_id=p.id, source_id=k.id, fiyat=1500.0,
                        ts=simdi - timedelta(days=fiyat_gun_once)))
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()
    return w.id


def _beklenen_gun(gun_once: int) -> int:
    from datetime import timedelta

    from keepmoney.zaman import tr_bugun, tr_gun, utc_simdi
    return (tr_bugun() - tr_gun(utc_simdi() - timedelta(days=gun_once))).days


def test_liste_bayat_fiyatta_yas_metni_ve_json_alanlari(fabrika, db, capsys):
    u = kullanici(db)
    bayat = _fiyatli_izleme(db, u, "https://magaza.com/bayat", 10)
    taze = _fiyatli_izleme(db, u, "https://magaza.com/taze", 0)
    n = _beklenen_gun(10)

    kod, veri = jcalistir(fabrika, capsys, "liste")
    assert kod == 0
    urunler = {d["id"]: d["urun"] for d in veri}
    assert urunler[bayat]["fiyat_bayat_gun"] == n
    assert urunler[bayat]["fiyat_ts"]
    assert urunler[taze]["fiyat_bayat_gun"] is None
    assert urunler[taze]["fiyat_ts"]
    # T2 — metinler ve fiyat durumu servisten (10 gün > F3 eşiği: "eski").
    assert urunler[bayat]["fiyat_yasi_metni"] == f"{n} gün önceki fiyat"
    assert urunler[bayat]["fiyat_eski"] is True
    assert urunler[bayat]["fiyat_durumu"] == "eski"
    assert urunler[bayat]["fiyat_durumu_metni"] == "fiyat eski"
    assert urunler[taze]["fiyat_yasi_metni"] is None
    assert urunler[taze]["fiyat_eski"] is False
    assert urunler[taze]["fiyat_durumu"] is None

    kod, out, _ = calistir(fabrika, capsys, "liste")
    assert kod == 0
    bloklar = out.split("\n#")              # izleme başına iki satırlık blok
    bayat_blok = next(b for b in bloklar if "bayat" in b)
    taze_blok = next(b for b in bloklar if "taze" in b)
    assert f"fiyat 1.500,00 TL ({n} gün önceki fiyat; fiyat eski) · hedef" in bayat_blok
    assert "gün önceki fiyat" not in taze_blok
    assert "fiyat eski" not in taze_blok


def test_detay_bayat_fiyatta_yas_ve_tarih(fabrika, db, capsys):
    from datetime import timedelta

    from keepmoney.zaman import tr_saat, utc_simdi

    u = kullanici(db)
    bayat = _fiyatli_izleme(db, u, "https://magaza.com/bayat", 10)
    taze = _fiyatli_izleme(db, u, "https://magaza.com/taze", 0)
    n = _beklenen_gun(10)
    tarih = tr_saat(utc_simdi() - timedelta(days=10)).strftime("%d.%m.%Y")

    kod, veri = jcalistir(fabrika, capsys, "detay", str(bayat))
    assert kod == 0
    assert veri["urun"]["fiyat_bayat_gun"] == n and veri["urun"]["fiyat_ts"]
    kod, out, _ = calistir(fabrika, capsys, "detay", str(bayat))
    assert f"({n} gün önceki fiyat, {tarih}; fiyat eski)" in out

    kod, veri = jcalistir(fabrika, capsys, "detay", str(taze))
    assert veri["urun"]["fiyat_bayat_gun"] is None
    kod, out, _ = calistir(fabrika, capsys, "detay", str(taze))
    assert kod == 0 and "gün önceki fiyat" not in out


# ─────────────────────────── kullanıcı seçimi ───────────────────────────

def test_birden_fazla_kullanici_eposta_yok(fabrika, db, capsys, monkeypatch):
    monkeypatch.delenv(cli.EPOSTA_ORTAM, raising=False)
    kullanici(db, "gizli1@ornek.com")
    kullanici(db, "gizli2@ornek.com")
    kod, out, err = calistir(fabrika, capsys, "liste")
    assert kod == 1
    assert "gizli" not in out + err and "@" not in out + err

    kod, out, _ = calistir(fabrika, capsys, "liste", "--json")
    assert kod == 1 and "gizli" not in out and "hata" in json.loads(out)


def test_ortam_degiskeni_ile_secim(fabrika, db, capsys, monkeypatch):
    kullanici(db, "a@x.com")
    kullanici(db, "b@x.com")
    monkeypatch.setenv(cli.EPOSTA_ORTAM, "B@x.com ")
    assert jcalistir(fabrika, capsys, "liste") == (0, [])


def test_kullanici_yok(fabrika, capsys, monkeypatch):
    monkeypatch.delenv(cli.EPOSTA_ORTAM, raising=False)
    kod, veri = jcalistir(fabrika, capsys, "liste")
    assert kod == 1 and "kullanıcı yok" in veri["hata"]


# ─────────────────────────── firsatlar / setler / uyarilar ───────────────────

def test_firsatlar_setler_uyarilar_json(fabrika, db, capsys):
    u = kullanici(db)
    p = Product(ad="Monitör", guncel_fiyat=9000.0, sinyal="dip", gecmis_gun=30,
                yuzdelik=5, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    w = Watch(user_id=u.id, product_id=p.id)
    s = WatchSet(user_id=u.id, ad="Masa", hedef_butce=10000.0)
    w.setler = [s]
    db.add_all([w, s])
    db.commit()
    db.add(Alert(user_id=u.id, watch_id=w.id, tur="DIP", baslik="Dip",
                 mesaj="m", created_at=datetime(2026, 8, 15, 11, 0)))
    db.commit()

    kod, firsat = jcalistir(fabrika, capsys, "firsatlar")
    assert kod == 0 and [d["id"] for d in firsat] == [w.id]

    kod, setler = jcalistir(fabrika, capsys, "setler")
    assert kod == 0
    assert setler[0]["ad"] == "Masa" and setler[0]["hedefte"] is True
    assert setler[0]["uyeler"][0]["izleme_id"] == w.id

    kod, uyarilar = jcalistir(fabrika, capsys, "uyarilar", "--okunmamis", "--limit", "5")
    assert kod == 0 and uyarilar[0]["tur"] == "DIP"


def test_uyarilar_limit_disinda_kullanim_hatasi(fabrika, db, capsys):
    kullanici(db)
    kod, _, _ = calistir(fabrika, capsys, "uyarilar", "--limit", "100000")
    assert kod == 2


# ─────────────────────────── tara ───────────────────────────

class KapanirSahteCekici(SahteCekici):
    kapandi = False

    def kapat(self):
        self.kapandi = True


def _taranabilir(db, u, url=URL, hedef=60000.0, host="magaza.com"):
    p = Product(ad="Test", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url=url, host=host))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef)
    db.add(w)
    db.commit()
    return w


@pytest.fixture
def gunduz_gercek_telegram_kapali(monkeypatch):
    """Saati gündüze sabitler (uyarı gece ertelenmesin) ve gerçek Telegram
    gönderimini kapatır: `tara` S7'den beri sonunda iletim dener, ama bu
    testlerde token yok (iletim atlanır). Ortamda token olsa bile gönderici
    çağrılınca test patlar; hiçbir test gerçek Telegram'a ulaşamaz."""
    from keepmoney import uyari_uretimi
    from keepmoney.zaman import sessiz_saat_mi as gercek

    monkeypatch.setattr(uyari_uretimi, "sessiz_saat_mi",
                        lambda b, s, dt=None: gercek(b, s, dt or datetime(2026, 8, 15, 11)))
    try:
        from keepmoney.bot import gonderici
    except ImportError:
        return

    def patlat(*a, **k):
        raise AssertionError("CLI testi gerçek Telegram gönderimine ulaşmamalı "
                             "(token yokken iletim atlanmalı)")

    monkeypatch.setattr(gonderici, "bekleyenleri_gonder", patlat)


def test_tara_izleme_ozet_ve_tokensiz_uyari_iletilmez(fabrika, db, capsys, gunduz_gercek_telegram_kapali):
    u = kullanici(db)
    w = _taranabilir(db, u)
    _taranabilir(db, u, url="https://magaza.com/baska", hedef=None)   # taranmamalı
    cekici = KapanirSahteCekici({URL: urun_sayfasi("50000")})

    kod, veri = jcalistir(fabrika, capsys, "tara", "--izleme", str(w.id), cekici=cekici)
    assert kod == 0
    assert veri["taranan_urun"] == 1 and veri["okunan_kaynak"] == 1
    assert veri["fiyat_degisen"] == 1 and veri["uretilen_uyari"] >= 1
    assert cekici.cagrilar == [URL]
    assert cekici.kapandi

    db.expire_all()
    assert db.get(Watch, w.id).product.guncel_fiyat == 50000.0
    assert db.query(Alert).count() >= 1
    assert all(not a.telegram_gonderildi for a in db.query(Alert).all())


def test_tara_tur_duz_metin(fabrika, db, capsys, gunduz_gercek_telegram_kapali):
    u = kullanici(db)
    _taranabilir(db, u)
    cekici = KapanirSahteCekici({})                     # sayfa yok → başarısız
    kod, out, _ = calistir(fabrika, capsys, "tara", "--limit", "5", cekici=cekici)
    assert kod == 0 and "Taranan ürün: 1" in out
    assert cekici.kapandi


def test_tara_baskasinin_izlemesi(fabrika, db, capsys):
    kullanici(db, "a@x.com")
    b = kullanici(db, "b@x.com")
    w = _taranabilir(db, b)
    cekici = KapanirSahteCekici({})
    kod, _ = jcalistir(fabrika, capsys, "tara", "--izleme", str(w.id),
                       "--eposta", "a@x.com", cekici=cekici)
    assert kod == 1 and cekici.cagrilar == []


def _kirala(db, urun_id, dk=5):
    """Başka bir worker'ın o an tuttuğu kira."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    bitis = utc_simdi() + timedelta(minutes=dk)
    db.query(Product).filter(Product.id == urun_id).update({Product.kira_bitis: bitis})
    db.commit()
    return bitis


def test_tara_izleme_kirali_urunu_atlar_json_ayirt_eder(fabrika, db, capsys,
                                                         gunduz_gercek_telegram_kapali):
    """Ürün başka bir worker'da taranırken CLI aynı ürünü taramaz, çökmez;
    kısmi başarı çıkış kodu 0 ve `kirada` alanıyla bildirilir."""
    u = kullanici(db)
    kirali = _taranabilir(db, u)
    serbest = _taranabilir(db, u, url="https://magaza.com/baska")
    bitis = _kirala(db, kirali.product_id)
    cekici = KapanirSahteCekici({"https://magaza.com/baska": urun_sayfasi("100")})

    kod, veri = jcalistir(fabrika, capsys, "tara", "--izleme",
                          str(kirali.id), str(serbest.id), cekici=cekici)

    assert kod == 0
    assert veri["taranan_urun"] == 1
    assert cekici.cagrilar == ["https://magaza.com/baska"]
    assert veri["kirada"] == [{"urun_id": kirali.product_id, "ad": "Test",
                               "izleme_idler": [kirali.id]}]
    db.expire_all()
    assert db.get(Product, kirali.product_id).kira_bitis == bitis,         "başkasının kirasına dokunuldu"
    assert db.get(Product, serbest.product_id).kira_bitis is None


def test_tara_izleme_kirali_urun_duz_metinde_anlasilir(fabrika, db, capsys,
                                                       gunduz_gercek_telegram_kapali):
    u = kullanici(db)
    w = _taranabilir(db, u)
    _kirala(db, w.product_id)

    kod, out, _ = calistir(fabrika, capsys, "tara", "--izleme", str(w.id),
                           cekici=KapanirSahteCekici({}))
    assert kod == 0
    assert "başka bir tarayıcıda taranıyor" in out and f"izleme {w.id}" in out


def test_tara_izleme_sirasi_gelmemis_urunu_de_tarar_ve_kirayi_birakir(
        fabrika, db, capsys, gunduz_gercek_telegram_kapali):
    """İsteğe bağlı tarama sıra şartına bakmaz (eski davranış); kira alınır
    ve tarama bitince bırakılır."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    u = kullanici(db)
    w = _taranabilir(db, u)
    db.query(Product).filter(Product.id == w.product_id).update(
        {Product.sonraki_kontrol: utc_simdi() + timedelta(hours=5)})
    db.commit()
    cekici = KapanirSahteCekici({URL: urun_sayfasi("50000")})

    kod, veri = jcalistir(fabrika, capsys, "tara", "--izleme", str(w.id), cekici=cekici)

    assert kod == 0 and veri["taranan_urun"] == 1 and veri["kirada"] == []
    db.expire_all()
    assert db.get(Product, w.product_id).kira_bitis is None


def test_tara_tur_json_kirada_alani_bos(fabrika, db, capsys, gunduz_gercek_telegram_kapali):
    kullanici(db)
    kod, veri = jcalistir(fabrika, capsys, "tara", cekici=KapanirSahteCekici({}))
    assert kod == 0 and veri["kirada"] == []


# ─────────────────────────── durum ───────────────────────────

def test_durum_json_anahtarlar(fabrika, db, capsys):
    kullanici(db)
    jcalistir(fabrika, capsys, "ekle", URL)
    kod, veri = jcalistir(fabrika, capsys, "durum")
    assert kod == 0
    assert set(veri) >= {"veritabani", "goc", "sayilar", "kaynak_durumlari",
                         "son_basarili_okuma", "playwright"}
    assert veri["sayilar"] == {"kullanici": 1, "urun": 1, "kaynak": 1, "izleme": 1}
    # Değer ortama bağlı: SQLite testlerinde şema `create_all` ile kurulur
    # (göç kaydı yok → False), CI'ın Postgres işinde veritabanı Alembic ile
    # kurulur (→ True). Sınanan, alanın tutarlı hesaplanması.
    assert veri["goc"]["guncel"] is (veri["goc"]["mevcut"] == veri["goc"]["bas"])
    assert veri["goc"]["bas"]
    assert isinstance(veri["playwright"], bool)

    kod, out, _ = calistir(fabrika, capsys, "durum")
    assert kod == 0 and "Göç sürümü" in out


@pytest.mark.parametrize(("sunucu", "beklenen", "satir"),
                         [("smtp.ornek.com", True, "E-posta gönderimi: açık"),
                          ("", False, "E-posta gönderimi: KAPALI")])
def test_durum_eposta_gonderimini_gosterir(fabrika, capsys, monkeypatch,
                                           sunucu, beklenen, satir):
    """Kendi sunucusunu kuran kişi "neden e-posta gelmedi"yi buradan görür."""
    from keepmoney.ayarlar import ayarlar

    monkeypatch.setenv("KEEPMONEY_SMTP_SUNUCU", sunucu)
    ayarlar.cache_clear()
    try:
        kod, veri = jcalistir(fabrika, capsys, "durum")
        assert kod == 0 and veri["eposta_gonderimi"] is beklenen
        # Sunucu adı JSON'a sızmaz; yalnızca boolean.
        assert "smtp.ornek.com" not in json.dumps(veri)

        kod, out, _ = calistir(fabrika, capsys, "durum")
        assert kod == 0 and satir in out
    finally:
        ayarlar.cache_clear()


def test_durum_parolayi_maskeler(motor, capsys, monkeypatch):
    assert "gizli123" not in cli.maskeli_url("postgresql+psycopg://ben:gizli123@db:5432/km")

    # Oturumun bağlandığı adres parolalı görünsün — sorgular yine bellek içi motorda.
    from sqlalchemy.engine import make_url
    sahte = make_url("postgresql+psycopg://ben:gizli123@db:5432/km")
    monkeypatch.setattr(motor, "url", sahte)
    kod, out, _ = calistir(sessionmaker(bind=motor), capsys, "durum", "--json")
    veri = json.loads(out)
    assert kod == 0 and "gizli123" not in out
    assert veri["veritabani"] == "postgresql+psycopg://ben:***@db:5432/km"


def test_durum_tek_hesapta_fiyati_eski_urun_dolu(fabrika, db, capsys, monkeypatch):
    """`son_basarili_okuma` servisten gelir ve eski sorguyla AYNI değerdir
    (fiyatlı en yeni okuma; fiyatsız stokta-yok satırı sayılmaz)."""
    from datetime import timedelta

    from keepmoney.models import PriceReading
    from keepmoney.zaman import utc_simdi

    monkeypatch.delenv(cli.EPOSTA_ORTAM, raising=False)
    u = kullanici(db)
    _fiyatli_izleme(db, u, "https://magaza.com/eski", 10)
    taze = _fiyatli_izleme(db, u, "https://magaza.com/taze", 2)
    w = db.get(Watch, taze)
    db.add(PriceReading(product_id=w.product_id,
                        source_id=w.product.sources[0].id, fiyat=None,
                        stokta_var=False, ts=utc_simdi()))
    db.commit()
    beklenen = (db.query(PriceReading.ts).filter(PriceReading.fiyat.isnot(None))
                .order_by(PriceReading.ts.desc()).first()[0])
    assert beklenen < utc_simdi() - timedelta(days=1)

    kod, veri = jcalistir(fabrika, capsys, "durum")
    assert kod == 0
    assert veri["son_basarili_okuma"] == beklenen.isoformat()
    assert veri["fiyati_eski_urun"] == 1

    kod, out, _ = calistir(fabrika, capsys, "durum")
    assert kod == 0 and "Fiyatı 7 günden eski ürün: 1" in out


def test_durum_hesap_belirsizken_fiyati_eski_urun_yok_hata_yok(
        fabrika, db, capsys, monkeypatch):
    monkeypatch.delenv(cli.EPOSTA_ORTAM, raising=False)
    a = kullanici(db, "a@x.com")
    b = kullanici(db, "b@x.com")
    _fiyatli_izleme(db, a, "https://magaza.com/a-eski", 10)
    _fiyatli_izleme(db, b, "https://magaza.com/b-eski", 20)
    _fiyatli_izleme(db, b, "https://magaza.com/b-eski-2", 30)

    kod, veri = jcalistir(fabrika, capsys, "durum")
    assert kod == 0
    assert veri["fiyati_eski_urun"] is None
    assert veri["son_basarili_okuma"]
    kod, out, _ = calistir(fabrika, capsys, "durum")
    assert kod == 0 and "günden eski ürün" not in out

    # --eposta ile o hesabın sayısı; bilinmeyen adres de hata değil.
    assert jcalistir(fabrika, capsys, "durum", "--eposta", "b@x.com")[1][
        "fiyati_eski_urun"] == 2
    kod, veri = jcalistir(fabrika, capsys, "durum", "--eposta", "yok@x.com")
    assert kod == 0 and veri["fiyati_eski_urun"] is None


# ─────────────────────────── genel ───────────────────────────

def test_yardim_ve_kullanim_hatasi(capsys):
    assert cli.main(["--help"]) == 0
    assert cli.main([]) == 2
    assert cli.main(["detay", "abc"]) == 2


# ── Set komutları ────────────────────────────────────────────────

def _iki_izleme(fabrika, capsys):
    _, a = jcalistir(fabrika, capsys, "ekle", URL)
    _, b = jcalistir(fabrika, capsys, "ekle", URL.replace("/urun", "/baska-urun"))
    return a["id"], b["id"]


def test_set_olustur_uyeleriyle_kurar(fabrika, db, capsys):
    kullanici(db)
    a, b = _iki_izleme(fabrika, capsys)
    kod, veri = jcalistir(fabrika, capsys, "set-olustur", "Masa + monitör",
                          "--butce", "60.000", "--izleme", str(a), str(b), "999")
    assert kod == 0
    assert veri["ad"] == "Masa + monitör" and veri["hedef_butce"] == 60000.0
    assert veri["eklendi"] == [a, b]
    assert veri["atlandi"] == [{"id": 999, "sebep": "bulunamadi"}]
    assert veri["uye_sayisi"] == 2

    kod, setler = jcalistir(fabrika, capsys, "setler")
    assert [s["ad"] for s in setler] == ["Masa + monitör"]


def test_set_ekle_cikar_ve_sil_izlemeleri_silmez(fabrika, db, capsys):
    kullanici(db)
    a, b = _iki_izleme(fabrika, capsys)
    _, s = jcalistir(fabrika, capsys, "set-olustur", "Deneme")
    sid = str(s["id"])

    kod, veri = jcalistir(fabrika, capsys, "set-ekle", sid, str(a), str(b), str(a))
    assert kod == 0 and veri["eklendi"] == [a, b]
    assert veri["atlandi"] == [{"id": a, "sebep": "zaten_uye"}]

    kod, veri = jcalistir(fabrika, capsys, "set-cikar", sid, str(a), "999")
    assert kod == 0
    assert veri["cikarildi"] == [a] and veri["uye_degil"] == [999]
    assert veri["uye_sayisi"] == 1

    kod, veri = jcalistir(fabrika, capsys, "set-sil", sid, "--evet")
    assert (kod, veri) == (0, {"silindi": s["id"]})
    assert jcalistir(fabrika, capsys, "setler") == (0, [])
    _, liste = jcalistir(fabrika, capsys, "liste")
    assert {w["id"] for w in liste} == {a, b}          # izlemeler duruyor


def test_set_komutlari_hatalari_anlasilir(fabrika, db, capsys, monkeypatch):
    kullanici(db)
    kod, veri = jcalistir(fabrika, capsys, "set-ekle", "42", "1")
    assert kod == 1 and "hata" in veri                  # olmayan set
    kod, veri = jcalistir(fabrika, capsys, "set-olustur", "x" * 61)
    assert kod == 1 and "hata" in veri                  # şema: ad en çok 60

    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    _, s = jcalistir(fabrika, capsys, "set-olustur", "Kalsın")
    kod, veri = jcalistir(fabrika, capsys, "set-sil", str(s["id"]))
    assert kod == 1 and "--evet" in veri["hata"]
    assert len(jcalistir(fabrika, capsys, "setler")[1]) == 1


# ── B2: karsilastir <set_id> ─────────────────────────────────────
# Alanlar `set_svc.karsilastir`ta hesaplanır (bkz. tests/test_setler.py);
# burada yalnızca biçim, sıra, hata yolu ve salt-okurluk sınanır.

_aday_no = {"n": 0}


def _aday(db, u, *, fiyat=None, ad=None, hedef=None, aktif=True, kilitli=False,
          kilitli_fiyat=None, durum="OK", satici_sayisi=None, ikinci_fiyat=None,
          okuma_gun_once=None) -> Watch:
    from datetime import timedelta

    from keepmoney.models import PriceReading
    from keepmoney.zaman import utc_simdi

    _aday_no["n"] += 1
    n = _aday_no["n"]
    simdi = utc_simdi()
    p = Product(ad=ad or f"Monitör {n}", guncel_fiyat=fiyat, son_kontrol=simdi)
    db.add(p)
    db.flush()
    k = Source(product_id=p.id, url=f"https://magaza.com/aday-{n}",
               host="magaza.com", durum=durum, son_kontrol=simdi, son_fiyat=fiyat,
               satici_sayisi=satici_sayisi, ikinci_fiyat=ikinci_fiyat)
    db.add(k)
    db.flush()
    if okuma_gun_once is not None:
        db.add(PriceReading(product_id=p.id, source_id=k.id, fiyat=fiyat,
                            ts=simdi - timedelta(days=okuma_gun_once)))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef, aktif=aktif,
              kilitli=kilitli, kilitli_fiyat=kilitli_fiyat)
    db.add(w)
    db.flush()
    return w


def _uye_satirlari(out: str) -> list[str]:
    return [s for s in out.splitlines() if s.startswith("#")]


def test_karsilastir_metin_dokuz_uye_artan_fiyat(fabrika, db, capsys):
    u = kullanici(db)
    fiyatlar = [9100, 7400, 12500, 8800, 6900, 10400, 7500, 11000, 9900]
    uyeler = [_aday(db, u, fiyat=f, ad=f"Aday {i}") for i, f in enumerate(fiyatlar)]
    s = _set_kur(db, u, *uyeler, ad="Monitör adayları")
    s.hedef_butce = 15000
    db.commit()

    kod, out, _ = calistir(fabrika, capsys, "karsilastir", str(s.id))

    assert kod == 0
    bas = out.splitlines()[0]
    assert "Monitör adayları" in bas and "9 üye" in bas and "15.000,00 TL" in bas
    satirlar = _uye_satirlari(out)
    assert len(satirlar) == 9
    fiyat_sirasi = sorted(range(9), key=lambda i: fiyatlar[i])
    assert satirlar == [f"#{uyeler[i].id}  Aday {i}" for i in fiyat_sirasi]


def test_karsilastir_ikinci_satici_pahali_ifadesi(fabrika, db, capsys):
    u = kullanici(db)
    w = _aday(db, u, fiyat=10000, satici_sayisi=4, ikinci_fiyat=11800)
    esit = _aday(db, u, fiyat=9000, satici_sayisi=2, ikinci_fiyat=9000)
    s = _set_kur(db, u, w, esit)

    out = calistir(fabrika, capsys, "karsilastir", str(s.id))[1]

    assert "4 satıcı, 2. satıcı %18 pahalı" in out
    # Fark 0: ifade yok. (%18 > %10: ilk adayda F6 tek satıcı notu da
    # "daha pahalı" der; sayılan yalnızca "2. satıcı %N pahalı" ifadesi.)
    assert "2 satıcı" in out and out.count("2. satıcı %") == 1


def test_karsilastir_kucuk_ikinci_satici_farki(fabrika, db, capsys):
    """Yuvarlanmış fark ≥ 1 iken yazılır: %0,4 → ifade yok, %0,6 → "%1"."""
    u = kullanici(db)
    az = _aday(db, u, fiyat=10000, satici_sayisi=3, ikinci_fiyat=10040, ad="Az")
    bir = _aday(db, u, fiyat=11000, satici_sayisi=3, ikinci_fiyat=11066, ad="Bir")
    s = _set_kur(db, u, az, bir)

    out = calistir(fabrika, capsys, "karsilastir", str(s.id))[1]
    satirlar = out.splitlines()
    az_detay = satirlar[satirlar.index(f"#{az.id}  Az") + 1]
    bir_detay = satirlar[satirlar.index(f"#{bir.id}  Bir") + 1]

    assert "3 satıcı" in az_detay and "pahalı" not in az_detay
    assert "3 satıcı, 2. satıcı %1 pahalı" in bir_detay


def test_karsilastir_durum_metinleri_web_ile_ayni(fabrika, db, capsys):
    """Metinler arayuz/src/yardimcilar/kaynakDurumu.ts::DURUM_METNI ile aynı
    (T2'den beri tek kaynak `urun.FIYAT_DURUMU_METNI`, web de onu gösterir).
    Bilinmeyen kod ham yazılmaz, "fiyat bilinmiyor" olur (`fiyat_durumu`
    tipli bir kod). Kaynağı OK olup fiyatı olmayan üyede fiyatın yerine ham
    "OK" değil "fiyat bilinmiyor" yazılır."""
    u = kullanici(db)
    beklenen = {"ENGELLI": "bot duvarı", "OLU": "ölü link", "HATA": "okuma hatası",
                "BEKLEMEDE": "bekliyor", "STOKTA_YOK": "stokta yok",
                "YENI_KOD": "fiyat bilinmiyor", "OK": "fiyat bilinmiyor"}
    uyeler = {kod: _aday(db, u, fiyat=None, durum=kod, ad=kod) for kod in beklenen}
    fiyatli = _aday(db, u, fiyat=5000, durum="HATA", ad="Fiyatlı")
    s = _set_kur(db, u, fiyatli, *uyeler.values())

    satirlar = calistir(fabrika, capsys, "karsilastir", str(s.id))[1].splitlines()

    for kod, metin in beklenen.items():
        detay = satirlar[satirlar.index(f"#{uyeler[kod].id}  {kod}") + 1]
        # T3 — fiyatsız üye toplama da girmez; sebep metni ardından gelir.
        assert detay.strip() == f"{metin} · fiyat yok, toplama girmiyor"
    detay = satirlar[satirlar.index(f"#{fiyatli.id}  Fiyatlı") + 1]
    assert "kaynak: okuma hatası" in detay


def test_karsilastir_uzun_ad_kisalir(fabrika, db, capsys):
    u = kullanici(db)
    ad = "LG 27\" IPS 165 Hz QHD Oyuncu Monitörü, HDR10, 1 ms, FreeSync Premium, Pivot"
    w = _aday(db, u, fiyat=10000, ad=ad)
    s = _set_kur(db, u, w)

    satir = _uye_satirlari(calistir(fabrika, capsys, "karsilastir", str(s.id))[1])[0]
    gosterilen = satir.removeprefix(f"#{w.id}  ")

    assert len(gosterilen) == 60 and gosterilen.endswith("…")
    assert ad.startswith(gosterilen[:-1])
    assert not hasattr(cli, "_kirp")             # bot yüzüne bağlı değil


def test_karsilastir_fiyatsiz_uye_sebebiyle_sonda(fabrika, db, capsys):
    u = kullanici(db)
    yok = _aday(db, u, fiyat=None, durum="STOKTA_YOK")
    ucuz = _aday(db, u, fiyat=5000)
    s = _set_kur(db, u, yok, ucuz)

    out = calistir(fabrika, capsys, "karsilastir", str(s.id))[1]

    assert [x.split()[0] for x in _uye_satirlari(out)] == [f"#{ucuz.id}", f"#{yok.id}"]
    assert out.rstrip().splitlines()[-1].strip().startswith("stokta yok")


def test_karsilastir_bayat_fiyat_metni(fabrika, db, capsys):
    u = kullanici(db)
    bayat = _aday(db, u, fiyat=8000, okuma_gun_once=5, ad="Bayat")
    taze = _aday(db, u, fiyat=9000, okuma_gun_once=0, ad="Taze")
    s = _set_kur(db, u, bayat, taze)

    out = calistir(fabrika, capsys, "karsilastir", str(s.id))[1]
    satirlar = out.splitlines()
    bayat_detay = satirlar[satirlar.index(f"#{bayat.id}  Bayat") + 1]
    taze_detay = satirlar[satirlar.index(f"#{taze.id}  Taze") + 1]

    assert "gün önceki fiyat" in bayat_detay
    assert "gün önceki fiyat" not in taze_detay


def test_karsilastir_duraklatilmis_ve_kilitli_isaretleri(fabrika, db, capsys):
    u = kullanici(db)
    durak = _aday(db, u, fiyat=8000, aktif=False, ad="Durak")
    kilit = _aday(db, u, fiyat=12000, kilitli=True, kilitli_fiyat=7000, ad="Kilit")
    s = _set_kur(db, u, durak, kilit)

    out = calistir(fabrika, capsys, "karsilastir", str(s.id))[1]

    assert _uye_satirlari(out) == [f"#{kilit.id}  Kilit  (kilitli)",
                                   f"#{durak.id}  Durak  (duraklatıldı)"]
    assert "7.000,00 TL" in out


def test_karsilastir_hedef_metinleri(fabrika, db, capsys):
    u = kullanici(db)
    ustte = _aday(db, u, fiyat=10000, hedef=9000)
    altta = _aday(db, u, fiyat=8000, hedef=9000)
    s = _set_kur(db, u, ustte, altta)

    out = calistir(fabrika, capsys, "karsilastir", str(s.id))[1]

    assert "hedefe 1.000,00 TL (%11,1) var" in out
    assert "hedef 9.000,00 TL, hedefte" in out


def test_karsilastir_json_servis_alanlari_ve_tarihler(fabrika, db, capsys):
    u = kullanici(db)
    w = _aday(db, u, fiyat=10000, hedef=9000, satici_sayisi=4, ikinci_fiyat=11800,
              okuma_gun_once=3)
    s = _set_kur(db, u, w)

    kod, veri = jcalistir(fabrika, capsys, "karsilastir", str(s.id))

    assert kod == 0
    assert set(veri) == {"id", "ad", "hedef_butce", "uye_sayisi", "uyeler"}
    r = veri["uyeler"][0]
    for alan in ("izleme_id", "urun_id", "fiyat", "toplama_girer", "kaynak_durumu",
                 "fiyat_yok_sebebi", "satici_sayisi", "ikinci_fiyat",
                 "ikinci_fark_yuzde", "hedefe_uzaklik_tl", "hedefe_uzaklik_yuzde",
                 "fiyat_ts", "fiyat_bayat_gun", "son_kontrol"):
        assert alan in r
    assert r["ikinci_fark_yuzde"] == 18.0
    assert isinstance(r["fiyat_ts"], str) and isinstance(r["son_kontrol"], str)
    datetime.fromisoformat(r["fiyat_ts"])
    datetime.fromisoformat(r["son_kontrol"])


def test_karsilastir_baskasinin_ve_olmayan_set_ayni_hata(fabrika, db, capsys):
    sahip = kullanici(db)
    kullanici(db, "b@x.com")
    s = _set_kur(db, sahip, _aday(db, sahip, fiyat=5000))

    beklenen = jcalistir(fabrika, capsys, "set-ekle", "999", "1", "--eposta", "b@x.com")
    assert beklenen[0] == 1
    for sid in (str(s.id), "999"):
        assert jcalistir(fabrika, capsys, "karsilastir", sid,
                         "--eposta", "b@x.com") == beklenen
    kod, out, err = calistir(fabrika, capsys, "karsilastir", str(s.id),
                             "--eposta", "b@x.com")
    assert kod == 1 and out == "" and err.startswith("Hata:")


def test_karsilastir_salt_okur_yedek_almaz(fabrika, db, capsys, monkeypatch):
    assert "karsilastir" not in cli.YAZAN_KOMUTLAR

    def patlat(url):
        raise AssertionError("salt-okur komut yedek almamalı")

    monkeypatch.setattr(cli, "gunluk_yedek", patlat)
    u = kullanici(db)
    s = _set_kur(db, u, _aday(db, u, fiyat=5000))
    assert calistir(fabrika, capsys, "karsilastir", str(s.id))[0] == 0


# ── Otomatik günlük yedek ────────────────────────────────────────
# Geçici DOSYA veritabanı: yedek onun yanındaki `yedekler/` klasörüne düşer.
# Bellek içi veritabanıyla koşan yukarıdaki testlerde yedek `atlandi` olur;
# hiçbir test depo kökündeki `data/` klasörüne yazmaz.

@pytest.fixture
def dosya_fabrika(tmp_path):
    from sqlalchemy import create_engine

    from keepmoney.db import Base

    m = create_engine(f"sqlite:///{tmp_path / 'km.sqlite'}", future=True)
    Base.metadata.create_all(m)
    yield sessionmaker(bind=m)
    m.dispose()


def _yedekler(tmp_path) -> list[str]:
    klasor = tmp_path / "yedekler"
    return sorted(p.name for p in klasor.iterdir()) if klasor.is_dir() else []


def test_yazan_komut_yedek_alir(dosya_fabrika, tmp_path, capsys):
    with dosya_fabrika() as s:
        kullanici(s)
    assert jcalistir(dosya_fabrika, capsys, "liste") == (0, [])
    assert _yedekler(tmp_path) == []                    # salt-okur: yedek yok

    kod, veri = jcalistir(dosya_fabrika, capsys, "ekle", URL)
    assert kod == 0 and veri["id"]
    from keepmoney.zaman import tr_bugun
    assert _yedekler(tmp_path) == [f"km-{tr_bugun().isoformat()}.sqlite"]   # ad veritabanından


def test_yedek_hatasi_komutu_ve_jsonu_bozmaz(fabrika, db, capsys, monkeypatch):
    from keepmoney.yedek import YedekSonucu

    monkeypatch.setattr(cli, "gunluk_yedek",
                        lambda url: YedekSonucu("hata", sebep="disk dolu"))
    kullanici(db)
    kod, out, err = calistir(fabrika, capsys, "ekle", URL, "--json")
    assert kod == 0
    assert json.loads(out)["urun"]["ad"]                # stdout tek geçerli belge
    assert "disk dolu" in err and len(err.strip().splitlines()) == 1


def test_salt_okur_komut_yedek_cagirmaz(fabrika, db, capsys, monkeypatch):
    def patlat(url):
        raise AssertionError("salt-okur komut yedek almamalı")

    monkeypatch.setattr(cli, "gunluk_yedek", patlat)
    kullanici(db)
    for komut in (["liste"], ["firsatlar"], ["setler"], ["uyarilar"], ["durum"],
                  ["detay", "1"]):
        calistir(fabrika, capsys, *komut, "--json")


def test_durum_son_yedek(dosya_fabrika, fabrika, capsys):
    kod, veri = jcalistir(fabrika, capsys, "durum")      # bellek içi → yedek yok
    assert kod == 0 and veri["son_yedek"] is None

    with dosya_fabrika() as s:
        kullanici(s)
    jcalistir(dosya_fabrika, capsys, "ekle", URL)
    kod, veri = jcalistir(dosya_fabrika, capsys, "durum")
    from keepmoney.zaman import tr_bugun
    assert kod == 0 and veri["son_yedek"] == tr_bugun().isoformat()

    kod, out, _ = calistir(dosya_fabrika, capsys, "durum")
    assert kod == 0 and f"Son yedek: {tr_bugun():%d.%m.%Y}" in out


# ── A2: tara --set, duraklat / surdur ────────────────────────────

BASKA = "https://magaza.com/baska"
UCUNCU = "https://magaza.com/ucuncu"


def _set_kur(db, u, *izlemeler, ad="Masa"):
    s = WatchSet(user_id=u.id, ad=ad)
    s.watches.extend(izlemeler)
    db.add(s)
    db.commit()
    return s


def test_tara_set_yalnizca_uyelerin_urunlerini_okur(fabrika, db, capsys, gunduz_gercek_telegram_kapali):
    u = kullanici(db)
    uye1 = _taranabilir(db, u)
    uye2 = _taranabilir(db, u, url=BASKA, hedef=None)
    _taranabilir(db, u, url=UCUNCU)                     # set dışı: taranmamalı
    s = _set_kur(db, u, uye1, uye2)
    _kirala(db, uye2.product_id)                        # izleme_idler set üyesinde de dolu
    cekici = KapanirSahteCekici({URL: urun_sayfasi("50000"), BASKA: urun_sayfasi("100")})

    kod, veri = jcalistir(fabrika, capsys, "tara", "--set", str(s.id), cekici=cekici)

    assert kod == 0
    assert cekici.cagrilar == [URL]
    assert veri["taranan_urun"] == 1
    assert veri["kirada"] == [{"urun_id": uye2.product_id, "ad": "Test",
                               "izleme_idler": [uye2.id]}]
    assert cekici.kapandi


def test_tara_set_ve_izleme_birlesimi_urunu_bir_kez_tarar(fabrika, db, capsys,
                                                          gunduz_gercek_telegram_kapali):
    u = kullanici(db)
    uye = _taranabilir(db, u)
    # İkinci ürün BAŞKA mağazada: aynı hosta iki istek gerçek hız sınırlayıcının
    # 25 saniyelik aralığını bekletiyordu (test ~39 sn sürüyordu).
    diger = "https://diger-magaza.com/urun"
    tek = _taranabilir(db, u, url=diger, host="diger-magaza.com")
    _taranabilir(db, u, url=UCUNCU)
    s = _set_kur(db, u, uye)
    cekici = KapanirSahteCekici({URL: urun_sayfasi("50000"), diger: urun_sayfasi("100")})

    kod, veri = jcalistir(fabrika, capsys, "tara", "--izleme", str(uye.id), str(tek.id),
                          "--set", str(s.id), cekici=cekici)

    assert kod == 0 and veri["taranan_urun"] == 2
    assert sorted(cekici.cagrilar) == sorted([URL, diger])     # her ürün bir kez


def test_tara_set_baskasinin_seti_ya_da_olmayan_set_cikis_1(fabrika, db, capsys):
    kullanici(db, "a@x.com")
    b = kullanici(db, "b@x.com")
    s = _set_kur(db, b, _taranabilir(db, b))
    cekici = KapanirSahteCekici({URL: urun_sayfasi("50000")})

    for set_id in (s.id, 999):
        kod, veri = jcalistir(fabrika, capsys, "tara", "--set", str(set_id),
                              "--eposta", "a@x.com", cekici=cekici)
        assert kod == 1 and "hata" in veri
    assert cekici.cagrilar == []


def test_tara_izleme_duraklatilmis_izlemenin_urununu_okur_uyari_uretmez(
        fabrika, db, capsys, gunduz_gercek_telegram_kapali):
    """Açık istek seçim süzgecinden geçmez; duraklatma yalnızca uyarıyı keser."""
    u = kullanici(db)
    w = _taranabilir(db, u)                             # hedef 60.000 > fiyat
    w.aktif = False
    db.commit()
    cekici = KapanirSahteCekici({URL: urun_sayfasi("50000")})

    kod, veri = jcalistir(fabrika, capsys, "tara", "--izleme", str(w.id), cekici=cekici)

    assert kod == 0 and veri["taranan_urun"] == 1
    assert cekici.cagrilar == [URL]
    assert veri["uretilen_uyari"] == 0
    assert db.query(Alert).count() == 0


def test_duraklat_surdur_durumu_degistirir_json_ayni_anahtarlar(fabrika, db, capsys):
    u = kullanici(db)
    a, b = _taranabilir(db, u), _taranabilir(db, u, url=BASKA)

    kod, duraklatilan = jcalistir(fabrika, capsys, "duraklat", str(a.id), str(b.id))
    assert kod == 0
    assert [(d["id"], d["aktif"]) for d in duraklatilan] == [(a.id, False), (b.id, False)]
    db.expire_all()
    assert not db.get(Watch, a.id).aktif and not db.get(Watch, b.id).aktif

    # Zaten duraklatılmışı duraklatmak hata değil.
    assert jcalistir(fabrika, capsys, "duraklat", str(a.id))[0] == 0

    kod, surdurulen = jcalistir(fabrika, capsys, "surdur", str(a.id))
    assert kod == 0 and [(d["id"], d["aktif"]) for d in surdurulen] == [(a.id, True)]
    db.expire_all()
    assert db.get(Watch, a.id).aktif and not db.get(Watch, b.id).aktif

    # İki komut aynı gösterimi verir — `hedef` ile de aynı.
    _, hedef = jcalistir(fabrika, capsys, "hedef", str(a.id), "50.000")
    assert set(duraklatilan[0]) == set(surdurulen[0]) == set(hedef)


def test_duraklat_duz_metin_not_ve_liste_isareti(fabrika, db, capsys):
    u = kullanici(db)
    w = _taranabilir(db, u)

    kod, out, _ = calistir(fabrika, capsys, "duraklat", str(w.id))
    assert kod == 0
    assert f"#{w.id} Test: duraklatıldı" in out and "taranmaz" in out

    _, out, _ = calistir(fabrika, capsys, "liste")
    assert "(duraklatıldı)" in out

    kod, out, _ = calistir(fabrika, capsys, "surdur", str(w.id))
    assert kod == 0 and f"#{w.id} Test: aktif" in out
    _, out, _ = calistir(fabrika, capsys, "liste")
    assert "duraklatıldı" not in out


def test_duraklat_bilinmeyen_id_varken_hicbiri_degismez(fabrika, db, capsys):
    u = kullanici(db)
    w = _taranabilir(db, u)
    for komut in ("duraklat", "surdur"):
        kod, veri = jcalistir(fabrika, capsys, komut, str(w.id), "999")
        assert kod == 1 and "hata" in veri
    db.expire_all()
    assert db.get(Watch, w.id).aktif is True

    w.aktif = False
    db.commit()
    kod, _ = jcalistir(fabrika, capsys, "surdur", str(w.id), "999")
    assert kod == 1
    db.expire_all()
    assert db.get(Watch, w.id).aktif is False


def test_duraklat_baskasinin_izlemesini_reddeder(fabrika, db, capsys):
    a = kullanici(db, "a@x.com")
    b = kullanici(db, "b@x.com")
    kendi = _taranabilir(db, a)
    baskasinin = _taranabilir(db, b, url=BASKA)

    kod, veri = jcalistir(fabrika, capsys, "duraklat", str(kendi.id), str(baskasinin.id),
                          "--eposta", "a@x.com")
    assert kod == 1 and "hata" in veri
    db.expire_all()
    assert db.get(Watch, kendi.id).aktif is True
    assert db.get(Watch, baskasinin.id).aktif is True


def test_duraklat_ve_surdur_veri_yazan_komut_sayilir():
    assert {"duraklat", "surdur"} <= cli.YAZAN_KOMUTLAR


def test_duraklat_sonrasi_urun_taranacaklarda_yok(fabrika, db, capsys):
    from keepmoney.worker import Tarayici

    u = kullanici(db)
    w = _taranabilir(db, u)
    t = Tarayici(db, SahteCekici())
    assert w.product_id in [p.id for p in t.taranacak_urunler()]

    assert jcalistir(fabrika, capsys, "duraklat", str(w.id))[0] == 0
    db.expire_all()
    assert w.product_id not in [p.id for p in t.taranacak_urunler()]

    assert jcalistir(fabrika, capsys, "surdur", str(w.id))[0] == 0
    db.expire_all()
    assert w.product_id in [p.id for p in t.taranacak_urunler()]
