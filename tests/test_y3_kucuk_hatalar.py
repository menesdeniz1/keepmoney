"""Y3 — küçük hatalar: eksi tutar ve kilitli izlemeye KAYNAK_BOZUK.

Kişisel veri dökümündeki `kilitli_fiyat`/`kilit_ts`/`ek_maliyet` alanları H3'te
eklendi; testi `test_duzeltme_servis.py`'de
(`test_kvkk_disa_aktarim_kilit_ek_maliyet_ve_susturma_alanlari`).

Bellek içi veritabanı, ağ yok."""
import json

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, fiyat
from keepmoney.ayikla import fiyat_ayikla
from keepmoney.cekici import Cekim
from keepmoney.fiyat import parse_tl
from keepmoney.models import Alert, Product, Source, User, Watch
from keepmoney.throttle import HostThrottle
from keepmoney.uyari_uretimi import BOZUK_HATA_ESIGI
from keepmoney.worker import Tarayici
from keepmoney.zaman import utc_simdi

URL = "https://magaza.com/urun-123"


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


@pytest.fixture
def db_uretim(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


# ───────────── Madde 1: eksi tutar ─────────────


def calistir(fabrika, capsys, *argv):
    kod = cli.main(list(argv), oturum_fabrikasi=fabrika)
    c = capsys.readouterr()
    return kod, c.out, c.err


@pytest.fixture
def izleme(fabrika, db, capsys):
    """Hedefi 1000, ek maliyeti 50 olan kilitsiz izleme (CLI ile eklenir)."""
    db.add(User(email="a@x.com", password_hash="x"))
    db.commit()
    kod, out, _ = calistir(fabrika, capsys, "ekle", URL, "--hedef", "1000", "--json")
    assert kod == 0
    wid = json.loads(out)["id"]
    assert calistir(fabrika, capsys, "ek-maliyet", str(wid), "50")[0] == 0
    return wid


def _degismedi(db, wid):
    db.expire_all()
    w = db.get(Watch, wid)
    assert (w.hedef_fiyat, w.ek_maliyet) == (1000, 50)
    assert not w.kilitli and w.kilitli_fiyat is None


@pytest.mark.parametrize("komut", ["hedef", "aldim"])
def test_cli_hedef_ve_aldim_eksi_500_hata_verir_veri_degismez(
        fabrika, db, capsys, izleme, komut):
    """Gerçek komut satırı yolu: argv argparse'tan geçer — `-500` seçenek
    sanılmaz, konumsal tutar olarak `_fiyat_coz`'a ulaşır ve reddedilir."""
    kod, out, err = calistir(fabrika, capsys, komut, str(izleme), "-500")
    assert (kod, out) == (2, "")
    assert "sıfırdan büyük" in err and "eksi tutar" in err
    _degismedi(db, izleme)


@pytest.mark.parametrize("komut", ["hedef", "aldim"])
@pytest.mark.parametrize("tutar", ["₺-500", "TL -500", "₺ −45.000,50", "－500"])
def test_cli_onekli_ya_da_unicode_eksi_tutar_reddedilir(
        fabrika, db, capsys, izleme, komut, tutar):
    """Eskiden yalnızca BAŞTAKİ tire bakılıyordu: '₺-500' `parse_tl`'e gidip
    500 olarak yazılıyordu."""
    kod, out, err = calistir(fabrika, capsys, komut, str(izleme), tutar)
    assert (kod, out) == (2, "")
    assert "eksi tutar" in err
    _degismedi(db, izleme)


@pytest.mark.parametrize("tutar", ["−500", "–500", "₺-500", "TL -1.250,50"])
def test_cli_ek_maliyet_unicode_ve_onekli_eksi_tutari_reddeder(
        fabrika, db, capsys, izleme, tutar):
    """`ek-maliyet` yalnızca ASCII baştaki tireyi yakalıyordu: '−500' (Unicode
    eksi) sessizce 500 yazılıyordu. Mesaj ve çıkış kodu ASCII tireyle aynı."""
    kod, out, err = calistir(fabrika, capsys, "ek-maliyet", str(izleme), tutar)
    assert (kod, out) == (1, "")
    assert "Ek maliyet sıfırdan büyük olmalı" in err
    _degismedi(db, izleme)


def test_cli_pozitif_tutarlar_etkilenmez(fabrika, db, capsys, izleme):
    for tutar, beklenen in (("₺45.000,50", 45000.5), ("45000 TL", 45000.0)):
        kod, out, _ = calistir(fabrika, capsys, "hedef", str(izleme), tutar, "--json")
        assert kod == 0 and json.loads(out)["hedef_fiyat"] == beklenen
    kod, out, _ = calistir(fabrika, capsys, "ek-maliyet", str(izleme), "₺1.250,50", "--json")
    assert kod == 0 and json.loads(out)["ek_maliyet"] == 1250.5


@pytest.mark.parametrize("metin", [
    "-500", " -500", "- 500", "−500", "‒500", "–500", "—500", "﹣500", "－500",
    "₺-500", "TL -500", "TL−45.000,50",
])
def test_eksi_tutar_mi_evet(metin):
    assert fiyat.eksi_tutar_mi(metin)


@pytest.mark.parametrize("metin", [
    "500", "45.000,50 TL", "₺500", "45000-", "1.299-1.499", "500 TL - indirim", "",
])
def test_eksi_tutar_mi_hayir(metin):
    assert not fiyat.eksi_tutar_mi(metin)


@pytest.mark.parametrize("metin, beklenen", [
    ("-500 TL", 500.0),               # indirim rozeti
    ("Sepette -500 TL", 500.0),
    ("1.299-1.499 TL", 1499.0),       # tireyle ayrılmış aralık
    ("1.299 TL - 1.499 TL", None),    # iki birimli aday: tahmin yok
    ("2.499,90 TL–", 2499.9),
])
def test_parse_tl_isareti_yorumlamaz_ayiklama_davranisi_ayni(metin, beklenen):
    """Ret `parse_tl`'e değil kullanıcı girdisi sınırına (CLI `_fiyat_coz`)
    kondu: `parse_tl` mağaza sayfasından ayıklamanın da temeli ve bu
    metinlerde bugünkü sonucu sabit kalmalı."""
    assert parse_tl(metin) == beklenen


def test_sayfa_ayiklama_eksi_indirim_metniyle_degismedi():
    html = ('<html><body><span class="price">12.999 TL</span>'
            '<span class="indirim">-500 TL</span></body></html>')
    assert fiyat_ayikla(html) == (12999.0, "secici")
    tek = '<html><body><span class="price">-500 TL</span></body></html>'
    assert fiyat_ayikla(tek) == (500.0, "secici")


# ───────────── Madde 3: kilitli izlemeye KAYNAK_BOZUK yok ─────────────


class _HepHata:
    """Her istekte sunucu hatası: kaynak `BOZUK_HATA_ESIGI` turda bozulur."""

    def cek(self, url, kural=None):
        return Cekim(html=None, http_kodu=500, hata="sahte: sayfa yok")


def _urun(db):
    p = Product(ad="Ekran Kartı", izleyen_sayisi=1, guncel_fiyat=20000.0)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url="https://magaza.com/urun", host="magaza.com"))
    db.commit()
    return p


def _izle(db, p, eposta, *, kilitli):
    u = User(email=eposta, password_hash="x")
    db.add(u)
    db.commit()
    w = Watch(user_id=u.id, product_id=p.id)
    if kilitli:
        w.kilitli, w.kilitli_fiyat, w.kilit_ts = True, 19500.0, utc_simdi()
    db.add(w)
    db.commit()
    return w


def _bozana_kadar_tara(db, p):
    t = Tarayici(db, _HepHata(), HostThrottle(min_gap=0))
    for _ in range(BOZUK_HATA_ESIGI):
        t.urun_tara(p)
    db.commit()


def _bozuk_uyarilari(db):
    return db.query(Alert).filter(Alert.tur == "KAYNAK_BOZUK").all()


def test_kilitli_izlemeye_kaynak_bozuk_uyarisi_gitmez(db_uretim):
    db = db_uretim
    p = _urun(db)
    _izle(db, p, "a@x.com", kilitli=True)
    _bozana_kadar_tara(db, p)
    assert _bozuk_uyarilari(db) == []
    # Bayrak eskisi gibi düşer: kaynak durumu izleyenden bağımsız.
    assert db.query(Source).one().bozuk_uyarildi is True


def test_kilitsiz_izleme_kaynak_bozuk_uyarisini_almaya_devam_eder(db_uretim):
    db = db_uretim
    p = _urun(db)
    w = _izle(db, p, "a@x.com", kilitli=False)
    _bozana_kadar_tara(db, p)
    assert [a.watch_id for a in _bozuk_uyarilari(db)] == [w.id]


def test_ayni_urunde_yalnizca_kilitsiz_izleyen_uyari_alir(db_uretim):
    db = db_uretim
    p = _urun(db)
    _izle(db, p, "kilitli@x.com", kilitli=True)
    kilitsiz = _izle(db, p, "kilitsiz@x.com", kilitli=False)
    _bozana_kadar_tara(db, p)
    uyarilar = _bozuk_uyarilari(db)
    assert [(a.watch_id, a.user_id) for a in uyarilar] == [(kilitsiz.id, kilitsiz.user_id)]
