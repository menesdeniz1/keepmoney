"""Fiyat zekâsı — "bu iyi bir fiyat mı?" sorusunun cevabı.

Ürünün kalbi burasıdır. Keepa'nın Türkiye'de karşılığı olmayan işlevi tam
olarak budur: fiyatı göstermek değil, fiyatı BAĞLAMA oturtmak.

Tasarım kararı — hepsi SAF fonksiyon: girdi bir okuma listesi, çıktı bir
dataclass. Veritabanı, ORM, ağ yok. Sebebi:
  • test edilebilir (kurulum gerektirmeden, gerçek senaryolarla),
  • hem tarama worker'ı hem API hem bot aynı kodu çağırır — üç yerde üç
    farklı "dip" tanımı oluşamaz,
  • depolama değişse (SQLite → Postgres) bu katman etkilenmez.

GÜNLÜK MİNİMUM İLKESİ: tüm hesaplar ham okumalar üzerinden değil, GÜNLÜK
MİNİMUMLAR üzerinden yapılır. Sık taranan bir ürün günde 48 okuma, seyrek
taranan 2 okuma üretir; ham listede ilki medyanı domine eder. Gün başına tek
değer bu çarpıklığı ortadan kaldırır.

"GÜN" = TÜRKİYE GÜNÜ. Okuma zaman damgaları UTC saklanır ama gruplama
Europe/Istanbul takvimine göre yapılır (bkz. zaman.py). Aksi halde gece
01:00'de görülen düşüş bir önceki günün minimumuna yazılırdı.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import pairwise

from .zaman import tr_bugun, tr_gun

# Bağlam üretmek için gereken minimum gün sayısı. Altında kalan veriyle
# "dip bölgesi" demek kullanıcıyı yanıltır — 2 günlük veride her fiyat diptir.
MIN_GUN = 5

# Güncel fiyat, 90 günün dibine bu oran kadar yakınsa "dip bölgesi" sayılır.
# %2'lik pay bilinçli: kuruş farkıyla dibi ıskalayan fiyat pratikte diptir.
DIP_TOLERANS = 1.02

# Yüzde düşüş ve dip uyarısının istediği en az okuma günü (penceredeki gün,
# `pencere_gun_sayisi` / `Baglam.gun_sayisi`): medyan az veriyle güvenilmez.
# T4 — arayüz bu sayıyı kendisi tutuyordu; artık `UrunOzet.yuzde_uyarisi_*`
# alanlarıyla buradan okur; `uyari_uretimi.py`nin yüzde ve dip kuralı da
# bu sabiti kullanır.
UYARI_EN_AZ_GUN = 7

# Sinyal penceresi: dip90/medyan90/yüzdelik ve "N/7 gün" göstergesi bugün
# DAHİL son bu kadar takvim gününe bakar. Kapı (fiyat_baglami) ile gösterge
# (pencere_gun_sayisi) aynı sayıyı buradan alır.
PENCERE_GUN = 90

# Sahte indirim eşiği: medyandan bu kadar pahalıysa "indirim" gerçek değildir.
SAHTE_INDIRIM_ESIGI = 1.10

# Sabit fiyat eşiği: 90 günlük pencerenin (güncel fiyat dahil) en yükseği en
# düşüğünden bu oranın altında farklıysa fiyat pratikte SABİTTİR. Her gün
# 1000 TL olan ürün "90 günün dibinde" değil, olağan fiyatındadır; dip
# sinyali (ve onunla gelen "iyi fırsat") VERİLMEZ. DIP_TOLERANS ile aynı %2:
# kuruş farkını dip sayan pay, kuruş oynamasını hareket saymamalı.
SABIT_ARALIK_ESIGI = 1.02

# Trend pencereleri TAKVİM GÜNÜ cinsindendir (bugün dahil son N gün), kayıt
# sayısı değil: aylar süren veri boşluğu "kısa vadeli düşüş" diye okunmasın.
# Bir pencere ancak günlerinin yarısından fazlası doluysa ortalaması anlamlıdır.
TREND_KISA_GUN = 3
TREND_UZUN_GUN = 7

# Okuma zinciri boşluğu: iki okuma günü arasında bu kadar günden FAZLA aralık
# varsa aradaki fiyatlar görülmemiştir (kampanya olmuş olabilir). "N gündür
# bu kadar ucuz değildi" süresi böyle bir boşluğun ötesine uzanmaz; yorum
# cümlesi de "son N gün" yerine "okuma yapılan N gün" der. Tam 14 gün
# (haftada bir taranan ürünün iki haftalık aksaması) boşluk SAYILMAZ.
ZINCIR_BOSLUK_GUN = 14

# Düşük kapsama: sinyal penceresinde okunan gün, ilk okumadan bugüne geçen
# takvim gününün üçte birinden AZSA (üç günde birden seyrek) yorum cümlesi
# "tarihsel olarak iyi" demez, çekince ekler. Tam 1/3 düşük sayılmaz.
DUSUK_KAPSAMA_ESIGI = 1 / 3

# Yeniden kurma (BACKLOG E4): HEDEF/YÜZDE uyarısından sonra kullanıcı
# `Watch.yeniden_kur_gun`ü hiç seçmediyse (None) bu kadar gün beklenir.
# Tek kaynak (Kontrol noktası 2): `uyari_uretimi` frenini, servis izleme
# yanıtındaki `yeniden_kur_etkin_gun`ü buradan alır; arayüz sayıyı tutmaz.
YENIDEN_KUR_VARSAYILAN_GUN = 7


def yeniden_kur_etkin_gun(yeniden_kur_gun: int | None) -> int:
    """İzlemenin ETKİN yeniden kurma süresi (gün): kendi ayarı varsa o
    (`0` = "hiç" aynen döner), yoksa `YENIDEN_KUR_VARSAYILAN_GUN`."""
    return (yeniden_kur_gun if yeniden_kur_gun is not None
            else YENIDEN_KUR_VARSAYILAN_GUN)


@dataclass(frozen=True)
class Okuma:
    """Tek bir fiyat gözlemi. `fiyat=None`: kaynak okundu, STOKTA YOKTU
    (bkz. `gunluk_minimumlar`; fiyat hesaplarının hiçbirine girmez)."""
    ts: datetime
    fiyat: float | None
    # BACKLOG B2 — `urun.py::kaynak_serileri` grafiği kaynak başına böler.
    # V1 (K82) — `gunluk_minimumlar` okunmayan kaynağı bir gün taşımak için
    # kullanır. Doldurmayan çağıranın (izleme kıvılcımı, set geçmişi) bütün
    # okumaları tek kaynak sayılır, o yüzden isteğe bağlı.
    source_id: int | None = None


@dataclass(frozen=True)
class Baglam:
    """'Bu iyi bir fiyat mı?' sorusunun yapılandırılmış cevabı."""
    sinyal: str                 # "dip" | "ucuz" | "pahali"
    etiket: str                 # kullanıcıya gösterilecek metin
    dip90: float
    medyan90: float
    yuzdelik: int               # günlerin yüzde kaçından ucuz (yüksek = iyi)
    tum_zamanlar_dibi: float
    tum_zamanlar_dibi_tarih: date
    gun_sayisi: int
    sahte_indirim: bool
    trend_yonu: str             # "dusuyor" | "yukseliyor" | "sabit"
    trend_gucu: float           # 0.0 - 1.0
    # "Son N gündür bu kadar ucuz değildi" — ürünün en anlaşılır cümlesi.
    # 0 = bugün daha ucuz bir gün var, yani rekor değil.
    en_dusuk_gun: int = 0
    # 90 günlük pencerede ZINCIR_BOSLUK_GUN'den uzun okumasız aralık var mı?
    # Varsa gun_sayisi takvim günü değil yalnızca okuma yapılan gündür.
    seyrek: bool = False
    # Sinyal penceresindeki İLK okuma gününden bugüne takvim günü (bugün
    # dahil; ilk okuma bugünse 1). gun_sayisi / kapsam_gun = kapsama.
    # 0 = doldurulmamış (kapsama bilinmiyor).
    kapsam_gun: int = 0

    @property
    def dusuk_kapsama(self) -> bool:
        """Okunan gün, kapsadığı takvim gününün DUSUK_KAPSAMA_ESIGI'nden az
        mı? Öyleyse aradaki günlerin fiyatı görülmemiştir; "tarihsel olarak
        iyi" iddiası kurulamaz. Kapsama bilinmiyorsa yanlış."""
        if self.kapsam_gun <= 0:
            return False
        return self.gun_sayisi / self.kapsam_gun < DUSUK_KAPSAMA_ESIGI

    @property
    def emoji(self) -> str:
        return {"dip": "🟢", "ucuz": "🟡", "pahali": "🔴"}[self.sinyal]

    @property
    def iyi_firsat(self) -> bool:
        """Alım tavsiyesine dönüşebilecek durum: dip bölgesinde VE sahte
        indirim değil. Nihai kararı çağıran verir; burası sadece sinyal."""
        return self.sinyal == "dip" and not self.sahte_indirim


def _kaynak_gunleri(okumalar: list[Okuma]
                    ) -> tuple[dict[int | None, dict[date, float]],
                               dict[int | None, set[date]]]:
    """kaynak → gün → en düşük fiyat ve kaynak → stokta-yok okunan günler."""
    kaynak_gunleri: dict[int | None, dict[date, float]] = {}
    stok_yok: dict[int | None, set[date]] = {}
    for o in okumalar:
        g = tr_gun(o.ts)
        if o.fiyat is None:
            stok_yok.setdefault(o.source_id, set()).add(g)
            continue
        if o.fiyat <= 0:
            continue
        gunler = kaynak_gunleri.setdefault(o.source_id, {})
        mevcut = gunler.get(g)
        if mevcut is None or o.fiyat < mevcut:
            gunler[g] = o.fiyat
    return kaynak_gunleri, stok_yok


def _cok_kaynakli(kaynak_gunleri: dict) -> bool:
    """K82 taşımasının devreye girdiği tanım: girdide FİYATLI okuması olan
    en az iki kaynak. `gunluk_minimumlar` ve `pencere_gunluk_minimumlari`
    aynı tanımı buradan alır."""
    return len(kaynak_gunleri) >= 2


def gunluk_minimumlar(okumalar: list[Okuma]) -> dict[date, float]:
    """Her gün için ürünün o günkü EN DÜŞÜK fiyatı. Tüm analizin girdisi
    budur. Gün sınırı Türkiye takvimine göredir.

    V1 (MIMARI K82) — ÇOK KAYNAK: önce KAYNAK BAŞINA günlük en düşük
    tutulur. Ürünün bir günü, o gün fiyatı okunan kaynakların ve o gün HİÇ
    OKUNMAMIŞ (engel, hata, sıra gelmedi) kaynağın BİR ÖNCEKİ takvim
    günündeki en düşüğünün en düşüğüdür. Taşıma yalnızca BİR gün (worker'ın
    `KAYNAK_TAZELIK_SAAT` = 24 saatinin gün karşılığı); o gün "stokta yok"
    okunan kaynak (`fiyat=None` okuma) taşınmaz — o gün alınabilir değildi.
    Taşıma YENİ GÜN yaratmaz: hiçbir kaynaktan fiyat gelmeyen gün seride
    yine yoktur (gün sayısı, kapsama, seyreklik okuma günlerine göre kalır).

    Tek kaynaklı üründe (ve `source_id` doldurmayan çağıranlarda: hepsi tek
    kaynak sayılır) sonuç V1 öncesiyle aynıdır: taşınacak başka kaynak yok.
    """
    kaynak_gunleri, stok_yok = _kaynak_gunleri(okumalar)

    out: dict[date, float] = {}
    for gunler in kaynak_gunleri.values():
        for g, v in gunler.items():
            if g not in out or v < out[g]:
                out[g] = v
    if not _cok_kaynakli(kaynak_gunleri):
        return out

    # Taşıma: o gün satırı olmayan (ne fiyatlı ne stokta-yok) kaynağın
    # KENDİ dünkü değeri. Taşınmış değer yeniden taşınmaz.
    bir_gun = timedelta(days=1)
    return {
        g: min([deger] + [gunler[g - bir_gun]
                          for kaynak, gunler in kaynak_gunleri.items()
                          if g - bir_gun in gunler and g not in gunler
                          and g not in stok_yok.get(kaynak, ())])
        for g, deger in out.items()
    }


def okuma_satiri(ts: datetime, fiyat: float | None, source_id: int | None,
                 stokta_var: bool) -> Okuma | None:
    """`price_readings` satırından analiz girdisi (K82) — servislerin tek
    dönüşümü. Fiyatlı satır fiyatıyla, stokta-yok satırı `fiyat=None` ile
    (taşımayı keser) gelir; ikisi de değilse (fiyatsız, stokta) None."""
    if fiyat:
        return Okuma(ts=ts, fiyat=fiyat, source_id=source_id)
    if not stokta_var:
        return Okuma(ts=ts, fiyat=None, source_id=source_id)
    return None


def pencere_gunluk_minimumlari(okumalar: list[Okuma],
                               sinir: datetime) -> dict[date, float]:
    """`sinir`den (naive UTC) bu yana `gunluk_minimumlar` — kıvılcım ve set
    geçmişi gibi pencereli seriler için.

    `okumalar` `sinir`in gününün TAMAMINI ve ondan önceki Türkiye gününü
    de içermeli. Sonuçta `sinir`in gününden önceki günler yer almaz.

    • TEK KAYNAK (`_cok_kaynakli` değil): yalnızca `ts >= sinir` okumaları
      sayılır; `sinir` gün ortasındaysa ilk gün yarım kalır (V1b öncesi
      davranış, birebir aynı).
    • ÇOK KAYNAK: ilk gün TAM gün sayılır, değeri detay grafiğinin
      (`gunluk_minimumlar`) o günkü değeriyle aynıdır. Yarım gün K82
      taşımasını bozardı: ilk gün `sinir`den önce okunan (stokta yok ya da
      pahalanmış) kaynak "o gün hiç okunmadı" sanılıp dünkü fiyatı
      taşınırdı. Taşıma ilk güne önceki günden gelir."""
    ilk_gun = tr_gun(sinir)
    if not _cok_kaynakli(_kaynak_gunleri(okumalar)[0]):
        okumalar = [o for o in okumalar if o.ts >= sinir]
    return {g: v for g, v in gunluk_minimumlar(okumalar).items() if g >= ilk_gun}


def medyan_farki_yuzde(fiyat: float | None, medyan: float | None) -> float | None:
    """Güncel fiyatın medyana göre yüzde farkı ("medyana göre ↓%10,0").

    T4 — arayüzde beş yerde ayrı ayrı hesaplanıyordu; tek tanım burası.
    Fiyat ya da medyan yoksa, medyan 0 ise None. YUVARLANMAZ: arayüzün eski
    `((g - m) / m) * 100` hesabıyla aynı işlem sırası, aynı sayı (sıralama ve
    gösterim değişmez; gösterim yuvarlaması çağıranın)."""
    if fiyat is None or medyan is None or medyan == 0:
        return None
    return ((fiyat - medyan) / medyan) * 100


def kalan_gun(gecmis_gun: int | None, esik: int) -> int | None:
    """Okuma günü `esik`e ulaşana kadar kalan gün (ulaştıysa 0); gün sayısı
    bilinmiyorsa None."""
    if gecmis_gun is None:
        return None
    return max(0, esik - gecmis_gun)


def _pencere(gunluk: dict[date, float], gun: int, bugun: date) -> list[float]:
    """Bugün DAHİL son `gun` takvim günü — tam `gun` gün (ilki bugün-gun+1).
    İleri tarihli kayıtlar (saat kayması, bozuk veri) pencereye girmez."""
    sinir = bugun - timedelta(days=gun)
    return [v for g, v in gunluk.items() if sinir < g <= bugun]


def pencere_gun_sayisi(okumalar: list[Okuma], bugun: date | None = None) -> int:
    """Sinyal penceresindeki (son PENCERE_GUN gün, bugün dahil) okuma günü
    sayısı — `fiyat_baglami`'nin MIN_GUN kapısının ve `gun_sayisi`'nin
    baktığı sayının AYNISI. `urun.gecmis_gun` göstergesi bunu yazar; tüm
    zamanların gün sayısını yazsaydı arayüz "7/7 gün" derken worker susardı."""
    bugun = bugun or tr_bugun()
    return len(_pencere(gunluk_minimumlar(okumalar), PENCERE_GUN, bugun))


def _uzun_bosluk_var_mi(gunler: list[date], bugun: date) -> bool:
    """Okuma günleri arasında ya da en yeni okuma günü ile bugün arasında
    ZINCIR_BOSLUK_GUN'den uzun aralık var mı? İlk okuma gününden önceki
    süre boşluk sayılmaz (veri o gün başlamış olabilir)."""
    sirali = sorted({g for g in gunler if g <= bugun} | {bugun})
    return any((sonraki - onceki).days > ZINCIR_BOSLUK_GUN
               for onceki, sonraki in pairwise(sirali))


def _yeterli_mi(degerler: list[float], gun: int) -> bool:
    """Pencerenin günlerinin yarısından fazlası dolu mu?"""
    return len(degerler) > gun // 2


def trend(gunluk: dict[date, float], bugun: date | None = None) -> tuple[str, float]:
    """Kısa/uzun vadeli hareketli ortalama kesişimiyle yön ve güç.

    Pencereler bugüne göre TAKVİM günleridir (son 3 / son 7 gün); birinde
    yeterli gün yoksa "sabit" döner — eksik veriden yön uydurulmaz.

    Dönen güç 0-1 arasıdır; %3'lük sapma eşik kabul edilir (altı "sabit"),
    %10'luk sapma tam güç sayılır.
    """
    bugun = bugun or tr_bugun()
    kisa_seri = _pencere(gunluk, TREND_KISA_GUN, bugun)
    uzun_seri = _pencere(gunluk, TREND_UZUN_GUN, bugun)
    if not (_yeterli_mi(kisa_seri, TREND_KISA_GUN)
            and _yeterli_mi(uzun_seri, TREND_UZUN_GUN)):
        return "sabit", 0.0

    kisa = statistics.mean(kisa_seri)
    uzun = statistics.mean(uzun_seri)
    if uzun <= 0:
        return "sabit", 0.0

    oran = (kisa - uzun) / uzun
    if oran < -0.03:
        yon = "dusuyor"
    elif oran > 0.03:
        yon = "yukseliyor"
    else:
        yon = "sabit"
    return yon, round(min(1.0, abs(oran) * 10), 2)


def sahte_indirim_mi(guncel: float, gunluk: dict[date, float],
                     bugun: date | None = None) -> bool:
    """Bull-trap: fiyat önce şişirilip sonra 'indirildi' ama hâlâ normalin
    üstünde.

    Şart İKİ TARAFLIDIR — sadece "düştü" yetmez, sadece "pahalı" da yetmez:
      1) güncel fiyat 90 günün medyanından %10+ pahalı, VE
      2) son 14 gün içinde güncelden DAHA YÜKSEK bir fiyat görülmüş
         (yani gerçekten bir "indirim" anlatısı var).

    Tek taraflı kontrol (sadece 'önceki fiyattan düşük') normal fiyat
    dalgalanmasını da tuzak sayıyordu; iki şartın kesişimi çok daha az
    yanlış pozitif üretiyor.
    """
    bugun = bugun or tr_bugun()
    doksan = _pencere(gunluk, PENCERE_GUN, bugun)
    if len(doksan) < MIN_GUN or guncel <= 0:
        return False

    medyan = statistics.median(doksan)
    if guncel <= medyan * SAHTE_INDIRIM_ESIGI:
        return False

    son_iki_hafta = _pencere(gunluk, 14, bugun)
    return any(v > guncel for v in son_iki_hafta)


def en_dusuk_sure(okumalar: list[Okuma], guncel: float,
                  bugun: date | None = None) -> int:
    """Güncel fiyat KAÇ GÜNDÜR bu kadar ucuz değildi?

    Sabit pencere ("90 günün dibi") yerine gerçek soruyu cevaplar: geriye
    doğru ne kadar gidebiliriz ve bugünkü fiyat hâlâ en düşük kalır? Çıktı
    doğrudan cümleye dönüşür — "son 187 gündür en düşüğü".

    Bu, sabit pencereden daha dürüst: 90 günlük veride "90 günün dibi" demek
    kullanıcıya bilgi vermez, çünkü zaten tüm veri o kadar. 187 gün ise
    gerçek bir rekordur.

    Bugün hariç tutulur (bugünkü okuma karşılaştırmanın kendisidir).
    0 döner = daha ucuz bir gün var, rekor değil.

    EŞİT GÜNLER: "bu kadar ucuz değildi" iddiası ancak fiyatın daha PAHALI
    olduğu günlerle kurulur. En yeni uçtaki eşit günler (dün de 900, bugün
    de 900) aynı düşüşün platosudur — sayılmaz ama zinciri kesmez. Pahalı
    bir günden SONRA gelen eşit gün ise "o gün de bu kadar ucuzdu" demektir,
    rekoru keser. Hiç pahalı gün yoksa (sabit fiyat) rekor da yoktur: 0.

    BOŞLUK: zincir okuma günleri üzerinden yürür. Ardışık iki okuma günü
    (bugün dahil) arasında ZINCIR_BOSLUK_GUN'den uzun aralık varsa orada
    kesilir — görülmemiş günler için "bu kadar ucuz değildi" denemez.
    """
    bugun = bugun or tr_bugun()
    gunluk = gunluk_minimumlar(okumalar)
    gunluk.pop(bugun, None)
    if not gunluk or guncel <= 0:
        return 0

    sure = 0
    pahali_gun_goruldu = False
    onceki = bugun                              # zincirin son halkası
    for g in sorted(gunluk, reverse=True):      # en yeniden en eskiye
        if (onceki - g).days > ZINCIR_BOSLUK_GUN:   # okumasız uzun aralık
            break
        onceki = min(onceki, g)                 # ileri tarihli gün zinciri kaydırmaz
        if gunluk[g] < guncel:                  # daha ucuz bir gün — dur
            break
        if gunluk[g] == guncel:
            if pahali_gun_goruldu:              # o gün de bu kadar ucuzdu
                break
            continue                            # düşüşün platosu
        pahali_gun_goruldu = True
        # İleri tarihli (bugünden sonraki) pahalı kayıt negatif süre üretmesin.
        sure = max(0, (bugun - g).days)
    return sure


def yorum(baglam: Baglam | None, guncel: float | None = None) -> str:
    """Bağlamı İNSAN CÜMLESİNE çevirir — bildirimlerin ve kartın altındaki
    yorumlayıcı metin.

    Ürünün kullanıcıya dokunduğu yer burası. Rakamlar (dip90, yüzdelik,
    medyan) tek başına anlam taşımıyor; "bu iyi bir fiyat, al" ya da
    "pahalı dönem, bekle" cümlesi taşıyor.

    Tasarım: metin ÜRETİLİR ama karar VERİLMEZ — "alman lazım" demez,
    "şu an tarihsel olarak iyi bir nokta" der. Sorumluluk kullanıcıda kalır.
    """
    if baglam is None:
        return ("Henüz yeterli geçmiş yok — birkaç gün içinde bu fiyatın "
                "iyi olup olmadığını söyleyebileceğim.")

    parcalar: list[str] = []

    if baglam.en_dusuk_gun >= 300:
        parcalar.append(f"{baglam.emoji} Yaklaşık {baglam.en_dusuk_gun // 30} aydır "
                        "bu kadar ucuz olmamıştı")
    elif baglam.en_dusuk_gun >= 60:
        parcalar.append(f"{baglam.emoji} Son {baglam.en_dusuk_gun // 30} ayın "
                        "en düşüğü")
    elif baglam.en_dusuk_gun >= 7:
        parcalar.append(f"{baglam.emoji} Son {baglam.en_dusuk_gun} günün en düşüğü")
    elif baglam.sinyal == "dip":
        parcalar.append(f"{baglam.emoji} Dip bölgesinde")
    elif baglam.sinyal == "ucuz":
        parcalar.append(f"{baglam.emoji} Ortalamanın altında")
    else:
        parcalar.append(f"{baglam.emoji} Pahalı dönem")

    # Seyrek veride "son N gün" takvim günü sanılır; dürüst olan saymaktır.
    gunler = "okuma yapılan" if baglam.seyrek else "son"
    parcalar.append(f"{gunler} {baglam.gun_sayisi} günün "
                    f"%{baglam.yuzdelik}'inden ucuz")

    if baglam.sinyal == "pahali":
        parcalar.append(f"medyan {_tl(baglam.medyan90)}")
    elif baglam.tum_zamanlar_dibi and guncel and guncel > baglam.tum_zamanlar_dibi:
        parcalar.append(f"tüm zamanlar dibi {_tl(baglam.tum_zamanlar_dibi)}")

    cumle = " · ".join(parcalar) + "."

    if baglam.sahte_indirim:
        cumle += (" ⚠️ Dikkat: bu indirim şişirilmiş bir fiyattan yapılmış "
                  "görünüyor.")
    elif baglam.sinyal == "pahali" and baglam.trend_yonu == "dusuyor":
        cumle += " Fiyat düşüş eğiliminde, beklemek mantıklı olabilir."
    elif baglam.iyi_firsat and not baglam.dusuk_kapsama:
        cumle += " Tarihsel olarak iyi bir alım noktası."

    # Seyrek okunan geçmişte görülmeyen günlerde daha ucuz fiyat olmuş
    # olabilir: güçlü iddia yerine dürüst çekince (sinyal ne olursa olsun).
    if baglam.dusuk_kapsama:
        cumle += (f" Geçmiş seyrek okundu ({baglam.kapsam_gun} günün "
                  f"{_iyelik_bulunma(baglam.gun_sayisi)}); arada kaçan fiyat "
                  "olabilir.")

    return cumle


# Sayının okunuşunun son sözcüğüne göre 3. tekil iyelik + bulunma eki
# ("5'inde", "6'sında"). Birler basamağı sıfır değilse o belirler; değilse
# onlar, sonra yüz/bin/milyon.
_BIRLER_EKI = {1: "inde", 2: "sinde", 3: "ünde", 4: "ünde", 5: "inde",
               6: "sında", 7: "sinde", 8: "inde", 9: "unda"}
_ONLAR_EKI = {1: "unda", 2: "sinde", 3: "unda", 4: "ında", 5: "sinde",
              6: "ında", 7: "inde", 8: "inde", 9: "ında"}


def _iyelik_bulunma(n: int) -> str:
    """Sayıya Türkçe ek uyumuyla "-(s)I-ndA" ekler: 5 → "5'inde",
    10 → "10'unda", 3 → "3'ünde", 40 → "40'ında"."""
    if n == 0:
        ek = "ında"                                 # sıfır
    elif n % 10:
        ek = _BIRLER_EKI[n % 10]
    elif n % 100:
        ek = _ONLAR_EKI[n % 100 // 10]
    elif n % 1000:
        ek = "ünde"                                 # yüz
    elif n % 1_000_000:
        ek = "inde"                                 # bin
    else:
        ek = "unda"                                 # milyon
    return f"{n}'{ek}"


def _tl(v: float) -> str:
    """Yorum metni için kısa TL. (fiyat.py'ye bağımlılık yaratmamak için
    burada minimal tutuldu — analiz katmanı bağımsız kalsın.)"""
    return f"{v:,.0f}".replace(",", ".") + " TL"


def fiyat_baglami(okumalar: list[Okuma], guncel: float,
                  bugun: date | None = None) -> Baglam | None:
    """Ana giriş noktası. Yeterli veri yoksa None döner — yanıltıcı bağlam
    sunmaktansa hiç sunmamak doğrudur."""
    if not okumalar or not guncel or guncel <= 0:
        return None

    bugun = bugun or tr_bugun()
    gunluk = gunluk_minimumlar(okumalar)
    doksan = _pencere(gunluk, PENCERE_GUN, bugun)
    if len(doksan) < MIN_GUN:
        return None
    pencere_gunleri = [g for g in gunluk
                       if bugun - timedelta(days=PENCERE_GUN) < g <= bugun]
    kapsam_gun = (bugun - min(pencere_gunleri)).days + 1

    dip90 = min(doksan)
    medyan90 = statistics.median(doksan)

    # Fiyat pencere boyunca (güncel dahil) yok denecek kadar dar bir bantta
    # mı kaldı? Öyleyse "dip" de "en ucuz gün" de anlamsızdır.
    sabit = max(*doksan, guncel) < min(*doksan, guncel) * SABIT_ARALIK_ESIGI

    # Yüzdelik: 90 günün yüzde kaçında bugünkünden PAHALIYDI?
    # Yüksek değer = bugün ucuz bir gün. Eşit günler pahalı sayılır (bugünkü
    # okumanın kendisi de pencerede olduğundan, dipteki fiyat %100 çıksın).
    # Sabit fiyatta bu kural her günü "pahalı" sayıp %100 verirdi; orada
    # eşit günler yarım sayılır (orta sıra) — sabit fiyat %50, yani nötr.
    pahali = sum(1 for v in doksan if v > guncel)
    esit = sum(1 for v in doksan if v == guncel)
    pay = pahali + (esit / 2 if sabit else esit)
    yuzdelik = round(pay / len(doksan) * 100)

    tum_dip_gun = min(gunluk, key=lambda g: gunluk[g])

    if guncel <= dip90 * DIP_TOLERANS and not sabit:
        sinyal, etiket = "dip", "dip bölgesi"
    elif guncel <= medyan90:
        sinyal, etiket = "ucuz", "ortalamanın altı"
    else:
        sinyal, etiket = "pahali", "pahalı dönem"

    yon, guc = trend(gunluk, bugun)

    return Baglam(
        sinyal=sinyal,
        etiket=etiket,
        dip90=dip90,
        medyan90=medyan90,
        yuzdelik=yuzdelik,
        tum_zamanlar_dibi=gunluk[tum_dip_gun],
        tum_zamanlar_dibi_tarih=tum_dip_gun,
        gun_sayisi=len(doksan),
        sahte_indirim=sahte_indirim_mi(guncel, gunluk, bugun),
        trend_yonu=yon,
        trend_gucu=guc,
        en_dusuk_gun=en_dusuk_sure(okumalar, guncel, bugun),
        seyrek=_uzun_bosluk_var_mi(pencere_gunleri, bugun),
        kapsam_gun=kapsam_gun,
    )


def dip_kirildi_mi(okumalar: list[Okuma], guncel: float, gun: int = 30,
                   bugun: date | None = None) -> tuple[bool, float | None, int]:
    """Hedef fiyata inmese bile haber değeri olan olay: 'son N günün dibi'.

    BUGÜNÜ HARİÇ TUTAR — bugünkü okuma dibin kendisi olduğu için, dahil
    edilirse hiçbir zaman kırılmış sayılmaz.

    Dönüş: (kırıldı_mı, önceki_dip, kaç_günlük_veri)
    """
    bugun = bugun or tr_bugun()
    gunluk = gunluk_minimumlar(okumalar)
    gunluk.pop(bugun, None)

    onceki = _pencere(gunluk, gun, bugun)
    if not onceki:
        return False, None, 0

    dip = min(onceki)
    return (guncel < dip), dip, len(onceki)
