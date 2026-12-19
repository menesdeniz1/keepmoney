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
    AfterValidator,
    AliasChoices,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    HttpUrl,
    field_validator,
)

from .guvenlik import MAKS_PAROLA_BAYT

# ─────────────────────────── Kimlik ───────────────────────────


def _parola_bayt_siniri(parola: str) -> str:
    # bcrypt'in sınırı BAYT; `max_length` ise KARAKTER sayar. Türkçe harfler
    # (ğ, ş, ı, ö, ü, ç) UTF-8'de 2 bayt olduğundan 40 tane "ğ" karakter
    # sınırından geçip hash aşamasında patlıyor ve kullanıcı 500 alıyordu.
    # Sınır burada, girdinin doğrulandığı yerde ölçülürse cevap 422 olur.
    if len(parola.encode("utf-8")) > MAKS_PAROLA_BAYT:
        raise ValueError(
            f"Parola en fazla {MAKS_PAROLA_BAYT} bayt olabilir. Türkçe harfler "
            f"(ğ, ü, ş, ı, ö, ç) ikişer bayt sayılır; daha kısa bir parola seç.")
    return parola


# YENİ parola belirleyen uçlar (kayıt, sıfırlama) için. `max_length` bayt
# sınırının zaten ima ettiği karakter üst sınırıdır; OpenAPI'de görünsün ve
# aşırı uzun girdi UTF-8'e çevrilmeden elensin diye duruyor.
YeniParola = Annotated[
    str,
    Field(min_length=8, max_length=MAKS_PAROLA_BAYT),
    AfterValidator(_parola_bayt_siniri),
]


class KayitIstegi(BaseModel):
    eposta: EmailStr
    # Üst sınır bcrypt'in 72 baytlık sessiz kesme davranışı yüzünden (BAYT,
    # karakter değil — bkz. `YeniParola`); alt sınır asgari makullük.
    parola: YeniParola


class GirisIstegi(BaseModel):
    eposta: EmailStr
    # Bilinçli olarak BAYT sınırı YOK. 72 baytı aşan parola hiçbir zaman
    # kaydedilemediği için `parola_dogrula` onu zaten reddeder ve cevap
    # olağan 401 olur: başarısız deneme sayacına işlenir, "parola hatalı"
    # dışında bir şey söylemez. Burada 422 dönmek giriş ucunun
    # davranışını parolanın biçimine göre ayrıştırırdı ve hiçbir meşru
    # kullanıcıya fayda sağlamazdı. Karakter sınırı yalnızca kaba boyut freni.
    parola: str = Field(max_length=MAKS_PAROLA_BAYT)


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
    parola: YeniParola


class TokenIstegi(BaseModel):
    """E-posta doğrulama bağlantısındaki token."""
    token: str = Field(min_length=16, max_length=200)


class HesapSilmeIstegi(BaseModel):
    """Yıkıcı işlem — parola YENİDEN sorulur.

    Oturumu çalınmış birinin hesabı silmesini zorlaştırır ve kullanıcının
    niyetini teyit eder.

    Girişteki gibi BAYT sınırı yok: mevcut parola DOĞRULANIYOR, yeni parola
    belirlenmiyor. Fazla uzun parola `parola_dogrula`'da reddedilir (403).
    """
    parola: str = Field(max_length=MAKS_PAROLA_BAYT)


class TelegramBaglamaYaniti(BaseModel):
    """Kullanıcıya verilen deep-link. Chat ID elle girilmez."""
    baglanti: str
    gecerlilik_dk: int              # toplam ömür
    # Deep-link payload'ının kendisi: link açılmazsa kullanıcı bunu bota
    # yapıştırır (`/start` yazması gerekmez, bkz. bot/uygulama.py).
    kod: str = ""
    kalan_sn: int = 0               # sunucuda hesaplanır, istemci saatinden bağımsız


# ─────────────────────────── Ürün ───────────────────────────


class KaynakYaniti(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str
    host: str
    satici: str | None = None
    son_fiyat: float | None = None
    durum: str
    # Kullanıcıya gösterilecek okuma durumu: `durum`un "BEKLEMEDE"si
    # ILK_OKUMA / DOGRULANIYOR diye ayrılmış hâli. Kural:
    # servisler/urun.py::kaynak_okuma_durumu.
    okuma_durumu: str
    hata_serisi: int = 0            # ardışık HATA okuması (ENGELLI/OLU artırmaz)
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


class BaglamYaniti(BaseModel):
    """'Bu iyi bir fiyat mı?' — Keepa'nın karşılığı olan katman."""
    sinyal: str                       # dip | ucuz | pahali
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
    trend_yonu: str
    iyi_firsat: bool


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
    # Ad henüz URL'den türetilmiş geçici ad (ilk başarılı taramada düşer).
    ad_gecici: bool = False
    # Ürün özeti okuma durumu — kural servisler/urun.py::urun_okuma_durumu.
    # Liste ucunda kaynaklar bunun için `selectinload` ile TEK ek sorguda
    # yüklenir (bkz. servisler/izleme.py::izlemeler).
    okuma_durumu: str | None = None
    okuma_hata_serisi: int = 0

    @field_validator("ad_gecici", mode="before")
    @classmethod
    def _ad_gecici_bos(cls, v):
        # Sütun nullable; eski satırlarda NULL doğrulamayı patlatmasın.
        return bool(v)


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


# ─────────────────────────── İzleme ───────────────────────────


class IzlemeEkleIstegi(BaseModel):
    """Kullanıcı sadece linki yapıştırır; ad/kategori sayfadan çıkarılır."""
    url: HttpUrl
    hedef_fiyat: float | None = Field(default=None, gt=0)
    acil_fiyat: float | None = Field(default=None, gt=0)
    # Bir ürün BİRDEN ÇOK sette olabilir (bkz. models.set_uyeleri).
    set_idler: list[int] | None = None


class IzlemeGuncelleIstegi(BaseModel):
    hedef_fiyat: float | None = Field(default=None, gt=0)
    acil_fiyat: float | None = Field(default=None, gt=0)
    aktif: bool | None = None
    kilitli: bool | None = None
    kilitli_fiyat: float | None = Field(default=None, ge=0)
    # PATCH semantiği: anahtarın VARLIĞI "üyelikleri şu listeye eşitle"
    # demek. Boş liste "hiçbir sette olmasın" — silme değil, tanım.
    set_idler: list[int] | None = None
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
    # BACKLOG E4 — arayüzün "N gün sonra yeniden uyarır" hesabı için.
    # Salt okunur: PATCH'te YOK, yalnızca `yeniden_kur: true` komutuyla
    # sıfırlanır (bkz. `IzlemeGuncelleIstegi`).
    son_bildirim_ts: datetime | None = None
    urun: UrunOzet = Field(validation_alias=AliasChoices("urun", "product"))


class IzlemeDetay(IzlemeYaniti):
    urun: UrunDetay = Field(validation_alias=AliasChoices("urun", "product"))


# ─────────────────────────── Set ───────────────────────────


class SetIstegi(BaseModel):
    ad: str = Field(min_length=1, max_length=60)
    hedef_butce: float | None = Field(default=None, gt=0)
    sablon: str | None = None


class UyelikIstegi(BaseModel):
    """Sete toplu ürün ekleme. Üst sınır var: sınırsız liste, tek istekte
    binlerce satır yazma girişimine açık kapı bırakır."""
    izleme_idler: list[int] = Field(min_length=1, max_length=200)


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
    ad: str | None = Field(default=None, min_length=1, max_length=60)
    hedef_butce: float | None = Field(default=None, gt=0)
    sablon: str | None = None


class SetUyesi(BaseModel):
    """Setin içindeki bir ürün — listede göstermeye yetecek kadarı."""
    izleme_id: int
    ad: str
    fiyat: float | None = None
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


# ─────────────────────────── Uyarı ───────────────────────────

# BACKLOG G2: `?tur=` süzgeci — `Literal` olarak tiplemek FastAPI'ye
# geçersiz değerde OTOMATİK 422 döndürtür, elle bir if/raise gerekmez
# (bkz. models.py::Alert.tur'daki AYNI altı değer).
UyariTuru = Literal["HEDEF", "YUZDE", "DIP", "SAHTE_INDIRIM", "SET_HEDEF", "KAYNAK_BOZUK"]


class UyariYaniti(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tur: str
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
