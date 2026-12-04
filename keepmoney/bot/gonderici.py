"""Uyarı gönderici — DB'deki uyarıları Telegram'a iletir.

ÜRETİM ile İLETİM bilerek ayrı (outbox kalıbı):
  worker → Alert satırı yazar (telegram_gonderildi=False)
  gönderici → iletir, bayrağı çevirir

Neden ayrı: Telegram kesintisi tarama turunu durdurmamalı; uyarı da
kaybolmamalı. Worker'ın içinden HTTP çağırmak ikisini de riske atardı — tarama
yavaşlar, hata anında uyarı buharlaşır. Outbox kalıbı bunun standart cevabıdır.

Gönderim başarısızsa bayrak çevrilmez → sonraki turda yeniden denenir.

ÇOKLU WORKER: her uyarı göndermeden önce süreli bir kirayla SAHİPLENİLİR
(`Alert.gonderim_kira_bitis`, `_sahiplen`) — iki süreç aynı uyarıyı iki kez
göndermez. Ürün taramasındaki kirayla aynı desen (MIMARI K67).

ERTELEME: `Alert.iletim_sonrasi` gelecekteyse (ör. sessiz saatte yazılmış
uyarı) o an gelene kadar seçilmez; NULL ya da geçmişse hemen iletilir.

ÇOK ESKİ UYARI İLETİLMEZ: `created_at`i `ILETIM_EN_COK_GUN` günden eski
uyarı (tür ayırmadan) seçilmez ve sahiplenilmez. Worker ile bot elle
açılıyor; bot günler sonra açılınca 11 gün önceki "hedefte" uyarısı
Telegram'a gidiyordu, oysa fiyat iddiası çoktan geçersiz. Eski uyarıya
dokunulmaz — bayrak False kalır (gönderilmedi), sayaç artmaz, kira alınmaz;
uyarı web'de ve CLI'da görünmeye devam eder. Sınır dahil: tam 7 gün önceki
uyarı hâlâ iletilir.
"""
from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from sqlalchemy import update
from sqlalchemy.orm import Session

from ..models import Alert
from ..servisler import iletim as iletim_svc
from ..servisler import uyari as uyari_svc

# Seçim kuralının sabitleri servis katmanında (`servisler/iletim.py`): ölçüm
# ve CLI de "gidecek uyarı"yı oradan okur. Buradan da içe aktarılabilsinler.
from ..servisler.iletim import ILETIM_EN_COK_GUN, TELEGRAM_AZAMI_DENEME  # noqa: F401
from ..zaman import utc_simdi
from .kartlar import uyari_klavyesi, uyari_mesaji

log = logging.getLogger("keepmoney.bot.gonderici")

# Tek turda gönderilecek azami uyarı. Telegram bot API'si sohbet başına
# ~1 mesaj/sn kabul eder; toplu birikmede kullanıcıyı da bombalamayalım.
TUR_BASINA_LIMIT = 30

# `TELEGRAM_AZAMI_DENEME` (bir uyarı kaç kez denenince bırakılır) ve
# `ILETIM_EN_COK_GUN` (bundan eski uyarı iletilmez) gerekçeleriyle birlikte
# `servisler/iletim.py`'de.

# Gönderim kirasının süresi. Normalde kira gönderimden hemen sonra kalkar;
# bu süre yalnızca süreç gönderim SIRASINDA çökerse devreye girer — uyarı en
# geç bu kadar sonra başka bir sürece geçer. Tek bir Telegram çağrısı
# saniyeler sürer; süre bunun çok üstünde ki yavaş bir gönderim sürerken kira
# dolup ikinci süreç aynı uyarıyı göndermesin.
GONDERIM_KIRASI_DK = 5


class SonraDene(Exception):
    """Postacının "şimdi değil" sinyali (Telegram 429 / `RetryAfter`).

    Bool dönüşü iki durumu taşıyordu: gitti / gitmedi. Hız sınırı üçüncü
    durum: uyarı kusurlu DEĞİL, yalnızca şimdi gönderilemiyor. Bool'a
    sıkıştırıldığında 429 kalıcı hata gibi sayılıyor, deneme sayacını
    yakıyordu — birikmiş uyarılar 5 hız sınırı turunda Telegram'a hiç
    gitmeden bırakılabiliyordu. İstisna olarak eklendi ki arayüz geriye
    uyumlu kalsın: yalnızca bool dönen postacılar aynen çalışır.
    """

    def __init__(self, bekle_sn: float | None = None):
        super().__init__(f"{bekle_sn} sn sonra yeniden dene")
        self.bekle_sn = bekle_sn


class GeciciHata(Exception):
    """Postacının "Telegram'a şu an ulaşılamıyor" sinyali (ağ hatası, zaman
    aşımı, Telegram 5xx).

    `SonraDene` gibi: uyarıda kusur yok, deneme sayacı ARTMAZ. Eskiden bu
    hatalar `False` döndürüp sayacı yakıyordu; `TELEGRAM_AZAMI_DENEME` (5)
    dakikalık turlarla ~5 dakikaya denk geldiği için o kadar süren bir
    kesinti uyarıları kalıcı olarak bırakırdı. Kalıcı hatalar (403 engellendi,
    400 geçersiz sohbet…) `False` olarak dönmeye devam eder ve sayılır."""


class Postaci(Protocol):
    """Gönderim arayüzü. Testler sahte bir uygulama verir — gerçek ağa
    çıkmadan tüm akış doğrulanabilsin.

    `True` = gönderildi, `False` = gönderilemedi (deneme sayılır).
    Hız sınırında `SonraDene`, geçici kesintide (ağ/zaman aşımı/5xx)
    `GeciciHata` yükseltilebilir: deneme SAYILMAZ, tur durur.

    `klavye` (D3) isteğe bağlı: `kartlar` biçiminde satır içi düğmeler.
    Gönderici onu YALNIZCA düğme varken geçirir — klavyesiz uyarıda çağrı
    `gonder(chat_id, metin)` olarak kalır, eski postacılar aynen çalışır.
    """

    async def gonder(self, chat_id: str, metin: str,
                     klavye: list[list[dict]] | None = None) -> bool: ...


def _uyari_klavyesi(uyari: Alert) -> list[list[dict]] | None:
    """Uyarının düğmeleri; izlemesi yoksa (silinmiş ya da set uyarısı) None.

    Düğmeler süs, uyarının kendisi değil: klavye kurulurken bir hata çıkarsa
    uyarı düğmesiz düz metin olarak gider — deneme sayacı yanmaz, kira
    asılı kalmaz.
    """
    if uyari.watch_id is None or uyari.watch is None:
        return None
    try:
        return uyari_klavyesi(uyari.watch_id, uyari_svc.magaza_url(uyari))
    except Exception as e:                        # düğme yüzünden uyarı düşmesin
        log.warning("Uyarı %s klavyesi kurulamadı, düz metin gidiyor: %s",
                    uyari.id, e)
        return None


def _sahiplen(db: Session, uyari_id: int) -> bool:
    """Uyarıyı bu süreç adına kiralar; başka süreçteyse ya da artık
    bekleyen değilse False.

    Tek koşullu UPDATE + hemen commit — "oku, boşsa yaz" iki adım olsaydı
    iki süreç aynı anda "boş" okuyup ikisi de gönderirdi. Koşulda "hâlâ
    bekliyor" (gönderilmemiş, eşik aşılmamış, çok eski değil) da var: başka süreç uyarıyı
    az önce gönderip kirayı bıraktıysa bu sürecin elindeki liste eskidir.
    Commit oturumdaki nesneleri expire eder; uyarı taze okunur.

    "Hâlâ bekliyor" ve "kirasız" seçimle AYNI koşullardır
    (`servisler/iletim.py`): iki kapı aynı kuralı söyler.
    """
    simdi = utc_simdi()
    sonuc = db.execute(
        update(Alert)
        .where(Alert.id == uyari_id,
               iletim_svc.bekliyor(simdi),
               iletim_svc.kirasiz(simdi))
        .values(gonderim_kira_bitis=simdi + timedelta(minutes=GONDERIM_KIRASI_DK))
        .execution_options(synchronize_session=False))
    db.commit()
    return sonuc.rowcount == 1


async def bekleyenleri_gonder(db: Session, postaci: Postaci,
                              limit: int = TUR_BASINA_LIMIT) -> int:
    """İletilmemiş uyarıları gönderir, gönderilen sayısını döner.

    Kirası süren uyarı (başka süreç şu an gönderiyor) seçilmez; asıl kapı
    yine de `_sahiplen` — seçim ile sahiplenme arasında başka süreç
    uyarıyı alabilir.

    Seçim kuralı (zamanı gelmemiş `iletim_sonrasi`, çok eski uyarı, tükenmiş
    deneme sorguda elenir) servis katmanında: `iletim_svc.iletilecekleri_sec`.
    """
    simdi = utc_simdi()
    bekleyen = iletim_svc.iletilecekleri_sec(db, simdi, limit)
    if not bekleyen:
        return 0

    # chat_id'leri tek sorguda çöz (uyarı başına sorgu atmayalım)
    chatler = iletim_svc.sohbet_kimlikleri(db, {a.user_id for a in bekleyen})

    gonderilen = 0
    for uyari in bekleyen:
        chat_id = chatler.get(uyari.user_id)
        if not chat_id:
            # Kullanıcı Telegram'ı bağlamamış — uyarı web'de duruyor, iletim
            # gerekmiyor. Bayrağı çevir ki her turda yeniden denenmesin.
            # Kira gerekmez: iki süreç aynı bayrağı çevirse de sonuç aynı.
            uyari.telegram_gonderildi = True
            continue

        # Kimlik sahiplenmeden ÖNCE alınır (sahiplenme commit'i nesneyi
        # expire eder). Sahiplenilemeyen uyarı başka süreçte — atlanır.
        if not _sahiplen(db, uyari.id):
            continue

        klavye = _uyari_klavyesi(uyari)
        try:
            metin = uyari_mesaji(uyari, simdi=utc_simdi())
            if klavye:
                basarili = await postaci.gonder(chat_id, metin, klavye=klavye)
            else:
                basarili = await postaci.gonder(chat_id, metin)
        except (SonraDene, GeciciHata) as e:
            # Hız sınırı ya da geçici kesinti: bu uyarı da kalanlar da sonraki
            # tura. Sayaç ARTMAZ — uyarıda kusur yok; devam etmek yalnızca
            # sınırı/kesintiyi uzatır (kesintide her uyarı zaman aşımına kadar
            # beklerdi). Kira HEMEN bırakılır: sorun bu sürece değil bota/ağa
            # ait, düzelince hangi süreç önce gelirse o göndersin.
            uyari.gonderim_kira_bitis = None
            if isinstance(e, SonraDene):
                log.info("Telegram hız sınırı (%s sn) — tur durduruldu, "
                         "kalanlar sonraki tura", e.bekle_sn)
            else:
                log.warning("Telegram'a ulaşılamadı (%s) — tur durduruldu, "
                            "deneme sayılmadı, sonraki turda yeniden denenecek", e)
            break
        except Exception as e:                    # ağ hatası turu düşürmesin
            log.warning("Uyarı %s iletilemedi: %s", uyari.id, e)
            basarili = False

        # Kira, sonuç ne olursa olsun bırakılır ve sonuçla AYNI commit'te
        # yazılır. (Gönderim kira süresini aşarsa uyarı o arada başka sürece
        # geçmiş olabilir; süre tek Telegram çağrısının çok üstünde seçildi.)
        uyari.gonderim_kira_bitis = None
        if basarili:
            uyari.telegram_gonderildi = True
            gonderilen += 1
            # HER başarılı gönderimden sonra kalıcılaştır: commit yalnızca
            # turun sonunda olsaydı, süreç ortada ölünce zaten gönderilmiş
            # uyarılar sonraki turda YENİDEN giderdi (kullanıcıya çift mesaj).
            db.commit()
            continue

        # BAŞARISIZ. Bayrak ÇEVRİLMEZ (gönderilmedi), ama deneme sayılır:
        # eşiği aşan uyarı bir daha çekilmez ve kuyruğun başını tıkamaz.
        uyari.telegram_deneme = (uyari.telegram_deneme or 0) + 1
        if uyari.telegram_deneme >= TELEGRAM_AZAMI_DENEME:
            log.warning(
                "Uyarı %s %s denemeden sonra bırakıldı (chat=%s) — "
                "kullanıcı botu engellemiş olabilir; uyarı web'de duruyor",
                uyari.id, uyari.telegram_deneme, chat_id)
        # Başarısızlıkta kira HEMEN (sayaçla birlikte) kalıcılaşır: tur
        # sonuna bırakılsaydı uyarı, bu tur bitene kadar diğer süreçlere
        # kilitli kalırdı.
        db.commit()

    db.commit()
    if gonderilen:
        log.info("%s uyarı Telegram'a iletildi", gonderilen)
    return gonderilen


# ── Yapılandırılmış botla iletim (zamanlayıcı ve CLI `tara` ortak yolu) ──

@dataclass
class IletimSonucu:
    """`yapilandirilmis_botla_gonder` sonucu.

    `yapilandirildi` False: Telegram yapılandırılmamış (token yok ya da
    aiogram kurulu değil) — hiçbir şey denenmedi, uyarılar web'de durur.
    `gonderilen`: bu çağrıda Telegram'a giden uyarı sayısı. Geçici kesinti
    (`GeciciHata`) ve hız sınırı burada HATA DEĞİL: gönderici turu durdurur,
    bekleyenler bir sonraki tetikte yeniden denenir (MIMARI K77).
    `kesildi`: gönderim bu çağrıda `SonraDene` ya da `GeciciHata` ile
    kesildi. Zamanlayıcı buna bakıp o turun kalanında ara iletim yapmaz."""

    yapilandirildi: bool
    gonderilen: int = 0
    kesildi: bool = False


class _KesintiGozcusu:
    """Postacıyı saran ince katman: içinden `SonraDene`/`GeciciHata` geçti mi
    diye bakar, istisnayı AYNEN yeniden yükseltir.

    Neden sarmalayıcı: `bekleyenleri_gonder` bu iki istisnada döngüyü kırıp
    sayı (`int`) döndürüyor. Dönüşünü değiştirmek onu kullanan çağıranları ve
    testleri bozardı. Kesintiyi postacı katında görmek aynı bilgiyi veriyor,
    çünkü gönderici bu istisnaların her birinde döngüyü kırıyor. Çağrı biçimi
    korunur: klavye yoksa `gonder(chat_id, metin)` çağrılır (eski postacılar)."""

    def __init__(self, postaci: Postaci):
        self.postaci = postaci
        self.kesildi = False

    async def gonder(self, chat_id: str, metin: str,
                     klavye: list[list[dict]] | None = None) -> bool:
        try:
            if klavye:
                return await self.postaci.gonder(chat_id, metin, klavye=klavye)
            return await self.postaci.gonder(chat_id, metin)
        except (SonraDene, GeciciHata):
            self.kesildi = True
            raise


@contextlib.asynccontextmanager
async def _yapilandirilmis_postaci() -> AsyncIterator[Postaci | None]:
    """Gerçek postacı; Telegram yapılandırılmamışsa None. Bot oturumu çıkışta
    kapanır. Testler bunu sahte postacıyla değiştirir (gerçek ağ yok)."""
    try:
        from .uygulama import AiogramPostaci, bot_olustur
    except ImportError:                 # aiogram kurulu değil, bot isteğe bağlı
        yield None
        return
    bot = bot_olustur()
    if bot is None:
        yield None
        return
    try:
        yield AiogramPostaci(bot)
    finally:
        with contextlib.suppress(Exception):
            await bot.session.close()


async def yapilandirilmis_botla_gonder(db: Session) -> IletimSonucu:
    """Bekleyen uyarıları yapılandırılmış botla iletir.

    Zamanlayıcı (tur sırasında ve sonunda) ve CLI `tara` bu tek yolu
    kullanır; sessiz saat (`iletim_sonrasi`) ve K77 kuralları
    `bekleyenleri_gonder`'de olduğu için hepsinde aynen geçerlidir.
    Beklenmeyen hata dışarı çıkar; çağıran taramayı düşürmeden yakalar."""
    async with _yapilandirilmis_postaci() as postaci:
        if postaci is None:
            return IletimSonucu(yapilandirildi=False)
        gozcu = _KesintiGozcusu(postaci)
        gonderilen = await bekleyenleri_gonder(db, gozcu)
        return IletimSonucu(yapilandirildi=True, gonderilen=gonderilen,
                            kesildi=gozcu.kesildi)
