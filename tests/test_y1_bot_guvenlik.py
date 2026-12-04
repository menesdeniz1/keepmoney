"""Y1 — Telegram'da tek elle güvenlik. Gerçek ağ yok.

Dört madde: "Takipten çıkar" iki adımlı (onay + vazgeç), "Hedefi değiştir"den
sonra kartın klavyesi ilk hâline döner ("Mağazaya git" dahil), bot
tutarları tek `tl()` biçiminde, `/liste` izleme kimliğini gösterir.

Kart, Telegram'ın yaptığını taklit eder: `edit_reply_markup` mesajın
klavyesini gerçekten değiştirir, sonraki düğme o klavyeyi görür.
"""
from __future__ import annotations

import pathlib
import re
from types import SimpleNamespace

import pytest
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy.orm import sessionmaker

from keepmoney.bot import kartlar
from keepmoney.fiyat import tl
from keepmoney.models import User, Watch
from tests.test_bot import _guncelleme, bot_ortami, izleme, urun  # noqa: F401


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


class SahteKart:
    """Klavyeli bot mesajı. `edit_reply_markup` klavyeyi değiştirir (None:
    kaldırır); kaç kez düzenlendiği sayılır."""

    def __init__(self, klavye: list[list[dict]] | None, chat_id: str = "99"):
        from keepmoney.bot.uygulama import _klavye

        self.chat = SimpleNamespace(id=chat_id)
        self.reply_markup = _klavye(klavye) if klavye else None
        self.duzenleme = 0
        self.yanitlar: list[str] = []

    async def edit_reply_markup(self, reply_markup=None):
        self.duzenleme += 1
        self.reply_markup = reply_markup

    async def answer(self, metin, **kw):
        self.yanitlar.append(metin)

    def klavye(self) -> list[list[dict]]:
        from keepmoney.bot.uygulama import _mevcut_klavye

        return _mevcut_klavye(self)


def _cb(veri: str, kart: SahteKart):
    cevaplar: list[tuple[str | None, bool]] = []

    async def cevapla(text=None, show_alert=False):
        cevaplar.append((text, show_alert))

    return SimpleNamespace(data=veri, answer=cevapla, message=kart), cevaplar


def _var_mi(db, izleme_id: int) -> bool:
    db.expire_all()
    return db.query(Watch).filter(Watch.id == izleme_id).one_or_none() is not None


# ═══════════ 1. Takipten çıkar: iki adım ═══════════

async def test_ilk_basis_silmez_onay_sorar(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    kart = SahteKart(kartlar.urun_klavyesi(w.id, True))

    cb, cevaplar = _cb(f"sl:{w.id}", kart)
    await uyg.sil(cb)

    assert _var_mi(db, w.id), "ilk basış izlemeyi sildi"
    assert kart.klavye() == kartlar.silme_onay_klavyesi(w.id)
    assert cevaplar == [(kartlar.SILME_ONAY_SORUSU, False)]


async def test_onay_siler_ve_kartta_dugme_birakmaz(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    kart = SahteKart(kartlar.urun_klavyesi(w.id, True))

    await uyg.sil(_cb(f"sl:{w.id}", kart)[0])
    cb, cevaplar = _cb(f"so:{w.id}", kart)
    await uyg.sil_onayla(cb)

    assert not _var_mi(db, w.id)
    assert kart.reply_markup is None
    assert cevaplar == [("Takipten çıkarıldı", False)]


@pytest.mark.parametrize("aktif, kilitli", [(True, False), (False, True)])
async def test_vazgec_karti_ilk_haline_dondurur(db, uyg, aktif, kilitli):
    w = izleme(db, urun(db, "Ürün", fiyat=1000), aktif=aktif)
    w.kilitli = kilitli
    db.commit()
    ilk = kartlar.urun_klavyesi(w.id, aktif, kilitli=kilitli)
    kart = SahteKart(ilk)

    await uyg.sil(_cb(f"sl:{w.id}", kart)[0])
    cb, cevaplar = _cb(f"sv:{w.id}", kart)
    await uyg.sil_vazgec(cb)

    assert _var_mi(db, w.id)
    assert kart.klavye() == ilk
    assert cevaplar == [("Vazgeçildi; takipten çıkarılmadı", False)]


async def test_baska_kullanicinin_izlemesi_onayla_silinemez(db, uyg):
    benim = izleme(db, urun(db, "Benim", fiyat=1000))          # chat 99
    baskasi = User(email="b@x.com", password_hash="x", telegram_chat_id="77")
    db.add(baskasi)
    db.commit()
    onun = Watch(user_id=baskasi.id, product_id=urun(db, "Onun", fiyat=5).id)
    db.add(onun)
    db.commit()
    kart = SahteKart(kartlar.urun_klavyesi(benim.id, True))

    # Onay sorusu da çıkmaz, elle üretilmiş onay da silmez.
    for veri, isleyici in ((f"sl:{onun.id}", uyg.sil),
                           (f"so:{onun.id}", uyg.sil_onayla),
                           (f"sv:{onun.id}", uyg.sil_vazgec)):
        cb, cevaplar = _cb(veri, kart)
        await isleyici(cb)
        assert cevaplar == [("Bu ürün listende yok", True)], veri

    assert _var_mi(db, onun.id) and _var_mi(db, benim.id)
    assert kart.duzenleme == 0, "başkasının izlemesi için kart değişti"


async def test_onaya_iki_kez_basmak_hata_vermez(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    diger = izleme(db, urun(db, "Diğer", fiyat=1000))
    kart = SahteKart(kartlar.silme_onay_klavyesi(w.id))

    cb, cevaplar = _cb(f"so:{w.id}", kart)
    await uyg.sil_onayla(cb)
    # İkinci basış (çift dokunuş ya da eski bir mesajdaki aynı onay düğmesi).
    cb2, cevaplar2 = _cb(f"so:{w.id}", SahteKart(kartlar.silme_onay_klavyesi(w.id)))
    await uyg.sil_onayla(cb2)

    assert cevaplar == [("Takipten çıkarıldı", False)]
    assert cevaplar2 == [("Bu ürün listende yok", True)]
    assert not _var_mi(db, w.id) and _var_mi(db, diger.id)


async def test_silinmis_izlemenin_vazgec_dugmesi_hata_vermez(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    await uyg.sil_onayla(_cb(f"so:{w.id}", SahteKart(None))[0])
    kart = SahteKart(kartlar.silme_onay_klavyesi(w.id))
    cb, cevaplar = _cb(f"sv:{w.id}", kart)
    await uyg.sil_vazgec(cb)
    assert cevaplar == [("Bu ürün listende yok", True)]


@pytest.mark.parametrize("veri", ["so:abc", "sv:-1", "so:", "sv:1:2"])
async def test_bozuk_onay_verisi_reddedilir(db, uyg, veri):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    isleyici = uyg.sil_onayla if veri.startswith("so") else uyg.sil_vazgec
    cb, cevaplar = _cb(veri, SahteKart(None))
    await isleyici(cb)
    assert cevaplar == [(uyg.GECERSIZ_DEGER, True)]
    assert _var_mi(db, w.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("veri", ["so:1", "sv:1"])
async def test_grupta_onay_dugmeleri_islenmez(bot_ortami, veri):  # noqa: F811
    from aiogram.methods import AnswerCallbackQuery

    dp, bot, oturum, cagrilar = bot_ortami
    await dp.feed_update(bot, _guncelleme("group", veri=veri))
    assert cagrilar == []
    assert [type(i) for i in oturum.istekler] == [AnswerCallbackQuery]


def test_onay_dugmeleri_64_bayti_asmaz():
    for satir in kartlar.silme_onay_klavyesi(999999999999):
        for d in satir:
            assert kartlar.callback_gecerli_mi(d["callback_data"])


def test_onay_dugmesi_takipten_cikar_ile_ayni_yerde_degil():
    """Hızlı ikinci dokunuş aynı konuma düşüp onaya basmasın."""
    kart = kartlar.urun_klavyesi(1, True)
    satir_sl = next(i for i, s in enumerate(kart)
                    for d in s if d.get("callback_data") == "sl:1")
    satir_so = next(i for i, s in enumerate(kartlar.silme_onay_klavyesi(1))
                    for d in s if d["callback_data"] == "so:1")
    assert satir_so != satir_sl


# ── Kart güncellenemese de kullanıcı yanıt alır ────────────────────
#
# Klavye düzenlemesi bir yan etki: işlem (silme, hedef) veritabanında
# yapıldıysa `cb.answer` her durumda gitmeli. Onay klavyesi gösterilemezse
# ise silme yolu açılmaz.

def _ag_hatasi():
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import EditMessageReplyMarkup

    return TelegramNetworkError(method=EditMessageReplyMarkup(), message="zaman aşımı")


class AgiKopukKart(SahteKart):
    """Klavye düzenlemesi ağ hatası veriyor."""

    async def edit_reply_markup(self, reply_markup=None):
        self.duzenleme += 1
        raise _ag_hatasi()


def _erisilemeyen_mesaj(chat_id: int = 99):
    """48 saatten eski mesaj: aiogram `InaccessibleMessage` verir; klavyesi
    ve `edit_reply_markup`u yoktur."""
    from aiogram.types import Chat, InaccessibleMessage

    return InaccessibleMessage(chat=Chat(id=chat_id, type="private"), message_id=1)


async def test_ag_hatasinda_onay_siler_ve_yanit_verir(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    kart = AgiKopukKart(kartlar.silme_onay_klavyesi(w.id))
    cb, cevaplar = _cb(f"so:{w.id}", kart)
    await uyg.sil_onayla(cb)
    assert kart.duzenleme == 1
    assert not _var_mi(db, w.id)
    assert cevaplar == [("Takipten çıkarıldı", False)]


async def test_ag_hatasinda_hedef_secimi_yanit_verir(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    kart = AgiKopukKart(kartlar.hedef_menusunu_ac(
        kartlar.urun_klavyesi(w.id, True), w.id, 1000))
    cb, cevaplar = _cb(f"hs:{w.id}:970", kart)
    await uyg.hedef_secildi(cb)
    assert kart.duzenleme == 1
    db.expire_all()
    assert db.query(Watch).one().hedef_fiyat == 970
    assert cevaplar == [(f"Hedef güncellendi: {tl(970)}", False)]


async def test_ag_hatasinda_ilk_basis_silmez_ve_yol_gosterir(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    cb, cevaplar = _cb(f"sl:{w.id}", AgiKopukKart(kartlar.urun_klavyesi(w.id, True)))
    await uyg.sil(cb)
    assert _var_mi(db, w.id)
    assert cevaplar == [(uyg.SILME_ONAYI_GOSTERILEMEDI, True)]


async def test_erisilemeyen_mesajda_ilk_basis_silmez_ve_yol_gosterir(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    cb, cevaplar = _cb(f"sl:{w.id}", _erisilemeyen_mesaj())
    await uyg.sil(cb)
    assert _var_mi(db, w.id)
    assert len(cevaplar) == 1
    metin, pencere = cevaplar[0]
    assert "/liste" in metin and pencere is True


async def test_erisilemeyen_mesajda_onay_siler_ve_yanit_verir(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    cb, cevaplar = _cb(f"so:{w.id}", _erisilemeyen_mesaj())
    await uyg.sil_onayla(cb)
    assert not _var_mi(db, w.id)
    assert cevaplar == [("Takipten çıkarıldı", False)]


async def test_erisilemeyen_mesajda_hedef_secimi_ve_vazgec_yanit_verir(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    cb, cevaplar = _cb(f"hs:{w.id}:970", _erisilemeyen_mesaj())
    await uyg.hedef_secildi(cb)
    assert cevaplar == [(f"Hedef güncellendi: {tl(970)}", False)]
    cb, cevaplar = _cb(f"sv:{w.id}", _erisilemeyen_mesaj())
    await uyg.sil_vazgec(cb)
    assert cevaplar == [("Vazgeçildi; takipten çıkarılmadı", False)]


# ═══════════ 2. Hedef değişiminden sonra klavye ilk hâliyle ═══════════

@pytest.mark.parametrize("tur", ["uyari", "urun"])
async def test_hedef_secilince_klavye_ilk_haliyle_ayni(db, uyg, tur):
    w = izleme(db, urun(db, "Ürün", fiyat=1000), hedef=2000)
    ilk = (kartlar.uyari_klavyesi(w.id, "https://magaza.com/u") if tur == "uyari"
           else kartlar.urun_klavyesi(w.id, True))
    kart = SahteKart(ilk)

    await uyg.hedef_menusu(_cb(f"hd:{w.id}", kart)[0])
    acik = kart.klavye()
    assert acik[:len(ilk)] == ilk, "menü açılınca ilk klavye kayboldu"
    assert [d["callback_data"] for s in acik[len(ilk):] for d in s] == [
        f"hs:{w.id}:970", f"hs:{w.id}:950", f"hs:{w.id}:900", f"he:{w.id}"]

    cb, cevaplar = _cb(f"hs:{w.id}:970", kart)
    await uyg.hedef_secildi(cb)

    assert kart.klavye() == ilk
    if tur == "uyari":
        assert kart.klavye()[0] == [{"text": "🛒 Mağazaya git",
                                     "url": "https://magaza.com/u"}]
    db.expire_all()
    assert db.query(Watch).one().hedef_fiyat == 970
    assert cevaplar == [(f"Hedef güncellendi: {tl(970)}", False)]


async def test_hedef_menusu_iki_kez_acilinca_cogalmaz(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    ilk = kartlar.uyari_klavyesi(w.id, "https://magaza.com/u")
    kart = SahteKart(ilk)
    await uyg.hedef_menusu(_cb(f"hd:{w.id}", kart)[0])
    bir = kart.klavye()
    await uyg.hedef_menusu(_cb(f"hd:{w.id}", kart)[0])
    assert kart.klavye() == bir
    await uyg.hedef_secildi(_cb(f"hs:{w.id}:950", kart)[0])
    assert kart.klavye() == ilk


async def test_elle_yaz_da_klavyeyi_ilk_haline_dondurur(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    ilk = kartlar.uyari_klavyesi(w.id, "https://magaza.com/u")
    kart = SahteKart(ilk)
    await uyg.hedef_menusu(_cb(f"hd:{w.id}", kart)[0])

    cb, cevaplar = _cb(f"he:{w.id}", kart)
    await uyg.hedef_elle(cb)

    assert kart.klavye() == ilk
    assert len(kart.yanitlar) == 1 and f"#{w.id}" in kart.yanitlar[0]
    assert cevaplar == [(None, False)]


async def test_menusuz_eski_mesajda_hedef_secimi_klavyeye_dokunmaz(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    kart = SahteKart(kartlar.urun_klavyesi(w.id, True))
    await uyg.hedef_secildi(_cb(f"hs:{w.id}:900", kart)[0])
    assert kart.duzenleme == 0


async def test_hedef_secimi_basarisizsa_menu_acik_kalir(db, uyg):
    """Hedef yazılamadıysa (listede olmayan izleme) kart değişmez."""
    izleme(db, urun(db, "Ürün", fiyat=1000))                  # chat 99 bağlı
    kart = SahteKart(kartlar.hedef_secim_klavyesi(987654, 1000))
    cb, cevaplar = _cb("hs:987654:900", kart)
    await uyg.hedef_secildi(cb)
    assert cevaplar == [("Bu ürün listende yok", True)]
    assert kart.duzenleme == 0


def test_hedef_menusunu_kapat_baglanti_dugmesine_dokunmaz():
    ilk = kartlar.uyari_klavyesi(5, "https://magaza.com/u")
    acik = kartlar.hedef_menusunu_ac(ilk, 5, 1000)
    assert kartlar.hedef_menusunu_kapat(acik) == ilk
    assert kartlar.hedef_menusunu_kapat(ilk) == ilk


def test_mevcut_klavye_klavye_donusumunun_tersidir():
    from keepmoney.bot.uygulama import _klavye, _mevcut_klavye

    ilk = kartlar.uyari_klavyesi(5, "https://magaza.com/u")
    mesaj = SimpleNamespace(reply_markup=_klavye(ilk))
    assert isinstance(mesaj.reply_markup, InlineKeyboardMarkup)
    assert _mevcut_klavye(mesaj) == ilk
    assert _mevcut_klavye(SimpleNamespace()) == []


# ═══════════ 3. Tutarlar tek `tl()` biçiminde ═══════════

async def test_hedef_guncellendi_bildirimi_tl_biciminde(db, uyg):
    w = izleme(db, urun(db, "Ürün", fiyat=50000))
    cb, cevaplar = _cb(f"hs:{w.id}:45000", SahteKart(None))
    await uyg.hedef_secildi(cb)
    assert cevaplar == [("Hedef güncellendi: 45.000,00 TL", False)]
    assert "45,000" not in cevaplar[0][0] and "₺" not in cevaplar[0][0]


def test_bot_dosyalarinda_elle_tutar_bicimi_kalmadi():
    """Binlik ayraçlı biçim belirteci (`:,.0f` gibi) "45,000 ₺" üretir;
    tutarlar `tl()` (ya da düğme içi `kisa_tl()`) ile yazılır."""
    kok = pathlib.Path(__file__).resolve().parents[1] / "keepmoney" / "bot"
    bulunan = [f"{p.name}:{i}" for p in sorted(kok.glob("*.py"))
               for i, satir in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
               if re.search(r"\{[^{}]*:[^{}]*,[^{}]*f\}", satir)]
    assert not bulunan, bulunan


# ═══════════ 4. /liste kimliği gösterir ═══════════

async def test_liste_izleme_kimligini_gosterir(db, uyg):
    a = izleme(db, urun(db, "Birinci", fiyat=1000))
    b = izleme(db, urun(db, "İkinci", fiyat=2000), hedef=1500)
    cevaplar: list[str] = []

    async def cevapla(metin, **kw):
        cevaplar.append(metin)

    await uyg.liste(SimpleNamespace(chat=SimpleNamespace(id="99"), answer=cevapla))

    satirlar = cevaplar[0].splitlines()
    assert next(s for s in satirlar if "Birinci" in s).startswith(f"• #{a.id} Birinci")
    assert next(s for s in satirlar if "İkinci" in s).startswith(f"• #{b.id} İkinci")
