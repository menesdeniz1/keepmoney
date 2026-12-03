"""HTTP güvenlik katmanı: başlıklar ve hız sınırı.

OWASP karşılıkları:
  A05 Security Misconfiguration → güvenlik başlıkları
  A07 Identification and Authentication Failures → giriş hız sınırı
"""
from __future__ import annotations

import ipaddress
import threading
import time
from collections import deque
from functools import lru_cache

from fastapi import HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware

from ..ayarlar import ayarlar

# ── Hız sınırı ──────────────────────────────────────────────────
# Kaba ama etkili: parola denemesini insan hızına indirmek yeterlidir.
# Amaç kararlı bir saldırganı tamamen durdurmak değil (o mümkün değil),
# sözlük saldırısını ekonomik olmaktan çıkarmaktır.
#
# Değerler AYARLARDAN gelir (bkz. ayarlar.py): doğru sayı dağıtıma göre
# değişir — ofis NAT'ı arkasındaki tek IP ile halka açık bir kayıt sayfası
# aynı limiti kaldırmaz. Sınırlayıcılar ilk kullanımda kurulur ki ayarlar
# testlerde değiştirilebilsin.
#
# ÜÇ KOVA (giriş ve parola sıfırlama isteği için):
#   • bileşik `IP|eposta` — ayarlardaki limit; tek kaynaktan tek hesaba,
#   • yalnız e-posta      — limit × HESAP_KOVASI_KATSAYISI; TÜM IP'lerin
#                           toplamı: birçok IP'den tek hesaba (dağıtık deneme),
#   • yalnız IP           — limit × IP_KOVASI_KATSAYISI; TÜM hesapların
#                           toplamı: tek IP'den birçok hesaba (püskürtme).
# Eskiden yalnız bileşik anahtar vardı ve yorum "birçok IP'den tek hesaba
# saldırıyı da yavaşlatır" diyordu — yanlıştı: her IP ayrı kovaya düştüğü
# için dağıtık deneme sınırsız, tek IP'nin farklı e-postalara denemesi de
# hesap başına 8'er hakla sınırsızdı (ÖLÇÜLDÜ).
#
# Katsayılar ayar değil modül sabiti: bileşik limitten TÜRETİLİYORLAR, yani
# operatör ayarlardaki limiti değiştirince oran korunur. Geniş tutuldular
# ki ofis NAT'ı arkasında birkaç kullanıcının yanlış parolası birbirini
# kilitlemesin. Bilinen bedel: hesap başına sınır hedefli kilitlemeye
# açıktır (saldırgan hesabın sahibini bir pencere boyunca bekletebilir) —
# dağıtık denemeye sınırsız izin vermekten ehvendir.
#
# Parola sıfırlama isteği kimlik doğrulaması İSTEMEZ: sınırsız bırakılırsa
# birinin posta kutusuna e-posta bombardımanı yapılabilir (taciz aracı) ve
# SMTP kotası tükenir. Aynı üç kova orada da geçerli.

HESAP_KOVASI_KATSAYISI = 3
IP_KOVASI_KATSAYISI = 5

# Doğrulama e-postasını yeniden gönderme: kullanıcı başına saatte 3. Ayar
# değil sabit — ayarlar.py bu iş için alan taşımıyor ve meşru kullanımda
# ("e-posta gelmedi, bir daha iste") üçten fazlasına ihtiyaç yok.
DOGRULAMA_LIMITI = 3
DOGRULAMA_PENCERESI_SN = 3600

# Sınırlayıcı başına en fazla bu kadar anahtar bellekte tutulur. Kimliksiz
# uçlarda anahtarı (e-posta) istemci seçiyor; üst sınır olmadan her istekte
# farklı e-posta gönderen biri belleği sınırsız şişirebilirdi.
AZAMI_ANAHTAR = 10_000


class HizSinirlayici:
    """Bellek içi kayan pencere sayacı.

    SINIRI: süreç belleğinde. Birden fazla API instance'ı çalıştığında her
    biri kendi sayacını tutar ve efektif limit N katına çıkar; yeniden
    başlatmada sayaç sıfırlanır. Tek instance için doğru ve bağımlılıksız
    çözüm budur. Çok instance'a geçildiği gün Redis'e taşınacak — o gün
    gelmeden Redis eklemek, tek bir sayaç için koca bir bileşen işletmektir.

    BELLEK: kontrol (`asildi_mi`) anahtar OLUŞTURMAZ, boşalan kuyruk silinir
    ve anahtar sayısı `azami_anahtar` ile sınırlıdır. Dolunca önce süresi
    dolmuş anahtarlar süpürülür; yine doluysa EN ESKİ (en uzun süredir olay
    kaydedilmemiş) anahtar atılır. Eskiden `defaultdict` her kontrolde kayıt
    açıyor ve hiçbirini silmiyordu: 100.000 farklı e-posta = 100.000 kalıcı
    kayıt (ÖLÇÜLDÜ).

    İŞ PARÇACIĞI: senkron FastAPI rotaları iş parçacığı havuzunda koşar;
    sözlük ve kuyruklar tek kilitle korunur.
    """

    def __init__(self, limit: int, pencere_sn: int,
                 azami_anahtar: int = AZAMI_ANAHTAR):
        self.limit = limit
        self.pencere_sn = pencere_sn
        self.azami_anahtar = azami_anahtar
        # Ekleme sırası = son kayıt sırası (`kaydet` anahtarı sona taşır);
        # böylece ilk anahtar her zaman en eskisidir.
        self._olaylar: dict[str, deque[float]] = {}
        self._kilit = threading.Lock()

    def _buda(self, anahtar: str, simdi: float) -> deque[float] | None:
        """Pencere dışını atar; kuyruk boşaldıysa anahtarı siler. Kilit
        ÇAĞIRANDA tutulur."""
        kuyruk = self._olaylar.get(anahtar)
        if kuyruk is None:
            return None
        sinir = simdi - self.pencere_sn
        while kuyruk and kuyruk[0] < sinir:
            kuyruk.popleft()
        if not kuyruk:
            del self._olaylar[anahtar]
            return None
        return kuyruk

    def _yer_ac(self, simdi: float) -> None:
        """Yeni anahtar için yer açar. Kilit ÇAĞIRANDA tutulur."""
        if len(self._olaylar) < self.azami_anahtar:
            return
        sinir = simdi - self.pencere_sn
        for anahtar in [a for a, k in self._olaylar.items() if k[-1] < sinir]:
            del self._olaylar[anahtar]
        # Hâlâ doluysa en eskiler atılır — ama ÖNCE limiti dolmamış olanlar.
        # Yalnızca "en eski" atılsaydı, çok IP'li bir saldırgan 10.000 uydurma
        # anahtarla sözlüğü doldurup hedef hesabın DOLMUŞ sayacını sildirir,
        # böylece freni sıfırlayıp denemeye devam ederdi.
        fazla = len(self._olaylar) - self.azami_anahtar + 1
        if fazla > 0:
            dolmamis = [a for a, k in self._olaylar.items() if len(k) < self.limit]
            for anahtar in dolmamis[:fazla]:
                del self._olaylar[anahtar]
        while len(self._olaylar) >= self.azami_anahtar:
            del self._olaylar[next(iter(self._olaylar))]

    def asildi_mi(self, anahtar: str) -> bool:
        with self._kilit:
            kuyruk = self._buda(anahtar, time.monotonic())
            return kuyruk is not None and len(kuyruk) >= self.limit

    def kaydet(self, anahtar: str) -> None:
        simdi = time.monotonic()
        with self._kilit:
            kuyruk = self._buda(anahtar, simdi)
            if kuyruk is None:
                self._yer_ac(simdi)
                kuyruk = deque()
            else:
                del self._olaylar[anahtar]          # sona taşı (en yeni)
            kuyruk.append(simdi)
            self._olaylar[anahtar] = kuyruk

    def sifirla(self, anahtar: str) -> None:
        """Başarılı girişte sayacı temizle — meşru kullanıcı cezalanmasın."""
        with self._kilit:
            self._olaylar.pop(anahtar, None)

    def temizle(self) -> None:
        with self._kilit:
            self._olaylar.clear()


class _Sinirlayicilar:
    """Ayarlardan kurulan sınırlayıcılar; ilk kullanımda oluşturulur.

    Modül yüklenirken kurulsalardı ayarlar donardı ve testler farklı limit
    deneyemezdi. `sifirla()` hem testlerde hem ayar değişiminde kullanılır.
    """

    def __init__(self) -> None:
        self._kurulu: dict[str, HizSinirlayici] | None = None
        self._kilit = threading.Lock()

    def _kur(self) -> dict[str, HizSinirlayici]:
        a = ayarlar()
        h, i = HESAP_KOVASI_KATSAYISI, IP_KOVASI_KATSAYISI
        return {
            "giris": HizSinirlayici(a.giris_limiti, a.giris_penceresi_sn),
            "giris_hesap": HizSinirlayici(a.giris_limiti * h, a.giris_penceresi_sn),
            "giris_ip": HizSinirlayici(a.giris_limiti * i, a.giris_penceresi_sn),
            "kayit": HizSinirlayici(a.kayit_limiti, a.kayit_penceresi_sn),
            "sifirlama": HizSinirlayici(
                a.sifirlama_limiti, a.sifirlama_penceresi_sn),
            "sifirlama_hesap": HizSinirlayici(
                a.sifirlama_limiti * h, a.sifirlama_penceresi_sn),
            "sifirlama_ip": HizSinirlayici(
                a.sifirlama_limiti * i, a.sifirlama_penceresi_sn),
            # Hesap silme parola denemesi: giriş freniyle AYNI limit/pencere,
            # ayrı sayaç (anahtar kullanıcı kimliği).
            "hesap_silme": HizSinirlayici(a.giris_limiti, a.giris_penceresi_sn),
            "dogrulama": HizSinirlayici(DOGRULAMA_LIMITI, DOGRULAMA_PENCERESI_SN),
        }

    def _al(self, ad: str) -> HizSinirlayici:
        with self._kilit:
            if self._kurulu is None:
                self._kurulu = self._kur()
            return self._kurulu[ad]

    @property
    def giris(self) -> HizSinirlayici:
        return self._al("giris")

    @property
    def giris_hesap(self) -> HizSinirlayici:
        return self._al("giris_hesap")

    @property
    def giris_ip(self) -> HizSinirlayici:
        return self._al("giris_ip")

    @property
    def kayit(self) -> HizSinirlayici:
        return self._al("kayit")

    @property
    def sifirlama(self) -> HizSinirlayici:
        return self._al("sifirlama")

    @property
    def sifirlama_hesap(self) -> HizSinirlayici:
        return self._al("sifirlama_hesap")

    @property
    def sifirlama_ip(self) -> HizSinirlayici:
        return self._al("sifirlama_ip")

    @property
    def hesap_silme(self) -> HizSinirlayici:
        return self._al("hesap_silme")

    @property
    def dogrulama(self) -> HizSinirlayici:
        return self._al("dogrulama")

    def sifirla(self) -> None:
        """Sayaçları ve yapılandırmayı sıfırla (testler / ayar değişimi)."""
        with self._kilit:
            self._kurulu = None


sinirlayicilar = _Sinirlayicilar()


@lru_cache(maxsize=8)
def _aglar(girisler: tuple[str, ...]) -> tuple[ipaddress.IPv4Network |
                                               ipaddress.IPv6Network, ...]:
    """Ayarlardaki vekil listesini ağ nesnelerine çevirir (önbellekli).

    Geçerlilik AÇILIŞTA doğrulanıyor (`ayarlar._vekilleri_dogrula`); burada
    yine de sessizce atlanıyor ki tek bozuk giriş her isteği patlatmasın.
    """
    out = []
    for giris in girisler:
        try:
            out.append(ipaddress.ip_network(giris, strict=False))
        except ValueError:
            continue
    return tuple(out)


def _guvenilir_mi(adres: str, aglar) -> bool:
    try:
        ip = ipaddress.ip_address(adres)
    except ValueError:
        return False
    return any(ip in ag for ag in aglar)


def istemci_ip(istek: Request) -> str:
    """İstemcinin GERÇEK adresi — hız sınırının saydığı anahtar.

    `X-Forwarded-For` KOŞULSUZ GÜVENİLMEZ. Başlığı istemcinin kendisi
    yazabilir; eskiden varsa doğrudan kullanılıyordu ve bu, hız sınırını
    tamamen etkisiz kılıyordu. ÖLÇÜLDÜ: her istekte farklı bir XFF ile 40
    başarısız giriş denemesinin 40'ı da 401 döndü, tek bir 429 çıkmadı
    (limit 8). Yani parola deneme freni fiilen YOKTU — ve `compose.yaml`
    konteynerin 8000'ini doğrudan yayınlıyor, yani önünde başlığı ezen bir
    vekil olduğu varsayımı da kurulu değildi.

    KURAL: başlığa yalnızca İSTEĞİ BİZE VEREN adres (`istek.client.host`)
    güvenilen bir vekilse bakılır. Zincir SAĞDAN SOLA yürünür ve güvenilen
    vekiller atlanır; ilk güvenilmeyen adres gerçek istemcidir. Soldan
    almak yanlış olurdu: zincirin sol ucunu istemci uydurabilir, sağ uç
    ise bizim vekilimizin YAZDIĞI değerdir.

    Vekil listesi boşsa (varsayılan) doğrudan bağlanan adres kullanılır.
    """
    eş = istek.client.host if istek.client else None
    if eş is None:
        return "bilinmiyor"

    aglar = _aglar(tuple(ayarlar().guvenilen_vekiller))
    if not aglar or not _guvenilir_mi(eş, aglar):
        return eş                       # vekil arkasında değiliz: XFF'i yok say

    zincir = [p.strip() for p in
              istek.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    for aday in reversed(zincir):
        if not _guvenilir_mi(aday, aglar):
            return aday
    return eş                           # zincirin tamamı bizim vekillerimiz


def _anahtarlar(istek: Request, eposta: str) -> tuple[str, str, str]:
    """(bileşik, yalnız e-posta, yalnız IP) kova anahtarları."""
    ip = istemci_ip(istek)
    adres = eposta.lower()
    return f"{ip}|{adres}", adres, ip


def giris_denemesi_kontrol(istek: Request, eposta: str) -> None:
    """Üç kovadan BİRİ dolduysa 429 (bkz. modül başı: bileşik, hesap, IP).

    Bileşik kova tek kaynaktan tek hesaba denemeyi, hesap kovası birçok
    IP'den tek hesaba dağıtık denemeyi, IP kovası tek IP'den birçok hesaba
    parola püskürtmeyi yavaşlatır."""
    bilesik, hesap, ip = _anahtarlar(istek, eposta)
    if (sinirlayicilar.giris.asildi_mi(bilesik)
            or sinirlayicilar.giris_hesap.asildi_mi(hesap)
            or sinirlayicilar.giris_ip.asildi_mi(ip)):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Çok fazla başarısız giriş denemesi. Birkaç dakika sonra tekrar dene.",
            headers={"Retry-After": str(ayarlar().giris_penceresi_sn)},
        )


def giris_basarisiz(istek: Request, eposta: str) -> None:
    bilesik, hesap, ip = _anahtarlar(istek, eposta)
    sinirlayicilar.giris.kaydet(bilesik)
    sinirlayicilar.giris_hesap.kaydet(hesap)
    sinirlayicilar.giris_ip.kaydet(ip)


def giris_basarili(istek: Request, eposta: str) -> None:
    """Yalnız BİLEŞİK kova sıfırlanır — meşru kullanıcı kendi denemeleri
    yüzünden cezalanmasın. Hesap ve IP kovaları SIFIRLANMAZ: bir IP'den
    doğru parola, başka IP'lerden gelen dağıtık denemeleri (ya da aynı
    IP'den başka hesaplara püskürtmeyi) aklamamalı; onlar pencereyle söner."""
    bilesik, _, _ = _anahtarlar(istek, eposta)
    sinirlayicilar.giris.sifirla(bilesik)


def hesap_silme_kontrol(kullanici_id: int) -> None:
    """Hesap silme ucundaki parola denemesi freni (anahtar: kullanıcı).

    Oturumu ele geçiren biri bu uçta parolayı sınırsız deneyebiliyordu —
    giriş freni yalnızca `/giris`i koruyordu (ÖLÇÜLDÜ: 20 yanlış denemede
    tek 429 yok). Limit ve pencere giriş freniyle aynı."""
    if sinirlayicilar.hesap_silme.asildi_mi(str(kullanici_id)):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Çok fazla başarısız parola denemesi. Birkaç dakika sonra tekrar dene.",
            headers={"Retry-After": str(ayarlar().giris_penceresi_sn)},
        )


def hesap_silme_basarisiz(kullanici_id: int) -> None:
    sinirlayicilar.hesap_silme.kaydet(str(kullanici_id))


def hesap_silme_basarili(kullanici_id: int) -> None:
    sinirlayicilar.hesap_silme.sifirla(str(kullanici_id))


def dogrulama_gonderim_kontrol(kullanici_id: int) -> None:
    """Doğrulama e-postasını yeniden gönderme: kullanıcı başına saatte
    `DOGRULAMA_LIMITI`. Aşılınca 429; aşılmadıysa bu gönderim sayılır."""
    anahtar = str(kullanici_id)
    if sinirlayicilar.dogrulama.asildi_mi(anahtar):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Çok fazla doğrulama e-postası istendi. Daha sonra tekrar dene.",
            headers={"Retry-After": str(DOGRULAMA_PENCERESI_SN)},
        )
    sinirlayicilar.dogrulama.kaydet(anahtar)


def kayit_kontrol(istek: Request) -> None:
    ip = istemci_ip(istek)
    if sinirlayicilar.kayit.asildi_mi(ip):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Çok fazla hesap oluşturma denemesi. Daha sonra tekrar dene.",
            headers={"Retry-After": str(ayarlar().kayit_penceresi_sn)},
        )
    sinirlayicilar.kayit.kaydet(ip)


def sifirlama_kontrol(istek: Request, eposta: str) -> None:
    """Parola sıfırlama isteği hız sınırı.

    Aşıldığında 429 döner. Hata mesajı NÖTR tutulur — "bu adrese çok istek
    gönderildi" demek, adresin kayıtlı olduğunu sızdırırdı; oysa uç bunu
    özellikle gizliyor.

    Girişteki üç kova burada da var: bileşik, yalnız adres (birçok IP'den
    tek kutuya bombardıman) ve yalnız IP (tek IP'den birçok adrese).
    """
    bilesik, hesap, ip = _anahtarlar(istek, eposta)
    if (sinirlayicilar.sifirlama.asildi_mi(bilesik)
            or sinirlayicilar.sifirlama_hesap.asildi_mi(hesap)
            or sinirlayicilar.sifirlama_ip.asildi_mi(ip)):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Çok fazla istek gönderildi. Birazdan tekrar dene.",
            headers={"Retry-After": str(ayarlar().sifirlama_penceresi_sn)},
        )
    sinirlayicilar.sifirlama.kaydet(bilesik)
    sinirlayicilar.sifirlama_hesap.kaydet(hesap)
    sinirlayicilar.sifirlama_ip.kaydet(ip)


class GuvenlikBasliklari(BaseHTTPMiddleware):
    """Tarayıcı tarafı savunma başlıkları.

    CSP burada dar tutulabiliyor çünkü arayüz aynı kaynaktan servis ediliyor
    ve harici script/stil kullanmıyor. `unsafe-inline` yalnızca style için
    var: Tailwind'in ürettiği stil dosyası harici, ama React satır içi stil
    (`style={{...}}`) kullanabiliyor.
    """

    async def dispatch(self, istek: Request, sonraki):
        yanit = await sonraki(istek)
        a = ayarlar()

        yanit.headers.setdefault("X-Content-Type-Options", "nosniff")
        yanit.headers.setdefault("X-Frame-Options", "DENY")
        yanit.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        yanit.headers.setdefault(
            "Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        yanit.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self'",
        )
        if istek.url.path == "/api" or istek.url.path.startswith("/api/"):
            # API yanıtları kişisel veri taşır (izlemeler, fiyat geçmişi,
            # e-posta): tarayıcı/ara bellek diske yazmasın. Yalnızca `/api`;
            # statik dosyaların kendi önbellek başlıkları (statik.py) kalır.
            # `setdefault`: rota kendi değerini verdiyse (CSV) ezilmez.
            yanit.headers.setdefault("Cache-Control", "no-store")
        if a.uretim_mi:
            # Yalnızca üretimde: yerelde HTTP kullanılıyor ve HSTS tarayıcıda
            # kalıcı olarak kayıtlı kalıp geliştirmeyi bozar.
            yanit.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains")
        return yanit
