"""Tarama zamanlayıcısı — worker sürecinin ana döngüsü.

KARAR: Redis + arq/Celery YOK (bkz. docs/MIMARI.md K24).

Kuyruk altyapısı, "kullanıcı bir iş tetikler, N worker paylaşır" problemini
çözer. Bizim iş bu değil: periyodik olarak *sırası gelmiş* ürünleri taramak.
Sıranın kendisi zaten veritabanında duruyor (`Product.son_kontrol` +
`kontrol_araligi_dk`) — yani DB kuyruğun ta kendisi. Üstüne Redis koymak,
aynı bilgiyi ikinci bir yerde tutmak ve yeni bir arıza noktası eklemek olurdu.

Bu döngü tek süreçte çalışır ve şunu yapar:
  1. sırası gelen ürünleri tara
  2. bekleyen uyarıları Telegram'a ilet
  3. ölçümleri güncelle
  4. uyu

Bu süreçten birden çok çalıştırmak VERİ açısından güvenli: `tur_calistir`
her ürünü taramadan önce süreli bir kira (`Product.kira_bitis`) alır, iki
süreç aynı ürünü taramaz (MIMARI K67). `SKIP LOCKED` gerekmez, SQLite'ta da
çalışır. Uyarı iletimi (adım 2) de aynı desenle korunur
(`Alert.gonderim_kira_bitis`): iki süreç aynı uyarıyı iki kez göndermez.

Ama süreçler birbirini GÖRMEZ: `HostThrottle` (host başına asgari aralık ve
bot koruması cezası) ile `TUR_ARALIGI_SN` süreç içi durumdur. N süreç aynı
mağazaya, tek sürecin ayarladığı hızın yaklaşık N katıyla istek atabilir ve
birinin aldığı ceza diğerlerine geçmez. Hız sınırı ancak tek süreçle
korunur; birden çok süreç çalıştırmak bu sınırı gevşetir.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import threading
import time

from prometheus_client import start_http_server

from .ayarlar import ayarlar
from .cekici import HttpCekici
from .db import SessionLocal
from .gunluk import log
from .models import Alert, Product
from .olcumler import bayat_urun, bekleyen_uyari, izlenen_urun, tarama_turu_suresi
from .servisler import urun as urun_svc
from .throttle import HostThrottle
from .worker import Tarayici

logger = log("keepmoney.zamanlayici")

TUR_ARALIGI_SN = 60          # her dakika "sırası gelen var mı" diye bak
TUR_BASINA_URUN = 50
BAYATLIK_SAAT = urun_svc.BAYATLIK_SAAT   # tanım servis katmanında

# Ölçüm ucunun bağlanacağı adres. Varsayılan YALNIZCA yerel: kimliksiz uç
# (tarama ölçümleri, domain adları) 0.0.0.0'da ağa açılıyordu. Konteynerde
# Prometheus başka bir konteynerden kazıyacaksa `0.0.0.0` verilmeli.
# `ayarlar.py`'de karşılığı yok; doğrudan ortamdan okunur (.env OKUNMAZ).
METRIK_ADRESI_DEGISKENI = "KEEPMONEY_TARAYICI_METRIK_ADRESI"
VARSAYILAN_METRIK_ADRESI = "127.0.0.1"


class Zamanlayici:
    def __init__(self) -> None:
        # Throttle SÜREÇ ÖMRÜ BOYUNCA tekil olmalı: host cezaları turlar
        # arasında hatırlanmazsa, engellenen siteye her turda yeniden gidilir.
        self.throttle = HostThrottle()
        self.cekici = HttpCekici()
        self._dur = asyncio.Event()
        # Tur ayrı bir thread'de koşuyor ve asyncio olayını göremez; ona
        # thread-güvenli bir olay verilir, `tur_calistir` her ürün arasında
        # bakar. Yoksa SIGTERM yalnızca bir sonraki uykuyu kesiyordu.
        self._tarama_dur = threading.Event()

    def durdur(self) -> None:
        logger.info("kapanma_istendi")
        self._tarama_dur.set()
        self._dur.set()

    async def tur(self) -> None:
        baslangic = time.monotonic()
        with SessionLocal() as db:
            tarayici = Tarayici(db, self.cekici, self.throttle,
                                durdurma=self._tarama_dur)

            # Tarama senkron ve I/O ağırlıklı — olay döngüsünü bloklamasın.
            sonuc = await asyncio.to_thread(tarayici.tur_calistir, TUR_BASINA_URUN)

            if sonuc.taranan_urun:
                logger.info(
                    "tarama_turu",
                    urun=sonuc.taranan_urun,
                    okunan=sonuc.okunan_kaynak,
                    basarisiz=sonuc.basarisiz_kaynak,
                    ertelenen=sonuc.ertelenen_kaynak,
                    fiyat_degisen=sonuc.fiyat_degisen,
                    uyari=sonuc.uretilen_uyari,
                    hata=len(sonuc.hatalar),
                )

            await self._uyarilari_ilet(db)
            self._olcumleri_guncelle(db)

        tarama_turu_suresi.observe(time.monotonic() - baslangic)

    async def _uyarilari_ilet(self, db) -> None:
        """Bot yapılandırılmamışsa sessizce atlanır — uyarılar web'de durur."""
        try:
            from .bot.gonderici import bekleyenleri_gonder
            from .bot.uygulama import AiogramPostaci, bot_olustur
        except ImportError:
            return                      # aiogram kurulu değil, bot isteğe bağlı

        bot = bot_olustur()
        if bot is None:
            return
        try:
            await bekleyenleri_gonder(db, AiogramPostaci(bot))
        finally:
            with contextlib.suppress(Exception):
                await bot.session.close()

    def _olcumleri_guncelle(self, db) -> None:
        izlenen_urun.set(db.query(Product).count())
        bekleyen_uyari.set(
            db.query(Alert).filter(Alert.telegram_gonderildi.is_(False)).count())

        # "24 saattir okunamayan ürün": son BAŞARILI okumaya bakılır ve
        # yalnızca taranması beklenen (en az bir aktif izlemesi olan) ürün
        # sayılır. Tanım servis katmanında tek yerde; `/api/sistem/ozet` de
        # aynı fonksiyonu çağırır (gerekçeler orada).
        bayat_urun.set(urun_svc.bayat_urun_sayisi(db))

    async def calistir(self) -> None:
        logger.info("zamanlayici_basladi", aralik_sn=TUR_ARALIGI_SN)
        try:
            while not self._dur.is_set():
                try:
                    await self.tur()
                except Exception as e:
                    # Tek turun hatası döngüyü ÖLDÜRMEZ. Bu süreç 7/24
                    # ayakta kalmalı; geçici bir DB/ağ hatası yüzünden
                    # durursa tüm tarama durur.
                    logger.exception("tur_hatasi", hata=str(e))

                with contextlib.suppress(TimeoutError, asyncio.TimeoutError):
                    await asyncio.wait_for(self._dur.wait(), TUR_ARALIGI_SN)
        finally:
            self.cekici.kapat()
            logger.info("zamanlayici_durdu")


def metrik_ucunu_ac() -> None:
    """Tarayıcı sürecinin KENDİ ölçüm ucu.

    Zorunlu, süs değil: bu sürecin sayaçları (`kaynak_okuma`, `fiyat_guveni`,
    `bayat_urun` …) API sürecinin belleğinde YOKTUR — `prometheus_client`in
    kayıt defteri süreç içidir. Bu uç açılmazsa ölçümler hiçbir yere ulaşmaz:
    kod çalışır, sayaçlar artar, panolar boş kalır ve scraping'in sessizce
    bozulduğunu kimse görmez. Ölçümlerin varlık sebebi tam da buydu.

    Ayrı port = ayrı Prometheus hedefi. İki süreç aynı metriği farklı
    değerlerle bildirmez, çünkü metrik kümeleri kesişmiyor.
    """
    port = ayarlar().tarayici_metrik_portu
    if port <= 0:
        logger.info("metrik_ucu_kapali")
        return
    adres = (os.environ.get(METRIK_ADRESI_DEGISKENI, "").strip()
             or VARSAYILAN_METRIK_ADRESI)
    try:
        start_http_server(port, addr=adres)
        logger.info("metrik_ucu_acildi", port=port, adres=adres)
    except OSError as e:
        # Port meşgulse tarama DURMAZ: ölçüm kaybı, tarama kaybından iyidir.
        logger.warning("metrik_ucu_acilamadi", port=port, adres=adres, hata=str(e))


def tarayici_motorunu_denetle() -> None:
    """`render: true` isteyen kural var ama Playwright yoksa YÜKSEK SESLE söyle.

    Bu sessiz arıza gerçek bir açıktı: akakçe, cimri ve trendyol kuralları
    `render: true` istiyor, Docker imajında ise Playwright kurulu DEĞİLDİ.
    Çekim zinciri sessizce `requests`e düşüyor, o üç kaynaktan hiç fiyat
    gelmiyor ve hiçbir log "eksik bağımlılık" demiyordu. Üstelik en kritik
    kaynaklar bunlar: "10 mağaza yerine 1 toplayıcı sayfası oku" stratejisinin
    tamamı onların üstünde duruyor.

    Süreci DURDURMUYORUZ — diğer siteler çalışmaya devam etmeli. Ama bu
    durumun görünmez kalması kabul edilemez.
    """
    from . import siteler
    from .cekici import playwright_var_mi

    if playwright_var_mi():
        return
    gerekenler = sorted(
        d for d in siteler.tanimli_siteler() if siteler.kural(d).get("render"))
    if not gerekenler:
        return
    logger.warning(
        "tarayici_motoru_yok",
        etkilenen=gerekenler,
        cozum="pip install playwright && playwright install chromium",
        sonuc="bu sitelerden fiyat okunamayacak")


def kapanma_sinyallerini_bagla(dongu, durdur) -> None:
    """SIGTERM/SIGINT (Windows'ta varsa SIGBREAK) gelince `durdur` çağrılsın.

    Unix'te `loop.add_signal_handler`. Windows'ta (Proactor döngüsü) o
    `NotImplementedError` verir; eskiden hata yutulup HİÇBİR işleyici
    kurulmuyordu, yani nazik kapanma yoktu (Ctrl+C asyncio'yu keser, tur
    thread'i yarım kalırdı). Yedek yol: `signal.signal`. İşleyici olay
    döngüsünün dışında (ana thread'in sinyal bağlamında) koşar; asyncio
    olayına doğrudan dokunmasın diye `durdur` `call_soon_threadsafe` ile
    döngüye devredilir (Windows'ta asyncio uyanma tanıtıcısını kendisi kurar).
    """
    sinyaller = [signal.SIGTERM, signal.SIGINT]
    sigbreak = getattr(signal, "SIGBREAK", None)     # yalnızca Windows
    if sigbreak is not None:
        sinyaller.append(sigbreak)

    def devret(*_):
        dongu.call_soon_threadsafe(durdur)

    for sinyal in sinyaller:
        try:
            dongu.add_signal_handler(sinyal, durdur)
        except NotImplementedError:
            signal.signal(sinyal, devret)


async def main() -> None:
    from .gunluk import kur

    kur()
    metrik_ucunu_ac()
    tarayici_motorunu_denetle()
    z = Zamanlayici()

    # Nazik kapanma: konteyner SIGTERM gönderir; yarım kalan tur bitsin,
    # tarayıcı düzgün kapansın.
    kapanma_sinyallerini_bagla(asyncio.get_running_loop(), z.durdur)

    await z.calistir()


if __name__ == "__main__":
    asyncio.run(main())
