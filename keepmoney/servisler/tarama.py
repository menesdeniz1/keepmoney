"""Günlük tarama seçimi (M7): `tara --gunluk` hangi ürünleri okur?

"Okuma günü" sistemin darboğazı: worker kalıcı çalışmıyor, sahibi taramayı
elle başlatıyor. `tara --gunluk` bugün okunmamış ürünleri tek komutla okutur;
seçim kuralı YALNIZCA burada (CLI sorgu kurmaz).

"BUGÜN" = Türkiye takvim günü (`zaman.py`, MİMARİ K10). "OKUNMUŞ" =
`Product.son_kontrol` bugünün başlangıcından (TR gece yarısı, naive UTC) yeni.
Worker bu alanı YALNIZCA site yanıt verince yazar (fiyat kabul edildi, stokta
yok ya da teyit bekleyen okuma; bkz. `Tarayici.urun_tara`): engellenen,
ertelenen, inemeyen kaynakla geçen tur ürünü "okunmuş" yapmaz, ürün aynı gün
yeniden seçilebilir.

M4 — TEYİT: bugün okunmuş ama bir kaynağı teyit bekleyen (`BEKLEMEDE` ve
`bekleyen_fiyat` dolu) ürünün
ikinci okuması henüz yapılmamıştır; o kaynağın son denemesinden en az
`TEYIT_ARASI` geçtiyse ürün yeniden seçilir. Ara dolmadıysa ürün (bugün
okunmamış olsa bile) SEÇİLMEZ: aynı sayfa kısa süre sonra aynı ayıklayıcıdan
geçerse yanlış okuma kendini teyit eder (`karar.asiri_supheli`).

M2 — engel beklemesi: bütün kaynakları kalıcı engel beklemesinde olan ürün
seçilmez (`engel_beklemesinde` olarak ayrıca döner). Seçilseydi de worker o
kaynaklara istek atmazdı; ama ürün "taranmış" sayılır, `--sure` listesinde
yer tutar ve aynı gün her `--gunluk`ta yeniden gelirdi.

Y2 — TARAYICI DURUMU: "ilk fiyat birkaç dakika içinde okunacak" sözü yalnızca
zamanlayıcı yakın zamanda nabız bıraktıysa verilir (`tarayici_durumu`,
`nabiz_birak`). Bugün tek
tüketicisi bot ekleme onayıdır (süre sözü veren başka metin yok); söz veren
yeni bir yüz de buradan almalı, kendisi hesaplamamalı.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import case, exists, func
from sqlalchemy.orm import Session

from .. import karar
from ..models import Product, Source, TaramaTuru, Watch, set_uyeleri
from ..zaman import tr_gun, tr_gun_baslangici, utc_simdi

# M4 — teyit bekleyen kaynağın iki okuması arasındaki en kısa süre. Worker'ın
# `ARALIK_MIN_DK`'sıyla (30 dk) aynı değer; servis worker'ı içe aktarmasın
# diye burada da yazılı (worker modülü ağ/tarayıcı bağımlılıkları taşıyor).
TEYIT_ARASI = timedelta(minutes=30)


@dataclass
class GunlukSecim:
    """`bugun_okunmamis_urunler`in sonucu.

    `urunler`: taranma sırasıyla. `izleme_idleri`: ürün → onu izleyen AKTİF
    izlemeler (çıktıda gösterilir). `engel_beklemesinde`: bugün okunmamış ama
    bütün kaynakları engel beklemesinde olduğu için seçilmeyen ürün kimlikleri.
    `teyit`: yalnızca teyit için (bugün okunmuş olduğu hâlde) seçilen ürünler.
    """
    urunler: list[Product] = field(default_factory=list)
    izleme_idleri: dict[int, list[int]] = field(default_factory=dict)
    engel_beklemesinde: list[int] = field(default_factory=list)
    teyit: list[int] = field(default_factory=list)


def bugun_baslangici(simdi: datetime | None = None) -> datetime:
    """`simdi`nin (naive UTC) Türkiye gününün başladığı an, naive UTC."""
    return tr_gun_baslangici(tr_gun(simdi or utc_simdi()))


def _tum_kaynaklar_engelde(urun: Product, simdi: datetime) -> bool:
    """M2 — ürünün en az bir kaynağı var ve HEPSİ kalıcı engel beklemesinde.
    Kural worker'ın `_engel_beklemesi_bitisi`yle aynı: yalnızca ENGELLI."""
    kaynaklar = list(urun.sources)
    if not kaynaklar:
        return False
    for k in kaynaklar:
        if k.durum != "ENGELLI":
            return False
        bitis = karar.engel_beklemesi_bitisi(k.son_kontrol, k.hata_serisi)
        if bitis is None or bitis <= simdi:
            return False
    return True


def bugun_okunmamis_urunler(db: Session, simdi: datetime | None = None) -> GunlukSecim:
    """`tara --gunluk`un ürünleri — KURULUM GENELİ (çıplak `tara` gibi bütün
    hesaplar; ürünler ve kaynaklar küreseldir).

    Aday: en az bir AKTİF izlemesi olan (tur seçimiyle aynı `EXISTS`), kirası
    süren olmayan ürün ve şunlardan biri:
      (a) bugün (TR günü) hiç okunmamış: `son_kontrol` NULL ya da bugünün
          başlangıcından eski;
      (b) teyit bekleyen: bir kaynağı `BEKLEMEDE` ve o kaynağın son denemesi
          en az `TEYIT_ARASI` önce.
    Elenir: son denemesi `TEYIT_ARASI`ndan yeni `BEKLEMEDE` kaynağı olan ürün
    (M4) ve bütün kaynakları engel beklemesinde olan ürün (M2).

    `sonraki_kontrol` (sıra) BAKILMAZ: günlük tarama, olağan aralığı 24 saat
    olan ürünü de bugün okumak için var.

    Sıra: (a) grubu önce ("bugün okunmamış önce gelir"), sonra yalnızca teyit
    bekleyenler; grup içinde tur sırasının aynısı — odak (hedefli ya da sette)
    önce, hiç okunmamış önce, en eski `son_kontrol` önce, çok izlenen önce, id.
    NULL'lar CASE/COALESCE ile açıkça sıralanır (iki motorda aynı sıra).
    """
    simdi = simdi or utc_simdi()
    bugun = bugun_baslangici(simdi)
    teyit_siniri = simdi - TEYIT_ARASI

    aktif_izleme = (Watch.product_id == Product.id, Watch.aktif.is_(True))
    izleniyor = exists().where(*aktif_izleme)
    hedefli = exists().where(*aktif_izleme, Watch.hedef_fiyat.isnot(None))
    sette = exists().where(*aktif_izleme, set_uyeleri.c.watch_id == Watch.id)
    # Teyit bekleyen kaynak: `BEKLEMEDE` VE bekleyen fiyatı var. Yalnız durum
    # yetmez: hiç okunmamış yeni kaynağın varsayılan durumu da `BEKLEMEDE`
    # (models.py); "beklemede" kararı ise her zaman `bekleyen_fiyat` yazar
    # (`karar.dogrula`).
    beklemede = (Source.product_id == Product.id, Source.durum == "BEKLEMEDE",
                 Source.bekleyen_fiyat.isnot(None))
    teyit_vakti = exists().where(
        *beklemede, (Source.son_kontrol.is_(None)) | (Source.son_kontrol <= teyit_siniri))
    teyit_erken = exists().where(*beklemede, Source.son_kontrol > teyit_siniri)
    okunmamis = (Product.son_kontrol.is_(None)) | (Product.son_kontrol < bugun)
    kirasiz = (Product.kira_bitis.is_(None)) | (Product.kira_bitis < simdi)

    grup = case((okunmamis, 0), else_=1)
    odak = case((hedefli | sette, 0), else_=1)
    hic_okunmamis = case((Product.son_kontrol.is_(None), 0), else_=1)
    adaylar = (db.query(Product)
               .filter(izleniyor, kirasiz, ~teyit_erken, okunmamis | teyit_vakti)
               .order_by(grup, odak, hic_okunmamis, Product.son_kontrol,
                         func.coalesce(Product.izleyen_sayisi, 0).desc(),
                         Product.id)
               .all())

    secim = GunlukSecim()
    for urun in adaylar:
        if _tum_kaynaklar_engelde(urun, simdi):
            secim.engel_beklemesinde.append(urun.id)
            continue
        secim.urunler.append(urun)
        if urun.son_kontrol is not None and urun.son_kontrol >= bugun:
            secim.teyit.append(urun.id)

    if secim.urunler:
        idler = [u.id for u in secim.urunler]
        for urun_id, izleme_id in (db.query(Watch.product_id, Watch.id)
                                   .filter(Watch.product_id.in_(idler),
                                           Watch.aktif.is_(True))
                                   .order_by(Watch.id)):
            secim.izleme_idleri.setdefault(urun_id, []).append(izleme_id)
    return secim


# ── Y2: tarayıcı çalışıyor mu? ────────────────────────────────────
#
# KARAR NABIZDAN. Zamanlayıcı (`zamanlayici.Zamanlayici`, sürekli çalışan
# worker döngüsü) her tikinde — ürün tarasa da taramasa da — `nabiz_birak`
# çağırır: tik başında, turda her ürünün ardından (`Tarayici.nabiz`) ve tik
# sonunda. Tek seferlik CLI `tara` (çıplak, `--izleme`, `--set`, `--gunluk`)
# nabız BIRAKMAZ: `Tarayici.nabiz`i yalnızca zamanlayıcı atar. Böylece
#   - yeni kurulumda açık worker ilk ürün eklenmeden de "çalışıyor" görünür
#     (boş tur `tarama_turlari`na tur satırı yazmaz, nabız yazar);
#   - bütün ürünleri seyrek aralıkta olan açık worker da öyle görünür;
#   - kapalı worker'la bir kez elle `tara` çalıştırmak söz verdirmez.
#
# SATIR BİÇİMİ (şemasız): `tarama_turlari`nda `tetik == NABIZ_TETIGI` olan
# TEK satır, yerinde güncellenir (her tikte yeni satır yazılmaz).
# `baslangic` = `bitis` = son nabız anı (naive UTC); sayı sütunları 0 kalır.
# `baslangic` her nabızda tazelendiği için budama (`baslangic < 90 gün
# önce`, `worker._eski_kayitlari_buda`) canlı worker'ın nabız satırını
# silmez; 90 gündür nabız yoksa siler — zararsız: karar zaten "çalışmıyor",
# satır sonraki nabızda yeniden kurulur. Nabız satırına hiçbir okuma
# denemesi bağlanmaz (`OkumaDenemesi.tur_id` yalnızca gerçek tur satırı).
# `worker.TETIKLER` (tur kaydı açan tetikler) nabzı İÇERMEZ.
#
# ÇOKLU WORKER: güncelleme `UPDATE ... WHERE tetik = 'nabiz'`, satır yoksa
# INSERT. İki süreç ilk nabzı aynı anda yazarsa iki satır oluşabilir;
# zararsız: sonraki her UPDATE hepsini birlikte tazeler, okuma `max` alır.
# Lehçeye özgü upsert (ON CONFLICT) gerekmez, SQLite ve PostgreSQL'de aynı.
#
# EŞİK — 10 dakika. İki nabız arasındaki en uzun olağan boşluk şunlardan
# biridir: (1) tik sonu → `TUR_ARALIGI_SN` (60 sn) uyku → sonraki tik başı;
# (2) turda TEK ürünün taranması: kaynak başına host aralığı (en çok
# ~40 sn, `throttle.VARSAYILAN_ARALIK` × 1,6) + 25 sn zaman aşımı
# (`cekici.VARSAYILAN_ZAMAN_ASIMI`) + render beklemesi; birkaç kaynaklı
# üründe en kötü birkaç dakika; (3) son ürün → uyarı iletimi → tik sonu.
# Nabız tur içinde ürün başına atıldığı için eşiğin turun TAMAMINI (50 ürün,
# dakikalarca) örtmesi gerekmez. 10 dakika bu boşlukları payla örter;
# bedeli: kapanan worker için en çok 10 dakika daha söz verilir.
# Değerler worker'dan içe aktarılmaz (modül ağ/tarayıcı bağımlılığı taşır;
# `TEYIT_ARASI` ile aynı gerekçe).
#
# GERİYE UYUM / BİLGİ: nabız satırı hiç yoksa (eski veritabanı, worker yeni
# sürümle hiç açılmamış) karar "çalışmıyor" — söz verilmez. Metin "kapalı"
# demez; yalnızca bilineni söyler: son `tur` tetikli turun yaşı (`son_tur`,
# eski davranışla aynı bilgi; `tara --izleme/--set/--gunluk` satırları
# sayılmaz). Turun BİLİNEN SON ANI = `bitis`, yoksa `baslangic` (`bitis`
# NULL: tur yarıda öldü ya da şu an sürüyor).
NABIZ_TETIGI = "nabiz"
TARAYICI_CALISIYOR_ESIGI = timedelta(minutes=10)

ILK_FIYAT_SOZU = "İlk fiyat birkaç dakika içinde okunacak"
# Söz VERMEYEN cümle; tarayıcı durumu okunamadığında yüzler bunu tek başına
# kullanır (ör. bot ekleme onayı, `bot.uygulama.link_ekle`).
ILK_FIYAT_BEKLER = "İlk fiyat tarayıcı çalışınca okunacak"


@dataclass(frozen=True)
class TarayiciDurumu:
    """`son_tur`: `tur` tetikli son turun bilinen son anı (naive UTC), hiç
    yoksa None — yalnızca BİLGİ. `calisiyor`: son nabız (`son_nabiz`)
    `TARAYICI_CALISIYOR_ESIGI`nden yeni mi. `ilk_fiyat_metni`: yeni eklenen
    ürün için yüzlerin göstereceği cümle (noktasız; yüz kendi devamını
    ekler). `son_nabiz`: zamanlayıcının son nabzı (naive UTC), hiç yoksa None."""
    son_tur: datetime | None
    calisiyor: bool
    ilk_fiyat_metni: str
    son_nabiz: datetime | None = None


def goreli_zaman(an: datetime, simdi: datetime) -> str:
    """"az önce" / "N dk önce" / "N saat önce" / "N gün önce" — web'in
    `yardimcilar/bicim.ts::goreliZaman`ıyla aynı basamaklar ve yuvarlama
    (en yakına; 48 saate kadar saat)."""
    dakika = (simdi - an).total_seconds() / 60
    if dakika < 1:
        return "az önce"
    if dakika < 60:
        return f"{int(dakika + 0.5)} dk önce"
    if dakika < 60 * 48:
        return f"{int(dakika / 60 + 0.5)} saat önce"
    return f"{int(dakika / 1440 + 0.5)} gün önce"


def nabiz_birak(db: Session, simdi: datetime | None = None) -> None:
    """Zamanlayıcının nabzı: tek nabız satırını `simdi`ye tazeler, yoksa
    kurar ve commit eder. Kurallar yukarıda. YALNIZCA zamanlayıcı çağırır;
    hata dışarı sızar, çağıran yakalayıp loglar (nabız taramayı düşürmez)."""
    simdi = simdi or utc_simdi()
    guncellenen = (db.query(TaramaTuru)
                   .filter(TaramaTuru.tetik == NABIZ_TETIGI)
                   .update({TaramaTuru.baslangic: simdi, TaramaTuru.bitis: simdi},
                           synchronize_session=False))
    if not guncellenen:
        db.add(TaramaTuru(tetik=NABIZ_TETIGI, baslangic=simdi, bitis=simdi))
    db.commit()


def tarayici_durumu(db: Session, simdi: datetime | None = None) -> TarayiciDurumu:
    """Tarayıcı (zamanlayıcı) şu an çalışıyor sayılır mı, son ne zaman tur
    attı ve yeni ürünün ilk fiyatı için ne söz verilebilir? Kurallar yukarıda:
    karar nabızdan, parantez içi bilgi `tur` satırlarından."""
    simdi = simdi or utc_simdi()
    son_an = func.max(func.coalesce(TaramaTuru.bitis, TaramaTuru.baslangic))
    son_nabiz = (db.query(son_an)
                 .filter(TaramaTuru.tetik == NABIZ_TETIGI)
                 .scalar())
    son_tur = (db.query(son_an)
               .filter(TaramaTuru.tetik == "tur")
               .scalar())
    if son_nabiz is not None and simdi - son_nabiz <= TARAYICI_CALISIYOR_ESIGI:
        return TarayiciDurumu(son_tur, True, ILK_FIYAT_SOZU, son_nabiz)
    if son_tur is None:
        return TarayiciDurumu(None, False,
                              f"{ILK_FIYAT_BEKLER} (henüz hiç tarama turu yapılmadı)",
                              son_nabiz)
    return TarayiciDurumu(
        son_tur, False,
        f"{ILK_FIYAT_BEKLER} (son tarama turu: {goreli_zaman(son_tur, simdi)})",
        son_nabiz)
