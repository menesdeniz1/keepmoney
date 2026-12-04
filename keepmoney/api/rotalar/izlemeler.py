"""İzleme rotaları — ürünün ana akışı."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from ... import semalar, toplayici
from ...cekici import HttpCekici
from ...servisler import izleme as svc
from ...servisler import urun as urun_svc
from ..deps import DB, Kullanici

router = APIRouter(prefix="/api/izlemeler", tags=["izleme"])


@router.get("", response_model=list[semalar.IzlemeYaniti])
def listele(k: Kullanici, db: DB):
    return svc.izlemeler(db, k)


# `/{izleme_id}`den ÖNCE tanımlı olmalı: FastAPI yolları sırayla eşler,
# aksi hâlde "kivilcimlar" bir izleme id'si olarak yorumlanmaya çalışılır
# ve int dönüşümü 422 ile patlar — kıvılcım ucuna hiç ulaşılmaz.
@router.get("/kivilcimlar", response_model=dict[int, list[float]])
def kivilcimlar(k: Kullanici, db: DB,
               gun: int = Query(svc.KIVILCIM_VARSAYILAN_GUN,
                                ge=svc.KIVILCIM_MIN_GUN,
                                le=svc.KIVILCIM_AZAMI_GUN)):
    """Panel kartlarındaki minik grafik için toplu veri — ayrı uç, çünkü
    liste yanıtına (`GET /api/izlemeler`) gömülseydi her ürünün 90 günlük
    fiyat dizisiyle yanıt üç katına çıkardı. Kart göründükten sonra ikinci
    istekle, gecikmeli yüklenebilsin diye ayrıldı."""
    return svc.kivilcimlar(db, k, gun)


@router.post("", response_model=semalar.IzlemeYaniti,
             status_code=status.HTTP_201_CREATED)
def ekle(istek: semalar.IzlemeEkleIstegi, k: Kullanici, db: DB):
    """Link yapıştır, izlemeye alsın.

    Fiyat okuma İSTEK İÇİNDE yapılmaz — kullanıcı 10 saniye beklemesin.
    Ürün sıraya alınır, tarama worker'ı ilk turda okur ve gerçek adı yazar.
    """
    try:
        return svc.ekle(db, k, str(istek.url), istek.hedef_fiyat,
                        istek.acil_fiyat, istek.set_idler)
    except svc.KotaDoldu as e:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(e)) from e
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e


@router.get("/{izleme_id}", response_model=semalar.IzlemeDetay)
def detay(izleme_id: semalar.Kimlik, k: Kullanici, db: DB):
    """Grafik + 'bu iyi fiyat mı' yorumu dahil tam detay."""
    try:
        w = svc.izleme_getir(db, k, izleme_id)
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e

    urun = urun_svc.detay(db, w.product)
    # F3 — `urun_svc.detay` fiyat yaşını yazdıktan SONRA (sıra önemli); bir
    # kez hesaplanır, iki alan da ondan (CLI `detay` ile aynı).
    hedef_durumu = svc.hedef_durumu(w)
    return {
        "id": w.id,
        "hedef_fiyat": w.hedef_fiyat,
        "acil_fiyat": w.acil_fiyat,
        "aktif": w.aktif,
        "kilitli": w.kilitli,
        "kilitli_fiyat": w.kilitli_fiyat,
        "sustur_bitis": w.sustur_bitis,
        "set_idler": [s.id for s in w.setler],
        # BACKLOG E1/E3/E4 — bu sözlük ELLE kuruluyor, `Watch` ORM
        # nesnesinin `from_attributes` ile otomatik eşlenmesi DEĞİL; A7'de
        # tam bu şekilde `urun_svc.detay()`nin 5 alanı unutulmuştu (aynı
        # sözlük-elle-kurma deseni). Buradaki üç alan atlanırsa
        # `IzlemeDetay` şemasının varsayılanına (`None`) sessizce düşer —
        # detay sayfası "Yüzde düşüş" kutusunu ve "N gün sonra yeniden
        # uyarır" metnini GERÇEK değer ne olursa olsun boş gösterirdi.
        "dusus_yuzdesi": w.dusus_yuzdesi,
        "yeniden_kur_gun": w.yeniden_kur_gun,
        "yeniden_kur_etkin_gun": svc.yeniden_kur_etkin_gun(w),
        "son_bildirim_ts": w.son_bildirim_ts,
        # E1 — aynı tuzak: unutulursa "Alındı: … · <tarih>" tarihsiz kalırdı.
        "kilit_ts": w.kilit_ts,
        "alim_sonrasi_bitis": svc.alim_sonrasi_bitisi(w),
        "urun": urun,
        "hedefte": hedef_durumu == "hedefte",
        "eski_fiyatla_hedef_alti": hedef_durumu == "eski",
        # F5 — aynı tuzak (A7): unutulursa ek maliyet görünmez.
        "ek_maliyet": w.ek_maliyet,
        "etkin_fiyat": svc.etkin_fiyat(w),
        "fiyat_durumu_gosterim": svc.fiyat_durumu_gosterim(w, hedef_durumu),
        "eski_fiyat_aciklamasi": svc.eski_fiyat_aciklamasi(hedef_durumu),
    }


@router.patch("/{izleme_id}", response_model=semalar.IzlemeYaniti)
def guncelle(izleme_id: semalar.Kimlik, istek: semalar.IzlemeGuncelleIstegi,
             k: Kullanici, db: DB):
    try:
        return svc.guncelle(db, k, izleme_id,
                            **istek.model_dump(exclude_unset=True))
    except svc.GecersizDeger as e:
        # Kayıt var, değer kurala uymuyor: "bulunamadı" değil, hatalı istek.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e


@router.post("/{izleme_id}/aldim", response_model=semalar.IzlemeYaniti)
def aldim(izleme_id: semalar.Kimlik, k: Kullanici, db: DB,
          istek: semalar.AldimIstegi | None = None):
    """E1 — "Bunu aldım": kilitler, set toplamına ödenen fiyatla girer.
    Kural `servisler/izleme.py::aldim`de.

    Hata eşlemesi: servis "bulunamadı"yı da "fiyat bilinmiyor"u da
    `IzlemeHatasi` ile bildiriyor; ayırt etmek için sahiplik önce
    `izleme_getir` ile denetlenir (404, `kaynak_onerileri` ile aynı düzen).
    Sonra: sınır dışı değer `GecersizDeger` → 400 (PATCH ile aynı), fiyat
    bilinmiyor → 409 (kayıt var ama şu anki durumu isteği karşılamıyor;
    kullanıcı fiyatı yazarak çözer).
    """
    try:
        svc.izleme_getir(db, k, izleme_id)
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    try:
        return svc.aldim(db, k, izleme_id,
                         fiyat=istek.fiyat if istek else None)
    except svc.GecersizDeger as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from e


@router.post("/{izleme_id}/vazgec", response_model=semalar.IzlemeYaniti)
def vazgec(izleme_id: semalar.Kimlik, k: Kullanici, db: DB):
    """E1 — "Aldım"ı geri alır (kilit, ödenen fiyat ve alım tarihi silinir)."""
    try:
        return svc.vazgec(db, k, izleme_id)
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e


@router.delete("/{izleme_id}", status_code=status.HTTP_204_NO_CONTENT)
def sil(izleme_id: semalar.Kimlik, k: Kullanici, db: DB):
    try:
        svc.sil(db, k, izleme_id)
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e


# ── Çoklu kaynak: toplayıcıdan öneri, kullanıcı onayıyla ekleme ──
# Bu iki uç bilinçli olarak AYRI. Arama sonucu hiçbir şeyi değiştirmez;
# yalnızca kullanıcı bir adayı seçtiğinde kaynak eklenir. Otomatik
# eşleştirme yapılmıyor: "RTX 5070 Ti Prime" ile "Prime OC" ayrı ürünler ve
# yanlış eşleştirme, yanlış ürünün fiyatını doğru ürünün geçmişine yazar —
# sessiz, grafiğe işleyen, geri dönüşü olmayan bir veri hatası.

@router.get("/{izleme_id}/kaynak-onerileri",
            response_model=list[semalar.KaynakOnerisi])
def kaynak_onerileri(izleme_id: semalar.Kimlik, k: Kullanici, db: DB,
                     q: str | None = Query(None, description=(
                         "Elle arama metni (kırpılmış 2–120 karakter). "
                         "Verilirse ürün adı yerine bununla aranır."))):
    """Bu ürünü satan başka mağazalar için toplayıcıda arar.

    Ne aranacağını servis seçer (`servisler/izleme.py::arama_sorgusu`):
    elle `q` → okunmuş ürün adı → linkten türetme. Hiçbiri yoksa 409.

    YAVAŞ UÇ (~1-8 sn): dış siteye çıkıyor ve gerekirse gerçek tarayıcı
    açılıyor. Kullanıcının açıkça tetiklediği bir işlem olduğu için kabul
    edilebilir; arayüz bekleme durumu gösteriyor.

    BOŞ LİSTE = "sayfa okundu, eşleşme yok". Toplayıcıya ulaşılamazsa 503
    döner — arayüz ikisine de "eşleşme bulunamadı" diyordu ve ağ hatası,
    ürünün hiçbir yerde satılmadığı gibi görünüyordu.
    """
    try:
        w = svc.izleme_getir(db, k, izleme_id)
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e

    # Ürün adı ilk taramada okunuyor; o ana kadar `ad` link kimliğidir
    # ("B0BSLHZKB6"). Onunla arama yapmak HER ZAMAN boş sonuç verir ve arayüz
    # bunu "eşleşme bulunamadı" diye gösterirdi — kullanıcı özelliğin
    # çalışmadığını sanır. Gerçek bir denemede tam olarak bu oldu: link
    # eklendi, hemen arandı, akakçe "B0BSLHZKB6" için hiçbir şey döndürmedi.
    # Boş liste yerine SEBEBİ söylüyoruz; toplayıcıya da gereksiz istek gitmez.
    # F1: ürün HİÇ okunamıyorsa ad hiç gelmez — bu yüzden "bekle" değil,
    # "ne arayacağını yaz" deniyor (arayüz bu durumda elle arama kutusunu açar).
    try:
        sorgu = svc.urun_arama_sorgusu(w.product, q)
    except svc.GecersizDeger as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    if sorgu is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Ürün adı henüz okunmadı ve linkten arama metni çıkarılamadı — "
            "ne arayacağını yaz (ör. marka ve model).")

    cekici = HttpCekici()
    try:
        return toplayici.ara(cekici, sorgu)
    except toplayici.ErisimHatasi as e:
        # Kalıcı bir arıza değil; kullanıcı biraz sonra tekrar deneyebilir ya
        # da mağaza linkini elle ekleyebilir. Arayüz bunu böyle anlatıyor.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, str(e),
            headers={"Retry-After": "30"}) from e
    except toplayici.MesgulHata as e:
        # 503 + Retry-After: geçici bir doluluk, kalıcı bir hata değil.
        # Kuyruğa almak yerine hızlı reddediyoruz — bekleyen istek FastAPI'nin
        # iş parçacığı havuzunu tutar ve yeterince birikirse TÜM API durur.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, str(e),
            headers={"Retry-After": "5"}) from e
    finally:
        cekici.kapat()


@router.post("/{izleme_id}/kaynaklar", response_model=semalar.KaynakYaniti,
             status_code=status.HTTP_201_CREATED)
def kaynak_ekle(izleme_id: semalar.Kimlik, istek: semalar.KaynakEkleIstegi,
                k: Kullanici, db: DB):
    """Kullanıcının SEÇTİĞİ adayı bu ürüne kaynak olarak bağlar."""
    try:
        kaynak = svc.kaynak_ekle(db, k, izleme_id, str(istek.url))
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    db.commit()
    return urun_svc._kaynak(kaynak)


@router.post("/{izleme_id}/kaynaklar/{kaynak_id}/saglik-onayla",
             response_model=semalar.KaynakYaniti)
def kaynak_saglik_onayla(izleme_id: semalar.Kimlik, kaynak_id: semalar.Kimlik, k: Kullanici, db: DB):
    """F7 — "ürün değişmiş olabilir" / "okuma yöntemi zayıfladı" işaretini
    kaldırır (şimdiki başlık ve okuma yöntemi referans olur). Başkasının
    izlemesi ya da başka ürünün kaynağı: 404."""
    try:
        kaynaklar = svc.kaynak_sagligini_onayla(db, k, izleme_id, kaynak_id)
    except svc.IzlemeHatasi as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    return urun_svc._kaynak(kaynaklar[0])
