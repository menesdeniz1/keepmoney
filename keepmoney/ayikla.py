"""HTML'den veri çıkarma — fiyat, puan/yorum, başlık, engel/ölü sayfa tespiti.

GÜVEN ZİNCİRİ: fiyat dört yöntemle aranır ve HANGİSİYLE bulunduğu döner.
Güven seviyesi koruma katmanının (karar.py) girdisidir — düşük güvenli okuma
bildirime dönüşmeden önce ikinci okumayla doğrulanır.

    json-ld  → sitenin kendi yapılandırılmış verisi          EN GÜVENİLİR
    secici   → siteye özel CSS seçici (siteler/*.yaml)
    meta     → og:price / product:price meta etiketi
    regex    → gövdedeki ilk '12.345,67 TL' kalıbı           SON ÇARE

`regex` neden tehlikeli: sayfada ana fiyat yoksa (stok tükendi vb.) sponsorlu
ürün karuselinin fiyatını ana fiyat sanır. Bu yüzden site config'i `metin_alani`
ile regex'in bakacağı DOM alanını daraltabilir; alan sayfada yoksa regex adımı
tamamen ATLANIR — yanlış fiyat okumaktansa "fiyat yok" demek doğrudur.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

from .fiyat import parse_tl

# Bot koruması / captcha sayfası işaretleri (başlık + gövde başında aranır)
ENGEL_IZLERI = [
    "robot check", "captcha", "erişim engellendi", "access denied",
    "olağandışı trafik", "unusual traffic", "attention required",
    "checking your browser", "doğrulama gerekiyor", "just a moment",
    "güvenlik doğrulaması",
]

# YAPISAL engel imzaları — görünür metinde değil, HAM HTML'de aranır.
#
# Neden ayrı liste: Amazon'un captcha sayfasında görünen tek metin
# "Amazon.com.tr" başlığı ve birkaç satır yönergedir; dili hesabın bölgesine
# göre değişir ve ENGEL_IZLERI'ndeki hiçbir kelimeyi içermez. Sonuç, ilk
# gerçek link denemesinde görüldü: sistem engellendiğini anlamayıp "fiyat
# okunamadı" dedi. Bu YANLIŞ TEŞHİSTİR ve yanlış çözüme götürür — seçici
# yazmaya çalışırsın, oysa yapılması gereken geri çekilmektir. Ayrıca engel
# sayılmadığı için ne throttle cezası ne KAYNAK_BOZUK uyarısı devreye girer.
#
# Form hedefi ve sağlayıcı alan adları dile bağlı değildir; bu yüzden
# metinden çok daha güvenilir imzalardır.
ENGEL_YAPISAL = [
    "validatecaptcha",             # Amazon — yol öneki siteye göre değişiyor
    "captcha-delivery.com",        # DataDome (Trendyol vb.)
]

# Duvarı bir İFRAME ile taşıyan sağlayıcılar: `src` bu adı taşıyan iframe +
# sayfada ürün içeriği yok (görünür metin `_IFRAME_DUVAR_METIN_SINIRI`
# karakterden kısa) ise GÜÇLÜ engel (bkz. `_iframe_duvari_mi`).
#
# Hepsiburada (Akamai). ÖLÇÜLDÜ: `hata_html/`'deki 10 HB sayfasının 10'u
# 1,8 KB'lık bu kabuktu — başlık "Hepsiburada | Güvenlik", gövdede tek
# bir `static.hepsiburada.net/security/HBBlockandCaptcha.html` iframe'i,
# görünür metin yalnız başlık. Hiçbir imzaya uymuyor, "fiyat-yok"
# sayılıyordu: ne host cezası ne "bot duvarı" teşhisi devreye giriyordu.
#
# Neden ham alt dize değil: sağlam bir ürün sayfası bu adı bir betikte
# anarsa fiyatı okunabilse de "engelli" olurdu. Neden zayıf imza değil:
# zayıf iz `cekici._engel_goruldu`'da sayılmaz, duvara karşı Playwright'a
# tırmanılırdı (M2/S1: duvarda dur).
ENGEL_IFRAME = [
    "hbblockandcaptcha",
]
_IFRAME_DUVAR_METIN_SINIRI = 500

# Cloudflare meydan okuma imzası. AYRI tutulur çünkü Cloudflare'in "JS
# algılama" betiği (`/cdn-cgi/challenge-platform/scripts/jsd/main.js`,
# `.../h/b/scripts/jsd/...`) Cloudflare arkasındaki HER sitenin NORMAL ürün
# sayfasında da bulunur; meydan okuma sayfası değildir. Yolun tamamı imza
# sayılınca fiyatı JSON-LD'de duran sağlam sayfalar "engelli" oluyordu.
# Betik yolları çıkarıldıktan sonra kalan `challenge-platform` izi
# (`.../h/b/orchestrate/...` vb.) gerçek meydan okumadır.
_CF_MEYDAN_OKUMA = "/cdn-cgi/challenge-platform"
_CF_JSD_BETIGI = re.compile(
    r"/cdn-cgi/challenge-platform/[^\"'\s<>]*scripts/jsd/[^\"'\s<>]*")

# ZAYIF yapısal imzalar — TEK BAŞINA engel sayılmaz. Gömülü reCAPTCHA normal
# ürün sayfalarında da bulunur (bülten/yorum formu); imzayı mutlak saymak,
# fiyatı JSON-LD'de duran sağlam bir sayfayı "engelli" yapıp fiyatını hiç
# okutmuyordu. Bu imza ancak sayfadan fiyat ÇIKARILAMIYORSA engel sayılır.
ENGEL_YAPISAL_ZAYIF = [
    "g-recaptcha",                 # Google reCAPTCHA gömülü
]

# Kaldırılmış ürün sayfası işaretleri (HTTP 404/410'a ek olarak)
# Bazı siteler kaldırılmış ürüne HTTP 200 ile 404 SAYFASI döndürüyor
# ("soft 404"). O durumda tek işaret başlıktır. Gerçek bir denemede
# vatanbilgisayar.com "404 - File or directory not found" başlıklı 1 KB'lık
# bir sayfa döndürdü; İngilizce kalıbımız ("page not found") bunu
# kapsamıyordu ve sayfa "fiyat okunamadı" diye raporlandı — yani düzeltilecek
# bir ayıklayıcı hatası sanıldı, oysa link ölüydü.
OLU_IZLERI = [
    "sayfa bulunamadı", "aradığınız sayfa", "ürün bulunamadı",
    "page not found", "not found", "satışta değil", "yayından kaldırıl",
]

# Stok tükenmiş ürün işaretleri.
#
# NEDEN AYRI BİR DURUM: fiyatın okunamaması iki apayrı şey olabilir —
# ayıklayıcı bozulmuş olabilir ya da ürünün o an fiyatı yoktur. İkisi farklı
# tepki gerektirir: birincisi düzeltilecek bir arıza, ikincisi kullanıcıya
# söylenecek bir olgu ("ürün tükendi"). Gerçek bir denemede 13 linkin 2'si
# stoktan düşmüştü ve sistem ikisini de "fiyat okunamadı" diye raporluyordu;
# tanı aracı da "seçici güncellenmeli" diyerek yanlış yöne gönderiyordu.
STOK_YOK_IZLERI = [
    "şu anda mevcut değil", "stokta yok", "stokta bulunmuyor", "tükendi",
    "geçici olarak temin edilemiyor", "currently unavailable", "out of stock",
]

# Yapılandırılmış stok beyanı (schema.org). Serbest metinden GÜÇLÜ sinyal.
STOK_YOK_SCHEMA = ("outofstock", "soldout", "discontinued")

GENEL_SECICILER = [
    ".product-price", "#product-price", ".price-value", "span.price",
    ".current-price", "[data-price-amount]", "span[itemprop=price]",
]

META_SECICILER = [
    ('meta[property="product:price:amount"]', "content"),
    ('meta[property="og:price:amount"]', "content"),
    ('meta[itemprop="price"]', "content"),
]

TL_KALIBI = re.compile(r"(\d{1,3}(?:\.\d{3})+(?:,\d{2})?|\d+,\d{2})\s*(?:TL|₺)")

# JSON-LD içinde gezilecek iç içe anahtarlar. 'object' bilerek var: bazı
# siteler (mediamarkt vb.) Product'ı BuyAction.object içine gömüyor.
_LD_DALLAR = ("@graph", "mainEntity", "itemListElement", "item", "offers", "object")


@dataclass(frozen=True)
class Cikarim:
    """Bir sayfadan çıkarılan her şey."""
    fiyat: float | None = None
    guven: str = "yok"
    baslik: str | None = None
    puan: float | None = None
    yorum_sayisi: int | None = None
    engelli: bool = False
    olu: bool = False
    # Sayfa sağlam AMA ürün tükenmiş: ya fiyat yok ve stok sinyali var, ya da
    # fiyat var ama ana ürünün JSON-LD beyanı açıkça "stokta yok" (bkz.
    # `cikar`). Ayıklayıcı arızasından ayrılması şart — biri düzeltilecek
    # hata, diğeri söylenecek olgu.
    stok_yok: bool = False
    # Sayfa sağlam, ürün satışta görünüyor AMA öne çıkan bir teklifi (Amazon
    # buybox) yok: ürünün kendi fiyatı sayfada HİÇ yok. Yalnızca fiyat
    # okunamadıysa ve kural dosyasının `teklifsiz_secici` kanıtı sayfadaysa
    # True (bkz. `cikar`, MIMARI K83). Fiyat okunan sayfada asla True olmaz.
    teklif_yok: bool = False
    # Toplayıcı sayfalarında pazar derinliği (bkz. pazar_ayikla).
    satici_adi: str | None = None
    satici_sayisi: int | None = None
    ikinci_fiyat: float | None = None


def _corba(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return BeautifulSoup(html, "html.parser")


def _ld_dugumler(dugum, liste_atla: bool = False):
    """JSON-LD ağacında gezinir: listeler, @graph, iç içe yapılar.

    `liste_atla`: ItemList düğümlerine ve `itemListElement` dalına girilmez.
    Fiyat/stok için gerekli — "önerilen ürünler" listesindeki ürünler ana
    ürün değildir (bkz. `_ld_ana_urun`).
    """
    if isinstance(dugum, list):
        for x in dugum:
            yield from _ld_dugumler(x, liste_atla)
    elif isinstance(dugum, dict):
        if liste_atla and _ld_tip_mi(dugum, ("ItemList",)):
            return
        yield dugum
        for anahtar in _LD_DALLAR:
            if liste_atla and anahtar == "itemListElement":
                continue
            if anahtar in dugum:
                yield from _ld_dugumler(dugum[anahtar], liste_atla)


def _ld_tip_mi(obj: dict, adlar: tuple[str, ...]) -> bool:
    """`@type` (dize ya da liste; 'schema:Product', 'https://schema.org/Product'
    biçimleri dahil) verilen adlardan birini taşıyor mu?"""
    tip = obj.get("@type")
    tipler = tip if isinstance(tip, list) else [tip]
    for t in tipler:
        ad = str(t or "").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
        if ad in adlar:
            return True
    return False


def _ld_urun_fiyati(urun: dict) -> float | None:
    """Product düğümünün kendi fiyatı, yoksa `offers` alt ağacındaki ilk fiyat."""
    v = _ld_fiyat(urun)
    if v:
        return v
    for teklif in _ld_dugumler(urun.get("offers"), liste_atla=True):
        v = _ld_fiyat(teklif)
        if v:
            return v
    return None


def _ld_ana_urun(bloklar: list) -> tuple[dict | None, float | None]:
    """Sayfanın ANA ürünü: ItemList dışındaki ilk Product/ProductGroup düğümü.

    Belge sırasındaki ilk fiyatlı düğümü almak yanlıştı: "önerilen ürünler"
    ItemList'i ana Product'tan önce gelirse listedeki 99 TL'lik kablo,
    45.999 TL'lik ekran kartının fiyatı diye EN YÜKSEK güvenle okunuyordu.

    Fiyatı olan ilk ürün tercih edilir; hiçbirinde fiyat yoksa fiyatsız ilk
    ürün döner (stok beyanı için). Dönüş: (düğüm, fiyat).
    """
    fiyatsiz = None
    for blok in bloklar:
        for obj in _ld_dugumler(blok, liste_atla=True):
            if not _ld_tip_mi(obj, ("Product", "ProductGroup")):
                continue
            v = _ld_urun_fiyati(obj)
            if v:
                return obj, v
            if fiyatsiz is None:
                fiyatsiz = obj
    return fiyatsiz, None


def _ld_ana_urun_tukendi(bloklar: list) -> bool:
    """Ana ürünün JSON-LD stok beyanı AÇIKÇA "yok" mu?

    Yalnızca ana ürünün (ItemList dışı) kendisine ve teklif ağacına bakılır;
    beyan edilen HER stok durumu tükenmiş olmalı. Varyantlı üründe tek bir
    varyant tükenmişken ürünü "stokta yok" saymak, satılan ürünün fiyatını
    kaydetmemize engel olurdu.

    Fiyat taşıyıp stok beyanı OLMAYAN bir teklif de "tükendi" sayılmaz:
    beyansız teklif satılıyor olabilir; susmayı "yok" diye okumak, satılan
    ürünün fiyatını atmak olurdu.
    """
    urun, _ = _ld_ana_urun(bloklar)
    if urun is None:
        return False
    durumlar = []
    for obj in [urun, *_ld_dugumler(urun.get("offers"), liste_atla=True)]:
        durum = str(obj.get("availability") or "").lower()
        if durum:
            durumlar.append(durum)
        elif obj is not urun and _ld_fiyat(obj):
            return False
    return bool(durumlar) and all(
        any(iz in d for iz in STOK_YOK_SCHEMA) for d in durumlar)


def _secici_parcala(secici: str) -> list[str]:
    """Virgüllü seçici listesini EN ÜST DÜZEY virgüllerden böler.

    Parantez/köşeli parantez ve tırnak içindeki virgüller bölünmez:
    `:is(a, b)`, `[data-x="a,b"]`.
    """
    parcalar: list[str] = []
    derinlik = 0
    tirnak = ""
    bas = 0
    for i, ch in enumerate(secici):
        if tirnak:
            if ch == tirnak and secici[i - 1] != "\\":
                tirnak = ""
        elif ch in "\"'":
            tirnak = ch
        elif ch in "([":
            derinlik += 1
        elif ch in ")]":
            derinlik = max(0, derinlik - 1)
        elif ch == "," and derinlik == 0:
            parcalar.append(secici[bas:i].strip())
            bas = i + 1
    parcalar.append(secici[bas:].strip())
    return [p for p in parcalar if p]


def _sirali_sec(kok, secici: str):
    """Seçici listesinin parçalarını SIRAYLA dener; her parça için eşleşen
    elemanları üretir. Geçersiz parça atlanır, zinciri kesmez.

    Neden: `select("a, b")` BELGE sırasıyla döner; kural dosyalarındaki
    "sıra önemli: en dar kapsayıcı önce" varsayımı ancak böyle tutar.
    """
    for parca in _secici_parcala(secici):
        try:
            bulunan = kok.select(parca)
        except Exception:
            continue
        yield from bulunan


def _sirali_ilk(kok, secici: str):
    """Seçici listesinde, parça sırasına göre eşleşen ilk eleman."""
    return next(_sirali_sec(kok, secici), None)


def _ld_bloklari(corba: BeautifulSoup) -> list:
    out = []
    for script in corba.find_all("script", type="application/ld+json"):
        ham = script.string or script.get_text() or ""
        if not ham.strip():
            continue
        try:
            # strict=False: dize içindeki HAM satır sonu/sekme (çoğu sitede
            # `description` alanı) katı modda hata verip bloğu sessizce
            # düşürüyordu — fiyat da onunla gidiyordu.
            out.append(json.loads(ham, strict=False))
        except RecursionError:
            # Aşırı derin iç içe blok (`[[[[…`): ayrıştırıcı özyineleme
            # sınırına çarpar. Bozuk blok gibi DÜŞER; okumayı çökertmez.
            continue
        except (json.JSONDecodeError, ValueError):
            out.extend(_ld_ardisik_degerler(ham))
    return out


_LD_COZUCU = json.JSONDecoder(strict=False)


def _ld_ardisik_degerler(ham: str) -> list:
    """Bütünü JSON olmayan bloktaki ARDIŞIK geçerli değerler; ilk bozuk
    yerde durur.

    ÖLÇÜLDÜ (sinerji.gen.tr, 3/3 gerçek sayfa): Product nesnesinden sonra
    bir `;` kalıyor (`{...};`). `json.loads` "Extra data" deyip bloğu
    tamamen düşürüyordu; tükenmiş üründe JSON-LD'nin `OutOfStock` beyanı
    da onunla gidiyor, sayfadaki 1,00 TL yer tutucu meta fiyatı ürün
    fiyatı diye okunuyordu. Baştaki nesne geçerliyse sitenin söylediği
    odur; araya giren `;` ve boşluk atlanır, ötesi tahmin edilmez.
    """
    out = []
    i, n = 0, len(ham)
    while True:
        while i < n and (ham[i].isspace() or ham[i] == ";"):
            i += 1
        if i >= n:
            return out
        try:
            deger, i = _LD_COZUCU.raw_decode(ham, i)
        except (json.JSONDecodeError, ValueError, RecursionError):
            return out
        out.append(deger)


def _ld_fiyat(obj: dict) -> float | None:
    """Tek bir JSON-LD düğümünden fiyat. TRY dışı para birimini REDDEDER —
    bazı siteler USD fiyat da gömüyor ve 1.299 USD, 1.299 TL sanılıyordu."""
    for anahtar in ("price", "lowPrice"):
        ham = obj.get(anahtar)
        if ham is None:
            continue
        birim = str(obj.get("priceCurrency") or "").upper()
        if birim and birim not in ("TRY", "TL"):
            continue
        v = parse_tl(ham)
        if v:
            return v
    return None


def fiyat_ayikla(html: str, site_cfg: dict | None = None) -> tuple[float | None, str]:
    """Güven zinciri. Dönüş: (fiyat, guven)."""
    if not html:
        return None, "yok"
    site_cfg = site_cfg or {}
    corba = _corba(html)

    # 1) JSON-LD — sitenin kendi yapılandırılmış verisi.
    # ÖNCE ana ürün (ItemList dışındaki Product/ProductGroup) — bkz.
    # `_ld_ana_urun`. Bulunamazsa kapı bilerek geniş: fiyat çoğu zaman
    # Product'ın KENDİSİNDE değil, onun `offers` alt düğümündedir ve o
    # düğümün @type'ı çoğu sitede boştur. Yanlış düğüm yakalama riskini para
    # birimi kontrolü (_ld_fiyat) kapatır; ItemList altındaki ürünler (öneri
    # listeleri) fiyat için hiç kullanılmaz.
    bloklar = _ld_bloklari(corba)
    _urun, v = _ld_ana_urun(bloklar)
    if v:
        return v, "json-ld"
    for blok in bloklar:
        for obj in _ld_dugumler(blok, liste_atla=True):
            tip = str(obj.get("@type") or "")
            fiyatli = "price" in obj or "lowPrice" in obj
            if "Product" in tip or "Offer" in tip or "offers" in obj or fiyatli:
                v = _ld_fiyat(obj)
                if v:
                    return v, "json-ld"

    # 2) Siteye özel + genel CSS seçiciler. Virgüllü listede parçalar SIRAYLA
    # denenir (bkz. `_sirali_sec`); her parçada en fazla 5 eleman.
    #
    # `metin_alani` tanımlıysa GENEL seçiciler yalnızca o alanın içinde arar:
    # belge genelinde aramak öneri karuselindeki fiyatı ana fiyat sanıp
    # 'secici' güveniyle döndürüyordu (regex adımı alan dışına çıkmıyordu,
    # seçici çıkıyordu). Alan sayfada YOKSA genel seçiciler eskisi gibi tüm
    # belgede aranır (davranış korunur); regex adımı yine atlanır. Siteye özel
    # `fiyat_secici` kural yazarının bilinçli seçimidir, daraltılmaz.
    kapsam_secici = site_cfg.get("metin_alani")
    kapsam = _sirali_ilk(corba, kapsam_secici) if kapsam_secici else None
    genel_kok = kapsam if kapsam is not None else corba

    seciciler = [(corba, s) for s in
                 (_secici_parcala(site_cfg["fiyat_secici"])
                  if site_cfg.get("fiyat_secici") else [])]
    seciciler += [(genel_kok, s) for s in GENEL_SECICILER]
    for kok, secici in seciciler:
        try:
            for el in kok.select(secici)[:5]:
                v = parse_tl(el.get_text(strip=True)) or parse_tl(el.get("content"))
                if v:
                    return v, "secici"
        except Exception:
            continue

    # 2b) Kural dosyasının tanımladığı gömülü sayfa verisi (bkz.
    # `_gomulu_fiyat`). Yalnızca `gomulu_fiyat` anahtarı olan sitede çalışır.
    if site_cfg.get("gomulu_fiyat"):
        v = _gomulu_fiyat(corba, site_cfg["gomulu_fiyat"])
        if v:
            return v, "meta"

    # 3) Meta etiketleri
    for secici, nitelik in META_SECICILER:
        try:
            el = corba.select_one(secici)
            if el:
                v = parse_tl(el.get(nitelik))
                if v:
                    return v, "meta"
        except Exception:
            continue

    # 4) Son çare: gövde regex'i — DÜŞÜK GÜVEN.
    # Kapsam elementi tanımlıysa ve sayfada YOKSA bu adım atlanır (bkz. modül
    # docstring'i): fiyatsız sayfada yanlış fiyat okumaktansa "yok" demek doğru.
    if kapsam_secici:
        if kapsam is None:
            return None, "yok"
    else:
        kapsam = corba.body or corba

    eslesme = TL_KALIBI.search(kapsam.get_text(" ", strip=True))
    if eslesme:
        v = parse_tl(eslesme.group(1))
        if v:
            return v, "regex"

    return None, "yok"


def puan_ayikla(html: str) -> tuple[float | None, int | None]:
    """Mağaza puanı ve yorum sayısı (JSON-LD aggregateRating).

    Keepa'nın grafiğin yanında gösterdiği "bu ürün beğeniliyor mu" boyutu.
    Fiyat tek başına yeterli değil: 40.000 TL'lik dip fiyat, 2.1 puanlı bir
    üründe fırsat değildir.
    """
    if not html:
        return None, None
    bloklar = _ld_bloklari(_corba(html))

    # ÖNCE ana ürünün puanı (bkz. `_ld_ana_urun`); orada geçerli puan yoksa
    # ItemList DIŞINDAKİ öbür düğümlere dönülür (fiyat bir Product bloğunda,
    # `aggregateRating` aynı ürünün ayrı ikinci bloğunda olabiliyor). ItemList
    # içindeki "önerilen ürün" puanı HİÇ okunmaz: bir kablonun 2.1 puanı
    # ana ürünün puanı diye okunuyordu.
    urun, _ = _ld_ana_urun(bloklar)

    def adaylar():
        if urun is not None:
            yield from _ld_dugumler(urun, liste_atla=True)
        for blok in bloklar:
            yield from _ld_dugumler(blok, liste_atla=True)

    for obj in adaylar():
        agg = obj.get("aggregateRating")
        if not isinstance(agg, dict):
            continue
        puan = _sonlu_sayi(agg.get("ratingValue"))
        # 5'lik sisteme normalize et. `bestRating` varsa ölçek odur
        # (10'luk ölçekte 8.6 eskiden 0.43 oluyordu); yoksa bazı siteler
        # 100 üzerinden verir.
        en_iyi = _sonlu_sayi(agg.get("bestRating"))
        if puan is not None and en_iyi and en_iyi > 0:
            puan = puan * 5 / en_iyi
            if not 0 <= puan <= 5:
                puan = None
        elif puan is not None and puan > 5:
            puan = puan / 20 if puan <= 100 else None

        if puan is not None:
            ham = agg.get("reviewCount") or agg.get("ratingCount")
            return puan, _yorum_sayisi(ham)
    return None, None


def _sonlu_sayi(ham) -> float | None:
    """'4,7' / 4.7 → float. NaN, sonsuz ve sayı olmayan → None
    (`float('nan')` başarıyla ayrışır ve sonraki karşılaştırmalardan
    SIZARDI)."""
    try:
        v = float(str(ham).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


_BINLIK_NOKTA = re.compile(r"\d{1,3}(?:\.\d{3})+")
_BINLIK_VIRGUL = re.compile(r"\d{1,3}(?:,\d{3})+")


def _yorum_sayisi(ham) -> int | None:
    """Yorum sayısı: '1284', 1284.0, '1234.0' → 1234; '1.284' / '1,284'
    (binlik gruplu) → 1284. NaN, sonsuz ve negatif → None.

    Eskiden noktalar/virgüller silinip birleştiriliyordu: '1234.0' → 12340."""
    if isinstance(ham, bool) or ham is None:
        return None
    metin = str(ham).strip()
    if _BINLIK_NOKTA.fullmatch(metin) or _BINLIK_VIRGUL.fullmatch(metin):
        return int(re.sub(r"[.,]", "", metin))
    try:
        v = float(metin)
    except ValueError:
        return None
    if not math.isfinite(v) or v < 0:
        return None
    return int(v)


# Yalnızca ekran okuyucular için konan, GÖRÜNMEZ başlıkların sınıf izleri.
# Bunlar asla ürün adı değildir. Gerçek bir Amazon sayfasında ürün adı
# "Ürün özeti, temel ürün bilgilerini sunar" diye okunmuştu: sayfanın ilk
# `<h1>`i bir erişilebilirlik başlığıydı ve doğru `<title>`ı gölgeliyordu.
#
# Bu SESSİZ bir hatadır — fiyat doğru olsa bile kullanıcı listesinde
# tanımadığı bir ad görür ve neyi izlediğini anlamaz.
GORUNMEZ_IZLERI = (
    "a11y", "sr-only", "screen-reader", "screenreader",
    "visually-hidden", "visuallyhidden", "offscreen", "aok-hidden",
)


def _gorunmez_mi(el) -> bool:
    siniflar = " ".join(el.get("class") or []).lower()
    return any(iz in siniflar for iz in GORUNMEZ_IZLERI)


def baslik_ayikla(html: str, site_cfg: dict | None = None) -> str | None:
    """Ürün adı: site seçicisi → og:title → görünür h1 → <title>.

    Site seçicisi en başta: bazı sayfalarda ürün adı ne og:title'da ne de
    ilk `<h1>`de duruyor (Amazon: `#productTitle`). Kural dosyası bunu
    biliyorsa tahmine gerek yok.
    """
    if not html:
        return None
    corba = _corba(html)

    secici = (site_cfg or {}).get("baslik_secici")
    if secici:
        # Virgüllü listede parçalar sırayla; her parçanın ilk eşleşmesi.
        # Geçersiz parça atlanır — zinciri kesmesin.
        for parca in _secici_parcala(secici):
            el = _guvenli_sec(corba, parca)
            if el is not None and el.get_text(strip=True):
                return _baslik_temizle(el.get_text(" ", strip=True))

    og = corba.select_one('meta[property="og:title"]')
    if og and og.get("content"):
        return _baslik_temizle(og["content"])

    for h1 in corba.find_all("h1", limit=5):
        if _gorunmez_mi(h1):
            continue
        metin = h1.get_text(" ", strip=True)
        if metin:
            return _baslik_temizle(metin)

    if corba.title and corba.title.get_text(strip=True):
        return _baslik_temizle(corba.title.get_text(strip=True))
    return None


def _baslik_temizle(t: str) -> str:
    """'Ürün Adı | Mağaza' → 'Ürün Adı'. Ayraç ürün adının İÇİNDE de geçebilir
    (örn. 'RTX 4070 - 12GB'), bu yüzden sadece ayraçtan ÖNCEKİ kısım anlamlı
    uzunluktaysa kırpılır."""
    # " : " Amazon'un biçimi — gerçek bir sayfada başlık şöyleydi:
    # "HyperX Cloud III S … Kulaklığı : Amazon.com.tr: Bilgisayar"
    for ayrac in (" | ", "|", " : ", " – ", " — ", " - "):
        if ayrac in t:
            bas = t.split(ayrac)[0].strip()
            if len(bas) >= 15:
                t = bas
                break
    return " ".join(t.split()).strip()[:120]


def engel_mi(html: str, *, site_cfg: dict | None = None) -> bool:
    """Bot koruması / captcha sayfası mı?

    `site_cfg` verilirse zayıf imza kontrolündeki fiyat denemesi o kuralla
    yapılır: fiyatı yalnızca `fiyat_secici` ile okunan (JSON-LD'si olmayan)
    bir sayfada gömülü reCAPTCHA varsa, kural olmadan fiyat bulunamaz ve
    sağlam sayfa yine "engelli" sayılırdı.
    """
    if not html:
        return False
    if guclu_engel_mi(html):
        return True
    # Zayıf imza (gömülü reCAPTCHA) ancak fiyat ÇIKARILAMIYORSA engeldir.
    # Regex basamağı sayılmaz: gövdede rastgele bir "… TL" geçmesi sayfanın
    # ürün sayfası olduğunu kanıtlamaz.
    if zayif_engel_izi_var_mi(html):
        fiyat, guven = fiyat_ayikla(html, site_cfg)
        return fiyat is None or guven == "regex"
    return False


def guclu_engel_mi(html: str) -> bool:
    """Tek başına engel sayılan imzalar: güçlü yapısal imzalar ve
    başlık/gövde metnindeki engel izleri. Zayıf imzalar HARİÇ."""
    if not html:
        return False
    # Yapısal imza ÖNCE: ucuz (ayrıştırma yok) ve dile bağlı değil.
    ham = html.lower()
    if any(iz in ham for iz in ENGEL_YAPISAL):
        return True
    if _CF_MEYDAN_OKUMA in _CF_JSD_BETIGI.sub("", ham):
        return True
    corba = _corba(html)
    if _iframe_duvari_mi(corba):
        return True
    baslik = (corba.title.get_text(strip=True).lower() if corba.title else "")
    if any(iz in baslik for iz in ENGEL_IZLERI):
        return True
    govde = corba.get_text(" ", strip=True)[:3000].lower()
    return any(iz in govde for iz in ENGEL_IZLERI)


def _iframe_duvari_mi(corba: BeautifulSoup) -> bool:
    """`ENGEL_IFRAME` adını `src`'sinde taşıyan bir iframe VAR ve sayfanın
    görünür metni (betik/stil hariç) kısa: duvarın kendisi, ürün sayfası
    değil. Adı yalnızca bir betikte anan sayfa eşleşmez."""
    iframe_var = any(
        any(iz in str(f.get("src") or "").lower() for iz in ENGEL_IFRAME)
        for f in corba.find_all("iframe"))
    if not iframe_var:
        return False
    kok = corba.body or corba
    metin = " ".join(
        s.strip() for s in kok.find_all(string=True)
        if s.parent is not None and s.parent.name not in ("script", "style")
        and s.strip())
    return len(metin) < _IFRAME_DUVAR_METIN_SINIRI


def zayif_engel_izi_var_mi(html: str) -> bool:
    """Tek başına engel SAYILMAYAN imza (gömülü reCAPTCHA) var mı?
    Ne anlama geldiğine çağıran karar verir (bkz. `engel_mi`, toplayıcı)."""
    ham = (html or "").lower()
    return any(iz in ham for iz in ENGEL_YAPISAL_ZAYIF)


def olu_mu(html: str, http_kodu: int | None = None) -> bool:
    """Sayfa kaldırılmış mı? HTTP kodu veya başlıktaki işaretlerden."""
    if http_kodu in (404, 410):
        return True
    if not html:
        return False
    corba = _corba(html)
    baslik = (corba.title.get_text(strip=True).lower() if corba.title else "")
    return any(iz in baslik for iz in OLU_IZLERI)


def pazar_ayikla(html: str,
                 site_cfg: dict | None = None) -> tuple[str | None, int | None,
                                                        float | None]:
    """Toplayıcı sayfasında pazar derinliği: (satıcı adı, satıcı sayısı, 2. fiyat).

    NEDEN GEREKLİ — geçmişi olmayan ürünün tek savunması budur. Koruma
    katmanının bütün ölçütleri (`asiri_supheli`, ani düşüş/yükseliş) SON İYİ
    FİYATA bakıyor; yeni eklenen bir üründe öyle bir fiyat yok. O ilk okumada
    absürt bir değer gelirse hiçbir şey yakalamaz ve o değer geçmişin
    başlangıcı olur — sonraki tüm "dip" hesapları ondan kirlenir.

    Toplayıcı sayfası bu boşluğu dolduruyor: aynı ürünü satan ONLARCA satıcı
    tek sayfada listeli. "En ucuz 4.000 TL ama ikinci en ucuz 52.000 TL"
    tablosu, geçmiş olmadan da o 4.000'in gerçek olmadığını söyler.

    Gerçek vaka (öncül proje): bir karşılaştırma sitesinin KENDİ json-ld'sinde
    tek bir pazaryeri satıcısı ürünü gerçek değerinin katlarıyla listelemişti
    ve site bunu "en ucuz" diye gösteriyordu.

    Kural dosyası bu seçicileri tanımlamazsa sessizce atlanır — toplayıcı
    olmayan sitelerde "pazar" diye bir kavram yok.
    """
    site_cfg = site_cfg or {}
    if not html or not site_cfg.get("toplayici"):
        return None, None, None

    corba = _corba(html)
    ad = None
    if site_cfg.get("satici_secici"):
        el = _guvenli_sec(corba, site_cfg["satici_secici"])
        if el is not None:
            # Satıcı adı çoğu zaman logo görselinde: metin yoksa nitelikler.
            ad = (el.get_text(" ", strip=True)
                  or el.get("alt") or el.get("title") or "").strip()[:60] or None

    satici_sayisi = ikinci = None
    if site_cfg.get("saticilar_secici"):
        try:
            satirlar = corba.select(site_cfg["saticilar_secici"])
        except Exception:
            satirlar = []
        if satirlar:
            satici_sayisi = len(satirlar)
            if len(satirlar) >= 2:
                fiyat_secici = site_cfg.get("saticilar_fiyat_secici")
                ikinci = _satir_fiyati(satirlar[1], fiyat_secici)
    return ad, satici_sayisi, ikinci


def _guvenli_sec(corba, secici: str):
    """Seçici listesinde parça sırasına göre ilk eşleşme; geçersizse None."""
    return _sirali_ilk(corba, secici)


def _satir_fiyati(satir, fiyat_secici: str | None) -> float | None:
    """Satıcı listesindeki bir satırdan fiyat. Seçici yoksa satır metninden."""
    if fiyat_secici:
        el = _guvenli_sec(satir, fiyat_secici)
        if el is not None:
            return parse_tl(el.get_text(" ", strip=True))
    eslesme = TL_KALIBI.search(satir.get_text(" ", strip=True))
    return parse_tl(eslesme.group(1)) if eslesme else None


def stok_yok_mu(html: str, site_cfg: dict | None = None) -> bool:
    """Ürün tükenmiş mi?

    YALNIZCA fiyat bulunamadığında sorulur — bulunan fiyat her zaman kazanır.
    Bu sıralama kasıtlı: yanlış bir "stokta yok" tespiti, satılan bir ürünün
    fiyatını kaydetmemize engel olurdu.

    SERBEST METİN ARAMASI KAPSAMLA SINIRLI. 1,5 MB'lık bir Amazon sayfasında
    "stokta yok" ifadesi sponsorlu bir kutuda ya da yorumlarda geçebilir;
    tüm belgede aramak, kırık bir ayıklayıcıyı "ürün tükenmiş" diye
    maskelerdi — düzeltilmesi gereken arızayı gizlemek en kötü sonuçtur.
    Bu yüzden yapılandırılmış beyan (schema.org) güçlü sinyal sayılır,
    serbest metin ise yalnızca `metin_alani` içinde aranır.
    """
    if not html:
        return False
    site_cfg = site_cfg or {}
    corba = _corba(html)

    # 1) JSON-LD availability — sitenin kendi beyanı. YALNIZCA ana ürünün
    # (ItemList dışı) kendisine ve teklif ağacına bakılır: "önerilen ürünler"
    # listesindeki tükenmiş bir ürün, ana ürünü tükenmiş göstermemeli. JSON-LD'de
    # hiç Product yoksa (tipsiz düğüm) ItemList dışı tüm düğümlere bakılır.
    bloklar = _ld_bloklari(corba)
    urun, _ = _ld_ana_urun(bloklar)
    if urun is not None:
        adaylar = _ld_dugumler(urun, liste_atla=True)
    else:
        adaylar = (obj for blok in bloklar
                   for obj in _ld_dugumler(blok, liste_atla=True))
    for obj in adaylar:
        durum = str(obj.get("availability") or "").lower()
        if durum and any(iz in durum for iz in STOK_YOK_SCHEMA):
            return True

    # 1b) Kural dosyasının tanımladığı DOM'daki tükenme kanıtı (bkz.
    # `_tukendi_gorunuyor`).
    if _tukendi_gorunuyor(corba, site_cfg):
        return True

    # 1c) Gömülü ana ürün nesnesinin kendi beyanı — yalnızca nesne ana ürün
    # kanıtını (yol eşleşmesi) geçtiyse (bkz. `_gomulu_urun`).
    if _gomulu_tukendi_gorunuyor(corba, site_cfg):
        return True

    # 2) Mikroveri beyanı: <link itemprop="availability" href=".../OutOfStock">
    for el in corba.select("[itemprop=availability]"):
        deger = f"{el.get('href') or ''} {el.get('content') or ''}".lower()
        if any(iz in deger for iz in STOK_YOK_SCHEMA):
            return True

    # 3) Serbest metin — SADECE ürün kolonunda.
    kapsam_secici = site_cfg.get("metin_alani")
    if not kapsam_secici:
        return False
    kapsam = _sirali_ilk(corba, kapsam_secici)
    if kapsam is None:
        return False
    metin = kapsam.get_text(" ", strip=True).lower()
    return any(iz in metin for iz in STOK_YOK_IZLERI)


def _satista_gorunuyor(corba: BeautifulSoup, site_cfg: dict | None) -> bool:
    """Site kuralındaki `satista_secici` sayfada var mı (ör. ana ürünün
    "Sepete Ekle" düğmesi)?

    JSON-LD stok beyanı her sitede güvenilir DEĞİL. ÖLÇÜLDÜ (ikea.com.tr):
    satışta olan, sepete eklenebilen ürünlerin JSON-LD'si `OutOfStock`
    diyor — üç üründen ikisi bu yüzden "stokta yok" okunuyor, fiyatı hiç
    yazılmıyordu. Böyle sitelerde kural dosyası satışta olmanın DOM'daki
    kanıtını tanımlar; kanıt varsa JSON-LD beyanı yok sayılır. Anahtar
    tanımlı değilse davranış aynen eskisi gibidir (beyan kazanır).
    """
    secici = (site_cfg or {}).get("satista_secici")
    if not secici:
        return False
    try:
        return corba.select_one(secici) is not None
    except Exception:
        return False


def _tukendi_gorunuyor(corba: BeautifulSoup, site_cfg: dict | None) -> bool:
    """Site kuralındaki `tukendi_secici` sayfada var mı (ör. ana ürünün
    "Stoğa Gelince Haber Ver" düğmesi)?

    `satista_secici`nin tersi: JSON-LD'den BAĞIMSIZ tükenme kanıtı. ÖLÇÜLDÜ
    (sinerji.gen.tr): tükenmiş ürün sayfası `product:price:amount=1.00`
    yer tutucusu taşıyor; tükenmişliğin tek yapılandırılmış beyanı JSON-LD.
    O blok ayrışamazsa (sondaki `;`, kaçışsız tırnak…) 1,00 TL ürün fiyatı
    diye yazılırdı. DOM'daki düğme JSON-LD'ye bağlı değil.

    Bulunursa sayfadaki fiyat ne olursa olsun ürün "stokta yok" sayılır
    (`satista_secici` kanıtından da önce gelir). Bu yüzden seçici yalnızca
    tükenmiş üründe çizilen, ANA ürüne ait bir eleman olmalı; öneri
    karuselindeki bir "tükendi" rozeti satılan ürünün fiyatını atardı.
    Anahtar tanımlı değilse davranış aynen eskisi gibidir.
    """
    secici = (site_cfg or {}).get("tukendi_secici")
    if not secici:
        return False
    try:
        return _sirali_ilk(corba, secici) is not None
    except Exception:
        return False


def _gomulu_urun(corba: BeautifulSoup, ayar: dict) -> dict | None:
    """Sayfaya gömülü uygulama verisinden (`window.model = {...}` gibi) ANA
    ürünün nesnesi — YALNIZCA ana ürüne ait olduğu sayfanın kendisinden
    kanıtlanabiliyorsa.

    ÖLÇÜLDÜ (n11.com, Aralık 2026): kaydedilen ürün sayfalarında fiyat
    kutusu (`.newPrice`) boş, fiyat yalnızca `window.model.product`ta
    duruyor. Kanıt: o nesnenin `skuUrl` yolu sayfanın `<link
    rel=canonical>` yoluyla AYNI. Liste/öneri/reklam nesneleri bu yolu
    taşımaz; kategori sayfasında (`/bilgisayar/...`) eşleşme olmaz.

    `ayar` (kural dosyasının `gomulu_fiyat` anahtarı):
        betik_oneki: betik metninin başı (ör. "window.model")
        yol: nesneye noktalı yol (ör. "product")
        url: nesnede sayfa yolunu taşıyan alan (ör. "skuUrl")
        fiyat: fiyat alanı (ör. "displayPrice"; "2.765 TL")
        tukendi: isteğe bağlı {alan: değer}; nesnede HERHANGİ biri o değeri
            taşıyorsa ürün tükenmiştir (bkz. `_gomulu_tukendi`).

    Bozuk girdi okumayı çökertmez, kanıt yok sayılır: dengesiz `[` taşıyan
    URL (`urlparse` → ValueError) ve aşırı derin iç içe betik
    (RecursionError).
    """
    from urllib.parse import urlparse

    def yol_(url) -> str | None:
        try:
            return urlparse(str(url or "")).path.rstrip("/")
        except ValueError:
            return None

    kanonik = corba.select_one('link[rel="canonical"]')
    if kanonik is None or not kanonik.get("href"):
        return None
    sayfa_yolu = yol_(kanonik["href"])
    onek = ayar.get("betik_oneki") or ""
    if not onek or not sayfa_yolu:
        return None
    for betik in corba.find_all("script"):
        metin = (betik.string or "").strip()
        if not metin.startswith(onek) or "{" not in metin:
            continue
        try:
            veri, _ = _LD_COZUCU.raw_decode(metin, metin.index("{"))
        except (json.JSONDecodeError, ValueError, RecursionError):
            continue
        dugum = veri
        for anahtar in str(ayar.get("yol") or "").split("."):
            dugum = dugum.get(anahtar) if isinstance(dugum, dict) else None
        if not isinstance(dugum, dict):
            continue
        if yol_(dugum.get(ayar.get("url"))) != sayfa_yolu:
            continue
        return dugum
    return None


def _gomulu_tukendi(urun: dict, ayar: dict) -> bool:
    """Ana ürün nesnesinin KENDİ stok beyanı "tükendi" mi? `ayar["tukendi"]`
    ({alan: değer}) alanlarından herhangi biri o değeri taşıyorsa evet.
    n11 (gerçek 2 sayfada doğrulandı: `outOfStock: false`,
    `availableToBuy: true`): `outOfStock: true` YA DA `availableToBuy: false`.
    Tanımlı değilse hiçbir zaman True olmaz."""
    kosullar = ayar.get("tukendi") or {}
    return any(alan in urun and urun[alan] == deger
               for alan, deger in kosullar.items())


def _gomulu_tukendi_gorunuyor(corba: BeautifulSoup, site_cfg: dict | None) -> bool:
    """Kural dosyasında `gomulu_fiyat` varsa: ana ürün nesnesi (yol eşleşmesini
    geçen) kendisi için "tükendi" diyor mu? Fiyatın NEREDEN okunduğundan
    bağımsızdır: n11'de fiyat kutusu dolu olsa da nesnenin beyanı geçerlidir."""
    ayar = (site_cfg or {}).get("gomulu_fiyat")
    if not ayar:
        return False
    urun = _gomulu_urun(corba, ayar)
    return urun is not None and _gomulu_tukendi(urun, ayar)


def _gomulu_fiyat(corba: BeautifulSoup, ayar: dict) -> float | None:
    """Ana ürün nesnesinin fiyatı (bkz. `_gomulu_urun`). Fiyat dizesi
    "TL"/"₺" taşımıyorsa okunmaz (TRY kanıtı yok). Nesne tükenmiş diyorsa
    (bkz. `_gomulu_tukendi`) OKUNMAZ: tükenmiş ürünün sayfada duran fiyatı
    satın alınabilir fiyat değildir; sonuç stok sinyallerine düşer."""
    urun = _gomulu_urun(corba, ayar)
    if urun is None or _gomulu_tukendi(urun, ayar):
        return None
    ham = str(urun.get(ayar.get("fiyat")) or "")
    if "TL" not in ham and "₺" not in ham:
        return None
    return parse_tl(ham)


def _teklifsiz_gorunuyor(corba: BeautifulSoup, site_cfg: dict | None) -> bool:
    """Site kuralındaki `teklifsiz_secici` (Amazon: "Satın Alma Seçeneklerini
    Gör" düğmesi, `#buybox-see-all-buying-choices`) sayfada var mı?"""
    secici = (site_cfg or {}).get("teklifsiz_secici")
    if not secici:
        return False
    try:
        return _sirali_ilk(corba, secici) is not None
    except Exception:
        return False


def cikar(html: str, site_cfg: dict | None = None,
          http_kodu: int | None = None) -> Cikarim:
    """Tek geçişte her şeyi çıkarır. Tarama worker'ının çağırdığı fonksiyon."""
    if olu_mu(html, http_kodu):
        return Cikarim(olu=True, baslik=baslik_ayikla(html, site_cfg))
    if engel_mi(html, site_cfg=site_cfg):
        return Cikarim(engelli=True)

    fiyat, guven = fiyat_ayikla(html, site_cfg)
    puan, yorum = puan_ayikla(html)
    satici, satici_sayisi, ikinci = pazar_ayikla(html, site_cfg)
    # Fiyat yoksa tüm stok sinyallerine bakılır (bkz. `stok_yok_mu`). Fiyat
    # VARSA yalnızca ana ürünün JSON-LD'deki AÇIK beyanı kazanır: sitenin
    # kendisi "OutOfStock" diyorsa sayfada duran fiyat satın alınabilir bir
    # fiyat değildir. Serbest metin ve mikroveri bu durumda yok sayılır.
    # Kural dosyasının `tukendi_secici` kanıtı da kazanır (bkz.
    # `_tukendi_gorunuyor`), gömülü ana ürün nesnesinin kendi "tükendi"
    # beyanı da (bkz. `_gomulu_tukendi_gorunuyor`): n11 tükenmiş üründe fiyat
    # kutusunu dolu bırakırsa seçici fiyatı okur, nesne ise tükendi der.
    if fiyat is None:
        stok_yok = stok_yok_mu(html, site_cfg)
    else:
        corba = _corba(html)
        stok_yok = (_tukendi_gorunuyor(corba, site_cfg)
                    or _gomulu_tukendi_gorunuyor(corba, site_cfg)
                    or (_ld_ana_urun_tukendi(_ld_bloklari(corba))
                        and not _satista_gorunuyor(corba, site_cfg)))
    # Öne çıkan teklif yok: fiyat kazanır, stok_yok kazanır; ancak ikisi de
    # yoksa ve kural dosyasının kanıtı sayfadaysa (bkz. `Cikarim.teklif_yok`).
    teklif_yok = (fiyat is None and not stok_yok
                  and _teklifsiz_gorunuyor(_corba(html), site_cfg))
    return Cikarim(fiyat=fiyat, guven=guven,
                   baslik=baslik_ayikla(html, site_cfg),
                   puan=puan, yorum_sayisi=yorum,
                   stok_yok=stok_yok, teklif_yok=teklif_yok,
                   satici_adi=satici, satici_sayisi=satici_sayisi,
                   ikinci_fiyat=ikinci)
