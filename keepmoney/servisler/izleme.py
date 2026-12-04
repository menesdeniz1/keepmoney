"""İzleme (Watch) use-case'leri — kullanıcının ürün takip etmesi.

Bu katmanın işi: HTTP'yi bilmeden, iş kurallarını uygulamak. Rotalar buradan
sadece fonksiyon çağırır; buradaki hiçbir şey `fastapi` import etmez. Aynı
fonksiyonları Telegram botu da çağıracak — kural iki yerde yazılmasın diye.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from urllib.parse import unquote, urlparse, urlunparse

from sqlalchemy import case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .. import aglar, analiz, karar, siteler
from ..ayarlar import ayarlar
from ..fiyat import ek_maliyetle
from ..models import (
    PriceReading,
    Product,
    Source,
    User,
    Watch,
    WatchSet,
)
from ..zaman import tr_gun, tr_gun_baslangici, utc_simdi
from . import urun as urun_svc
from .ortak import (
    alanlari_uygula,
    bilinmeyen_alanlari_denetle,
    para_sorunu,
)

# URL'den atılacak takip parametreleri. Aynı ürünün linki farklı kampanya
# etiketleriyle geldiğinde AYNI kaynağa düşsün — yoksa aynı sayfa 5 kez
# taranır ve fiyat geçmişi 5'e bölünür.
COP_PARAMETRELER = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "ref", "referrer", "sellerId", "merchantId",
    "boutiqueId", "adjust_t", "adjust_tracker",
    # Amazon öneri/karusel izleri. `pd_rd_i` ÖZELLİKLE tehlikeli: linkin
    # GELDİĞİ ürünün ASIN'ini taşır, açılan ürünün değil — atılmazsa kanonik
    # URL'ye alakasız bir ürün kimliği karışır.
    "pd_rd_w", "pd_rd_wg", "pd_rd_r", "pd_rd_i", "pf_rd_p", "pf_rd_r",
    "content-id", "th", "psc", "smid", "linkCode", "tag",
    # Hepsiburada / Trendyol mağaza ve kampanya izleri
    "magaza", "wt_pc", "adj_t", "adj_campaign", "adj_adgroup", "v",
    # Google Shopping tıklama kimliği. Gerçek bir link listesinde yakalandı:
    #   .../products/vxe-r1-kablosuz-mouse?srsltid=AfmBOoqyVmp6aK4B...&variant=475...
    # `srsltid` her tıklamada DEĞİŞİYOR. Atılmazsa aynı ürünün Google'dan
    # gelen iki linki iki ayrı kanonik URL üretir; ürün ikiye bölünür, aynı
    # sayfa iki kez taranır ve fiyat geçmişi parçalanır — K16'nın ihlali.
    # DİKKAT: `variant` ATILMIYOR. Shopify'da varyant AYRI BİR ÜRÜNDÜR
    # (farklı renk/boyut, farklı fiyat); onu atmak iki ayrı ürünü tek kayda
    # BİRLEŞTİRİRDİ — bölmekten beter, çünkü yanlış fiyat doğru ürüne yazılır.
    "srsltid", "gad_source", "gbraid", "wbraid", "msclkid", "ttclid",
    "epik", "irclickid", "mc_cid", "mc_eid", "yclid", "twclid",
}

# `utm_*` ailesi (büyük-küçük harf fark etmez: `UTM_SOURCE`, `Utm_Campaign`)
# ayrıca ÖNEKLE atılır — liste yalnızca beş bilinen adı kapsıyordu.
_UTM_ONEKI = "utm_"


def _cop_parametre_mi(ad: str) -> bool:
    return ad in COP_PARAMETRELER or ad.casefold().startswith(_UTM_ONEKI)


# Amazon takip verisini yolun İÇİNE gömer:
#   /dp/B09CD32DNH/ref=pd_lpo_d_sccl_4/262-3702812-9941328
# `ref=` sonrası ürünü tanımlamaz. Kesilmezse aynı ürünün "önerilerden gelen"
# linki ile doğrudan linki FARKLI kanonik URL üretir ve küresel fiyat geçmişi
# ikiye bölünür — K16'nın tam ihlali. Gerçek linklerle yapılan ilk denemede
# yakalandı; sentetik test URL'leri temiz olduğu için gözden kaçmıştı.
_YOL_KESICILER = ("ref=", "ref_=")


class IzlemeHatasi(Exception):
    """İş kuralı ihlali. Rota katmanı bunu 400'e çevirir."""


class KotaDoldu(IzlemeHatasi):
    pass


class GecersizDeger(IzlemeHatasi):
    """Kayıt VAR ama verilen değer kurala uymuyor (sınır dışı fiyat/yüzde,
    hedefsiz acil). `IzlemeHatasi`nın alt sınıfı: mevcut `except` blokları
    çalışmaya devam eder; PATCH rotası ise bunu "bulunamadı"dan (404)
    ayırıp 400 döner — yanlış değere "böyle bir izleme yok" demek yanıltıcı."""


def url_normalize(ham: str) -> str:
    """Takip parametrelerini atar, şemayı ve host'u normalize eder.

    Kanonik URL, küresel ürün modelinin can damarı: iki kullanıcı aynı ürünü
    farklı linklerle eklediğinde aynı `Source` satırına düşmeliler.
    """
    p = urlparse(ham.strip())
    host = (p.netloc or "").lower().removeprefix("www.")
    yol = _yolu_kirp(p.path)
    yol, kimlik_yolda = _kanonik_yol(host, yol)
    yol = yol.rstrip("/") or "/"

    if kimlik_yolda:
        # KİMLİK YOLDA İSE SORGU DİZESİ TÜMÜYLE ATILIR.
        #
        # Çöp parametre listesi bir KARA LİSTEDİR ve her zaman geriden gelir:
        # gerçek link listesinde Amazon'un `crid`, `qid`, `sr`, `dib_tag`,
        # `ie`, `adgrpid`, `sprefix`, `__mk_tr_TR` … parametreleri listede
        # yoktu ve aynı ASIN ÜÇ ayrı kanonik URL üretiyordu:
        #     /dp/B0DVGVZZYY
        #     /dp/B0DVGVZZYY?ie=UTF8
        #     /dp/B0DVGVZZYY?crid=…&keywords=…&qid=…&sr=1-2
        # Yani aynı ürün üç kez taranıyor ve fiyat geçmişi üçe bölünüyordu —
        # K16'nın tam ihlali. Listeyi uzatmak çözüm değil: Amazon yenisini
        # eklemeye devam eder.
        #
        # Kural şu: site kuralı ürünün kimliğini yolda tanımlıyorsa
        # (`kanonik_yol_kalibi`), sorgu dizesi TANIM GEREĞİ kimliğin parçası
        # değildir. Bu yüzden burada beyaz liste/kara liste tartışması yok.
        #
        # Kimliği tanımlanmamış sitelerde sorgu KORUNUR — çünkü orada bir
        # parametre gerçekten ürünü belirleyebilir: Shopify'da `variant`
        # ayrı bir üründür, idefix'te `vendorId` ayrı bir satıcıdır. Onları
        # atmak iki AYRI ürünü birleştirirdi; bölmekten beter, çünkü yanlış
        # fiyat doğru ürünün geçmişine yazılır.
        return urlunparse(("https", host, yol, "", "", ""))

    sorgu = "&".join(
        parca for parca in (p.query or "").split("&")
        if parca and not _cop_parametre_mi(parca.split("=")[0])
    )
    return urlunparse(("https", host, yol, "", sorgu, ""))


def _yolu_kirp(yol: str) -> str:
    """Takip verisi taşıyan yol parçasında ve sonrasında keser."""
    parcalar = yol.split("/")
    for i, parca in enumerate(parcalar):
        if parca.startswith(_YOL_KESICILER):
            return "/".join(parcalar[:i])
    return yol


def _kanonik_yol(host: str, yol: str) -> tuple[str, bool]:
    """Site kuralı ürünün KİMLİĞİNİ tanımlıyorsa yolu ona indirger.

    Döner: (yol, kimlik_yolda). İkinci değer, çağıranın sorgu dizesini
    atıp atmayacağına karar vermesi için: kimlik yolda tanımlıysa sorgu
    tanım gereği kimliğin parçası değildir (bkz. `url_normalize`).

    NEDEN: bazı sitelerde aynı ürüne iki geçerli adresle gidilebiliyor ve
    ikisi de "doğru" — aradaki fark yalnızca insan için konmuş bir metin:

        /dp/B0BSLHZKB6                              ← kısa biçim
        /MSI-271QP-QD-OLED-Gaming-Monitör/dp/B0BSLHZKB6

    Amazon ikisini de aynı ürüne çözüyor ama BİZ farklı kanonik URL
    üretiyorduk: aynı ürün iki ayrı `Source` satırına düşüyor, fiyat geçmişi
    ikiye bölünüyor ve "90 günün dibi" yanlış hesaplanıyordu (K16 ihlali).

    Kimlik kalıbı SİTE KURALINDA duruyor, burada değil: hangi yol parçasının
    ürünü tanımladığı siteye özgü bir bilgidir ve `siteler/*.yaml` o bilginin
    tek yeri. Kural tanımlı değilse yol olduğu gibi kalır.

    `kanonik_yol_bicimi` isteğe bağlı. Verilmezse eşleşen parça olduğu gibi
    kullanılır. Verildiğinde eşleşme ona GÖRE YENİDEN YAZILIR — çünkü bazı
    sitelerde aynı kimliğe birden çok yol biçimi gidiyor ve "eşleşeni al"
    yetmiyor:

        /dp/B0BSLHZKB6           ┐
        /gp/product/B0BSLHZKB6   ┘ ikisi de aynı ürün, farklı biçim

    Şablon eşleşmesiz kalırsa yol korunur: yanlış bir kırpmayla iki farklı
    ürünü birleştirmek, ayrı bırakmaktan çok daha pahalıdır (fiyat geçmişleri
    karışır ve geri alınamaz).
    """
    kural = siteler.kural(host)
    kalip = kural.get("kanonik_yol_kalibi")
    if not kalip:
        return yol, False
    eslesme = re.search(kalip, yol)
    if not eslesme:
        # Şablon tutmadı: yol korunur ve kimlik BELİRLENMEMİŞ sayılır.
        # Yanlış bir kırpmayla iki farklı ürünü birleştirmek, ayrı
        # bırakmaktan çok daha pahalıdır.
        return yol, False
    bicim = kural.get("kanonik_yol_bicimi")
    return (eslesme.expand(bicim) if bicim else eslesme.group(0)), True


def _urun_adi_uret(url: str) -> str:
    """Ağa çıkmadan, URL'den okunabilir geçici ad. Gerçek başlık ilk taramada
    gelir — kullanıcıyı istek içinde 10 saniye bekletmeye değmez."""
    p = urlparse(url)
    parcalar = [s for s in p.path.split("/") if s]
    ham = parcalar[-1] if parcalar else p.netloc
    for ek in (".html", ".htm", ".php", ".aspx"):
        ham = ham.removesuffix(ek)
    ad = ham.replace("-", " ").replace("_", " ").strip()
    # Akakçe tarzı ",1234567" son ekini at
    ad = ad.split(",")[0].strip()
    return (ad[:80] or p.netloc) if ad else p.netloc


# ─────────────── Toplayıcı arama sorgusu (F1) ───────────────
#
# Ürün bot duvarı yüzünden HİÇ okunamıyorsa adı hiç gelmez (`ad_gecici`
# kalır) ve toplayıcı araması kilitli kalıyordu — tam da başka kaynağa en
# çok ihtiyaç duyulan durumda. Sıra: elle sorgu → okunmuş ad → linkten
# türetme → yok. Eşleşme yine yalnızca kullanıcı seçince eklenir.

ARAMA_SORGU_EN_AZ = 2
ARAMA_SORGU_EN_COK = 120
_SLUG_UZANTI = re.compile(r"\.(html?|php|aspx?|jsp)$", re.IGNORECASE)
# Akakçe tarzı ",1234567" son eki (bkz. `_urun_adi_uret`).
_SLUG_SAYI_EKI = re.compile(r",\d+$")
# Mağaza kimliğinden önce gelen tek bağlaç: Trendyol/Hepsiburada "-p-…",
# "-pm-…", Amazon "dp".
_KIMLIK_BAGLACI = {"p", "pm", "dp", "pd"}
# Tek başına ürün anlatmayan genel yol sözcükleri.
_GENEL_SOZCUK = {"urun", "ürün", "product", "products", "detail", "detay",
                 "item", "index", "page", "sku", "ref", "id"}


def _sondaki_kimlik_sayisi(kelimeler: list[str]) -> int:
    """Sondaki mağaza kimliği kaç kelime tutuyor (0, 1 ya da 2).

    EN ÇOK BİR kimlik atılır, döngü yok. Kimlik: (a) yalnızca rakam ve en
    az 5 hane (`123456789`), önünde bağlaç varsa o da gider; ya da (b) önünde
    bağlaç (`p`, `pm`, `dp`, `pd`) olan harf+rakam karışık kelime
    (`p-HBCV00000ABC`), bağlaçla birlikte. Bağlaçsız harf+rakam karışık son
    kelime MODEL KODUDUR ve kalır (`vg27aq1a`, `wh1000xm5`): izlenen
    ürünlerin çoğu monitör ve aramanın asıl anahtarı o. Ardından kimlik
    gelmeyen bağlaç atılmaz (`hdmi-kablo-dp`).
    """
    if not kelimeler:
        return 0
    son = kelimeler[-1]
    bagliy = len(kelimeler) >= 2 and kelimeler[-2].casefold() in _KIMLIK_BAGLACI
    if son.isdigit() and len(son) >= 5:
        return 2 if bagliy else 1
    karisik = any(c.isalpha() for c in son) and any(c.isdigit() for c in son)
    return 2 if karisik and bagliy else 0


def _anlamli(kelime: str) -> bool:
    return (kelime.isalpha() and len(kelime) >= 3
            and kelime.casefold() not in _GENEL_SOZCUK)


def linkten_arama_sorgusu(url: str) -> str | None:
    """URL yolunun son parçasından arama metni; kimlik gibi görünüyorsa None.

    Kural (saf): parçada `=` varsa (Amazon `ref=…` izi) None. Uzantı ve
    sondaki `,rakamlar` eki atılır, `-`/`_` boşluğa çevrilir. Sondaki EN ÇOK
    BİR mağaza kimliği bağlacıyla atılır (`_sondaki_kimlik_sayisi`):
    `logitech-mx-master-3s-p-HBCV00000ABC` → "logitech mx master 3s", ama
    model kodu kalır: `asus-tuf-gaming-vg27aq1a` olduğu gibi. Kalan metinde en az bir anlamlı kelime (tamamı
    harf, ≥ 3 karakter, genel yol sözcüğü değil) ve harf içeren en az iki
    kelime yoksa sorgu TÜRETİLMEZ: kimlikle (`SKU-12345-TR`, UUID) arama her
    zaman boş döner ve "eşleşme yok" yanılgısı yaratırdı; None ise arayüz
    elle arama kutusunu açar.

    Yalnızca SON parçaya bakılır, öncekilere geri gidilmez: yolun üst
    parçaları çoğunlukla kategori adıdır ("elektronik/kulaklik") ve onunla
    aramak alakasız aday getirir.
    """
    yol = unquote(urlparse(url).path)
    parcalar = [p for p in yol.split("/") if p.strip()]
    if not parcalar or "=" in parcalar[-1]:
        return None
    ham = _SLUG_SAYI_EKI.sub("", _SLUG_UZANTI.sub("", parcalar[-1]))
    kelimeler = ham.replace("-", " ").replace("_", " ").split()
    atilacak = _sondaki_kimlik_sayisi(kelimeler)
    if atilacak:
        kelimeler = kelimeler[:-atilacak]
    if not any(_anlamli(k) for k in kelimeler):
        return None
    if sum(1 for k in kelimeler if any(c.isalpha() for c in k)) < 2:
        return None
    sorgu = " ".join(kelimeler)
    if len(sorgu) > ARAMA_SORGU_EN_COK:
        sorgu = sorgu[:ARAMA_SORGU_EN_COK].rsplit(" ", 1)[0]
    return sorgu


def arama_sorgusu(q: str | None, *, ad: str, ad_gecici: bool,
                  kaynak_url: str | None) -> str | None:
    """Toplayıcıda ne aranacağı. Saf: ağ ve veritabanı yok.

    `q` (elle) verildiyse kırpılır ve ad durumuna bakılmadan o kullanılır;
    kırpılmış uzunluk sınır dışındaysa `GecersizDeger`. Yoksa okunmuş ad;
    ad geçiciyse ilk kaynağın linkinden türetme. Hiçbiri yoksa None
    ("türetilemedi": çağıran kullanıcıdan elle sorgu ister).
    """
    if q is not None:
        q = q.strip()
        if not ARAMA_SORGU_EN_AZ <= len(q) <= ARAMA_SORGU_EN_COK:
            raise GecersizDeger(
                f"Arama metni {ARAMA_SORGU_EN_AZ}–{ARAMA_SORGU_EN_COK} "
                "karakter olmalı.")
        return q
    if not ad_gecici:
        return ad
    return linkten_arama_sorgusu(kaynak_url) if kaynak_url else None


def urun_arama_sorgusu(urun: Product, q: str | None) -> str | None:
    """`arama_sorgusu`nun ürünle çağrılışı: "ilk kaynak" en eski kaynaktır
    (en küçük kimlik; ürün o linkle eklendi). Kaynaklar `izleme_getir`de
    yüklenmiş olmalı, ek sorgu açılmaz."""
    ilk = min(urun.sources, key=lambda s: s.id, default=None)
    return arama_sorgusu(q, ad=urun.ad, ad_gecici=bool(urun.ad_gecici),
                         kaynak_url=ilk.url if ilk else None)


def _kayit_noktasi(db: Session):
    """`db.begin_nested()` — SQLite'ta dış işlemin GERÇEKTEN açık olduğu
    garanti edilerek.

    ÖLÇÜLDÜ: pysqlite (eski işlem kipi) `BEGIN`i yalnızca INSERT/UPDATE/
    DELETE'ten hemen önce gönderiyor. İstekteki İLK yazma bir SAVEPOINT ise
    SQLite onu kendi işlemi sayıyor ve `RELEASE` o işlemi COMMIT ediyor:
    yeni link + geçersiz set ile yapılan bir `ekle` hata verdiği hâlde
    ürün ve kaynak satırları veritabanında kalıyordu (rota commit etmeden
    kapattığı hâlde). Dış işlemi elle açmak bunu engelliyor. PostgreSQL'de
    işlem zaten ilk sorguyla açılıyor; orada bu adım atlanır.
    """
    baglanti = db.connection()
    if baglanti.dialect.name == "sqlite":
        ham = baglanti.connection.dbapi_connection
        if ham is not None and not ham.in_transaction:
            baglanti.exec_driver_sql("BEGIN")
    return db.begin_nested()


def _kanonik_url(url: str) -> str:
    """`url_normalize` + bozuk adresi `IzlemeHatasi`ya çevirme.

    `urlparse` bozuk köşeli parantezde (`http://[::1`) ValueError atıyor;
    servisi çağıran bot yalnızca `IzlemeHatasi` yakaladığı için bu işlenmeyen
    bir hataya dönüşüyordu."""
    try:
        return url_normalize(url)
    except ValueError:
        raise IzlemeHatasi(
            "Bu adres geçerli bir bağlantı değil; linki baştan kopyalayıp "
            "yapıştır.") from None


def kaynak_bul_veya_olustur(db: Session, url: str) -> Source:
    """URL'yi küresel kaynak tablosuna bağlar; yoksa ürünüyle birlikte kurar.

    Ürün paylaşımının gerçekleştiği yer burası: aynı linki ekleyen ikinci
    kullanıcı yeni satır yaratmaz, mevcut ürüne bağlanır ve tüm fiyat
    geçmişini anında görür.
    """
    kanonik = _kanonik_url(url)

    # SSRF kapısı (bkz. aglar.py). Asıl koruma çekme anındadır; buradaki
    # kontrol kullanıcının anlamlı bir hata görmesi içindir.
    sorun = aglar.url_sorunu(kanonik)
    if sorun is not None:
        raise IzlemeHatasi(f"Bu adres izlenemez: {sorun}")

    kaynak = db.query(Source).filter(Source.url == kanonik).one_or_none()
    if kaynak is not None:
        return kaynak

    host = siteler.host_cikar(kanonik)
    kural = siteler.kural(kanonik)

    # YARIŞ: aynı yeni linki aynı anda ekleyen iki istek de yukarıdaki
    # sorgudan "yok" alır; ikincinin INSERT'i `sources.url` tekilliğine
    # takılır. Eskiden IntegrityError yakalanmıyordu ve kullanıcı 500
    # görüyordu. Ekleme bir SAVEPOINT içinde: ihlalde yalnızca bu adım
    # (yarışı kaybedenin geçici ürünü dahil) geri alınır, kazananın
    # kaynağı okunup normal akışa dönülür — aynı link aynı ürüne bağlanır.
    try:
        with _kayit_noktasi(db):
            urun = Product(ad=_urun_adi_uret(kanonik), ad_gecici=True,
                           izleyen_sayisi=0)
            db.add(urun)
            db.flush()

            kaynak = Source(
                product_id=urun.id, url=kanonik, host=host,
                satici=kural.get("satici"), toplayici=bool(kural.get("toplayici")),
            )
            db.add(kaynak)
            db.flush()
    except IntegrityError:
        kaynak = db.query(Source).filter(Source.url == kanonik).one_or_none()
        if kaynak is None:
            raise                 # tekillik dışı bir ihlal — yutulmamalı
    return kaynak


def kaynak_ekle(db: Session, kullanici: User, izleme_id: int,
                url: str) -> Source:
    """İzlenen ürüne İKİNCİ bir kaynak bağlar (çoklu kaynak kurgusu).

    Tipik kullanım: kullanıcı bir mağaza linki eklemiş, sonra aynı ürünün
    toplayıcı (akakçe) sayfasını da ekliyor. Sistem her turda hepsini okur ve
    EN UCUZU bildirir; ayrıca bir kaynak bot duvarına takılsa bile ürün
    okunmaya devam eder.

    ONAY KULLANICININ: bu fonksiyon yalnızca kullanıcının açıkça seçtiği bir
    URL ile çağrılır. Otomatik eşleştirme yapılmıyor — yanlış ürünün fiyatını
    doğru ürünün geçmişine yazmak, sessiz ve geri dönüşü olmayan bir veri
    hatasıdır (bkz. toplayici.py).
    """
    w = (db.query(Watch)
         .filter(Watch.id == izleme_id, Watch.user_id == kullanici.id)
         .one_or_none())
    if w is None:
        raise IzlemeHatasi("İzleme bulunamadı")

    kanonik = _kanonik_url(url)
    sorun = aglar.url_sorunu(kanonik)
    if sorun is not None:
        raise IzlemeHatasi(f"Bu adres izlenemez: {sorun}")

    mevcut = db.query(Source).filter(Source.url == kanonik).one_or_none()
    if mevcut is not None:
        if mevcut.product_id == w.product_id:
            return mevcut                 # zaten bu ürünün kaynağı
        # ADRES BAŞKA BİR ÜRÜNE BAĞLI. Taşımak iki ürünü birleştirmek demek;
        # fiyat geçmişleri karışır ve bu GERİ ALINAMAZ. Kullanıcıya ayrı ürün
        # olarak eklemesini söylemek, sessizce birleştirmekten iyidir.
        raise IzlemeHatasi(
            "Bu adres başka bir ürüne bağlı. Ayrı ürün olarak ekleyebilirsin.")

    # `kaynak_bul_veya_olustur` KULLANILMIYOR: o fonksiyon adres yeniyse
    # yanına bir Product da yaratır. Burada ürün zaten var; geçici bir ürün
    # yaratıp sonra silmek, Product→Source cascade'i yüzünden yeni kaynağı da
    # silerdi. Kaynağı doğrudan mevcut ürüne bağlamak hem daha basit hem doğru.
    kural = siteler.kural(kanonik)
    kaynak = Source(
        product_id=w.product_id, url=kanonik,
        host=siteler.host_cikar(kanonik),
        satici=kural.get("satici"), toplayici=bool(kural.get("toplayici")),
    )
    db.add(kaynak)
    # Yeni kaynak bu turda okunsun — kullanıcı eklediği mağazanın fiyatını
    # bir sonraki uzun aralığı beklemeden görmeli.
    w.product.sonraki_kontrol = None
    db.flush()
    return kaynak


# BACKLOG A5: kıvılcım gün penceresi sınırları. Alt sınır (7) analiz
# katmanının MIN_GUN'unun altında bile anlamlı bir şekil vermesi için
# yeterince geniş; üst sınır (365) sınırsız bırakmayı (tek istekte tüm
# geçmişin belleğe çekilmesi) engelliyor.
KIVILCIM_VARSAYILAN_GUN = 90
KIVILCIM_MIN_GUN = 7
KIVILCIM_AZAMI_GUN = 365


def kivilcimlar(db: Session, kullanici: User,
                gun: int = KIVILCIM_VARSAYILAN_GUN) -> dict[int, list[float]]:
    """Panel kartlarındaki minik grafik için TEK sorguda toplu veri.

    35 ürün için 35 ayrı istek atmak kabul edilemez (BACKLOG A5) — bu yüzden
    `watches` ve `price_readings` TEK JOIN'li sorguda birleşir; ürün
    sahipliği `Watch.user_id` üzerinden filtrelenir. Anahtar İZLEME id'sidir,
    ürün id'si DEĞİL: aynı ürünü izleyen başka bir kullanıcının izleme
    id'siyle bu veriye ulaşılamaz — her satır zaten `Watch.user_id ==
    kullanici.id` süzgecinden geçmiş durumda.

    Gün kırılımı `analiz.gunluk_minimumlar` ile TÜRKİYE TAKVİMİNE göre
    yapılır (SQL `date()` UTC gün sınırı kullanırdı ve bu, aynı ürünün
    sinyal hesabındaki (worker.py, A2) gün sayısından FARKLI bir sayı
    üretebilirdi — iki yerde iki ayrı "gün" tanımı olurdu).

    Tarih taşınmaz, yalnızca fiyat dizisi: kıvılcımda eksen yok, yer kaplar.
    Geçmişi olmayan izleme sözlükte HİÇ görünmez (boş dizi değil) — arayüz
    tarafında "veri yok" ile "sıfır günlük geçmiş" ayrımını netleştirir.

    V1b (MIMARI K82): değerler detay grafiğiyle aynı kuraldan — kaynak
    başına günlük en düşük, o gün okunmayan kaynak bir gün taşınır, stokta
    yok okunan taşınmaz. Sorgu pencereden BİR TÜRKİYE GÜNÜ önce başlar
    (ilk günün taşıması); o gün çıktıda yok. Sorgu sayısı aynı (tek JOIN).
    """
    sinir = utc_simdi() - timedelta(days=gun)
    sorgu_siniri = tr_gun_baslangici(tr_gun(sinir) - timedelta(days=1))

    satirlar = (db.query(Watch.id, PriceReading.ts, PriceReading.fiyat,
                         PriceReading.source_id, PriceReading.stokta_var)
               .join(PriceReading, PriceReading.product_id == Watch.product_id)
               .filter(Watch.user_id == kullanici.id,
                       PriceReading.ts >= sorgu_siniri)
               .all())

    ham: dict[int, list[analiz.Okuma]] = {}
    for izleme_id, ts, fiyat, kaynak, stokta in satirlar:
        o = analiz.okuma_satiri(ts, fiyat, kaynak, stokta)
        if o is not None:
            ham.setdefault(izleme_id, []).append(o)

    sonuc = {}
    for izleme_id, okumalar in ham.items():
        gunluk = analiz.pencere_gunluk_minimumlari(okumalar, sinir)
        if gunluk:                        # geçmişi olmayan izleme sözlükte yok
            sonuc[izleme_id] = [f for _, f in sorted(gunluk.items())]
    return sonuc


def izlemeler(db: Session, kullanici: User,
              kaynaklarla: bool = False) -> list[Watch]:
    """Kullanıcının izlemeleri — ürünleriyle BİRLİKTE yüklenir.

    `selectinload` olmadan her satırın `w.product` erişimi ayrı bir SELECT
    açar (N+1): 20 izleme = 21 sorgu. Bu liste hem web ana ekranında hem
    /liste komutunda her açılışta çekiliyor, yani en sıcak sorgu yolu burası.
    `selectinload` (JOIN değil) seçildi çünkü ilişki koleksiyon değil ama
    JOIN, satır çoğaltmadan kaçınmak için gereksiz; iki sorguyla biter.

    `kaynaklarla` VARSAYILAN OLARAK KAPALI: yalnızca CSV dışa aktarma
    (BACKLOG H1) ürün başına mağaza linkine ihtiyaç duyuyor ve onsuz
    `w.product.sources` erişimi ürün başına bir SELECT daha açardı — tam
    kaçınılan N+1. Bayrak, o üçüncü sorgunun bedelini EN SICAK yola
    (panel/`/liste`) ödetmemek için var; sahiplik süzgeci tek yerde
    kalsın diye dışa aktarma kendi sorgusunu YAZMIYOR.
    """
    yukleme = [selectinload(Watch.product), selectinload(Watch.setler)]
    if kaynaklarla:
        yukleme.append(selectinload(Watch.product).selectinload(Product.sources))
    sonuc = (db.query(Watch)
             .options(*yukleme)
             .filter(Watch.user_id == kullanici.id)
             .order_by(Watch.created_at.desc())
             .all())
    # B1 — fiyatın gerçek yaşı: izleme sayısından bağımsız TEK gruplu sorgu.
    izlemeleri_isle(db, sonuc)
    return sonuc


# ─────────────────── "Hedefte" — TEK kural (F3) ───────────────────
#
# Web, CLI ve bot "hedefte" kararını kendileri vermez: hepsi buradan okur
# (API'de `IzlemeYaniti.hedefte`). Bayat fiyatla "hedefte" denmez — fiyatı
# `urun.FIYAT_ESKI_GUN` günden eski ürün, fiyatı hedefin altında olsa da
# hedefte sayılmaz; yüzler nedenini `eski_fiyatla_hedef_alti` ile söyler.
#
# Kilitli ("aldım") izleme için ayrı dal YOK — bugünkü davranış: karar
# güncel fiyata göre verilir (ödenen fiyata değil), yaş kuralı da aynen işler.
#
# F5 — karar ETKİN fiyatla (ürün fiyatı + elle girilen ek maliyet). Kilitli
# izlemede de `kilitli_fiyat` bu karara girmez.
#
# ETKİN FİYAT — TEK kural (F5): hedefle ya da bütçeyle yapılan her
# karşılaştırma (hedef/acil, set toplamı, karşılaştırma sırası ve uzaklığı,
# ALIM_SONRASI, tarama sıklığındaki hedefe yakınlık) `guncel_fiyat +
# ek_maliyet` ile yapılır. Fiyat hareketi sinyalleri (seri, sinyal/dip,
# YUZDE, DIP, fırsatlar, koruma katmanı) ham fiyatla kalır: onlar ürünün
# ortak serisinin özellikleri. Etkin fiyat hiçbir yere YAZILMAZ.


def etkin_fiyat(w: Watch) -> float | None:
    """Ürün fiyatı + izlemenin ek maliyeti (`fiyat.ek_maliyetle`); fiyat
    bilinmiyorsa None, ek yoksa ürün fiyatının kendisi."""
    return ek_maliyetle(w.product.guncel_fiyat if w.product else None,
                        w.ek_maliyet)


def hedef_durumu(w: Watch) -> str | None:
    """İzlemenin hedefe göre durumu; fiyat = etkin fiyat (F5, `etkin_fiyat`).

    None: hedef ya da fiyat yok · "uzak": fiyat hedefin üstünde ·
    "eski": fiyat hedefin altında AMA fiyat eski (hedefte sayılmaz) ·
    "hedefte": fiyat hedefin altında ve taze.

    Yaş yalnızca fiyat hedefin altındayken sorulur; hesaplanmamışsa
    `urun.FiyatYasiBilinmiyor` yükselir (sessizce taze sayılmaz).
    """
    hedef = w.hedef_fiyat
    urun = w.product
    fiyat = etkin_fiyat(w)
    if not hedef or not fiyat:
        return None
    if fiyat > hedef:
        return "uzak"
    return "eski" if urun_svc.fiyati_eski_mi(urun) else "hedefte"


def hedefte_mi(w: Watch) -> bool:
    """Hedef var, fiyat var, fiyat ≤ hedef VE fiyat eski değil."""
    return hedef_durumu(w) == "hedefte"


def fiyat_durumu_gosterim(w: Watch, durum: str | None = None) -> str | None:
    """İzleme düzeyinde GÖSTERİLECEK fiyat durumu metni — TEK kural.

    Hedef satırı zaten "fiyat eski" diyorsa (`hedef_durumu` == "eski") aynı
    söz ikinci kez yazılmaz: None. Aksi hâlde ürünün `fiyat_durumu_metni`
    (fiyat kullanılabilirse None). Web, CLI ve bot bu değeri aynen yazar;
    yüzlerde ayrı bastırma koşulu yoktur. `durum`: çağıran `hedef_durumu`nu
    zaten hesapladıysa yeniden hesaplanmasın diye. Ürünün fiyat yaşı
    işlenmiş olmalı (`hedef_durumu` gibi)."""
    if durum is None:
        durum = hedef_durumu(w)
    if durum == "eski":
        return None
    return getattr(w.product, "fiyat_durumu_metni", None) if w.product else None


def eski_fiyat_aciklamasi(durum: str | None) -> str | None:
    """Hedef satırı "fiyat eski" diyorsa (`hedef_durumu` == "eski") nedenin
    açıklaması — web'de rozetin title'ı; değilse None. Eşik sayısı metne
    `urun.FIYAT_ESKI_GUN`dan girer, arayüz sayıyı kendisi yazmaz (Kontrol
    noktası 2). `durum`: çağıranın zaten hesapladığı `hedef_durumu`."""
    if durum != "eski":
        return None
    return (f"Fiyat {urun_svc.FIYAT_ESKI_GUN} günden eski: hedefin altında "
            "görünse de hedefte sayılmadı")


def yeniden_kur_etkin_gun(w: Watch) -> int:
    """İzlemenin ETKİN yeniden kurma süresi (gün) — kural saf alan
    katmanında (`analiz.yeniden_kur_etkin_gun`; uyarı freni de onu
    kullanır). Yüzler bu değeri gösterir, varsayılanı kendileri tutmaz."""
    return analiz.yeniden_kur_etkin_gun(w.yeniden_kur_gun)


def izlemeleri_isle(db: Session, izlemeler: list[Watch]) -> None:
    """Yanıt öncesi hazırlık: ürünlere fiyat yaşı (`urun.fiyat_yasini_isle`,
    en çok bir sorgu), izlemelere `hedefte` / `eski_fiyatla_hedef_alti` /
    `etkin_fiyat` / `fiyat_durumu_gosterim` / `eski_fiyat_aciklamasi` /
    `yeniden_kur_etkin_gun` (`IzlemeYaniti` alanları — istek ömürlü düz nitelik, sütun değil)."""
    urun_svc.fiyat_yasini_isle(db, (w.product for w in izlemeler))
    for w in izlemeler:
        durum = hedef_durumu(w)
        w.hedefte = durum == "hedefte"
        w.eski_fiyatla_hedef_alti = durum == "eski"
        w.etkin_fiyat = etkin_fiyat(w)
        w.fiyat_durumu_gosterim = fiyat_durumu_gosterim(w, durum)
        w.eski_fiyat_aciklamasi = eski_fiyat_aciklamasi(durum)
        w.yeniden_kur_etkin_gun = yeniden_kur_etkin_gun(w)


# BACKLOG D1: Keepa'nın Deals'ının uyarlanmışı — "iyi fiyatta" olanlar.
FIRSAT_VARSAYILAN_EN_AZ_GUN = 7
FIRSAT_VARSAYILAN_SINYALLER = ("dip", "ucuz")
FIRSAT_GECERLI_SINYALLER = frozenset({"dip", "ucuz", "pahali"})


def firsatlar(
    db: Session,
    kullanici: User,
    en_az_gun: int = FIRSAT_VARSAYILAN_EN_AZ_GUN,
    sinyaller: tuple[str, ...] = FIRSAT_VARSAYILAN_SINYALLER,
) -> list[Watch]:
    """"Bu iyi bir fiyat mı" listesi, yüzdeliğe göre azalan sıralı.

    EK SORGU AÇMIYOR: `izlemeler()` ile AYNI ilke — A1'in worker.py'de her
    taramada yazdığı `sinyal`/`yuzdelik`/`gecmis_gun` sütunlarından okur,
    `analiz.fiyat_baglami()`'yi BURADA TEKRAR ÇAĞIRMAZ (bu, ürün başına bir
    sorgu daha açardı — tam N+1 kaçınmanın bozulduğu yer olurdu).

    NOT (BACKLOG D1'in kendi metninden bir sapma): `sahte_indirim` rozeti
    BİLEREK YOK. D1 hem "ek sorgu yok" hem "sahte_indirim işaretli döner"
    diyordu ama ikisi birlikte imkânsız — `sahte_indirim` A1'de BİLEREK
    kalıcı sütun YAPILMADI (bkz. models.py::Product yorum satırı: "kart
    bunları göstermiyor, gösteren detay sayfası zaten canlı hesaplıyor").
    Fırsatlar listesi de bir "kart" listesi; aynı gerekçe buraya da
    genişletildi — detay sayfasına gidince zaten canlı hesaplanıyor.

    `gecmis_gun < en_az_gun` (ya da hiç yok) olan ürün SESSİZCE elenir: 3
    günlük veriden "fırsat" demek yalan olur.

    DURAKLATILMIŞ (`aktif` değil) ve ALINMIŞ (`kilitli`: "aldım" izlemeyi
    kilitler, bkz. `aldim`) izleme fırsat değildir: ilkinin ürünü taranmıyor
    olabilir (sinyal bayat), ikincisi için "al" demek anlamsız.
    """
    sonuc = (
        db.query(Watch)
        .join(Product, Watch.product_id == Product.id)
        .options(selectinload(Watch.product), selectinload(Watch.setler))
        .filter(
            Watch.user_id == kullanici.id,
            Watch.aktif.is_(True),
            Watch.kilitli.isnot(True),
            Product.sinyal.in_(sinyaller),
            Product.gecmis_gun.isnot(None),
            Product.gecmis_gun >= en_az_gun,
        )
        .order_by(Product.yuzdelik.desc())
        .all()
    )
    # B1 — `izlemeler()` ile aynı: en çok BİR gruplu sorgu (boş listede hiç).
    izlemeleri_isle(db, sonuc)
    # F3 — fiyatı eski ürün fırsat değildir: sinyal o eski fiyattan
    # hesaplandı, bugün geçerli olduğuna dair kanıt yok. Süzme sorgudan sonra
    # (yaş sorguda değil, `fiyat_yasini_isle`de hesaplanıyor; liste limitsiz).
    return [w for w in sonuc if not urun_svc.fiyati_eski_mi(w.product)]


def izleme_getir(db: Session, kullanici: User, izleme_id: int) -> Watch:
    # Kaynaklar da yüklenir: detay ucu her kaynağın çıkış linkini üretiyor,
    # tembel bırakılırsa kaynak başına ayrı sorgu açılır.
    w = (db.query(Watch)
         .options(selectinload(Watch.product).selectinload(Product.sources),
                  selectinload(Watch.setler))
         .filter(Watch.id == izleme_id, Watch.user_id == kullanici.id)
         .one_or_none())
    if w is None:
        raise IzlemeHatasi("İzleme bulunamadı")
    return w


def _izleyen_sayaci(db: Session, urun_id: int, delta: int) -> None:
    """Sayacı VERİTABANINDA artırır/azaltır — Python'da değil.

    `urun.izleyen_sayisi = urun.izleyen_sayisi + 1` bir OKU-DEĞİŞTİR-YAZ
    dizisidir: aynı ürünü aynı anda ekleyen iki istek de 5 okur, ikisi de 6
    yazar, biri kaybolur. Sayaç yalnızca tarama önceliğini belirlediği için
    felaket değil ama zamanla gerçeklikten kopar. Tek UPDATE ifadesi bunu
    veritabanının atomikliğine devreder.

    Azaltmada `CASE` kullanılıyor, `MAX()` değil: SQLite'ta `max(a,b)` skaler,
    PostgreSQL'de ise `MAX()` bir toplam (aggregate) fonksiyonudur ve orada
    `GREATEST` gerekir. `CASE` iki motorda da aynı çalışır.
    """
    mevcut = case((Product.izleyen_sayisi.is_(None), 0),
                  else_=Product.izleyen_sayisi)
    yeni = mevcut + delta if delta > 0 else case(
        (mevcut + delta < 0, 0), else_=mevcut + delta)
    (db.query(Product)
     .filter(Product.id == urun_id)
     .update({Product.izleyen_sayisi: yeni}, synchronize_session=False))


# ── Değer sınırları — SERVİS katmanında ──
#
# Şemadaki (semalar.IzlemeGuncelleIstegi) `Field` sınırları yalnızca HTTP
# yolunu korur; Telegram botu servisi doğrudan çağırıyor (bot/uygulama.py
# `hs:`/`ss:`/`yz:`) ve şemadan hiç geçmiyor. Üstelik şema da yetmiyordu:
# Python'un `json`u `Infinity`yi kabul ediyor, `gt=0` sonsuzu geçiriyor.
# Sonuç: sonsuz/negatif hedef, 1-90 dışı yüzde, `timedelta`yı taşıran
# susturma (OverflowError → 500). Sınırlar şemadakilerle AYNI tutulmalı.
FIYAT_ALANLARI = ("hedef_fiyat", "acil_fiyat", "kilitli_fiyat", "ek_maliyet")
TAMSAYI_SINIRLARI = {
    "dusus_yuzdesi": (1, 90),     # worker.py'nin yüzde kuralının aralığı
    "sustur_gun": (0, 365),       # 0 = susturmayı kaldır
    "yeniden_kur_gun": (0, 365),  # 0 = hiç yeniden kurma
}


def _degerleri_dogrula(alanlar: dict) -> None:
    """Fiyatlar sonlu, > 0 ve en az 1 kuruş (kilitli fiyat ≥ 0: şema `ge=0`
    — bedelsiz edinilmiş parça 0 ile kilitlenebilir; ek maliyet 0 değil,
    kaldırmak için `None` — F5), gün/yüzde alanları aralığında tam sayı
    olmalı. Tek kural `ortak.para_sorunu`. `None` "temizle" anlamına geldiği
    için (PATCH semantiği) burada geçerli."""
    for ad in FIYAT_ALANLARI:
        deger = alanlar.get(ad)
        if deger is None:
            continue
        sorun = para_sorunu(deger, sifir_olabilir=ad == "kilitli_fiyat")
        if sorun is not None:
            raise GecersizDeger(f"Geçersiz {ad}: {sorun}")
    for ad, (alt, ust) in TAMSAYI_SINIRLARI.items():
        deger = alanlar.get(ad)
        if deger is None:
            continue
        if (isinstance(deger, bool) or not isinstance(deger, int)
                or not alt <= deger <= ust):
            raise GecersizDeger(
                f"Geçersiz {ad}: {alt}-{ust} arasında bir tam sayı olmalı")


def _acil_tutarliligi(hedef: float | None, acil: float | None) -> None:
    """ACİL eşiği hedefin İÇİNDE bir eşiktir: acil varsa hedef de olmalı ve
    acil ≤ hedef. worker.py ACİL için ayrı bir dal açmıyor ("acil her zaman
    hedefin altında") — hedefsiz bir acil HİÇ tetiklenmez, hedefin üstündeki
    bir acil ise hedefi deler. Bu varsayım eskiden hiçbir yerde zorlanmıyordu."""
    if acil is None:
        return
    if hedef is None:
        raise GecersizDeger("Acil fiyat için önce bir hedef fiyat koymalısın")
    if acil > hedef:
        raise GecersizDeger("Acil fiyat hedef fiyatın üstünde olamaz")


def ekle(db: Session, kullanici: User, url: str,
         hedef_fiyat: float | None = None, acil_fiyat: float | None = None,
         set_idler: list[int] | None = None) -> Watch:
    _degerleri_dogrula({"hedef_fiyat": hedef_fiyat, "acil_fiyat": acil_fiyat})
    _acil_tutarliligi(hedef_fiyat, acil_fiyat)

    limit = ayarlar().kullanici_basina_izleme_limiti
    mevcut = db.query(Watch).filter(Watch.user_id == kullanici.id).count()
    if mevcut >= limit:
        raise KotaDoldu(
            f"Ücretsiz planda en fazla {limit} ürün izleyebilirsin. "
            "Önce izlemediğin bir ürünü çıkar.")

    kaynak = kaynak_bul_veya_olustur(db, url)

    var_olan = (db.query(Watch)
                .filter(Watch.user_id == kullanici.id,
                        Watch.product_id == kaynak.product_id)
                .one_or_none())
    if var_olan is not None:
        raise IzlemeHatasi("Bu ürünü zaten izliyorsun")

    setler = [_set_dogrula(db, kullanici, sid) for sid in (set_idler or [])]

    w = Watch(user_id=kullanici.id, product_id=kaynak.product_id,
              hedef_fiyat=hedef_fiyat, acil_fiyat=acil_fiyat)

    # YARIŞ: aynı kullanıcının aynı ürünü iki kez (çift tıklama, bot + web)
    # aynı anda eklemesi yukarıdaki `var_olan` kontrolünü ikisinde de geçer;
    # ikincisi `uix_watch_user_product`a takılır. SAVEPOINT içinde ekleyip
    # ihlali yakalıyoruz: sonuç tek başına gelen ikinci istekle AYNI —
    # "zaten izliyorsun" (400), 500 değil. Sayaç artışı bu adımdan SONRA:
    # kaybeden istek sayacı şişirmemeli.
    try:
        with _kayit_noktasi(db):
            db.add(w)
            w.setler = setler     # oturuma eklendikten SONRA (backref uyarısı)
            db.flush()
    except IntegrityError:
        var_olan = (db.query(Watch)
                    .filter(Watch.user_id == kullanici.id,
                            Watch.product_id == kaynak.product_id)
                    .one_or_none())
        if var_olan is None:
            raise                 # başka bir kısıt — yutulmamalı
        raise IzlemeHatasi("Bu ürünü zaten izliyorsun") from None

    _izleyen_sayaci(db, kaynak.product_id, +1)

    # Ürün ilk turda taransın. `sonraki_kontrol` sıfırlanır, `son_kontrol`
    # DEĞİL: ikincisi "en son ne zaman okundu" olgusudur ve arayüzde
    # gösterilir. Eskiden burada o da siliniyordu — yani başkasının aylardır
    # izlediği bir ürüne yeni biri abone olunca, ürün herkes için "hiç
    # kontrol edilmemiş" görünüyordu.
    urun = db.get(Product, kaynak.product_id)
    urun.sonraki_kontrol = None

    db.commit()
    db.refresh(w)
    izlemeleri_isle(db, [w])               # yanıt `IzlemeYaniti` (B1, F3)
    return w


# Kullanıcının PATCH ile değiştirebileceği alanların TAM listesi.
# Kuralların gerekçesi için bkz. `ortak.alanlari_uygula`.
GUNCELLENEBILIR = frozenset({
    "hedef_fiyat", "acil_fiyat", "aktif", "kilitli", "kilitli_fiyat",
    "dusus_yuzdesi", "yeniden_kur_gun", "ek_maliyet",
})

# Bunlara açıkça `null` gönderilmesi "değeri SİL" demektir.
# `aktif`/`kilitli` burada YOK: onlar boolean, null'un anlamı yok.
TEMIZLENEBILIR = frozenset({
    "hedef_fiyat", "acil_fiyat", "kilitli_fiyat",
    "dusus_yuzdesi", "yeniden_kur_gun", "ek_maliyet",
})


def guncelle(db: Session, kullanici: User, izleme_id: int, **alanlar) -> Watch:
    """İzlemeyi kısmi olarak günceller (PATCH semantiği).

    Rota `exclude_unset=True` ile çağırır: bir anahtarın VARLIĞI kullanıcının
    o alana bilerek dokunduğu anlamına gelir. Bu yüzden `None` "dokunulmadı"
    değil, "temizle" demektir — eskiden ikisi ayırt edilemediği için hedef
    fiyat bir kez konduktan sonra API'den ASLA kaldırılamıyordu.

    Değer sınırları, ACİL tutarlılığı, bilinmeyen alanlar ve `set_idler`
    (bkz. `_degerleri_dogrula`, `_acil_tutarliligi`) HİÇBİR alan yazılmadan
    önce denetlenir; ihlalde `IzlemeHatasi` yükselir, oturumdaki nesne de
    eski hâliyle kalır (yarım değişiklik sonraki `commit`le yazılmaz).

    HEDEF TEMİZLENİRKEN ACİL DE TEMİZLENİR: `hedef_fiyat=None` gönderilip
    `acil_fiyat` hiç gönderilmediyse acil eşik de kaldırılır. Hedefsiz bir
    acil asla tetiklenmez; kullanıcının niyeti (bu ürün için fiyat eşiği
    istemiyorum) açık olduğu için reddetmek yerine ikisi birlikte silinir.
    Aynı istekte hedef `null` ve acil bir SAYI gönderilirse bu çelişkidir
    ve reddedilir.

    KİLİT: kilit açılınca (`kilitli=False`) `kilitli_fiyat` silinir —
    kilitsiz izlemede anlamı yok ve kalsaydı yeniden kilitlemede eski fiyat
    "sabitlenmiş" görünürdü. Kilitsizken kilitlenip fiyat verilmediyse o
    anki güncel fiyat alınır; zaten kilitliyken tekrar `kilitli=True`
    göndermek sabit fiyatı değiştirmez.

    KİLİT ZAMANI (`kilit_ts`, E1): kilit kapalıdan açığa geçerken şu an
    yazılır, kilit açılınca silinir; zaten kilitliyken yeniden kilitlemek
    (ödenen fiyat düzeltilse de) DEĞİŞTİRMEZ — alım tarihi ilk "aldım"dır.
    API PATCH'i, `aldim` ve `vazgec` hepsi buradan geçer: kural tek yerde.

    EK MALİYET (F5): ödenen fiyat (`kilitli_fiyat`) TOPLAMDIR — fiyatsız
    kilitlemede güncel fiyat + ek maliyet sabitlenir (aynı istekte gelen ek
    de dahil: kilit kuralı `alanlari_uygula`dan sonra çalışır); ek kilitli
    fiyata bir daha eklenmez, kilitliyken ek değişirse ödenen değişmez. Ek
    değişimi bildirim geçmişini ve susturmayı SIFIRLAMAZ: hedef
    değişimindeki sıfırlama "yeni eşik" niyetidir, ek ise bir düzeltmedir.
    """
    w = izleme_getir(db, kullanici, izleme_id)

    # ── 1. DOĞRULAMA — hiçbir şey yazılmadan ──
    # Eskiden `sustur_bitis` ve `son_bildirim_*` önce yazılıyor, sonra
    # bilinmeyen alan ya da geçersiz `set_idler` hatası geliyordu: istek
    # reddedilse de oturumda yarım değişiklik kalıyor ve çağıranın sonraki
    # `commit`i onu veritabanına yazıyordu. Hata verebilecek her denetim
    # buradadır; 2. adım artık hata vermez.
    _degerleri_dogrula(alanlar)
    # Ödenen fiyat yalnızca kilitli (alınmış) izlemede anlamlı: kilitsizken
    # tek başına yazılırsa sonraki kilitlemede "sabitlenmiş" sanılırdı.
    # Aynı istekte kilitleniyorsa ya da zaten kilitliyse serbest. `null`
    # (temizle) her durumda serbest.
    kilitli_olacak = (alanlar["kilitli"] if alanlar.get("kilitli") is not None
                      else bool(w.kilitli))
    if alanlar.get("kilitli_fiyat") is not None and not kilitli_olacak:
        raise GecersizDeger(
            "Ödenen fiyat yalnızca alınmış (kilitli) izlemeye yazılabilir; "
            "önce \"aldım\" de ya da aynı istekte kilitle")
    if ("hedef_fiyat" in alanlar and alanlar["hedef_fiyat"] is None
            and "acil_fiyat" not in alanlar):
        alanlar["acil_fiyat"] = None
    if "hedef_fiyat" in alanlar or "acil_fiyat" in alanlar:
        # Yalnızca eşiklerden birine dokunan istek denetlenir: tutarsız eski
        # bir kayıt (bu kural gelmeden yazılmış) yüzünden "duraklat" ya da
        # "sustur" gibi ilgisiz bir işlem reddedilmesin.
        _acil_tutarliligi(alanlar.get("hedef_fiyat", w.hedef_fiyat),
                          alanlar.get("acil_fiyat", w.acil_fiyat))

    # `sustur_gun`, `yeniden_kur` ve `set_idler` birer sütun değil, KOMUT:
    # `alanlari_uygula`ya girmeden önce ayrılır.
    sustur_gun = alanlar.pop("sustur_gun", None)
    yeniden_kur = alanlar.pop("yeniden_kur", None)
    # `set_idler`: PATCH semantiği — anahtarın VARLIĞI "üyelikleri şu listeye
    # eşitle" demek; boş liste "hiçbir sette olmasın" demek (silme değil,
    # tanım). Setler burada, değişiklikten ÖNCE çözülür.
    yeni_setler = None
    if "set_idler" in alanlar:
        yeni_setler = [_set_dogrula(db, kullanici, sid)
                       for sid in (alanlar.pop("set_idler") or [])]
    bilinmeyen_alanlari_denetle(alanlar, GUNCELLENEBILIR, IzlemeHatasi)

    # ── 2. UYGULAMA ──
    if sustur_gun is not None:
        w.sustur_bitis = (utc_simdi() + timedelta(days=sustur_gun)
                          if sustur_gun > 0 else None)

    # BACKLOG E4 — "tek tıkla şimdi yeniden kur". `son_bildirim_ts`/
    # `son_bildirim_fiyat` sıfırlanınca worker'ın `_hatirlatma_zamani`si
    # bir sonraki taramada koşulsuz `True` döner (bkz. worker.py: "son_
    # bildirim_ts is None → return True") — yani beklemeden yeniden uyarır.
    if yeniden_kur:
        w.son_bildirim_ts = None
        w.son_bildirim_fiyat = None

    if yeni_setler is not None:
        w.setler = yeni_setler

    eski_hedef = w.hedef_fiyat
    eski_kilitli = bool(w.kilitli)
    alanlari_uygula(w, alanlar, GUNCELLENEBILIR, TEMIZLENEBILIR, IzlemeHatasi)

    if eski_kilitli and not w.kilitli:
        # Kilit açıldı: sabit fiyatın anlamı kalmadı (bkz. docstring).
        w.kilitli_fiyat = None
        w.kilit_ts = None
    elif w.kilitli and w.product and (
            w.kilitli_fiyat is None
            or (not eski_kilitli and alanlar.get("kilitli_fiyat") is None)):
        # Kilitlenirken fiyat verilmediyse O ANKİ güncel fiyatı sabitle —
        # önceki bir kilitten kalmış değeri değil. F5: ödenen toplamdır,
        # ek maliyet dahil (`etkin_fiyat`).
        w.kilitli_fiyat = etkin_fiyat(w)
    if w.kilitli and not eski_kilitli:
        w.kilit_ts = utc_simdi()

    # Hedef GERÇEKTEN değiştiyse bildirim geçmişi sıfırlanır: kullanıcı yeni
    # hedeften alarm bekliyor, eski eşikte gönderilmiş bildirimin dedup kaydı
    # yeni eşiği susturmamalı. Aynı değeri yeniden göndermek sıfırlama sayılmaz.
    if w.hedef_fiyat != eski_hedef:
        w.son_bildirim_ts = None
        w.son_bildirim_fiyat = None
        # Susturma da kalkar — AMA aynı istekte açıkça susturma istendiyse
        # kullanıcının dediği kazanır (eskiden sessizce eziliyordu).
        if sustur_gun is None:
            w.sustur_bitis = None

    db.commit()
    db.refresh(w)
    izlemeleri_isle(db, [w])               # yanıt `IzlemeYaniti` (B1, F3)
    return w


# "Aldım"dan sonra bu kadar gün (sınır dahil) fiyat ödenenin altına inerse
# tek ALIM_SONRASI uyarısı (E1). Worker, CLI ve API buradan okur.
ALIM_SONRASI_GUN = 14


def alim_sonrasi_bitisi(w: Watch, simdi: datetime | None = None) -> datetime | None:
    """Alım sonrası uyarı penceresinin bittiği an; uyarı artık mümkün
    değilse None.

    Dolu yalnızca şunların HEPSİ sağlanınca: kilitli, `kilit_ts` ve
    `kilitli_fiyat` dolu, aktif (duraklatılmış izleme taranmaz), susturulmamış
    (`sustur_bitis` boş ya da geçmişte) ve `simdi` pencerenin içinde (sınır
    dahil: worker'ın `gecen > ALIM_SONRASI_GUN gün` ise yok kuralıyla aynı).
    Worker uyarıyı üretirken, web ve CLI "haber verilir" sözünü verirken bu
    tek kurala bakar; "bu pencerede zaten yazıldı mı" sorusu worker'da kalır.
    """
    if not (w.kilitli and w.kilit_ts is not None and w.kilitli_fiyat is not None
            and w.aktif):
        return None
    simdi = simdi or utc_simdi()
    if w.sustur_bitis is not None and w.sustur_bitis > simdi:
        return None
    bitis = w.kilit_ts + timedelta(days=ALIM_SONRASI_GUN)
    return bitis if simdi <= bitis else None


def aldim(db: Session, kullanici: User, izleme_id: int,
          fiyat: float | None = None) -> Watch:
    """"Bunu aldım" (E1): izlemeyi kilitler, set toplamına ödenen fiyatla
    girer, worker artık fiyat uyarısı üretmez.

    `fiyat` verilirse ödenen fiyat odur — ödenen TOPLAMDIR (ek maliyet
    dahil, F5); verilmezse `guncelle`nin kuralı işler (kilitlenirken o anki
    güncel fiyat + ek maliyet, zaten kilitliyken mevcut ödenen fiyat kalır). Zaten kilitliyken `fiyat` ile çağrı ödenen fiyatı düzeltir,
    alım tarihi (`kilit_ts`) yerinde kalır. Kural `guncelle`de, burada yok.
    """
    w = izleme_getir(db, kullanici, izleme_id)
    if fiyat is None:
        sabit = w.kilitli_fiyat if w.kilitli else None
        guncel = w.product.guncel_fiyat if w.product else None
        if sabit is None and guncel is None:
            raise IzlemeHatasi(
                "Ürünün güncel fiyatı bilinmiyor; ödediğin fiyatı yaz")
        return guncelle(db, kullanici, izleme_id, kilitli=True)
    return guncelle(db, kullanici, izleme_id, kilitli=True, kilitli_fiyat=fiyat)


def vazgec(db: Session, kullanici: User, izleme_id: int) -> Watch:
    """"Aldım"ı geri alır: kilit, ödenen fiyat ve alım tarihi `guncelle`nin
    kilit açma kuralıyla silinir; hedef ve öbür ayarlar korunur. Kilitli
    olmayan izlemede hata yok, değişiklik yok."""
    return guncelle(db, kullanici, izleme_id, kilitli=False)


def kaynak_sagligini_onayla(db: Session, kullanici: User, izleme_id: int,
                            kaynak_id: int | None = None) -> list[Source]:
    """F7 — "ürün değişmiş olabilir" / "okuma yöntemi zayıfladı" işaretini
    kaldırır: şimdiki başlık ve okuma yöntemi yeni referans olur, seriler
    sıfırlanır. regex "düşük güven" notu kalkmaz (yöntemin kendisi zayıf).

    Sahiplik `izleme_getir`'de. `kaynak_id` verilirse yalnızca o kaynak
    (izlemenin ürününe ait değilse "Kaynak bulunamadı"); verilmezse
    işaretli (onaylanabilir) kaynakların hepsi. İdempotent. Küresel `Source`
    satırını değiştirir: aynı linki izleyen başka hesap için de geçerli."""
    w = izleme_getir(db, kullanici, izleme_id)
    kaynaklar = list(w.product.sources) if w.product else []
    if kaynak_id is not None:
        secilen = [k for k in kaynaklar if k.id == kaynak_id]
        if not secilen:
            raise IzlemeHatasi("Kaynak bulunamadı")
    else:
        secilen = [k for k in kaynaklar
                   if urun_svc.kaynak_sagligi(k)["onaylanabilir"]]
    for k in secilen:
        if k.son_baslik:
            k.baslik_referans = k.son_baslik
        k.baslik_farkli_seri = 0
        if k.son_guven in karar.GUVEN_SIRASI:
            k.guven_referans = k.son_guven
        k.guven_dusuk_seri = 0
    db.commit()
    return secilen


def sil(db: Session, kullanici: User, izleme_id: int) -> None:
    w = izleme_getir(db, kullanici, izleme_id)
    urun_id = w.product_id
    db.delete(w)
    db.flush()
    _izleyen_sayaci(db, urun_id, -1)
    db.commit()
    # NOT: izleyeni kalmayan ürün ve geçmişi SİLİNMEZ. Küresel geçmiş ortak
    # varlıktır; birinin vazgeçmesi diğerlerinin (ve ileride eklenecek
    # kullanıcıların) fiyat hafızasını silmemeli. Temizlik ayrı bir bakım
    # işinin konusu (aylardır izleyeni olmayan ürünler arşivlenebilir).


def _set_dogrula(db: Session, kullanici: User, set_id: int) -> WatchSet:
    s = (db.query(WatchSet)
         .filter(WatchSet.id == set_id, WatchSet.user_id == kullanici.id)
         .one_or_none())
    if s is None:
        raise IzlemeHatasi("Set bulunamadı")
    return s
