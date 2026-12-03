"""Ürün use-case'leri: detay, fiyat geçmişi (grafik) ve bağlam/yorum."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta

from sqlalchemy import exists, func
from sqlalchemy.orm import Session

from .. import affiliate, analiz, karar
from ..fiyat import tl
from ..models import PriceReading, Product, User, Watch
from ..zaman import tr_bugun, tr_gun, utc_simdi

# ─────────────────────────── Fiyatın yaşı (B1) ───────────────────────────
#
# `Product.son_kontrol` mağazadan yanıt alınan HER turda yenilenir — fiyat
# okunmasa da (stokta-yok yanıtı "kontrol edildi" sayılır). Kart "dün kontrol
# edildi" derken gösterdiği fiyat aylar öncesinden olabiliyordu. `fiyat_ts`
# fiyatın GERÇEK yaşıdır: fiyatlı son okumanın zamanı. Şema değişmedi; değer
# `price_readings`ten türetilir.
#
# KURAL TEK YERDE: web, CLI ve bot "N gün önceki fiyat" metnini yalnızca
# `fiyat_bayat_gun` doluysa yazar, kendisi yeniden hesaplamaz.

# "Fiyat eski" eşiği (F3): fiyatlı son okuması bu kadar günden (saat olarak)
# eski ürün. `/api/sistem/ozet`teki `fiyati_eski_urun` sayımı ve iddia
# kapıları ("hedefte", fırsatlar, set toplamı) AYNI tanımı kullanır
# (`fiyat_eski_mi`, `_eski_siniri`): bayat fiyatla "hedefte / bütçeye girdi"
# denmez.
FIYAT_ESKI_GUN = 7

# "Bayat ürün": son bu kadar saatte BAŞARILI okuması (PriceReading satırı)
# olmayan, TARANMASI BEKLENEN ürün (bkz. `bayat_urun_sayisi`).
BAYATLIK_SAAT = 24


def _fiyatli():
    """"Fiyatlı okuma"nın TEK tanımı — worker'ın kendi süzgeciyle aynı
    (`PriceReading.fiyat > 0`). NULL (stokta yok) da 0 da fiyat değildir;
    detay yolundaki `okumalar()` (`if f`) ile de aynı sonucu verir."""
    return PriceReading.fiyat > 0


def fiyat_bayat_gun(fiyat_ts: datetime | None, son_kontrol: datetime | None,
                    bugun: date | None = None) -> int | None:
    """"N gün önceki fiyat" metnindeki N; metin gerekmiyorsa None.

    Yalnızca fiyatın Türkiye günü son kontrolün Türkiye gününden ÖNCEYSE
    dolu: aynı gün okunmuş fiyat zaten "son kontrol"le aynı tazeliktedir,
    ek metin gürültü olur. N bugüne göre sayılır (en az 1) — kullanıcının
    sorusu "bu fiyat ne kadar eski", "kontrolden ne kadar önce" değil.
    """
    if fiyat_ts is None or son_kontrol is None:
        return None
    fiyat_gunu = tr_gun(fiyat_ts)
    if fiyat_gunu >= tr_gun(son_kontrol):
        return None
    return max(1, ((bugun or tr_bugun()) - fiyat_gunu).days)


def fiyat_zamanlari(db: Session, urun_idler: Iterable[int]) -> dict[int, datetime]:
    """Ürün başına fiyatlı son okumanın zamanı — TEK gruplu sorgu.

    Fiyatlı okuması olmayan ürün sözlükte HİÇ yoktur. Boş girdide veritabanına
    gidilmez.
    """
    idler = set(urun_idler)
    if not idler:
        return {}
    satirlar = (db.query(PriceReading.product_id, func.max(PriceReading.ts))
                .filter(PriceReading.product_id.in_(idler), _fiyatli())
                .group_by(PriceReading.product_id)
                .all())
    return dict(satirlar)


class FiyatYasiBilinmiyor(RuntimeError):
    """Fiyat yaşı hesaplanmadan "fiyat eski mi" soruldu.

    İddia kapıları (`izleme.hedef_durumu`, `setler.uye_fiyati`) yaşı ürünün
    üstüne yazılmış `fiyat_eski` niteliğinden okur. Nitelik yoksa sessizce
    "taze" saymak, kapıyı unutan her yeni yolda bayat fiyatla "hedefte"
    dedirtirdi; bu yüzden hata yükselir — yolu `fiyat_yasini_isle` (ya da
    `detay`) çağırmalı.
    """


def _eski_siniri(simdi: datetime | None = None) -> datetime:
    """Bu andan ÖNCEKİ fiyatlı son okuma "eski"dir (sınır dahil değil: tam
    `FIYAT_ESKI_GUN` gün önceki fiyat taze). `tazelik_ozeti` de bunu kullanır."""
    return (simdi or utc_simdi()) - timedelta(days=FIYAT_ESKI_GUN)


def fiyat_eski_mi(fiyat_ts: datetime | None, simdi: datetime | None = None) -> bool:
    """"Fiyat eski" kuralının TEK tanımı.

    Fiyatlı okuması hiç olmayan ürün (`fiyat_ts` None) eski SAYILMAZ:
    `tazelik_ozeti` onu `fiyati_eski_urun`a katmıyor (iç birleştirme), iki
    kapı aynı ürünleri söylesin diye burada da öyle. Böyle bir ürünün
    `guncel_fiyat`ı doluysa (geçmişi silinmiş/elle yazılmış) bugünkü gibi
    davranılır.
    """
    return fiyat_ts is not None and fiyat_ts < _eski_siniri(simdi)


def fiyati_eski_mi(urun: Product) -> bool:
    """Ürünün üstüne yazılmış yaş kararı; yazılmamışsa `FiyatYasiBilinmiyor`."""
    deger = getattr(urun, "fiyat_eski", None)
    if deger is None:
        raise FiyatYasiBilinmiyor(
            f"Ürün {getattr(urun, 'id', '?')} için fiyat yaşı hesaplanmadı "
            "(önce urun.fiyat_yasini_isle)")
    return deger


def _fiyat_yasini_yaz(urun: Product, fiyat_ts: datetime | None,
                      simdi: datetime | None = None) -> None:
    # Sütun değil, istek ömürlü düz nitelik: `UrunOzet` (`from_attributes`)
    # ORM nesnesinden okurken bunları da görür. models.py'ye dokunulmadı.
    urun.fiyat_ts = fiyat_ts
    urun.fiyat_bayat_gun = fiyat_bayat_gun(fiyat_ts, urun.son_kontrol)
    urun.fiyat_eski = fiyat_eski_mi(fiyat_ts, simdi)


def fiyat_yasini_isle(db: Session, urunler: Iterable[Product],
                      simdi: datetime | None = None) -> None:
    """Ürünlere `fiyat_ts`, `fiyat_bayat_gun` ve `fiyat_eski` niteliklerini
    yazar.

    Liste yollarının (izlemeler, fırsatlar) kullandığı giriş noktası: ürün
    sayısından bağımsız olarak EN ÇOK BİR sorgu açar. CLI ve bot da ORM
    nesnesini şemaya doğruladığı için alanları kendiliğinden alır.

    `simdi`: yaşın ölçüldüğü an (worker kendi tur zamanını verir); None =
    şu an. Sorgu oturumdaki BEKLEYEN (flush edilmemiş) okumayı görmez:
    `autoflush=False` oturumda az önce eklenen okumayı saymak isteyen
    çağıran önce `flush` etmeli (bkz. worker `_tek_set_uyarisi`).
    """
    urunler = [u for u in urunler if u is not None]
    zamanlar = fiyat_zamanlari(db, (u.id for u in urunler))
    for u in urunler:
        _fiyat_yasini_yaz(u, zamanlar.get(u.id), simdi)


def tazelik_ozeti(db: Session, kullanici: User | None) -> dict:
    """"Sistem çalışıyor mu, fiyatlar ne kadar taze?" — iki sayı.

    • `son_basarili_okuma`: KURULUMDAKİ fiyatlı son okumanın zamanı (yoksa
      None). Kullanıcıya özgü değil — worker herkes için tek; worker
      günlerdir kapalıysa bu eskir. API `/api/sistem/ozet` ve CLI `durum`
      aynı değeri buradan alır.
    • `fiyati_eski_urun`: KULLANICININ izlediği, fiyatı olan
      (`guncel_fiyat` dolu) ürünlerden fiyatlı son okuması
      `FIYAT_ESKI_GUN` günden (saat olarak) eski olanların sayısı.
      `kullanici` None ise (CLI `durum` hesabı belirleyemediğinde) None —
      hata değil; kurulum geneli bir sayı uydurulmaz.
    """
    son = db.query(func.max(PriceReading.ts)).filter(_fiyatli()).scalar()
    if kullanici is None:
        return {"son_basarili_okuma": son, "fiyati_eski_urun": None}
    son_fiyat = (db.query(PriceReading.product_id.label("urun_id"),
                          func.max(PriceReading.ts).label("fiyat_ts"))
                 .filter(_fiyatli())
                 .group_by(PriceReading.product_id)
                 .subquery())
    sinir = _eski_siniri()                  # `fiyat_eski_mi` ile aynı sınır
    eski = (db.query(func.count(Watch.id))
            .join(Product, Product.id == Watch.product_id)
            .join(son_fiyat, son_fiyat.c.urun_id == Product.id)
            .filter(Watch.user_id == kullanici.id,
                    Product.guncel_fiyat.isnot(None),
                    son_fiyat.c.fiyat_ts < sinir)
            .scalar())
    return {"son_basarili_okuma": son, "fiyati_eski_urun": eski or 0}


def bayat_urun_sayisi(db: Session) -> int:
    """Son `BAYATLIK_SAAT` saatte başarılı okuması olmayan, en az bir AKTİF
    izlemesi olan ürün sayısı — zamanlayıcının `bayat_urun` ölçümü ve
    `/api/sistem/ozet` bunu çağırır (tanım tek yerde).

    • "Başarılı okuma" = HERHANGİ bir `PriceReading` satırı (stokta-yok
      dahil: sayfa sağlam okundu); engel, hata, fiyatsız sayfa satır
      bırakmaz. `son_kontrol` başarısız okumada da yenilendiği için
      kullanılmaz; `baglam_ts` de değil: stokta-yok okumasında yazılmıyor,
      `betikler/baglam_doldur.py` ise okuma yapmadan yazıyor. Sorgu
      (product_id, ts) indeksini kullanır.
    • A2'den beri worker yalnızca aktif izlemesi olan ürünü tarar
      (`worker.taranacak_urunler`'deki aynı EXISTS). Duraklatılmış ya da
      izleyensiz ürün hiç taranmadığı için "bayat" sayılırsa ölçüm sessiz
      bozulmayı değil kullanıcının tercihini gösterirdi.
    """
    sinir = utc_simdi() - timedelta(hours=BAYATLIK_SAAT)
    taze_okuma = exists().where(PriceReading.product_id == Product.id,
                                PriceReading.ts >= sinir)
    aktif_izleme = exists().where(Watch.product_id == Product.id,
                                  Watch.aktif.is_(True))
    return db.query(Product).filter(aktif_izleme, ~taze_okuma).count()


def okumalar(db: Session, urun_id: int) -> list[analiz.Okuma]:
    # `source_id` de çekilir (BACKLOG B2): `kaynak_serileri` bunu aynı
    # sonuçtan türetir, ikinci bir sorgu açmaz — "sorgu sayısı artmamış"
    # kabul ölçütü budur.
    satirlar = (db.query(PriceReading.source_id, PriceReading.ts, PriceReading.fiyat)
                .filter(PriceReading.product_id == urun_id)
                .order_by(PriceReading.ts)
                .all())
    return [analiz.Okuma(ts=ts, fiyat=f, source_id=source_id)
            for source_id, ts, f in satirlar if f]


def stok_yok_gunleri(db: Session, urun_id: int) -> dict[int, set[date]]:
    """BACKLOG B4 — kaynak başına, "tarandı ve stokta yoktu" günleri.

    `okumalar()`in `if f` süzgeci bu satırları (fiyat=None) zaten atıyor —
    doğru davranış, medyan/dip hesabı stok-yok satırlarını hiç görmemeli.
    Ama grafiğin "hiç taranmadı" ile "tarandı, stokta yoktu"yu ayırabilmesi
    için AYRI bir sorgu gerekiyor: ilki boşluk hiç göstermez, ikincisi
    çizgiyi keser (bkz. gunluk_seri/kaynak_serileri).
    """
    satirlar = (db.query(PriceReading.source_id, PriceReading.ts)
                .filter(PriceReading.product_id == urun_id,
                        PriceReading.stokta_var.is_(False))
                .all())
    out: dict[int, set[date]] = {}
    for source_id, ts in satirlar:
        out.setdefault(source_id, set()).add(tr_gun(ts))
    return out


def gunluk_seri(db: Session, urun_id: int,
                gecmis: list[analiz.Okuma] | None = None,
                stok_yok: dict[int, set[date]] | None = None) -> list[dict]:
    """Grafik verisi: gün başına TEK nokta (bkz. MIMARI K4).

    Ham okumaları göndermek grafiği de bozar: sık taranan ürün 48 nokta,
    seyrek taranan 2 nokta üretir ve çizgi yanıltıcı biçimde 'yoğun' görünür.

    BACKLOG B4 — bir gün yalnızca HİÇBİR kaynaktan fiyat gelmediyse VE en az
    bir kaynak o gün açıkça "stokta yok" dediyse boşluk sayılır
    (`fiyat: None, stokta: False`). Bir kaynak stokta yokken başka bir
    kaynaktan fiyat geldiyse ürün GERÇEKTEN alınabilir durumdaydı — o gün
    boşluk DEĞİL, gelen fiyatla gösterilir.
    """
    ham = okumalar(db, urun_id) if gecmis is None else gecmis
    fiyatlar = analiz.gunluk_minimumlar(ham)
    if stok_yok is None:
        stok_yok = stok_yok_gunleri(db, urun_id)
    boslukta: set[date] = set()
    for gunler in stok_yok.values():
        boslukta |= gunler
    boslukta -= fiyatlar.keys()
    return [{"gun": g, "fiyat": fiyatlar.get(g), "stokta": g not in boslukta}
            for g in sorted(fiyatlar.keys() | boslukta)]


def baglam(db: Session, urun: Product,
           gecmis: list[analiz.Okuma] | None = None) -> dict | None:
    """'Bu iyi bir fiyat mı?' + insan cümlesi. Yeterli veri yoksa None."""
    if urun.guncel_fiyat is None:
        return None
    ham = okumalar(db, urun.id) if gecmis is None else gecmis
    b = analiz.fiyat_baglami(ham, urun.guncel_fiyat)
    if b is None:
        return None
    return {
        "sinyal": b.sinyal,
        "emoji": b.emoji,
        "yorum": analiz.yorum(b, urun.guncel_fiyat),
        "dip90": b.dip90,
        "medyan90": b.medyan90,
        "yuzdelik": b.yuzdelik,
        "tum_zamanlar_dibi": b.tum_zamanlar_dibi,
        "tum_zamanlar_dibi_tarih": b.tum_zamanlar_dibi_tarih,
        "en_dusuk_gun": b.en_dusuk_gun,
        "gun_sayisi": b.gun_sayisi,
        "sahte_indirim": b.sahte_indirim,
        "trend_yonu": b.trend_yonu,
        "iyi_firsat": b.iyi_firsat,
    }


def kaynak_serileri(urun: Product, gecmis: list[analiz.Okuma],
                    stok_yok: dict[int, set[date]] | None = None) -> list[dict]:
    """BACKLOG B2 — geçmişi kaynak bazında böler: grafikte mağaza başına
    ayrı çizgi çizilebilsin diye `PriceReading.source_id` zaten yazılıyordu
    (models.py yorumu) ama bu niyet hiç ürüne çıkmamıştı.

    TEK KAYNAKLI ÜRÜNDE BOŞ LİSTE döner: istemci fazladan bir "mağazalara
    ayır" düğmesi göstermemeli (B3) — birleşik `gecmis` zaten aynı çizgiyi
    çiziyor. `gecmis`, `detay()`'in `okumalar()`dan ZATEN çektiği liste —
    ikinci bir sorgu YOK.

    BACKLOG B4 — boşluk burada KAYNAK BAŞINA: `gunluk_seri`nin aksine
    "başka bir kaynaktan fiyat geldi mi" diye bakılmaz, HER ÇİZGİ KENDİ
    mağazasının o gün stokta olup olmadığını gösterir.
    """
    ham: dict[int, list[analiz.Okuma]] = {}
    for o in gecmis:
        ham.setdefault(o.source_id, []).append(o)

    if len(ham) < 2:
        return []

    stok_yok = stok_yok or {}
    host_map = {k.id: k.host for k in urun.sources}
    sonuc = []
    for source_id, okumalar in ham.items():
        fiyatlar = analiz.gunluk_minimumlar(okumalar)
        boslukta = stok_yok.get(source_id, set()) - fiyatlar.keys()
        sonuc.append({
            "kaynak_id": source_id,
            "host": host_map.get(source_id, "?"),
            "noktalar": [
                {"gun": g, "fiyat": fiyatlar.get(g), "stokta": g not in boslukta}
                for g in sorted(fiyatlar.keys() | boslukta)
            ],
        })
    return sonuc


def _kaynak_pazari(k) -> dict:
    """Tek kaynağın pazar derinliği + tek satıcı kararı (F6).

    Fark kaynağın KENDİ en ucuzuna (`son_fiyat` — toplayıcıdaki ilk satır)
    göre; kural `karar.ikinci_fark_yuzde` / `karar.tek_saticiya_bagli`.
    Gösterim için bir ondalığa yuvarlanır, karar yuvarlanmamış değerle."""
    fark = karar.ikinci_fark_yuzde(k.son_fiyat, k.ikinci_fiyat)
    return {
        "satici_sayisi": k.satici_sayisi,
        "ikinci_fiyat": k.ikinci_fiyat,
        "ikinci_fark_yuzde": round(fark, 1) if fark is not None else None,
        "tek_satici_notu": karar.tek_saticiya_bagli(fark),
    }


BOS_PAZAR = {"satici_sayisi": None, "ikinci_fiyat": None,
             "ikinci_fark_yuzde": None, "tek_satici_notu": False}


def pazar_kaynagi(urun: Product):
    """Pazar bilgisinin okunduğu TEK kaynak (F6): satıcı sayısı dolu
    kaynaklardan satıcı sayısı en büyük olanı; yoksa None. Seçim başka
    yerde yazılmaz."""
    pazarli = [k for k in urun.sources if k.satici_sayisi]
    if not pazarli:
        return None
    return max(pazarli, key=lambda s: s.satici_sayisi or 0)


def pazar_ozeti(urun: Product) -> dict:
    """Ürünün pazar özeti (F6), `pazar_kaynagi`nın seçtiği kaynaktan.

    Bot kartı (`kartlar._pazar_satiri`), set karşılaştırması
    (`setler._pazar_alanlari`), CLI ve worker'ın uyarı notu bunu çağırır.
    Pazar kaynağı yoksa `BOS_PAZAR`."""
    k = pazar_kaynagi(urun)
    if k is None:
        return dict(BOS_PAZAR)
    return _kaynak_pazari(k)


def tek_satici_cumlesi(ozet: dict) -> str | None:
    """Tek satıcı notunun TEK metni (CLI, bot, uyarı gövdesi, F6); not
    geçerli değilse None. Yalnızca sayı ve sabit kelime: Markdown kaçışı
    gerekmez."""
    if not ozet.get("tek_satici_notu"):
        return None
    yuzde = f"{ozet['ikinci_fark_yuzde']:.1f}".replace(".", ",").removesuffix(",0")
    return (f"Bu fiyat tek satıcıya bağlı: 2. en ucuz satıcı "
            f"{tl(ozet['ikinci_fiyat'])} (%{yuzde} daha pahalı).")


# ─────────────────────────── Kural sağlığı (F7) ───────────────────────────
#
# Kurallar `karar.guven_izle` / `karar.baslik_izle`'de; burada yalnızca
# GÖSTERİM kararı ve cümleler. Web, CLI, bot ve uyarı gövdesi aynı cümleyi
# buradan alır. Yalnızca işaret: okuma reddedilmez, uyarı üretilmez.

GUVEN_METNI = {"json-ld": "yapısal veri", "secici": "sayfa seçicisi",
               "meta": "meta etiketi", "regex": "sayfa metni"}
# Öbür durumlarda (ENGELLI, HATA, OLU, STOKTA_YOK) `son_guven` bayat olabilir.
GUVEN_GOSTERILEN_DURUMLAR = ("OK", "BEKLEMEDE")


def baslik_kirp(metin: str, n: int = 60) -> str:
    return metin if len(metin) <= n else metin[: n - 1] + "…"


def guncel_kaynak(urun):
    """Ürünün güncel fiyatını veren kaynak, yoksa None. `getattr`: bot
    testlerinin sahte ürün nesnelerinde bu alan yok."""
    kid = getattr(urun, "guncel_kaynak_id", None)
    if kid is None:
        return None
    return next((k for k in getattr(urun, "sources", []) if k.id == kid), None)


def _saglik(k) -> tuple[bool, bool, bool]:
    """(güven gösterilir, güven düştü, ürün değişmiş olabilir) — tek hesap
    yeri. `getattr`: sahte kaynak nesnelerine dayanıklı."""
    son_guven = getattr(k, "son_guven", None)
    gosterilir = (getattr(k, "durum", None) in GUVEN_GOSTERILEN_DURUMLAR
                  and son_guven in karar.GUVEN_SIRASI)
    dustu = gosterilir and karar.guven_dustu_mu(
        getattr(k, "guven_referans", None), son_guven,
        getattr(k, "guven_dusuk_seri", 0) or 0)
    degisti = bool(
        getattr(k, "durum", None) != "OLU"
        and karar.urun_degismis_olabilir(getattr(k, "baslik_farkli_seri", 0) or 0)
        and getattr(k, "baslik_referans", None) and getattr(k, "son_baslik", None))
    return gosterilir, dustu, degisti


def kaynak_saglik_cumlesi(k) -> str | None:
    """Kaynağın TEK sağlık cümlesi; öncelik: başlık > okuma yöntemi düşüşü >
    regex (düşük güven). Hiçbiri yoksa None."""
    gosterilir, dustu, degisti = _saglik(k)
    if degisti:
        return (f"Ürün değişmiş olabilir ({k.host}): sayfadaki ad "
                f"\"{baslik_kirp(k.baslik_referans)}\" iken şimdi "
                f"\"{baslik_kirp(k.son_baslik)}\". Bu fiyat başka bir ürüne "
                "ait olabilir; linki kontrol et.")
    if dustu:
        return (f"Fiyat okuma yöntemi zayıfladı ({k.host}): önceden "
                f"{GUVEN_METNI[k.guven_referans]}, artık "
                f"{GUVEN_METNI[k.son_guven]}. Site sayfasını değiştirmiş "
                "olabilir; fiyatı mağazada teyit et.")
    if gosterilir and k.son_guven == "regex":
        return (f"Fiyat {k.host} sayfasının metninden okunuyor (düşük güven); "
                "fiyatı mağazada teyit et.")
    return None


def kaynak_sagligi(k) -> dict:
    """Kaynağın API'deki sağlık alanları (KaynakYaniti)."""
    gosterilir, dustu, degisti = _saglik(k)
    guven = k.son_guven if gosterilir else None
    return {
        "guven": guven,
        "guven_metni": GUVEN_METNI.get(guven) if guven else None,
        "guven_zayif": guven == "regex",
        "guven_dustu": dustu,
        "guven_referans": k.guven_referans if dustu else None,
        "urun_degismis_olabilir": degisti,
        "baslik_referans": getattr(k, "baslik_referans", None),
        "son_baslik": getattr(k, "son_baslik", None),
        "onaylanabilir": dustu or degisti,
        "saglik_notu": kaynak_saglik_cumlesi(k),
    }


def urun_saglik_notu(urun) -> str | None:
    """Fiyatı veren kaynağın sağlık cümlesi (kart, liste, uyarı gövdesi)."""
    k = guncel_kaynak(urun)
    return kaynak_saglik_cumlesi(k) if k is not None else None


def urun_guven_metni(urun) -> str | None:
    """Fiyatı veren kaynağın okuma yöntemi ("yapısal veri" …), gösterilmiyorsa
    None."""
    k = guncel_kaynak(urun)
    if k is None or not _saglik(k)[0]:
        return None
    return GUVEN_METNI[k.son_guven]


def _kaynak(k) -> dict:
    """Kaynağı API biçimine çevirir; çıkış linkini burada üretir."""
    cikis, ortaklik_var = affiliate.cikis_linki(k.url)
    return {
        "id": k.id, "url": k.url, "host": k.host, "satici": k.satici,
        "son_fiyat": k.son_fiyat, "durum": k.durum,
        "son_kontrol": k.son_kontrol,
        "cikis_url": cikis, "ortaklik": ortaklik_var,
        **_kaynak_pazari(k),
        **kaynak_sagligi(k),
    }


def en_ucuz_kaynak(urun: Product):
    """O an GERÇEKTEN alınabilir en ucuz kaynak, yoksa None.

    Eleme kuralı `KaynakTablosu`nun `enUcuzKaynak`ıyla
    (arayuz/src/yardimcilar/kaynakDurumu.ts) BİREBİR aynı — durum OK ve
    fiyat bilinen: STOKTA_YOK ya da ENGELLİ bir kaynağın eski fiyatı "en
    ucuz" işaretlenirse kullanıcı satın alamayacağı bir mağazaya yönlenir.

    Kaynağın KENDİSİ döner, linki değil: G3 ortaklık çıkış linkini
    istiyor, H1'in CSV'si ise ham mağaza adresini (bkz. disa_aktar.py).
    Kural tek yerde kalsın diye ayrıldı.
    """
    adaylar = [k for k in urun.sources if k.durum == "OK" and k.son_fiyat is not None]
    if not adaylar:
        return None
    return min(adaylar, key=lambda k: k.son_fiyat)


def en_ucuz_magaza_url(urun: Product) -> str | None:
    """BACKLOG G3 — bildirimdeki "Mağazaya git" o an EN UCUZ kaynağa
    gitmeli, ilk eklenen kaynağa değil."""
    en_ucuz = en_ucuz_kaynak(urun)
    if en_ucuz is None:
        return None
    cikis, _ = affiliate.cikis_linki(en_ucuz.url)
    return cikis


def detay(db: Session, urun: Product) -> dict:
    """UrunDetay şemasına uyan sözlük — grafik + kaynaklar + yorum.

    Fiyat geçmişi BİR KEZ okunup hem grafiğe hem bağlama veriliyor. Eskiden
    `gunluk_seri` ve `baglam` ayrı ayrı sorguluyordu: her ürün detayında iki
    tam geçmiş taraması, üstelik bu uç arayüzde her ürün açılışında çağrılıyor.
    """
    gecmis = okumalar(db, urun.id)
    stok_yok = stok_yok_gunleri(db, urun.id)
    # Fiyat yaşı ZATEN okunan geçmişten: ek sorgu yok.
    fiyat_ts = max((o.ts for o in gecmis), default=None)
    _fiyat_yasini_yaz(urun, fiyat_ts)
    return {
        "id": urun.id,
        "ad": urun.ad,
        "kategori": urun.kategori,
        "guncel_fiyat": urun.guncel_fiyat,
        "guncel_satici": urun.guncel_satici,
        "puan": urun.puan,
        "yorum_sayisi": urun.yorum_sayisi,
        "son_kontrol": urun.son_kontrol,
        # BACKLOG A4 bu beşini UrunOzet'e ekledi ama bu sözlüğe YAZMAMIŞTI —
        # sonuç: UrunDetay'da hepsi sessizce None dönüyordu, DB'de değer
        # olsa bile (Pydantic eksik anahtarı alan varsayılanıyla dolduruyor).
        # BACKLOG A7'de gerçek tarayıcı ekran görüntüsüyle yakalandı: detay
        # sayfasında grafik veri gösterirken analiz kutusu "hiç fiyat
        # okunmadı" diyordu — çünkü `gecmis_gun` buradan hep None geliyordu.
        "sinyal": urun.sinyal,
        "dip90": urun.dip90,
        "medyan90": urun.medyan90,
        "yuzdelik": urun.yuzdelik,
        "gecmis_gun": urun.gecmis_gun,
        "fiyat_ts": urun.fiyat_ts,
        "fiyat_bayat_gun": urun.fiyat_bayat_gun,
        "kaynaklar": [_kaynak(k) for k in urun.sources],
        "saglik_notu": urun_saglik_notu(urun),           # F7
        "gecmis": gunluk_seri(db, urun.id, gecmis, stok_yok),
        "seriler": kaynak_serileri(urun, gecmis, stok_yok),
        "baglam": baglam(db, urun, gecmis),
    }
