"""aiogram 3 bot uygulaması — İNCE katman.

Buradaki her handler tek iş yapar: isteği çözer, `servisler/`i çağırır,
`kartlar.py`den gelen metni yollar. İş kuralı YOK — aynı kurallar API'de de
çalışıyor ve iki yerde iki farklı davranış oluşmamalı (bkz. MIMARI K13).

Neden aiogram: python-telegram-bot'a göre async-yerli, router tabanlı yapısı
FastAPI'ninkine benziyor ve v3 ile tip desteği güçlü. Sürdürülen, güncel.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import signal

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramEntityTooLarge,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from ..ayarlar import ayarlar
from ..db import SessionLocal
from ..fiyat import tl
from ..servisler import izleme as izleme_svc
from ..servisler import kullanici as kullanici_svc
from ..servisler import ozet as ozet_svc
from ..servisler import tarama as tarama_svc
from ..servisler import urun as urun_svc
from . import kartlar
from .gonderici import GeciciHata, SonraDene

log = logging.getLogger("keepmoney.bot")
dp = Dispatcher()

# ── YALNIZCA ÖZEL SOHBET ──────────────────────────────────────────
#
# Kimlik `chat.id` ile çözülüyor. Bot bir gruba eklenip orada bağlanırsa
# (`/start@Bot <token>` ya da `?startgroup=`) grubun chat.id'si hesaba
# yazılıyor ve gruptaki HERKES düğmelerle izleme silebiliyor, hedef
# değiştirebiliyor, `/liste` ile kişisel veriyi görebiliyordu. Kural tek
# yerde: bütün iş handler'ları bu router'da ve router düzeyindeki filtre
# özel olmayan sohbetten gelen hiçbir güncellemeyi içeri almıyor — yeni bir
# handler eklendiğinde filtreyi unutmak mümkün değil.
ozel = Router(name="ozel_sohbet")
ozel.message.filter(F.chat.type == ChatType.PRIVATE)
ozel.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)

# Düğme verisi istemciden gelir ve elle üretilebilir; ayrıştırılamayan ya da
# servisin reddettiği değerin kullanıcıya dönen tek cevabı.
GECERSIZ_DEGER = "Geçersiz değer"

# Y1 — "Takipten çıkar"a basıldı ama onay klavyesi karta konamadı (eski ya da
# erişilemeyen mesaj, ağ hatası). Onaysız silme yolu yok: hiçbir şey silinmez.
# Geri çağrı yanıtı (≤ 200 karakter), düz metin.
SILME_ONAYI_GOSTERILEMEDI = (
    "Onay sorusu bu karta eklenemedi; hiçbir şey silinmedi. Ürün adını yazıp "
    "kartı yeniden aç (adı /liste'de) ve oradan tekrar dene.")


def _klavye(satirlar: list[list[dict]]) -> InlineKeyboardMarkup:
    """Saf sözlükleri aiogram nesnesine çevirir — dönüşüm TEK yerde.

    Düğme ya geri çağrı (`callback_data`) ya bağlantı (`url`) taşır;
    olmayan alan None geçer ve aiogram onu göndermez."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=d["text"], callback_data=d.get("callback_data"),
                              url=d.get("url"))
         for d in satir]
        for satir in satirlar
    ])


def _mevcut_klavye(mesaj) -> list[list[dict]]:
    """Mesajın ŞU ANKİ klavyesi, `_klavye`nin tersi: saf sözlükler.

    Yalnızca bu botun kullandığı alanlar (`text`, `callback_data`, `url`)
    taşınır. Klavyesi olmayan ya da erişilemeyen (eski) mesajda boş liste."""
    markup = getattr(mesaj, "reply_markup", None)
    if not isinstance(markup, InlineKeyboardMarkup):
        return []
    return [
        [{alan: deger for alan, deger in (("text", d.text),
                                          ("callback_data", d.callback_data),
                                          ("url", d.url)) if deger is not None}
         for d in satir]
        for satir in markup.inline_keyboard
    ]


async def _klavyeyi_degistir(mesaj, satirlar: list[list[dict]], neden: str) -> bool:
    """Kartın klavyesini değiştirir; boş liste klavyeyi kaldırır. True: kart
    istenen klavyeyi gösteriyor.

    Klavye bir YAN ETKİ: işlem (veritabanı) zaten yapıldıysa kart
    güncellenemedi diye handler çökmesin ve ardından gelen `cb.answer`
    atlanmasın (`dr:`/`al:`/`vz:` düzeni). Hiçbir hata dışarı çıkmaz:
      - erişilemeyen mesaj (aiogram `InaccessibleMessage`, ~48 saatten
        eski; `edit_reply_markup`u yok) → False;
      - "message is not modified" (400) → True: istenen klavye zaten ekranda;
      - başka 400 (mesaj silinmiş vb.) → False;
      - beklenmeyen hata (ağ, 429, 5xx …) → False, uyarı olarak loglanır.
    """
    duzenle = getattr(mesaj, "edit_reply_markup", None)
    if duzenle is None:
        log.info("%s: mesaja erişilemiyor, klavye güncellenmedi", neden)
        return False
    try:
        await duzenle(reply_markup=_klavye(satirlar) if satirlar else None)
    except TelegramBadRequest as e:
        log.info("%s: klavye güncellenemedi: %s", neden, e)
        return "message is not modified" in str(e)
    except Exception:
        log.warning("%s: klavye güncellenemedi", neden, exc_info=True)
        return False
    return True


async def _hedef_menusunu_kapat(mesaj, izleme_id: int) -> None:
    """Y1 — kartın klavyesini ilk hâline döndürür: menü düğmeleri (`hs:`,
    `he:`) çıkar, gerisi kalır. Menü düğmesi yoksa (menüsüz kart, erişilemeyen
    mesaj) dokunulmaz.

    Bilinen durum: menünün klavyenin YERİNE açıldığı eski sürümden kalmış,
    menüsü hâlâ açık bir kartta klavye yalnızca `hs:`/`he:` düğmelerinden
    oluşur. İlk klavye o mesajda artık yoktur; menü kapanınca kart DÜĞMESİZ
    kalır (kart, ürün adı yazılarak yeniden açılabilir)."""
    mevcut = _mevcut_klavye(mesaj)
    ilk = kartlar.hedef_menusunu_kapat(mevcut)
    if ilk != mevcut:
        await _klavyeyi_degistir(mesaj, ilk, f"hedef menüsü (izleme={izleme_id})")


async def _kullanici(chat_id: int | str):
    """Gelen mesajı hesaba çözer. None = bağlanmamış."""
    with SessionLocal() as db:
        return kullanici_svc.chat_id_ile(db, str(chat_id))


def _pozitif_tam(ham: str) -> int | None:
    try:
        deger = int(ham)
    except ValueError:
        return None
    return deger if deger > 0 else None


def _pozitif_sayi(ham: str) -> float | None:
    """`float()` "inf"/"nan"/"1e400"ü de kabul eder — sonlu olmayan değer
    hedef fiyat olamaz."""
    try:
        deger = float(ham)
    except ValueError:
        return None
    return deger if math.isfinite(deger) and deger > 0 else None


def _cb_degerleri(veri: str | None, *ceviriciler) -> tuple | None:
    """'hs:12:45000' + (_pozitif_tam, _pozitif_sayi) → (12, 45000.0).

    Parça sayısı tutmazsa ya da bir parça çevrilemezse None: handler
    `GECERSIZ_DEGER` ile döner, çökmez."""
    _, parcalar = kartlar.callback_coz(veri or "")
    if len(parcalar) != len(ceviriciler):
        return None
    degerler = tuple(c(p) for c, p in zip(ceviriciler, parcalar, strict=True))
    return None if any(d is None for d in degerler) else degerler


def _guncelle(db, k, izleme_id: int, **alanlar) -> str | None:
    """`izleme_svc.guncelle` — hata varsa kullanıcıya gidecek kısa sebep.

    Servis hem "izleme yok" hem "değer geçersiz" için `IzlemeHatasi`
    yükseltiyor; ayrım yalnızca hata yolunda, izlemenin varlığına bakılarak
    yapılır. `OverflowError`: servis sınırı olmayan bir gün sayısını
    `timedelta`ya çevirirken taşabilir — handler çökmesin.
    """
    try:
        izleme_svc.guncelle(db, k, izleme_id, **alanlar)
    except (izleme_svc.IzlemeHatasi, OverflowError):
        db.rollback()
        try:
            izleme_svc.izleme_getir(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            return "Bu ürün listende yok"
        return GECERSIZ_DEGER
    return None


@dp.message(CommandStart(), F.chat.type != ChatType.PRIVATE)
async def grupta_baslat(mesaj: Message) -> None:
    """Grupta `/start` (bağlama dahil): bağlama YAPILMAZ, kısa yanıt."""
    await mesaj.answer(kartlar.YALNIZCA_OZEL)


@dp.callback_query(F.message.chat.type != ChatType.PRIVATE)
async def grupta_dugme(cb: CallbackQuery) -> None:
    """Grupta kalmış eski bir karttaki düğme: işlem yok, çark dönmesin."""
    await cb.answer(kartlar.YALNIZCA_OZEL, show_alert=True)


@ozel.message(CommandStart(deep_link=True))
async def baslat_deep_link(mesaj: Message, command: CommandObject) -> None:
    """`/start <token>` — hesap bağlama.

    Kullanıcı chat ID kopyalamaz (bkz. MIMARI K7): siteden aldığı tek
    kullanımlık token'ı bot doğrular ve chat_id'yi sunucu tarafında yazar.
    """
    token = (command.args or "").strip()
    with SessionLocal() as db:
        k = kullanici_svc.telegram_dogrula(db, token, str(mesaj.chat.id))
        if k is None:
            await mesaj.answer(kartlar.baglama_basarisiz(), parse_mode="Markdown")
            return
        await mesaj.answer(kartlar.baglama_basarili(k.email), parse_mode="Markdown")


@ozel.message(CommandStart())
async def baslat(mesaj: Message) -> None:
    k = await _kullanici(mesaj.chat.id)
    await mesaj.answer(
        kartlar.karsilama(k is not None, k.email if k else None),
        parse_mode="Markdown")


@ozel.message(Command("yardim"))
async def yardim(mesaj: Message) -> None:
    await mesaj.answer(kartlar.YARDIM, parse_mode="Markdown")


@ozel.message(Command("liste"))
async def liste(mesaj: Message) -> None:
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(mesaj.chat.id))
        if k is None:
            await mesaj.answer(kartlar.karsilama(False), parse_mode="Markdown")
            return
        izlemeler = izleme_svc.izlemeler(db, k)
        # Bulgu 3 — uzun liste Telegram sınırını (4096) aşmasın: satır
        # sınırlarından bölünmüş parçalar sırayla gider.
        for parca in kartlar.liste_parcalari(izlemeler):
            await mesaj.answer(parca, parse_mode="Markdown")


@ozel.message(Command("durum"))
async def durum(mesaj: Message) -> None:
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(mesaj.chat.id))
        if k is None:
            await mesaj.answer(kartlar.karsilama(False), parse_mode="Markdown")
            return
        await mesaj.answer(
            kartlar.durum_metni(ozet_svc.hesap_ozeti(db, k)),
            parse_mode="Markdown")


@ozel.callback_query(F.data.startswith("hd:"))
async def hedef_menusu(cb: CallbackQuery) -> None:
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        try:
            w = izleme_svc.izleme_getir(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            await cb.answer("Bu ürün listende yok", show_alert=True)
            return
        # F5 — kısayollar hedefle karşılaştırılan tutardan (ek maliyet dahil).
        fiyat = izleme_svc.etkin_fiyat(w)
        # Y1 — menü kartın klavyesinin ALTINA açılır; ilk klavye ("Mağazaya
        # git" dahil) mesajda kalır ve hedef seçilince menü kapanır
        # (`kartlar.hedef_menusunu_kapat`). Kart aynı menüyle yeniden
        # açılırsa "message is not modified" (400): `_klavyeyi_degistir` yutar.
        await _klavyeyi_degistir(
            cb.message,
            kartlar.hedef_menusunu_ac(_mevcut_klavye(cb.message), izleme_id, fiyat),
            f"hd (izleme={izleme_id})")
    if fiyat and not kartlar.hedef_kisayollari(fiyat):
        # Küçük fiyatta yüzdelik kısayol hedefi fiyata eşitler ya da sıfırlar;
        # düğme çıkmaz, sebebi söylenir.
        await cb.answer(
            f"Fiyat ({tl(fiyat)}) çok düşük: yüzdelik kısayollar anlamlı bir "
            "hedef üretmiyor. Hedefi elle yaz.", show_alert=True)
        return
    await cb.answer()


@ozel.callback_query(F.data.startswith("hs:"))
async def hedef_secildi(cb: CallbackQuery) -> None:
    degerler = _cb_degerleri(cb.data, _pozitif_tam, _pozitif_sayi)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    izleme_id, yeni_hedef = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        hata = _guncelle(db, k, izleme_id, hedef_fiyat=yeni_hedef)
        if hata:
            await cb.answer(hata, show_alert=True)
            return
    await _hedef_menusunu_kapat(cb.message, izleme_id)
    # Y1 — tutar tek biçimde (`tl`): eskiden "45,000 ₺" (İngilizce binlik).
    await cb.answer(f"Hedef güncellendi: {tl(yeni_hedef)}", show_alert=False)


@ozel.callback_query(F.data.startswith("ss:"))
async def sustur(cb: CallbackQuery) -> None:
    degerler = _cb_degerleri(cb.data, _pozitif_tam, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    izleme_id, gun = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        hata = _guncelle(db, k, izleme_id, sustur_gun=gun)
        if hata:
            await cb.answer(hata, show_alert=True)
            return
    await cb.answer(f"{gun} gün susturuldu")


@ozel.callback_query(F.data.startswith("yz:"))
async def yuzde_dususu(cb: CallbackQuery) -> None:
    """"%15 düşünce haber ver" — BACKLOG E5.

    Web'deki yüzde eşiği (E1-E3) ile AYNI alan (`dusus_yuzdesi`), AYNI
    servis fonksiyonu (`izleme_svc.guncelle`) — MIMARI K13: iş kuralı bot
    ve web'de iki ayrı yerde yaşamasın. Bottan kurulan değer bu yüzden
    web'de de doğrudan görünür, ayrı bir eşitleme gerekmez.
    """
    degerler = _cb_degerleri(cb.data, _pozitif_tam, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    # Üst sınır (aralık) servisin kuralı; ihlali `_guncelle` yakalar.
    izleme_id, yuzde = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        hata = _guncelle(db, k, izleme_id, dusus_yuzdesi=yuzde)
        if hata:
            await cb.answer(hata, show_alert=True)
            return
    await cb.answer(f"%{yuzde} düşünce haber vereceğim")


@ozel.callback_query(F.data.startswith("dr:"))
async def duraklat(cb: CallbackQuery) -> None:
    """Duraklat / Devam ettir.

    ÖLÜ DÜĞMEYDİ: klavye `dr:` üretiyordu ama karşılığında hiçbir handler
    yoktu — kullanıcı basıyor, Telegram dönen çarkı gösterip susuyordu.
    "JSX'te düğme var" ile "düğme çalışıyor" arasındaki farkın bot tarafındaki
    hâli; klavye kodları ile handler'lar arasındaki boşluğu artık bir test
    koruyor.
    """
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        try:
            w = izleme_svc.izleme_getir(db, k, izleme_id)
            yeni = not bool(w.aktif)
            izleme_svc.guncelle(db, k, izleme_id, aktif=yeni)
            w = izleme_svc.izleme_getir(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            await cb.answer("Bu ürün listende yok", show_alert=True)
            return
        # Düğme metni durumu göstermeli: basınca "Duraklat" → "Devam ettir".
        with contextlib.suppress(Exception):
            await cb.message.edit_reply_markup(
                reply_markup=_klavye(kartlar.urun_klavyesi(
                    izleme_id, yeni, kilitli=bool(w.kilitli))))
    await cb.answer("Takip sürüyor" if yeni else "Duraklatıldı")


@ozel.callback_query(F.data.startswith("al:"))
async def aldim(cb: CallbackQuery) -> None:
    """"🧾 Aldım" (E1): güncel fiyatla kilitler. Kural `izleme_svc.aldim`de;
    düğmeden fiyat yazılamadığı için ödenen fiyat farklıysa web ya da CLI
    ile düzeltilir. `dr:` işleyicisinin düzeni."""
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        # Servis "bulunamadı"yı da "fiyat bilinmiyor"u da `IzlemeHatasi`
        # ile bildiriyor: sahiplik önce denetlenir ki iki sebep karışmasın.
        try:
            izleme_svc.izleme_getir(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            await cb.answer("Bu ürün listende yok", show_alert=True)
            return
        try:
            w = izleme_svc.aldim(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            # Sahiplik yukarıda denetlendi; kalan tek sebep fiyatın
            # bilinmemesi. Servisin cümlesi ("ödediğin fiyatı yaz") botta
            # yanıltır: botta fiyat yazdıran akış yok, yazılan sayı ürün
            # aramasına düşer. Fiyat web'den ya da CLI'den girilir.
            await cb.answer(
                "Ürünün güncel fiyatı bilinmiyor. Ödediğin fiyatı web'deki ürün "
                f"sayfasından ya da CLI'de gir: aldim {izleme_id} <fiyat>",
                show_alert=True)
            return
        fiyat, aktif = w.kilitli_fiyat, bool(w.aktif)
        with contextlib.suppress(Exception):
            await cb.message.edit_reply_markup(reply_markup=_klavye(
                kartlar.urun_klavyesi(izleme_id, aktif, kilitli=True)))
    # `aldim <id> <fiyat>` bot komutu DEĞİL (bota yazılırsa ürün aramasına
    # düşer): CLI'ye ait olduğu açıkça söylenir. Geri çağrı yanıtı ≤ 200 karakter.
    await cb.answer(f"Alındı: {tl(fiyat)}. Ödediğin farklıysa web'deki ürün "
                    f"sayfasından ya da CLI'de düzelt: aldim {izleme_id} <fiyat>")


@ozel.callback_query(F.data.startswith("vz:"))
async def vazgec(cb: CallbackQuery) -> None:
    """"↩️ Vazgeç" (E1): "Aldım"ı geri alır; fiyat takibi kaldığı yerden."""
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        try:
            w = izleme_svc.vazgec(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            await cb.answer("Bu ürün listende yok", show_alert=True)
            return
        aktif = bool(w.aktif)
        with contextlib.suppress(Exception):
            await cb.message.edit_reply_markup(reply_markup=_klavye(
                kartlar.urun_klavyesi(izleme_id, aktif, kilitli=False)))
    # Duraklatılmış izlemeyi worker taramaz: "takip sürüyor" demek yanlış olur.
    await cb.answer("Alım geri alındı; fiyat takibi sürüyor" if aktif
                    else "Alım geri alındı; izleme duraklatılmış, sürdürmek için "
                         "▶️ Devam ettir")


@ozel.callback_query(F.data.startswith("he:"))
async def hedef_elle(cb: CallbackQuery) -> None:
    """"✍️ Elle yaz" — hedefi kullanıcı yazsın.

    ÖLÜ DÜĞMEYDİ (bkz. yukarısı). Yüzdelik kısayollar çoğu durumu çözüyor
    ama "şu fiyatın altına insin" demek isteyen kullanıcının başka yolu yoktu.

    DURUM TUTULMUYOR: aiogram FSM yerine Telegram'ın `ForceReply`si
    kullanılıyor. Hangi ürün olduğu, kullanıcının YANITLADIĞI mesajın içinde
    duruyor (`#<id>`) — yani bot yeniden başlasa da akış bozulmuyor. Süreç
    belleğinde durum tutmak, worker/bot yeniden başladığında kullanıcıyı
    yarım kalmış bir diyalogda bırakırdı.
    """
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    await cb.message.answer(
        kartlar.hedef_iste_metni(izleme_id),
        parse_mode="Markdown",
        reply_markup=ForceReply(input_field_placeholder="örn. 45000"))
    # Y1 — akış yeni mesajda sürüyor; kartın klavyesi ilk hâline döner.
    await _hedef_menusunu_kapat(cb.message, izleme_id)
    await cb.answer()


@ozel.message(F.reply_to_message)
async def hedef_yaniti(mesaj: Message) -> None:
    """Kullanıcı `ForceReply` mesajına cevap verdi: hedefi yaz."""
    kaynak = (mesaj.reply_to_message.text or "") if mesaj.reply_to_message else ""
    izleme_id = kartlar.hedef_isteginden_id(kaynak)
    if izleme_id is None:
        # Başka bir mesaja verilmiş yanıt — arama gibi davran.
        await serbest_metin(mesaj)
        return

    hedef = kartlar.sayi_coz(mesaj.text or "")
    if hedef is None:
        await mesaj.answer("Anlamadım. Sadece sayı yaz: `45000`",
                           parse_mode="Markdown")
        return

    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(mesaj.chat.id))
        if k is None:
            await mesaj.answer(kartlar.karsilama(False), parse_mode="Markdown")
            return
        hata = _guncelle(db, k, izleme_id, hedef_fiyat=hedef)
        if hata:
            await mesaj.answer(f"{hata}.")
            return
        w = izleme_svc.izleme_getir(db, k, izleme_id)
        # F3 — `izleme_getir` fiyat yaşını işlemez; "hedefte" kararı yaşa
        # bakar (işlenmemişse `FiyatYasiBilinmiyor`).
        izleme_svc.izlemeleri_isle(db, [w])
        await mesaj.answer(kartlar.hedef_kondu_metni(w, hedef),
                           parse_mode="Markdown",
                           reply_markup=_klavye(
                               kartlar.urun_klavyesi(w.id, w.aktif, kilitli=bool(w.kilitli))))


@ozel.callback_query(F.data.startswith("sl:"))
async def sil(cb: CallbackQuery) -> None:
    """"🗑 Takipten çıkar" — Y1: SİLMEZ, onay ister.

    Eskiden tek dokunuşta siliyordu; telefonda yanlış düğmeye basmak
    izlemeyi ve hedefini geri dönüşsüz götürüyordu. Kart klavyesi onay
    sorusuna döner (`kartlar.silme_onay_klavyesi`); silme `so:` ile olur.

    Onay durumu düğme verisinde (`so:<id>`), süreç belleğinde değil (bkz.
    `hedef_elle`): bot yeniden başlasa da onay düğmesi çalışır. Sahiplik
    burada da denetlenir: başkasının izlemesi için onay sorusu çıkmaz."""
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        try:
            izleme_svc.izleme_getir(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            await cb.answer("Bu ürün listende yok", show_alert=True)
            return
    if not await _klavyeyi_degistir(cb.message, kartlar.silme_onay_klavyesi(izleme_id),
                                    f"sl (izleme={izleme_id})"):
        await cb.answer(SILME_ONAYI_GOSTERILEMEDI, show_alert=True)
        return
    await cb.answer(kartlar.SILME_ONAY_SORUSU)


@ozel.callback_query(F.data.startswith("so:"))
async def sil_onayla(cb: CallbackQuery) -> None:
    """"🗑 Evet, çıkar" — silmenin TEK yolu. Kural `izleme_svc.sil`de:
    sahiplik orada denetlenir (başkasının izlemesi "listende yok" döner).

    İki kez basmak / eski mesajdaki onay: izleme artık yoksa servis
    `IzlemeHatasi` verir, kullanıcı "listende yok" görür, hiçbir şey
    silinmez. Silinen izlemenin kartında düğme kalmaz — hepsi artık boşa
    düşerdi."""
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        try:
            izleme_svc.sil(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            await cb.answer("Bu ürün listende yok", show_alert=True)
            return
    await _klavyeyi_degistir(cb.message, [], f"so (izleme={izleme_id})")
    await cb.answer("Takipten çıkarıldı")


@ozel.callback_query(F.data.startswith("sv:"))
async def sil_vazgec(cb: CallbackQuery) -> None:
    """"↩️ Vazgeç" (silme onayı): hiçbir şey silinmez, kart klavyesi ilk
    hâline döner — durum (duraklatılmış mı, alındı mı) veritabanından."""
    degerler = _cb_degerleri(cb.data, _pozitif_tam)
    if degerler is None:
        await cb.answer(GECERSIZ_DEGER, show_alert=True)
        return
    (izleme_id,) = degerler
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(cb.message.chat.id))
        if k is None:
            await cb.answer("Hesabın bağlı değil", show_alert=True)
            return
        try:
            w = izleme_svc.izleme_getir(db, k, izleme_id)
        except izleme_svc.IzlemeHatasi:
            await cb.answer("Bu ürün listende yok", show_alert=True)
            return
        klavye = kartlar.urun_klavyesi(izleme_id, bool(w.aktif),
                                       kilitli=bool(w.kilitli))
    await _klavyeyi_degistir(cb.message, klavye, f"sv (izleme={izleme_id})")
    await cb.answer("Vazgeçildi; takipten çıkarılmadı")


def _tarayici_durumunu_oku() -> str:
    """`tarayici_durumu` kendi kısa oturumunda: hata (kilitli SQLite, göçü
    uygulanmamış `tarama_turlari`) `link_ekle`nin oturumunu bozmasın."""
    with SessionLocal() as db:
        return tarama_svc.tarayici_durumu(db).ilk_fiyat_metni


async def _ilk_fiyat_metni() -> str:
    """Ekleme onayının ilk fiyat cümlesi. Sorgu bloklayıcı: `ekle` gibi ayrı
    thread'de. Okunamazsa söz VERMEYEN sabite düşülür
    (`tarama_svc.ILK_FIYAT_BEKLER`) ve hata loglanır — ürün zaten kaydedildi,
    onay gitmezse kullanıcı linki yeniden gönderip "zaten izliyorsun" alır."""
    try:
        return await asyncio.to_thread(_tarayici_durumunu_oku)
    except Exception:
        log.exception("Tarayıcı durumu okunamadı; ekleme onayı söz vermeden gidiyor")
        return tarama_svc.ILK_FIYAT_BEKLER


# Filtre ile ayıklayıcı AYNI deseni kullanır (`kartlar.LINK`).
#
# Burada `F.text.regexp(...)` VARDI ve ölçüldü: aiogram onu `re.match` ile
# uyguluyor, yani deseni metnin BAŞINA sabitliyor. "şuna bak https://… fiyatı
# düştü" gibi cümle içine gömülü linkler — Telegram'da en yaygın biçim —
# handler'a hiç ulaşmıyor, arama handler'ına düşüp "ürün bulamadım" cevabı
# alıyordu. `func` ile `search` kullanılıyor.
@ozel.message(F.text.func(lambda t: bool(kartlar.LINK.search(t or ""))))
async def link_ekle(mesaj: Message) -> None:
    """Bota LİNK yapıştırınca ürünü takibe alır.

    NEDEN VAR: bot komutları ürünü listeliyor, hedefini değiştiriyor,
    susturuyor ve siliyordu — ama EKLEYEMİYORDU; yardım metni "siteye link
    yapıştır" diyordu. Yani telefondayken (asıl kullanım biçimi bu) yeni bir
    ürün eklemek için bilgisayara gitmek gerekiyordu. Öncül projede (`tracker`)
    bu vardı ve porta taşınmamıştı.

    İŞ KURALI BURADA YOK: aynı `izleme_svc.ekle` çağrılıyor — yani kota,
    kanonik URL birleştirme, SSRF koruması ve "zaten izliyorsun" kontrolü
    web ile BİREBİR aynı (K13). İkinci bir ekleme yolu yazmak, iki farklı
    davranış demek olurdu.

    Hedef fiyat isteğe bağlı: linkten sonra bir sayı yazılırsa hedef olur
    ("<link> 45000"). Yazılmazsa ürün hedefsiz eklenir, hedef sonra
    karttaki düğmelerden konur.
    """
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(mesaj.chat.id))
        if k is None:
            await mesaj.answer(kartlar.karsilama(False), parse_mode="Markdown")
            return

        url, hedef = kartlar.link_ve_hedef(mesaj.text or "")
        try:
            # `ekle` SSRF kapısında DNS çözer (aglar.url_sorunu) ve veritabanı
            # yazar: ikisi de bloklayıcı. Olay döngüsünü tutmasın diye ayrı
            # thread'de; oturuma bu sırada başka yerden dokunulmaz, `await`
            # bitince döngü thread'inde kullanılmaya devam eder.
            w = await asyncio.to_thread(
                izleme_svc.ekle, db, k, url, hedef_fiyat=hedef)
        except izleme_svc.KotaDoldu as e:
            await mesaj.answer(f"⚠️ {e}")
            return
        except izleme_svc.IzlemeHatasi as e:
            # "Zaten izliyorsun" ve "iç ağ adresi izlenemez" gibi ANLAMLI
            # sebepler; kullanıcıya olduğu gibi söylenir.
            await mesaj.answer(f"⚠️ {e}")
            return

        # Y2 — "birkaç dakika içinde" sözü tarayıcının nabzına bağlı. Ürün
        # artık KAYITLI: durum okunamasa da onay HER durumda gider.
        ilk_fiyat_metni = await _ilk_fiyat_metni()
        await mesaj.answer(kartlar.eklendi_metni(w, hedef, ilk_fiyat_metni),
                           parse_mode="Markdown",
                           reply_markup=_klavye(
                               kartlar.urun_klavyesi(w.id, w.aktif, kilitli=bool(w.kilitli))))


@ozel.message(F.text)
async def serbest_metin(mesaj: Message) -> None:
    """Komut olmayan mesaj: ürün adıyla arama."""
    with SessionLocal() as db:
        k = kullanici_svc.chat_id_ile(db, str(mesaj.chat.id))
        if k is None:
            await mesaj.answer(kartlar.karsilama(False), parse_mode="Markdown")
            return

        # Sorgu ve ürün adı AYNI Türkçe kuralıyla normalleştirilir
        # (`kartlar.arama_anahtari`): "İphone", "IPHONE", "iphone" aynı yere varır.
        sorgu = kartlar.arama_anahtari(mesaj.text or "").strip()
        bulunan = [
            w for w in izleme_svc.izlemeler(db, k)
            if w.product and sorgu in kartlar.arama_anahtari(w.product.ad)
        ]
        if not bulunan:
            await mesaj.answer(
                "Bu isimde bir ürün bulamadım. /liste ile hepsini görebilirsin.")
            return

        w = bulunan[0]
        baglam = urun_svc.baglam(db, w.product)
        metin = kartlar.urun_karti(
            w, None, baglam["yorum"] if baglam else "Henüz yeterli geçmiş yok.")
        await mesaj.answer(
            metin, parse_mode="Markdown",
            reply_markup=_klavye(kartlar.urun_klavyesi(w.id, w.aktif, kilitli=bool(w.kilitli))))


# Router'ın bütün handler'ları yukarıda kayıtlı; dispatcher'a bağlanır.
# Dispatcher'ın KENDİ handler'ları (grupta ret) alt router'lardan önce denenir.
dp.include_router(ozel)


def _gecici_hata_mi(e: Exception) -> bool:
    """Gönderim hatası GEÇİCİ mi (sonra yeniden denenirse düzelebilir)?

    GEÇİCİ (deneme sayacı artmaz → `GeciciHata`):
      - `TelegramNetworkError`: bağlantı hatası ve istek zaman aşımı (aiogram
        ikisini de bununla sarar) — `TelegramEntityTooLarge` HARİÇ;
      - `TelegramServerError` (5xx; `RestartingTelegram` dahil);
      - yalın `TimeoutError` / `ConnectionError`.
    KALICI (eskisi gibi sayaç artar): `TelegramForbiddenError` (403, bot
    engellendi), `TelegramBadRequest` (400, geçersiz sohbet/metin),
    `TelegramNotFound`, `TelegramUnauthorizedError`, `TelegramConflictError`,
    `TelegramMigrateToChat`, `TelegramEntityTooLarge` (413: yeniden denemek
    boyutu küçültmez) ve tanınmayan her istisna.
    `TelegramRetryAfter` (429) ayrı: `SonraDene`."""
    if isinstance(e, TelegramEntityTooLarge):
        return False
    return isinstance(e, (TelegramNetworkError, TelegramServerError,
                          TimeoutError, ConnectionError))


class AiogramPostaci:
    """`gonderici.Postaci` uygulaması — gerçek Telegram gönderimi."""

    def __init__(self, bot: Bot):
        self.bot = bot

    async def gonder(self, chat_id: str, metin: str,
                     klavye: list[list[dict]] | None = None) -> bool:
        # Klavyesiz çağrı eskisiyle BİREBİR aynı kalır (`reply_markup`
        # hiç geçilmez); düğmeler yalnızca klavye verildiyse eklenir.
        if klavye:
            # Düğmeler süs, uyarının kendisi değil: Telegram klavyeyi (ör.
            # `url` düğmesindeki adresi) reddederse aynı hata her turda
            # tekrarlanır, deneme sayacı dolar ve uyarı HİÇ gitmezdi. Klavye
            # kurulamazsa ya da klavyeli gönderim hata verirse aynı metin bir
            # kez klavyesiz denenir. 429 bunun dışında: hız sınırı klavyeden
            # değil, tur durmalı. Geçici hata (ağ/zaman aşımı/5xx) da öyle:
            # sorun klavyede değil, ikinci deneme de aynı kesintiye çarpar.
            try:
                await self.bot.send_message(chat_id, metin, parse_mode="Markdown",
                                            reply_markup=_klavye(klavye))
                return True
            except TelegramRetryAfter as e:
                raise SonraDene(e.retry_after) from e
            except Exception as e:
                if _gecici_hata_mi(e):
                    raise GeciciHata(str(e)) from e
                log.warning("Klavyeli gönderim başarısız (chat=%s), klavyesiz "
                            "yeniden deneniyor: %s", chat_id, e)
        try:
            await self.bot.send_message(chat_id, metin, parse_mode="Markdown")
            return True
        except TelegramRetryAfter as e:
            # 429 kalıcı hata DEĞİL: deneme sayacı yanmasın, tur dursun.
            raise SonraDene(e.retry_after) from e
        except Exception as e:
            if _gecici_hata_mi(e):
                # Kesinti uyarıda değil Telegram/ağda: sayaç yanmasın.
                raise GeciciHata(str(e)) from e
            log.warning("Telegram gönderimi başarısız (chat=%s): %s", chat_id, e)
            return False


def bot_olustur() -> Bot | None:
    """Token yoksa None — bot isteğe bağlı bir bileşendir, yokluğu sistemi
    durdurmaz (web tek başına tamamen çalışır)."""
    token = ayarlar().telegram_bot_token
    if not token:
        log.info("TELEGRAM_BOT_TOKEN yok — bot devre dışı")
        return None
    return Bot(token=token)


async def _durdurulana_kadar_bekle() -> None:
    """Token yokken süreç ÇIKMAZ, boşta bekler.

    Eskiden hemen 0 ile çıkıyordu. compose'da `restart: unless-stopped`
    çıkış kodu ne olursa olsun yeniden başlatır: token tanımlamamış bir
    kurulumda bot konteyneri sonsuz bir başla-çık döngüsüne giriyor ve
    günlüğü dolduruyordu. Politikayı `on-failure` yapmak çözüm değil — o
    zaman temiz kapanan (0) gerçek bot da makine yeniden başlayınca geri
    gelmezdi.

    Sinyal işleyicileri açıkça kurulur: konteynerde bu süreç PID 1'dir ve
    PID 1 işleyicisi olmayan SIGTERM'i YOK SAYAR — `docker stop` 10 saniye
    bekleyip öldürmek zorunda kalırdı. Windows'ta `add_signal_handler` yok;
    orada Ctrl+C zaten KeyboardInterrupt ile keser.
    """
    log.info("Bot boşta bekliyor; token tanımlayıp yeniden başlatınca çalışır")
    dur = asyncio.Event()
    dongu = asyncio.get_running_loop()
    for sinyal in (signal.SIGTERM, signal.SIGINT):
        with contextlib.suppress(NotImplementedError):
            dongu.add_signal_handler(sinyal, dur.set)
    await dur.wait()


async def calistir() -> None:
    """Uzun yoklama ile bot döngüsü. `python -m keepmoney.bot` ile çalışır."""
    bot = bot_olustur()
    if bot is None:
        await _durdurulana_kadar_bekle()
        return
    log.info("Telegram botu başlatılıyor (uzun yoklama)")
    await dp.start_polling(bot)
