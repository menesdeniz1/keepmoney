"""Tarama motoru — sistemin ana döngüsü.

    sırası gelen ürünleri seç
      → her kaynağı çek + çıkar
        → koruma katmanından geçir (karar.dogrula)
          → temiz okumaları geçmişe yaz
            → en ucuz kaynağı ürüne işle
              → izleyicilere uyarı üret
                → bir sonraki tarama zamanını ayarla

Bağımlılıklar DIŞARIDAN verilir (çekici, throttle, saat) — worker gerçek ağa
çıkmadan uçtan uca test edilebilsin diye. Testlerde sahte bir çekici veriliyor.
"""
from __future__ import annotations

import logging
import math
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from time import monotonic

from sqlalchemy import case, delete, exists, func, literal_column, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import ObjectDeletedError

from . import analiz, ayikla, karar, olcumler, siteler
from .cekici import Cekici, Cekim
from .fiyat import ek_maliyetle, tl
from .hata_sayfalari import SayfaDeposu
from .models import (
    DomainHealth,
    OkumaDenemesi,
    PriceReading,
    Product,
    Source,
    TaramaTuru,
    Watch,
    set_uyeleri,
)
from .robots import RobotsKapisi
from .throttle import HostThrottle
from .uyari_uretimi import UyariUretici
from .zaman import TR, tr_bugun, utc_simdi

log = logging.getLogger("keepmoney.worker")

# ── Uyarlanabilir tarama sıklığı ─────────────────────────────────
# Ölçeklenmenin anahtarı: her ürünü saatte bir taramak 500 kullanıcıda
# imkânsız. Hedefe yakın / oynak ürün sık, aylardır kıpırdamayan seyrek taranır.
ARALIK_MIN_DK = 30
ARALIK_MAKS_DK = 1440                # 24 saat
HEDEFE_YAKIN_YUZDE = 10.0            # hedefin %10 yakınındaki ürün "sıcak"

# ── Bu tur okunamayan kaynağın son fiyatı ne kadar süre "güncel" sayılır ──
# Ucuz kaynak A bu tur ertelendi/çöktü, pahalı B okundu: yalnızca B'ye bakmak
# `guncel_fiyat`'ı yükseltip sonraki tur düşürüyor ve SAHTE bir düşüş
# (DIP/SAHTE_INDIRIM/YUZDE) üretiyordu. Durumu OK kalan ve son başarılı
# okuması bu süreden yeni olan kaynağın `son_fiyat`'ı da en ucuz adayıdır.
# 24 saat: en seyrek tarama aralığıyla (ARALIK_MAKS_DK) ve zamanlayıcının
# "bayat ürün" eşiğiyle (BAYATLIK_SAAT) aynı — bundan eski fiyat bayattır.
KAYNAK_TAZELIK_SAAT = 24

# ── Fiyat geçmişi penceresi ──────────────────────────────────────
# Analizin geriye baktığı en uzun SABİT pencere 90 gün (`analiz._pencere`).
# +1 gün pay: tur sırasında Türkiye gece yarısı geçerse pencere kaymasın.
# Daha eski geçmiş (tüm zamanların dibi, "son N günün en düşüğü", seyrek
# veride trend) ham satır olarak değil GÜNLÜK MİNİMUM olarak çekilir —
# analiz zaten yalnızca günlük minimumlara bakıyor, sonuç birebir aynı.
GECMIS_PENCERE_GUN = 91

# ── Çoklu worker: ürün kirası ────────────────────────────────────
# Bir ürünü taramadan önce alınan kiranın süresi (bkz. `Product.kira_bitis`,
# MIMARI K67). Normalde tarama bitince kira hemen kalkar; bu süre yalnızca
# kirayı tutan worker ÇÖKERSE devreye girer — ürün en geç bu kadar sonra
# başka bir worker'a geçer. Bir ürünün taranması (birkaç kaynak, host
# throttle beklemeleri, tarayıcı motoru) dakikalar sürebilir; süre bundan
# kısa olursa tarama sürerken kira dolar ve ikinci worker aynı ürünü alır.
KIRA_SURESI_DK = 10

# S5 — açık istekte engel beklemesi aşılsa bile aynı hosta en az bu kadar
# ara kalır. Ölçü `DomainHealth.son_kontrol`: o hosta yapılan son okuma
# denemesi (her yol `_sonucu_kaydet`ten geçer). Süreç belleğine dayanmaz:
# CLI'daki her `tara` yeni bir süreçtir.
ACIK_ISTEK_HOST_ARASI = timedelta(hours=1)

# ── M1: okuma denemeleri ve tarama turları ───────────────────────
# Tur satırının tetiği. `gunluk` M7'nin (günlük tarama) değeri; henüz yazan yok.
TETIKLER = ("tur", "izleme", "set", "gunluk")
# Deneme satırının `sebep` sözlüğü = `_sonucu_kaydet`e verilen sonuç
# etiketleri; YALNIZCA "reddedildi" yerine `karar.dogrula`nın sebebi yazılır
# (fiyat-yok | beklemede | bozuk): "reddedildi" tek başına en olası üretim
# arızasını (fiyat-yok) teyit beklemesinden ayırmıyor. Domain sağlığı ve
# Prometheus "reddedildi" görmeye devam eder. `coktu` `_sonucu_kaydet`ten
# gelmez: `kaynak_oku` istisna fırlattığında `_kaynaklari_oku` yazar.
# `teklif-yok` (MIMARI K83): öne çıkan teklifi olmayan sayfa; stok_yok yolundan
# işlenir (kaynak STOKTA_YOK), yalnızca sebep ayırt eder.
OKUMA_SEBEPLERI = ("ok", "stok_yok", "beklemede", "fiyat-yok", "bozuk",
                   "engelli", "robots", "hata", "sunucu-hatasi", "olu", "coktu",
                   "teklif-yok")
# Bu süreden eski denemeler ve turlar tur sonunda budanır.
KAYIT_SAKLAMA_GUN = 90

# ── M8: okunamayan sayfaların HTML'i ─────────────────────────────
# Sayfanın GELDİĞİ ama okunamadığı deneme sebepleri (+ F7 işaretli okuma).
# `fiyat-yok`: sayfa geldi, fiyat yok (seçici kırık / JS). `bozuk`: fiyat
# okundu ama koruma katmanı reddetti (yanlış sayı okunmuş olabilir).
# `coktu`: ayıklama istisnayla bitti. Bilerek DIŞARIDA: `engelli` (bot
# duvarı; yol haritası söylemiyor), `olu`/`stok_yok`/`teklif-yok` (sayfa
# sınıflandı),
# `sunucu-hatasi`/`hata`/`robots` (ürün sayfası yok), `ok`/`beklemede`
# (işaretli değilse okuma sağlam).
SAKLANAN_SEBEPLER = frozenset({"fiyat-yok", "bozuk", "coktu", "isaretli"})

# ── T5: ürün başına sonuç ────────────────────────────────────────
# `kaynak_oku`nun None döndürdüğü (denenmeyen, deneme satırı YAZILMAYAN)
# kaynağın sebebi. Deneme sebepleri `OKUMA_SEBEPLERI`ndedir; bunlar onlara
# eklenmez, çünkü deneme değiller.
ATLAMA_SEBEPLERI = ("geri-cekilme", "engel-beklemesi")
# Ürün satırının `durum` sözlüğü (bkz. `Tarayici._urun_satiri_kur`).
URUN_DURUMLARI = ("okundu", "onceki_fiyat", "teyit_bekliyor", "stok_yok",
                  "okunamadi", "ertelendi", "kirada", "silinen",
                  "tarama_hatasi")


@dataclass
class TaramaSonucu:
    taranan_urun: int = 0
    okunan_kaynak: int = 0
    basarisiz_kaynak: int = 0
    ertelenen_kaynak: int = 0
    fiyat_degisen: int = 0
    uretilen_uyari: int = 0
    hatalar: list[str] = field(default_factory=list)
    # T5 — ürün başına sonuç satırları, işleniş sırasıyla. YALNIZCA
    # `Tarayici(urun_sonuclari=True)` doldurur (CLI `tara`); zamanlayıcının
    # turlarında boş kalır, süreç belleğinde birikmez.
    urunler: list[dict] = field(default_factory=list)


class Tarayici(UyariUretici):
    """Tarama motoru. Uyarı üretimi (`uyari_uret`, `_bozuk_kaynak_uyar` ve
    yardımcıları) `UyariUretici` karışımından gelir (uyari_uretimi.py);
    karışım bu sınıftan yalnızca `db` ve `_okuma_gecmisi` kullanır."""

    def __init__(self, db: Session, cekici: Cekici,
                 throttle: HostThrottle | None = None,
                 robots: RobotsKapisi | None = None,
                 durdurma: threading.Event | None = None,
                 bekleme_asilsin: bool = False,
                 sayfa_deposu: SayfaDeposu | None = None,
                 urun_sonuclari: bool = False):
        self.db = db
        self.cekici = cekici
        self.throttle = throttle or HostThrottle()
        self.robots = robots or RobotsKapisi()
        # Nazik kapanma: zamanlayıcı SIGTERM'de bunu set eder, `tur_calistir`
        # her ürün arasında bakar. Verilmezse tur her zaman sonuna kadar koşar.
        self.durdurma = durdurma
        # S5 — engelli kaynağın kalıcı beklemesi aşılsın mı? YALNIZCA tek
        # `tara --izleme <id>` isteği verir (cli.py); tur, set ve çoklu
        # istek vermez. Aşınca da host başına `ACIK_ISTEK_HOST_ARASI` kalır.
        self.bekleme_asilsin = bekleme_asilsin
        # `urun_tara` süresince ürün başına bir kez hesaplanan en düşük hedef
        # (bkz. `_en_dusuk_hedef`).
        self._hedef_onbellegi: dict[int, float | None] = {}
        # M1 — açık tur kaydı (bkz. `tarama_turu`). `_tur_tetik` None ise
        # tur kaydı yok (ör. doğrudan `urun_tara`); denemeler `tur_id` NULL.
        self._tur_tetik: str | None = None
        self._tur_baslangic: datetime | None = None
        self._tur_id: int | None = None
        # M5 — ara iletim tetiği: `tur_calistir` uyarı üreten her ürünün
        # taraması (kirası bırakılıp commit edildikten) sonra çağırır.
        # Zamanlayıcı atar (iletimi olay döngüsünde koşturup bekler); CLI
        # atamaz, o iletimi taramanın sonunda bir kez yapar. Hatası taramayı
        # düşürmez (`_uyari_sonrasini_cagir`).
        self.uyari_sonrasi: Callable[[], None] | None = None
        # Y2 — zamanlayıcının nabzı: `tur_calistir` her ürünün ardından
        # (kiralansın ya da kiralanmasın) çağırır; uzun turda nabız eskimesin
        # (bkz. `servisler.tarama.nabiz_birak`). YALNIZCA zamanlayıcı atar;
        # CLI `tara` atamaz, tek seferlik tarama nabız bırakmaz. Hatası
        # taramayı düşürmez (`_nabzi_at`).
        self.nabiz: Callable[[], None] | None = None
        # M8 — okunamayan sayfanın HTML'i buraya saklanır (`_sayfayi_sakla`).
        # None = saklama yok (varsayılan; CLI `tara` ayarlardan verir).
        self.sayfa_deposu = sayfa_deposu
        # `coktu` dalı için: bu kaynağın çekimi (kaynak_oku istisnayla biterse
        # `_kaynaklari_oku` sayfayı buradan alır).
        self._son_cekim: Cekim | None = None
        # T5 — ürün başına sonuç `TaramaSonucu.urunler`e yazılsın mı? Yalnızca
        # CLI `tara` açar. Kapalıyken (zamanlayıcı) hiçbir liste tutulmaz.
        self.urun_sonuclari = urun_sonuclari
        # Taranan ürünün kaynak sonuçları (`urun_tara` süresince; kapalıyken
        # None). `_denemeyi_yaz` ve `_kaynaklari_oku` doldurur.
        self._kaynak_sonuclari: list[dict] | None = None
        # `kaynak_oku` None döndürdüyse neden: (ATLAMA_SEBEPLERI, bitiş|None).
        self._son_atlama: tuple[str, datetime | None] | None = None

    # ── seçim ────────────────────────────────────────────────────

    def taranacak_urunler(self, limit: int = 100,
                          simdi: datetime | None = None) -> list[Product]:
        """Sırası gelen ürünler: odak ürünler önce, sonra hiç taranmamışlar,
        sonra vakti gelenler.

        Süzme VERİTABANINDA yapılır. Eskiden tüm ürün tablosu belleğe çekilip
        Python'da süzülüyordu: her turda (dakikada bir) tam tablo taraması ve
        tüm satırların ORM nesnesine dönüştürülmesi. 50 üründe fark edilmez,
        50.000 üründe tarayıcıyı tek başına dize getirir.

        YALNIZCA en az bir AKTİF izlemesi olan ürün seçilir (`EXISTS`, uyarı
        döngüsüyle aynı `Watch.aktif IS TRUE` koşulu). Tüm izlemeleri
        duraklatılmış ya da izleyeni kalmamış ürün taranmaz: okuması kimseye
        uyarı üretmeyecek bir ürün için mağazaya istek atmak boşa yük ve IP
        riski. Duraklatma böylece uyarıyla birlikte taramayı da durdurur;
        sürdürülen izlemenin ürünü bir sonraki turda yeniden seçilir. Açık
        istek (CLI `tara --izleme/--set`) bu süzgeçten geçmez, `kirala_ve_tara`yı
        doğrudan çağırır. Süzgeç `izleyen_sayisi` sayacıyla YAZILMAZ: sayaç
        duraklatılmış izlemeleri de sayıyor, eski satırlarda NULL olabiliyor
        ve atomik güncellemeden önceki dönemden sapmış olabilir — yanlış bir
        0, izlenen ürünün sessizce hiç taranmaması demek. Gerçek kaynak
        `watches` tablosunun kendisi.

        Sıra: (0) ODAK ürün — aktif bir izlemesi hedef fiyat taşıyan ya da
        bir sete üye olan; kullanıcının asıl ilgilendiği ürünler kota dolarken
        geride kalmasın (ayrı işaret/sütun yok, mevcut alanlardan türetilir;
        duraklatılmış izlemenin hedefi ya da set üyeliği öncelik vermez);
        (1) hiç taranmamış (`sonraki_kontrol IS NULL`) — yeni eklenen ürün
        ilk turda okunsun; (2) en çok GECİKMİŞ olan — yalnızca
        `izleyen_sayisi`'na göre sıralanınca çok izlenen ürünler her tur
        kotayı doldurup az izlenenleri süresiz aç bırakıyordu; (3) eşit
        gecikmede çok izlenen; (4) id. NULL'lar açıkça ele alınır (CASE /
        COALESCE): `NULLS FIRST/LAST` varsayılanı Postgres ile SQLite'ta
        TERS, iki motorda aynı sıra çıkmalı.

        Kirası süren ürün (başka bir worker şu an tarıyor) seçilmez. Bu süzgeç
        yalnızca boşa kiralama denemesini azaltır; ÇİFT TARAMAYI ÖNLEYEN asıl
        kapı `_kirala`daki koşullu UPDATE'tir — seçim ile kiralama arasında
        başka bir worker ürünü alabilir.
        """
        simdi = simdi or utc_simdi()
        aktif_izleme = (Watch.product_id == Product.id, Watch.aktif.is_(True))
        izleniyor = exists().where(*aktif_izleme)
        hedefli = exists().where(*aktif_izleme, Watch.hedef_fiyat.isnot(None))
        sette = exists().where(*aktif_izleme, set_uyeleri.c.watch_id == Watch.id)
        odak = case((hedefli | sette, 0), else_=1)
        hic_taranmamis = case((Product.sonraki_kontrol.is_(None), 0), else_=1)
        return (self.db.query(Product)
                .filter(izleniyor, self._sirasi_gelmis(simdi), self._kirasiz(simdi))
                .order_by(odak,
                          hic_taranmamis,
                          Product.sonraki_kontrol,
                          func.coalesce(Product.izleyen_sayisi, 0).desc(),
                          Product.id)
                .limit(limit)
                .all())

    @staticmethod
    def _sirasi_gelmis(simdi: datetime):
        return (Product.sonraki_kontrol.is_(None)) | (Product.sonraki_kontrol <= simdi)

    @staticmethod
    def _kirasiz(simdi: datetime):
        return (Product.kira_bitis.is_(None)) | (Product.kira_bitis < simdi)

    # ── kira (çoklu worker) ──────────────────────────────────────

    def _kirala(self, urun_id: int, sira_sarti: bool = True) -> datetime | None:
        """Ürünü bu worker adına kiralar; alınamadıysa None döner.

        Tek bir koşullu UPDATE — "oku, boşsa yaz" iki adım olsaydı iki worker
        aynı anda "boş" okuyup ikisi de yazardı. Veritabanı UPDATE'i satır
        düzeyinde sıraya koyar (SQLite'ta yazma kilidi, PostgreSQL'de satır
        kilidi + koşulun yeniden değerlendirilmesi), yani koşulu yalnızca
        biri sağlar: `rowcount == 1` kazanan, 0 kaybeden. `SKIP LOCKED`
        gerektirmez, iki motorda aynı çalışır.

        Koşulda "sırası gelmiş" da var, yalnızca "kirasız" değil: worker A ve
        B aynı listeyi seçtiyse ve A ürünü tarayıp kirayı bıraktıysa, B'nin
        UPDATE'i kirasız bir satır görür — sıra şartı olmasa ürün aynı turda
        İKİNCİ kez taranırdı. A taramayı bitirince `sonraki_kontrol` ileri
        alındığı için B'nin koşulu artık tutmaz. `sira_sarti=False` yalnızca
        isteğe bağlı tek ürün taraması için (CLI `tara --izleme/--set`): kullanıcı
        sırası gelmemiş ürünü de ŞİMDİ taratmak istiyor; kira şartı yine var.

        Kira HEMEN commit edilir: tarama dakikalar sürebilir ve kira o süre
        boyunca diğer worker'lara GÖRÜNÜR olmalı. Commit oturumdaki nesneleri
        expire eder; `urun_tara` ürünü veritabanından taze okur — başka bir
        worker'ın az önce yazdığı değerlerle çalışmak istenen şey zaten.

        Dönen bitiş zamanı kiranın KİMLİĞİDİR (`_kirayi_birak`'a verilir).
        """
        simdi = utc_simdi()
        bitis = simdi + timedelta(minutes=KIRA_SURESI_DK)
        kosullar = [Product.id == urun_id, self._kirasiz(simdi)]
        if sira_sarti:
            kosullar.append(self._sirasi_gelmis(simdi))
        try:
            sonuc = self.db.execute(
                update(Product)
                .where(*kosullar)
                .values(kira_bitis=bitis)
                .execution_options(synchronize_session=False))
            self.db.commit()
        except Exception:
            self.db.rollback()
            log.exception("Ürün kiralanamadı: id=%s", urun_id)
            return None
        return bitis if sonuc.rowcount == 1 else None

    def _kirayi_birak(self, urun_id: int, bitis: datetime) -> None:
        """Taramadan sonra (başarılı ya da hatalı) kirayı kaldırır.

        Yalnızca KENDİ kirasını kaldırır (`kira_bitis == bitis`): tarama kira
        süresini aştıysa ürün o arada başka bir worker'a geçmiş olabilir —
        koşulsuz NULL onun kirasını silip üçüncü bir worker'a yol açardı.
        Bırakma başarısız olursa (DB kesintisi) zarar sınırlı: kira süresi
        dolunca ürün yine alınabilir.
        """
        try:
            self.db.execute(
                update(Product)
                .where(Product.id == urun_id, Product.kira_bitis == bitis)
                .values(kira_bitis=None)
                .execution_options(synchronize_session=False))
            self.db.commit()
        except Exception:
            self.db.rollback()
            log.exception("Ürün kirası bırakılamadı: id=%s", urun_id)

    # ── gözlemlenebilirlik ───────────────────────────────────────

    def _sonucu_kaydet(self, kaynak: Source, sonuc: str, cekim: Cekim | None = None,
                       sure_ms: int | None = None, ayrinti: str | None = None) -> None:
        """Domain sağlığını DB'ye, sayacı Prometheus'a, denemeyi
        `okuma_denemeleri`ne yazar.

        İkisi de gerekli: Prometheus anlık/kısa vadeli uyarı için, DB satırı
        kullanıcıya gösterilen "hangi mağaza sorunlu" paneli için (Prometheus
        tarihçesi bu ürün için tutulmuyor).

        M1 — deneme satırı İKİ yoldan yazılır, ikisi de `_denemeyi_yaz`
        üzerinden: `kaynak_oku`nun sonuç döndüren her yolu buradan geçer;
        `kaynak_oku` istisna fırlatırsa `_kaynaklari_oku` `coktu` satırını
        doğrudan yazar (o dal domain sağlığına ve Prometheus'a yazmaz).
        Ertelenen ve beklemedeki kaynak hiçbir yoldan geçmez; onlar deneme
        değil. `ayrinti` yalnızca "reddedildi"de verilir ve deneme satırına
        onun yerine yazılır (bkz. `OKUMA_SEBEPLERI`).
        """
        host = kaynak.host
        olcumler.kaynak_okuma.labels(domain=host, sonuc=sonuc).inc()
        self._denemeyi_yaz(kaynak, ayrinti or sonuc, cekim, sure_ms)

        kayit = (self.db.query(DomainHealth)
                 .filter(DomainHealth.domain == host).one_or_none())
        if kayit is None:
            kayit = DomainHealth(domain=host, basarili=0, basarisiz=0)
            self.db.add(kayit)
            # Yeni satır HEMEN yazılır: üretim oturumu `autoflush=False`
            # (db.py). Flush olmadan aynı turda aynı yeni host'tan okunan
            # ikinci kaynak yukarıdaki sorguda bu bekleyen satırı GÖREMİYOR,
            # ikinci bir satır ekliyor ve tur sonundaki flush
            # `UNIQUE constraint failed: domain_health.domain` ile patlıyordu.
            self.db.flush()
        if sonuc == "ok":
            kayit.basarili = (kayit.basarili or 0) + 1
            kayit.son_durum = "OK"
        else:
            kayit.basarisiz = (kayit.basarisiz or 0) + 1
            kayit.son_durum = sonuc.upper()
        kayit.son_kontrol = utc_simdi()

    def _denemeyi_yaz(self, kaynak: Source, sebep: str, cekim: Cekim | None,
                      sure_ms: int | None) -> None:
        """Deneme satırını oturuma ekler. Satır ÜRÜNÜN İŞLEMİNE katılır
        (fiyat okuması ve domain sağlığı gibi): aynı flush/commit/rollback
        kaderini paylaşır. Ayrı koruma yok — `add` veritabanına gitmez,
        satırın hatası (ör. tablo yok) ürünün sonraki flush'ında çıkar ve
        ürün taraması o hatayla düşer (`kirala_ve_tara` geri alır, erteler);
        ürün geri alınırsa denemesi de gider. Flush YOK: satır benzersizlik
        taşımıyor, `autoflush=False` burada sorun çıkarmaz.

        T5 — açıksa aynı değerler ürünün kaynak sonuçlarına da eklenir:
        CLI'nın gösterdiği sebep, veritabanına yazılan sebebin ta kendisi."""
        yontem = cekim.yontem if cekim is not None else None
        self.db.add(OkumaDenemesi(
            source_id=kaynak.id, tur_id=self._tur_id, ts=utc_simdi(),
            yontem=yontem,
            http_kodu=cekim.http_kodu if cekim is not None else None,
            sebep=sebep, sure_ms=sure_ms))
        self._kaynak_sonucu_ekle(kaynak, sebep, yontem=yontem)

    def _kaynak_sonucu_ekle(self, kaynak: Source, sebep: str,
                            yontem: str | None = None,
                            bekleme_bitisi: datetime | None = None) -> None:
        """T5 — kaynağın bu turdaki sonucunu (ürün satırı için) tutar.
        Kapalıyken (`urun_sonuclari=False`) hiçbir şey yapmaz."""
        if self._kaynak_sonuclari is None:
            return
        self._kaynak_sonuclari.append({
            "kaynak_id": kaynak.id, "host": kaynak.host, "sebep": sebep,
            "yontem": yontem, "fiyat": None, "guven": None,
            "bekleme_bitisi": bekleme_bitisi, "geri_alindi": False})

    def _sayfayi_sakla(self, kaynak: Source, cekim: Cekim | None,
                       sebep: str) -> None:
        """M8 — sayfası gelip okunamayan ya da F7 işareti taşıyan okumanın
        HTML'ini `sayfa_deposu`na yazar (bkz. `SAKLANAN_SEBEPLER`).

        `isaretli`: fiyatlı okumada (ok/beklemede) kaynak bu okumadan sonra
        "ürün değişmiş olabilir" ya da "okuma yöntemi zayıfladı" işaretli.
        Saklama hatası TARAMAYI DÜŞÜRMEZ: loglanır, okuma eskisi gibi sürer."""
        if self.sayfa_deposu is None or cekim is None or not cekim.html:
            return
        if sebep in ("ok", "beklemede") and (
                karar.urun_degismis_olabilir(kaynak.baslik_farkli_seri or 0)
                or karar.guven_dustu_mu(kaynak.guven_referans, kaynak.son_guven,
                                        kaynak.guven_dusuk_seri or 0)):
            sebep = "isaretli"
        if sebep not in SAKLANAN_SEBEPLER:
            return
        try:
            # `coktu`: okuma engel kararına varmadan düşmüş olabilir; engel
            # sayfası `kaynak_oku`daki ölçütle (403/429 ya da engel imzası)
            # ayıklanır, engel sayfaları saklanmaz.
            if sebep == "coktu" and (cekim.engellendi or ayikla.engel_mi(
                    cekim.html, site_cfg=siteler.kural(kaynak.url))):
                return
            yol = self.sayfa_deposu.sakla(kaynak.host, cekim.html)
        except Exception:
            log.exception("Hata sayfası saklanamadı: %s", kaynak.url)
            return
        if yol is not None:
            log.info("Okunamayan sayfa saklandı (%s): %s → %s",
                     sebep, kaynak.url, yol)

    # ── tarama turu kaydı (M1) ───────────────────────────────────

    @contextmanager
    def tarama_turu(self, tetik: str, sonuc: TaramaSonucu) -> Iterator[TaramaSonucu]:
        """Bu blokta taranan ürünler TEK tur sayılır: `tarama_turlari`na bir
        satır yazılır ve blokta yazılan denemeler ona bağlanır.

        Satır İLK ürün kiralanınca açılır (`kirala_ve_tara`): hiç ürün
        taramayan tur satır bırakmaz. Blok bitince bitiş ve `sonuc` sayıları
        yazılır, ardından `KAYIT_SAKLAMA_GUN`den eski kayıtlar budanır.
        Kayıt yazımı taramayı düşürmez: hatası loglanır, tur sürer.
        """
        if tetik not in TETIKLER:
            raise ValueError(f"bilinmeyen tetik: {tetik}")
        self._tur_tetik, self._tur_baslangic, self._tur_id = tetik, utc_simdi(), None
        try:
            yield sonuc
        finally:
            tur_id = self._tur_id
            self._tur_tetik = self._tur_baslangic = self._tur_id = None
            if tur_id is not None:
                self._turu_kapat(tur_id, sonuc)
                self._eski_kayitlari_buda()

    def _turu_ac(self) -> None:
        """Tur satırını yazar ve HEMEN commit eder: ürün taraması hatayla
        geri alınsa da tur satırı kalsın. Yazılamazsa bu tur kaydsız sürer
        (denemeler `tur_id` NULL ile yazılır)."""
        try:
            tur = TaramaTuru(tetik=self._tur_tetik, baslangic=self._tur_baslangic)
            self.db.add(tur)
            self.db.flush()
            tur_id = tur.id
            self.db.commit()
            self._tur_id = tur_id
        except Exception:
            self.db.rollback()
            log.exception("Tarama turu kaydı açılamadı")
            self._tur_tetik = None          # bu turda yeniden denenmez

    def _turu_kapat(self, tur_id: int, sonuc: TaramaSonucu) -> None:
        try:
            self.db.execute(
                update(TaramaTuru).where(TaramaTuru.id == tur_id).values(
                    bitis=utc_simdi(),
                    taranan_urun=sonuc.taranan_urun,
                    okunan_kaynak=sonuc.okunan_kaynak,
                    basarisiz_kaynak=sonuc.basarisiz_kaynak,
                    ertelenen_kaynak=sonuc.ertelenen_kaynak,
                    fiyat_degisen=sonuc.fiyat_degisen,
                    uretilen_uyari=sonuc.uretilen_uyari,
                    hata_sayisi=len(sonuc.hatalar))
                .execution_options(synchronize_session=False))
            self.db.commit()
        except Exception:
            self.db.rollback()
            log.exception("Tarama turu kaydı kapatılamadı: id=%s", tur_id)

    def _eski_kayitlari_buda(self) -> None:
        """`KAYIT_SAKLAMA_GUN`den eski denemeleri ve turları siler. Her
        ürün tarayan turun sonunda: iki indeksli aralık silmesi; kararlı
        durumda her seferinde yalnızca 90 gün önceki birkaç dakikalık dilim.
        Önce denemeler: kalan denemenin turu silinirse bağ NULL olur.
        Zamanlayıcının nabız satırı (Y2) her nabızda `baslangic`ını tazeler;
        canlı worker'ınkini bu silme yakalamaz (bkz. `tarama.nabiz_birak`)."""
        sinir = utc_simdi() - timedelta(days=KAYIT_SAKLAMA_GUN)
        try:
            self.db.execute(delete(OkumaDenemesi).where(OkumaDenemesi.ts < sinir)
                            .execution_options(synchronize_session=False))
            self.db.execute(delete(TaramaTuru).where(TaramaTuru.baslangic < sinir)
                            .execution_options(synchronize_session=False))
            self.db.commit()
        except Exception:
            self.db.rollback()
            log.exception("Eski okuma denemeleri budanamadı")

    # ── engel beklemesi (M2) ─────────────────────────────────────

    @staticmethod
    def _engel_beklemesi_bitisi(kaynak: Source,
                                simdi: datetime | None = None) -> datetime | None:
        """Kaynak ENGELLI ve kalıcı beklemesi sürüyorsa bitiş anı; değilse
        None. Yalnızca `durum == "ENGELLI"` kaynağa uygulanır."""
        if kaynak.durum != "ENGELLI":
            return None
        bitis = karar.engel_beklemesi_bitisi(kaynak.son_kontrol, kaynak.hata_serisi)
        if bitis is None or bitis <= (simdi or utc_simdi()):
            return None
        return bitis

    def _host_araligi_doldu(self, host: str) -> bool:
        """S5 — hosta son deneme (`DomainHealth.son_kontrol`) en az
        `ACIK_ISTEK_HOST_ARASI` önce mi? Kayıt yoksa hiç denenmemiştir."""
        kayit = (self.db.query(DomainHealth)
                 .filter(DomainHealth.domain == host).one_or_none())
        if kayit is None or kayit.son_kontrol is None:
            return True
        return utc_simdi() - kayit.son_kontrol >= ACIK_ISTEK_HOST_ARASI

    # ── tek kaynak okuma ─────────────────────────────────────────

    def kaynak_oku(self, kaynak: Source) -> karar.KaynakOkumasi | None:
        """Bir kaynağı çeker, çıkarır, koruma katmanından geçirir.

        None döner = bu tur atlandı (host geri çekilmede). Bu bir HATA DEĞİL:
        kaynağın durumuna dokunulmaz, bir sonraki turda tekrar denenir.

        Engel (robots reddi, bot koruması) ise BAŞARISIZ okumadır ve
        `hata_serisi`'ni artırır: eskiden artırmıyordu, tek kaynağı kalıcı
        engelli üründe `_kaynak_bozuk_mu` hep False kalıyor, kullanıcıya
        KAYNAK_BOZUK hiç gitmiyor ve bayat fiyat sonsuza kadar duruyordu.
        """
        if self.throttle.ertelenmeli_mi(kaynak.host):
            log.info("%s geri çekilmede, bu tur atlandı", kaynak.host)
            self._son_atlama = ("geri-cekilme", None)
            return None

        # M2 — engelli kaynağın KALICI beklemesi (bkz. `karar.engel_beklemesi`).
        # Süreç içi host cezası her `tara` çağrısında sıfırlanıyordu; bu
        # bekleme veritabanındaki alanlardan hesaplanır. Atlanan tur hata
        # değildir: kaynağa dokunulmaz (seri artmaz, `son_kontrol` kaymaz).
        bitis = self._engel_beklemesi_bitisi(kaynak)
        if bitis is not None:
            if not (self.bekleme_asilsin and self._host_araligi_doldu(kaynak.host)):
                log.info("%s engelli, bekleme %s'e kadar: %s",
                         kaynak.host, bitis.isoformat(timespec="minutes"),
                         kaynak.url)
                self._son_atlama = ("engel-beklemesi", bitis)
                return None
            log.info("%s engel beklemesi açık istekle aşıldı: %s",
                     kaynak.host, kaynak.url)

        # Site sahibinin iradesi. Teknik bir zorunluluk değil ama yok saymak
        # IP'nin kalıcı engellenmesine ve savunulabilir bir konumun kaybına
        # mal olur (bkz. robots.py). ENGELLİ sayılır: durum kaydedilir ki
        # kullanıcı "neden okunmuyor" sorusunun cevabını görsün; sayaç artar
        # ki kalıcı yasak üç turda kullanıcıya haber olsun.
        if not self.robots.izin_var_mi(kaynak.url):
            log.info("robots.txt izin vermiyor: %s", kaynak.url)
            kaynak.durum = "ENGELLI"
            self._basarisizlik_say(kaynak)
            kaynak.son_kontrol = utc_simdi()
            # Sayfaya istek atılmadı ama karar verilmiş bir denemedir (sayaç
            # artıyor, domain sağlığı sayıyor): deneme satırı yöntemsiz yazılır.
            self._sonucu_kaydet(kaynak, "robots")
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host,
                                       engelli=True)

        # Aynı hosta asgari aralık. Bu çağrı olmadan tarayıcı bir turda aynı
        # siteye 50 isteği arka arkaya atar ve IP'yi yaktırır — throttle'ın
        # var oluş sebebi buydu ama çağıran yoktu (bkz. throttle.py).
        bekleme = self.throttle.bekle(kaynak.host)
        if bekleme > 0:
            log.debug("%s için %.1f sn beklendi", kaynak.host, bekleme)

        kural = siteler.kural(kaynak.url)
        # Yalnızca ÇEKİM süresi (host bekleme süresi hariç): "bu site ne kadar
        # yavaş yanıtlıyor" sorusunun ölçüsü; throttle beklemesi onu gizlerdi.
        baslangic = monotonic()
        with olcumler.okuma_suresi.labels(domain=kaynak.host).time():
            cekim = self.cekici.cek(kaynak.url, kural)
        sure_ms = round((monotonic() - baslangic) * 1000)
        self._son_cekim = cekim

        def kaydet(sonuc: str, ayrinti: str | None = None) -> None:
            self._sonucu_kaydet(kaynak, sonuc, cekim, sure_ms, ayrinti)
            self._sayfayi_sakla(kaynak, cekim, ayrinti or sonuc)

        if cekim.engellendi:
            ceza = self.throttle.cezalandir(kaynak.host)
            log.warning("%s bot koruması — %.0f dk geri çekilme",
                        kaynak.host, ceza / 60)
            kaynak.durum = "ENGELLI"
            self._basarisizlik_say(kaynak)
            kaynak.son_kontrol = utc_simdi()
            kaydet("engelli")
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host,
                                       engelli=True)

        # M3 — 5xx OKUMA DEĞİLDİR: gövdesi ayıklayıcıya giderse "fiyat yok"
        # diye kaydediliyor, hata sayfasının başlığı da F7 başlık serisini
        # besliyordu. Sayfa hiç alınamamış gibi ("çekim başarısız" yolu)
        # işlenir, yalnızca sebep ayrıdır. Engel değildir: host cezası yok.
        # İSTİSNA: bot duvarı 503 ile de gelebilir (Cloudflare meydan
        # okuması); gövde engelse aşağıdaki engel yolu eskisi gibi işler.
        sunucu_hatasi = cekim.sunucu_hatasi and not (
            cekim.html and ayikla.engel_mi(cekim.html, site_cfg=kural or None))
        if sunucu_hatasi or not cekim.html:
            sebep = "sunucu-hatasi" if sunucu_hatasi else "hata"
            kaynak.durum = "HATA"
            self._basarisizlik_say(kaynak)
            kaynak.son_kontrol = utc_simdi()
            kaydet(sebep)
            if sunucu_hatasi:
                log.info("%s sunucu hatası (HTTP %s): %s",
                         kaynak.host, cekim.http_kodu, kaynak.url)
                return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host,
                                           ekstra={"sebep": sebep})
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host)

        c = ayikla.cikar(cekim.html, kural, cekim.http_kodu)

        if c.engelli:
            self.throttle.cezalandir(kaynak.host)
            kaynak.durum = "ENGELLI"
            self._basarisizlik_say(kaynak)
            kaynak.son_kontrol = utc_simdi()
            kaydet("engelli")
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host,
                                       engelli=True)

        if c.olu:
            kaynak.durum = "OLU"
            kaynak.son_kontrol = utc_simdi()
            kaydet("olu")
            log.warning("Ölü kaynak: %s", kaynak.url)
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host, olu=True)

        if c.stok_yok or c.teklif_yok:
            # MIMARI K83 — öne çıkan teklifi olmayan sayfa (`teklif_yok`)
            # AYNI yoldan işlenir: ayrı durum kodu yok, kaynak STOKTA_YOK
            # olur; yalnızca deneme/ürün satırı SEBEBİ ayırt eder.
            sebep = "stok_yok" if c.stok_yok else "teklif-yok"
            # BAŞARILI bir okumadır: sayfa sağlam, ürünün o an fiyatı yok.
            # Hata sayacı SIFIRLANIR — tükenmiş ürün bozuk kaynak değildir;
            # haftalarca stokta olmayan bir ürün yüzünden "fiyatını okuyamıyorum"
            # uyarısı gitmemeli. Host da ödüllendirilir: site bizi engellemedi.
            self.throttle.odullendir(kaynak.host)
            kaynak.durum = "STOKTA_YOK"
            kaynak.hata_serisi = 0
            # Başarılı fiyat okumasındaki gibi (`karar.dogrula` + aşağıdaki
            # `OK` yolu): sayfa sağlam okundu, önceki arıza bitti. Bayrak
            # kalırsa kaynak düzelip yeniden bozulduğunda ikinci arıza SESSİZ
            # kalırdı. `asiri_supheli_seri` de sıfırlanır: kalırsa kaynak
            # stokta yokken bile "bozuk" sayılır ve bayrak her tur düşüp
            # KAYNAK_BOZUK her tur yeniden yazılırdı.
            kaynak.bozuk_uyarildi = False
            kaynak.asiri_supheli_seri = 0
            kaynak.son_kontrol = utc_simdi()
            kaydet(sebep)
            log.info("%s: %s", "Stokta yok" if c.stok_yok
                     else "Öne çıkan teklif yok", kaynak.url)
            # F6 — sayfa ayrıştırıldı ama pazar tablosu çıkmadı: saklı "5
            # satıcı · 2.si X" artık bu sayfanın bilgisi değil, boşaltılır.
            if c.satici_sayisi is None:
                kaynak.satici_sayisi = None
                kaynak.ikinci_fiyat = None
            # BACKLOG B4 — bu satır olmadan "stokta yoktu" ile "hiç
            # taranmadı" grafikte AYNI şeydi: ikisi de sessizce hiçbir kayıt
            # bırakmıyordu. `fiyat=None, stokta_var=False` grafiğin çizgiyi
            # KESEN bir boşluk çizebilmesi için gereken tek sinyal
            # (bkz. servisler/urun.py::stok_yok_gunleri).
            self.db.add(PriceReading(source_id=kaynak.id,
                                     product_id=kaynak.product_id,
                                     fiyat=None, stokta_var=False,
                                     ts=utc_simdi()))
            # F7 — sayfa ayrıştırıldı: başlık izlenir, okuma yöntemine
            # dokunulmaz (fiyat yok, yöntem de yok).
            self._baslik_isle(kaynak, c.baslik)
            return karar.KaynakOkumasi(
                url=kaynak.url, host=kaynak.host,
                ekstra={"stok_yok": True, "baslik": c.baslik})

        self.throttle.odullendir(kaynak.host)

        okuma = karar.KaynakOkumasi(
            url=kaynak.url, host=kaynak.host, fiyat=c.fiyat, guven=c.guven,
            # Toplayıcıda gerçek satıcı, sayfanın sahibi değil o listedeki
            # en ucuz mağazadır: "Akakçe" demek kullanıcıya bilgi vermez.
            satici=self._satici_adi(kaynak, kural, c.satici_adi),
            satici_sayisi=c.satici_sayisi, ikinci_fiyat=c.ikinci_fiyat,
            ekstra={"puan": c.puan, "yorum": c.yorum_sayisi, "baslik": c.baslik,
                    "satici_sayisi": c.satici_sayisi,
                    "ikinci_fiyat": c.ikinci_fiyat},
        )

        # Koruma katmanı — durum kaynakta saklanır, kullanıcıda değil
        durum = karar.IzlemeDurumu(
            son_iyi_fiyat=kaynak.son_fiyat,
            bekleyen_fiyat=kaynak.bekleyen_fiyat,
            asiri_supheli_seri=kaynak.asiri_supheli_seri or 0,
            asiri_supheli_uyarildi=bool(kaynak.bozuk_uyarildi),
        )
        hedef = self._en_dusuk_hedef(kaynak.product_id)
        guvenilir, sebep = karar.dogrula(okuma, durum, hedef)

        kaynak.bekleyen_fiyat = durum.bekleyen_fiyat
        kaynak.asiri_supheli_seri = durum.asiri_supheli_seri
        kaynak.bozuk_uyarildi = durum.asiri_supheli_uyarildi
        kaynak.son_kontrol = utc_simdi()
        # F7 — okuma yöntemi referansı: `onceki` (son_guven) üzerine
        # yazılmadan ÖNCE okunur. Reddedilen okumalar (beklemede, bozuk,
        # fiyat-yok) da buradan geçer: yöntemin zayıflaması onlarda da görünür.
        kaynak.guven_referans, kaynak.guven_dusuk_seri = karar.guven_izle(
            kaynak.guven_referans, kaynak.son_guven, c.guven,
            kaynak.guven_dusuk_seri or 0)
        kaynak.son_guven = c.guven
        # M3 — başlık yalnızca fiyat ya da stok sinyali olan sayfada izlenir
        # (stokta-yok dalı yukarıda). Fiyatsız sayfa (hata/kategori/boş
        # şablon) ürünün sayfası olduğunu kanıtlamaz; başlığı "ürün değişmiş
        # olabilir" serisini beslememeli.
        if c.fiyat is not None:
            self._baslik_isle(kaynak, c.baslik)
        # Pazar derinliği okuma REDDEDİLSE BİLE saklanır: kullanıcıya "neden
        # bu fiyata güvenmedik" sorusunun cevabını veren şey tam da bu tablo.
        if c.satici_sayisi is not None:
            kaynak.satici_sayisi = c.satici_sayisi
            kaynak.ikinci_fiyat = c.ikinci_fiyat
            kaynak.satici = c.satici_adi or kaynak.satici
        elif c.fiyat is not None:
            # F6 — fiyat okundu ama pazar tablosu çıkarılamadı (seçici
            # kırıldı): eski pazar bilgisi sonsuza kadar "güncel" görünmesin.
            # Sayfanın alınamadığı turlar (engel/hata/ölü) yukarıda erken
            # döndü, onlarda dokunulmaz. Toplayıcı olmayan kaynakta alanlar
            # zaten boş.
            kaynak.satici_sayisi = None
            kaynak.ikinci_fiyat = None

        olcumler.fiyat_guveni.labels(guven=c.guven).inc()

        if not guvenilir:
            # "fiyat-yok" AYRI ELE ALINIR — eskiden "beklemede" ile aynı
            # kefeye giriyordu ve ÜRÜNÜN EN OLASI ÜRETİM ARIZASI SESSİZ
            # KALIYORDU. ÖLÇÜLDÜ: mağaza HTML'ini değiştirip fiyatı sayfadan
            # kaldırdığında 5 tur üst üste okuma başarısız oldu, `hata_serisi`
            # 0'da kaldı, `_kaynak_bozuk_mu` hiç tetiklenmedi ve kullanıcıya
            # TEK BİR bildirim gitmedi. Üstelik `son_kontrol` her turda
            # tazeleniyor: ekranda haftalarca eski bir fiyat "az önce kontrol
            # edildi" etiketiyle duruyordu. Bu üründe güvenilirliğin dayandığı
            # şey tam olarak o etiket.
            #
            # AYRIM ÖNEMLİ:
            #   "beklemede" → fiyat OKUNDU, ikinci okuma bekleniyor (geçici,
            #                 sayaç artmamalı yoksa sağlam kaynak bozuk sayılır)
            #   "fiyat-yok" → sayfa indi, fiyat YOK. Bu bir OKUMA
            #                 BAŞARISIZLIĞIDIR; seçici bozulmuşsa üç turda
            #                 kullanıcı haber almalı (BOZUK_HATA_ESIGI).
            if sebep == "fiyat-yok":
                kaynak.durum = "HATA"
                self._basarisizlik_say(kaynak)
            else:
                kaynak.durum = "HATA" if sebep == "bozuk" else "BEKLEMEDE"
            kaydet("reddedildi", ayrinti=sebep)
            log.info("%s okuması kullanılmadı (%s): %s",
                     kaynak.host, sebep, tl(c.fiyat))
            okuma.ekstra["reddedildi"] = sebep
            return okuma

        kaynak.durum = "OK"
        kaynak.hata_serisi = 0
        # Kaynak düzeldi: bir dahaki bozulmada kullanıcı yeniden uyarılabilsin.
        kaynak.bozuk_uyarildi = False
        kaynak.son_fiyat = c.fiyat
        kaydet("ok")
        if c.fiyat is not None:
            self.db.add(PriceReading(source_id=kaynak.id,
                                     product_id=kaynak.product_id,
                                     fiyat=c.fiyat, ts=utc_simdi()))
        return okuma

    def _en_dusuk_hedef(self, product_id: int) -> float | None:
        """Bu ürünü AKTİF izleyenlerin EN DÜŞÜK hedefi. Koruma katmanı
        "hedefin yarısından ucuz" kontrolünü buna göre yapar; en düşük hedef
        en muhafazakâr eşiği verir.

        `urun_tara` bunu ürün başına BİR KEZ hesaplayıp önbelleğe koyar:
        eskiden her KAYNAK için ayrı `watches` sorgusu atılıyordu. Duraklatılmış
        izlemenin hedefi sayılmaz — kullanıcı o eşikten alarm beklemiyor, eşiği
        gereksiz yere daraltıp sağlam bir düşüşü teyide bekletmemeli.
        """
        if product_id in self._hedef_onbellegi:
            return self._hedef_onbellegi[product_id]
        return (self.db.query(func.min(Watch.hedef_fiyat))
                .filter(Watch.product_id == product_id,
                        Watch.aktif.is_(True),
                        Watch.hedef_fiyat.isnot(None),
                        Watch.hedef_fiyat != 0)
                .scalar())

    @staticmethod
    def _satici_adi(kaynak: Source, kural: dict,
                    okunan_ad: str | None) -> str | None:
        """Gösterilecek satıcı: sayfadan okunan ad (toplayıcıda listedeki
        en ucuz mağaza) → site kuralının adı → kaynağın kayıtlı adı.
        Taze okuma (`kaynak_oku`) ve önceki okuma adayı aynı sırayı kullanır;
        ayrı yazıldıklarında toplayıcıda "Akakçe" görünüyordu."""
        return okunan_ad or kural.get("satici") or kaynak.satici

    @staticmethod
    def _basarisizlik_say(kaynak: Source) -> None:
        """Art arda başarısız okuma sayacı (`_kaynak_bozuk_mu` buna bakar).
        Başarılı okuma (fiyat ya da stokta yok) sıfırlar."""
        kaynak.hata_serisi = (kaynak.hata_serisi or 0) + 1

    @staticmethod
    def _baslik_isle(kaynak: Source, baslik: str | None) -> None:
        """F7 — başlık referansı ve "farklı başlık" serisi (kural
        `karar.baslik_izle`); yalnızca işaret, uyarı üretilmez. Yalnızca
        fiyat ya da stok sinyali olan sayfada çağrılır (M3)."""
        kaynak.baslik_referans, kaynak.baslik_farkli_seri = karar.baslik_izle(
            kaynak.baslik_referans, baslik, kaynak.baslik_farkli_seri or 0)
        if baslik:
            kaynak.son_baslik = baslik

    # ── ürün tarama ──────────────────────────────────────────────

    def _kaynaklari_oku(self, urun: Product, sonuc: TaramaSonucu
                        ) -> tuple[list[karar.KaynakOkumasi], int, int]:
        """Ürünün kaynaklarını okur. Her kaynak turda EN ÇOK BİR KEZ çekilir.

        Dönüş: (fiyatı kabul edilen okumalar, sayfası gerçekten okunan kaynak
        sayısı, bu tur teyit bekleyen kaynak sayısı). İkincisi fiyatı kabul
        edilenlerle birlikte stokta-yok ve teyit bekleyen (`beklemede`)
        okumaları da sayar — site yanıt verdi, ürün "kontrol edildi".
        Ertelenen, engellenen, inemeyen, fiyatı bulunamayan ve çöken kaynaklar
        sayılmaz. Üçüncüsü (M4) yalnızca BU TUR `karar.dogrula`nın "beklemede"
        dediği okumaları sayar; kayıtlı `durum == "BEKLEMEDE"` sayılmaz.
        """
        okumalar: list[karar.KaynakOkumasi] = []
        yanit_alinan = 0
        teyit_bekleyen = 0

        # Toplayıcı kaynaklar önce: tek sayfada N satıcının en ucuzu var,
        # bütçe biterse en değerli okuma elde kalmış olur.
        kaynaklar = sorted(urun.sources,
                           key=lambda k: (not siteler.toplayici_mi(k.url), k.id))

        for kaynak in kaynaklar:
            self._son_cekim = None
            self._son_atlama = None
            try:
                okuma = self.kaynak_oku(kaynak)
            except Exception as e:                   # bir kaynak diğerlerini iptal etmesin
                log.error("%s okunamadı: %s", kaynak.url, e)
                sonuc.hatalar.append(f"{kaynak.host}: {type(e).__name__}")
                sonuc.basarisiz_kaynak += 1
                # Her tur çöken kaynak da bozuktur: sayaç artmazsa KAYNAK_BOZUK
                # hiç tetiklenmez. `durum`a dokunulmaz (neden bilinmiyor).
                self._basarisizlik_say(kaynak)
                # M1 — çöken deneme de kayda geçer (yoksa ayıklayıcısı her
                # tur çöken mağaza sağlık özetinde hiç görünmezdi). Çekim
                # bilgisi burada yok: yöntem/kod/süre NULL. Domain sağlığı ve
                # Prometheus bu dalda eskisi gibi YAZILMAZ.
                self._denemeyi_yaz(kaynak, "coktu", None, None)
                self._sayfayi_sakla(kaynak, self._son_cekim, "coktu")
                continue
            if okuma is None:
                sonuc.ertelenen_kaynak += 1
                if self._son_atlama is not None:
                    self._kaynak_sonucu_ekle(kaynak, self._son_atlama[0],
                                             bekleme_bitisi=self._son_atlama[1])
                continue
            if self._kaynak_sonuclari and self._kaynak_sonuclari[-1]["kaynak_id"] == kaynak.id:
                # T5 — okunan fiyat (kabul edilmese de: teyit bekleyen /
                # bozuk okumanın sayısı) ve ayıklama yöntemi.
                self._kaynak_sonuclari[-1].update(
                    fiyat=okuma.fiyat,
                    guven=okuma.guven if okuma.fiyat is not None else None)
            sonuc.okunan_kaynak += 1
            reddedildi = okuma.ekstra.get("reddedildi")
            if okuma.fiyat is None or reddedildi:
                sonuc.basarisiz_kaynak += 1
            else:
                okumalar.append(okuma)
            if ((okuma.fiyat is not None and not reddedildi)
                    or reddedildi == "beklemede" or okuma.ekstra.get("stok_yok")):
                yanit_alinan += 1
            if reddedildi == "beklemede":
                teyit_bekleyen += 1
            # Puan/yorum hangi kaynaktan gelirse gelsin ürüne işlenir
            if okuma.ekstra.get("puan") is not None:
                urun.puan = okuma.ekstra["puan"]
            if okuma.ekstra.get("yorum") is not None:
                urun.yorum_sayisi = okuma.ekstra["yorum"]

            # Ürün eklenirken ad URL'den türetilmişti (istek içinde ağa
            # çıkmamak için). İlk gerçek başlıkla değiştir — ama SADECE bir
            # kez: kullanıcı adı düzelttiyse sonraki taramalar ezmesin.
            if urun.ad_gecici and okuma.ekstra.get("baslik"):
                urun.ad = okuma.ekstra["baslik"]
                urun.ad_gecici = False
        return okumalar, yanit_alinan, teyit_bekleyen

    def _taze_onceki_okumalar(self, urun: Product, haric: set[str]
                              ) -> list[karar.KaynakOkumasi]:
        """Bu tur fiyatı okunamayan ama son başarılı okuması taze kaynaklar.

        `durum == "OK"` iken `son_kontrol` son BAŞARILI okumanın zamanıdır:
        başarısız her yol (engel, hata, fiyat yok, teyit bekleme, stokta yok,
        ölü) durumu OK'ten çıkarır; ertelenen ya da çöken kaynağın ikisine de
        dokunulmaz.
        """
        sinir = utc_simdi() - timedelta(hours=KAYNAK_TAZELIK_SAAT)
        adaylar = []
        for k in urun.sources:
            if (k.url in haric or k.durum != "OK" or k.son_fiyat is None
                    or k.son_kontrol is None or k.son_kontrol < sinir):
                continue
            # Ürünün şu anki kaynağıysa üründeki ad, `kaynak_oku`'nun son
            # taze okumada ürettiği adın ta kendisi. Değilse aynı öncelik
            # (`_satici_adi`) saklanan değerlerle kurulur: `kaynak_oku`,
            # sayfadan çıkan satıcı adını (pazar derinliği okunduğunda)
            # `k.satici`'ye yazıyor — o, sayfadaki adın saklanmış hâli.
            if k.id == urun.guncel_kaynak_id and urun.guncel_satici:
                satici = urun.guncel_satici
            else:
                okunan_ad = k.satici if k.satici_sayisi is not None else None
                satici = self._satici_adi(k, siteler.kural(k.url), okunan_ad)
            adaylar.append(karar.KaynakOkumasi(
                url=k.url, host=k.host, fiyat=k.son_fiyat, satici=satici,
                ekstra={"onceki_okuma": True}))
        return adaylar

    def urun_tara(self, urun: Product, sonuc: TaramaSonucu | None = None) -> None:
        sonuc = sonuc or TaramaSonucu()
        eski_fiyat = urun.guncel_fiyat
        self._kaynak_sonuclari = [] if self.urun_sonuclari else None

        self._hedef_onbellegi = {urun.id: self._en_dusuk_hedef(urun.id)}
        try:
            okumalar, yanit_alinan, teyit_bekleyen = self._kaynaklari_oku(
                urun, sonuc)
        finally:
            self._hedef_onbellegi = {}

        # Hiçbir kaynak okunamadıysa ürün "kontrol edildi" SAYILMAZ: arayüzdeki
        # "son kontrol" etiketi eskiden okunamayan turda da "şimdi" oluyordu.
        if yanit_alinan:
            urun.son_kontrol = utc_simdi()
        sonuc.taranan_urun += 1

        # En ucuz seçimi yalnızca bu tur okunanlarla yapılırsa, ertelenen ucuz
        # kaynak yüzünden fiyat bir tur "yükselip" sonraki tur "düşer". Taze
        # önceki okumalar aday olarak eklenir — ama yalnızca bu tur EN AZ BİR
        # fiyat okunduysa: hiç okunamayan turda fiyat iddiası yok.
        #
        # Kazanan bu tur OKUNMAMIŞ bir önceki okumaysa fiyat yerinde kalır
        # (sahte "yükseldi" olmasın) ama bu tur o fiyat DOĞRULANMADI: fiyat
        # uyarısı üretilmez, bağlam sütunları yazılmaz. Aksi halde ertelenen
        # kaynağın eski fiyatıyla "🎯 hedefte" gidiyordu.
        en_iyi = None
        if okumalar:
            onceki = self._taze_onceki_okumalar(urun, {o.url for o in okumalar})
            en_iyi = karar.en_iyi_kaynak(okumalar + onceki)
        fiyat_okundu_bu_tur = (en_iyi is not None
                               and not en_iyi.ekstra.get("onceki_okuma"))
        if en_iyi is not None and en_iyi.fiyat is not None:
            urun.guncel_fiyat = en_iyi.fiyat
            urun.guncel_satici = en_iyi.satici or en_iyi.host
            kaynak_kaydi = next((k for k in urun.sources if k.url == en_iyi.url), None)
            urun.guncel_kaynak_id = kaynak_kaydi.id if kaynak_kaydi else None
            if eski_fiyat != en_iyi.fiyat:
                sonuc.fiyat_degisen += 1

        self.db.flush()

        gecmis = self._okuma_gecmisi(urun.id)
        baglam = (analiz.fiyat_baglami(gecmis, urun.guncel_fiyat)
                  if urun.guncel_fiyat else None)

        # BACKLOG A2: bağlam artık saklanıyor, atılmıyor — ama YALNIZCA bu
        # tur gerçekten taze bir fiyat okunduysa. Okuma başarısız olduğunda
        # `urun.guncel_fiyat` eski (bayat) değerinde kalır; `baglam` o bayat
        # fiyattan yine hesaplanabilir ama bunu yazmak "az önce doğrulandı"
        # yanılsaması verir. Bu yüzden okunamayan turda ALTI SÜTUNA DA
        # dokunulmaz — eski değer olduğu gibi durur.
        #
        # `gecmis_gun`, baglam'ın MIN_GUN (5) eşiğinden BAĞIMSIZ yazılır:
        # A7'nin "3/7 gün — geçmiş biriktiriliyor" göstergesi sinyal daha
        # hesaplanamıyor olsa bile ilerlemeyi gösterir. Sayı, sinyal kapısının
        # baktığı 90 günlük penceredeki okuma günüdür (tüm zamanlar değil):
        # gösterge "7/7" dediğinde kapı da 7 görür.
        #
        # Fiyat okunduğu halde bağlam yoksa (pencere boşaldı / MIN_GUN altına
        # düştü) dört sinyal sütunu boşaltılır: eski rozet kalmasın.
        if fiyat_okundu_bu_tur:
            urun.gecmis_gun = analiz.pencere_gun_sayisi(gecmis)
            urun.baglam_ts = utc_simdi()
            urun.sinyal = baglam.sinyal if baglam else None
            urun.dip90 = baglam.dip90 if baglam else None
            urun.medyan90 = baglam.medyan90 if baglam else None
            urun.yuzdelik = baglam.yuzdelik if baglam else None

        # Fiyata dayalı uyarılar (HEDEF/acil, YÜZDE, DIP, SAHTE_İNDİRİM)
        # YALNIZCA bu tur fiyat gerçekten okunduysa üretilir. Okunamayan turda
        # `urun.guncel_fiyat` bayattır: stokta olmayan ya da kaynakları bozuk
        # bir ürüne bekleme süresi dolunca "🎯 hedefte" gidiyordu. Set uyarısı
        # yine değerlendirilir — onun "satın alınabilir mi" kuralı
        # `setler.uye_fiyati`'nda (tek yerde) tanımlı.
        sonuc.uretilen_uyari += self.uyari_uret(
            urun, eski_fiyat, gecmis, baglam=baglam,
            fiyat_okundu=fiyat_okundu_bu_tur)
        # Bozuk kaynak haberi ürün seviyesinde: bu tur HİÇBİR kaynaktan fiyat
        # okunamadıysa (önceki okumanın kazanması bu sayılmaz — bir kaynak
        # okundu).
        if not okumalar:
            sonuc.uretilen_uyari += self._bozuk_kaynak_uyar(urun)
        # Hiçbir kaynak okunamadıysa bayat fiyata göre (3 saat / 24 saat)
        # aralık seçmek sorunu saatlerce gizler: kısa aralıkla yeniden dene.
        # M2 — İSTİSNA: bütün kaynaklar engel beklemesindeyse 30 dakikada bir
        # denemek anlamsız (kaynak okunmayacak); ürün en erken biten
        # beklemeye kurulur.
        # M4 — bu tur bir kaynak teyit bekliyorsa ("beklemede") ikinci okuma
        # olağan aralığa (3 saat / 24 saat) kalmaz: ürün `ARALIK_MIN_DK`
        # sonraya kurulur. Teyit AYNI turda yapılmaz — aynı sayfa saniyeler
        # sonra aynı ayıklayıcıdan geçerse yanlış okuma kendini teyit eder
        # (bkz. `karar.asiri_supheli`); ayrışmayı süre sağlar. Teyit bekleyen
        # okuma `yanit_alinan`a sayıldığından M2 dalıyla çakışmaz.
        simdi = utc_simdi()
        bitisler = [self._engel_beklemesi_bitisi(k, simdi) for k in urun.sources]
        if not yanit_alinan and bitisler and all(b is not None for b in bitisler):
            en_erken = min(bitisler)
            urun.kontrol_araligi_dk = max(
                1, math.ceil((en_erken - simdi).total_seconds() / 60))
            urun.sonraki_kontrol = en_erken
        else:
            urun.kontrol_araligi_dk = (self._sonraki_aralik(urun, gecmis)
                                       if yanit_alinan and not teyit_bekleyen
                                       else ARALIK_MIN_DK)
            urun.sonraki_kontrol = simdi + timedelta(
                minutes=urun.kontrol_araligi_dk)
        # T5 — satır commit'ten ÖNCE kurulur (commit nesneyi expire eder),
        # commit başarılıysa eklenir; commit patlarsa `kirala_ve_tara`
        # "tarama_hatasi" satırı yazar.
        satir = None
        if self._kaynak_sonuclari is not None:
            # Satır kurma hatası taramayı ve commit'i BOZMAZ: loglanır, ürün
            # satırsız kalır (yanlış bir durum uydurulmaz).
            try:
                satir = self._urun_satiri_kur(urun, eski_fiyat, en_iyi,
                                              fiyat_okundu_bu_tur, bool(okumalar),
                                              teyit_bekleyen)
            except Exception:
                log.exception("Ürün sonuç satırı kurulamadı: id=%s", urun.id)
        self.db.commit()
        if satir is not None:
            sonuc.urunler.append(satir)
            self._kaynak_sonuclari = None

    # ── ürün başına sonuç (T5) ───────────────────────────────────

    @staticmethod
    def _urun_satiri(urun_id: int | None, ad: str | None, durum: str,
                     **alanlar) -> dict:
        """Bütün ürün satırları aynı anahtarları taşır (bkz. URUN_DURUMLARI)."""
        satir = {"urun_id": urun_id, "ad": ad, "durum": durum, "fiyat": None,
                 "eski_fiyat": None, "fiyat_degisti": False, "sebep": None,
                 "kaynak_id": None, "host": None, "yontem": None, "guven": None,
                 "sonraki_kontrol": None, "kaynaklar": []}
        satir.update(alanlar)
        return satir

    def _urun_satiri_kur(self, urun: Product, eski_fiyat: float | None,
                         en_iyi: karar.KaynakOkumasi | None,
                         fiyat_okundu_bu_tur: bool, fiyat_okunan_var: bool,
                         teyit_bekleyen: int) -> dict:
        """Taranan ürünün satırı; YALNIZCA `urun_tara`nın bu tur kullandığı
        değerlerden kurulur — ikinci bir hesap yok.

        Gösterilen kaynak (`kaynak_id`, `host`, `yontem`, `guven`, `sebep`):
          okundu / onceki_fiyat → etkin fiyatın kaynağı (`urun.guncel_kaynak_id`):
            `karar.en_iyi_kaynak`ın bu tur kabul edilen okumalar + taze
            önceki okumalar arasından seçtiği EN UCUZ kaynak. `onceki_fiyat`:
            kazanan bu tur okunmadı, fiyatı önceki taze okumasından kaldı
            (sebep o kaynağın bu turki sonucu);
          teyit_bekliyor → ilk "beklemede" kaynak; stok_yok → ilk "stok_yok"
            ya da "teklif-yok";
          ertelendi (hiçbir kaynak denenmedi) → ilk kaynak;
          okunamadi → ilk DENENEN kaynak.
        "İlk" = worker'ın okuma sırası (toplayıcı önce, sonra id). Bütün
        kaynakların sonucu her durumda `kaynaklar`da kalır.
        """
        kaynaklar = self._kaynak_sonuclari or []

        def ilk(kosul) -> dict | None:
            return next((k for k in kaynaklar if kosul(k)), None)

        fiyat = None
        if fiyat_okunan_var and en_iyi is not None:
            durum = "okundu" if fiyat_okundu_bu_tur else "onceki_fiyat"
            fiyat = en_iyi.fiyat
            gosterilen = ilk(lambda k: k["kaynak_id"] == urun.guncel_kaynak_id)
        elif teyit_bekleyen:
            durum = "teyit_bekliyor"
            gosterilen = ilk(lambda k: k["sebep"] == "beklemede")
        elif ilk(lambda k: k["sebep"] in ("stok_yok", "teklif-yok")) is not None:
            # `teklif-yok` (K83) ürün düzeyinde de stok_yok; sebep ayırt eder.
            durum = "stok_yok"
            gosterilen = ilk(lambda k: k["sebep"] in ("stok_yok", "teklif-yok"))
        elif kaynaklar and all(k["sebep"] in ATLAMA_SEBEPLERI for k in kaynaklar):
            durum, gosterilen = "ertelendi", kaynaklar[0]
        else:
            durum = "okunamadi"
            gosterilen = ilk(lambda k: k["sebep"] not in ATLAMA_SEBEPLERI)
        g = gosterilen or {}
        return self._urun_satiri(
            urun.id, urun.ad, durum, fiyat=fiyat, eski_fiyat=eski_fiyat,
            fiyat_degisti=fiyat is not None and eski_fiyat != fiyat,
            sebep=None if durum == "okundu" else g.get("sebep"),
            kaynak_id=g.get("kaynak_id"), host=g.get("host"),
            yontem=g.get("yontem"), guven=g.get("guven"),
            sonraki_kontrol=urun.sonraki_kontrol, kaynaklar=list(kaynaklar))

    def urun_atlandi(self, sonuc: TaramaSonucu, urun_id: int | None,
                     ad: str | None, durum: str, sebep: str | None = None) -> None:
        """T5 — taranmayan ürünün satırı ("kirada" / "silinen"; sebep
        verilmezse durumun kendisi). Kapalıyken hiçbir şey yapmaz. CLI kendi
        yakaladığı silinmiş ürün ve `--gunluk` seçiminin engel beklemesindeki
        ürünleri için de çağırır."""
        if self.urun_sonuclari:
            sonuc.urunler.append(self._urun_satiri(
                urun_id, ad, durum, sebep=sebep or durum))

    # ── tur içi sıra (O2) ────────────────────────────────────────

    def _host_beklemesi(self, host: str) -> float:
        """O2 — sıra kararı için hostta beklenecek saniye (rezervasyon
        YAPMADAN). Ertelenecek host (cezalı ya da kuyruğu tavanı aşmış) 0
        sayılır: o kaynak `kaynak_oku`da uyumadan ertelenip geçilecek;
        cezalı host yüzünden sıra beklememeli."""
        if self.throttle.ertelenmeli_mi(host):
            return 0.0
        return self.throttle.tahmini_bekleme(host)

    def _urun_hostlari(self, kimlikler: list[int]) -> dict[int, list[str]]:
        """Ürün kimliği → kaynaklarının hostları, TEK sorguyla. Sorgu
        düşerse boş sözlük: sıra öncelik sırasına döner, tur sürer."""
        hostlar: dict[int, list[str]] = {}
        if not kimlikler:
            return hostlar
        try:
            satirlar = (self.db.query(Source.product_id, Source.host)
                        .filter(Source.product_id.in_(kimlikler))
                        .order_by(Source.product_id, Source.id).all())
        except Exception:
            self.db.rollback()
            log.exception("Ürün hostları okunamadı; tur öncelik sırasıyla sürüyor")
            return hostlar
        for urun_id, host in satirlar:
            hostlar.setdefault(urun_id, []).append(host)
        return hostlar

    def hazir_olan_sirayla(self, urunler: list[Product]) -> Iterator[Product]:
        """O2 — öncelik sırasındaki ürünleri "hostu hazır olan önce" kuralıyla
        verir (kural `karar.siradaki_urun`): her adımda sıradaki ilk hazır
        ürün; hiçbiri hazır değilse en erken hazır olacak olan. Her ürün
        tam bir kez çıkar. Öncelik sırasını ÜRETMEZ: girdi
        `taranacak_urunler` / `tarama.bugun_okunmamis_urunler` /
        CLI'nın açık istek listesidir.

        Tek çağrı noktası: `tur_calistir`, CLI `tara --gunluk` ve CLI
        `tara --izleme/--set` döngüleri bunu kullanır. Karar her adımda,
        bir önceki ürünün taraması bittikten SONRA verilir (throttle o anki
        rezervasyonları bilir).

        ÜRETEÇ UYUMAZ. Hiçbir ürün hazır değilse en kısa bekleyeni hemen
        verir; bekleme o ürünün ilk kaynağında `kaynak_oku` → `throttle.bekle`
        (`time.sleep`) ile, bugünkü gibi yapılır. Böylece durdurma işareti ve
        `--sure` eskisi gibi ürünler ARASINDA denetlenir (döngü üreteçten ürünü
        aldıktan sonra bakar; süre dolduysa ürüne başlanmaz, uyku da olmaz)
        ve ürün başına kira/commit birimi değişmez.

        Hostlar başta tek sorguyla okunur; kimlik kimlik eşlemesinden alınır
        (veritabanına gitmez), silinmiş ürün de hata vermez — çağıranın
        `ObjectDeletedError` yolu eskisi gibi çalışır.
        """
        # `_silinen_kimlik` yalnızca kimlik eşlemesine bakar; silinmemiş
        # üründe de aynı kimliği verir.
        kalan = [(self._silinen_kimlik(u), u) for u in urunler]
        hostlar = self._urun_hostlari([k for k, _ in kalan if k is not None])
        while kalan:
            i = karar.siradaki_urun(
                [[self._host_beklemesi(h) for h in hostlar.get(k, [])]
                 for k, _ in kalan])
            yield kalan.pop(i)[1]

    def tur_calistir(self, limit: int = 100) -> TaramaSonucu:
        """Bir tarama turu. Zamanlayıcı bunu periyodik çağırır.

        O2 — ürünler `hazir_olan_sirayla` ile alınır: seçim sırası korunur,
        yalnızca hostu beklemede olan ürün, hostu hazır olanın arkasına kayar.

        Durdurma olayı (verildiyse) her ürünün ÖNCESİNDE kontrol edilir:
        SIGTERM yalnızca bir sonraki uykuyu kesiyordu, thread'de koşan tur 50
        ürünü (her biri ağ beklemeli) bitirene kadar sürüyor ve konteyner
        çoğu zaman SIGKILL ile kesiliyordu. Taranmayan ürünlerin sırası
        (`sonraki_kontrol`) değişmez, sonraki açılışta ilk onlar taranır.

        Her ürün taranmadan önce KİRALANIR (`_kirala`); kirası alınamayan
        ürünü başka bir worker tarıyordur ya da az önce taramıştır — atlanır.
        Kira tarama bitince, hatada da, kaldırılır.

        M1 — tur `tarama_turlari`na "tur" tetiğiyle yazılır (ürün taradıysa).

        Y2 — `nabiz` (verildiyse) her ürünün ardından çağrılır.

        M5 — uyarı üreten her üründen sonra `uyari_sonrasi` (verildiyse)
        çağrılır: zamanlayıcı bekleyen uyarıları tur bitmeden iletir.
        """
        sonuc = TaramaSonucu()
        with self.tarama_turu("tur", sonuc):
            for urun in self.hazir_olan_sirayla(self.taranacak_urunler(limit)):
                if self.durdurma is not None and self.durdurma.is_set():
                    log.info("Durdurma istendi, tur erken bitiyor (%d ürün tarandı)",
                             sonuc.taranan_urun)
                    break
                try:
                    urun_id = urun.id     # çağrıdan sonra nesne expire olmuş olur
                except ObjectDeletedError:
                    # Liste seçildikten sonra (önceki ürünlerin taraması
                    # sürerken) başka bir süreç ürünü sildi: öğe atlanır.
                    log.info("Ürün tur sırasında silinmiş, atlandı")
                    self.urun_atlandi(sonuc, self._silinen_kimlik(urun), None, "silinen")
                    continue
                onceki_uyari = sonuc.uretilen_uyari
                if not self.kirala_ve_tara(urun, sonuc):
                    log.debug("Ürün başka bir worker'da, atlandı: id=%s", urun_id)
                elif sonuc.uretilen_uyari > onceki_uyari:
                    self._uyari_sonrasini_cagir()
                self._nabzi_at()
        return sonuc

    def _nabzi_at(self) -> None:
        """Y2 — zamanlayıcının nabız tetiği (verildiyse). Nabız yazımındaki
        HİÇBİR hata taramayı durdurmaz: loglanır, tur sürer."""
        if self.nabiz is None:
            return
        try:
            self.nabiz()
        except Exception:
            log.exception("Nabız bırakılamadı; tarama sürüyor")

    def _uyari_sonrasini_cagir(self) -> None:
        """M5 — ara iletim tetiği. Yalnızca bu ürün uyarı ürettiyse çağrılır:
        her üründen sonra Telegram'a gitmek, kesintide her ürüne bir zaman
        aşımı bekletirdi. İletimdeki HİÇBİR hata taramayı durdurmaz."""
        if self.uyari_sonrasi is None:
            return
        try:
            self.uyari_sonrasi()
        except Exception:
            log.exception("Ara uyarı iletimi başarısız; tarama sürüyor")

    def kirala_ve_tara(self, urun: Product, sonuc: TaramaSonucu,
                       sira_sarti: bool = True) -> bool:
        """Kirala → tara → kirayı bırak. Kira alınamadıysa False (ürün başka
        bir worker'da; taranmadı), alındıysa True — tarama hatalı bitse bile.

        Tek ürün taramasının TEK yolu: `tur_calistir` ve CLI `tara --izleme/--set`
        ikisi de bunu çağırır, kira kuralı iki yerde ayrı ayrı yazılmasın.
        Hatalı ürün geri alınır, `sonuc.hatalar`a yazılır ve ertelenir; hata
        dışarı sızmaz. `sira_sarti` için bkz. `_kirala`.
        """
        # Kimlik ve ad ÖNCEDEN alınır: flush hatasından sonra oturum geri
        # alınana kadar ORM nesnesine dokunmak `PendingRollbackError`
        # fırlatıyordu — hata turdan dışarı sızıyor, kalan ürünler hiç
        # taranmıyordu.
        try:
            urun_id, urun_ad = urun.id, urun.ad
        except ObjectDeletedError:
            log.info("Ürün taranmadan önce silinmiş, atlandı")
            self.urun_atlandi(sonuc, self._silinen_kimlik(urun), None, "silinen")
            return False
        kira = self._kirala(urun_id, sira_sarti=sira_sarti)
        if kira is None:
            self.urun_atlandi(sonuc, urun_id, urun_ad, "kirada")
            return False
        # M1 — açık turun satırı ilk kiralanan üründe yazılır (boş tur yok).
        if self._tur_tetik is not None and self._tur_id is None:
            self._turu_ac()
        try:
            self.urun_tara(urun, sonuc)
        except Exception as e:
            self.db.rollback()
            log.exception("Ürün taranamadı: %s", urun_ad)
            sonuc.hatalar.append(f"{urun_ad}: {type(e).__name__}: {e}")
            sonraki, urun_yok = self._hatali_urunu_ertele(urun_id)
            if self.urun_sonuclari:
                # T5 — geri alınan taramanın kaynak sonuçları bilgi olarak
                # kalır ama `geri_alindi` ile işaretlenir: deneme satırları ve
                # fiyat veritabanına yazılmadı. Erteleme hiçbir satır
                # bulamadıysa ürün tarama sırasında silinmiştir.
                kaynaklar = [{**k, "geri_alindi": True}
                             for k in self._kaynak_sonuclari or []]
                if urun_yok:
                    sonuc.urunler.append(self._urun_satiri(
                        urun_id, urun_ad, "silinen", sebep="silinen",
                        kaynaklar=kaynaklar))
                else:
                    sonuc.urunler.append(self._urun_satiri(
                        urun_id, urun_ad, "tarama_hatasi", sebep=type(e).__name__,
                        sonraki_kontrol=sonraki, kaynaklar=kaynaklar))
        except BaseException:
            # Ctrl+C / SystemExit: kirayı bırakan commit, yarım kalmış
            # taramanın bekleyen değişikliklerini de (ilk kaynağın okuması
            # yazılmış, ürünün fiyatı yazılmamış) kalıcılaştırırdı.
            self.db.rollback()
            raise
        finally:
            self._kaynak_sonuclari = None
            self._kirayi_birak(urun_id, kira)
        return True

    def _hatali_urunu_ertele(self, urun_id: int) -> tuple[datetime | None, bool]:
        """Taranırken patlayan ürünün sırasını ileri atar.

        Geri alma `sonraki_kontrol`'ü de eski (geçmiş) değerine döndürür; ürün
        her turda yeniden İLK sıraya gelir, aynı hatayı tekrarlar ve bütçenin
        başını yer. AYRI bir işlemde `ARALIK_MIN_DK` sonrasına ertelenir —
        "okunamıyorsa sık dene" ile aynı süre: sorun geçiciyse kısa sürede
        tekrar denenir, kalıcıysa diğer ürünlerin önünü kesmez.
        Dönüş: (yazılan `sonraki_kontrol` ya da None, ürün yok mu). UPDATE
        hiçbir satır eşleştirmediyse ürün silinmiştir: (None, True).
        Yazım hatası: (None, False) — ürünün varlığı bilinmiyor.
        """
        sonraki = utc_simdi() + timedelta(minutes=ARALIK_MIN_DK)
        try:
            eslesen = (self.db.query(Product).filter(Product.id == urun_id)
                       .update({Product.sonraki_kontrol: sonraki},
                               synchronize_session=False))
            self.db.commit()
        except Exception:
            self.db.rollback()
            log.exception("Hatalı ürün ertelenemedi: id=%s", urun_id)
            return None, False
        if eslesen == 0:
            return None, True
        return sonraki, False

    @staticmethod
    def _silinen_kimlik(urun: Product) -> int | None:
        """Silinmiş ürünün kimliği oturumun kimlik eşlemesinden (DB'ye gitmez)."""
        kimlik = sa_inspect(urun).identity
        return kimlik[0] if kimlik else None

    # ── yardımcılar ──────────────────────────────────────────────

    def _okuma_gecmisi(self, product_id: int) -> list[analiz.Okuma]:
        """Analizin girdisi: son `GECMIS_PENCERE_GUN` gün HAM, öncesi GÜNLÜK
        MİNİMUM olarak.

        Eskiden her taramada ürünün TÜM fiyat geçmişi belleğe çekiliyordu
        (sık taranan ürün yılda ~17.000 satır). 90 günlük hesaplar (dip90,
        medyan, yüzdelik, sahte indirim, dip kırılması, oynaklık) pencereden
        çıkar. Pencere dışını isteyenler — tüm zamanların dibi ve tarihi,
        "son N gündür en düşük", seyrek veride trendin son 7 günü — yalnızca GÜNLÜK MİNİMUMLARA bakıyor
        (`analiz.gunluk_minimumlar`); eski kısım veritabanında güne göre
        gruplanıp gün başına tek satır gelir. Sonuç tam geçmişle birebir aynı.

        V1 (MIMARI K82): okumalar kaynak kimliği taşır ve stokta-yok satırları
        `fiyat=None` okuma olarak gelir — `gunluk_minimumlar` o gün okunmayan
        ucuz kaynağı bir gün taşır, stokta yok okunanı taşımaz. Eski kısım da
        bu yüzden (gün, kaynak) başına tek satıra iner.
        """
        sinir = self._gecmis_penceresi_baslangici()
        pencere = (self.db.query(PriceReading.ts, PriceReading.fiyat,
                                 PriceReading.source_id, PriceReading.stokta_var)
                   .filter(PriceReading.product_id == product_id,
                           PriceReading.ts >= sinir)
                   .order_by(PriceReading.ts).all())
        satirlar = (analiz.okuma_satiri(ts, f, s, stokta)
                    for ts, f, s, stokta in pencere)
        return (self._eski_gunluk_minimumlar(product_id, sinir)
                + [o for o in satirlar if o is not None])

    @staticmethod
    def _gecmis_penceresi_baslangici() -> datetime:
        """Pencerenin ilk Türkiye gününün gece yarısı, naive UTC olarak. Gün
        sınırına denk geldiği için hiçbir gün iki parçaya bölünmez."""
        ilk_gun = tr_bugun() - timedelta(days=GECMIS_PENCERE_GUN)
        return (datetime.combine(ilk_gun, time.min, tzinfo=TR)
                .astimezone(UTC).replace(tzinfo=None))

    def _tr_gun_ifadesi(self):
        """`PriceReading.ts`'nin Türkiye takvim günü, SQL ifadesi olarak.

        Postgres: saat dilimi veritabanıyla tam (tarihî yaz saati dahil).
        SQLite: saat dilimi veritabanı yok; Türkiye Eylül 2016'dan beri sabit
        UTC+3 — o tarihten eski zaman damgalarında gün sınırı bir saat
        kayabilir (bu uygulamanın verisi o kadar eski değil).
        Bilinmeyen motor: None (çağıran ham satıra düşer).
        """
        motor = self.db.get_bind().dialect.name
        if motor == "postgresql":
            # Sabitler SQL'e gömülür (bağlı parametre değil): `timezone()`
            # text/interval aşırı yüklemeli, türü belirsiz parametre GROUP BY
            # içinde çözülemeyebilir.
            return func.date(func.timezone(
                literal_column("'Europe/Istanbul'"),
                func.timezone(literal_column("'UTC'"), PriceReading.ts)))
        if motor == "sqlite":
            return func.date(PriceReading.ts, "+3 hours")
        return None

    def _eski_gunluk_minimumlar(self, product_id: int,
                                sinir: datetime) -> list[analiz.Okuma]:
        """Pencereden eski okumalar, (Türkiye günü, kaynak) başına (en erken
        zaman damgası, o kaynağın o günkü en düşük fiyatı) —
        `gunluk_minimumlar`'ın göreceği değerin aynısı. `fiyat > 0`: o süzgeç
        `gunluk_minimumlar`'da da var. O gün yalnızca stokta-yok okunan
        kaynak `fiyat=None` satırı olarak gelir (V1, K82: taşımayı keser)."""
        gun = self._tr_gun_ifadesi()
        if gun is None:
            satirlar = (self.db.query(PriceReading.ts, PriceReading.fiyat,
                                      PriceReading.source_id,
                                      PriceReading.stokta_var)
                        .filter(PriceReading.product_id == product_id,
                                PriceReading.ts < sinir)
                        .order_by(PriceReading.ts).all())
            return [analiz.Okuma(ts=ts, fiyat=f or None, source_id=s)
                    for ts, f, s, stokta in satirlar if f or not stokta]
        ilk_ts = func.min(PriceReading.ts)
        en_dusuk = func.min(case((PriceReading.fiyat > 0, PriceReading.fiyat)))
        satirlar = (self.db.query(ilk_ts, en_dusuk, PriceReading.source_id)
                    .filter(PriceReading.product_id == product_id,
                            PriceReading.ts < sinir,
                            (PriceReading.fiyat > 0)
                            | PriceReading.stokta_var.is_(False))
                    .group_by(gun, PriceReading.source_id)
                    .order_by(ilk_ts)
                    .all())
        return [analiz.Okuma(ts=ts, fiyat=f, source_id=s) for ts, f, s in satirlar]

    def _sonraki_aralik(self, urun: Product,
                        gecmis: list[analiz.Okuma] | None = None) -> int:
        """Uyarlanabilir sıklık — maliyetin kontrol edildiği yer.

        SIK tara: hedefine yakın (birazcık düşse alarm olacak) ya da fiyatı
        oynak ürünler. SEYREK tara: kimsenin hedefine yakın olmayan, aylardır
        kıpırdamayan ürünler.
        """
        fiyat = urun.guncel_fiyat
        if fiyat is None:
            return ARALIK_MIN_DK          # okunamıyorsa sık dene, sorunu gör

        # F5 — hedefe yakınlık etkin fiyatla (izleyenin ek maliyeti dahil):
        # "hedefle her kıyas etkin" kuralı. Duraklatılmış ve kilitli ("aldım")
        # izlemenin hedefi sayılmaz: kimse o eşikten alarm beklemiyor
        # (odak sıralamasıyla aynı kural). DİKKAT: koruma eşiğini veren
        # `_en_dusuk_hedef` yalnızca duraklatılmışı dışlar, kilitliyi dışlamaz.
        mesafeler = [abs(ek_maliyetle(fiyat, w.ek_maliyet) - w.hedef_fiyat) / fiyat * 100
                     for w in urun.watches
                     if w.hedef_fiyat and w.aktif is True and not w.kilitli]
        if mesafeler and min(mesafeler) <= HEDEFE_YAKIN_YUZDE:
            return ARALIK_MIN_DK

        okumalar = self._okuma_gecmisi(urun.id) if gecmis is None else gecmis
        gunluk = analiz.gunluk_minimumlar(okumalar)
        if len(gunluk) >= 7:
            son_hafta = [v for g, v in gunluk.items()
                         if (tr_bugun() - g).days <= 7]
            if son_hafta and max(son_hafta) > 0:
                oynaklik = (max(son_hafta) - min(son_hafta)) / max(son_hafta)
                if oynaklik < 0.01:       # bir haftadır %1'den az oynamış
                    return ARALIK_MAKS_DK
        return 180                        # varsayılan: 3 saat
