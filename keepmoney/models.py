"""Veri modeli.

EN ÖNEMLİ TASARIM KARARI — küresel ürün / kişisel izleme ayrımı:

    Product  (mantıksal ürün)        ← KÜRESEL, tüm kullanıcılar paylaşır
      └ Source (mağaza URL'i)        ← KÜRESEL, url ile tekil
           └ PriceReading            ← KÜRESEL fiyat geçmişi
    Watch    (kullanıcının izlemesi) ← KİŞİSEL: hedef, susturma, bildirim durumu
      └ WatchSet (bütçeli koleksiyon)

Neden böyle: fiyat, ürünün nesnel bir özelliğidir — kullanıcıya göre değişmez.
Geçmişi kullanıcı başına tutmak iki felakete yol açar:
  1) MALİYET — 500 kişi aynı ekran kartını izliyorsa aynı sayfa 500 kez
     taranır. Bu modelde 1 kez taranır; ürün paylaşımı arttıkça kullanıcı
     başına maliyet DÜŞER.
  2) DEĞER — yeni kullanıcı bir ürünü eklediği an aylarca geriye giden fiyat
     geçmişini görür. Kişiye özel geçmişte ilk gün boş grafik görür ve
     "bu iyi fiyat mı" sorusuna 5 gün cevap alamaz.

Kişisel olan yalnızca KARAR katmanıdır: hedef fiyat, susturma, hangi sette
olduğu, en son ne zaman bildirim aldığı. Watch tablosu tam olarak budur.
"""
from __future__ import annotations

import math

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import relationship

from .db import Base
from .zaman import utc_simdi

# PARA TİPİ — TL tutarı taşıyan her sütun (bkz. MIMARI K68).
#
# PostgreSQL'de `NUMERIC(12, 2)`: kuruşa kadar KESİN saklama. `FLOAT`
# (double precision) 0,1'i bile tam tutamaz; toplam/karşılaştırma zinciri
# uzadıkça "hedef 45.000, fiyat 44.999,999999" türü kenar durumlar doğar.
# 12 basamak = en çok 9.999.999.999,99 TL; ayıklayıcının makul üst sınırı
# (`fiyat.MAKUL_UST_SINIR`, 100 milyon) bunun çok altında.
#
# `asdecimal=False`: Python tarafında değer `float` gelmeye DEVAM EDER. Alan
# katmanı (`analiz`, `karar`, `fiyat`) float aritmetiği yapıyor; Decimal
# dönmesi `float + Decimal` TypeError'ı demekti. Yalnızca saklama değişti.
#
# SQLite'ta `Float` KALIR (`with_variant` yalnızca PostgreSQL'e uygulanır):
# SQLite dinamik tipli, `NUMERIC` yazsak da değeri REAL olarak saklar —
# kazanç yok. Bedeli ise ağır: modelde `Numeric` dersek `alembic check`
# SQLite'ta FLOAT ≠ NUMERIC farkı görür ve bunu kapatmanın tek yolu tabloyu
# `batch_alter_table` ile YENİDEN KURMAKTIR — yabancı anahtarlar açıkken bağlı
# satırları etkileyen tuzak (DEVIR §5.19). Böylece model her lehçede
# veritabanında gerçekten duran tipi söyler ve iki motorda da `alembic check`
# fark görmez; `env.py`de tip karşılaştırmasını kapatmak (her sütunun tip
# farkını körleştirirdi) gerekmez.
Para = Float().with_variant(Numeric(12, 2, asdecimal=False), "postgresql")

# `Para` sütununa yazılabilecek en büyük tutar (DAHİL). Kullanıcı girdisi
# (hedef, acil, kilitli fiyat, set bütçesi) şemada ve serviste buna göre
# reddedilir: aşan değer PostgreSQL'de "numeric field overflow" (DataError →
# 500) verirdi. Neden 10_000_000_000 (hariç) değil: değer yazılırken kuruşa
# YUVARLANIR, 9.999.999.999,996 sınırın altında görünüp 10 milyara yuvarlanır
# ve yine taşar. Sınır, yuvarlamadan sonra da sığan en büyük değer.
PARA_UST_SINIR = 9_999_999_999.99


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)

    # Telegram bağlama — chat_id'yi kullanıcı ELLE GİRMEZ. Web'de üretilen
    # tek kullanımlık token, bot /start ile alındığında sunucu tarafından
    # doğrulanır ve chat_id buraya yazılır. Elle giriş, botun yazma yetkisi
    # olduğu bir sistemde hesap ele geçirme yoludur.
    telegram_chat_id = Column(String, unique=True, index=True, nullable=True)
    telegram_token = Column(String, index=True, nullable=True)
    telegram_token_biter = Column(DateTime, nullable=True)

    # ── Hesap yaşam döngüsü ──────────────────────────────────────
    # Token'lar HASH'LENMİŞ saklanır, ham hâlleriyle değil. Sebep: bu
    # sütunlar parolaya eşdeğer yetki taşır — sıfırlama token'ı olan kişi
    # hesabı ele geçirir. Veritabanı yedeği sızarsa (ya da bir SQL enjeksiyonu
    # okuma yaparsa) ham token doğrudan hesap devralmadır; hash'i işe yaramaz.
    parola_sifirlama_hash = Column(String, index=True, nullable=True)
    parola_sifirlama_biter = Column(DateTime, nullable=True)

    eposta_dogrulandi = Column(Boolean, default=False, nullable=False)
    eposta_dogrulama_hash = Column(String, index=True, nullable=True)
    eposta_dogrulama_biter = Column(DateTime, nullable=True)

    # OTURUM SÜRÜMÜ — token'ın hâlâ geçerli olup olmadığının ölçütü.
    #
    # JWT durumsuzdur: parola değişse bile eskiden verilmiş token, süresi
    # (7 gün) dolana kadar çalışmaya devam eder. ÖLÇÜLDÜ: parola
    # sıfırlandıktan sonra eski oturum `/api/auth/ben`den hâlâ 200
    # alıyordu — yani hesabı ele geçirilmiş kullanıcının parolasını
    # değiştirmesi saldırganı DIŞARI ATMIYORDU, oysa insanların bu
    # işlemden beklediği tam olarak budur (OWASP ASVS 3.3.x).
    #
    # NEDEN SAYAÇ, NEDEN ZAMAN DAMGASI DEĞİL: önce "bu andan önceki
    # token'lar geçersiz" damgası yazıldı ve TESTİ GEÇMEDİ. Sebep ölçüldü:
    # JWT `iat` yalnızca SANİYE taşıyor, damga da saniyeye yuvarlanmak
    # zorundaydı (yoksa sıfırlamanın hemen ardından verilen token da
    # düşerdi) — geriye aynı saniye içinde üretilmiş token'ların
    # kurtulduğu bir delik kalıyordu. Sayaçta böyle bir delik yok:
    # karşılaştırma tam eşitlik.
    #
    # Token'da `ver` yoksa 0 sayılır — dağıtım günü kimsenin oturumu
    # düşmesin diye. Doğruluğu bozmuyor: ilk sıfırlamada sayaç 1 olur ve
    # `ver` taşımayan eski token o anda geçersizleşir.
    oturum_surumu = Column(Integer, nullable=False, default=0,
                           server_default="0")

    created_at = Column(DateTime, default=utc_simdi)

    watches = relationship("Watch", back_populates="user",
                           cascade="all, delete-orphan")
    sets = relationship("WatchSet", back_populates="user",
                        cascade="all, delete-orphan")
    # Uyarılar da kişisel veridir: hesap silinince gider (KVKK).
    alerts = relationship("Alert", back_populates="user",
                          cascade="all, delete-orphan")


# ───────────────────────── KÜRESEL KATMAN ─────────────────────────

class Product(Base):
    """Mantıksal ürün. Birden çok mağaza kaynağı (Source) taşıyabilir;
    güncel fiyat bunların EN UCUZUdur."""
    __tablename__ = "products"

    id = Column(Integer, primary_key=True)
    ad = Column(String, nullable=False)
    kategori = Column(String, nullable=True, index=True)

    # Ürün eklenirken ad URL'den türetilir (istek içinde ağa çıkıp kullanıcıyı
    # bekletmemek için). İlk başarılı taramada gerçek başlıkla değiştirilir ve
    # bu bayrak düşer — sonraki taramalar kullanıcının düzelttiği adı EZMEZ.
    ad_gecici = Column(Boolean, default=True)

    # Denormalize (hız için) — her taramada en ucuz kaynaktan güncellenir
    guncel_fiyat = Column(Para, nullable=True)
    guncel_satici = Column(String, nullable=True)
    guncel_kaynak_id = Column(Integer, nullable=True)
    son_kontrol = Column(DateTime, nullable=True)

    # Puan/yorum — fiyatın tek başına yetmediği yer. 40.000 TL'lik dip fiyat,
    # 2.1 puanlı bir üründe fırsat değildir. Grafiğin yanında gösterilir.
    puan = Column(Float, nullable=True)            # 0-5
    yorum_sayisi = Column(Integer, nullable=True)

    # Tarama sıklığı uyarlanabilir: hedefe yakın/oynak ürün sık, aylardır
    # kıpırdamayan ürün seyrek taranır. Ölçeklenmenin anahtarı bu alandır.
    kontrol_araligi_dk = Column(Integer, default=60)

    # Sıradaki tarama zamanı — KUYRUĞUN KENDİSİ (bkz. MIMARI K24: DB kuyruk
    # yerine geçiyor). `son_kontrol + kontrol_araligi_dk` her satırda farklı
    # bir aralık demek; bu hesabı SQL'de taşınabilir biçimde yapmanın yolu yok
    # (SQLite ile PostgreSQL'in tarih aritmetiği farklı). Sonucu sütunda
    # tutmak, seçimi indeksli tek karşılaştırmaya indirger:
    #     WHERE sonraki_kontrol IS NULL OR sonraki_kontrol <= now()
    # Aksi hâlde her turda TÜM ürün tablosu belleğe çekilip Python'da
    # süzülmek zorundaydı. NULL = "sırası gelmiş" (yeni eklendi ya da hiç
    # taranmadı). İş kuyruklarının `next_run_at`/`visible_at` deseni.
    sonraki_kontrol = Column(DateTime, nullable=True, index=True)

    # Tarama KİRASI — birden çok worker süreci aynı ürünü aynı anda
    # taramasın diye (bkz. MIMARI K67). Worker ürünü taramadan önce koşullu
    # bir UPDATE ile bu alanı "şimdi + kira süresi"ne çeker; UPDATE 0 satır
    # etkilerse ürünü başka bir worker almıştır. Tarama bitince NULL olur.
    # `SELECT ... FOR UPDATE SKIP LOCKED` yerine SÜRELİ kira: SQLite'ta da
    # aynı çalışır, ve kirayı tutan worker çökerse süre dolunca ürün
    # kendiliğinden başkasına geçer (kilit sonsuza kadar asılı kalmaz).
    # İndeks YOK: seçim `sonraki_kontrol` indeksiyle daralıyor, bu sütun
    # yalnızca o küçük kümede ek süzgeç.
    kira_bitis = Column(DateTime, nullable=True)

    izleyen_sayisi = Column(Integer, default=0)   # kaç Watch işaret ediyor

    # "Bu iyi bir fiyat mı" bağlamı — HER TARAMADA analiz.fiyat_baglami() ile
    # hesaplanıyordu ve atılıyordu (yalnızca uyarı kararı için kullanılıp
    # unutuluyordu). Liste ucu ürün başına geçmiş sorgusu açmadan sinyali
    # gösterebilsin diye burada saklanır. `sahte_indirim` ve `trend_yonu`
    # BİLEREK YOK: kart bunları göstermiyor, gösteren detay sayfası zaten
    # canlı hesaplıyor — gereksiz sütun yazma maliyeti olurdu.
    sinyal = Column(String, nullable=True)          # dip | ucuz | pahali
    dip90 = Column(Para, nullable=True)
    medyan90 = Column(Para, nullable=True)
    yuzdelik = Column(Integer, nullable=True)       # 0-100
    gecmis_gun = Column(Integer, nullable=True)     # kaç günlük veriye dayanıyor
    baglam_ts = Column(DateTime, nullable=True)     # ne zaman hesaplandı

    created_at = Column(DateTime, default=utc_simdi)

    sources = relationship("Source", back_populates="product",
                           cascade="all, delete-orphan")
    watches = relationship("Watch", back_populates="product")


class Source(Base):
    """Bir ürünün tek bir mağazadaki sayfası. URL küresel olarak tekildir —
    iki kullanıcı aynı linki eklerse aynı satıra bağlanırlar."""
    __tablename__ = "sources"

    id = Column(Integer, primary_key=True)
    # İndeksli: ürün detayı ve her tarama turu kaynakları ürüne göre çekiyor.
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False,
                        index=True)
    url = Column(String, unique=True, index=True, nullable=False)
    host = Column(String, index=True, nullable=False)
    satici = Column(String, nullable=True)

    # Toplayıcı (akakce vb.) kaynaklar önceliklidir: tek sayfada N satıcının
    # en ucuzu bulunur — N mağaza taramaktan çok daha ucuz.
    toplayici = Column(Boolean, default=False)

    son_fiyat = Column(Para, nullable=True)
    son_guven = Column(String, nullable=True)     # json-ld | secici | meta | regex | yok
    # OK | ENGELLI | OLU | HATA | BEKLEMEDE | STOKTA_YOK
    durum = Column(String, default="BEKLEMEDE")
    son_kontrol = Column(DateTime, nullable=True)
    hata_serisi = Column(Integer, default=0)

    # Pazar derinliği — yalnızca toplayıcı kaynaklarda dolar (bkz.
    # ayikla.pazar_ayikla). Saklanıyor çünkü kullanıcıya gösterilen "5 satıcı ·
    # 2. en ucuz 41.500" bilgisi kararın BAĞLAMIDIR: tek satıcının aykırı
    # fiyatı, geçmişi olmayan üründe elimizdeki tek uyarı işaretidir.
    satici_sayisi = Column(Integer, nullable=True)
    ikinci_fiyat = Column(Para, nullable=True)

    # Koruma katmanı durumu (karar.IzlemeDurumu) — KAYNAĞA ait, kullanıcıya
    # değil: "bu okuma güvenilir mi" sorusu nesneldir, herkes için aynı cevabı
    # verir. Kişisel olan yalnızca bildirim durumudur (Watch'ta).
    bekleyen_fiyat = Column(Para, nullable=True)      # 2-okuma doğrulaması bekliyor
    asiri_supheli_seri = Column(Integer, default=0)   # üst üste bozuk okuma
    bozuk_uyarildi = Column(Boolean, default=False)

    # F7 — kural sağlığı (kurallar karar.guven_izle / karar.baslik_izle).
    # Referanslar kendiliğinden alçalmaz/kaymaz; elle onayla yenilenir
    # (servisler/izleme.kaynak_sagligini_onayla). Yalnızca işaret: uyarı
    # üretilmez, okuma reddedilmez.
    guven_referans = Column(String, nullable=True)
    guven_dusuk_seri = Column(Integer, nullable=False, default=0, server_default="0")
    son_baslik = Column(String, nullable=True)
    baslik_referans = Column(String, nullable=True)
    baslik_farkli_seri = Column(Integer, nullable=False, default=0, server_default="0")

    product = relationship("Product", back_populates="sources")
    readings = relationship("PriceReading", back_populates="source",
                            cascade="all, delete-orphan")


class PriceReading(Base):
    """Küresel fiyat geçmişi. Analiz katmanının tek girdisi.
    Kaynak bazında tutulur ki grafikte mağaza başına ayrı çizgi çizilebilsin."""
    __tablename__ = "price_readings"

    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("sources.id"), nullable=False,
                       index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    # BACKLOG B4 — STOKTA_YOK okuması da BAŞARILI bir okumadır (worker.py:
    # "sayfa sağlam, ürünün o an fiyatı yok"), artık `fiyat=None,
    # stokta_var=False` ile buraya yazılır. Nullable oldu ki "hiç
    # taranmadı" ile "tarandı, stokta yoktu" ayrılabilsin — ikisi de eskiden
    # aynı şeydi: hiç satır yok.
    fiyat = Column(Para, nullable=True)
    ts = Column(DateTime, default=utc_simdi, index=True)
    stokta_var = Column(Boolean, default=True, nullable=False)

    source = relationship("Source", back_populates="readings")

    __table_args__ = (
        # ÜRÜNÜN EN SICAK SORGUSU: `WHERE product_id=? ORDER BY ts`.
        # Hem grafik hem HER tarama turu (worker `_okuma_gecmisi` ile analiz
        # ve bir sonraki kontrol aralığı için okuyor) bu deseni kullanıyor.
        #
        # ÖLÇÜLDÜ: yalnız `product_id` indeksiyle SQLite planı
        #   SEARCH ... USING INDEX ix_price_readings_product_id
        #   USE TEMP B-TREE FOR ORDER BY        ← her sorguda bellekte sıralama
        # Bileşik indeks o sıralamayı ortadan kaldırıyor.
        #
        # Bu tablo SÜREKLİ BÜYÜR (ürünün asıl değeri fiyat geçmişi) ve
        # yazma yolu da sıcak; bu yüzden tek `product_id` indeksi bırakılmadı:
        # bileşiğin en soldaki sütunu zaten aynı işi görüyor, ikisini birden
        # tutmak her INSERT'e bedava olmayan ikinci bir ağaç eklerdi.
        Index("ix_price_readings_product_ts", "product_id", "ts"),
    )


class DomainHealth(Base):
    """Hangi mağaza sitesi ne sıklıkla başarısız oluyor. Domain başına TEK
    satır (upsert) — sınırsız büyüyen log tablosu değil."""
    __tablename__ = "domain_health"

    id = Column(Integer, primary_key=True)
    domain = Column(String, unique=True, index=True, nullable=False)
    basarili = Column(Integer, default=0)
    basarisiz = Column(Integer, default=0)
    son_durum = Column(String, nullable=True)
    son_kontrol = Column(DateTime, default=utc_simdi)


# M1 — tarama turları ve okuma denemeleri. `DomainHealth` yalnızca toplam
# sayaç ve SON durumu tutuyor; "hangi mağaza ne zamandır, neden okunmuyor"
# sorusu için deneme başına satır gerekir. İkisi de KÜRESEL (kullanıcıya ait
# değil) ve süreli: 90 günden eskisi tur sonunda budanır
# (`worker.KAYIT_SAKLAMA_GUN`).

class TaramaTuru(Base):
    """Ürün tarayan her tura bir satır (hiç ürün taramayan tur YAZILMAZ).
    Sayılar `worker.TaramaSonucu`nun alanlarıdır. Tek istisna `tetik ==
    "nabiz"` satırı (Y2): tur değildir, sayıları 0'dır (aşağıya bakın)."""
    __tablename__ = "tarama_turlari"

    id = Column(Integer, primary_key=True)
    # tur (zamanlayıcı / CLI `tara`) | izleme (`tara --izleme`) |
    # set (`tara --set`) | gunluk (M7; henüz yazılmıyor) — `worker.TETIKLER`.
    # Ayrıca: nabiz (Y2) — tur DEĞİL; zamanlayıcının yerinde güncellenen tek
    # "çalışıyorum" satırı (`servisler.tarama.nabiz_birak`).
    tetik = Column(String, nullable=False)
    # İndeksli: budama `baslangic < sınır` ile siliyor.
    baslangic = Column(DateTime, nullable=False, default=utc_simdi, index=True)
    # NULL = tur bitmedi (süreç tur ortasında öldü).
    bitis = Column(DateTime, nullable=True)
    taranan_urun = Column(Integer, nullable=False, default=0)
    okunan_kaynak = Column(Integer, nullable=False, default=0)
    basarisiz_kaynak = Column(Integer, nullable=False, default=0)
    ertelenen_kaynak = Column(Integer, nullable=False, default=0)
    fiyat_degisen = Column(Integer, nullable=False, default=0)
    uretilen_uyari = Column(Integer, nullable=False, default=0)
    hata_sayisi = Column(Integer, nullable=False, default=0)


class OkumaDenemesi(Base):
    """Bir kaynağa yapılan her okuma denemesine bir satır.

    `sebep` değerleri `worker.OKUMA_SEBEPLERI`'ndedir; tanımları ve hangi
    yoldan yazıldıkları orada. Host geri çekilmesi ya da engel
    beklemesi yüzünden HİÇ denenmeyen kaynak satır bırakmaz.
    """
    __tablename__ = "okuma_denemeleri"

    id = Column(Integer, primary_key=True)
    # ON DELETE CASCADE: fiyat okumaları gibi denemeler de kaynağın
    # parçasıdır, kaynak gidince anlamı kalmaz. Silmeyi veritabanı yapar
    # (ORM ilişkisi yok): kaynağın binlerce denemesi belleğe çekilmez.
    source_id = Column(Integer, ForeignKey("sources.id", ondelete="CASCADE"),
                       nullable=False)
    # ON DELETE SET NULL: tur satırı budanırken sınırı aşan (tur 90 gün
    # önce başlamış, denemesi sonra yazılmış) deneme silinmesin, bağı kopsun.
    # İndeksli: tur silinince SET NULL bu sütunu tarıyor. NULL = tur dışı.
    tur_id = Column(Integer, ForeignKey("tarama_turlari.id", ondelete="SET NULL"),
                    nullable=True, index=True)
    # İndeksli: sağlık özeti (`ts >= son 7 gün`) ve budama (`ts < sınır`).
    ts = Column(DateTime, nullable=False, default=utc_simdi, index=True)
    # Yanıtı veren çekim katmanı (`Cekim.yontem`: requests | playwright |
    # yok); robots reddinde istek atılmadığı için NULL.
    yontem = Column(String, nullable=True)
    http_kodu = Column(Integer, nullable=True)
    sebep = Column(String, nullable=False)
    # Yalnızca ÇEKİM süresi (host beklemesi hariç), milisaniye.
    sure_ms = Column(Integer, nullable=True)

    __table_args__ = (
        # "Bu kaynağın son denemeleri": `WHERE source_id=? ORDER BY ts`.
        # Ayrı `source_id` indeksi yok: bileşiğin en soldaki sütunu kaynak
        # silinince CASCADE taramasına da yetiyor (bkz. price_readings).
        Index("ix_okuma_denemeleri_source_ts", "source_id", "ts"),
    )


# ───────────────────────── KİŞİSEL KATMAN ─────────────────────────

# İzleme ↔ set: ÇOKTAN ÇOKA.
#
# Başta `Watch.set_id` tek bir sütundu ve bir ürün yalnızca TEK sete
# girebiliyordu. Bu belgelenmiş bir karar değildi — en basit hâli önce
# yazılmış, sonra dokunulmamıştı. Oysa gerçek kullanımda aynı ekran kartı
# hem "PC Toplama" hem "Kara Cuma" listesinde olabilir; kullanıcıyı ikisinden
# birini seçmeye zorlamak modelin eksikliğiydi.
#
# İki tarafta da ON DELETE CASCADE: izleme ya da set silinince üyelik satırı
# kendiliğinden gider. Uygulama katmanına bırakılsaydı, silme yollarından
# birinde unutulunca öksüz satır kalırdı (SQLite'ta da yabancı anahtarlar
# açık — bkz. db.py).
set_uyeleri = Table(
    "set_uyeleri",
    Base.metadata,
    Column("watch_id", Integer,
           ForeignKey("watches.id", ondelete="CASCADE"),
           primary_key=True),
    # Ayrı indeks: birincil anahtar `watch_id` ile BAŞLIYOR, yani "bu setin
    # üyeleri" ve set silinince CASCADE taraması onu kullanamaz.
    Column("set_id", Integer,
           ForeignKey("watch_sets.id", ondelete="CASCADE"),
           primary_key=True, index=True),
)


class WatchSet(Base):
    """Bütçeli koleksiyon ("PC Toplama", "Kombin"). Ürün üstü kavram:
    parçalar tek tek hedefte olmasa bile TOPLAM bütçenin altına inince
    bildirim gider — bu, rakiplerde bulunmayan asıl ayırt edici özellik."""
    __tablename__ = "watch_sets"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ad = Column(String, nullable=False)
    hedef_butce = Column(Para, nullable=True)
    sablon = Column(String, nullable=True)
    son_bildirim_ts = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_simdi)

    user = relationship("User", back_populates="sets")
    watches = relationship("Watch", secondary=set_uyeleri,
                           back_populates="setler")


class Watch(Base):
    """Kullanıcının bir ürünü izlemesi. TÜM kişisel karar durumu burada."""
    __tablename__ = "watches"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # Ayrı indeks: `uix_watch_user_product` `user_id` ile BAŞLIYOR; worker'ın
    # "bu ürünü kim izliyor" sorgusu onu kullanamaz.
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False,
                        index=True)

    hedef_fiyat = Column(Para, nullable=True)
    # İkinci eşik: altına inince cooldown beklemez, sessiz saati deler.
    acil_fiyat = Column(Para, nullable=True)

    # BACKLOG E1: mutlak hedef fiyatı BİLMEYEN kullanıcının doğal ifadesi
    # ("%15 düşerse haber ver"). Referans 90 GÜNLÜK MEDYAN olacak (E2'nin
    # worker.py işi) — "en son gördüğüm fiyat" referans alınırsa yükselip
    # düşen fiyat sahte uyarı üretir. Burada yalnızca kullanıcının SEÇTİĞİ
    # eşik saklanır, hesap burada YAPILMAZ.
    dusus_yuzdesi = Column(Integer, nullable=True)      # 1-90
    # Yeniden kurma (rearm) süresi gün cinsinden — E4'ün "3g · 7g · 30g ·
    # hiç" seçeneği. `None` = varsayılan (7 gün). "hiç" gibi özel
    # değerlerin sayısal karşılığı E4'ün işi — burada yalnızca BOŞ
    # BIRAKILAN bir tam sayı sütunu var, kısıt yok.
    yeniden_kur_gun = Column(Integer, nullable=True)

    aktif = Column(Boolean, default=True)
    # Kilitli izleme: kullanıcı "bunu aldım/fiyatı sabitledim" der, bütçe
    # hesabında bu değer kullanılır, tarama sonucu üzerine yazmaz.
    kilitli = Column(Boolean, default=False)
    kilitli_fiyat = Column(Para, nullable=True)
    # Kilitlendiği ("aldım" dendiği) an. Kural `servisler/izleme.guncelle`de:
    # kilitlenirken yazılır, kilit açılınca silinir, yeniden kilitlemede
    # değişmez. Bu sütundan önce kilitlenmiş izlemelerde boş (bilinmiyor).
    kilit_ts = Column(DateTime, nullable=True)
    # F5 — elle girilen ek maliyet (kargo vb.), kişisel. Hedef/acil, set
    # toplamı ve ALIM_SONRASI `guncel_fiyat + ek_maliyet` ile karşılaştırılır
    # (kural `servisler/izleme.etkin_fiyat`). Fiyat serisine YAZILMAZ.
    # Kilitli izlemede `kilitli_fiyat` ödenen toplamdır, buna eklenmez.
    ek_maliyet = Column(Para, nullable=True)

    sustur_bitis = Column(DateTime, nullable=True)
    son_bildirim_ts = Column(DateTime, nullable=True)
    son_bildirim_fiyat = Column(Para, nullable=True)

    created_at = Column(DateTime, default=utc_simdi)

    user = relationship("User", back_populates="watches")
    product = relationship("Product", back_populates="watches")
    # Bir izleme BİRDEN ÇOK sette olabilir (bkz. `set_uyeleri`).
    setler = relationship("WatchSet", secondary=set_uyeleri,
                          back_populates="watches")

    @property
    def set_idler(self) -> list[int]:
        """API yanıtının okuduğu düz kimlik listesi.

        Şema (`IzlemeYaniti`) ORM nesnesinden doğruluyor; ilişkiyi orada
        kimliğe çevirmek her rotada tekrar edilen bir dönüşüm olurdu.
        """
        return [s.id for s in self.setler]
    # İzleme silinince uyarı SİLİNMEZ, yalnızca bağı kopar (aşağıya bak).
    # passive_deletes: bağı veritabanı koparır, ORM satırları belleğe çekmez.
    alerts = relationship("Alert", back_populates="watch", passive_deletes=True)

    __table_args__ = (
        # Aynı kullanıcı aynı ürünü iki kez izleyemez.
        UniqueConstraint("user_id", "product_id", name="uix_watch_user_product"),
    )


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"),
                     nullable=False)
    # ON DELETE SET NULL — SİLME DEĞİL: uyarı, olmuş bir olayın kaydıdır.
    # Kullanıcı ürünü takipten çıkardığında geçmiş bildirimleri kaybolmamalı;
    # yalnızca artık var olmayan izlemeye işaret etmemeli.
    #
    # Bu kural eksikti ve Postgres'te "takipten çıkar" düğmesi, o üründen bir
    # kez bile uyarı almış her kullanıcı için yabancı anahtar ihlaliyle 500
    # dönüyordu. SQLite yabancı anahtarları zorlamadığı için testler
    # görmüyordu (bkz. db.py — artık SQLite'ta da açık).
    # İndeksli: izleme silinince ON DELETE SET NULL bu sütunu tarıyor.
    watch_id = Column(Integer, ForeignKey("watches.id", ondelete="SET NULL"),
                      nullable=True, index=True)
    # HEDEF | YUZDE | DIP | SAHTE_INDIRIM | SET_HEDEF | KAYNAK_BOZUK | ALIM_SONRASI
    tur = Column(String, nullable=False)
    baslik = Column(String, nullable=False)
    mesaj = Column(String, nullable=False)
    okundu = Column(Boolean, default=False)
    # Telegram'a iletildi mi? Uyarı ÜRETİMİ ile İLETİMİ ayrı sorumluluklar:
    # worker uyarıyı yazar, gönderici ayrı bir döngüde iletir. Böylece
    # Telegram kesintisi taramayı durdurmaz ve uyarı kaybolmaz.
    telegram_gonderildi = Column(Boolean, default=False, index=True)

    # KAÇ KEZ DENENDİ. Sonsuz yeniden deneme, kuyruğun başını tıkıyordu.
    # ÖLÇÜLDÜ: bir kullanıcı botu bloklarsa (Telegram kalıcı olarak hata
    # döner) o kullanıcının uyarıları hiç temizlenmiyor; `created_at`e göre
    # sıralı ve `limit`li sorgu bir süre sonra YALNIZCA o uyarıları
    # çekmeye başlıyor ve DİĞER kullanıcıların bildirimleri hiç
    # gönderilmiyor. 30 tıkalı uyarı + 1 yeni uyarıyla 5 tur koşuldu:
    # yeni uyarı bir kez bile denenmedi.
    #
    # Sayaç eşiği aşınca uyarı denemeden ÇIKARILIR ama `telegram_gonderildi`
    # BAYRAĞI ÇEVRİLMEZ: gönderilmedi, "gönderildi" demek veriyi yalan
    # yapardı. Uyarı web arayüzünde durmaya devam eder.
    telegram_deneme = Column(Integer, nullable=False, default=0,
                             server_default="0")
    # İLETİM KİRASI — iki worker süreci aynı uyarıyı Telegram'a iki kez
    # göndermesin diye (bkz. `bot/gonderici._sahiplen`, MIMARI K67'deki ürün
    # kirasıyla aynı desen). Gönderimden önce koşullu UPDATE ile "şimdi +
    # süre"ye çekilir; başarıda da başarısızlıkta da hemen NULL olur. Süreç
    # gönderim sırasında çökerse süre dolunca uyarıyı başka bir süreç alır.
    gonderim_kira_bitis = Column(DateTime, nullable=True)
    # İLETİM ERTELEMESİ — bu andan ÖNCE Telegram'a iletilmez; NULL = hemen.
    # Sessiz saat uyarının YAZILMASINI değil İLETİMİNİ yönetir: gece oluşan
    # olay kaydedilir (web'de görünür), Telegram'a sabah gider. Eskiden
    # sessiz saatte uyarı hiç yazılmıyordu; worker sabah açık değilse olay
    # kayboluyordu. Diğer zaman sütunları gibi naive UTC.
    iletim_sonrasi = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_simdi, index=True)

    user = relationship("User", back_populates="alerts")
    watch = relationship("Watch", back_populates="alerts")

    __table_args__ = (
        # Bildirim listesi: `WHERE user_id=? ORDER BY created_at DESC`.
        # Panel her açılışta okunmamış sayısını da soruyor. Tek `user_id`
        # indeksiyle plan yine TEMP B-TREE ile sıralıyordu.
        Index("ix_alerts_user_created", "user_id", "created_at"),
    )


# ── Para sütunlarına yazılan her değer KURUŞA yuvarlanır ─────────
#
# PostgreSQL NUMERIC(12,2) yazarken zaten yuvarlar; ama aynı oturumda Python
# nesnesi yuvarlanmamış değeri taşımaya devam eder ve "değişti mi" türü
# karşılaştırmalar (ör. hedef 99.999 gönderildi, saklanan 100.00) iki motorda
# FARKLI sonuç verir. Atama anında yuvarlamak, nesnedeki değerle veritabanına
# gidecek değeri eşitler — hangi yüzden (API, bot, CLI, worker) yazılırsa
# yazılsın. Toplu `query.update()` bu dinleyiciden GEÇMEZ.
def _kurusa_yuvarla(_hedef, deger, _eski, _olay):
    if isinstance(deger, bool) or not isinstance(deger, (int, float)):
        return deger
    if not math.isfinite(deger):
        return deger               # doğrulama katmanı reddeder; burada bozma
    return round(float(deger), 2)


def para_sutunlari() -> list[tuple[type, str]]:
    """(model sınıfı, öznitelik adı) — `Para` tipli her sütun."""
    return [(esleyici.class_, oznitelik.key)
            for esleyici in Base.registry.mappers
            for oznitelik in esleyici.column_attrs
            if oznitelik.columns[0].type is Para]


for _sinif, _ad in para_sutunlari():
    event.listen(getattr(_sinif, _ad), "set", _kurusa_yuvarla, retval=True)
