"""Y4 — CLI boşlukları: `uyari-okundu`, `uyarilar --izleme/--tur`,
`set-guncelle`, `sustur`, `kaynak-ara`, `kaynak-ekle`.

Kural CLI'da değil servistedir; burada sınanan, komutların doğru servise
bağlandığı, sahiplik süzgecinin işlediği, çıkış kodları ve `kaynak-ara`nın
yalnızca (sahte) çekiciye gidip hiçbir şey yazmadığıdır. Ağ yok.
"""
from datetime import datetime, timedelta
from urllib.parse import quote_plus

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, toplayici
from keepmoney.models import Alert, Product, Source, Watch, WatchSet
from keepmoney.zaman import utc_simdi
from tests.test_cli import calistir, jcalistir, kullanici
from tests.test_worker import SahteCekici

URL = "https://magaza.com/urun-123"


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


def _izleme(db, u, ad="Logitech MX Master 3S", url=URL, **kw) -> Watch:
    p = Product(ad=ad, ad_gecici=False, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url=url, host="magaza.com"))
    w = Watch(user_id=u.id, product_id=p.id, **kw)
    db.add(w)
    db.commit()
    return w


def _uyari(db, u, w, tur="DIP", okundu=False, dakika=0) -> Alert:
    a = Alert(user_id=u.id, watch_id=w.id if w else None, tur=tur, baslik=tur,
              mesaj="m", okundu=okundu,
              created_at=datetime(2026, 12, 1, 10, 0) + timedelta(minutes=dakika))
    db.add(a)
    db.commit()
    return a


def test_y4_komutlari_yazan_komut_kaynak_ara_degil():
    assert {"uyari-okundu", "set-guncelle", "sustur", "kaynak-ekle"} <= cli.YAZAN_KOMUTLAR
    assert "kaynak-ara" not in cli.YAZAN_KOMUTLAR


# ─────────────────────────── uyari-okundu ───────────────────────────

def test_uyari_okundu_isaretler_ve_baskasinin_uyarisi_bulunamaz(fabrika, db, capsys):
    a_k, b_k = kullanici(db, "a@x.com"), kullanici(db, "b@x.com")
    w = _izleme(db, a_k)
    benim = _uyari(db, a_k, w)
    elin = _uyari(db, b_k, None, tur="SET_HEDEF")
    benim_id, elin_id = benim.id, elin.id

    kod, veri = jcalistir(fabrika, capsys, "uyari-okundu", str(benim_id), str(elin_id),
                          "--eposta", "a@x.com")
    assert kod == 0
    assert veri == {"isaretlenen": [benim_id], "bulunamadi": [elin_id]}
    db.expire_all()
    assert db.get(Alert, benim_id).okundu is True
    assert db.get(Alert, elin_id).okundu is False       # başka hesabın uyarısı

    kod, veri = jcalistir(fabrika, capsys, "uyari-okundu", str(elin_id),
                          "--eposta", "a@x.com")
    assert kod == 1 and "Uyarı bulunamadı" in veri["hata"]
    db.expire_all()
    assert db.get(Alert, elin_id).okundu is False


def test_uyari_okundu_hepsi_yalnizca_kendi_hesabi(fabrika, db, capsys):
    a_k, b_k = kullanici(db, "a@x.com"), kullanici(db, "b@x.com")
    w = _izleme(db, a_k)
    _uyari(db, a_k, w)
    _uyari(db, a_k, w, dakika=1)
    elin = _uyari(db, b_k, None, tur="SET_HEDEF")
    elin_id = elin.id

    kod, out, _ = calistir(fabrika, capsys, "uyari-okundu", "--hepsi", "--eposta", "a@x.com")
    assert kod == 0 and "2 uyarı okundu" in out
    db.expire_all()
    assert db.get(Alert, elin_id).okundu is False


def test_uyari_okundu_kimlik_ya_da_hepsi_kullanim_hatasi(fabrika, db, capsys):
    kullanici(db)
    assert calistir(fabrika, capsys, "uyari-okundu")[0] == 2
    assert calistir(fabrika, capsys, "uyari-okundu", "3", "--hepsi")[0] == 2
    assert calistir(fabrika, capsys, "uyari-okundu", "0")[0] == 2


# ─────────────────────────── uyarilar --izleme / --tur ───────────────────────

def test_uyarilar_izleme_ve_tur_suzgeci(fabrika, db, capsys):
    u = kullanici(db)
    w1 = _izleme(db, u)
    w2 = _izleme(db, u, ad="Monitör", url="https://magaza.com/monitor")
    a1 = _uyari(db, u, w1, tur="DIP")
    a2 = _uyari(db, u, w1, tur="HEDEF", dakika=1)
    a3 = _uyari(db, u, w2, tur="DIP", dakika=2)
    a1, a2, a3 = a1.id, a2.id, a3.id

    kod, veri = jcalistir(fabrika, capsys, "uyarilar", "--izleme", str(w1.id))
    assert kod == 0 and [x["id"] for x in veri] == [a2, a1]

    kod, veri = jcalistir(fabrika, capsys, "uyarilar", "--tur", "DIP")
    assert kod == 0 and [x["id"] for x in veri] == [a3, a1]

    kod, veri = jcalistir(fabrika, capsys, "uyarilar", "--tur", "DIP", "HEDEF",
                          "--izleme", str(w1.id))
    assert kod == 0 and [x["id"] for x in veri] == [a2, a1]


def test_uyarilar_baskasinin_izlemesi_bos_gecersiz_tur_kullanim_hatasi(fabrika, db, capsys):
    a_k, _ = kullanici(db, "a@x.com"), kullanici(db, "b@x.com")
    w = _izleme(db, a_k)
    _uyari(db, a_k, w)
    kod, veri = jcalistir(fabrika, capsys, "uyarilar", "--izleme", str(w.id),
                          "--eposta", "b@x.com")
    assert kod == 0 and veri == []
    assert calistir(fabrika, capsys, "uyarilar", "--tur", "YOKTUR",
                    "--eposta", "a@x.com")[0] == 2


# ─────────────────────────── set-guncelle ───────────────────────────

def test_set_guncelle_ad_butce_ve_butce_kaldir(fabrika, db, capsys):
    u = kullanici(db)
    s = WatchSet(user_id=u.id, ad="Masa", hedef_butce=10000.0)
    db.add(s)
    db.commit()
    sid = s.id

    kod, veri = jcalistir(fabrika, capsys, "set-guncelle", str(sid),
                          "--ad", "  Çalışma masası ", "--butce", "12.500,50")
    assert kod == 0
    assert veri["ad"] == "Çalışma masası" and veri["hedef_butce"] == 12500.5

    kod, out, _ = calistir(fabrika, capsys, "set-guncelle", str(sid), "--butce", "yok")
    assert kod == 0 and "Set güncellendi" in out
    db.expire_all()
    s = db.get(WatchSet, sid)
    assert s.hedef_butce is None and s.ad == "Çalışma masası"


def test_set_guncelle_baskasinin_seti_ve_gecersiz_degerler(fabrika, db, capsys):
    a_k, _ = kullanici(db, "a@x.com"), kullanici(db, "b@x.com")
    s = WatchSet(user_id=a_k.id, ad="Masa", hedef_butce=10000.0)
    db.add(s)
    db.commit()
    sid = s.id

    kod, veri = jcalistir(fabrika, capsys, "set-guncelle", str(sid), "--ad", "Benim",
                          "--eposta", "b@x.com")
    assert kod == 1 and veri == {"hata": "Set bulunamadı"}
    # Hiçbir alan yok / eksi bütçe: kullanım hatası. Boş ad: şema (çıkış 1).
    assert calistir(fabrika, capsys, "set-guncelle", str(sid), "--eposta", "a@x.com")[0] == 2
    assert calistir(fabrika, capsys, "set-guncelle", str(sid), "--butce", "-5",
                    "--eposta", "a@x.com")[0] == 2
    assert calistir(fabrika, capsys, "set-guncelle", str(sid), "--ad", "   ",
                    "--eposta", "a@x.com")[0] == 1
    db.expire_all()
    s = db.get(WatchSet, sid)
    assert s.ad == "Masa" and s.hedef_butce == 10000.0


# ─────────────────────────── sustur ───────────────────────────

def test_sustur_gun_ve_kaldir(fabrika, db, capsys):
    u = kullanici(db)
    w = _izleme(db, u)
    wid = w.id
    once = utc_simdi()

    kod, veri = jcalistir(fabrika, capsys, "sustur", str(wid), "7")
    assert kod == 0 and veri["sustur_bitis"] is not None
    db.expire_all()
    bitis = db.get(Watch, wid).sustur_bitis
    assert timedelta(days=7) <= bitis - once < timedelta(days=7, minutes=1)

    kod, out, _ = calistir(fabrika, capsys, "sustur", str(wid), "yok")
    assert kod == 0 and "susturma kaldırıldı" in out
    db.expire_all()
    assert db.get(Watch, wid).sustur_bitis is None


def test_sustur_baskasinin_izlemesi_ve_gecersiz_gun(fabrika, db, capsys):
    a_k, _ = kullanici(db, "a@x.com"), kullanici(db, "b@x.com")
    w = _izleme(db, a_k)
    wid = w.id
    kod, veri = jcalistir(fabrika, capsys, "sustur", str(wid), "7", "--eposta", "b@x.com")
    assert kod == 1 and veri == {"hata": "İzleme bulunamadı"}
    for gun in ("366", "-1", "bir"):
        assert calistir(fabrika, capsys, "sustur", str(wid), gun,
                        "--eposta", "a@x.com")[0] == 2
    db.expire_all()
    assert db.get(Watch, wid).sustur_bitis is None


# ─────────────────────────── kaynak-ara ───────────────────────────

def _arama_url(sorgu: str) -> str:
    return toplayici.ARAMA_URL.format(quote_plus(sorgu))


ARAMA_SAYFASI = (
    '<html><body>'
    '<a href="/mouse/en-ucuz-logitech-mx-master-3s-fiyati,111.html">Logitech MX Master 3S</a>'
    '<a href="/mouse/en-ucuz-logitech-mx-master-3s-b-fiyati,222.html">Logitech MX Master 3S B</a>'
    '</body></html>')


def _sayimlar(db):
    db.expire_all()
    return (db.query(Source).count(), db.query(Product).count(),
            db.query(Watch).count(), db.query(Alert).count())


def test_kaynak_ara_yalnizca_sahte_cekiciye_gider_hicbir_sey_yazmaz(fabrika, db, capsys):
    u = kullanici(db)
    w = _izleme(db, u)
    wid = w.id
    db.expire_all()
    once = _sayimlar(db)
    sonraki_kontrol = db.get(Product, w.product_id).sonraki_kontrol

    cekici = SahteCekici({_arama_url("Logitech MX Master 3S"): ARAMA_SAYFASI})
    kod, veri = jcalistir(fabrika, capsys, "kaynak-ara", str(wid), cekici=cekici)
    assert kod == 0
    assert cekici.cagrilar == [_arama_url("Logitech MX Master 3S")]
    assert veri["sorgu"] == "Logitech MX Master 3S"
    assert [a["url"] for a in veri["adaylar"]] == [
        "https://www.akakce.com/mouse/en-ucuz-logitech-mx-master-3s-fiyati,111.html",
        "https://www.akakce.com/mouse/en-ucuz-logitech-mx-master-3s-b-fiyati,222.html"]
    # Hiçbir şey yazılmadı: aday otomatik bağlanmaz, ürün yeniden sıraya girmez.
    assert _sayimlar(db) == once
    assert db.get(Product, w.product_id).sonraki_kontrol == sonraki_kontrol


def test_kaynak_ara_elle_sorgu_ve_metin(fabrika, db, capsys):
    u = kullanici(db)
    w = _izleme(db, u)
    cekici = SahteCekici({_arama_url("mx master"): ARAMA_SAYFASI})
    kod, out, _ = calistir(fabrika, capsys, "kaynak-ara", str(w.id), "--sorgu", " mx master ",
                           cekici=cekici)
    assert kod == 0 and cekici.cagrilar == [_arama_url("mx master")]
    assert "otomatik bağlanmaz" in out and f"kaynak-ekle {w.id} <url>" in out


def test_kaynak_ara_baskasinin_izlemesi_aga_cikmaz(fabrika, db, capsys):
    a_k, _ = kullanici(db, "a@x.com"), kullanici(db, "b@x.com")
    w = _izleme(db, a_k)
    cekici = SahteCekici({})
    kod, veri = jcalistir(fabrika, capsys, "kaynak-ara", str(w.id), "--eposta", "b@x.com",
                          cekici=cekici)
    assert kod == 1 and veri == {"hata": "İzleme bulunamadı"}
    assert cekici.cagrilar == []


def test_kaynak_ara_toplayiciya_ulasilamazsa_hata_bos_liste_degil(fabrika, db, capsys):
    u = kullanici(db)
    w = _izleme(db, u)
    cekici = SahteCekici({})                 # sayfa yok → 500
    kod, veri = jcalistir(fabrika, capsys, "kaynak-ara", str(w.id), cekici=cekici)
    assert kod == 1 and "ulaşılamıyor" in veri["hata"]
    assert len(cekici.cagrilar) == 1


def test_kaynak_ara_ad_okunmamis_ve_linkten_sorgu_yoksa_sorgu_ister(fabrika, db, capsys):
    u = kullanici(db)
    w = _izleme(db, u, ad="B0BSLHZKB6", url="https://magaza.com/dp/B0BSLHZKB6")
    db.query(Product).filter(Product.id == w.product_id).update({"ad_gecici": True})
    db.commit()
    cekici = SahteCekici({})
    kod, veri = jcalistir(fabrika, capsys, "kaynak-ara", str(w.id), cekici=cekici)
    assert kod == 1 and "--sorgu" in veri["hata"]
    assert cekici.cagrilar == []
    # Sorgu sınır dışı: servisin `GecersizDeger`i (çıkış 1), ağa çıkılmaz.
    kod, veri = jcalistir(fabrika, capsys, "kaynak-ara", str(w.id), "--sorgu", "x",
                          cekici=cekici)
    assert kod == 1 and cekici.cagrilar == []


# ─────────────────────────── kaynak-ekle ───────────────────────────

ADAY = "https://www.akakce.com/mouse/en-ucuz-logitech-mx-master-3s-fiyati,111.html"


def test_kaynak_ekle_secilen_adayi_baglar(fabrika, db, capsys):
    u = kullanici(db)
    w = _izleme(db, u)
    wid, pid = w.id, w.product_id

    kod, veri = jcalistir(fabrika, capsys, "kaynak-ekle", str(wid), ADAY)
    assert kod == 0 and veri["host"] == "akakce.com"
    db.expire_all()
    kaynaklar = db.query(Source).filter(Source.product_id == pid).all()
    # Kanonik biçim serviste (`www.` atılır); CLI yeniden yazmaz.
    assert sorted(k.url for k in kaynaklar) == sorted([URL, veri["url"]])
    assert veri["url"].endswith("en-ucuz-logitech-mx-master-3s-fiyati,111.html")
    assert db.get(Product, pid).sonraki_kontrol is None

    kod, out, _ = calistir(fabrika, capsys, "kaynak-ekle", str(wid), ADAY)
    assert kod == 0 and "zaten" in out
    db.expire_all()
    assert db.query(Source).filter(Source.product_id == pid).count() == 2


def test_kaynak_ekle_sahiplik_ssrf_ve_baska_urune_bagli(fabrika, db, capsys):
    a_k, b_k = kullanici(db, "a@x.com"), kullanici(db, "b@x.com")
    w = _izleme(db, a_k)
    baska = _izleme(db, b_k, ad="Başka", url="https://magaza.com/baska")
    wid, baska_id = w.id, baska.id
    db.expire_all()
    once = _sayimlar(db)

    kod, veri = jcalistir(fabrika, capsys, "kaynak-ekle", str(wid), ADAY,
                          "--eposta", "b@x.com")
    assert kod == 1 and veri == {"hata": "İzleme bulunamadı"}

    kod, veri = jcalistir(fabrika, capsys, "kaynak-ekle", str(wid), "http://127.0.0.1/x",
                          "--eposta", "a@x.com")
    assert kod == 1 and "izlenemez" in veri["hata"]

    kod, veri = jcalistir(fabrika, capsys, "kaynak-ekle", str(baska_id), URL,
                          "--eposta", "b@x.com")
    assert kod == 1 and "başka bir ürüne bağlı" in veri["hata"]

    kod, veri = jcalistir(fabrika, capsys, "kaynak-ekle", str(wid), "ftp://x.com/a",
                          "--eposta", "a@x.com")
    assert kod == 1
    assert _sayimlar(db) == once
