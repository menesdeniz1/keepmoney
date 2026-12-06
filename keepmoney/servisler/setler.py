"""Set (bütçeli koleksiyon) use-case'leri.

Ürünün en ayırt edici özelliği: parçalar tek tek hedefte olmasa bile TOPLAM
bütçe yakalanınca haber verilir. Rakiplerde karşılığı yok.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta

from sqlalchemy.orm import Session, selectinload

from .. import analiz
from ..fiyat import ek_maliyetle
from ..models import PriceReading, Product, User, Watch, WatchSet
from ..zaman import tr_gun, tr_gun_baslangici, utc_simdi
from . import izleme as izleme_svc
from . import urun as urun_svc
from .ortak import alanlari_uygula, bilinmeyen_alanlari_denetle, para_sorunu

# PATCH ile değiştirilebilecek alanlar; gerekçe için bkz. `ortak`.
GUNCELLENEBILIR = frozenset({"ad", "hedef_butce", "sablon"})
# Bütçe kaldırılabilmeli — kullanıcı seti bütçesiz gruplamaya döndürebilir.
# `ad` burada YOK: isimsiz set anlamsız.
TEMIZLENEBILIR = frozenset({"hedef_butce", "sablon"})


class SetHatasi(Exception):
    pass


class GecersizDeger(SetHatasi):
    """Set VAR ama verilen değer kurala uymuyor (boş/uzun ad, geçersiz
    bütçe, güncellenemeyen alan). `SetHatasi`nın alt sınıfı: bot ve CLI'nin
    `except SetHatasi` blokları çalışmaya devam eder; API ise bunu
    "bulunamadı"dan (404) ayırıp 400 döner (bkz. `izleme.GecersizDeger`)."""


# Set adı üst sınırı: `semalar.SetIstegi.ad` (`max_length=60`) ile AYNI —
# bot ve CLI şemadan geçmeden servisi çağırıyor. Eşitlik testle korunur.
AD_EN_COK = 60

# `gecmis()` grafiğe en çok bu kadar gün geriye bakar. Ürün grafiğinin en
# geniş sabit aralığı da 1 yıl (arayuz `GRAFIK_ARALIK_SECENEKLERI`: 1y); set
# grafiğinde aralık düğmesi yok, sınırsız sorgu ise yıllar sonra tüm üye
# geçmişini belleğe çekerdi.
GECMIS_GUN = 365


def kurus(tutar: float) -> int:
    """TL tutarın TAMSAYI kuruş karşılığı (en yakına yuvarlanır)."""
    return round(tutar * 100)


def kurusla_topla(tutarlar: Iterable[float]) -> float:
    """Tutarları TAMSAYI kuruş olarak toplar, 2 ondalıklı TL döner.

    Float toplam artık bırakır (1299,9 × 3 = 3899.7000000000003) ve bütçeye
    TAM eşit set "bütçeyi aştı" sayılıyordu. Set toplamı ve bütçe
    karşılaştırması (`ozet`, worker'ın SET_HEDEF uyarısı) TEK bu yardımcıdan
    geçer."""
    return sum(kurus(t) for t in tutarlar) / 100


def butce_icinde_mi(toplam: float, butce: float) -> bool:
    """`toplam` ≤ `butce`, kuruş düzeyinde (aralarındaki float artığı
    sonucu değiştirmez)."""
    return kurus(toplam) <= kurus(butce)


def _ad_dogrula(ad: str) -> str:
    """Kırpılmış ad; boşsa ya da çok uzunsa `GecersizDeger`."""
    if not isinstance(ad, str):
        raise GecersizDeger("Set adı metin olmalı")
    ad = ad.strip()
    if not ad:
        raise GecersizDeger("Set adı boş olamaz")
    if len(ad) > AD_EN_COK:
        raise GecersizDeger(f"Set adı en fazla {AD_EN_COK} karakter olabilir")
    return ad


def _butce_dogrula(butce: float | None) -> None:
    """Bütçe yoksa (None) geçerli; varsa sonlu, ≥ 1 kuruş ve üst sınırın
    altında (tek kural: `ortak.para_sorunu`)."""
    if butce is None:
        return
    sorun = para_sorunu(butce)
    if sorun is not None:
        raise GecersizDeger(f"Geçersiz hedef_butce: {sorun}")


# Üyeler, ürünleri ve ürünlerin kaynakları birlikte yüklenir: `ozet()` her
# üyenin fiyatına ve (satın alınabilirlik için, bkz. `uye_fiyati`) kaynak
# durumlarına bakıyor; tembel bırakılırsa set listesi set×üye kadar sorgu açar.
_UYELERLE = (selectinload(WatchSet.watches).selectinload(Watch.product)
             .selectinload(Product.sources))


def listele(db: Session, kullanici: User) -> list[WatchSet]:
    setler = (db.query(WatchSet)
              .options(_UYELERLE)
              .filter(WatchSet.user_id == kullanici.id)
              .order_by(WatchSet.created_at)
              .all())
    # F3 — tüm setlerin üyelerinin fiyat yaşı TEK sorguda; ardından gelen
    # `ozet()` çağrıları set başına sorgu açmaz (N+1 değil).
    urun_svc.fiyat_yasini_isle(
        db, (w.product for st in setler for w in st.watches if not w.kilitli))
    return setler


def getir(db: Session, kullanici: User, set_id: int) -> WatchSet:
    s = (db.query(WatchSet)
         .options(_UYELERLE)
         .filter(WatchSet.id == set_id, WatchSet.user_id == kullanici.id)
         .one_or_none())
    if s is None:
        raise SetHatasi("Set bulunamadı")
    return s


def olustur(db: Session, kullanici: User, ad: str,
            hedef_butce: float | None = None,
            sablon: str | None = None) -> WatchSet:
    ad = _ad_dogrula(ad)
    _butce_dogrula(hedef_butce)
    s = WatchSet(user_id=kullanici.id, ad=ad,
                 hedef_butce=hedef_butce, sablon=sablon)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def guncelle(db: Session, kullanici: User, set_id: int, **alanlar) -> WatchSet:
    s = getir(db, kullanici, set_id)
    # Doğrulama YAZMADAN önce: reddedilen istek oturumda yarım değişiklik
    # bırakmasın (bkz. `izleme.guncelle`).
    bilinmeyen_alanlari_denetle(alanlar, GUNCELLENEBILIR, GecersizDeger)
    if alanlar.get("ad") is not None:
        alanlar["ad"] = _ad_dogrula(alanlar["ad"])
    _butce_dogrula(alanlar.get("hedef_butce"))
    alanlari_uygula(s, alanlar, GUNCELLENEBILIR, TEMIZLENEBILIR, GecersizDeger)
    db.commit()
    db.refresh(s)
    return s


def sil(db: Session, kullanici: User, set_id: int) -> None:
    """Seti siler; ÜYELER SİLİNMEZ, sadece gruplamadan çıkar.

    Üyelik satırlarını veritabanı temizliyor (`set_uyeleri` üzerinde
    ON DELETE CASCADE). Eskiden burada elle `set_id = NULL` yazılıyordu;
    çoktan çoka modelde o sütun yok ve temizliği tek yerde (şemada) tutmak,
    yeni bir silme yolu eklendiğinde unutulmasını engelliyor.
    """
    s = getir(db, kullanici, set_id)
    db.delete(s)
    db.commit()


def uye_fiyati(w: Watch) -> float | None:
    """Set toplamına katılan üye fiyatı; None = "eksik üye".

    TEK KURAL, iki tüketici: `ozet()` (ekrandaki "hedefte" rozeti) ve
    worker'ın SET_HEDEF uyarısı. İkisi ayrı yazıldığında birbirinden
    sapmıştı.

    • Kilitli üye → `kilitli_fiyat` (kullanıcı "bunu aldım/ayırdım" dedi;
      mağazanın o anki durumu bu sayıyı değiştirmez).
    • Duraklatılmış kilitsiz üye → None: ürünü taranmıyor olabilir, fiyatı
      donmuştur.
    • Ürünü olmayan ya da fiyatı bilinmeyen üye → None.
    • Şu an SATIN ALINAMAYAN üye (hiçbir kaynağı alınabilir durumda değil:
      stokta yok, sayfa ölü, okunamıyor) → None. Ekranda duran `guncel_fiyat`
      bayattır; o fiyatla "set bütçeye girdi" demek, alınamayacak bir sepeti
      müjdelemek olur. "Fiyatı bilinmeyen üye" ile AYNI anlam: toplam eksik,
      `hedefte` asla True olmaz.
    • Fiyatı ESKİ üye (F3, `urun.fiyat_eski_mi`: fiyatlı son okuma 7 günden
      eski — duraklatılmış ya da haftalardır okunamayan ürün) → None, aynı
      gerekçe.

    ATLANAMAZ: yaş, ürüne `urun.fiyat_yasini_isle` ile yazılmış olmalı;
    yazılmamışsa `urun.FiyatYasiBilinmiyor` yükselir — sessizce taze
    sayılmaz. `ozet()` ve `karsilastir()` yaşı kendileri işler; worker
    `_tek_set_uyarisi`'nda işler.

    EK MALİYET (F5): kilitsiz üye etkin fiyatla (`izleme.etkin_fiyat`:
    ürün fiyatı + ek maliyet) girer; kilitli üyeye ek eklenmez
    (`kilitli_fiyat` ödenen toplamdır).
    """
    return _uye_fiyati_ve_sebebi(w)[0]


# T3 — üye toplama girmiyorsa NEDENİ. Kod `semalar.DisaridaSebebi`; web ve
# CLI aynı metni buradan alır (`disarida_metni`).
DISARIDA_METNI = {
    "eski_fiyat": "fiyat eski, toplama girmiyor",
    "fiyat_yok": "fiyat yok, toplama girmiyor",
    "satin_alinamaz": "satın alınamıyor, toplama girmiyor",
    "duraklatildi": "duraklatıldı, toplama girmiyor",
}


def disarida_metni(kod: str | None) -> str | None:
    """Toplama girmeme sebebinin TEK metni (`DISARIDA_METNI`)."""
    return None if kod is None else DISARIDA_METNI[kod]


# Bulgu 4 — set kartı başlığındaki "N üye toplama girmiyor" özeti. Sıra
# `_uye_fiyati_ve_sebebi`'nin karar sırası (fiyat yok → eski → satın
# alınamaz). Tek sebepte o sebebin cümlesi, karışıkta nötr özet + döküm.
_DISARIDA_TEK_SEBEP = {
    "fiyat_yok": "{n} üyenin fiyatı yok, toplama girmiyor",
    "eski_fiyat": "{n} üyenin fiyatı eski, toplama girmiyor",
    "satin_alinamaz": "{n} üye satın alınamıyor, toplama girmiyor",
    "duraklatildi": "{n} üye duraklatıldı, toplama girmiyor",
}
_DISARIDA_DOKUM = {
    "duraklatildi": "{n} duraklatıldı",
    "fiyat_yok": "{n} fiyat yok",
    "eski_fiyat": "{n} fiyat eski",
    "satin_alinamaz": "{n} satın alınamıyor",
}


def disarida_ozeti(sebepler: Iterable[str | None]) -> str | None:
    """Set başlığının toplama girmeyen üye özeti — üyelerin
    `disarida_sebebi` dökümünden; hiçbiri dışarıda değilse None.

    Tek sebep: "1 üyenin fiyatı eski, toplama girmiyor". Karışık: "3 üye
    toplama girmiyor: 1 fiyat yok, 2 fiyat eski". Web ve CLI `--json` aynı
    metni gösterir; arayüz kendisi saymaz. Sayısı `eksik_uye` ile aynıdır."""
    sayim = Counter(k for k in sebepler if k is not None)
    if not sayim:
        return None
    if len(sayim) == 1:
        ((kod, n),) = sayim.items()
        return _DISARIDA_TEK_SEBEP[kod].format(n=n)
    dokum = ", ".join(_DISARIDA_DOKUM[kod].format(n=sayim[kod])
                      for kod in _DISARIDA_DOKUM if sayim[kod])
    return f"{sum(sayim.values())} üye toplama girmiyor: {dokum}"


def _uye_fiyati_ve_sebebi(w: Watch) -> tuple[float | None, str | None]:
    """`uye_fiyati`'nın karar adımları, sebebiyle birlikte (T3).

    Döner: (toplama giren fiyat, None) ya da (None, sebep kodu). İkisi
    aynı adımlardan çıkar; sebep dolu ⇔ fiyat None. Ayrı bir "toplama
    girer mi" kuralı YOK — `ozet` ve `karsilastir` satırları da buradan.
    Kilitsiz üyede önce duraklatma, sonra `urun.fiyat_durumu` ile aynı sıra:
    fiyat yok → eski → satın alınamaz. Kilitli üyede yalnızca
    `kilitli_fiyat`a bakılır (yoksa "fiyat yok"); duraklatma onu etkilemez,
    ödenen fiyat taramaya bağlı değil.
    """
    if w.kilitli:
        if w.kilitli_fiyat is None:
            return None, "fiyat_yok"
        return w.kilitli_fiyat, None
    # Duraklatılmış kilitsiz üye: başka aktif izlemesi yoksa ürünü artık
    # taranmıyor (`taranacak_urunler`), fiyatı ve kaynak durumu donmuş
    # olabilir. Bu kural eskiden yalnızca worker'ın SET_HEDEF yolundaydı:
    # fiyatı 7 günden yeni duraklatılmış üyeli set ekranda "bütçe altında"
    # görünürken uyarı hiç yazılmıyordu. Fiyatsız olsa da asıl sebep budur.
    if w.aktif is not True:
        return None, "duraklatildi"
    urun = w.product
    if urun is None or urun.guncel_fiyat is None:
        return None, "fiyat_yok"
    if urun_svc.fiyati_eski_mi(urun):
        return None, "eski_fiyat"
    # Satın alınabilirlik kuralı fiyat durumuyla (T2) ortak, tek yerde.
    if not urun_svc.satin_alinabilir_mi(urun.sources):
        return None, "satin_alinamaz"
    return izleme_svc.etkin_fiyat(w), None


def _toplama_alanlari(fiyat: float | None, sebep: str | None) -> dict:
    """Üye satırının T3 alanları: `toplama_girer`, `disarida_sebebi`,
    `disarida_metni` — `_uye_fiyati_ve_sebebi`'nin sonucundan."""
    return {"toplama_girer": fiyat is not None,
            "disarida_sebebi": sebep,
            "disarida_metni": disarida_metni(sebep)}


def ozet(db: Session, s: WatchSet) -> dict:
    """Canlı toplam + hedefe durum.

    Kilitli üye için kilitli fiyat kullanılır ("bunu şu fiyata aldım/ayırdım").
    Fiyatı bilinmeyen ya da şu an satın alınamayan üye varsa (bkz.
    `uye_fiyati`) `hedefte` ASLA True dönmez — eksik toplamla 'bütçeye
    girdin' demek kullanıcıyı yanlış yönlendirir.

    BOŞ SET de hedefte SAYILMAZ, aynı sebeple: üye yokken `eksik == 0` ve
    `toplam (0) <= bütçe` sağlanıyordu, yani kullanıcı set kurar kurmaz
    ekranda yeşil "🎯 bütçe altında" görüyordu. Hiçbir şey almadan bütçenin
    altında olmak bir başarı değil, yalnızca boş bir listedir; rozet burada
    ölçtüğü şeyi yanlış bildiriyordu.
    """
    fiyatlar: list[float] = []
    eksik = 0
    uyeler = list(s.watches)
    # F3 — `uye_fiyati` fiyat yaşını ister. Yaşı henüz işlenmemiş ürünler
    # için en çok bir sorgu (`listele()` hepsini önceden işler; o zaman hiç).
    urun_svc.fiyat_yasini_isle(
        db, (w.product for w in uyeler if not w.kilitli and w.product is not None
             and getattr(w.product, "fiyat_eski", None) is None))

    # T3 — toplam ve satırın `toplama_girer`/`disarida_sebebi` alanları
    # AYNI çağrıdan (`uye_fiyati`'nın karar adımları): ayrışamazlar.
    toplama: dict[int, dict] = {}
    for w in uyeler:
        fiyat, sebep = _uye_fiyati_ve_sebebi(w)
        toplama[w.id] = _toplama_alanlari(fiyat, sebep)
        if fiyat is None:
            eksik += 1
        else:
            fiyatlar.append(fiyat)
    toplam = kurusla_topla(fiyatlar)

    return {
        "id": s.id,
        "ad": s.ad,
        "hedef_butce": s.hedef_butce,
        "sablon": s.sablon,
        "toplam": toplam,
        "eksik_uye": eksik,
        # Bulgu 4 — başlık metni, satırların `disarida_sebebi`nden.
        "disarida_ozeti": disarida_ozeti(
            t["disarida_sebebi"] for t in toplama.values()),
        "uye_sayisi": len(uyeler),
        "hedefte": bool(s.hedef_butce and uyeler and eksik == 0
                        and butce_icinde_mi(toplam, s.hedef_butce)),
        "uyeler": [
            {
                "izleme_id": w.id,
                "ad": w.product.ad if w.product else "?",
                # Kilitli üyede kilitli fiyat gösterilir: toplam da onu
                # kullanıyor, ekranda başka bir sayı görmek kafa karıştırırdı.
                # F5 — kilitsizde etkin fiyat (ek maliyet dahil): satırların
                # toplamı yazan toplamı tutsun.
                "fiyat": (w.kilitli_fiyat if w.kilitli
                          else izleme_svc.etkin_fiyat(w)),
                # `fiyat`a eklenmiş tutar; kilitli üyede None.
                "ek_maliyet": None if w.kilitli else w.ek_maliyet,
                "kilitli": bool(w.kilitli),
                "sinyal": w.product.sinyal if w.product else None,
                "yuzdelik": w.product.yuzdelik if w.product else None,
                "gecmis_gun": w.product.gecmis_gun if w.product else None,
                "kategori": w.product.kategori if w.product else None,
                # T3 — toplama giriyor mu, girmiyorsa neden (`uye_fiyati`
                # kuralından; satırın `fiyat`ı görünse de toplama sayılmayabilir).
                **toplama[w.id],
            }
            for w in uyeler
        ],
    }


# ─────────────────── Karşılaştırma tablosu (B2) ───────────────────
#
# Aday setinde (dokuz monitör, biri alınacak) toplam karar vermeye yaramaz;
# gereken, her adayın fiyatı, ikinci satıcısı, hedefe uzaklığı, fiyatın yaşı
# ve kaynak durumunun YAN YANA görülmesidir. Yeni kural yazılmaz: fiyat
# `ozet()`teki gösterim kuralı, toplama girme `uye_fiyati`, fiyat yaşı
# `urun_svc.fiyat_yasini_isle`, pazar kaynağı bot kartındaki seçimle aynı.


def _fiyat_durumu(w: Watch, fiyat: float | None) -> str | None:
    """Satırın fiyat durumu kodu (T2) — kural `urun.fiyat_durumu`'nda.

    Kilitsiz satırda ürünün kendi `fiyat_durumu`'dur (liste ve detayla
    aynı). Kilitli satırda gösterilen fiyat ödenen fiyattır: varsa durum
    yok; yoksa kaynaklardan okunan neden. Ürünü olmayan üyede "bilinmiyor".
    """
    urun = w.product
    if urun is None:
        return "bilinmiyor"
    if w.kilitli:
        return None if fiyat is not None else urun_svc.fiyat_yok_nedeni(urun.sources)
    return getattr(urun, "fiyat_durumu", None)


def _pazar_alanlari(urun: Product) -> dict:
    """Pazar derinliği ve tek satıcı notu — seçim ve kural
    `urun_svc.pazar_ozeti`'nde (bot kartı ve CLI ile aynı kaynak)."""
    return urun_svc.pazar_ozeti(urun)


def _karsilastirma_satiri(w: Watch) -> dict:
    urun = w.product
    # `fiyat` mağaza fiyatıdır (kilitlide ödenen): pazar alanlarıyla
    # (`ikinci_fiyat`, `ikinci_fark_yuzde`) aynı birim. F5 — sıra ve hedefe
    # uzaklık ETKİN fiyatla (ek maliyet dahil; kilitlide ödenen toplam).
    fiyat = (w.kilitli_fiyat if w.kilitli
             else (urun.guncel_fiyat if urun else None))
    etkin = w.kilitli_fiyat if w.kilitli else izleme_svc.etkin_fiyat(w)
    hedef = w.hedef_fiyat
    uzaklik_tl = uzaklik_yuzde = None
    if etkin is not None and hedef is not None:
        uzaklik_tl = round(etkin - hedef, 2)
        if hedef:
            uzaklik_yuzde = round((etkin - hedef) / hedef * 100, 1)

    satir = {
        "izleme_id": w.id,
        "urun_id": urun.id if urun else None,
        "ad": urun.ad if urun else "?",
        "kategori": urun.kategori if urun else None,
        "kilitli": bool(w.kilitli),
        "aktif": bool(w.aktif),
        "fiyat": fiyat,
        "etkin_fiyat": etkin,
        "ek_maliyet": None if w.kilitli else w.ek_maliyet,
        # T3 — `toplama_girer`, `disarida_sebebi`, `disarida_metni`. K79:
        # `hedefte` aşağıda DEĞİŞMEDEN kalır; toplama girmeyen üyede sebep
        # onun yanında gösterilir.
        **_toplama_alanlari(*_uye_fiyati_ve_sebebi(w)),
        "satici": urun.guncel_satici if urun else None,
        "kaynak_durumu": None,
        "fiyat_yok_sebebi": None,
        "fiyat_durumu": None,
        "fiyat_durumu_metni": None,
        "satici_sayisi": None,
        "ikinci_fiyat": None,
        "ikinci_fark_yuzde": None,
        "hedef_fiyat": hedef,
        "hedefe_uzaklik_tl": uzaklik_tl,
        "hedefe_uzaklik_yuzde": uzaklik_yuzde,
        # Kilitli üyede gösterilen fiyat ödenen fiyattır, okuma değil:
        # bugünkü gibi ödenen ≤ hedef. Kilitsizde TEK kural (`izleme`).
        "hedefte": (bool(uzaklik_tl is not None and uzaklik_tl <= 0)
                    if w.kilitli else izleme_svc.hedefte_mi(w)),
        "eski_fiyatla_hedef_alti": (not w.kilitli
                                    and izleme_svc.hedef_durumu(w) == "eski"),
        "fiyat_ts": None,
        "fiyat_bayat_gun": None,
        "fiyat_yasi_metni": None,
        "son_kontrol": urun.son_kontrol if urun else None,
        "puan": urun.puan if urun else None,
        "yorum_sayisi": urun.yorum_sayisi if urun else None,
        "sinyal": urun.sinyal if urun else None,
        "yuzdelik": urun.yuzdelik if urun else None,
        "gecmis_gun": urun.gecmis_gun if urun else None,
    }
    # T2 — "fiyat neden yok" kodu ve metni tek kaynaktan (`urun`).
    satir["fiyat_durumu"] = _fiyat_durumu(w, fiyat)
    satir["fiyat_durumu_metni"] = urun_svc.fiyat_durumu_metni(satir["fiyat_durumu"])
    if urun is None:
        return satir

    # Kaynakların tek kelimelik özeti; fiyat durumu da aynı özetten (T2).
    durum = urun_svc.kaynak_ozet_durumu(urun.sources)
    satir["kaynak_durumu"] = durum
    if fiyat is None:
        satir["fiyat_yok_sebebi"] = durum
    satir.update(_pazar_alanlari(urun))
    # `fiyat_yasini_isle` bu nitelikleri yazdı (bkz. `karsilastir`).
    satir["fiyat_ts"] = getattr(urun, "fiyat_ts", None)
    # Kilitli üyede gösterilen fiyat kullanıcının sabitlediği fiyattır, bir
    # okuma değil: "N gün önceki fiyat" ona iliştirilmez.
    satir["fiyat_bayat_gun"] = (None if w.kilitli
                                else getattr(urun, "fiyat_bayat_gun", None))
    satir["fiyat_yasi_metni"] = (None if w.kilitli
                                 else getattr(urun, "fiyat_yasi_metni", None))
    return satir


def karsilastir(db: Session, s: WatchSet) -> dict:
    """Setin üyeleri fiyata göre sıralı, yan yana karşılaştırılabilir satırlar.

    `s`, `getir()` ile yüklenmiş olmalı (sahiplik denetimi ve üyelerin,
    ürünlerin, kaynakların toplu yüklenmesi orada). Böyle yüklenmiş sette
    üye sayısından bağımsız olarak EN ÇOK BİR sorgu açılır: fiyat yaşı.

    Sıra: fiyatı bilinenler ek maliyet dahil fiyata (`etkin_fiyat`, F5)
    göre artan (eşitlikte izleme kimliği),
    fiyatı bilinmeyenler — ürünü olmayan üye dahil — en sonda, kendi
    içinde izleme kimliğiyle. Fiyatsız aday tablodan DÜŞMEZ: neden fiyatı
    olmadığı (`fiyat_yok_sebebi`) da karar için bilgidir.
    """
    uyeler = list(s.watches)
    urun_svc.fiyat_yasini_isle(db, (w.product for w in uyeler))
    satirlar = [_karsilastirma_satiri(w) for w in uyeler]
    satirlar.sort(key=lambda r: (r["etkin_fiyat"] is None,
                                 r["etkin_fiyat"] if r["etkin_fiyat"] is not None else 0,
                                 r["izleme_id"]))
    return {
        "id": s.id,
        "ad": s.ad,
        "hedef_butce": s.hedef_butce,
        "uye_sayisi": len(uyeler),
        "uyeler": satirlar,
    }


def gecmis(db: Session, kullanici: User, set_id: int) -> list[dict]:
    """Set toplamının GÜN BAŞINA geçmişi (BACKLOG F2).

    `ozet()`teki AYNI fiyat kuralı zaman ekseninde tekrarlanır: kilitli üye
    sabit `kilitli_fiyat` katkısı yapar, diğerleri o günün en düşük okuması
    (`analiz.gunluk_minimumlar` — Türkiye takvimi, worker'ın sinyal
    hesabıyla AYNI gün tanımı).

    ÜYE FİYATI BİLİNMEYEN GÜN EKSİK İŞARETLENİR, sıfır sayılmaz: kısmi
    toplamı çizmek "bugün ucuzladı" yanılgısı yaratırdı — `ozet()`teki
    "eksik üyeyle hedefte deme" ilkesiyle aynı gerekçe.

    EK MALİYET (F5): kilitsiz üyenin günlük fiyatına bugünkü ek maliyeti
    eklenir (ek maliyet tarihçesi yok — geçmiş günlere sabit uygulanır).
    Kilitli üyeye eklenmez.

    SON NOKTA `ozet()` TOPLAMINA EŞİT OLMAK ZORUNDA DEĞİL: bu bir GÜNLÜK
    MİNİMUM serisidir, son nokta bugünün en düşük okumasıdır; `ozet()` ise
    ürünün GÜNCEL fiyatını toplar ve satın alınamayan/eski fiyatlı üyeyi
    "eksik" sayar. Gün içinde fiyat yükselmişse ikisi farklıdır. Eşitlik
    yalnızca bugünün en düşük okuması güncel fiyatsa ve üyelerin hepsi
    satın alınabilir/taze ise geçerlidir.

    PENCERE: son `GECMIS_GUN` gün; daha eski okumalar sorguya girmez. Sınır
    Türkiye gününün BAŞINA yuvarlanır: "şu andan 365 gün önce" anından
    kesmek ilk günün sabah okumalarını dışarıda bırakıyor ve o günün
    minimumunu (ya da üyenin "eksik" sayılmasını) yanlış üretiyordu.

    CANLI HESAPLANIR, hiçbir yerde saklanmaz: üye eklenip çıkarılınca
    (`s.watches` değişince) bir sonraki çağrıda otomatik yeniden hesaplanır
    — ayrı bir "geçmişi yeniden kur" adımına gerek yok.
    """
    s = getir(db, kullanici, set_id)
    uyeler = [w for w in s.watches if not w.kilitli]
    kilitliler = [w for w in s.watches if w.kilitli]

    if not uyeler:
        return []

    # `izleme.py::kivilcimlar` ile AYNI desen: N üye için N ayrı sorgu
    # açmak yerine TEK JOIN'li sorgu, sonra bellekte gün gün ayrıştırma.
    #
    # V1b (MIMARI K82): üyenin günlük fiyatı detay grafiğiyle aynı kuraldan
    # (kaynak başına günlük en düşük, okunmayan kaynak bir gün taşınır,
    # stokta yok okunan taşınmaz). Sorgu bir gün önceden başlar: pencerenin
    # ilk gününün taşıması oradan; o gün çıktıda yok.
    ilk_gun = tr_gun(utc_simdi() - timedelta(days=GECMIS_GUN))
    sinir = tr_gun_baslangici(ilk_gun)
    satirlar = (db.query(Watch.id, PriceReading.ts, PriceReading.fiyat,
                         PriceReading.source_id, PriceReading.stokta_var)
                .join(PriceReading, PriceReading.product_id == Watch.product_id)
                .filter(Watch.id.in_([w.id for w in uyeler]),
                        PriceReading.ts >= tr_gun_baslangici(
                            ilk_gun - timedelta(days=1)))
                .all())

    ham: dict[int, list[analiz.Okuma]] = {}
    for izleme_id, ts, fiyat, kaynak, stokta in satirlar:
        o = analiz.okuma_satiri(ts, fiyat, kaynak, stokta)
        if o is not None:
            ham.setdefault(izleme_id, []).append(o)

    gunluk = {izleme_id: analiz.pencere_gunluk_minimumlari(okumalar, sinir)
             for izleme_id, okumalar in ham.items()}

    tum_gunler: set[date] = set()
    for seri in gunluk.values():
        tum_gunler.update(seri.keys())

    kilitli_eksik = any(w.kilitli_fiyat is None for w in kilitliler)
    kilitli_toplam = sum(w.kilitli_fiyat for w in kilitliler if w.kilitli_fiyat)

    sonuc = []
    for gun in sorted(tum_gunler):
        toplam = kilitli_toplam
        eksik = kilitli_eksik
        for w in uyeler:
            fiyat = gunluk.get(w.id, {}).get(gun)
            if fiyat is None:
                eksik = True
            else:
                toplam += ek_maliyetle(fiyat, w.ek_maliyet)
        sonuc.append({"gun": gun, "toplam": None if eksik else round(toplam, 2),
                      "eksik": eksik})
    return sonuc


def uyeleri_ekle(db: Session, kullanici: User, set_id: int,
                 izleme_idler: list[int]) -> dict:
    """Seçilen izlemeleri sete ekler. Döner: {"eklendi": [...], "atlandi": [...]}.

    YA HEP YA HİÇ DEĞİL — bilinçli. Üyelikler birbirinden bağımsız; yarım
    kalmış bir set "bozuk" bir durum değil, yalnızca eksik bir listedir.
    Buna karşılık hepsini reddetmek gerçekten zarar verir: kullanıcı sekiz
    ürün işaretler, biri başka bir sekmede silinmiş diye SEKİZİ birden
    kaybeder ve seçimi baştan yapar.

    Bu yüzden her kalem tek tek işlenir ve atlananlar SEBEBİYLE bildirilir —
    "bir şeyler oldu" demek yerine hangi ürünün neden alınmadığını söylemek
    (K56: boş/eksik cevabın tek ve anlaşılır bir anlamı olmalı).

    Zaten üye olan ürün hata değildir: sonuç aynı olduğu için sessizce
    atlanır ve `zaten_uye` olarak bildirilir.
    """
    s = getir(db, kullanici, set_id)
    mevcut = {w.id for w in s.watches}

    eklendi: list[int] = []
    atlandi: list[dict] = []

    for izleme_id in izleme_idler:
        if izleme_id in mevcut:
            atlandi.append({"id": izleme_id, "sebep": "zaten_uye"})
            continue
        w = (db.query(Watch)
             .filter(Watch.id == izleme_id, Watch.user_id == kullanici.id)
             .one_or_none())
        if w is None:
            # Başkasının izlemesi ya da silinmiş kayıt — ikisi de aynı cevabı
            # almalı: var olup olmadığını sızdırmak, listeyi taramaya yarar.
            atlandi.append({"id": izleme_id, "sebep": "bulunamadi"})
            continue
        s.watches.append(w)
        eklendi.append(izleme_id)
        # Aynı istekte tekrar eden kimlik (`[5, 5]`) ikinci kez eklenmesin:
        # ekleme flush'ta `UNIQUE (watch_id, set_id)` ile patlıyor, API 500
        # dönüyordu. İkinci tekrar `zaten_uye` olarak atlanır.
        mevcut.add(izleme_id)

    db.commit()
    return {"eklendi": eklendi, "atlandi": atlandi}


def uye_cikar(db: Session, kullanici: User, set_id: int, izleme_id: int) -> bool:
    """Ürünü setten çıkarır. İZLEME SİLİNMEZ — yalnızca gruplamadan çıkar."""
    s = getir(db, kullanici, set_id)
    for w in list(s.watches):
        if w.id == izleme_id:
            s.watches.remove(w)
            db.commit()
            return True
    return False
