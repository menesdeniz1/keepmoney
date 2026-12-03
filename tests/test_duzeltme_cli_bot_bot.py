"""Telegram botu düzeltmeleri (kod analizi 2026-12-03). Gerçek ağ yok.

Bu dosyada içe aktarmalar bilerek test gövdelerinin içinde: yeni bir ad (ör.
`GeciciHata`) henüz yokken yalnızca o test kırılsın, dosyanın tamamı değil.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney.bot import kartlar
from keepmoney.models import Alert, User, Watch
from tests.test_bot import izleme, urun


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


@pytest.fixture
def uyg(motor, monkeypatch):
    """`bot.uygulama` — handler'ların kendi `SessionLocal()`ı test motoruna."""
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))
    return uygulama


# ═══════════ Madde 3: Türkçe büyük/küçük harf ile serbest arama ═══════════

def _sahte_mesaj(metin: str):
    cevaplar: list[str] = []

    async def cevapla(metin_, **kw):
        cevaplar.append(metin_)

    return SimpleNamespace(text=metin, chat=SimpleNamespace(id="99"),
                           answer=cevapla), cevaplar


@pytest.mark.parametrize("sorgu", ["iphone", "iPhone", "İphone", "İPHONE",
                                   "Iphone", "IPHONE"])
async def test_arama_iphone_her_yazimla_eslesir(db, uyg, sorgu):
    """Ürün adı "iPhone 15 Pro". Sorgu ve aday AYNI Türkçe kuralıyla
    (İ→i, I→ı, küçült; sonra ı→i katlanır) normalleştirilir:

      - "İphone" / "İPHONE": İ→i → "iphone"  → eşleşir (eskiden eşleşmezdi:
        casefold "İ"yi "i̇" yapıyordu).
      - "iphone"                                → eşleşir.
      - "Iphone" / "IPHONE": I→ı → "ıphone", katlanınca "iphone" → eşleşir.
        Katlama olmasaydı bu ikisi eşleşmezdi (SINIR DURUMU, bkz. aşağıdaki test).
    """
    izleme(db, urun(db, "iPhone 15 Pro", fiyat=60000))
    mesaj, cevaplar = _sahte_mesaj(sorgu)
    await uyg.serbest_metin(mesaj)
    assert len(cevaplar) == 1 and "iPhone 15 Pro" in cevaplar[0], cevaplar


async def test_arama_buyuk_harfli_urun_adi_kucuk_sorguyla_eslesir(db, uyg):
    """İngilizce "I" içeren BÜYÜK harfli ad: "LOGITECH MX" → Türkçe kuralıyla
    "logıtech mx"; ı→i katlaması olmadan "logitech" araması bozulurdu."""
    izleme(db, urun(db, "LOGITECH MX Master", fiyat=3000))
    for sorgu in ("logitech", "Logitech", "LOGITECH"):
        mesaj, cevaplar = _sahte_mesaj(sorgu)
        await uyg.serbest_metin(mesaj)
        assert "LOGITECH MX Master" in cevaplar[0], sorgu


async def test_arama_i_ve_dotless_i_ayrimi_gozetilmez(db, uyg):
    """SINIR DURUMU (bilerek): arama ı/i ayrımına duyarsızdır. Katı Türkçe
    kuralı ("kız" ≠ "kiz") İngilizce klavyeyle aratan ya da büyük harfli ad
    görenin ürününü bulamazdı; yanlış eşleşme maliyeti ise yalnızca bir
    kart fazla göstermek."""
    izleme(db, urun(db, "Kız Çocuk Çantası", fiyat=200))
    for sorgu in ("kız", "kiz", "KIZ", "KİZ"):
        mesaj, cevaplar = _sahte_mesaj(sorgu)
        await uyg.serbest_metin(mesaj)
        assert "Kız Çocuk Çantası" in cevaplar[0], sorgu


async def test_arama_olmayan_urun_bulunamadi_der(db, uyg):
    izleme(db, urun(db, "iPhone 15 Pro", fiyat=60000))
    mesaj, cevaplar = _sahte_mesaj("galaxy")
    await uyg.serbest_metin(mesaj)
    assert "bulamadım" in cevaplar[0]


def test_arama_anahtari_birimi():
    assert kartlar.arama_anahtari("İphone") == "iphone"
    assert kartlar.arama_anahtari("IPHONE") == "iphone"      # ı katlandı
    assert kartlar.arama_anahtari("ISPARTA gülü") == "isparta gülü"
    assert kartlar.arama_anahtari("Işık ŞÖĞÜÇ") == "işik şöğüç"
    # Ayrışık İ (I + birleşik nokta) da tek harf gibi davranır.
    assert kartlar.arama_anahtari("İphone") == "iphone"


# ═══════════ Madde 4: hd: işleyicisinde edit_reply_markup koruması ═══════════

def _telegram_400(mesaj="Bad Request: message is not modified"):
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import EditMessageReplyMarkup

    return TelegramBadRequest(method=EditMessageReplyMarkup(), message=mesaj)


def _hd_cb(veri, duzenle):
    cevaplar: list[tuple[str | None, bool]] = []

    async def cevapla(text=None, show_alert=False):
        cevaplar.append((text, show_alert))

    cb = SimpleNamespace(
        data=veri, answer=cevapla,
        message=SimpleNamespace(chat=SimpleNamespace(id="99"),
                                edit_reply_markup=duzenle))
    return cb, cevaplar


async def test_hd_menu_ayni_ise_not_modified_cokertmez(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))

    async def duzenle(**kw):
        raise _telegram_400()

    cb, cevaplar = _hd_cb(f"hd:{w.id}", duzenle)
    await uyg.hedef_menusu(cb)               # eskiden TelegramBadRequest fırlatırdı
    assert cevaplar == [(None, False)]       # çark durdu, hata yok


async def test_hd_menu_normal_yolda_klavyeyi_degistirir(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    gelen = []

    async def duzenle(**kw):
        gelen.append(kw["reply_markup"])

    cb, cevaplar = _hd_cb(f"hd:{w.id}", duzenle)
    await uyg.hedef_menusu(cb)
    kodlar = [d.callback_data for s in gelen[0].inline_keyboard for d in s]
    assert kodlar == [f"hs:{w.id}:970", f"hs:{w.id}:950", f"hs:{w.id}:900",
                      f"he:{w.id}"]
    assert cevaplar == [(None, False)]


# ═══════════ Madde 5: geçici hata deneme sayacını yakmaz ═══════════

class _GeciciKesintiPostaci:
    """Telegram'a ulaşılamıyor: her gönderim `GeciciHata`."""

    def __init__(self):
        self.denemeler = 0

    async def gonder(self, chat_id, metin, klavye=None):
        from keepmoney.bot.gonderici import GeciciHata

        self.denemeler += 1
        raise GeciciHata("ağ yok")


def _uyari(db, chat="555"):
    u = User(email="g@o.com", password_hash="x", telegram_chat_id=chat)
    db.add(u)
    db.commit()
    a = Alert(user_id=u.id, tur="DIP", baslik="b", mesaj="m",
              okundu=False, telegram_gonderildi=False)
    db.add(a)
    db.commit()
    return a


async def test_gecici_kesinti_sayaci_yakmaz_ve_sonra_gider(db):
    from keepmoney.bot.gonderici import TELEGRAM_AZAMI_DENEME, bekleyenleri_gonder

    a = _uyari(db)
    kesinti = _GeciciKesintiPostaci()
    # Eşiğin ÇOK üstünde tur: sayaç yansaydı uyarı çoktan bırakılmış olurdu.
    for _ in range(TELEGRAM_AZAMI_DENEME * 3):
        assert await bekleyenleri_gonder(db, kesinti) == 0
    db.expire_all()
    a = db.get(Alert, a.id)
    assert a.telegram_deneme == 0
    assert a.telegram_gonderildi is False
    assert a.gonderim_kira_bitis is None          # kira bırakıldı
    assert kesinti.denemeler == TELEGRAM_AZAMI_DENEME * 3   # her turda denendi

    class Saglam:
        async def gonder(self, chat_id, metin, klavye=None):
            return True

    assert await bekleyenleri_gonder(db, Saglam()) == 1     # kesinti bitti
    db.expire_all()
    assert db.get(Alert, a.id).telegram_gonderildi is True


async def test_gecici_kesinti_turu_durdurur(db):
    """Kesintide her uyarı zaman aşımına kadar beklemesin: ilk hatada tur durur."""
    from keepmoney.bot.gonderici import bekleyenleri_gonder

    u = User(email="t@o.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    for i in range(4):
        db.add(Alert(user_id=u.id, tur="DIP", baslik=f"b{i}", mesaj="m",
                     okundu=False, telegram_gonderildi=False))
    db.commit()
    kesinti = _GeciciKesintiPostaci()
    await bekleyenleri_gonder(db, kesinti)
    assert kesinti.denemeler == 1
    assert {a.telegram_deneme for a in db.query(Alert).all()} == {0}


async def test_kalici_hata_sayaci_yakmaya_devam_eder(db):
    """Kalıcı hata (postacı False döner) eski davranış: sayaç artar."""
    from keepmoney.bot.gonderici import bekleyenleri_gonder

    a = _uyari(db)

    class Engelli:
        async def gonder(self, chat_id, metin, klavye=None):
            return False

    await bekleyenleri_gonder(db, Engelli())
    db.expire_all()
    assert db.get(Alert, a.id).telegram_deneme == 1


class _IstisnaBotu:
    def __init__(self, *istisnalar):
        self.istisnalar = list(istisnalar)
        self.cagrilar = 0

    async def send_message(self, chat_id, metin, **kw):
        self.cagrilar += 1
        raise self.istisnalar.pop(0)


def _yontem():
    from aiogram.methods import SendMessage

    return SendMessage(chat_id=1, text="m")


def _gecici_istisnalar():
    from aiogram.exceptions import (
        RestartingTelegram,
        TelegramNetworkError,
        TelegramServerError,
    )

    y = _yontem()
    return [
        TelegramNetworkError(method=y, message="HTTP Client says - ClientError"),
        TelegramNetworkError(method=y, message="Request timeout error"),
        TelegramServerError(method=y, message="Bad Gateway"),
        RestartingTelegram(method=y, message="Internal Server Error: restart"),
        TimeoutError("zaman aşımı"),
        ConnectionResetError("sıfırlandı"),
    ]


def _kalici_istisnalar():
    from aiogram.exceptions import (
        TelegramBadRequest,
        TelegramConflictError,
        TelegramEntityTooLarge,
        TelegramForbiddenError,
        TelegramNotFound,
        TelegramUnauthorizedError,
    )

    y = _yontem()
    return [
        TelegramForbiddenError(method=y, message="Forbidden: bot was blocked by the user"),
        TelegramBadRequest(method=y, message="Bad Request: chat not found"),
        TelegramNotFound(method=y, message="Not Found"),
        TelegramUnauthorizedError(method=y, message="Unauthorized"),
        TelegramConflictError(method=y, message="Conflict"),
        TelegramEntityTooLarge(method=y, message="Request Entity Too Large"),
        ValueError("tanınmayan"),
    ]


@pytest.mark.parametrize("istisna", _gecici_istisnalar(),
                         ids=lambda e: type(e).__name__ + ":" + str(e)[:18])
@pytest.mark.parametrize("klavyeli", [False, True])
async def test_postaci_gecici_hatalari_gecici_hataya_cevirir(istisna, klavyeli):
    from keepmoney.bot.gonderici import GeciciHata
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _IstisnaBotu(istisna)
    klavye = kartlar.uyari_klavyesi(7, "https://m.com/u") if klavyeli else None
    with pytest.raises(GeciciHata):
        await AiogramPostaci(bot).gonder("1", "metin", klavye=klavye)
    assert bot.cagrilar == 1       # klavyesiz ikinci deneme yok: sorun klavyede değil


@pytest.mark.parametrize("istisna", _kalici_istisnalar(),
                         ids=lambda e: type(e).__name__)
async def test_postaci_kalici_hatalar_false_doner(istisna):
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _IstisnaBotu(istisna)
    assert await AiogramPostaci(bot).gonder("1", "metin") is False


async def test_postaci_geciciden_gondericiye_sayac_artmaz(db):
    """Uçtan uca: gerçek `AiogramPostaci` + ağ hatası → sayaç 0."""
    from aiogram.exceptions import TelegramNetworkError

    from keepmoney.bot.gonderici import bekleyenleri_gonder
    from keepmoney.bot.uygulama import AiogramPostaci

    a = _uyari(db)
    bot = _IstisnaBotu(*[TelegramNetworkError(method=_yontem(), message="x")
                         for _ in range(10)])
    for _ in range(10):
        await bekleyenleri_gonder(db, AiogramPostaci(bot))
    db.expire_all()
    assert db.get(Alert, a.id).telegram_deneme == 0


async def test_postaci_429_davranisi_degismedi():
    from aiogram.exceptions import TelegramRetryAfter

    from keepmoney.bot.gonderici import SonraDene
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _IstisnaBotu(TelegramRetryAfter(method=_yontem(), message="429",
                                          retry_after=9))
    with pytest.raises(SonraDene) as hata:
        await AiogramPostaci(bot).gonder("1", "metin")
    assert hata.value.bekle_sn == 9


# ═══════════ Madde 6: yüzde kısayolu küçük fiyatta anlamlı olmalı ═══════════

@pytest.mark.parametrize("fiyat", [0.01, 0.4, 0.99, 1.0, 1.4, 2.0, 5.0, 10.0,
                                   15.0, 33.0, 100.0, 12345.67])
def test_kisayol_hedefi_gecerli_ve_fiyattan_kucuk(fiyat):
    for satir in kartlar.hedef_secim_klavyesi(1, fiyat):
        for d in satir:
            if not d["callback_data"].startswith("hs:"):
                continue
            hedef = float(d["callback_data"].split(":")[2])
            assert 0.01 <= hedef < fiyat, (fiyat, d)


def test_kisayol_15_tl_de_fiyata_esit_hedef_uretmez():
    # %3 altı = 14,55 → tam liraya 15 = fiyat: üretilmemeli. %5 → 14, %10 → 14.
    kodlar = [d["callback_data"] for s in kartlar.hedef_secim_klavyesi(1, 15.0)
              for d in s]
    assert kodlar == ["hs:1:14", "hs:1:14", "he:1"]


@pytest.mark.parametrize("fiyat", [0.4, 1.0])
def test_cok_kucuk_fiyatta_yalniz_elle_yaz_kalir(fiyat):
    # 1 TL: %3/%5/%10 altı hepsi 1'e yuvarlanır (eşit); 0,4 TL: 0'a (geçersiz).
    satirlar = kartlar.hedef_secim_klavyesi(1, fiyat)
    assert [d["callback_data"] for s in satirlar for d in s] == ["he:1"]
    assert kartlar.hedef_kisayollari(fiyat) == []


def test_normal_fiyatta_uc_kisayol_aynen_durur():
    assert kartlar.hedef_kisayollari(10000) == [(3, 9700), (5, 9500), (10, 9000)]


async def test_hd_kucuk_fiyatta_aciklayici_mesaj_gosterir(db, uyg):
    w = izleme(db, urun(db, "Ucuz Ürün", fiyat=1.0))
    gelen = []

    async def duzenle(**kw):
        gelen.append(kw["reply_markup"])

    cb, cevaplar = _hd_cb(f"hd:{w.id}", duzenle)
    await uyg.hedef_menusu(cb)

    kodlar = [d.callback_data for s in gelen[0].inline_keyboard for d in s]
    assert kodlar == [f"he:{w.id}"]                      # kayıt düğmesi yok
    assert len(cevaplar) == 1
    metin, uyari_penceresi = cevaplar[0]
    assert "çok düşük" in metin and "elle yaz" in metin
    assert uyari_penceresi is True
    db.expire_all()
    assert db.query(Watch).one().hedef_fiyat is None      # hiçbir şey kaydedilmedi


# ═══════════ Madde 8: link_ekle bloklayan çağrıyı ayrı thread'de çalıştırır ═══════════

async def test_link_ekle_bloklayan_ekleme_ayri_thread_de(db, uyg, monkeypatch):
    k = User(email="l@o.com", password_hash="x", telegram_chat_id="99")
    db.add(k)
    db.commit()

    asil = uyg.izleme_svc.ekle
    thread_idleri: list[int] = []

    def izleyen_ekle(*a, **kw):
        thread_idleri.append(threading.get_ident())
        return asil(*a, **kw)

    monkeypatch.setattr(uyg.izleme_svc, "ekle", izleyen_ekle)

    cevaplar: list[str] = []

    async def cevapla(metin, **kw):
        cevaplar.append(metin)

    mesaj = SimpleNamespace(text="https://magaza.com/urun-1 45000",
                            chat=SimpleNamespace(id="99"), answer=cevapla)
    await uyg.link_ekle(mesaj)

    assert thread_idleri, "ekle çağrılmadı"
    assert thread_idleri[0] != threading.get_ident(), (
        "DNS çözen `ekle` olay döngüsü thread'inde çalıştı")
    assert "Takibe alındı" in cevaplar[0]
    db.expire_all()
    w = db.query(Watch).one()                  # gerçekten eklendi, hedefiyle
    assert w.hedef_fiyat == 45000


async def test_link_ekle_hata_mesajlari_thread_sonrasi_da_calisir(db, uyg):
    k = User(email="l@o.com", password_hash="x", telegram_chat_id="99")
    db.add(k)
    db.commit()
    cevaplar: list[str] = []

    async def cevapla(metin, **kw):
        cevaplar.append(metin)

    mesaj = SimpleNamespace(text="https://magaza.com/urun-1",
                            chat=SimpleNamespace(id="99"), answer=cevapla)
    await uyg.link_ekle(mesaj)
    await uyg.link_ekle(mesaj)                 # aynı ürün: "zaten izliyorsun"
    assert "Takibe alındı" in cevaplar[0]
    assert "zaten izliyorsun" in cevaplar[1]
