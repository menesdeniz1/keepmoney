"""Koruma katmanı — bir okumaya güvenilir mi, alarm gitmeli mi?

Bu modüldeki her kural GERÇEK bir arıza vakasından doğdu (`tracker` projesinde
aylarca üretimde çalışırken yaşananlar). Kuralları "temizlemeden" önce
docstring'lerdeki vakaları oku: her biri sessizce yanlış alarm göndermiş bir
senaryonun kapatılmasıdır.

Temel ilke: YANLIŞ ALARM, KAÇIRILMIŞ FIRSATTAN PAHALIDIR. Kullanıcı bir kez
"5.000 TL'ye düştü!" bildirimiyle heyecanlanıp sayfada 50.000 TL görürse
ürüne bir daha güvenmez.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass
class KaynakOkumasi:
    """Tek bir kaynaktan (mağaza URL'i) yapılan tek okuma."""
    url: str
    host: str
    fiyat: float | None = None
    guven: str = "yok"          # "json-ld" | "secici" | "meta" | "regex" | "yok"
    satici: str | None = None
    stokta: bool | None = None
    engelli: bool = False       # bot koruması/captcha
    olu: bool = False           # 404/410 — sayfa kaldırılmış
    ekstra: dict = field(default_factory=dict)
    # Toplayıcı sayfalarından gelen pazar derinliği (bkz. pazar_aykiri).
    satici_sayisi: int | None = None
    ikinci_fiyat: float | None = None

    @property
    def dusuk_guven(self) -> bool:
        """Gövde regex'i son çaredir: sayfadaki ilk '12.345,67 TL' kalıbını
        alır ve bu pekâlâ önerilen/sponsorlu bir ürünün fiyatı olabilir."""
        return self.guven == "regex"


@dataclass
class IzlemeDurumu:
    """Bir izlemenin (Watch) kalıcı durumu — mükerrer bildirim engelleme."""
    son_iyi_fiyat: float | None = None
    bekleyen_fiyat: float | None = None      # 2-okuma doğrulaması bekleyen değer
    asiri_supheli_seri: int = 0
    asiri_supheli_uyarildi: bool = False


# Pazar aykırılığı eşikleri.
#   ŞÜPHELİ: ikinci en ucuz, en ucuzun 1,5 katından fazla. Gerçek kampanyada
#   bir satıcı diğerlerinden %20-30 ucuz olabilir; %50 fark olağandışıdır ama
#   imkânsız değil — ikinci okumayla doğrulanır.
#   BOZUK: ikinci en ucuz, en ucuzun 3 katından fazla. Bu artık kampanya
#   değil, hatalı girilmiş bir liste kaydıdır.
PAZAR_AYKIRI_ORAN = 1.5
PAZAR_BOZUK_ORAN = 3.0


def pazar_aykiri(okuma: KaynakOkumasi, oran: float = PAZAR_AYKIRI_ORAN) -> bool:
    """Toplayıcıda en ucuz fiyat, ikinci en ucuzdan ORANTISIZ ucuz mu?

    NEDEN AYRI BİR ÖLÇÜT: bu modüldeki diğer bütün kontroller SON İYİ FİYATA
    bakıyor. Yeni eklenen bir üründe öyle bir fiyat YOKTUR — ilk okumada gelen
    absürt bir değeri hiçbir kural yakalayamaz. Üstelik o değer geçmişin
    başlangıcı olur ve sonraki tüm "dip" hesaplarını kirletir.

    Toplayıcı sayfası bu boşluğu dolduruyor: aynı ürünü satan onlarca satıcı
    tek sayfada. "En ucuz 4.000 TL ama ikincisi 52.000 TL" tablosu, geçmiş
    olmadan da o 4.000'in gerçek olmadığını söyler — referans pazarın kendisi.

    TEK SATICI TEK BAŞINA ŞÜPHE SEBEBİ DEĞİLDİR: birçok ürünü gerçekten tek
    mağaza satıyor. Sinyal, kıyaslanacak ikinci bir fiyatın VARLIĞINDA ve
    aradaki farkın büyüklüğünde.
    """
    return ikinci_orantisiz_mi(okuma.fiyat, okuma.ikinci_fiyat, oran)


def ikinci_orantisiz_mi(en_ucuz: float | None, ikinci: float | None,
                        oran: float = PAZAR_AYKIRI_ORAN) -> bool:
    """`pazar_aykiri`nın ham fiyatlarla hali: ikinci en ucuz, en ucuzun
    `oran` katından FAZLA mı? Bot kartının "tek satıcı belirgin ucuz"
    uyarısı da bunu sorar — yuvarlanmış yüzdeyle değil (sınırda kaybolurdu)."""
    if en_ucuz is None or ikinci is None or en_ucuz <= 0:
        return False
    return ikinci > en_ucuz * oran


# Tek satıcı notu (F6): ikinci en ucuz, en ucuzdan bu yüzdeden FAZLA pahalıysa
# görünen fiyat tek bir satıcıya bağlıdır — o satıcı tükenince fiyat sıçrar.
# Şüphe değil bilgi: okuma reddedilmez, yalnızca kullanıcıya söylenir.
# `PAZAR_AYKIRI_ORAN` (1,5 kat) üstü ayrı ve daha güçlü uyarıdır.
TEK_SATICI_FARK_YUZDE = 10.0


def ikinci_fark_yuzde(en_ucuz: float | None, ikinci: float | None) -> float | None:
    """İkinci en ucuz, en ucuzdan yüzde kaç pahalı? Eksik ya da geçersiz
    girdide (fiyat yok, en ucuz ≤ 0) None. Yuvarlanmaz — gösterim çağıranın."""
    if en_ucuz is None or ikinci is None or en_ucuz <= 0:
        return None
    return (ikinci - en_ucuz) / en_ucuz * 100


def tek_saticiya_bagli(fark_yuzde: float | None) -> bool:
    """Fark `TEK_SATICI_FARK_YUZDE`'yi AŞIYOR mu (tam %10 değil)? Kayan nokta
    gürültüsü (11.000 / 10.000 → %10,000000000000002) sınırı bozmasın diye
    karşılaştırma 6 basamakta yapılır."""
    return fark_yuzde is not None and round(fark_yuzde, 6) > TEK_SATICI_FARK_YUZDE


def fiyat_supheli(okuma: KaynakOkumasi, durum: IzlemeDurumu,
                  hedef: float | None = None) -> bool:
    """Parse hatası ihtimali — bildirimden önce ikinci okumayla doğrula.

    Beş tetikleyici (sonuncusu geçmişi olmayan ürünler için):
      1. Doğrulanmamış regex okuması (düşük güven kaynağı),
      2. Hedefin yarısından da ucuz (gerçek olamayacak kadar iyi),
      3. Son bilinen fiyattan %40+ ani düşüş,
      4. Son bilinen fiyattan %80+ ani YÜKSELİŞ,
      5. Toplayıcıda ikinci en ucuzdan orantısız ucuz (bkz. `pazar_aykiri`).

    (5) diğer dördünün göremediği durumu kapatır: GEÇMİŞİ OLMAYAN ürün. İlk
    okumada 1-4 numaralı ölçütlerin hepsi `son_iyi` yokluğunda sessizdir.

    (4) simetri için değil, gerçek bir vakadan: bir karşılaştırma sitesinin
    KENDİ sayfasında (json-ld — yüksek güven sayılan kaynak) tek bir pazaryeri
    satıcısı ürünü gerçek değerinin 2-9 katı fiyatla listelemişti; site bunu
    "en ucuz" diye gösterdi. Kaynak güvenilir OLDUĞU için eskiden hiç
    yakalanmıyordu.

    Not: regex okuması son iyi fiyata ±%5 yakınsa temiz sayılır — geçmiş bu
    okumayı doğruluyor demektir. Aksi halde sürekli regex'e düşen ürünler her
    turda gereksiz yere yeniden doğrulanırdı.
    """
    fp = okuma.fiyat
    if fp is None:
        return False

    son_iyi = durum.son_iyi_fiyat

    if okuma.dusuk_guven and (not son_iyi or abs(fp - son_iyi) > son_iyi * 0.05):
        return True

    if hedef and fp < float(hedef) * 0.5:
        return True

    if son_iyi:
        if fp < son_iyi * 0.6:
            return True
        if fp > son_iyi * 1.8:
            return True

    return pazar_aykiri(okuma)


def asiri_supheli(okuma: KaynakOkumasi, durum: IzlemeDurumu,
                  hedef: float | None = None) -> bool:
    """Kaynağın YAPISAL olarak bozuk olduğunu gösteren aşırı sapma.

    Bu durumda normal 2-okuma tutarlılığı GEÇERSİZ sayılır. Sebep kritik:
    bozuk bir kaynak, DÜZELENE KADAR kendisiyle saatlerce/günlerce "tutarlı"
    kalabilir — iki ardışık okumanın örtüşmesi doğruluk kanıtı değildir.

    İki gerçek vaka:
      • DÜŞÜK: bir mağaza linki genel 'Hard Disk' kategori sayfasına düşmüştü;
        regex oradan hedefin (12.500 TL) çok altında sabit 1.260 TL okuyordu.
        Sayfa hep aynı yanlış değeri döndürdüğü için "tutarlı" sayılıp iki kez
        yanlış alarm gönderildi.
      • YÜKSEK: güvenilir json-ld kaynağından, son bilinen fiyatın 11 katı.

    Bu durumdan çıkış: ya güvenilir bir kaynaktan makul okuma gelir, ya da
    fiyat normal aralığa döner. Otomatik "kendini onaylama" yolu yoktur.
    """
    fp = okuma.fiyat
    if fp is None:
        return False

    # DÜŞÜK uç: sadece düşük güvenli kaynakta. Aynı değer güvenilir kaynaktan
    # gelirse gerçek bir çöküş olabilir — normal 2-okuma yolu işlesin.
    if okuma.dusuk_guven and hedef and fp < float(hedef) * 0.2:
        return True

    # PAZAR: ikinci en ucuz, en ucuzun 3 katından fazlaysa bu bir kampanya
    # değil, hatalı girilmiş bir liste kaydıdır. Geçmiş GEREKTİRMEZ — yeni
    # eklenen üründe de çalışan tek "bozuk" ölçütü budur. İkinci okuma da
    # aynı hatalı kaydı okuyacağı için 2-okuma yolu burada işe yaramaz.
    if pazar_aykiri(okuma, PAZAR_BOZUK_ORAN):
        return True

    # YÜKSEK uç: kaynağın güveni ne olursa olsun, son bilinen fiyatın 3 katı
    # bir perakende fiyatı gerçek değildir.
    return bool(durum.son_iyi_fiyat and fp > durum.son_iyi_fiyat * 3)


def dogrula(okuma: KaynakOkumasi, durum: IzlemeDurumu,
            hedef: float | None = None) -> tuple[bool, str]:
    """Koruma katmanının tek giriş noktası. Durumu YERİNDE günceller.

    Dönüş: (güvenilir_mi, sebep)
      • (True,  "temiz")     → fiyat kullanılabilir, geçmişe yazılabilir
      • (False, "beklemede") → ikinci okuma gerekli, yakında tekrar dene
      • (False, "bozuk")     → kaynak muhtemelen kırık, kullanıcıya haber ver
    """
    fp = okuma.fiyat
    if fp is None:
        return False, "fiyat-yok"

    if asiri_supheli(okuma, durum, hedef):
        durum.bekleyen_fiyat = None          # 2-okuma onayı bu vakada uygulanmaz
        durum.asiri_supheli_seri += 1
        return False, "bozuk"

    if fiyat_supheli(okuma, durum, hedef):
        bekleyen = durum.bekleyen_fiyat
        # İkinci okuma öncekiyle ±%2 tutarlıysa fiyat gerçek kabul edilir.
        if bekleyen and abs(bekleyen - fp) <= fp * 0.02:
            durum.bekleyen_fiyat = None
            durum.asiri_supheli_seri = 0
            durum.asiri_supheli_uyarildi = False
            return True, "ikinci-okuma-dogruladi"
        durum.bekleyen_fiyat = fp
        return False, "beklemede"

    durum.bekleyen_fiyat = None
    durum.asiri_supheli_seri = 0
    durum.asiri_supheli_uyarildi = False
    return True, "temiz"


def en_iyi_kaynak(okumalar: list[KaynakOkumasi]) -> KaynakOkumasi | None:
    """Birden çok kaynak arasından bildirime esas olanı seçer: EN UCUZ olan.

    Çoklu kaynak kurgusunun kalbi — aynı ürünü 4 mağazadan izleyip en ucuzunu
    bildirmek, kullanıcının site site gezmesini tamamen ortadan kaldırır.
    Engelli ve ölü kaynaklar elenir; hiç fiyatlı kaynak yoksa en azından
    ilk aday döner (stok/durum bilgisi taşıyor olabilir).
    """
    adaylar = [o for o in okumalar if not o.engelli and not o.olu]
    if not adaylar:
        return None
    fiyatlilar = [o for o in adaylar if o.fiyat is not None]
    if fiyatlilar:
        return min(fiyatlilar, key=lambda o: o.fiyat)
    return adaylar[0]


# ─────────────────────────── Kural sağlığı (F7) ───────────────────────────
#
# Site sayfasını değiştirince fiyat çoğu zaman tümden kaybolmaz: JSON-LD
# gider, kural seçicisi ya da sayfa metni (regex) aynı sayıyı bulmaya devam
# eder — ama artık daha zayıf bir yöntemle. Ya da link başka bir ürüne
# yönlenir (varyant, kaldırılmış ilan) ve fiyat koruma katmanından geçecek
# kadar yakındır. İkisi de SESSİZ hatadır. Buradaki kurallar yalnızca
# İŞARET üretir: okuma reddedilmez, uyarı bastırılmaz, yeni uyarı yok.
#
# EŞİKLER ÖLÇÜLMEMİŞ BAŞLANGIÇ DEĞERLERİDİR: gerçek başlık çiftleri ve
# kaynak başına okuma yöntemi geçmişi yoktu.

GUVEN_SIRASI = {"regex": 0, "meta": 1, "secici": 2, "json-ld": 3}
GUVEN_DUSUS_ESIGI = 2          # referansın altında art arda bu kadar okuma
BASLIK_DEGISIM_ESIGI = 2       # referanstan belirgin farklı art arda okuma
BASLIK_ORTAK_ESIK = 0.5        # ortak belirteç oranı bunun altındaysa farklı
BASLIK_EN_AZ_BELIRTEC = 2      # altında karar yok
BASLIK_ORTUSME_EN_AZ = 3       # bu ve üstünde örtüşme katsayısı, altında Jaccard
BASLIK_AZAMI_UZUNLUK = 120     # ayikla._baslik_temizle ile aynı (testle bağlı)


def guven_izle(referans: str | None, onceki: str | None, yeni: str | None,
               dusuk_seri: int) -> tuple[str | None, int]:
    """Okuma yöntemi referansını ve "referansın altında" serisini günceller.

    - Yöntemsiz okuma ("yok"/None) durumu değiştirmez.
    - İlk yöntemli okuma referansı kurar.
    - Referanstan zayıf okuma seriyi artırır; referans KENDİLİĞİNDEN ALÇALMAZ
      (yalnızca elle onayla).
    - Referans seviyesi ya da üstü seriyi sıfırlar; art arda iki daha güçlü
      okuma (`onceki == yeni`) referansı yükseltir — tek turluk iyileşme
      dalgalanma olabilir.
    """
    if yeni not in GUVEN_SIRASI:
        return referans, dusuk_seri
    if referans not in GUVEN_SIRASI:
        return yeni, 0
    if GUVEN_SIRASI[yeni] < GUVEN_SIRASI[referans]:
        return referans, dusuk_seri + 1
    if GUVEN_SIRASI[yeni] > GUVEN_SIRASI[referans] and onceki == yeni:
        return yeni, 0
    return referans, 0


def guven_dustu_mu(referans: str | None, guncel: str | None,
                   dusuk_seri: int) -> bool:
    """Okuma yöntemi referansın altına düştü ve en az `GUVEN_DUSUS_ESIGI`
    okumadır orada mı?"""
    if referans not in GUVEN_SIRASI or guncel not in GUVEN_SIRASI:
        return False
    return (GUVEN_SIRASI[guncel] < GUVEN_SIRASI[referans]
            and dusuk_seri >= GUVEN_DUSUS_ESIGI)


_KATLAMA = str.maketrans({"İ": "i", "I": "i", "ı": "i", "₺": " tl "})
_BASLIK_GURULTU = [
    re.compile(r"\d[\d.,]*\s*(tl|try)\b"),                       # fiyat
    re.compile(r"%\s*\d+|\d+\s*%"),                              # yüzde
    re.compile(r"\b\d+\s*(taksit|ay|adet|satici|magaza|teklif|yorum|"
               r"degerlendirme|soru|urun|kisi)\w*"),             # sayaç
    re.compile(r"\(\s*\d+\s*\)"),                                # (34)
    re.compile(r"\bson\s+\d+\b"),
    re.compile(r"\b\d+\s*yil\b"),
]
_HARF_RAKAM_SINIRI = re.compile(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])")
_BASLIK_DURAK = frozenset({
    "ve", "ile", "icin", "the", "and", "for", "with", "ya", "da", "de", "bir",
    "kampanya", "kampanyali", "indirim", "indirimli", "firsat", "firsati",
    "kargo", "ucretsiz", "bedava", "hizli", "ayni", "gun", "stokta", "stok",
    "yok", "tukendi", "son", "adet", "yeni", "orijinal", "resmi", "distributor",
    "garanti", "garantili", "fiyat", "fiyati", "fiyatlari", "ozellikleri",
    "ozellik", "yorum", "yorumlari", "inceleme", "satin", "al", "en", "ucuz",
    "ucuzu", "karsilastir", "karsilastirma", "modelleri", "teklif", "satici",
    "magaza", "tl", "try",
})


def baslik_belirtecleri(baslik: str | None) -> frozenset[str]:
    """Başlığın karşılaştırılabilir belirteçleri.

    Büyük/küçük harf, Türkçe karakter, fiyat, yüzde, sayaç ("23 satıcı",
    "(34 yorum)"), kampanya sözcükleri ve sözcük sırası farkı yok sayılır.
    Rakamlar tek başına da KALIR: "4070" → "4060" varyant değişimidir.
    `BASLIK_AZAMI_UZUNLUK`a ulaşmış başlığın son sözcüğü atılır: kırpılmış
    olabilir ("512" → "51")."""
    if not baslik:
        return frozenset()
    baslik = baslik.strip()
    if len(baslik) >= BASLIK_AZAMI_UZUNLUK and " " in baslik:
        baslik = baslik.rsplit(" ", 1)[0]
    metin = unicodedata.normalize("NFKD", baslik.translate(_KATLAMA))
    metin = "".join(c for c in metin if not unicodedata.combining(c)).lower()
    for kalip in _BASLIK_GURULTU:
        metin = kalip.sub(" ", metin)
    metin = re.sub(r"[^a-z0-9]", " ", metin)
    metin = _HARF_RAKAM_SINIRI.sub(" ", metin)
    sonuc = set()
    for b in metin.split():
        if b.isdigit():
            b = b.lstrip("0") or "0"
        elif len(b) == 1:
            continue
        if b not in _BASLIK_DURAK:
            sonuc.add(b)
    return frozenset(sonuc)


def baslik_degisti_mi(referans: str | None, yeni: str | None) -> bool:
    """İki başlık belirgin farklı ürünü mü anlatıyor?

    Ortak belirteç oranı `BASLIK_ORTAK_ESIK`ın altındaysa ya da İKİ YÖNDE de
    farklı rakam belirteci varsa (128 GB → 256 GB) evet. Başlığın eki düşerse
    örtüşme katsayısı (kesişim / küçük küme) bunu yutar. Taraflardan birinde
    `BASLIK_EN_AZ_BELIRTEC`ten az belirteç varsa karar yok (False)."""
    r, y = baslik_belirtecleri(referans), baslik_belirtecleri(yeni)
    kucuk = min(len(r), len(y))
    if kucuk < BASLIK_EN_AZ_BELIRTEC:
        return False
    ortak = len(r & y)
    oran = ortak / kucuk if kucuk >= BASLIK_ORTUSME_EN_AZ else ortak / len(r | y)
    rd = {b for b in r if b.isdigit()}
    yd = {b for b in y if b.isdigit()}
    return oran < BASLIK_ORTAK_ESIK or bool(rd - yd and yd - rd)


def baslik_izle(referans: str | None, yeni: str | None,
                farkli_seri: int) -> tuple[str | None, int]:
    """Başlık referansını ve "referanstan farklı" serisini günceller.
    Referans KENDİLİĞİNDEN KAYMAZ: küçük adımlarla değişen başlık da
    referansa göre ölçülür. Benzer başlığa dönmek seriyi sıfırlar."""
    if not yeni:
        return referans, farkli_seri
    if not referans:
        return yeni, 0
    if baslik_degisti_mi(referans, yeni):
        return referans, farkli_seri + 1
    return referans, 0


def urun_degismis_olabilir(farkli_seri: int) -> bool:
    """Başlık art arda `BASLIK_DEGISIM_ESIGI` okumadır referanstan farklı mı?"""
    return farkli_seri >= BASLIK_DEGISIM_ESIGI


# ── engelli kaynak beklemesi (M2) ────────────────────────────────

ENGEL_BEKLEME_ESIGI = 3        # bu seriden itibaren kalıcı bekleme
ENGEL_BEKLEME_TAVAN_GUN = 7


def engel_beklemesi(hata_serisi: int | None) -> timedelta | None:
    """ENGELLI kaynağın bir sonraki denemeye kadar beklemesi.

    `min(2^(hata_serisi−3) gün, 7 gün)`: seri 3 → 1 gün, 4 → 2, 5 → 4,
    6 ve üstü → 7. Seri 3'ün altında bekleme yok (None). Süreç içi host
    cezası (throttle) her `tara` çağrısında sıfırlanıyordu; bu bekleme
    veritabanındaki alanlardan hesaplandığı için her süreçte aynıdır.
    """
    seri = hata_serisi or 0
    if seri < ENGEL_BEKLEME_ESIGI:
        return None
    # Üs sınırlanır: çok büyük seride 2**n hesaplanmasın.
    us = min(seri - ENGEL_BEKLEME_ESIGI, 3)
    return timedelta(days=min(2 ** us, ENGEL_BEKLEME_TAVAN_GUN))


def engel_beklemesi_bitisi(son_kontrol: datetime | None,
                           hata_serisi: int | None) -> datetime | None:
    """Beklemenin bittiği an (`son_kontrol + engel_beklemesi`); yoksa None."""
    bekleme = engel_beklemesi(hata_serisi)
    if bekleme is None or son_kontrol is None:
        return None
    return son_kontrol + bekleme


# ── tur içi sıra: hostu hazır olanı seç (O2) ─────────────────────

def siradaki_urun(kaynak_beklemeleri: Sequence[Sequence[float]]) -> int | None:
    """Turda sıradaki ürünün indeksi; liste boşsa None.

    Girdi öncelik sırasındaki ürünlerin, her biri için kaynaklarının
    hostlarında beklenecek saniyeler. Ürünün beklemesi kaynaklarınınkinin
    EN BÜYÜĞÜDÜR (kaynaksız ürün 0). Kural: öncelik sırasındaki ilk HAZIR
    (beklemesi 0) ürün; hiçbiri hazır değilse en kısa bekleyen (eşitlikte
    öncelikte önce gelen).

    Neden: ürünler seçim sırasıyla taranınca aynı hosta art arda gelen her
    ürün 20–40 sn nezaket aralığı uyuyordu (ölçülen turun ~%52'si). Statik
    serpiştirme yetmiyor (odak katmanında tek host 5 ürün taşıyor); bu kural
    sırayı yalnızca BEKLEME varken bozar: hostu hazır olan odak ürün hiçbir
    zaman odak dışı bir ürünün arkasında beklemez.
    """
    if not kaynak_beklemeleri:
        return None
    urun_beklemeleri = [max(b, default=0.0) for b in kaynak_beklemeleri]
    for i, bekleme in enumerate(urun_beklemeleri):
        if bekleme <= 0:
            return i
    return min(range(len(urun_beklemeleri)), key=lambda i: urun_beklemeleri[i])
