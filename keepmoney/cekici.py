"""Sayfa çekme — HTTP zinciri.

Bilinçli olarak İNCE tutuldu: burada iş mantığı yok, sadece "URL ver, HTML al".
Tüm karar verme (fiyat güvenilir mi, alarm gitmeli mi) yukarıdaki saf
katmanlarda. Böylece worker, gerçek ağa çıkmadan sahte bir çekiciyle
uçtan uca test edilebiliyor.

ZİNCİR — ucuzdan pahalıya:
    requests       ~1 sn, ihmal edilebilir kaynak      ← siteler'in çoğu
    Playwright     ~8 sn + ~250 MB RAM                 ← SON ÇARE

ENGELDE DURULUR (M2, karar S1): 403/429 ya da güçlü engel imzası görülünce
üst katmana tırmanılmaz; bot duvarı aşılmaz, kaynak engelli sayılır. Üst
katmana yalnızca sayfa işe yaramadığında AMA engel görülmediğinde geçilir
(gövde yok/ağ hatası ya da zayıf iz + fiyat yok: JS gerekebilir).

Playwright oranı bu ürünün maliyetini belirleyen tek sayıdır. Bir siteyi
`render: true` yapmadan önce gerçekten gerekli mi diye bak — varsayılan
zincir çoğu Türk e-ticaret sitesinde JSON-LD sayesinde `requests` ile çalışır.
"""
from __future__ import annotations

import codecs
import random
import re
import time
from dataclasses import dataclass, replace
from typing import Protocol
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import siteler
from .aglar import (
    MAKS_GOVDE_BAYT,
    MAKS_YONLENDIRME,
    GuvensizHedef,
    dogrula,
    guvenli_mi,
)
from .ayarlar import ayarlar
from .gunluk import log as _log

log = _log("keepmoney.cekici")
from .ayikla import engel_mi, guclu_engel_mi

VARSAYILAN_ZAMAN_ASIMI = 25

# Sabit beklemeden SONRA fiyat elemanı için tanınan ek süre (bkz.
# `_fiyati_bekle`). Üst sınır: yavaş bir sayfa uğruna tarama bütçesini
# tüketmeyelim — fiyatı GERÇEKTEN olmayan sayfa da var ve o durumda bu süre
# tamamen boşa gider. `render: true` olan sayfalarda en kötü senaryo
# bekleme_sn + bu değer.
# TARAYICI KAÇ GEZİNMEDE BİR YENİLENİR.
#
# ÖLÇÜLDÜ, tahmin edilmedi: tek bir chromium sayfası yeniden kullanılarak
# 60 gezinme yapıldı ve RSS 366 MB'den 761 MB'ye çıktı — gezinme başına
# ~6,6 MB, PLATO YOK, büyüme baştan sona doğrusal. 35 ürünün saatlik
# taranmasında bu günde ~5,5 GB demek: `tarayici` konteyneri bir günü
# doldurmadan OOM ile ölür. Süreç ölmeden de zarar verir — bellek baskısı
# altında sayfa yüklemeleri yavaşlar ve zaman aşımına düşer.
#
# 40 seçildi: ölçülen eğimle ~264 MB büyüme, yani taban (~366 MB) ile
# birlikte tepe ~630 MB. Yeniden başlatma maliyeti 1-2 sn ve 40 gezinmeye
# bölünüyor — tarama turu yanında görünmez.
AZAMI_GEZINME = 40

FIYAT_EK_BEKLEME_SN = 6

# HTML gövdesinden karakter kodlaması sezme. requests, `Content-Type` başlığı
# charset taşımayan `text/*` yanıtlarında RFC 2616 gereği ISO-8859-1 varsayar;
# Türk e-ticaret sitelerinin çoğu UTF-8 ama charset'i yalnızca <meta> ile
# bildiriyor. Bu varsayıma uyulursa "Ekran Kartı" → "Ekran KartÄ±" olur ve
# bozuk ad kullanıcıya ürün adı diye gösterilir.
_META_KODLAMA = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?\s*([a-zA-Z0-9_\-]+)""", re.IGNORECASE)

TARAYICI_IZLERI = [
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
     "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
]


@dataclass(frozen=True)
class Cekim:
    """Tek bir çekme denemesinin sonucu."""
    html: str | None = None
    http_kodu: int | None = None
    hata: str | None = None
    yontem: str = "yok"          # requests | playwright
    # Zincirde DENENEN tüm katmanlar. `yontem` yalnızca döndürülen yanıtın
    # katmanını söylüyor; hiçbiri temiz değilken gövdesi olan İLK deneme
    # dönüyor, yani `yontem="requests"` görünüyor. Bu, "tarayıcı hiç
    # denenmedi" izlenimi veriyordu — tanı sırasında tam olarak bu yanlış
    # sonuca varıldı ve merdiven bozuk sanıldı. Gerçekte üçü de denenmişti.
    denenenler: tuple[str, ...] = ()

    @property
    def basarili(self) -> bool:
        return bool(self.html) and self.http_kodu not in (403, 429)

    @property
    def engellendi(self) -> bool:
        return self.http_kodu in (403, 429)

    @property
    def sunucu_hatasi(self) -> bool:
        """5xx: sunucu yanıt verdi ama sayfayı vermedi. Gövdesi olsa bile
        OKUMA DEĞİLDİR (worker ayıklayıcıya göndermez, bkz. M3) ve ENGEL
        DEĞİLDİR. `basarili`/`_kullanilabilir` bilerek değiştirilmedi: zincirin
        5xx'te tırmanıp tırmanmayacağı ayrı bir karar (M2)."""
        return self.http_kodu is not None and 500 <= self.http_kodu <= 599


class Cekici(Protocol):
    """Worker'ın bağımlı olduğu tek arayüz. Test sahte bir uygulama verir."""

    def cek(self, url: str, kural: dict) -> Cekim: ...


def playwright_var_mi() -> bool:
    """Tarayıcı motoru bu süreçte kullanılabilir mi?

    AÇILIŞTA bilinmesi gerekiyor. `render: true` olan bir kural, Playwright
    yokken sessizce `requests`e düşer; o siteden hiç fiyat gelmez ama hiçbir
    yerde "eksik bağımlılık" yazmaz — yalnızca o kaynak hep boş döner.
    Toplayıcılar (akakçe, cimri) ve Trendyol bu kuralı kullanıyor, yani
    maliyeti düşüren bütün strateji sessizce devre dışı kalabiliyordu.
    """
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    return True


def _kullanilabilir(cekim: Cekim, kural: dict | None = None) -> bool:
    """Bu yanıtla devam edilebilir mi — yoksa bir sonraki katmana mı geçilmeli?

    `basarili` yalnızca "gövde var ve kod 403/429 değil" demektir. BOT KORUMA
    SAYFALARI HTTP 200 ve dolu bir gövdeyle geliyor; yani `basarili` onları
    geçerli sayıyor ve "temiz sayfa" diye kabul ediliyordu. Engel imzası bu
    yüzden burada da denetlenir. Engel görülünce zincir DURUR (bkz.
    `_engel_goruldu`, M2/S1); burada "kullanılamaz" denip engel görülmeyen
    yanıt (zayıf iz + fiyat yok) bir üst katmana geçer.

    MALİYET: engel tespiti sayfayı ayrıştırıyor. `engel_mi` önce ucuz yapısal
    imzalara bakıyor, ayrıştırma yalnızca onlar tutmazsa oluyor. Temiz bir
    sayfada bu ~100 ms ek yüktür — bot duvarını ürün sayfası sanıp fiyat
    geçmişine yazmanın bedeliyle kıyaslanamaz.

    `kural` (site kuralı) engel tespitine geçirilir: gömülü reCAPTCHA gibi
    ZAYIF imzalar, fiyat sitenin kendi seçicisiyle okunabiliyorsa engel
    sayılmaz. Kuralsız çağrıda yalnızca genel yöntemlere (JSON-LD, meta)
    bakılabildiği için seçiciyle okunan Amazon/Hepsiburada tipi sayfa boş yere
    bir üst katmana tırmanıyor, sonunda da "engelli" çıkıyordu.
    """
    if not cekim.basarili:
        return False
    return not engel_mi(cekim.html or "", site_cfg=kural or None)


def _engel_goruldu(cekim: Cekim) -> bool:
    """Zincir burada DURMALI mı (M2, karar S1)?

    403/429 ya da GÜÇLÜ engel imzası (yapısal imza, Cloudflare meydan
    okuması, başlık/gövde engel metni; bkz. `guclu_engel_mi`). Bot duvarı
    aşılmaz: üst katmana tırmanmak aynı siteye istek sayısını katlıyor ve
    bir duvarı aşmaya çalışmak demek.

    ZAYIF iz (gömülü reCAPTCHA) burada SAYILMAZ: `engel_mi` onu yalnızca
    fiyat çıkarılamadığında engel sayıyor, yani bu "sayfa geldi ama fiyat
    yok, JS gerekebilir" durumudur ve Playwright'a geçiş korunur. Playwright
    da fiyatı okuyamazsa dönen gövde worker'da yine engelli sayılır.
    """
    if cekim.engellendi:
        return True
    return bool(cekim.html) and guclu_engel_mi(cekim.html)


def _basliklar(url: str) -> dict:
    from urllib.parse import urlparse
    h = {
        "User-Agent": random.choice(TARAYICI_IZLERI),
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
                  "image/avif,image/webp,*/*;q=0.8",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
    }
    try:
        netloc = urlparse(url).netloc
        if netloc:
            h["Referer"] = f"https://{netloc}/"
    except ValueError:
        pass
    return h


PARCA_BAYT = 64 * 1024


class GovdeZamanAsimi(TimeoutError):
    """Gövde okuma toplam süre bütçesini aştı."""


def yonlendirmeleri_izle(getir, url: str, basliklar, zaman_asimi: float):
    """Yönlendirmeleri ELLE takip eder, her sıçramada SSRF kapısından geçer.

    `allow_redirects=True` bırakılsaydı halka açık bir URL 302 ile
    169.254.169.254'e sapıp SSRF kontrolünü tamamen atlatabilirdi: yalnızca
    ilk adres doğrulanmış olurdu. Bu döngü `requests` VE robots.txt
    indirmesi tarafından PAYLAŞILIR — korumanın ayrı kopyaları
    olsaydı biri kaçınılmaz olarak geride kalırdı (nitekim kalmıştı: robots
    yönlendirmeleri doğrulamasız izliyordu).

    `basliklar(url)` her adımın başlıklarını verir. Dönüş: yönlendirme
    OLMAYAN son yanıt (ya da `Location`'sız bir yönlendirme), akış AÇIK —
    kapatmak çağıranın işi. Zincir sınırı aşılırsa None. Güvensiz adımda
    `GuvensizHedef` fırlatır; o adrese istek ATILMAZ.
    """
    for _ in range(MAKS_YONLENDIRME + 1):
        dogrula(url)
        y = getir(url, headers=basliklar(url), timeout=zaman_asimi,
                  allow_redirects=False, stream=True)
        hedef = y.headers.get("location")
        if (y.is_redirect or y.is_permanent_redirect) and hedef:
            y.close()
            url = urljoin(url, hedef)
            continue
        return y
    return None


def _parcalar(yanit):
    """Gövdeyi parça parça verir; mümkünse TEK SOKET OKUMASIYLA.

    `iter_content(64 KiB)` urllib3'te parça DOLANA kadar bloklar: damla damla
    gönderen sunucuda tek bir parça, her okuma `timeout`'u sıfırladığı için
    saatlerce sürebilir ve aradaki süre denetimi hiç çalışmaz. `raw.read1`
    (urllib3 2.x) eldeki veriyle hemen döner. Yoksa `iter_content`e düşülür.
    """
    read1 = getattr(getattr(yanit, "raw", None), "read1", None)
    if read1 is None:
        yield from yanit.iter_content(chunk_size=PARCA_BAYT)
        return
    while parca := read1(PARCA_BAYT, decode_content=True):
        yield parca


def sinirli_oku(yanit, azami_bayt: int, butce_sn: float) -> bytes:
    """Gövdeyi BOYUT ve TOPLAM SÜRE sınırıyla okur; yanıtı HER DURUMDA kapatır.

    `timeout` toplam süre değil, okuma BAŞINA beklemedir: damla damla
    gönderen bir sunucu sınıra kadar worker'ı çok uzun bekletebilir. Bütçe
    aşılırsa `GovdeZamanAsimi` — yarım gövde sessizce kabul edilmez.
    Sınırı aşan kısım atılır.
    """
    bitis = time.monotonic() + butce_sn
    parcalar, toplam = [], 0
    try:
        for parca in _parcalar(yanit):
            parcalar.append(parca)
            toplam += len(parca)
            if toplam >= azami_bayt:
                break
            if time.monotonic() > bitis:
                raise GovdeZamanAsimi(
                    f"gövde {butce_sn:g} sn içinde okunamadı ({toplam} bayt)")
    finally:
        yanit.close()
    return b"".join(parcalar)


def _gecerli_kodlama(ad: str | None) -> str | None:
    """Ad gerçek bir METİN kodlamasıysa onu, değilse None döner.

    `<meta charset="utf8mb4">` gibi bilinmeyen adlar `LookupError`, `zlib` /
    `base64` gibi metin olmayan kodekler `decode`da hata fırlatır; ikisi de
    sayfayı TAMAMEN kaybettiriyordu.
    """
    if not ad:
        return None
    try:
        bilgi = codecs.lookup(ad)
    except LookupError:
        return None
    return ad if getattr(bilgi, "_is_text_encoding", True) else None


def _ana_belge_mi(istek) -> bool:
    """Ana çerçevenin gezinmesi mi (alt çerçeve/alt kaynak değil)?"""
    try:
        return istek.is_navigation_request() and istek.frame.parent_frame is None
    except Exception:                      # çerçevesiz istek (ör. worker)
        return False


class _IstekSuzgeci:
    """Playwright istek süzgeci — iç ağa giden HİÇBİR istek çıkmaz.

    `route.continue_()` YETMİYOR. ÖLÇÜLDÜ (Chromium, Playwright 1.62):
    `route` işleyicisi yalnızca İLK istek için çağrılıyor; 302 hedefini
    Chromium kendisi izliyor ve süzgeç onu HİÇ görmüyor — `page.route` de
    `context.route` da aynı. Yerel denemede süzgeç ['/yonlen'] gördü, sunucuya
    ['/yonlen', '/yasak-hedef'] ulaştı ve 'ic veri' sayfa gövdesi olarak
    döndü. `route.fetch(max_redirects=0)` ile alınan 3xx'i `fulfill` etmek de
    kurtarmıyor: Chromium İKİNCİ adımı yine süzgece uğratmadan izliyor.

    Bu yüzden ağ isteğini TARAYICI DEĞİL süzgeç yapar: `route.fetch(
    max_redirects=0)` ile her adım tek tek alınır, her `Location` kapıdan
    geçer, güvensiz hedefe istek hiç atılmaz.
      • Alt kaynak / alt çerçeve: zincir burada izlenir, SON yanıt
        `fulfill` edilir (en fazla MAKS_YONLENDIRME adım).
      • Ana belge: 3xx tarayıcıya VERİLMEZ; doğrulanmış hedef
        `bekleyen_yonlendirme`ye yazılır, istek iptal edilir ve
        `HttpCekici._gez` o adrese YENİ bir `goto` yapar. Son yanıtı burada
        `fulfill` etmek sayfayı ilk adresin URL'inde bırakır ve göreli
        kaynaklar yanlış tabana oturur — yeni `goto` bunu önler.
    """

    def __init__(self, zaman_asimi_ms: float):
        self.zaman_asimi_ms = zaman_asimi_ms
        self.bekleyen_yonlendirme: str | None = None
        self.engellenen: str | None = None

    def __call__(self, route) -> None:
        try:
            self._suz(route)
        except Exception as e:
            # İşleyicide kalan istisna isteği ASKIDA bırakır (goto zaman
            # aşımına kadar bekler); kararsızlıkta iptal.
            log.debug("Süzgeç hatası (%s): %s", type(e).__name__, e)
            try:
                route.abort()
            except Exception:
                pass

    def _suz(self, route) -> None:
        istek = route.request
        url = istek.url
        # MEDYA HİÇ GETİRİLMEZ. `route.fetch` gövdeyi TAMAMEN tamponluyor
        # (akış/aralık isteği yok) ve Playwright API'sinde boyut sınırı yok:
        # tek bir ürün videosu yüzlerce MB'yi belleğe indirirdi. Fiyat okumak
        # için video/ses gerekmez. Görsel/css/js/font etkilenmez.
        if istek.resource_type == "media" or not guvenli_mi(url):
            route.abort()
            return
        ana_belge = _ana_belge_mi(istek)
        secenek: dict = {}
        for _ in range(MAKS_YONLENDIRME + 1):
            yanit = route.fetch(url=url, max_redirects=0,
                                timeout=self.zaman_asimi_ms, **secenek)
            hedef = yanit.headers.get("location")
            if not (300 <= yanit.status < 400 and hedef):
                route.fulfill(response=yanit)
                return
            url = urljoin(url, hedef)
            if not guvenli_mi(url):
                log.warning("Güvensiz yönlendirme engellendi: %s → %s",
                            istek.url, url)
                if ana_belge:
                    self.engellenen = url
                    route.abort("aborted")      # hata sayfası işlenmesin
                else:
                    route.abort()
                return
            if ana_belge:
                self.bekleyen_yonlendirme = url
                # "aborted" (ERR_ABORTED): Chromium hata sayfası İŞLEMEZ.
                # Varsayılan "failed" chrome-error:// sayfasını yüklüyor ve
                # ardından gelen `goto`yu kesiyordu (ölçüldü).
                route.abort("aborted")
                return
            # Tarayıcı kuralı: 303 ve POST'un 301/302'si GET'e döner.
            if yanit.status == 303 or (yanit.status in (301, 302)
                                       and istek.method == "POST"):
                secenek = {"method": "GET", "post_data": ""}
        route.abort()                       # zincir sınırı aşıldı


_WS_HTTP = {"ws": "http", "wss": "https"}


def _ws_denetim_adresi(url: str) -> str | None:
    """WebSocket adresinin kapıdan geçirilecek http(s) karşılığı.

    Kapı yalnız http/https tanıyor; host/port/yol aynen korunur, yalnızca
    şema eşlenir (ws→http, wss→https). Başka şema → None (güvensiz).
    """
    p = urlsplit(url)
    sema = _WS_HTTP.get(p.scheme.lower())
    return urlunsplit((sema, *p[1:])) if sema else None


class _WebSocketSuzgeci:
    """`context.route` WebSocket'leri GÖRMEZ; bunlar `route_web_socket` ile
    ayrıca süzülür. Güvenli hedefte `connect_to_server()` → bağlantı normal
    işler, mesajlar iki yönde akar.

    Güvensiz hedefte `connect_to_server()` ÇAĞRILMAZ: Playwright bağlantıyı
    taklit eder ve sunucuya HİÇ bağlanılmaz (ölçüldü: sunucu kaydı boş).
    Kapatma İŞLEYİCİNİN İÇİNDE yapılamıyor — ÖLÇÜLDÜ: `ws.close()` orada
    kilitleniyor ve sürücüyü bloke ediyor. Bu yüzden kapatma ertelenir:
    sayfa ilk mesajı gönderdiğinde ya da `HttpCekici` gezinmeden sonra
    `bekleyenleri_kapat` çağırdığında.

    BİLİNEN SINIR (ölçüldü): dedicated Worker içinden açılan WebSocket'ler
    `route_web_socket`e DÜŞMÜYOR (Worker'ın HTTP istekleri ise `context.route`a
    düşüyor). Bu yol AÇIK kalıyor; Playwright API'si onu yakalamıyor.
    """

    def __init__(self) -> None:
        self._bekleyen: list = []

    def __call__(self, ws) -> None:
        try:
            adres = _ws_denetim_adresi(ws.url)
            if adres is not None and guvenli_mi(adres):
                ws.connect_to_server()
                return
        except Exception as e:
            log.debug("WebSocket süzgeç hatası (%s): %s", type(e).__name__, e)
        log.warning("Güvensiz WebSocket engellendi: %s", ws.url)
        self._bekleyen.append(ws)
        ws.on_message(lambda _m, ws=ws: self._kapat(ws))

    def _kapat(self, ws) -> None:
        if ws in self._bekleyen:
            self._bekleyen.remove(ws)
        try:
            ws.close()
        except Exception:
            pass

    def bekleyenleri_kapat(self) -> None:
        for ws in list(self._bekleyen):
            self._kapat(ws)


class HttpCekici:
    """Gerçek çekici. Ağır bağımlılık (playwright) TEMBEL yüklenir — kurulu
    değilse zincir sessizce kısalır, çökmez."""

    def __init__(self, zaman_asimi: int = VARSAYILAN_ZAMAN_ASIMI):
        self.zaman_asimi = zaman_asimi
        self._pw = None
        self._sayfa = None
        self._gezinme = 0
        self._suzgec = _IstekSuzgeci(zaman_asimi * 1000)
        self._ws_suzgec = _WebSocketSuzgeci()

    def cek(self, url: str, kural: dict | None = None) -> Cekim:
        """Zinciri sırayla dener, İŞE YARAR ilk yanıtı döndürür; ENGEL
        görülünce durur ve o yanıtı döndürür (M2, karar S1).

        "İşe yarar" ile "başarılı" farkı kritik (bkz. `_kullanilabilir`):
        bot koruma sayfaları HTTP 200 ve dolu gövdeyle geliyor.

        Sıra: `render: true` kuralında Playwright → requests (Playwright
        çöktüyse ya da boş döndüyse statik sayfa yine denenir — bazen JS
        gerekmiyordur); değilse requests → Playwright.
        """
        denemeler: list[Cekim] = []

        kural = kural or {}
        # Yalnızca www'lu adreste yanıt veren siteler (bkz. `cekim_adresi`).
        url = siteler.cekim_adresi(url, kural)

        if kural.get("render"):
            katmanlar = (lambda: self._playwright(url, kural),
                         lambda: self._requests(url))
        else:
            katmanlar = (lambda: self._requests(url),
                         lambda: self._playwright(url, kural))

        for katman in katmanlar:
            c = katman()
            if _engel_goruldu(c):
                # Bot duvarı aşılmaz: üst katman DENENMEZ. Denenenler listesi
                # tanı için taşınır (bkz. `denenenler`).
                tumu = tuple(d.yontem for d in denemeler) + (c.yontem,)
                return replace(c, denenenler=tumu)
            if _kullanilabilir(c, kural):
                return c
            denemeler.append(c)

        # Hiçbiri temiz değil. Gövdesi OLAN ilk yanıtı döndür: yukarıdaki
        # katman engel/ölü sayfa ayrımını ancak HTML'e bakarak yapabilir.
        # Boş bir `Cekim` döndürmek, "engellendik" ile "ağ koptu" arasındaki
        # farkı silerdi — ikisi çok farklı tepkiler gerektiriyor.
        #
        # Denenen katmanların LİSTESİ de taşınıyor: dönen yanıt `requests`
        # olduğu için "tarayıcı hiç denenmedi" sanılıyordu (bkz. `denenenler`).
        tumu = tuple(d.yontem for d in denemeler)
        for d in denemeler:
            if d.html:
                return replace(d, denenenler=tumu)
        if denemeler:
            return replace(denemeler[0], denenenler=tumu)
        return Cekim(hata="hiçbir katman denenmedi")

    # ── katmanlar ────────────────────────────────────────────────

    def _yonlendirmeli_cek(self, getir, url: str, yontem: str) -> Cekim:
        """Yönlendirmeleri SSRF denetimiyle izleyip gövdeyi okur.

        Döngünün kendisi `yonlendirmeleri_izle`de; `requests` ve robots.txt
        indirmesi aynı kopyayı kullanır.
        """
        y = yonlendirmeleri_izle(getir, url, _basliklar, self.zaman_asimi)
        if y is None:
            return Cekim(hata="çok fazla yönlendirme", yontem=yontem)
        if y.is_redirect or y.is_permanent_redirect:     # `Location`'sız
            y.close()
            return Cekim(http_kodu=y.status_code, yontem=yontem)
        return Cekim(html=self._govde_oku(y), http_kodu=y.status_code,
                     yontem=yontem)

    def _requests(self, url: str) -> Cekim:
        try:
            import requests
        except ImportError:
            return Cekim(hata="requests kurulu değil", yontem="requests")
        try:
            return self._yonlendirmeli_cek(requests.get, url, "requests")
        except GuvensizHedef as e:
            return Cekim(hata=f"guvensiz_hedef: {e}", yontem="requests")
        except Exception as e:                       # ağ hatası ölümcül değil
            return Cekim(hata=f"{type(e).__name__}: {e}", yontem="requests")

    @staticmethod
    def _kodlama_sec(yanit, ham: bytes) -> str:
        """Başlıkta charset varsa o; yoksa HTML <meta>'sından; o da yoksa UTF-8.

        requests, charset'siz `text/*` yanıtlarda ISO-8859-1 varsayar (RFC
        2616). Türkçe sayfalarda bu doğrudan mojibake demektir, o yüzden bu
        varsayılana güvenilmiyor.

        Tanınmayan / metin olmayan bir ad (bkz. `_gecerli_kodlama`) YOK
        sayılır; hiçbiri geçerli değilse UTF-8 (`errors="replace"`).
        """
        from requests.utils import get_encoding_from_headers

        basliktan = _gecerli_kodlama(get_encoding_from_headers(yanit.headers))
        if basliktan and basliktan.lower() != "iso-8859-1":
            return basliktan
        m = _META_KODLAMA.search(ham[:8192])
        if m:
            # Geçersiz meta → UTF-8; requests'in ISO-8859-1 tahminine değil.
            return _gecerli_kodlama(
                m.group(1).decode("ascii", "ignore")) or "utf-8"
        return basliktan or "utf-8"

    def _govde_oku(self, yanit) -> str:
        """Gövdeyi SINIRLI okur (boyut + toplam süre, bkz. `sinirli_oku`).

        `y.text` tüm gövdeyi belleğe alır; tek bir dev sayfa (ya da sıkıştırma
        bombası) worker'ı düşürür. Sınırı aşan kısım atılır — fiyat sayfanın
        ilk megabaytlarındadır, kaybımız yok. Süre bütçesi `zaman_asimi`
        kadardır: bağlantı/ilk yanıt beklemesinin ÜSTÜNE gövde için aynı süre.
        """
        ham = sinirli_oku(yanit, MAKS_GOVDE_BAYT, self.zaman_asimi)
        return ham.decode(self._kodlama_sec(yanit, ham), errors="replace")

    def _playwright(self, url: str, kural: dict) -> Cekim:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return Cekim(hata="playwright kurulu değil", yontem="playwright")
        try:
            dogrula(url)
            self._tarayiciyi_gerekirse_yenile()
            self._playwright_baslat(sync_playwright)
            self._gezinme += 1
            yanit = self._gez(url)
            # Engellenen (taklit) WebSocket'leri kapat: işleyicinin içinde
            # kapatılamıyor (bkz. `_WebSocketSuzgeci`).
            self._ws_suzgec.bekleyenleri_kapat()
            self._sayfa.wait_for_timeout(int(kural.get("bekleme_sn", 2)) * 1000)
            self._fiyati_bekle(kural)
            self._ws_suzgec.bekleyenleri_kapat()
            # EK SAVUNMA: süzgeç atlatılmış olsa bile iç ağdan gelen gövde
            # geri DÖNMEZ — son adres ve tarayıcının izlediği yönlendirme
            # zinciri de kapıdan geçer.
            self._adresleri_dogrula(yanit)
            return Cekim(html=self._sayfa.content(),
                         http_kodu=yanit.status if yanit else None,
                         yontem="playwright")
        except GuvensizHedef as e:
            return Cekim(hata=f"guvensiz_hedef: {e}", yontem="playwright")
        except Exception as e:
            # ÇÖKEN TARAYICI ATILIR. Tarayıcı süreç ömrü boyunca yeniden
            # kullanılıyor (`_playwright_baslat` `_sayfa` doluysa erken
            # dönüyor) — bu doğru, her sayfa için chromium açmak kabul
            # edilemez. AMA çöktüğünde kimse temizlemiyordu.
            #
            # ÖLÇÜLDÜ: tarayıcı dışarıdan kapatıldıktan sonra art arda üç
            # çekim de `TargetClosedError` verdi ve KENDİNİ TOPARLAMADI.
            # Üretimdeki karşılığı ağır: `render: true` isteyen siteler
            # (Amazon, Trendyol, akakçe, n11, Hepsiburada, cimri, tebilon —
            # yani pazarın çoğu) worker ELLE yeniden başlatılana kadar hiç
            # okunmaz. Süreç ölmediği için `restart: unless-stopped` da
            # devreye girmez: konteyner "sağlıklı" görünürken tarama durur.
            self._cokmusse_at()
            return Cekim(hata=f"{type(e).__name__}: {e}", yontem="playwright")

    def _gez(self, url: str):
        """Ana belgeye gider; yönlendirmeleri `goto` ile TEK TEK izler.

        Süzgeç ana belgenin 3xx'ini tarayıcıya vermez, doğrulanmış hedefi
        bırakıp isteği iptal eder (bkz. `_IstekSuzgeci`). Her adım yeni bir
        `goto` olduğundan yeniden süzgeçten geçer ve sayfa SON adreste açılır.
        """
        s = self._suzgec
        for _ in range(MAKS_YONLENDIRME + 1):
            s.bekleyen_yonlendirme = s.engellenen = None
            try:
                return self._sayfa.goto(url, wait_until="domcontentloaded",
                                        timeout=self.zaman_asimi * 1000)
            except Exception:
                if s.engellenen is not None:
                    raise GuvensizHedef(
                        f"yönlendirme iç ağa sapıyor ({s.engellenen})") from None
                if s.bekleyen_yonlendirme is None:
                    raise
                url = s.bekleyen_yonlendirme
        raise RuntimeError("çok fazla yönlendirme")

    def _adresleri_dogrula(self, yanit) -> None:
        """Sayfanın son adresi ve yanıtın yönlendirme zinciri güvenli mi?"""
        dogrula(self._sayfa.url)
        istek = yanit.request if yanit is not None else None
        while istek is not None:
            dogrula(istek.url)
            istek = istek.redirected_from

    def _fiyati_bekle(self, kural: dict) -> None:
        """Sabit beklemeden SONRA, fiyat elemanı hâlâ yoksa biraz daha bekler.

        SABİT SÜRE YETMİYOR. Gerçek bir vakada Amazon sayfası 1451 KB olarak
        geldi, başlık ve `#centerCol` yerindeydi, ama fiyat bloğu HENÜZ
        yerleşmemişti. Kanıt kesindi: ürün kolonunun metninde ad, puan, enerji
        sınıfı ve buybox'ın "güvenli işlem / iade politikası" DİPNOTU vardı —
        yani buybox render edilmeye BAŞLAMIŞ, fiyat satırı gelmemişti. Aynı
        koşuda aynı sitenin altı sayfası sorunsuz okundu; mesele seçici değil,
        ZAMANLAMA. Sabit bekleme "yavaş olan sayfa" diye bir şeyi hesaba
        katmıyor ve hatası da sessiz: sayfa dolu geliyor, fiyat yok.

        SABİT SÜRE KALDIRILMADI, ÜSTÜNE EKLENDİ. Bugün çalışan sayfaların
        davranışı birebir aynı kalmalı: akakçe'nin pazar derinliği seçicileri
        (`#PL > li`) o süre içinde yerleşiyor ve erken anlık görüntü onları
        sessizce kaybettirirdi — yani bir arızayı düzeltirken başka bir
        korumayı kapatırdık.

        Bulunamazsa SESSİZCE devam eder: fiyatı gerçekten olmayan sayfa da
        var (ürün tükenmiş). Burada hata yükseltmek, normal bir durumu arıza
        gibi gösterirdi.
        """
        secici = kural.get("fiyat_secici")
        if not secici:
            return
        try:
            # `state="attached"`: Amazon fiyatı `.a-offscreen` içinde, yani
            # ekran okuyucu için var ama GÖRÜNMEZ. "visible" beklemek her
            # Amazon sayfasında boşuna zaman aşımı demek olurdu.
            self._sayfa.wait_for_selector(secici, state="attached",
                                          timeout=FIYAT_EK_BEKLEME_SN * 1000)
        except Exception:
            pass

    def _playwright_baslat(self, sync_playwright) -> None:
        if self._sayfa is not None:
            return
        # YARIM BAŞLATMA BIRAKILMAZ. `start()` başarılı olup `launch`
        # patlarsa `_pw` dolu, `_sayfa` None kalıyordu; `_cokmusse_at` buna
        # dokunmuyor ve her yeni çekim bir sürücü süreci daha açıyordu.
        # Durum ya "tam açık" ya "tam kapalı" olmalı.
        if self._pw is not None:
            self.kapat()
        self._pw = sync_playwright().start()
        try:
            # Sistem chromium'u belirtilmişse onu kullan (bkz. ayarlar).
            secenekler: dict = {
                "headless": True,
                "args": ["--disable-blink-features=AutomationControlled"],
            }
            if yol := ayarlar().playwright_calistirilabilir:
                secenekler["executable_path"] = yol
            tarayici = self._pw.chromium.launch(**secenekler)
            baglam = tarayici.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=TARAYICI_IZLERI[0],
                locale="tr-TR",
                timezone_id="Europe/Istanbul",
                # Service worker istekleri `route` süzgecine HİÇ uğramaz
                # (Playwright belgesi) — iç ağa açık bir yan kapı olurdu.
                service_workers="block",
            )
            # Sayfanın alt istekleri (img/xhr/iframe) keyfi hedeflere
            # gidebilir; yönlendirmeler de iç ağa sapabilir. Route işleyicisi
            # tarayıcının İZLEDİĞİ yönlendirmeleri GÖRMEZ (ölçüldü) — bu
            # yüzden süzgeç ağ isteğini kendisi yapar ve her adımı kapıdan
            # geçirir (bkz. `_IstekSuzgeci`). BAĞLAM düzeyinde kurulur ki
            # popup'lar (window.open) da kapsansın; sayfa açılmadan ÖNCE
            # kurulur ki ilk istek de süzülsün.
            baglam.route("**/*", self._suzgec)
            # WebSocket'ler `route`a HİÇ düşmez — ayrı süzgeç (ölçüldü).
            baglam.route_web_socket("**/*", self._ws_suzgec)
            sayfa = baglam.new_page()
            sayfa.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})")
        except BaseException:
            self.kapat()
            raise
        self._sayfa = sayfa

    def _tarayiciyi_gerekirse_yenile(self) -> None:
        """Belirli sayıda gezinmeden sonra tarayıcıyı YENİDEN AÇAR.

        Chromium tek bir sayfada gezindikçe belleği bırakmıyor (ÖLÇÜLDÜ:
        gezinme başına ~6,6 MB, 60 gezinmede +395 MB, plato yok). Sayfayı
        süreç ömrü boyunca yeniden kullanmak doğru — her sayfa için chromium
        açmak kabul edilemez — ama SINIRSIZ yeniden kullanmak worker'ı
        OOM'a götürüyordu.

        `kapat()` yeterli: bir sonraki çekim `_playwright_baslat` ile
        yenisini açar.
        """
        if self._sayfa is not None and self._gezinme >= AZAMI_GEZINME:
            log.info("Tarayıcı yenileniyor (%s gezinme) — bellek sınırlanıyor",
                     self._gezinme)
            self.kapat()

    def _cokmusse_at(self) -> None:
        """Tarayıcı hâlâ ayakta mı? Değilse kaynakları bırak — sonraki
        çağrı `_playwright_baslat` ile YENİSİNİ açar.

        Hata SINIFINA bakılmıyor (`TargetClosedError` gibi adlar Playwright
        sürümleri arasında değişiyor); doğrudan bağlantı DURUMU sorgulanıyor.
        Sorgunun kendisi patlıyorsa da cevap zaten "ölü".

        Sağlam tarayıcı ASLA atılmaz: zaman aşımı ya da tek bir bozuk sayfa
        yüzünden chromium'u yeniden başlatmak, düzelttiğinden çok maliyet
        getirirdi.
        """
        if self._sayfa is None:
            if self._pw is not None:          # yarım kalmış başlatma
                self.kapat()
            return
        try:
            tarayici = self._sayfa.context.browser
            if (tarayici is not None and tarayici.is_connected()
                    and not self._sayfa.is_closed()):
                return
        except Exception:
            pass
        log.warning("Tarayıcı çökmüş — kapatılıyor, sonraki çekimde yeniden açılacak")
        self.kapat()

    def kapat(self) -> None:
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None
            self._sayfa = None
            self._gezinme = 0
