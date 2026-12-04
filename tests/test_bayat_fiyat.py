"""F3 — bayat fiyat iddia üretmez.

Fiyatlı son okuması `FIYAT_ESKI_GUN` (7) günden eski ürün "hedefte"
sayılmaz, fırsat listesine girmez, set toplamına girmez (kilitli üye hariç).
Kural tek yerde: yaş `servisler/urun.py::fiyat_eski_mi`, "hedefte"
`servisler/izleme.py::hedef_durumu`; web, CLI ve bot yalnızca okur.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import cli
from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import Alert, PriceReading, Product, Source, User, Watch, WatchSet
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import ozet as ozet_svc
from keepmoney.servisler import setler as set_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.throttle import HostThrottle
from keepmoney.worker import Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_worker import SahteCekici, urun_sayfasi

YEDI_GUN = timedelta(days=urun_svc.FIYAT_ESKI_GUN)
TAZE = timedelta(days=1)
ESKI = timedelta(days=8)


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


def _kullanici(db, eposta="a@x.com") -> User:
    u = db.query(User).filter(User.email == eposta).one_or_none()
    if u is None:
        u = User(email=eposta, password_hash="x")
        db.add(u)
        db.commit()
    return u


def _izleme(db, ad, fiyat=900.0, okuma_once=TAZE, hedef=1000.0, simdi=None,
            eposta="a@x.com", sinyal=None, **izleme_alanlari) -> Watch:
    """Ürün + tek kaynak + (isteğe bağlı) `okuma_once` önce fiyatlı okuma +
    izleme. `okuma_once=None`: fiyatlı okuması hiç olmayan ürün."""
    simdi = simdi or utc_simdi()
    u = _kullanici(db, eposta)
    p = Product(ad=ad, guncel_fiyat=fiyat, son_kontrol=simdi, izleyen_sayisi=1,
                sinyal=sinyal, yuzdelik=80 if sinyal else None,
                gecmis_gun=10 if sinyal else None)
    db.add(p)
    db.commit()
    k = Source(product_id=p.id, url=f"https://magaza.com/{p.id}", host="magaza.com",
               durum="OK", son_fiyat=fiyat)
    db.add(k)
    db.commit()
    if okuma_once is not None:
        db.add(PriceReading(source_id=k.id, product_id=p.id, fiyat=fiyat,
                            ts=simdi - okuma_once))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef, **izleme_alanlari)
    db.add(w)
    db.commit()
    return w


def _saati_sabitle(monkeypatch, an: datetime) -> None:
    monkeypatch.setattr(urun_svc, "utc_simdi", lambda: an)


# ─────────────────────────── yaş sınırı ───────────────────────────

def test_sinir_tam_yedi_gun_taze_bir_dakika_fazlasi_eski():
    an = datetime(2026, 12, 3, 12, 0)
    assert urun_svc.fiyat_eski_mi(an - YEDI_GUN, an) is False
    assert urun_svc.fiyat_eski_mi(an - YEDI_GUN - timedelta(minutes=1), an) is True
    assert urun_svc.fiyat_eski_mi(None, an) is False       # okuması yok


def test_eski_urunler_tazelik_ozetindeki_sayimla_ayni(db, monkeypatch):
    an = utc_simdi()
    _saati_sabitle(monkeypatch, an)
    izlemeler = {
        "tam7": _izleme(db, "tam7", okuma_once=YEDI_GUN, simdi=an),
        "7+1dk": _izleme(db, "7+1dk", okuma_once=YEDI_GUN + timedelta(minutes=1),
                         simdi=an),
        "30gun": _izleme(db, "30gun", okuma_once=timedelta(days=30), simdi=an),
        "taze": _izleme(db, "taze", okuma_once=TAZE, simdi=an),
        "okumasiz": _izleme(db, "okumasiz", okuma_once=None, simdi=an),
    }
    urun_svc.fiyat_yasini_isle(db, (w.product for w in izlemeler.values()))
    eski = {ad for ad, w in izlemeler.items() if urun_svc.fiyati_eski_mi(w.product)}

    assert eski == {"7+1dk", "30gun"}
    ozet = urun_svc.tazelik_ozeti(db, _kullanici(db))
    assert ozet["fiyati_eski_urun"] == len(eski)


# ─────────────────────────── hedefte ───────────────────────────

def test_hedefte_servis_kurali(db):
    taze = _izleme(db, "taze", okuma_once=TAZE)
    eski = _izleme(db, "eski", okuma_once=ESKI)
    uzak = _izleme(db, "uzak", fiyat=1200.0, okuma_once=ESKI)
    hedefsiz = _izleme(db, "hedefsiz", okuma_once=TAZE, hedef=None)
    izleme_svc.izlemeleri_isle(db, [taze, eski, uzak, hedefsiz])

    assert [izleme_svc.hedef_durumu(w) for w in (taze, eski, uzak, hedefsiz)] == [
        "hedefte", "eski", "uzak", None]
    assert izleme_svc.hedefte_mi(taze) is True
    assert izleme_svc.hedefte_mi(eski) is False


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


def _api_girisi(istemci) -> dict:
    eposta, parola = "api@ornek.com", "parola1234"
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": parola})
    y = istemci.post("/api/auth/giris", json={"eposta": eposta, "parola": parola})
    return {"Authorization": f"Bearer {y.json()['erisim_tokeni']}"}


def test_api_hedefte_alani_eski_fiyatta_yanlis(istemci, db):
    b = _api_girisi(istemci)
    taze = _izleme(db, "taze", okuma_once=TAZE, eposta="api@ornek.com").id
    eski = _izleme(db, "eski", okuma_once=ESKI, eposta="api@ornek.com").id

    liste = {k["id"]: k for k in istemci.get("/api/izlemeler", headers=b).json()}
    assert (liste[taze]["hedefte"], liste[taze]["eski_fiyatla_hedef_alti"]) == (True, False)
    assert (liste[eski]["hedefte"], liste[eski]["eski_fiyatla_hedef_alti"]) == (False, True)

    assert istemci.get(f"/api/izlemeler/{taze}", headers=b).json()["hedefte"] is True
    assert istemci.get(f"/api/izlemeler/{eski}", headers=b).json()["hedefte"] is False

    y = istemci.patch(f"/api/izlemeler/{eski}", headers=b, json={"hedef_fiyat": 950})
    assert y.status_code == 200
    assert y.json()["hedefte"] is False


def test_api_detay_eski_fiyatla_hedef_alti_alanini_doldurur(istemci, db):
    """Detay ucu iki alanı da tek `hedef_durumu`ndan doldurur (CLI `detay`
    gibi); eskiden yalnızca `hedefte` doluyordu, diğeri varsayılan False'a
    düşüyordu."""
    b = _api_girisi(istemci)
    taze = _izleme(db, "taze", okuma_once=TAZE, eposta="api@ornek.com").id
    eski = _izleme(db, "eski", okuma_once=ESKI, eposta="api@ornek.com").id
    uzak = _izleme(db, "uzak", fiyat=1200.0, okuma_once=ESKI, eposta="api@ornek.com").id

    def alanlar(izleme_id):
        d = istemci.get(f"/api/izlemeler/{izleme_id}", headers=b).json()
        return d["hedefte"], d["eski_fiyatla_hedef_alti"]

    assert alanlar(eski) == (False, True)
    assert alanlar(taze) == (True, False)
    assert alanlar(uzak) == (False, False)


def _cli(fabrika, capsys, *argv):
    kod = cli.main(list(argv), oturum_fabrikasi=fabrika)
    return kod, capsys.readouterr().out


def test_cli_liste_ve_detay_eski_fiyatta_hedefte_demez(fabrika, db, capsys):
    taze = _izleme(db, "Taze Ürün", okuma_once=TAZE).id
    eski = _izleme(db, "Eski Ürün", okuma_once=ESKI).id

    kod, out = _cli(fabrika, capsys, "liste", "--json")
    assert kod == 0
    veri = {d["id"]: d for d in json.loads(out)}
    assert veri[taze]["hedefte"] is True
    assert veri[eski]["hedefte"] is False
    assert veri[eski]["eski_fiyatla_hedef_alti"] is True

    _, metin = _cli(fabrika, capsys, "liste")
    taze_satiri = metin.split("Taze Ürün")[1].split("#")[0]
    eski_satiri = metin.split("Eski Ürün")[1].split("#")[0]
    assert "(hedefte)" in taze_satiri
    assert "(hedefte)" not in eski_satiri
    assert "(fiyat eski, hedefte sayılmadı)" in eski_satiri

    _, detay = _cli(fabrika, capsys, "detay", str(eski), "--json")
    assert json.loads(detay)["hedefte"] is False
    _, detay_metni = _cli(fabrika, capsys, "detay", str(eski))
    assert "(fiyat eski, hedefte sayılmadı)" in detay_metni
    _, detay_metni = _cli(fabrika, capsys, "detay", str(taze))
    assert "(hedefte)" in detay_metni


def test_bot_liste_durum_ve_kart_eski_fiyatta_hedefte_demez(db):
    _izleme(db, "A eski", okuma_once=ESKI)
    _izleme(db, "B uzak", fiyat=1500.0, okuma_once=TAZE)
    c_taze = _izleme(db, "C taze", okuma_once=TAZE)
    izlemeler = izleme_svc.izlemeler(db, _kullanici(db))

    liste = kartlar.liste_metni(izlemeler)
    satirlar = [s for s in liste.splitlines() if s.startswith("• ")]
    # Hedefte olan (yalnızca taze) başta; eski ürün adıyla sıralanır.
    # T2 — okuma dün (`TAZE`): yaş metni servisten durumun yanına eklenir.
    assert satirlar[0] == f"• #{c_taze.id} C taze — *900,00 TL* 🎯 · 1 gün önceki fiyat"
    eski_satiri = next(s for s in satirlar if "A eski" in s)
    assert "🎯" not in eski_satiri
    assert "🕰 fiyat eski · " in eski_satiri
    assert eski_satiri.count("fiyat eski") == 1     # hedef kısmı söyledi, tekrar yok

    assert "Hedefte: 1\n" in kartlar.durum_metni(ozet_svc.izlemelerden_ozet(izlemeler))

    eski = next(w for w in izlemeler if w.product.ad == "A eski")
    kart = kartlar.urun_karti(eski, None, "yorum")
    assert "HEDEFTE" not in kart
    assert "🎯 Hedefin: 1.000,00 TL — fiyat eski, hedefte sayılmadı" in kart
    taze = next(w for w in izlemeler if w.product.ad == "C taze")
    assert "— HEDEFTE ✅" in kartlar.urun_karti(taze, None, "yorum")


class _SahteMesaj:
    """`hedef_yaniti`nın kullandığı kadar `Message`: yanıt verilen soru,
    metin, sohbet ve `answer` (gönderilen metinler kaydedilir)."""

    def __init__(self, izleme_id: int, metin: str, chat_id: str = "77"):
        from types import SimpleNamespace

        self.text = metin
        self.chat = SimpleNamespace(id=chat_id)
        self.reply_to_message = SimpleNamespace(
            text=kartlar.hedef_iste_metni(izleme_id))
        self.cevaplar: list[str] = []

    async def answer(self, text, **_):
        self.cevaplar.append(text)


async def _hedef_yaz(motor, monkeypatch, izleme_id: int, hedef: str) -> str:
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))
    mesaj = _SahteMesaj(izleme_id, hedef)
    await uygulama.hedef_yaniti(mesaj)
    assert len(mesaj.cevaplar) == 1
    return mesaj.cevaplar[0]


def _bot_kullanicisi(db) -> None:
    u = _kullanici(db)
    u.telegram_chat_id = "77"
    db.commit()


async def test_bot_hedef_yaniti_eski_fiyatta_hedefte_demez(motor, db, monkeypatch):
    """Handler yolundan: `izleme_getir` yaşı işlemez; handler işlemeseydi
    karar `FiyatYasiBilinmiyor` ile çökerdi. Eski fiyatla kartın sözcükleri."""
    _bot_kullanicisi(db)
    w = _izleme(db, "Eski Ürün", fiyat=900.0, okuma_once=ESKI, hedef=None)

    metin = await _hedef_yaz(motor, monkeypatch, w.id, "1000")

    assert "HEDEFTE" not in metin
    assert "fiyat eski, hedefte sayılmadı" in metin
    assert "🕰 8 gün önceki fiyat" in metin


async def test_bot_hedef_yaniti_taze_fiyatta_hedefte(motor, db, monkeypatch):
    _bot_kullanicisi(db)
    w = _izleme(db, "Taze Ürün", fiyat=900.0, okuma_once=TAZE, hedef=None)

    metin = await _hedef_yaz(motor, monkeypatch, w.id, "1000")

    assert "Şu an HEDEFTE ✅" in metin
    assert "fiyat eski" not in metin


async def test_bot_hedef_yaniti_hedef_ustunde_eski_fiyatta_yasi_soyler(
        motor, db, monkeypatch):
    """Hedefin üstünde ama bayat: kalan mesafe ve kartdaki gibi fiyatın yaşı."""
    _bot_kullanicisi(db)
    w = _izleme(db, "Uzak Ürün", fiyat=1200.0, okuma_once=ESKI, hedef=None)

    metin = await _hedef_yaz(motor, monkeypatch, w.id, "1000")

    assert "kaldı" in metin
    assert "HEDEFTE" not in metin
    assert "🕰 8 gün önceki fiyat" in metin


# ─────────────────────────── fırsatlar ───────────────────────────

def test_firsatlar_eski_fiyatli_urunu_almaz_taze_okumayla_alir(db):
    w = _izleme(db, "Dipteki", okuma_once=ESKI, sinyal="dip")
    u = _kullanici(db)
    assert izleme_svc.firsatlar(db, u) == []

    db.add(PriceReading(source_id=w.product.sources[0].id, product_id=w.product_id,
                        fiyat=900.0, ts=utc_simdi() - timedelta(hours=2)))
    db.commit()
    assert [f.id for f in izleme_svc.firsatlar(db, u)] == [w.id]


# ─────────────────────────── set toplamı ───────────────────────────

def _set(db, *izlemeler, butce=5000.0) -> WatchSet:
    s = WatchSet(user_id=izlemeler[0].user_id, ad="Set", hedef_butce=butce)
    db.add(s)
    db.commit()
    s.watches.extend(izlemeler)
    db.commit()
    return s


def test_eski_fiyatli_uye_set_toplamina_girmez(db):
    taze = _izleme(db, "taze", okuma_once=TAZE)
    eski = _izleme(db, "eski", okuma_once=ESKI)
    s = _set(db, taze, eski)

    oz = set_svc.ozet(db, s)
    assert oz["hedefte"] is False
    assert oz["eksik_uye"] == 1
    assert oz["toplam"] == 900.0

    satirlar = {r["izleme_id"]: r for r in set_svc.karsilastir(db, s)["uyeler"]}
    assert satirlar[taze.id]["toplama_girer"] is True
    assert satirlar[eski.id]["toplama_girer"] is False
    assert satirlar[eski.id]["hedefte"] is False
    assert satirlar[eski.id]["eski_fiyatla_hedef_alti"] is True


def test_kilitli_uye_eski_okumayla_da_toplama_girer(db):
    taze = _izleme(db, "taze", okuma_once=TAZE)
    kilitli = _izleme(db, "kilitli", okuma_once=ESKI, kilitli=True,
                      kilitli_fiyat=700.0)
    s = _set(db, taze, kilitli)

    oz = set_svc.ozet(db, s)
    assert (oz["hedefte"], oz["eksik_uye"], oz["toplam"]) == (True, 0, 1600.0)
    satir = next(r for r in set_svc.karsilastir(db, s)["uyeler"]
                 if r["izleme_id"] == kilitli.id)
    assert satir["toplama_girer"] is True


def test_set_listesi_eski_uyeyi_eksik_sayar(db):
    s = _set(db, _izleme(db, "taze", okuma_once=TAZE),
             _izleme(db, "eski", okuma_once=ESKI))
    ozetler = [set_svc.ozet(db, st) for st in set_svc.listele(db, _kullanici(db))]
    assert [(o["id"], o["eksik_uye"], o["hedefte"]) for o in ozetler] == [
        (s.id, 1, False)]


# ─────────────────────────── atlanamaz ───────────────────────────

def test_yas_hesaplanmadan_kural_sessizce_taze_saymaz(fabrika, db):
    """Kapı `fiyat_eski` niteliğini ister: yaşı işlemeyen yeni bir yol
    `uye_fiyati` ya da `hedefte_mi` çağırırsa hata alır, eski fiyatı taze
    sanmaz."""
    w_id = _izleme(db, "eski", okuma_once=ESKI).id

    with fabrika() as taze_oturum:                 # nitelikler yazılmamış
        w = taze_oturum.get(Watch, w_id)
        with pytest.raises(urun_svc.FiyatYasiBilinmiyor):
            set_svc.uye_fiyati(w)
        with pytest.raises(urun_svc.FiyatYasiBilinmiyor):
            izleme_svc.hedefte_mi(w)

        urun_svc.fiyat_yasini_isle(taze_oturum, [w.product])
        assert set_svc.uye_fiyati(w) is None
        assert izleme_svc.hedefte_mi(w) is False


def test_izleme_yaniti_hedefte_alanini_servis_doldurmadan_dogrulamaz(db):
    from pydantic import ValidationError

    from keepmoney import semalar

    w = _izleme(db, "taze", okuma_once=TAZE)
    with pytest.raises(ValidationError):
        semalar.IzlemeYaniti.model_validate(w)
    izleme_svc.izlemeleri_isle(db, [w])
    assert semalar.IzlemeYaniti.model_validate(w).hedefte is True


# ─────────────────────────── worker SET_HEDEF ───────────────────────────

def _worker_seti(db, ikinci_okuma_once):
    """İki üyeli set: A bu tur taranacak (sayfası 600), B'nin fiyatlı son
    okuması `ikinci_okuma_once` önce (taranmaz). Bütçe 2000."""
    a = _izleme(db, "A", fiyat=None, okuma_once=None, hedef=None)
    b = _izleme(db, "B", fiyat=900.0, okuma_once=ikinci_okuma_once, hedef=None)
    s = _set(db, a, b, butce=2000.0)
    url = a.product.sources[0].url
    t = Tarayici(db, SahteCekici({url: urun_sayfasi("600")}), HostThrottle(min_gap=0))
    return a, s, t


def test_worker_iki_taze_uyeyle_set_hedef_uretir(db_uretim):
    a, _, t = _worker_seti(db_uretim, TAZE)
    t.urun_tara(a.product)
    db_uretim.commit()
    assert db_uretim.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 1


def test_worker_eski_uyeli_sette_set_hedef_uretmez(db_uretim):
    a, _, t = _worker_seti(db_uretim, ESKI)
    t.urun_tara(a.product)
    db_uretim.commit()
    assert db_uretim.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 0


def test_worker_az_once_taranan_urun_taze_sayilir(db_uretim):
    """Tek üyeli set; ürünün önceki fiyatlı okuması 8 gün önce. Bu tur
    okunan fiyat (oturumda henüz flush edilmemiş olabilir) yaşı tazeler."""
    db = db_uretim
    w = _izleme(db, "Tek", fiyat=900.0, okuma_once=ESKI, hedef=None)
    s = _set(db, w, butce=1000.0)
    url = w.product.sources[0].url
    t = Tarayici(db, SahteCekici({url: urun_sayfasi("800")}), HostThrottle(min_gap=0))

    t.urun_tara(w.product)
    db.commit()

    assert db.query(Alert).filter(Alert.tur == "SET_HEDEF").count() == 1
    assert s.son_bildirim_ts is not None
