"""E1 — "Aldım" / "Vazgeç"in API ve Telegram botu yüzleri.

Kural servis katmanında (`servisler/izleme.py::aldim`/`vazgec`, kendi
testleri orada); burada yalnızca yüzlerin onu doğru çağırdığı, hataları
doğru koda/iletiye çevirdiği ve yanıtların `kilit_ts`'i taşıdığı sınanır.
Gerçek Telegram'a istek gitmez.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import Product, User, Watch

FIYAT_YOK = "Ürünün güncel fiyatı bilinmiyor; ödediğin fiyatı yaz"


# ─────────────────────────── API ───────────────────────────

@pytest.fixture
def oturum_fabrikasi(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def istemci(oturum_fabrikasi):
    app = uygulama_olustur()

    def test_db():
        db = oturum_fabrikasi()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(oturum_fabrikasi):
    s = oturum_fabrikasi()
    yield s
    s.close()


def kayit_ol(istemci, eposta="a@ornek.com", parola="parola1234") -> dict:
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": parola})
    y = istemci.post("/api/auth/giris", json={"eposta": eposta, "parola": parola})
    return {"Authorization": f"Bearer {y.json()['erisim_tokeni']}"}


def izleme_kur(istemci, db, basliklar, fiyat: float | None = 1000.0) -> int:
    i = istemci.post("/api/izlemeler", headers=basliklar,
                     json={"url": "https://magaza.com/urun-a"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    w.product.guncel_fiyat = fiyat
    db.commit()
    return i


def test_aldim_fiyatsiz_guncel_fiyatla_kilitler(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b, fiyat=1000)
    y = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b)
    assert y.status_code == 200
    veri = y.json()
    assert veri["kilitli"] is True
    assert veri["kilitli_fiyat"] == 1000
    assert veri["kilit_ts"] is not None


def test_aldim_fiyatli_odenen_fiyati_yazar(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b, fiyat=1000)
    y = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b, json={"fiyat": 950})
    assert y.status_code == 200
    assert (y.json()["kilitli"], y.json()["kilitli_fiyat"]) == (True, 950)


def test_aldim_kilitliyken_fiyat_duzeltir_tarih_yerinde_kalir(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b, fiyat=1000)
    ilk = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b).json()
    ikinci = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b,
                          json={"fiyat": 900}).json()
    assert ikinci["kilitli_fiyat"] == 900
    assert ikinci["kilit_ts"] == ilk["kilit_ts"]


def test_aldim_fiyat_bilinmiyorken_409_ve_servis_iletisi(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b, fiyat=None)
    y = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b)
    assert y.status_code == 409
    assert y.json()["detail"] == FIYAT_YOK
    db.expire_all()
    assert db.query(Watch).filter(Watch.id == i).one().kilitli is False


@pytest.mark.parametrize("fiyat", [-1, 1e12, "abc"])
def test_aldim_sinir_disi_fiyat_422(istemci, db, fiyat):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b)
    y = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b, json={"fiyat": fiyat})
    assert y.status_code == 422


@pytest.mark.parametrize("uc", ["aldim", "vazgec"])
def test_baskasinin_ve_olmayan_izleme_404(istemci, db, uc):
    b1 = kayit_ol(istemci, "a@ornek.com")
    i = izleme_kur(istemci, db, b1)
    b2 = kayit_ol(istemci, "c@ornek.com")
    assert istemci.post(f"/api/izlemeler/{i}/{uc}", headers=b2).status_code == 404
    assert istemci.post(f"/api/izlemeler/99999/{uc}", headers=b1).status_code == 404
    db.expire_all()
    assert db.query(Watch).filter(Watch.id == i).one().kilitli is False


def test_vazgec_kilidi_acar(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b)
    istemci.post(f"/api/izlemeler/{i}/aldim", headers=b)
    y = istemci.post(f"/api/izlemeler/{i}/vazgec", headers=b)
    assert y.status_code == 200
    veri = y.json()
    assert veri["kilitli"] is False
    assert veri["kilit_ts"] is None
    assert veri["kilitli_fiyat"] is None


def test_oturumsuz_istek_reddedilir(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b)
    istemci.cookies.clear()
    assert istemci.post(f"/api/izlemeler/{i}/aldim").status_code == 401
    assert istemci.post(f"/api/izlemeler/{i}/vazgec").status_code == 401


def test_liste_ve_detay_kilit_ts_dondurur(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b)
    once_liste = istemci.get("/api/izlemeler", headers=b).json()
    assert once_liste[0]["kilit_ts"] is None
    assert istemci.get(f"/api/izlemeler/{i}", headers=b).json()["kilit_ts"] is None

    ts = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b).json()["kilit_ts"]
    assert istemci.get("/api/izlemeler", headers=b).json()[0]["kilit_ts"] == ts
    assert istemci.get(f"/api/izlemeler/{i}", headers=b).json()["kilit_ts"] == ts


def test_detay_alim_sonrasi_bitis(istemci, db):
    b = kayit_ol(istemci)
    i = izleme_kur(istemci, db, b)
    assert istemci.get(f"/api/izlemeler/{i}", headers=b).json()["alim_sonrasi_bitis"] is None

    ts = istemci.post(f"/api/izlemeler/{i}/aldim", headers=b).json()["kilit_ts"]
    detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()
    bitis = datetime.fromisoformat(detay["alim_sonrasi_bitis"])
    assert bitis - datetime.fromisoformat(ts) == timedelta(days=14)

    # Duraklatılınca uyarı mümkün değil → alan boş.
    istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"aktif": False})
    assert istemci.get(f"/api/izlemeler/{i}", headers=b).json()["alim_sonrasi_bitis"] is None


def test_izleme_detay_semasi_alim_sonrasi_bitis_varsayilansiz():
    """Elle kurulan detay sözlüğünde unutulursa sessizce None'a düşmesin."""
    from keepmoney.semalar import IzlemeDetay
    assert IzlemeDetay.model_fields["alim_sonrasi_bitis"].is_required()


# ───────────── servis: alim_sonrasi_bitisi sınırları ─────────────

ALIM = datetime(2026, 12, 1, 10, 0, 0)


def _w(**ek) -> Watch:
    alanlar = {"kilitli": True, "kilit_ts": ALIM, "kilitli_fiyat": 1000.0,
               "aktif": True, "sustur_bitis": None}
    alanlar.update(ek)
    return Watch(**alanlar)


def test_alim_sonrasi_bitisi_14_gun_sinir_dahil():
    from keepmoney.servisler.izleme import ALIM_SONRASI_GUN, alim_sonrasi_bitisi
    bitis = ALIM + timedelta(days=ALIM_SONRASI_GUN)
    assert alim_sonrasi_bitisi(_w(), simdi=ALIM) == bitis
    assert alim_sonrasi_bitisi(_w(), simdi=bitis) == bitis           # 14. gün dahil
    assert alim_sonrasi_bitisi(_w(), simdi=bitis + timedelta(seconds=1)) is None


@pytest.mark.parametrize("ek", [
    {"aktif": False},
    {"kilit_ts": None},
    {"kilitli": False},
    {"kilitli_fiyat": None},
    {"sustur_bitis": ALIM + timedelta(days=1)},
])
def test_alim_sonrasi_bitisi_uyari_mumkun_degilse_none(ek):
    from keepmoney.servisler.izleme import alim_sonrasi_bitisi
    assert alim_sonrasi_bitisi(_w(**ek), simdi=ALIM + timedelta(hours=1)) is None


def test_alim_sonrasi_bitisi_susturma_gecmisse_dolu():
    from keepmoney.servisler.izleme import alim_sonrasi_bitisi
    simdi = ALIM + timedelta(days=2)
    w = _w(sustur_bitis=simdi)                    # tam şimdi biten susturma
    assert alim_sonrasi_bitisi(w, simdi=simdi) is not None


def test_worker_adi_servisteki_gun_sayisi():
    from keepmoney import uyari_uretimi
    from keepmoney.servisler import izleme
    assert uyari_uretimi.ALIM_SONRASI_GUN == izleme.ALIM_SONRASI_GUN == 14


# ─────────────────────────── Bot ───────────────────────────

def _kodlar(klavye: list[list[dict]]) -> list[str]:
    return [d["callback_data"] for satir in klavye for d in satir if "callback_data" in d]


def test_urun_klavyesi_kilit_durumuna_gore_aldim_ya_da_vazgec():
    kilitsiz = kartlar.urun_klavyesi(7, True, kilitli=False)
    kilitli = kartlar.urun_klavyesi(7, True, kilitli=True)
    assert "al:7" in _kodlar(kilitsiz) and "vz:7" not in _kodlar(kilitsiz)
    assert "vz:7" in _kodlar(kilitli) and "al:7" not in _kodlar(kilitli)
    metinler = [d["text"] for s in kilitsiz for d in s] + [d["text"] for s in kilitli for d in s]
    assert "🧾 Aldım" in metinler and "↩️ Vazgeç" in metinler


def test_yeni_dugmeler_64_bayti_asmaz():
    for kilitli in (False, True):
        for kod in _kodlar(kartlar.urun_klavyesi(999999999, False, kilitli=kilitli)):
            assert kartlar.callback_gecerli_mi(kod)


def _bot_kur(motor, monkeypatch, *, chat_id="99", fiyat: float | None = 1000.0,
             sahibi_chat="99"):
    """Hesap + ürün + izleme; handler'lar test DB'sini kullanır."""
    from keepmoney.bot import uygulama

    fabrika = sessionmaker(bind=motor)
    monkeypatch.setattr(uygulama, "SessionLocal", fabrika)
    with fabrika() as db:
        u = User(email="a@x.com", password_hash="x", telegram_chat_id=sahibi_chat)
        p = Product(ad="Monitör", guncel_fiyat=fiyat, guncel_satici="Mağaza")
        db.add_all([u, p])
        db.commit()
        w = Watch(user_id=u.id, product_id=p.id, aktif=True)
        db.add(w)
        db.commit()
        return uygulama, fabrika, w.id


def _sahte_cb(veri: str, chat_id: str = "99"):
    cevaplar: list[tuple[str | None, bool]] = []
    klavyeler: list = []

    async def cevapla(text=None, show_alert=False):
        cevaplar.append((text, show_alert))

    async def klavye_duzenle(reply_markup=None):
        klavyeler.append(reply_markup)

    cb = SimpleNamespace(
        data=veri, answer=cevapla,
        message=SimpleNamespace(chat=SimpleNamespace(id=chat_id),
                                edit_reply_markup=klavye_duzenle))
    return cb, cevaplar, klavyeler


def _klavye_kodlari(markup) -> list[str]:
    return [d.callback_data for satir in markup.inline_keyboard for d in satir
            if d.callback_data]


def _izleme(fabrika, izleme_id) -> Watch:
    with fabrika() as db:
        w = db.query(Watch).filter(Watch.id == izleme_id).one()
        db.expunge(w)
        return w


@pytest.mark.asyncio
async def test_bot_aldim_guncel_fiyatla_kilitler_ve_vazgec_gosterir(motor, monkeypatch):
    uygulama, fabrika, i = _bot_kur(motor, monkeypatch, fiyat=1000)
    cb, cevaplar, klavyeler = _sahte_cb(f"al:{i}")
    await uygulama.aldim(cb)

    w = _izleme(fabrika, i)
    assert (w.kilitli, w.kilitli_fiyat) == (True, 1000)
    assert w.kilit_ts is not None
    (metin, uyari), = cevaplar
    assert uyari is False
    assert metin == (f"Alındı: 1.000,00 TL. Ödediğin farklıysa web'deki ürün "
                     f"sayfasından ya da CLI'de düzelt: aldim {i} <fiyat>")
    kodlar = _klavye_kodlari(klavyeler[-1])
    assert f"vz:{i}" in kodlar and f"al:{i}" not in kodlar


@pytest.mark.asyncio
async def test_bot_aldim_yaniti_200_karakteri_asmaz(motor, monkeypatch):
    """Geri çağrı yanıtı Telegram'da 200 karakterle sınırlı; en uzun hâli:
    tavan fiyat ve büyük kimlik."""
    from keepmoney.models import PARA_UST_SINIR

    uygulama, fabrika, i = _bot_kur(motor, monkeypatch, fiyat=PARA_UST_SINIR)
    with fabrika() as db:
        db.query(Watch).filter(Watch.id == i).update({Watch.id: 999999999})
        db.commit()
    cb, cevaplar, _ = _sahte_cb("al:999999999")
    await uygulama.aldim(cb)
    (metin, _), = cevaplar
    assert metin.startswith("Alındı:")
    assert len(metin) <= 200

    with fabrika() as db:
        db.query(Product).update({Product.guncel_fiyat: None})
        db.query(Watch).update({Watch.kilitli: False, Watch.kilitli_fiyat: None,
                                Watch.kilit_ts: None})
        db.commit()
    cb, cevaplar, _ = _sahte_cb("al:999999999")
    await uygulama.aldim(cb)
    (metin, uyari), = cevaplar
    assert uyari is True and len(metin) <= 200


@pytest.mark.asyncio
async def test_bot_vazgec_kilidi_acar_ve_aldim_geri_gelir(motor, monkeypatch):
    uygulama, fabrika, i = _bot_kur(motor, monkeypatch, fiyat=1000)
    cb, _, _ = _sahte_cb(f"al:{i}")
    await uygulama.aldim(cb)

    cb, cevaplar, klavyeler = _sahte_cb(f"vz:{i}")
    await uygulama.vazgec(cb)
    w = _izleme(fabrika, i)
    assert (w.kilitli, w.kilitli_fiyat, w.kilit_ts) == (False, None, None)
    assert cevaplar == [("Alım geri alındı; fiyat takibi sürüyor", False)]
    kodlar = _klavye_kodlari(klavyeler[-1])
    assert f"al:{i}" in kodlar and f"vz:{i}" not in kodlar


@pytest.mark.asyncio
async def test_bot_vazgec_duraklatilmis_izlemede_takip_suruyor_demez(motor, monkeypatch):
    """Duraklatılmış izlemeyi worker taramaz: yanıt bunu söyler ve klavye
    "Devam ettir"i gösterir."""
    uygulama, fabrika, i = _bot_kur(motor, monkeypatch, fiyat=1000)
    cb, _, _ = _sahte_cb(f"al:{i}")
    await uygulama.aldim(cb)
    with fabrika() as db:
        db.query(Watch).filter(Watch.id == i).update({Watch.aktif: False})
        db.commit()

    cb, cevaplar, klavyeler = _sahte_cb(f"vz:{i}")
    await uygulama.vazgec(cb)
    beklenen = ("Alım geri alındı; izleme duraklatılmış, sürdürmek için "
                "▶️ Devam ettir")
    assert cevaplar == [(beklenen, False)]
    metinler = [d.text for s in klavyeler[-1].inline_keyboard for d in s]
    assert "▶️ Devam ettir" in metinler
    assert _izleme(fabrika, i).kilitli is False


@pytest.mark.asyncio
async def test_bot_aldim_fiyat_bilinmiyorken_uyari_kilit_yok(motor, monkeypatch):
    """Servisin "ödediğin fiyatı yaz" cümlesi botta gösterilmez: botta fiyat
    yazdıran akış yok, yazılan sayı ürün aramasına düşer."""
    uygulama, fabrika, i = _bot_kur(motor, monkeypatch, fiyat=None)
    cb, cevaplar, klavyeler = _sahte_cb(f"al:{i}")
    await uygulama.aldim(cb)
    beklenen = ("Ürünün güncel fiyatı bilinmiyor. Ödediğin fiyatı web'deki ürün "
                f"sayfasından ya da CLI'de gir: aldim {i} <fiyat>")
    assert cevaplar == [(beklenen, True)]
    assert cevaplar[0][0] != FIYAT_YOK
    assert klavyeler == []
    assert _izleme(fabrika, i).kilitli is False


@pytest.mark.asyncio
@pytest.mark.parametrize("on_ek", ["al", "vz"])
async def test_bot_hesap_bagli_degil(motor, monkeypatch, on_ek):
    uygulama, fabrika, i = _bot_kur(motor, monkeypatch, sahibi_chat="99")
    cb, cevaplar, _ = _sahte_cb(f"{on_ek}:{i}", chat_id="12345")
    isleyici = {"al": uygulama.aldim, "vz": uygulama.vazgec}[on_ek]
    await isleyici(cb)
    assert cevaplar == [("Hesabın bağlı değil", True)]
    assert _izleme(fabrika, i).kilitli is False


@pytest.mark.asyncio
@pytest.mark.parametrize("on_ek", ["al", "vz"])
async def test_bot_baskasinin_izlemesi(motor, monkeypatch, on_ek):
    uygulama, fabrika, i = _bot_kur(motor, monkeypatch)
    with fabrika() as db:
        db.add(User(email="b@x.com", password_hash="x", telegram_chat_id="77"))
        db.commit()
    cb, cevaplar, _ = _sahte_cb(f"{on_ek}:{i}", chat_id="77")
    isleyici = {"al": uygulama.aldim, "vz": uygulama.vazgec}[on_ek]
    await isleyici(cb)
    assert cevaplar == [("Bu ürün listende yok", True)]
    assert _izleme(fabrika, i).kilitli is False


@pytest.mark.asyncio
@pytest.mark.parametrize("veri", ["al:abc", "al:-1", "al:", "vz:x", "vz:1:2"])
async def test_bot_bozuk_dugme_kimligi_reddedilir(motor, monkeypatch, veri):
    uygulama, _, _ = _bot_kur(motor, monkeypatch)
    cb, cevaplar, _ = _sahte_cb(veri)
    isleyici = {"al": uygulama.aldim, "vz": uygulama.vazgec}[veri[:2]]
    await isleyici(cb)
    assert cevaplar == [(uygulama.GECERSIZ_DEGER, True)]


@pytest.mark.asyncio
@pytest.mark.parametrize("veri", ["al:1", "vz:1"])
async def test_bot_grupta_yeni_dugmeler_islenmez(motor, monkeypatch, veri):
    """Router düzeyindeki "yalnızca özel sohbet" filtresi yeni düğmeleri de
    kapsar (bkz. test_bot.py::test_grupta_dugmeler_islenmez)."""
    from datetime import UTC, datetime

    from aiogram import Bot
    from aiogram.client.session.base import BaseSession
    from aiogram.methods import AnswerCallbackQuery
    from aiogram.types import CallbackQuery, Chat, Message, Update
    from aiogram.types import User as TgKullanici

    class Kayit(BaseSession):
        def __init__(self):
            super().__init__()
            self.istekler: list = []

        async def make_request(self, bot, method, timeout=None):
            self.istekler.append(method)
            return True

        async def close(self):
            pass

        async def stream_content(self, *a, **k):     # pragma: no cover
            yield b""

    uygulama, fabrika, _ = _bot_kur(motor, monkeypatch)
    oturum = Kayit()
    bot = Bot(token="42:TEST", session=oturum)
    kimse = TgKullanici(id=5, is_bot=False, first_name="x")
    mesaj = Message(message_id=1, date=datetime.now(UTC),
                    chat=Chat(id=-100, type="group"), from_user=kimse, text="kart")
    await uygulama.dp.feed_update(bot, Update(update_id=1, callback_query=CallbackQuery(
        id="1", from_user=kimse, chat_instance="c", data=veri, message=mesaj)))
    assert [type(i) for i in oturum.istekler] == [AnswerCallbackQuery]
    assert _izleme(fabrika, 1).kilitli is False
