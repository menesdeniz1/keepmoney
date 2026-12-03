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
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import case, exists, func, literal_column, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import ObjectDeletedError

from . import analiz, ayikla, karar, olcumler, siteler
from .cekici import Cekici
from .fiyat import ek_dahil_metni, ek_maliyetle, kisa_tl, tl
from .models import Alert, DomainHealth, PriceReading, Product, Source, Watch, set_uyeleri
from .robots import RobotsKapisi
from .servisler import izleme as izleme_svc
from .servisler import setler as set_svc
from .servisler import urun as urun_svc
from .throttle import HostThrottle
from .zaman import (
    TR,
    sessiz_saat_bitisi,
    sessiz_saat_mi,
    tr_bugun,
    tr_gun,
    utc_simdi,
)

log = logging.getLogger("keepmoney.worker")

# ── Bildirim politikası ──────────────────────────────────────────
# Aynı uyarı bu süre geçmeden tekrarlanmaz. Yalnızca SET bütçe uyarısı
# (`_tek_set_uyarisi`) için — HEDEF/YÜZDE'nin kendi bekleme süresi BACKLOG
# E4'ten itibaren `Watch.yeniden_kur_gun` (kullanıcı seçimi, gün cinsinden,
# bkz. `YENIDEN_KUR_VARSAYILAN_GUN`). Setlerin kendi `yeniden_kur_gun`ü
# yok (F epiği), bu yüzden set bildirimleri hâlâ bu sabit süreyi kullanır.
HATIRLATMA_DK = 240                  # 4 saat

# BACKLOG E4: kullanıcı `yeniden_kur_gun`u hiç seçmediyse (None) bu
# varsayılan uygulanır — E1'in kendi şema yorumunda yazılıydı ("varsayılan
# 7"). Eski `HATIRLATMA_DK` (4 saat) HEDEF/YÜZDE için ÇOK sıktı; Keepa'nın
# "günde bir" felsefesine yakın bir varsayılana geçildi.
YENIDEN_KUR_VARSAYILAN_GUN = 7

# Cooldown içinde olsa bile fiyat bu kadar daha düşerse yeniden bildir.
# `yeniden_kur_gun == 0` ("hiç") bu istisnayı da KAPSAR — kullanıcı açıkça
# "bir daha rahatsız etme" dedi.
EK_DUSUS_YUZDE = 3.0

# Aynı izlemeye bu süre içinde ikinci bir DIP uyarısı gitmez (bkz.
# `_yakin_dip_uyarisi_var`). Şemada DIP'e özel bekleme alanı yok; son DIP
# kaydı `Alert` tablosundan okunur.
DIP_BEKLEME_SAAT = 24

# "Aldım"dan sonraki uyarı penceresi (E1; bkz. `_alim_sonrasi_uyarisi`).
# Kural ve gün sayısı serviste (`servisler/izleme.py`); ad burada da
# erişilebilir kalsın diye içe aktarılır.
ALIM_SONRASI_GUN = izleme_svc.ALIM_SONRASI_GUN

# Sessiz saatler (Türkiye saati): uyarı yazılır, Telegram iletimi bitişe
# ertelenir. ACİL eşiği bunu deler.
SESSIZ_BASLANGIC, SESSIZ_BITIS = 0, 8

# ── Uyarlanabilir tarama sıklığı ─────────────────────────────────
# Ölçeklenmenin anahtarı: her ürünü saatte bir taramak 500 kullanıcıda
# imkânsız. Hedefe yakın / oynak ürün sık, aylardır kıpırdamayan seyrek taranır.
ARALIK_MIN_DK = 30
ARALIK_MAKS_DK = 1440                # 24 saat
HEDEFE_YAKIN_YUZDE = 10.0            # hedefin %10 yakınındaki ürün "sıcak"

# ── Bozuk kaynak eşikleri ────────────────────────────────────────
# Kullanıcıya "bu ürünün fiyatını artık okuyamıyorum" demeden önce kaç tur
# beklenir. Tek turluk arıza gürültüdür (site bakımda olabilir); ÜST ÜSTE
# tekrarlayan arıza haberdir.
BOZUK_HATA_ESIGI = 3                 # üst üste indirilemeyen sayfa
BOZUK_SUPHE_ESIGI = 2                # üst üste yapısal olarak saçma fiyat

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


@dataclass
class TaramaSonucu:
    taranan_urun: int = 0
    okunan_kaynak: int = 0
    basarisiz_kaynak: int = 0
    ertelenen_kaynak: int = 0
    fiyat_degisen: int = 0
    uretilen_uyari: int = 0
    hatalar: list[str] = field(default_factory=list)


class Tarayici:
    def __init__(self, db: Session, cekici: Cekici,
                 throttle: HostThrottle | None = None,
                 robots: RobotsKapisi | None = None,
                 durdurma: threading.Event | None = None):
        self.db = db
        self.cekici = cekici
        self.throttle = throttle or HostThrottle()
        self.robots = robots or RobotsKapisi()
        # Nazik kapanma: zamanlayıcı SIGTERM'de bunu set eder, `tur_calistir`
        # her ürün arasında bakar. Verilmezse tur her zaman sonuna kadar koşar.
        self.durdurma = durdurma
        # `urun_tara` süresince ürün başına bir kez hesaplanan en düşük hedef
        # (bkz. `_en_dusuk_hedef`).
        self._hedef_onbellegi: dict[int, float | None] = {}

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

    def _sonucu_kaydet(self, host: str, sonuc: str) -> None:
        """Domain sağlığını DB'ye, sayacı Prometheus'a yazar.

        İkisi de gerekli: Prometheus anlık/kısa vadeli uyarı için, DB satırı
        kullanıcıya gösterilen "hangi mağaza sorunlu" paneli için (Prometheus
        tarihçesi bu ürün için tutulmuyor).
        """
        olcumler.kaynak_okuma.labels(domain=host, sonuc=sonuc).inc()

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
            return None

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
            self._sonucu_kaydet(kaynak.host, "robots")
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
        with olcumler.okuma_suresi.labels(domain=kaynak.host).time():
            cekim = self.cekici.cek(kaynak.url, kural)

        if cekim.engellendi:
            ceza = self.throttle.cezalandir(kaynak.host)
            log.warning("%s bot koruması — %.0f dk geri çekilme",
                        kaynak.host, ceza / 60)
            kaynak.durum = "ENGELLI"
            self._basarisizlik_say(kaynak)
            kaynak.son_kontrol = utc_simdi()
            self._sonucu_kaydet(kaynak.host, "engelli")
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host,
                                       engelli=True)

        if not cekim.html:
            kaynak.durum = "HATA"
            self._basarisizlik_say(kaynak)
            kaynak.son_kontrol = utc_simdi()
            self._sonucu_kaydet(kaynak.host, "hata")
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host)

        c = ayikla.cikar(cekim.html, kural, cekim.http_kodu)

        if c.engelli:
            self.throttle.cezalandir(kaynak.host)
            kaynak.durum = "ENGELLI"
            self._basarisizlik_say(kaynak)
            kaynak.son_kontrol = utc_simdi()
            self._sonucu_kaydet(kaynak.host, "engelli")
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host,
                                       engelli=True)

        if c.olu:
            kaynak.durum = "OLU"
            kaynak.son_kontrol = utc_simdi()
            self._sonucu_kaydet(kaynak.host, "olu")
            log.warning("Ölü kaynak: %s", kaynak.url)
            return karar.KaynakOkumasi(url=kaynak.url, host=kaynak.host, olu=True)

        if c.stok_yok:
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
            self._sonucu_kaydet(kaynak.host, "stok_yok")
            log.info("Stokta yok: %s", kaynak.url)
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
            self._sonucu_kaydet(kaynak.host, "reddedildi")
            log.info("%s okuması kullanılmadı (%s): %s",
                     kaynak.host, sebep, tl(c.fiyat))
            okuma.ekstra["reddedildi"] = sebep
            return okuma

        kaynak.durum = "OK"
        kaynak.hata_serisi = 0
        # Kaynak düzeldi: bir dahaki bozulmada kullanıcı yeniden uyarılabilsin.
        kaynak.bozuk_uyarildi = False
        kaynak.son_fiyat = c.fiyat
        self._sonucu_kaydet(kaynak.host, "ok")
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

    # ── ürün tarama ──────────────────────────────────────────────

    def _kaynaklari_oku(self, urun: Product, sonuc: TaramaSonucu
                        ) -> tuple[list[karar.KaynakOkumasi], int]:
        """Ürünün kaynaklarını okur.

        Dönüş: (fiyatı kabul edilen okumalar, sayfası gerçekten okunan kaynak
        sayısı). İkincisi fiyatı kabul edilenlerle birlikte stokta-yok ve
        teyit bekleyen (`beklemede`) okumaları da sayar — site yanıt verdi,
        ürün "kontrol edildi". Ertelenen, engellenen, inemeyen, fiyatı
        bulunamayan ve çöken kaynaklar sayılmaz.
        """
        okumalar: list[karar.KaynakOkumasi] = []
        yanit_alinan = 0

        # Toplayıcı kaynaklar önce: tek sayfada N satıcının en ucuzu var,
        # bütçe biterse en değerli okuma elde kalmış olur.
        kaynaklar = sorted(urun.sources,
                           key=lambda k: (not siteler.toplayici_mi(k.url), k.id))

        for kaynak in kaynaklar:
            try:
                okuma = self.kaynak_oku(kaynak)
            except Exception as e:                   # bir kaynak diğerlerini iptal etmesin
                log.error("%s okunamadı: %s", kaynak.url, e)
                sonuc.hatalar.append(f"{kaynak.host}: {type(e).__name__}")
                sonuc.basarisiz_kaynak += 1
                # Her tur çöken kaynak da bozuktur: sayaç artmazsa KAYNAK_BOZUK
                # hiç tetiklenmez. `durum`a dokunulmaz (neden bilinmiyor).
                self._basarisizlik_say(kaynak)
                continue
            if okuma is None:
                sonuc.ertelenen_kaynak += 1
                continue
            sonuc.okunan_kaynak += 1
            reddedildi = okuma.ekstra.get("reddedildi")
            if okuma.fiyat is None or reddedildi:
                sonuc.basarisiz_kaynak += 1
            else:
                okumalar.append(okuma)
            if ((okuma.fiyat is not None and not reddedildi)
                    or reddedildi == "beklemede" or okuma.ekstra.get("stok_yok")):
                yanit_alinan += 1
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
        return okumalar, yanit_alinan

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

        self._hedef_onbellegi = {urun.id: self._en_dusuk_hedef(urun.id)}
        try:
            okumalar, yanit_alinan = self._kaynaklari_oku(urun, sonuc)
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
        urun.kontrol_araligi_dk = (self._sonraki_aralik(urun, gecmis)
                                   if yanit_alinan else ARALIK_MIN_DK)
        urun.sonraki_kontrol = utc_simdi() + timedelta(
            minutes=urun.kontrol_araligi_dk)
        self.db.commit()

    # ── bozuk kaynak bildirimi ───────────────────────────────────

    def _bozuk_kaynak_uyar(self, urun: Product) -> int:
        """"Bu ürünün fiyatını artık okuyamıyorum" bildirimi.

        NEDEN ÜRÜN SEVİYESİNDE: bir kaynak bozulsa da ürünün başka çalışan
        kaynağı varsa kullanıcının umurunda değildir — doğru fiyatı görmeye
        devam eder. Haber değeri, ürünün HİÇBİR kaynağından fiyat
        gelmemesindedir; ekranda duran fiyat o andan itibaren bayattır ve
        kullanıcı bunu bilmeden eski fiyata güvenir.

        `karar.dogrula` "bozuk" dediğinde durumu zaten işaretliyordu ama bu
        bildirim hiç üretilmiyordu: durum makinesi vardı, çıktısı yoktu.
        """
        bozuklar = [k for k in urun.sources if self._kaynak_bozuk_mu(k)]
        if not bozuklar:
            return 0
        if all(k.bozuk_uyarildi for k in bozuklar):
            return 0                      # bu arıza için zaten haber verildi

        izleyenler = self.db.query(Watch).filter(
            Watch.product_id == urun.id, Watch.aktif.is_(True)).all()

        sebepler = ", ".join(sorted({self._bozuk_sebebi(k) for k in bozuklar}))
        for w in izleyenler:
            self._uyari_ekle(
                w, "KAYNAK_BOZUK", f"⚠️ {urun.ad} — fiyat okunamıyor",
                f"Bu ürünün fiyatı {len(bozuklar)} kaynakta okunamıyor "
                f"({sebepler}). Ekranda görünen fiyat güncel olmayabilir; "
                "mağaza sayfasını kendin kontrol et.")

        # Bayrak, izleyeni olmasa bile düşer: kaynak durumu kullanıcıdan
        # bağımsız bir olgudur.
        for k in bozuklar:
            k.bozuk_uyarildi = True
        return len(izleyenler)

    @staticmethod
    def _kaynak_bozuk_mu(kaynak: Source) -> bool:
        """Geçici arıza mı, kalıcı bozukluk mu?

        `hata_serisi` bu kontrol için tutuluyordu ama HİÇ OKUNMUYORDU —
        artırılıp sıfırlanan, hiçbir karara girmeyen bir sayaçtı.
        """
        return (kaynak.durum == "OLU"
                or (kaynak.hata_serisi or 0) >= BOZUK_HATA_ESIGI
                or (kaynak.asiri_supheli_seri or 0) >= BOZUK_SUPHE_ESIGI)

    @staticmethod
    def _bozuk_sebebi(kaynak: Source) -> str:
        if kaynak.durum == "OLU":
            return "sayfa kaldırılmış"
        if (kaynak.asiri_supheli_seri or 0) >= BOZUK_SUPHE_ESIGI:
            return "okunan fiyat gerçekçi değil"
        # `son_guven` YALNIZCA sayfa indirilip ayrıştırıldığında yazılır
        # (indirilemeyen sayfada eski değeri kalır). "yok" görmek, sayfanın
        # AÇILDIĞI ama fiyatın bulunamadığı anlamına gelir — kullanıcıyı
        # "sayfaya erişilemiyor" diye yanlış yere yollamamak için ayrıldı:
        # biri ağ/erişim sorunu, diğeri mağazanın sayfa değiştirmesi.
        if kaynak.son_guven == "yok":
            return "sayfa açılıyor ama fiyat bulunamıyor"
        return "sayfaya erişilemiyor"

    def tur_calistir(self, limit: int = 100) -> TaramaSonucu:
        """Bir tarama turu. Zamanlayıcı bunu periyodik çağırır.

        Durdurma olayı (verildiyse) her ürünün ÖNCESİNDE kontrol edilir:
        SIGTERM yalnızca bir sonraki uykuyu kesiyordu, thread'de koşan tur 50
        ürünü (her biri ağ beklemeli) bitirene kadar sürüyor ve konteyner
        çoğu zaman SIGKILL ile kesiliyordu. Taranmayan ürünlerin sırası
        (`sonraki_kontrol`) değişmez, sonraki açılışta ilk onlar taranır.

        Her ürün taranmadan önce KİRALANIR (`_kirala`); kirası alınamayan
        ürünü başka bir worker tarıyordur ya da az önce taramıştır — atlanır.
        Kira tarama bitince, hatada da, kaldırılır.
        """
        sonuc = TaramaSonucu()
        for urun in self.taranacak_urunler(limit):
            if self.durdurma is not None and self.durdurma.is_set():
                log.info("Durdurma istendi, tur erken bitiyor (%d ürün tarandı)",
                         sonuc.taranan_urun)
                break
            try:
                urun_id = urun.id     # çağrıdan sonra nesne expire olmuş olur
            except ObjectDeletedError:
                # Liste seçildikten sonra (önceki ürünlerin taraması sürerken)
                # başka bir süreç ürünü sildi: öğe atlanır, tur sürer.
                log.info("Ürün tur sırasında silinmiş, atlandı")
                continue
            if not self.kirala_ve_tara(urun, sonuc):
                log.debug("Ürün başka bir worker'da, atlandı: id=%s", urun_id)
        return sonuc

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
            return False
        kira = self._kirala(urun_id, sira_sarti=sira_sarti)
        if kira is None:
            return False
        try:
            self.urun_tara(urun, sonuc)
        except Exception as e:
            self.db.rollback()
            log.exception("Ürün taranamadı: %s", urun_ad)
            sonuc.hatalar.append(f"{urun_ad}: {type(e).__name__}: {e}")
            self._hatali_urunu_ertele(urun_id)
        except BaseException:
            # Ctrl+C / SystemExit: kirayı bırakan commit, yarım kalmış
            # taramanın bekleyen değişikliklerini de (ilk kaynağın okuması
            # yazılmış, ürünün fiyatı yazılmamış) kalıcılaştırırdı.
            self.db.rollback()
            raise
        finally:
            self._kirayi_birak(urun_id, kira)
        return True

    def _hatali_urunu_ertele(self, urun_id: int) -> None:
        """Taranırken patlayan ürünün sırasını ileri atar.

        Geri alma `sonraki_kontrol`'ü de eski (geçmiş) değerine döndürür; ürün
        her turda yeniden İLK sıraya gelir, aynı hatayı tekrarlar ve bütçenin
        başını yer. AYRI bir işlemde `ARALIK_MIN_DK` sonrasına ertelenir —
        "okunamıyorsa sık dene" ile aynı süre: sorun geçiciyse kısa sürede
        tekrar denenir, kalıcıysa diğer ürünlerin önünü kesmez.
        """
        try:
            (self.db.query(Product).filter(Product.id == urun_id)
             .update({Product.sonraki_kontrol:
                      utc_simdi() + timedelta(minutes=ARALIK_MIN_DK)},
                     synchronize_session=False))
            self.db.commit()
        except Exception:
            self.db.rollback()
            log.exception("Hatalı ürün ertelenemedi: id=%s", urun_id)

    # ── uyarı üretimi ────────────────────────────────────────────

    def uyari_uret(self, urun: Product, eski_fiyat: float | None,
                   gecmis: list[analiz.Okuma] | None = None,
                   baglam: analiz.Baglam | None = None,
                   fiyat_okundu: bool = True) -> int:
        """Ürünün fiyatı güncellendikten sonra izleyicilere uyarı üretir.

        Uyarı KİŞİSELDİR: aynı fiyat düşüşü, hedefi 50.000 olan kullanıcı için
        alarm, hedefi 40.000 olan için değildir. Bu yüzden döngü Watch üstünde.

        `gecmis` ve `baglam` dışarıdan verilebilir: `urun_tara` ikisini de
        bir kez hesaplayıp buraya, `_sonraki_aralik`e ve (BACKLOG A2)
        `Product` sütunlarına geçirir. Burada `baglam=None` verilirse (örn.
        bu metot tek başına çağrılırsa) kendi hesabını yapar — eski davranış
        korunur.

        `fiyat_okundu=False`: fiyat bu tur OKUNAMADI, `guncel_fiyat` bayat.
        Fiyata dayalı uyarıların hiçbiri üretilmez; yalnızca set uyarısı
        değerlendirilir.
        """
        fiyat = urun.guncel_fiyat
        if fiyat is None:
            return 0

        okumalar = self._okuma_gecmisi(urun.id) if gecmis is None else gecmis
        if baglam is None:
            baglam = analiz.fiyat_baglami(okumalar, fiyat)
        dip_kirildi, onceki_dip, _ = analiz.dip_kirildi_mi(okumalar, fiyat)

        uretilen = 0
        for w in self.db.query(Watch).filter(
                Watch.product_id == urun.id, Watch.aktif.is_(True)).all():
            uretilen += self._watch_uyarilari(
                w, urun, fiyat, eski_fiyat, baglam, dip_kirildi, onceki_dip,
                fiyat_okundu=fiyat_okundu)
        return uretilen

    def _watch_uyarilari(self, w: Watch, urun: Product, fiyat: float,
                         eski_fiyat: float | None, baglam, dip_kirildi: bool,
                         onceki_dip: float | None,
                         fiyat_okundu: bool = True) -> int:
        simdi = utc_simdi()

        if w.sustur_bitis and w.sustur_bitis > simdi:
            return 0

        if not fiyat_okundu:
            # Bayat fiyatla ne hedef/acil ne yüzde ne dip ne sahte indirim:
            # bunların hepsi "fiyat ŞU AN bu" iddiasıdır. Sessiz saat kuralı
            # set uyarısı için olduğu gibi geçerli (acil bayrağı yok):
            # yazılır, iletimi sabaha ertelenir.
            return self._set_uyarisi(w, simdi, self._iletim_ertelemesi(simdi))

        if w.kilitli:
            # E1 — "aldım" denen ürüne fiyat uyarısı (hedef/acil, yüzde, dip,
            # sahte indirim) gitmez: kullanıcı artık bu ürünün fiyatını
            # beklemiyor. Set uyarısı sürer — üye sete ödenen fiyatla girer
            # (`setler.uye_fiyati`). Acil olamayacağı için sessiz saat
            # kuralı normal: yazılır, iletimi ertelenir.
            #
            # Tek istisna ALIM_SONRASI: alımdan sonraki ilk günlerde fiyat
            # ödenenin altına inerse BİR kez haber verilir (iade/fiyat farkı
            # fırsatı). `son_bildirim_*`a dokunulmaz.
            erteleme = self._iletim_ertelemesi(simdi)
            uretilen = self._alim_sonrasi_uyarisi(w, urun, fiyat, simdi, erteleme)
            return uretilen + self._set_uyarisi(w, simdi, erteleme)

        # F5 — hedef/acil ETKİN fiyatla (ürün fiyatı + ek maliyet; kural
        # `izleme_svc.etkin_fiyat`). `_hatirlatma_zamani` ve
        # `son_bildirim_fiyat` HAM kalır: HEDEF ve YUZDE ortak freni
        # kullanıyor, biri etkin biri ham yazılırsa "ek düşüş"
        # karşılaştırması bozulur.
        etkin = ek_maliyetle(fiyat, w.ek_maliyet)
        acil = bool(w.acil_fiyat and etkin <= w.acil_fiyat)
        hedefte = bool(w.hedef_fiyat and etkin <= w.hedef_fiyat)

        # BACKLOG E2: mutlak hedefi BİLMEYEN kullanıcının doğal ifadesi
        # ("%15 düşerse haber ver"). Referans 90 GÜNLÜK MEDYAN — "en son
        # gördüğüm fiyat" referans alınırsa yükselip düşen fiyat sahte
        # uyarı üretir (E1'in model yorumunda not edilen gerekçe). Medyan
        # az veriyle güvenilmez — `gun_sayisi >= 7` şartı DIP kuralıyla
        # AYNI eşik.
        yuzde_esik_asildi = bool(
            w.dusus_yuzdesi and baglam and baglam.gun_sayisi >= 7
            and baglam.medyan90 > 0
            and fiyat <= baglam.medyan90 * (1 - w.dusus_yuzdesi / 100)
        )

        # SESSİZ SAAT uyarının YAZILMASINI değil Telegram'a İLETİMİNİ yönetir
        # (MIMARI K69). Uyarı her saatte yazılır — web'de ve CLI'da
        # hemen görünür, bekleme frenleri (`son_bildirim_ts`, DIP 24 saat,
        # set 4 saat) de işler, yani sabah aynı olay için ikinci uyarı
        # çıkmaz. Sessiz saatte yazılan normal uyarı `iletim_sonrasi` ile
        # sessiz saatin bitişine ertelenir; gönderici o ana kadar seçmez.
        # ACİL geçişte erteleme yok: o geçişin bütün uyarıları hemen gider.
        # "ACİL geçiş" = ACİL uyarısı GERÇEKTEN yazıldı (aşağıda); eşikte olup
        # fren yüzünden yazılmadıysa gece ertelemesi sürer.
        #
        # Eskiden uyarı hiç yazılmıyordu ("durum güncellenmediği için sabah
        # kendiliğinden tetiklenir" varsayımı). Worker elle açıldığı için
        # sabah taraması çoğu zaman yoktu ve olay kayboluyordu.
        erteleme = self._iletim_ertelemesi(simdi)

        uretilen = 0

        # Bildirim metni TEK YERDEN üretilir (analiz.yorum) — aynı cümle
        # web kartında, bot mesajında ve e-postada birebir aynı çıksın.
        aciklama = analiz.yorum(baglam, fiyat)
        tek_satici = self._tek_satici_satiri(urun)
        saglik = self._kural_sagligi_satiri(urun)

        # Sıra acil → hedef → yüzde → dip (BACKLOG E2) — `elif` zinciri
        # AYNI taramada birden fazla uyarı çıkmasını engelliyor. Acil'in
        # kendi dalı YOK: `acil_fiyat` her zaman `hedef_fiyat`ın altında
        # kurulur (arayüz/bot bunu zorunlu kılar), yani acil'e inen fiyat
        # hedefe de inmiş demektir — `acil` burada yalnızca HEDEF dalının
        # emoji/cooldown'unu değiştiren bir BAYRAK.
        if hedefte and self._hatirlatma_zamani(w, fiyat, simdi, acil):
            onek = "🚨 ACİL — " if acil else "🎯 "
            if acil:
                erteleme = None
                # ACİL sessiz saati bu izleme için DELER: gece ertelenmiş
                # uyarıları (ör. 02:00'nin "🎯 45.000"i) 08:00'de eski
                # fiyatla tek başına gitmesin, ACİL ile birlikte şimdi
                # gitsin (gönderici `created_at` sırasıyla iletir).
                self._ertelenmisleri_serbest_birak(w, simdi)
            self._uyari_ekle(
                w, "HEDEF", f"{onek}{urun.ad}",
                f"{ek_dahil_metni(fiyat, w.ek_maliyet)} (hedef {tl(w.hedef_fiyat)}) · "
                f"{urun.guncel_satici}\n{aciklama}{saglik}{tek_satici}",
                simdi=simdi, iletim_sonrasi=erteleme)
            w.son_bildirim_ts = simdi
            w.son_bildirim_fiyat = fiyat
            uretilen += 1

        elif yuzde_esik_asildi and self._hatirlatma_zamani(w, fiyat, simdi, False):
            gercek_dusus = (baglam.medyan90 - fiyat) / baglam.medyan90 * 100
            self._uyari_ekle(
                w, "YUZDE", f"📉 {urun.ad} medyanın %{w.dusus_yuzdesi} altına düştü",
                f"{tl(fiyat)} — 90 günlük medyan {tl(baglam.medyan90)}'ın "
                f"%{gercek_dusus:.0f} altında · {urun.guncel_satici}\n{aciklama}"
                f"{saglik}{tek_satici}",
                simdi=simdi, iletim_sonrasi=erteleme)
            w.son_bildirim_ts = simdi
            w.son_bildirim_fiyat = fiyat
            uretilen += 1

        # Hedefe inmese bile haber değeri olan olay — ürünün ana vaadi bu.
        # `dip_kirildi` gün boyunca HER taramada True kalır (bugün hariç
        # tutulan dip kırılmış olarak durur) ve bu dalın bekleme süresi
        # yoktu: fiyat hiç değişmese de her tur yeni DIP uyarısı yazılıyordu.
        # Şema değiştirmeden fren: son 24 saatte bu izlemeye DIP gittiyse yok.
        elif (dip_kirildi and onceki_dip and baglam and baglam.gun_sayisi >= 7
              and not self._yakin_dip_uyarisi_var(w, simdi)
              and not self._ayni_fiyat_icin_bildirildi(w, fiyat, simdi)):
            sure = baglam.en_dusuk_gun
            baslik = (f"📉 {urun.ad} son {sure} günün en düşüğünde"
                      if sure >= 7 else f"📉 {urun.ad} dip kırdı")
            self._uyari_ekle(
                w, "DIP", baslik,
                f"{tl(fiyat)} — önceki dip {tl(onceki_dip)} · "
                f"{urun.guncel_satici}\n{aciklama}{saglik}{tek_satici}",
                simdi=simdi, iletim_sonrasi=erteleme)
            uretilen += 1

        if baglam and baglam.sahte_indirim and eski_fiyat and fiyat < eski_fiyat:
            self._uyari_ekle(
                w, "SAHTE_INDIRIM", f"🎭 {urun.ad} — sahte indirim",
                f"Fiyat {tl(eski_fiyat)} → {tl(fiyat)} düştü ama 90 günün "
                f"medyanı {tl(baglam.medyan90)}. Önce şişirilmiş olabilir."
                f"{saglik}",
                simdi=simdi, iletim_sonrasi=erteleme)
            uretilen += 1

        uretilen += self._set_uyarisi(w, simdi, erteleme)
        return uretilen

    @staticmethod
    def _iletim_ertelemesi(simdi: datetime) -> datetime | None:
        """Sessiz saatteysek uyarının iletileceği an (sessiz saatin bitişi),
        değilsek None (hemen).

        "Sessiz saatte mi" kararı `sessiz_saat_mi`'ye sorulur (testler saati
        onunla sabitliyor); bitiş anı geçişin TEK `simdi`'sinden hesaplanır.
        İkisi bir an ayrışırsa (sınırda) `sessiz_saat_bitisi` None döner →
        erteleme yok: sınırdaki (00:00 / 08:00) bir uyarı hemen iletilir."""
        if not sessiz_saat_mi(SESSIZ_BASLANGIC, SESSIZ_BITIS):
            return None
        return sessiz_saat_bitisi(SESSIZ_BASLANGIC, SESSIZ_BITIS, simdi)

    def _hatirlatma_zamani(self, w: Watch, fiyat: float, simdi: datetime,
                           acil: bool) -> bool:
        """Mükerrer bildirim freni. ACİL cooldown beklemez ama kendi 3 saatlik
        freni vardır.

        BACKLOG E4: normal (HEDEF/YÜZDE) bekleme artık `w.yeniden_kur_gun`e
        (gün) göre — kullanıcı hiç seçmediyse `YENIDEN_KUR_VARSAYILAN_GUN`.
        `0` ("hiç") HEDEF/YUZDE için MUTLAK dur demektir: bir kez bildirildikten
        sonra bir daha ASLA — ek düşüş istisnası dahil, kullanıcı açıkça
        "rahatsız etme" dedi. ACİL eşiği ayrıca ve bilerek konmuş ikinci bir
        eşiktir: "hiç" iken ACİL, önceki bildirim ACİL düzeyinde DEĞİLSE (ör.
        900'de HEDEF, sonra 700'de ACİL) BİR kez gider; ACİL düzeyinde bir
        bildirimden sonra bir daha gitmez (3 saatlik tekrar ve ek düşüş
        istisnası yok).
        """
        if w.son_bildirim_ts is None:
            return True
        if w.yeniden_kur_gun == 0:
            if not acil:
                return False
            # `son_bildirim_fiyat` HAM yazılır; ACİL kararı ETKİN fiyatla
            # (`ek_maliyetle`) verilir — aynı terimle karşılaştırılır.
            onceki_acil = bool(
                w.son_bildirim_fiyat and w.acil_fiyat
                and ek_maliyetle(w.son_bildirim_fiyat, w.ek_maliyet)
                <= w.acil_fiyat)
            return not onceki_acil
        gecen = simdi - w.son_bildirim_ts
        if acil:
            # ACİL freni kullanıcıya HENÜZ ULAŞMAMIŞ bildirimi saymaz: gece
            # yazılıp sabaha ertelenen normal HEDEF de `son_bildirim_ts`i
            # günceller; fren onu sayarsa 03:00'teki ACİL bastırılır ve gece
            # hiçbir şey gitmezdi (K69).
            if self._son_fiyat_uyarisi_ertelenmis(w, simdi):
                return True
            return gecen > timedelta(hours=3)
        kur_gun = (w.yeniden_kur_gun if w.yeniden_kur_gun is not None
                  else YENIDEN_KUR_VARSAYILAN_GUN)
        if gecen > timedelta(days=kur_gun):
            return True
        # Cooldown içinde olsa da fiyat belirgin şekilde daha düştüyse bildir
        if w.son_bildirim_fiyat:
            return fiyat <= w.son_bildirim_fiyat * (1 - EK_DUSUS_YUZDE / 100)
        return False

    def _son_fiyat_uyarisi_ertelenmis(self, w: Watch, simdi: datetime) -> bool:
        """Bu izlemenin EN SON HEDEF/YUZDE uyarısı (`created_at`, eşitlikte
        `id` azalan) hâlâ iletilmemiş VE ertelenmiş mi (`iletim_sonrasi >
        simdi`)?

        "Herhangi bir ertelenmiş uyarı" değil, bilerek EN SON HEDEF/YUZDE:
        `son_bildirim_ts`i yalnızca bu iki tür günceller. Böylece ACİL
        yazılıp serbest kalınca sonraki taramada fren yeniden işler; 3 saat
        içinde iletilmiş bir ACİL'den sonra araya giren ertelenmiş DIP/SET
        uyarısı da freni delmez."""
        son = (self.db.query(Alert.telegram_gonderildi, Alert.iletim_sonrasi)
               .filter(Alert.watch_id == w.id,
                       Alert.tur.in_(("HEDEF", "YUZDE")))
               .order_by(Alert.created_at.desc(), Alert.id.desc())
               .first())
        return bool(son and not son.telegram_gonderildi
                    and son.iletim_sonrasi is not None
                    and son.iletim_sonrasi > simdi)

    def _ertelenmisleri_serbest_birak(self, w: Watch, simdi: datetime) -> None:
        """Bu izlemenin hâlâ ertelenmiş ve iletilmemiş uyarılarını (tür
        ayırmadan) hemen iletilebilir yapar. Başka izlemelere dokunmaz."""
        (self.db.query(Alert)
         .filter(Alert.watch_id == w.id,
                 Alert.telegram_gonderildi.is_(False),
                 Alert.iletim_sonrasi.isnot(None),
                 Alert.iletim_sonrasi > simdi)
         .update({Alert.iletim_sonrasi: None}, synchronize_session="fetch"))

    def _alim_sonrasi_uyarisi(self, w: Watch, urun: Product, fiyat: float,
                              simdi: datetime,
                              erteleme: datetime | None) -> int:
        """"Aldıktan sonra ucuzladı" (E1): kilitli izlemede, alımdan sonraki
        `ALIM_SONRASI_GUN` gün içinde (sınır dahil) okunan fiyat ödenenin
        ALTINA inerse tek uyarı.

        Alım zamanı bilinmeyen kilit (`kilit_ts` boş — göçten önce ham API ile
        kurulmuş) ya da ödenen fiyatı olmayan kilit uyarı almaz. "Tek uyarı"
        `Alert` tablosundan sorulur: bu kilidin penceresinde (`created_at >=
        kilit_ts`) ALIM_SONRASI yazıldıysa bir daha yok. `vazgec` + yeniden
        `aldim` yeni `kilit_ts` ile yeni pencere açar. Kapatmak için izleme
        duraklatılır (duraklatılmış izleme taranmaz, uyarı almaz).

        Kilit, ödenen fiyat ve pencere denetimi `izleme_svc.alim_sonrasi_bitisi`
        (web ve CLI'nin "haber verilir" sözüyle aynı kural)."""
        if izleme_svc.alim_sonrasi_bitisi(w, simdi) is None:
            return 0
        # F5 — `kilitli_fiyat` ödenen toplamdır (ek maliyet dahil): bugünkü
        # fiyat da ek maliyetiyle karşılaştırılır.
        etkin = ek_maliyetle(fiyat, w.ek_maliyet)
        if not etkin < w.kilitli_fiyat:
            return 0
        onceki = self.db.query(Alert.id).filter(
            Alert.watch_id == w.id, Alert.tur == "ALIM_SONRASI",
            Alert.created_at >= w.kilit_ts,
        ).first()
        if onceki is not None:
            return 0
        # Gün TAKVİM günüdür (Türkiye): dün 22:00'de alınıp bu sabah okunan
        # düşüş "bugün" değil "1 gün"dür; aynı gün okunana "0 gün" denmez.
        gun = (tr_gun(simdi) - tr_gun(w.kilit_ts)).days
        sure = ("Bugün aldın" if gun <= 0
                else f"Alımın üzerinden {gun} gün geçti")
        self._uyari_ekle(
            w, "ALIM_SONRASI", f"🧾 {urun.ad} aldıktan sonra ucuzladı",
            f"Ödediğin {tl(w.kilitli_fiyat)}, şimdi {tl(etkin)}"
            f"{' (ek maliyet dahil)' if w.ek_maliyet else ''} "
            f"({tl(w.kilitli_fiyat - etkin)} daha ucuz) · "
            f"{urun.guncel_satici}\n"
            f"{sure}; iade ya da fiyat farkı için satıcıya bakabilirsin."
            f"{self._kural_sagligi_satiri(urun)}{self._tek_satici_satiri(urun)}",
            simdi=simdi, iletim_sonrasi=erteleme)
        return 1

    @staticmethod
    def _tek_satici_satiri(urun: Product) -> str:
        """F6 — uyarı anında tek satıcı notu geçerliyse gövdeye eklenecek
        ayrı satır, değilse boş. Seçim, kural ve cümle `urun_svc`'de (bot
        kartı ve CLI ile aynı). Yalnızca metin: hangi uyarının üretildiğini
        değiştirmez."""
        not_ = urun_svc.tek_satici_cumlesi(urun_svc.pazar_ozeti(urun))
        return f"\n{not_}" if not_ else ""

    @staticmethod
    def _kural_sagligi_satiri(urun: Product) -> str:
        """F7 — fiyatı veren kaynağın (`guncel_kaynak_id`) sağlık notu varsa
        gövdeye eklenecek ayrı satır, yoksa boş. F6 tek satıcı satırından
        ÖNCE gelir (o son satır kalır). Yalnızca metin: uyarı bastırılmaz."""
        not_ = urun_svc.urun_saglik_notu(urun)
        return f"\n⚠️ {not_}" if not_ else ""

    @staticmethod
    def _baslik_isle(kaynak: Source, baslik: str | None) -> None:
        """F7 — başlık referansı ve "farklı başlık" serisi (kural
        `karar.baslik_izle`); yalnızca işaret, uyarı üretilmez."""
        kaynak.baslik_referans, kaynak.baslik_farkli_seri = karar.baslik_izle(
            kaynak.baslik_referans, baslik, kaynak.baslik_farkli_seri or 0)
        if baslik:
            kaynak.son_baslik = baslik

    def _yakin_dip_uyarisi_var(self, w: Watch, simdi: datetime) -> bool:
        """Bu izleme için son `DIP_BEKLEME_SAAT` içinde DIP uyarısı üretilmiş mi?"""
        return self.db.query(Alert.id).filter(
            Alert.watch_id == w.id, Alert.tur == "DIP",
            Alert.created_at >= simdi - timedelta(hours=DIP_BEKLEME_SAAT),
        ).first() is not None

    @staticmethod
    def _ayni_fiyat_icin_bildirildi(w: Watch, fiyat: float,
                                    simdi: datetime) -> bool:
        """Bu izlemeye son `DIP_BEKLEME_SAAT` içinde HEDEF/YUZDE gittiyse ve
        o bildirimin fiyatı bugünkünden düşük ya da eşitse: DIP aynı düşüşü
        ikinci kez haber vermek olur (HEDEF sonrası taramada HEDEF freni
        tutarken DIP zincirin sonraki halkasında yazılıyordu). Fiyat
        bildirilenin ALTINA inerse yeni bir olaydır; DIP'in kendi koşulları
        ve 24 saatlik freni (`_yakin_dip_uyarisi_var`) işler. 24 saatten
        eski bildirim sayılmaz: o fiyat artık bir önceki olaydır.
        """
        return bool(
            w.son_bildirim_ts and w.son_bildirim_fiyat
            and simdi - w.son_bildirim_ts < timedelta(hours=DIP_BEKLEME_SAAT)
            and fiyat >= w.son_bildirim_fiyat)

    def _set_uyarisi(self, w: Watch, simdi: datetime,
                     erteleme: datetime | None = None) -> int:
        """İzlemenin ÜYESİ OLDUĞU setlerin toplamı bütçenin altına indi mi?

        Bir izleme BİRDEN ÇOK sette olabilir (bkz. models.set_uyeleri) ve her
        set kendi bütçesini ayrı takip eder — "PC Toplama" 150.000'in altına
        inerken "Kara Cuma" 200.000'i aşıyor olabilir. Bu yüzden setler tek
        tek değerlendiriliyor ve ikisi de hedefteyse İKİ uyarı gider: farklı
        bütçelerin tutması ayrı bilgidir.

        Bekleme sayacı (`son_bildirim_ts`) SETİN üstünde duruyor, izlemenin
        değil — yani aynı set, farklı ürünleri üzerinden tekrar tekrar
        bildirim yollamıyor.

        `erteleme`: uyarının Telegram'a iletilebileceği en erken an (sessiz
        saat), None = hemen.
        """
        return sum(self._tek_set_uyarisi(w, s, simdi, erteleme)
                   for s in w.setler)

    def _tek_set_uyarisi(self, w: Watch, s, simdi: datetime,
                         erteleme: datetime | None = None) -> int:
        """Tek bir set için: toplam bütçenin altında mı, uyarı gitmeli mi?

        Tüm üyelerin fiyatı bilinmiyorsa ya da sette duraklatılmış KİLİTSİZ
        bir üye varsa toplam eksik/güvenilmez olacağı için sessiz kalınır —
        yanlış "hedefte!" demektense.
        """
        if not s.hedef_butce:
            return 0
        if s.son_bildirim_ts and simdi - s.son_bildirim_ts < timedelta(
                minutes=HATIRLATMA_DK):
            return 0

        # F3 — `uye_fiyati` fiyatı eski üyeyi "eksik" sayar; yaşı bu turun
        # zamanıyla ölçülür. Üretim oturumu `autoflush=False`: az önce bu
        # turda eklenen `PriceReading` henüz flush edilmemişse yaş sorgusu
        # onu görmez ve yeni taranan ürün "eski" görünür — önce flush.
        self.db.flush()
        urun_svc.fiyat_yasini_isle(
            self.db, (u.product for u in s.watches if not u.kilitli), simdi)

        fiyatlar: list[float] = []
        for uye in s.watches:
            # Duraklatılmış, kilitsiz üye = eksik üye: başka aktif izlemesi
            # yoksa ürünü artık taranmıyor (bkz. `taranacak_urunler`), fiyatı
            # ve kaynak durumu donmuş olabilir. Kilitli üye sabit
            # `kilitli_fiyat` ile girer, taramaya bağlı değil — engellemez.
            if uye.aktif is not True and not uye.kilitli:
                return 0
            # Üye fiyatı kuralı `setler.ozet` ile ORTAK (tek yerde): şu an
            # satın alınamayan üye de "eksik" sayılır.
            f = set_svc.uye_fiyati(uye)
            if f is None:
                return 0                       # eksik üye → hesap güvenilmez
            fiyatlar.append(f)

        # Toplam ve karşılaştırma KURUŞ düzeyinde, `setler.ozet` ile AYNI
        # yardımcılarla: float toplam bütçeye tam eşit seti "aştı" sayıyordu.
        toplam = set_svc.kurusla_topla(fiyatlar)
        if not set_svc.butce_icinde_mi(toplam, s.hedef_butce):
            return 0

        # Satırda TOPLAMA GİREN fiyat gösterilir (kilitli üyede kilitli
        # fiyat): eskiden güncel fiyat yazılıyordu, satırların toplamı yazan
        # toplamı tutmuyordu.
        parcalar = "\n".join(
            f"  • {u.product.ad}: {kisa_tl(set_svc.uye_fiyati(u))}"
            f"{' (ek maliyet dahil)' if not u.kilitli and u.ek_maliyet else ''}"
            for u in s.watches if u.product)
        self._uyari_ekle(
            w, "SET_HEDEF", f"📦🔥 Set hedefte: {s.ad}",
            f"Toplam {tl(toplam)} (bütçe {tl(s.hedef_butce)})\n{parcalar}",
            simdi=simdi, iletim_sonrasi=erteleme)
        s.son_bildirim_ts = simdi
        return 1

    def _uyari_ekle(self, w: Watch, tur: str, baslik: str, mesaj: str, *,
                    simdi: datetime | None = None,
                    iletim_sonrasi: datetime | None = None) -> None:
        """Uyarı satırını yazar. `simdi`: geçişin tek zaman değeri
        (`created_at`); verilmezse şu an. `iletim_sonrasi`: Telegram'a bu
        andan önce iletilmez (sessiz saat ertelemesi), None = hemen."""
        self.db.add(Alert(user_id=w.user_id, watch_id=w.id, tur=tur,
                          baslik=baslik, mesaj=mesaj,
                          created_at=simdi or utc_simdi(),
                          iletim_sonrasi=iletim_sonrasi))
        olcumler.uretilen_uyari.labels(tur=tur).inc()
        log.info("Uyarı [%s] kullanıcı=%s: %s", tur, w.user_id, baslik)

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
        """
        sinir = self._gecmis_penceresi_baslangici()
        pencere = (self.db.query(PriceReading.ts, PriceReading.fiyat)
                   .filter(PriceReading.product_id == product_id,
                           PriceReading.ts >= sinir)
                   .order_by(PriceReading.ts).all())
        return (self._eski_gunluk_minimumlar(product_id, sinir)
                + [analiz.Okuma(ts=ts, fiyat=f) for ts, f in pencere if f])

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
        """Pencereden eski okumalar, Türkiye günü başına (en erken zaman
        damgası, günün en düşük fiyatı) — `gunluk_minimumlar`'ın göreceği
        değerin aynısı. `fiyat > 0`: o süzgeç `gunluk_minimumlar`'da da var."""
        gun = self._tr_gun_ifadesi()
        if gun is None:
            satirlar = (self.db.query(PriceReading.ts, PriceReading.fiyat)
                        .filter(PriceReading.product_id == product_id,
                                PriceReading.ts < sinir)
                        .order_by(PriceReading.ts).all())
            return [analiz.Okuma(ts=ts, fiyat=f) for ts, f in satirlar if f]
        ilk_ts = func.min(PriceReading.ts)
        satirlar = (self.db.query(ilk_ts, func.min(PriceReading.fiyat))
                    .filter(PriceReading.product_id == product_id,
                            PriceReading.ts < sinir,
                            PriceReading.fiyat > 0)
                    .group_by(gun)
                    .order_by(ilk_ts)
                    .all())
        return [analiz.Okuma(ts=ts, fiyat=f) for ts, f in satirlar]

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
