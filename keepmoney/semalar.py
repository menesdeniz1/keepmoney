"""API şemaları (Pydantic v2).

ORM modellerinden AYRI tutulur. Sebep: veritabanı şeması iç mesele, API
sözleşmesi dış mesele. `Watch.son_bildirim_ts` gibi iç alanlar dışarı
sızmamalı; `yorum` gibi hesaplanan alanlar DB'de olmadığı halde dışarı
verilmeli. İkisini tek sınıfa bindirmek, zamanla ya API'yi ya şemayı rehin alır.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    HttpUrl,
    StringConstraints,
    field_validator,
)

from .guvenlik import INT4_UST, MAKS_PAROLA_BAYT
from .models import PARA_UST_SINIR

# ── İstek boyut sınırları ─────────────────────────────────────────
# Sınırsız alan, tek istekte megabaytlarca veri yazma girişimine açık
# kapıdır (ÖLÇÜLDÜ: 1 MB'lık `sablon` kabul ediliyordu).
#
# Şablon anahtarları kısa tanımlayıcılar (arayuz/src/yardimcilar/
# setSablonlari.ts: `pc_toplama`, `ev_kurulumu`); 64 bol bol yeter.
MAKS_SABLON_UZUNLUGU = 64
# Bir izlemenin üye olacağı set sayısı. Kullanıcı başına set limiti yok;
# 100 gerçekçi her kullanımın çok üstünde, tek istekte binlerce üyelik
# satırı yazılmasının ise önünde.
MAKS_SET_IDLER = 100
#
# Kimlikler (yol, sorgu, gövde): id sütunları PostgreSQL'de int4. Sınırsız
# `int`, 2**31'i aşan değerde sürücüde taşma (OverflowError / DataError →
# 500) üretiyordu; burada 422 ile reddedilir. `Kimlik` yol/sorgu/gövdede
# ortak; `Kayma` (offset) 0'dan başlar.
Kimlik = Annotated[int, Field(ge=1, le=INT4_UST)]
Kayma = Annotated[int, Field(ge=0, le=INT4_UST)]
# Boşluk kırpılır, sonra boş olamaz: "   " adlı set kabul ediliyordu.
KirpilmisAd = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=60)]
# Para alt sınırı bir kuruş: `gt=0`, 0.001'i kabul edip sütunda 0.0'a
# yuvarlatıyordu (hedef "0" olarak saklanıyordu).
PARA_ALT_SINIR = 0.01
#
# Fiyat/bütçe alanlarında `allow_inf_nan=False`: Python'un JSON çözücüsü
# `Infinity`/`NaN` kabul ediyor ve `gt=0` sonsuzu durdurmuyor (ÖLÇÜLDÜ:
# PATCH hedef_fiyat=Infinity → 200). Sonsuz hedef "her fiyat hedefte"
# demek; NaN her karşılaştırmada False döner.
#
# Aynı alanlarda `le=PARA_UST_SINIR`: sütun PostgreSQL'de NUMERIC(12,2)
# (models.Para); sığmayan değer veritabanında "numeric field overflow" ile
# 500 dönüyordu, burada 422 ile reddedilir. Servis katmanı da aynı sınırı
# uygular (servisler/izleme.py) — bot ve CLI bu şemadan geçmiyor.

# ─────────────────────────── Kimlik ───────────────────────────


def _parola_bayt_siniri(parola: str) -> str:
    """Yeni parola belirleyen şemalar için BAYT sınırı.

    `max_length` KARAKTER sayar, bcrypt BAYT: 40 'ş' (80 bayt) karakter
    sınırından geçip `parola_hashle`de `ParolaCokUzun` fırlatıyor ve 500
    dönüyordu. Burada 422 ile reddedilir.
    """
    if len(parola.encode("utf-8")) > MAKS_PAROLA_BAYT:
        raise ValueError(
            f"Parola en fazla {MAKS_PAROLA_BAYT} bayt olabilir; Türkçe "
            "karakterler (ç, ğ, ı, ö, ş, ü) 2 bayt sayılır. Daha kısa bir "
            "parola seç.")
    return parola


class KayitIstegi(BaseModel):
    eposta: EmailStr
    # Üst sınır bcrypt'in 72 baytlık sessiz kesme davranışı yüzünden;
    # alt sınır asgari makullük. `max_length` karakter sayar — asıl bayt
    # sınırını doğrulayıcı uygular.
    parola: str = Field(min_length=8, max_length=72)

    _parola_bayt = field_validator("parola")(_parola_bayt_siniri)


class GirisIstegi(BaseModel):
    eposta: EmailStr
    parola: str = Field(max_length=72)


class TokenYaniti(BaseModel):
    erisim_tokeni: str
    tur: str = "bearer"


class KullaniciYaniti(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    eposta: str = Field(validation_alias="email")
    telegram_bagli: bool = False
    eposta_dogrulandi: bool = False
    created_at: datetime


class ParolaSifirlamaIstegi(BaseModel):
    eposta: EmailStr


class ParolaSifirlamaUygulaIstegi(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    parola: str = Field(min_length=8, max_length=72)

    _parola_bayt = field_validator("parola")(_parola_bayt_siniri)


class TokenIstegi(BaseModel):
    """E-posta doğrulama bağlantısındaki token."""
    token: str = Field(min_length=16, max_length=200)


class HesapSilmeIstegi(BaseModel):
    """Yıkıcı işlem — parola YENİDEN sorulur.

    Oturumu çalınmış birinin hesabı silmesini zorlaştırır ve kullanıcının
    niyetini teyit eder.
    """
    parola: str = Field(max_length=72)


class TelegramBaglamaYaniti(BaseModel):
    """Kullanıcıya verilen deep-link. Chat ID elle girilmez."""
    baglanti: str
    gecerlilik_dk: int


# ─────────────────────────── Ürün ───────────────────────────


class KaynakYaniti(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str
    host: str
    satici: str | None = None
    son_fiyat: float | None = None
    durum: str
    son_kontrol: datetime | None = None
    # Mağazaya gidiş linki. Ortaklık etiketi SAKLANAN url'ye değil buraya
    # eklenir (bkz. affiliate.py). `ortaklik` bayrağı arayüzde açıkça
    # gösterilir — gizli komisyon, fiyat tavsiyesi veren bir üründe güveni
    # tümden bitirir.
    cikis_url: str = ""
    ortaklik: bool = False

    # Pazar derinliği — yalnızca toplayıcı kaynaklarda dolu. Kullanıcıya
    # gösterilmesi kararın BAĞLAMIDIR: "en ucuz 4.000, ikincisi 52.000"
    # tablosu, o fiyata neden temkinli yaklaşıldığını tek bakışta anlatır.
    satici_sayisi: int | None = None
    ikinci_fiyat: float | None = None
    # F6 — 2. fiyatın bu kaynağın en ucuzuna göre farkı (%, bir ondalık) ve
    # tek satıcı notu (fark > %10). Kural `karar.tek_saticiya_bagli`;
    # arayüz yeniden hesaplamaz.
    ikinci_fark_yuzde: float | None = None
    tek_satici_notu: bool = False
    # T4 — F6'nın güçlü uyarısı: ikinci en ucuz, en ucuzun 1,5 katından
    # fazla (`karar.ikinci_orantisiz_mi`, bot kartıyla aynı). Doğruyken
    # arayüz %10 notunu ayrıca yazmaz; arayüz eşiği yeniden hesaplamaz.
    tek_satici_belirgin_ucuz: bool = False

    # F7 — kural sağlığı (hesap `servisler/urun.py::kaynak_sagligi`). `guven`
    # yalnızca durum OK/BEKLEMEDE iken dolu; `onaylanabilir` = işaretli
    # (okuma yöntemi düştü ya da ürün değişmiş olabilir), `saglik-onayla`
    # ucu kaldırır. Arayüz yeniden hesaplamaz.
    guven: str | None = None
    guven_metni: str | None = None
    guven_zayif: bool = False
    guven_dustu: bool = False
    guven_referans: str | None = None
    urun_degismis_olabilir: bool = False
    baslik_referans: str | None = None
    son_baslik: str | None = None
    onaylanabilir: bool = False
    saglik_notu: str | None = None


class KaynakOnerisi(BaseModel):
    """Toplayıcı aramasından çıkan aday. HİÇBİR ŞEYE YAZILMAZ.

    Kullanıcı bir adayı seçene kadar sistem hiçbir bağ kurmaz. Otomatik
    eşleştirme bilinçli olarak yok: benzer adlı iki ürünün fiyatını
    karıştırmak, grafiğe işleyen ve geri alınamayan bir veri hatasıdır.
    """
    ad: str
    url: str


class KaynakEkleIstegi(BaseModel):
    """Kullanıcının onayladığı kaynak. `url` doğrulanır, SSRF kapısından
    servis katmanında ayrıca geçer."""
    url: HttpUrl


class FiyatNoktasi(BaseModel):
    """Grafik verisi — gün başına tek nokta (bkz. MIMARI K4)."""
    gun: date
    # BACKLOG B4 — `None` = o gün stokta yoktu (`stokta=False` ile birlikte
    # gelir); istemci çizgiyi bu noktada KESER (connectNulls=false).
    fiyat: float | None
    stokta: bool = True
    # T4 — o günün fiyatının ürünün canlı bağlamındaki medyana
    # (`UrunDetay.baglam.medyan90`) göre farkı (%, yuvarlanmamış; kural
    # `analiz.medyan_farki_yuzde`). Bağlam/fiyat yoksa ya da medyan 0 ise None.
    medyan_farki_yuzde: float | None = None


class BaglamYaniti(BaseModel):
    """'Bu iyi bir fiyat mı?' — Keepa'nın karşılığı olan katman."""
    sinyal: Literal["dip", "ucuz", "pahali"]
    emoji: str
    yorum: str                        # kullanıcıya gösterilecek İNSAN CÜMLESİ
    dip90: float
    medyan90: float
    yuzdelik: int
    tum_zamanlar_dibi: float
    tum_zamanlar_dibi_tarih: date
    en_dusuk_gun: int
    gun_sayisi: int
    sahte_indirim: bool
    trend_yonu: Literal["dusuyor", "yukseliyor", "sabit"]
    iyi_firsat: bool


# T2 — `servisler/urun.py::FIYAT_DURUMU_METNI` anahtarları (eşitlik testle).
FiyatDurumu = Literal["bekliyor", "stokta_yok", "engelli", "olu", "hata", "eski",
                      "bilinmiyor"]


class UrunOzet(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ad: str
    kategori: str | None = None
    guncel_fiyat: float | None = None
    guncel_satici: str | None = None
    puan: float | None = None
    yorum_sayisi: int | None = None
    son_kontrol: datetime | None = None
    # BACKLOG A4: liste ucu artık sinyali DÖNDÜRÜYOR — ek sorgu YOK, hepsi
    # `Product` sütunu (A1) ve `Watch.product` zaten `selectinload` ile
    # yükleniyor (bkz. servisler/izleme.py::izlemeler). `UrunDetay.baglam`
    # (aşağıda) canlı hesaplanmaya devam ediyor; ikisi arasında bir tarama
    # turu kadar fark olabilir — kart saklanan değeri, detay sayfası anlık
    # hesabı gösterir, bu kabul edilebilir (bkz. A2).
    sinyal: str | None = None
    dip90: float | None = None
    medyan90: float | None = None
    yuzdelik: int | None = None
    gecmis_gun: int | None = None
    # B1 — fiyatın GERÇEK yaşı. `son_kontrol` fiyat okunmasa da yenilenir;
    # `fiyat_ts` fiyatlı son okumanın zamanıdır (sütun değil, servis
    # türetir: bkz. servisler/urun.py::fiyat_yasini_isle). `fiyat_bayat_gun`
    # "N gün önceki fiyat" metnindeki N — fiyatın okunduğu ANDAN bu yana
    # geçen tam 24 saatlik dilim sayısı: 24 saatten yeniyse None, 24–48 saat
    # 1 (son kontrol günü karara girmez). Yüzler kuralı yeniden hesaplamaz.
    fiyat_ts: datetime | None = None
    fiyat_bayat_gun: int | None = None
    # T2 — metinler serviste üretilir, yüzler (web, CLI, bot) aynen gösterir.
    # `fiyat_yasi_metni`: "N gün önceki fiyat" ya da None.
    fiyat_yasi_metni: str | None = None
    # F3 — fiyatlı son okuma `FIYAT_ESKI_GUN` günden eski mi
    # (`urun.fiyat_eski_mi`). None: yaş bu yolda hesaplanmadı.
    fiyat_eski: bool | None = None
    # Fiyat yok ya da kullanılamıyorsa NEDENİ (`urun.fiyat_durumu`); fiyat
    # kullanılabilirse None. Metin `urun.FIYAT_DURUMU_METNI`.
    fiyat_durumu: FiyatDurumu | None = None
    fiyat_durumu_metni: str | None = None
    # T4 — arayüzün eskiden kendisi hesapladığı kurallar
    # (`servisler/urun.py::ozet_alanlarini_yaz`); yüzler yeniden hesaplamaz.
    # Güncel fiyatın 90 günlük medyana göre farkı (%, yuvarlanmamış); fiyat
    # ya da medyan yoksa, medyan 0 ise None.
    medyan_farki_yuzde: float | None = None
    # Yüzde düşüş uyarısı için yeterli okuma günü var mı
    # (`analiz.UYARI_EN_AZ_GUN`) ve eşiğe kalan gün (gün sayısı yoksa None).
    yuzde_uyarisi_kullanilabilir: bool = False
    yuzde_uyarisi_kalan_gun: int | None = None
    # Fırsatlar listesinin varsayılan eşiğine kalan gün
    # (`izleme.FIRSAT_VARSAYILAN_EN_AZ_GUN`); None: hesaplanmadı.
    firsat_icin_kalan_gun: int | None = None


class KaynakSerisi(BaseModel):
    """BACKLOG B2 — geçmişi kaynak bazında böler: grafikte mağaza başına
    ayrı çizgi çizilebilsin diye `PriceReading.source_id` zaten yazılıyordu
    (models.py yorumu) ama bu niyet hiç ürüne çıkmamıştı."""
    kaynak_id: int
    host: str
    noktalar: list[FiyatNoktasi]


class UrunDetay(UrunOzet):
    kaynaklar: list[KaynakYaniti] = []
    gecmis: list[FiyatNoktasi] = []          # KALIYOR — kıvılcım ve varsayılan görünüm bunu kullanıyor
    # Tek kaynaklı üründe boş döner (bkz. servisler/urun.py::kaynak_serileri)
    # — istemci fazladan bir "mağazalara ayır" düğmesi göstermemeli (B3).
    seriler: list[KaynakSerisi] = []
    baglam: BaglamYaniti | None = None
    # F7 — fiyatı veren kaynağın sağlık cümlesi (`urun_svc.urun_saglik_notu`).
    saglik_notu: str | None = None


# ─────────────────────────── İzleme ───────────────────────────


class IzlemeEkleIstegi(BaseModel):
    """Kullanıcı sadece linki yapıştırır; ad/kategori sayfadan çıkarılır."""
    url: HttpUrl
    hedef_fiyat: float | None = Field(default=None, ge=PARA_ALT_SINIR, le=PARA_UST_SINIR,
                                      allow_inf_nan=False)
    acil_fiyat: float | None = Field(default=None, ge=PARA_ALT_SINIR, le=PARA_UST_SINIR,
                                     allow_inf_nan=False)
    # Bir ürün BİRDEN ÇOK sette olabilir (bkz. models.set_uyeleri).
    set_idler: list[Kimlik] | None = Field(default=None, max_length=MAKS_SET_IDLER)


class IzlemeGuncelleIstegi(BaseModel):
    hedef_fiyat: float | None = Field(default=None, ge=PARA_ALT_SINIR, le=PARA_UST_SINIR,
                                      allow_inf_nan=False)
    acil_fiyat: float | None = Field(default=None, ge=PARA_ALT_SINIR, le=PARA_UST_SINIR,
                                     allow_inf_nan=False)
    aktif: bool | None = None
    kilitli: bool | None = None
    kilitli_fiyat: float | None = Field(default=None, ge=0, le=PARA_UST_SINIR,
                                        allow_inf_nan=False)
    # F5 — elle girilen ek maliyet (kargo vb.). 0 reddedilir; kaldırmak için
    # `null` (servis `_degerleri_dogrula` ile aynı sınırlar).
    ek_maliyet: float | None = Field(default=None, ge=PARA_ALT_SINIR, le=PARA_UST_SINIR,
                                     allow_inf_nan=False)
    # PATCH semantiği: anahtarın VARLIĞI "üyelikleri şu listeye eşitle"
    # demek. Boş liste "hiçbir sette olmasın" — silme değil, tanım.
    set_idler: list[Kimlik] | None = Field(default=None, max_length=MAKS_SET_IDLER)
    sustur_gun: int | None = Field(default=None, ge=0, le=365)
    # BACKLOG E1/E3 — worker.py'nin yüzde kuralı (E2) 1-90 aralığını kabul
    # ediyor; sınırlar orayla EŞLEŞMELİ.
    dusus_yuzdesi: int | None = Field(default=None, ge=1, le=90)
    # `0` = "hiç" (bir daha yeniden kurma) — `sustur_gun`daki "0 = kaldır"
    # ile AYNI sentinel deseni.
    yeniden_kur_gun: int | None = Field(default=None, ge=0, le=365)
    # BACKLOG E4 — "tek tıkla şimdi yeniden kur". `sustur_gun` gibi bir
    # KOMUT, ham sütun DEĞİL: `son_bildirim_ts`/`son_bildirim_fiyat`i
    # doğrudan PATCH edilebilir kılmak yerine (iç muhasebe alanları,
    # kullanıcının serbestçe yazabileceği bir şey değil) niyeti taşıyan
    # tek bir bayrak.
    yeniden_kur: bool | None = None


class AldimIstegi(BaseModel):
    """E1 — "Aldım". `fiyat` verilmezse servis güncel fiyatı kullanır;
    sınırlar `IzlemeGuncelleIstegi.kilitli_fiyat` ile aynı."""
    fiyat: float | None = Field(default=None, ge=0, le=PARA_UST_SINIR,
                                allow_inf_nan=False)


class IzlemeYaniti(BaseModel):
    # populate_by_name: ORM nesnesi (`Watch.product`) de, servis sözlüğü
    # (`{"urun": ...}`) de aynı şemaya doğrulanabilsin.
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    hedef_fiyat: float | None = None
    acil_fiyat: float | None = None
    aktif: bool
    kilitli: bool
    kilitli_fiyat: float | None = None
    sustur_bitis: datetime | None = None
    set_idler: list[int] = Field(default_factory=list)
    dusus_yuzdesi: int | None = None
    yeniden_kur_gun: int | None = None
    # Kontrol noktası 2 — ETKİN yeniden kurma süresi (gün): `yeniden_kur_gun`
    # varsa o (0 = "hiç"), yoksa `analiz.YENIDEN_KUR_VARSAYILAN_GUN`
    # (`analiz.yeniden_kur_etkin_gun`; uyarı freni de aynı yardımcıyı
    # kullanır). Arayüz varsayılanı tutmaz. VARSAYILANI YOK (`hedefte` gibi).
    yeniden_kur_etkin_gun: int
    # BACKLOG E4 — arayüzün "N gün sonra yeniden uyarır" hesabı için.
    # Salt okunur: PATCH'te YOK, yalnızca `yeniden_kur: true` komutuyla
    # sıfırlanır (bkz. `IzlemeGuncelleIstegi`).
    son_bildirim_ts: datetime | None = None
    # F3 — "hedefte" kararı serviste (`servisler/izleme.py::hedef_durumu`):
    # hedef var, fiyat var, fiyat ≤ hedef VE fiyat 7 günden eski değil. Yüzler
    # kendi karşılaştırmasını yapmaz. VARSAYILANI YOK: servis doldurmadan
    # doğrulanan yanıt sessizce "hedefte değil" demesin, hata versin.
    hedefte: bool
    # Fiyat hedefin altında ama eski olduğu için hedefte SAYILMADI — yüzler
    # nedenini göstersin diye ("fiyat eski").
    eski_fiyatla_hedef_alti: bool = False
    # E1 — "Aldım" zamanı (naive UTC); kilitsizken ve E1 göçünden önce
    # kilitlenenlerde boş. Salt okunur: yalnızca `aldim`/`vazgec` yazar.
    kilit_ts: datetime | None = None
    # F5 — elle girilen ek maliyet (kargo vb.); yoksa None.
    ek_maliyet: float | None = None
    # Ürün fiyatı + ek maliyet (`izleme.etkin_fiyat`) — hedef/acil kararı
    # bununla. VARSAYILANI YOK (F3'ün `hedefte`si gibi): servis doldurmadan
    # doğrulanan yanıt hata versin, sessizce None demesin.
    etkin_fiyat: float | None
    # Bulgu 6 — izleme düzeyinde GÖSTERİLECEK fiyat durumu metni
    # (`servisler/izleme.py::fiyat_durumu_gosterim`): hedef satırı zaten
    # "fiyat eski" diyorsa None, aksi hâlde `urun.fiyat_durumu_metni`. Web,
    # CLI ve bot bunu aynen yazar. VARSAYILANI YOK (`hedefte` gibi).
    fiyat_durumu_gosterim: str | None
    # Kontrol noktası 2 — "fiyat eski" rozetinin açıklaması, eşik sayısıyla
    # (`servisler/izleme.py::eski_fiyat_aciklamasi`); hedef satırı "fiyat
    # eski" demiyorsa None. Arayüz eşiği kendisi yazmaz. VARSAYILANI YOK.
    eski_fiyat_aciklamasi: str | None
    urun: UrunOzet = Field(validation_alias=AliasChoices("urun", "product"))


class IzlemeDetay(IzlemeYaniti):
    urun: UrunDetay = Field(validation_alias=AliasChoices("urun", "product"))
    # E1 — alım sonrası uyarı penceresinin bitişi; uyarı artık mümkün
    # değilse None (`servisler/izleme.py::alim_sonrasi_bitisi`). VARSAYILANSIZ,
    # bilinçli: detay sözlüğü elle kuruluyor ve unutulan alan sessizce None'a
    # düşüp "haber verilmez" yanlışını göstermesin, doğrulama hatası versin.
    alim_sonrasi_bitis: datetime | None


# ─────────────────────────── Set ───────────────────────────


class SetIstegi(BaseModel):
    ad: KirpilmisAd
    hedef_butce: float | None = Field(default=None, ge=PARA_ALT_SINIR, le=PARA_UST_SINIR,
                                      allow_inf_nan=False)
    sablon: str | None = Field(default=None, max_length=MAKS_SABLON_UZUNLUGU)


class UyelikIstegi(BaseModel):
    """Sete toplu ürün ekleme. Üst sınır var: sınırsız liste, tek istekte
    binlerce satır yazma girişimine açık kapı bırakır."""
    izleme_idler: list[Kimlik] = Field(min_length=1, max_length=200)


class UyelikSonucu(BaseModel):
    """Kısmi başarı sonucu.

    `atlandi` yalnızca sayı değil SEBEP taşır ("zaten_uye" / "bulunamadi"):
    kullanıcı hangi ürünün neden alınmadığını görmeden düzeltemez (K56).
    """
    eklendi: list[int]
    atlandi: list[dict]


class SetGuncelleIstegi(BaseModel):
    """Kısmi güncelleme — TÜM alanlar isteğe bağlı.

    PATCH ucu bir dönem `SetIstegi`yi yeniden kullanıyordu; orada `ad`
    zorunlu olduğu için "sadece bütçeyi değiştir" isteği 422 dönüyordu.
    Oluşturma ile güncellemenin sözleşmesi aynı değildir.
    """
    ad: KirpilmisAd | None = None
    hedef_butce: float | None = Field(default=None, ge=PARA_ALT_SINIR, le=PARA_UST_SINIR,
                                      allow_inf_nan=False)
    sablon: str | None = Field(default=None, max_length=MAKS_SABLON_UZUNLUGU)


# T3 — set üyesinin toplama girmeme sebebi (`setler._uye_fiyati_ve_sebebi`);
# metni `setler.DISARIDA_METNI`. Toplama giren üyede None.
DisaridaSebebi = Literal["eski_fiyat", "fiyat_yok", "satin_alinamaz", "duraklatildi"]


class SetUyesi(BaseModel):
    """Setin içindeki bir ürün — listede göstermeye yetecek kadarı."""
    izleme_id: int
    ad: str
    fiyat: float | None = None
    # F5 — `fiyat`a eklenmiş tutar; kilitli üyede None.
    ek_maliyet: float | None = None
    kilitli: bool = False
    # BACKLOG F1: üye satırına sinyal rozeti (A6) — `Product` sütunu, ek
    # sorgu yok (bkz. UrunOzet'teki aynı gerekçe, `_UYELERLE` zaten
    # `Watch.product`u yüklüyor).
    sinyal: str | None = None
    yuzdelik: int | None = None
    gecmis_gun: int | None = None
    # BACKLOG F4: şablon kontrol listesi mağazadan çıkarılan `kategori`
    # metniyle eşleştiriyor — `Product` sütunu, ek sorgu yok.
    kategori: str | None = None
    # T3 — `fiyat` görünse de toplama sayılmayabilir (eski fiyat, satın
    # alınamıyor). Üçü de `setler.uye_fiyati` kuralından; metin servisten.
    toplama_girer: bool = False
    disarida_sebebi: DisaridaSebebi | None = None
    disarida_metni: str | None = None


class SetYaniti(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ad: str
    hedef_butce: float | None = None
    # BACKLOG F4: `WatchSet.sablon` sütunu YAZILIYORDU (`SetIstegi.sablon`)
    # ama hiçbir yanıt şeması bunu GERİ DÖNDÜRMÜYORDU — A7/E4 sınıfı hata:
    # kaydedilen değer sessizce None'a düşüyordu, arayüz seçileni bir daha
    # hiç göremiyordu.
    sablon: str | None = None
    # Hesaplanan alanlar — DB'de yok, API sözleşmesinde var
    toplam: float = 0.0
    eksik_uye: int = 0
    # Bulgu 4 — set kartı başlığının toplama girmeyen üye özeti
    # (`servisler/setler.py::disarida_ozeti`, üyelerin `disarida_sebebi`
    # dökümünden): "1 üyenin fiyatı eski, toplama girmiyor" ya da "3 üye
    # toplama girmiyor: 1 fiyat yok, 2 fiyat eski"; eksik yoksa None.
    disarida_ozeti: str | None = None
    hedefte: bool = False
    uye_sayisi: int = 0
    # ÜYELER DE DÖNER: set kartı yalnızca "3 ürün" yazıyordu, içinde ne
    # olduğu hiç görünmüyordu — bütçe takibi yapılan bir listede neyin
    # toplandığını göstermemek eksikti. Ek sorgu maliyeti YOK: üyeler
    # `_UYELERLE` ile zaten yükleniyor.
    uyeler: list[SetUyesi] = Field(default_factory=list)


class SetGecmisNoktasi(BaseModel):
    """BACKLOG F2 — set toplamının bir günkü değeri.

    `eksik=True` ⟺ `toplam=None`: o gün en az bir üyenin fiyatı bilinmiyor.
    Kısmi toplamı sayı olarak dönmek arayüzün bunu yanlışlıkla çizmesine
    yol açardı — "eksik" gün, "ucuz" gün değildir.
    """
    gun: date
    toplam: float | None = None
    eksik: bool = False


class KarsilastirmaSatiri(BaseModel):
    """B3 — karşılaştırma tablosunun bir adayı.

    Alanların TAMAMI `servisler/setler.py::karsilastir` çıktısıdır; burada
    hiçbir şey hesaplanmaz. `fiyat` None ise `fiyat_yok_sebebi` kaynak durum
    kodudur, ürünü olmayan üyede o da None olur; gösterilecek metin
    `fiyat_durumu_metni` (T2, servisten).
    """
    izleme_id: int
    urun_id: int | None = None
    ad: str
    kategori: str | None = None
    kilitli: bool = False
    aktif: bool = True
    fiyat: float | None = None
    # F5 — sıra ve hedefe uzaklık bununla (ek maliyet dahil); kilitlide
    # ödenen. `fiyat` mağaza fiyatı kalır (pazar alanlarıyla aynı birim).
    etkin_fiyat: float | None = None
    ek_maliyet: float | None = None
    toplama_girer: bool = False
    # T3 — toplama girmeyen satırda neden (`SetUyesi` ile aynı alanlar).
    # K79: `hedefte` bundan etkilenmez; sebep onun yanında gösterilir.
    disarida_sebebi: DisaridaSebebi | None = None
    disarida_metni: str | None = None
    satici: str | None = None
    kaynak_durumu: str | None = None
    fiyat_yok_sebebi: str | None = None
    # T2 — `fiyat_yok_sebebi`nin tek kaynaklı kodu ve metni
    # (`setler._fiyat_durumu`): kilitsiz satırda ürünün `fiyat_durumu`.
    fiyat_durumu: FiyatDurumu | None = None
    fiyat_durumu_metni: str | None = None
    satici_sayisi: int | None = None
    ikinci_fiyat: float | None = None
    ikinci_fark_yuzde: float | None = None
    tek_satici_notu: bool = False                # F6, `urun_svc.pazar_ozeti`
    hedef_fiyat: float | None = None
    hedefe_uzaklik_tl: float | None = None
    hedefe_uzaklik_yuzde: float | None = None
    # F3 — kilitsiz üyede `izleme.hedef_durumu` (eski fiyat hedefte değil);
    # kilitli üyede bugünkü gibi ödenen fiyat ≤ hedef.
    hedefte: bool = False
    eski_fiyatla_hedef_alti: bool = False
    fiyat_ts: datetime | None = None
    fiyat_bayat_gun: int | None = None
    fiyat_yasi_metni: str | None = None
    son_kontrol: datetime | None = None
    puan: float | None = None
    yorum_sayisi: int | None = None
    sinyal: str | None = None
    yuzdelik: int | None = None
    gecmis_gun: int | None = None


class KarsilastirmaYaniti(BaseModel):
    """B3 — `GET /api/setler/{id}/karsilastir`. `uyeler` servisin sırasıyla
    gelir: fiyatlılar artan fiyatla, fiyatsızlar sonda."""
    id: int
    ad: str
    hedef_butce: float | None = None
    uye_sayisi: int = 0
    uyeler: list[KarsilastirmaSatiri] = Field(default_factory=list)


# ─────────────────────────── Uyarı ───────────────────────────

# BACKLOG G2: `?tur=` süzgeci — `Literal` olarak tiplemek FastAPI'ye
# geçersiz değerde OTOMATİK 422 döndürtür, elle bir if/raise gerekmez
# (bkz. models.py::Alert.tur'daki AYNI yedi değer).
UyariTuru = Literal["HEDEF", "YUZDE", "DIP", "SAHTE_INDIRIM", "SET_HEDEF", "KAYNAK_BOZUK",
                    "ALIM_SONRASI"]


class UyariYaniti(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tur: UyariTuru
    baslik: str
    mesaj: str
    okundu: bool
    created_at: datetime
    watch_id: int | None = None
    # BACKLOG G3 — "Mağazaya git": o an EN UCUZ kaynağın çıkış linki
    # (bkz. servisler/urun.py::en_ucuz_magaza_url). İzleme silinmişse ya da
    # hiçbir kaynak şu an okunabilir durumda değilse `None` — düğme o zaman
    # gösterilmez.
    magaza_url: str | None = None


# ─────────────────────────── Sistem ───────────────────────────


class HesapOzeti(BaseModel):
    """İstekte bulunanın hesap özeti (T1) — `servisler/ozet.py::hesap_ozeti`.

    Alan tanımları servisin belgesinde (`izlemelerden_ozet`); CLI `durum
    --json`daki `hesap_ozeti` ve bot `/durum` aynı sözlüğü gösterir. Arayüz
    karşılığı `arayuz/src/api/tipler.ts::HesapOzeti`.
    """

    izlenen: int
    aktif: int
    duraklatilmis: int
    alinmis: int
    hedefte: int
    fiyatsiz: int
    fiyati_eski: int
    liste_toplami: float
    toplama_giren: int
    disarida_kalan: int
    disarida_duraklatilmis: int
    disarida_alinmis: int
    disarida_fiyatsiz: int
    disarida_fiyati_eski: int


class SistemOzeti(BaseModel):
    """`GET /api/sistem/ozet` — tarama kapsamı ve fiyat tazeliği (B1).

    Alan SIRASI rotanın bugüne kadar döndüğü sözlükle aynı (önce
    `tazelik_ozeti`, sonra sayımlar): model eklenince JSON gövdesi bayt
    bayt değişmesin. Arayüz karşılığı `arayuz/src/api/tipler.ts::SistemOzeti`.
    """

    # Kurulumdaki fiyatlı son okumanın zamanı (naive UTC); hiç yoksa None.
    son_basarili_okuma: datetime | None
    # İstekte bulunanın izlediği, fiyatı olan ürünlerden fiyatı
    # `FIYAT_ESKI_GUN` günden eski olanlar. Rota her zaman bir kullanıcıyla
    # çağırır; `tazelik_ozeti`nin None dalı (CLI, hesap yok) buraya gelmez.
    fiyati_eski_urun: int
    toplam_urun: int
    # Son 24 saatte başarılı okuması olmayan, aktif izlemesi olan ürün
    # (kurulum geneli; zamanlayıcının `bayat_urun` ölçümüyle aynı fonksiyon).
    bayat_urun: int
    # T1 — panel kutusu: izleme sayıları ve liste toplamı (yeni alan sonda).
    hesap: HesapOzeti
    # Kontrol noktası 2 — "fiyatı eski" eşiği (`urun.FIYAT_ESKI_GUN`): arayüz
    # "N günden eski" metnindeki N'yi buradan alır.
    fiyat_eski_gun: int
    # Tarayıcı (zamanlayıcı) şu an çalışıyor mu (`tarama.tarayici_durumu`,
    # nabız); durum okunamazsa None (`ozet.tarayici_calisiyor_mu`).
    tarayici_calisiyor: bool | None
