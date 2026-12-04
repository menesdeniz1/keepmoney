"""Telegram mesaj ve klavye kurucuları.

Bu modül SAF DEĞİLDİR (alan katmanı gibi): aiogram import edilmez, ağ çağrısı
ve oturum açma yoktur, ama servis katmanını (`servisler.izleme`,
`servisler.urun`) import eder — "hedefte mi", etkin fiyat, pazar özeti ve
sağlık cümleleri oradan okunur, burada yeniden hesaplanmaz. Girdi ORM model
nesneleridir; ilişkiler (`urun.sources` gibi) tembel yüklenirken oturumdan
okunabilir. Çıktı: metin ve düğme sözlükleri. Sebep tanıdık: mesaj biçimi,
ürünün kullanıcıya dokunduğu yerdir ve ağ/kütüphane olmadan test edilebilmelidir.
Handler katmanı bu çıktıları aiogram nesnelerine çevirir, başka iş yapmaz.

Düğme verisi (`callback_data`) Telegram'da 64 BAYT ile sınırlı — bu yüzden
kısa eylem kodları kullanılır ("h:12:45000" gibi), okunaklı isimler değil.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from ..analiz import Baglam
from ..ayarlar import ayarlar
from ..fiyat import kisa_tl, tl
from ..servisler import izleme as izleme_svc
from ..servisler import ozet as ozet_svc
from ..zaman import utc_simdi

# Telegram callback_data sınırı. Aşılırsa düğme SESSİZCE çalışmaz.
CALLBACK_SINIRI = 64

# Markdown'da anlam taşıyan karakterler. ÜRÜN ADI KAZINMIŞ HTML'DEN GELİR —
# yani saldırganın kontrolündeki bir metindir. Kaçırılmazsa bir mağaza
# sayfası ürün adına `[tıkla](https://kotu.site)` yazarak botun mesajında
# köprü üretebilir (kimlik avı) ya da `*` ile biçimi bozup mesajı okunmaz
# hâle getirebilir.
MARKDOWN_OZEL = ("_", "*", "`", "[", "]")


def md_kacir(metin: str) -> str:
    """Dış kaynaklı metni Markdown'da güvenli hâle getirir."""
    for k in MARKDOWN_OZEL:
        metin = metin.replace(k, "\\" + k)
    return metin


def _govde(metin: str) -> str:
    """Dış kaynaklı metni ESKİ Markdown'da (v1) varlık DIŞINA güvenle koyar.

    Gövde kaçışının TEK yeri: varlık dışında `md_kacir` çalışır, ama `]`
    kaçırılmaz — v1 `\\]`'yi kaçış saymaz, ters bölü ekranda görünürdü
    ("Kingston [16GB\\]"). `[` kaçışlı olduğu için yalnız `]` köprü açamaz.
    Kalının İÇİNE konacak metin için bu değil `_kalin` kullanılır.
    """
    return md_kacir(metin).replace("\\]", "]")


def _kirp(metin: str, uzunluk: int) -> str:
    """Uzunluk sınırı — HAM metin üzerinde. Kaçış çağıranın işi (`_govde`
    ya da `_kalin`): doğru kaçış, metnin varlığın içine mi dışına mı
    konduğuna bağlı."""
    return metin if len(metin) <= uzunluk else metin[: uzunluk - 1] + "…"


def karsilama(bagli: bool, eposta: str | None = None) -> str:
    if bagli:
        return (f"👋 Hoş geldin! Hesabın bağlı: {_govde(eposta or '')}\n\n"
                "/liste — takip ettiklerin\n"
                "/yardim — neler yapabilirim")
    return (
        "👋 Ben KeepMoney botuyum.\n\n"
        "Fiyat uyarılarını buradan alabilir, hedeflerini buradan "
        "değiştirebilirsin.\n\n"
        "Başlamak için siteden **Ayarlar → Telegram'a bağla** de ve çıkan "
        "bağlantıya tıkla. Chat ID kopyalaman gerekmiyor."
    )


def baglama_basarili(eposta: str) -> str:
    # E-posta kullanıcı girdisi: `ali_veli@x.com` kaçışsız giderse v1
    # ayrıştırma hatası verir; bağlama yazılır ama onay mesajı gidemez.
    return (f"✅ Hesabın bağlandı: {_govde(eposta)}\n\n"
            "Bundan sonra fiyat uyarıları buraya da düşecek.\n"
            "/liste ile takip ettiklerini görebilirsin.")


def baglama_basarisiz() -> str:
    return ("⚠️ Bu bağlantı geçersiz ya da süresi dolmuş.\n\n"
            "Siteden **Ayarlar → Telegram'a bağla** ile yeni bir bağlantı "
            f"üret — bağlantılar {ayarlar().telegram_baglama_omru_dk} dakika "
            "geçerlidir.")


# Grup sohbetinde bağlama denenince verilen yanıt. Düz metin (biçimsiz).
YALNIZCA_OZEL = ("🔒 KeepMoney yalnızca özel sohbette çalışır. "
                 "Bağlantıyı bota doğrudan (özel mesajda) aç.")


YARDIM = (
    "🤖 *KeepMoney*\n\n"
    "*Ürün eklemek:* linki buraya yapıştır.\n"
    "Hedef de vermek istersen linkten sonra yaz:\n"
    "`https://... 45000`\n\n"
    "/liste — takip ettiğin ürünler\n"
    "/durum — özet: kaç ürün, kaçı hedefte\n"
    "/yardim — bu mesaj\n\n"
    "Ürün adı yazarsan o ürünün kartını getiririm. Karttaki düğmelerle:\n"
    "🎯 hedefi değiştir (yüzdelik kısayol ya da elle yaz)\n"
    "📉 %15 düşünce haber ver  ·  🔕 sustur  ·  ⏸ duraklat  ·  🗑 takipten çıkar"
)


def liste_metni(izlemeler: list) -> str:
    """Takip listesi. Hedefte olanlar önce — kullanıcı önce fırsatı görsün.

    "Hedefte" kararı serviste (`izleme.hedef_durumu`, F3): fiyatı eski ürün
    hedefin altında olsa da 🎯 almaz, "fiyat eski" der. İzlemeler fiyat yaşı
    işlenmiş gelmeli (`izleme.izlemeler()`).

    Y1 — her satır izleme kimliğiyle (`#<id>`) başlar: CLI ve web aynı
    kimliği kullanır (`detay <id>`, `hedef <id> …`); telefondan bakan
    kullanıcı kimliği aramak zorunda kalmasın. Yalnızca rakam: kaçış gerekmez."""
    if not izlemeler:
        return ("Henüz takip ettiğin ürün yok. Bir ürün linkini buraya "
                "yapıştırarak başla.")

    def sira(w):
        return (0 if izleme_svc.hedefte_mi(w) else 1,
                w.product.ad if w.product else "")

    satirlar = [f"📋 *{len(izlemeler)} ürün izleniyor*\n"]
    for w in sorted(izlemeler, key=sira):
        if not w.product:
            continue
        f, h = w.product.guncel_fiyat, w.hedef_fiyat
        # F5 — kalan mesafe etkin fiyatla (ek maliyet dahil); manşet fiyat
        # mağaza fiyatı, ek ayrıca işaretlenir.
        etkin = izleme_svc.etkin_fiyat(w)
        ek_eki = f" (+{kisa_tl(w.ek_maliyet)} ek)" if w.ek_maliyet else ""
        hedef_durumu = izleme_svc.hedef_durumu(w)
        if hedef_durumu == "hedefte":
            durum = "🎯"
        elif hedef_durumu == "eski":
            durum = "🕰 fiyat eski"
        elif hedef_durumu == "uzak":
            durum = f"→ {kisa_tl(etkin - h)}"
        else:
            durum = ""
        durum = _fiyat_notu(w, durum, hedef_durumu)
        satirlar.append(
            f"• #{w.id} {_govde(_kirp(w.product.ad, 40))} — *{tl(f)}*{ek_eki} {durum}")
    return "\n".join(satirlar)


# Telegram mesaj metni sınırı (karakter; Telegram UTF-16 birimiyle sayar).
# Aşan mesaj 400 ile reddedilir — `/liste` hiç yanıt vermezdi.
TELEGRAM_MESAJ_SINIRI = 4096
# `/liste` parçalarının üst sınırı: Telegram sınırının altında güvenli pay
# (sayım farkları, ileride satıra eklenecek kısa ekler).
LISTE_PARCA_SINIRI = 3800


def _u16(metin: str) -> int:
    """Telegram'ın saydığı uzunluk: UTF-16 kod birimi (emoji 2 sayılır)."""
    return len(metin.encode("utf-16-le")) // 2


def _guvenli_kesim(satir: str, sinir: int) -> int:
    """Tek satırı bölmek gerekirse kesim noktası (savunma; liste satırı ad
    kırpıldığı için sınıra yaklaşmaz). Sınırı aşmayan en uzun önek; kesim
    bir kaçışı (`\\x`) ya da açık bir Markdown v1 varlığını (`*…*`,
    `_…_`, `` `…` ``, `[…](…)`) ortadan bölüyorsa varlığın başına çekilir."""
    kes = 0
    while kes < len(satir) and _u16(satir[:kes + 1]) <= sinir:
        kes += 1
    acik: tuple[str, int] | None = None     # (kapanış karakteri, açılış yeri)
    j = 0
    while j < kes:
        c = satir[j]
        if c == "\\" and acik is None:
            if j + 1 >= kes:                 # kaçış tam kesimde: bölme
                return j or kes
            j += 2
            continue
        if acik is None:
            if c in "*_`":
                acik = (c, j)
            elif c == "[":
                acik = (")", j)
        elif c == acik[0]:
            acik = None
        j += 1
    if acik is not None and acik[1] > 0:
        return acik[1]
    return kes


def metni_parcala(metin: str, sinir: int = LISTE_PARCA_SINIRI) -> list[str]:
    """Metni SATIR SINIRLARINDAN, her biri `sinir`i (UTF-16) aşmayan
    parçalara böler. Sığan metin tek parça ve AYNEN döner. Satır sınırı
    Markdown v1 varlığını bölmez (varlıklar satır içinde açılıp kapanır);
    sınırı tek başına aşan satır `_guvenli_kesim` ile bölünür."""
    if _u16(metin) <= sinir:
        return [metin]
    parcalar: list[str] = []
    birikim: list[str] = []
    uzunluk = 0
    for satir in metin.split("\n"):
        while _u16(satir) > sinir:
            kes = _guvenli_kesim(satir, sinir)
            if birikim:
                parcalar.append("\n".join(birikim))
                birikim, uzunluk = [], 0
            parcalar.append(satir[:kes])
            satir = satir[kes:]
        ek = _u16(satir) + (1 if birikim else 0)
        if birikim and uzunluk + ek > sinir:
            parcalar.append("\n".join(birikim))
            birikim, uzunluk, ek = [], 0, _u16(satir)
        birikim.append(satir)
        uzunluk += ek
    if birikim:
        parcalar.append("\n".join(birikim))
    # Parça sınırında kalan boş satırlar (başlıktan sonraki boşluk gibi)
    # tek başına mesaj olmasın; Telegram boş mesajı da reddeder.
    return [p for p in (p.strip("\n") for p in parcalar) if p.strip()]


def liste_parcalari(izlemeler: list,
                    sinir: int = LISTE_PARCA_SINIRI) -> list[str]:
    """`/liste` metni, Telegram sınırının altında parçalar hâlinde (bulgu 3).

    Kota yükseltilmiş kurulumda (ör. 45 ürün) tek metin 4096'yı aşıyor,
    Telegram 400 dönüyor ve `/liste` hiç yanıt vermiyordu. Bölme satır
    sınırlarından; başlık yalnızca ilk parçada (ilk satır); sığan listede
    tek parça ve `liste_metni` ile BAYT BAYT aynı. İşleyici parçaları sırayla
    gönderir."""
    return metni_parcala(liste_metni(izlemeler), sinir)


def _fiyat_notu(w, durum: str, hedef_durumu: str | None) -> str:
    """`/liste` satırının durum kısmına fiyatın yaşı ve fiyat durumu (T2).

    Metinler serviste (`urun.fiyat_yasi_metni`; izleme düzeyinde
    `izleme.fiyat_durumu_gosterim` — hedef "fiyat eski" diyorsa durum
    tekrarlanmaz kuralı orada, bulgu 6), burada yalnızca eklenir. Yalnızca
    sabit metin ve sayı: kaçış gerekmez."""
    parcalar = [durum, getattr(w.product, "fiyat_yasi_metni", None),
                izleme_svc.fiyat_durumu_gosterim(w, hedef_durumu)]
    return " · ".join(p for p in parcalar if p)


def durum_metni(ozet: dict) -> str:
    """`/durum` kartı. Girdi `ozet.hesap_ozeti`nin sözlüğü: burada sayım ya
    da toplam YAPILMAZ (T1) — CLI `durum` ve web paneli aynı sayıları aynı
    servisten gösterir. Duraklatılmış, alınmış, fiyatsız ve fiyatı eski
    izlemeler toplamın dışındadır; kaç tanesinin dışarıda kaldığı ayrı satırda.
    Metinde dış veri yok (yalnızca sayı ve sabit sözcük), kaçış gerekmez."""
    disarida = ozet_svc.disarida_parcalari(ozet)
    return (f"📊 *Durum*\n\n"
            f"İzlenen ürün: {ozet['izlenen']}\n"
            f"Hedefte: {ozet['hedefte']}\n"
            f"Henüz okunamayan: {ozet['fiyatsiz']}\n"
            f"Liste toplamı: {tl(ozet['liste_toplami'])} "
            f"({ozet['toplama_giren']} ürün)"
            + (f"\nToplam dışı: {ozet['disarida_kalan']} ({', '.join(disarida)})"
               if disarida else ""))


def _pazar_satiri(urun) -> str:
    """Toplayıcıdan gelen pazar derinliği — web ile AYNI bilgi.

    İki yüz aynı veriye bakmalı: kullanıcı Telegram'dan "dip bölgesi" mesajı
    alıp web'de "tek satıcı belirgin ucuz" uyarısını görüyorsa, bilgiyi eksik
    veren yüz güveni bozar.

    Kaynak seçimi ve tek satıcı kuralı `urun_svc.pazar_ozeti`'nde (F6).
    Güçlü uyarı (2. fiyat en ucuzun `PAZAR_AYKIRI_ORAN` katını aşıyor) ile
    %10 notu birlikte yazılmaz: güçlü olan varsa o. Güçlü uyarı yuvarlanmış
    yüzdeyle değil ham fiyatlarla sorulur (`karar.ikinci_orantisiz_mi`):
    %50,04 bir ondalığa yuvarlanınca 50,0 olur ve uyarı sınırda kaybolurdu.
    """
    from ..karar import ikinci_orantisiz_mi
    from ..servisler import urun as urun_svc

    k = urun_svc.pazar_kaynagi(urun)
    if k is None:
        return ""
    p = urun_svc.pazar_ozeti(urun)

    parca = f"🏪 {p['satici_sayisi']} satıcı"
    if p["ikinci_fiyat"]:
        parca += f"  ·  2.si {tl(p['ikinci_fiyat'])}"
        if ikinci_orantisiz_mi(k.son_fiyat, k.ikinci_fiyat):
            parca += "\n⚠️ Tek satıcı belirgin ucuz — mağazayı teyit et."
        elif (not_ := urun_svc.tek_satici_cumlesi(p)):
            parca += f"\nℹ️ {not_}"
    elif p["satici_sayisi"] == 1:
        parca += "  ·  kıyaslanacak ikinci fiyat yok"
    return parca


def urun_karti(izleme, baglam: Baglam | None, yorum_metni: str) -> str:
    """Tek ürünün kartı — uyarı mesajlarının altına da bu içerik gider."""
    u = izleme.product
    satirlar = [_kalin(_kirp(u.ad, 60)), f"💰 {tl(u.guncel_fiyat)}"]

    if u.guncel_satici:                         # kazınmış veri — kaçışlı
        satirlar[-1] += f"  ·  {_govde(u.guncel_satici)}"
    # F5 — elle girilen ek maliyet ve karşılaştırılan tutar. Yalnızca sayı +
    # sabit kelime: kaçış gerekmez.
    etkin = izleme_svc.etkin_fiyat(izleme)
    if izleme.ek_maliyet and u.guncel_fiyat is not None:
        satirlar.append(f"➕ {tl(izleme.ek_maliyet)} ek maliyet → {tl(etkin)}")
    # B1/T2 — fiyatın gerçek yaşı ve fiyat durumu. Kural ve metin serviste
    # (`urun.fiyat_yasi_metni`, `urun.fiyat_durumu_metni`); değeri kartı
    # besleyen yol `urun_svc.fiyat_yasini_isle` ile yazar (`izleme.
    # izlemeler()` bunu yapar). Yazılmamışsa satır yok. Fiyat durumu
    # izleme düzeyinde servisten (`izleme.fiyat_durumu_gosterim`, bulgu 6):
    # hedef satırı zaten "fiyat eski" diyorsa orada None. Metin yalnızca
    # sayı + sabit kelime: kaçış gerekmez.
    hedef_durumu = izleme_svc.hedef_durumu(izleme)
    if yas := getattr(u, "fiyat_yasi_metni", None):
        satirlar.append(f"🕰 {yas}")
    if neden := izleme_svc.fiyat_durumu_gosterim(izleme, hedef_durumu):
        satirlar.append(f"ℹ️ {neden}")
    # F7 — fiyatı veren kaynağın sağlığı; kural ve cümle serviste. İşaret
    # varsa yalnızca uyarı notu, yoksa okuma yöntemi. Cümle kazınmış başlık
    # ve host içerebilir: kaçışlı.
    from ..servisler import urun as urun_svc
    if not_ := urun_svc.urun_saglik_notu(u):
        satirlar.append(f"⚠️ {_govde(not_)}")
    elif m := urun_svc.urun_guven_metni(u):
        satirlar.append(f"🔎 Fiyat okuma: {m}")
    if izleme.hedef_fiyat:
        # F3 — karar serviste; eski fiyatla "HEDEFTE" denmez, nedeni yazılır.
        # Fiyatı bilinmeyen üründe yalnızca hedef yazılır.
        satir = f"🎯 Hedefin: {tl(izleme.hedef_fiyat)}"
        if hedef_durumu == "hedefte":
            satir += " — HEDEFTE ✅"
        elif hedef_durumu == "eski":
            satir += " — fiyat eski, hedefte sayılmadı"
        elif hedef_durumu == "uzak":
            satir += f" ({kisa_tl(etkin - izleme.hedef_fiyat)} kaldı)"
        satirlar.append(satir)
    if u.puan is not None:
        satirlar.append(f"⭐ {u.puan:.1f} ({u.yorum_sayisi or 0} yorum)")

    pazar = _pazar_satiri(u)
    if pazar:
        satirlar.append(pazar)

    satirlar.append("")
    satirlar.append(yorum_metni)
    if baglam and baglam.sahte_indirim:
        satirlar.append("⚠️ Bu indirim şişirilmiş fiyattan yapılmış görünüyor.")
    return "\n".join(satirlar)


def urun_klavyesi(izleme_id: int, aktif: bool,
                  kilitli: bool = False) -> list[list[dict]]:
    """Kart altındaki hızlı eylemler.

    Numara ezberi yok: her şey düğme. `callback_data` kısa tutulur —
    64 baytı aşan düğme Telegram'da sessizce çalışmaz.

    E1 — son satır kilit durumunu gösterir: kilitsizken "Aldım" (güncel
    fiyatla kilitler), kilitliyken "Vazgeç" (kilidi açar).
    """
    alim = ({"text": "↩️ Vazgeç", "callback_data": f"vz:{izleme_id}"} if kilitli
            else {"text": "🧾 Aldım", "callback_data": f"al:{izleme_id}"})
    return [
        [
            {"text": "🎯 Hedefi değiştir", "callback_data": f"hd:{izleme_id}"},
            {"text": "🔕 1 hafta sustur", "callback_data": f"ss:{izleme_id}:7"},
        ],
        # BACKLOG E5 — web'deki yüzde eşiği (E1-E3) burada da kurulabilsin,
        # bot geride kalmasın (MIMARI K13). Tek şablon değer (%15): kart
        # zaten sıkışık, "elle yaz" akışı (`he:`) hedef için var, burada
        # aynısını yüzde için tekrarlamak kapsam dışı — BACKLOG'un kendi
        # metni de tek bir "%15 düşünce" düğmesi istiyor, menü değil.
        [{"text": "📉 %15 düşünce haber ver", "callback_data": f"yz:{izleme_id}:15"}],
        [
            {"text": "▶️ Devam ettir" if not aktif else "⏸ Duraklat",
             "callback_data": f"dr:{izleme_id}"},
            {"text": "🗑 Takipten çıkar", "callback_data": f"sl:{izleme_id}"},
        ],
        [alim],
    ]


# Y1 — "Takipten çıkar" iki adımlı. İlk basış (`sl:`) silmez, kartın
# klavyesini bu soruyla değiştirir; silme yalnızca `so:` ile olur, `sv:`
# kartı ilk hâline döndürür. Geri çağrı yanıtı (≤ 200 karakter), düz metin.
SILME_ONAY_SORUSU = ("Takipten çıkarılsın mı? Onaylamak için "
                     "\"🗑 Evet, çıkar\", vazgeçmek için \"↩️ Vazgeç\".")


def silme_onay_klavyesi(izleme_id: int) -> list[list[dict]]:
    """Silme onayı. DURUM TUTULMUYOR: hangi izlemenin silineceği düğme
    verisinde (`so:<id>`); bot yeniden başlasa da onay düğmesi çalışır,
    sahiplik onay adımında yeniden denetlenir.

    Tek satır, kartın ilk satırında: ürün kartında "Takipten çıkar" üçüncü
    satırdaydı — hızlı ikinci dokunuş aynı yere düşüp onaya basmasın."""
    return [[
        {"text": "↩️ Vazgeç", "callback_data": f"sv:{izleme_id}"},
        {"text": "🗑 Evet, çıkar", "callback_data": f"so:{izleme_id}"},
    ]]


def uyari_klavyesi(izleme_id: int, magaza_url: str | None) -> list[list[dict]]:
    """Telegram uyarısının altındaki düğmeler (D3).

    Uyarıdan mağazaya tek dokunuşla gidilsin; hedefi değiştirmek ya da
    susturmak için ürünü ayrıca aramak gerekmesin. Hedef ve sustur düğmeleri
    ürün kartındakilerle AYNI geri çağrı kodlarını kullanır (`hd:`, `ss:`) —
    mevcut işleyiciler çalışır, yeni kod açılmaz.

    "Mağazaya git" bir BAĞLANTI düğmesidir (`url`): bota geri çağrı gitmez,
    64 bayt sınırı da yoktur. Adres yoksa düğme hiç çıkmaz.
    """
    satirlar: list[list[dict]] = []
    if magaza_url:
        satirlar.append([{"text": "🛒 Mağazaya git", "url": magaza_url}])
    satirlar.append([
        {"text": "🎯 Hedefi değiştir", "callback_data": f"hd:{izleme_id}"},
        {"text": "🔕 1 hafta sustur", "callback_data": f"ss:{izleme_id}:7"},
    ])
    return satirlar


# Yüzdelik kısayolların yüzdeleri (taban fiyatın kaç yüzde ALTI).
HEDEF_KISAYOL_YUZDELERI = (3, 5, 10)

# Hedef olabilecek en küçük tutar (kuruş).
EN_KUCUK_HEDEF = 0.01


def hedef_kisayollari(taban_fiyat: float | None) -> list[tuple[int, int]]:
    """[(yüzde, hedef)] — YALNIZCA anlamlı olanlar.

    Hedef tam liraya yuvarlanır. Küçük fiyatta yuvarlama hedefi fiyata eşitler
    (15 TL'nin %3 altı → 15) ya da sıfırlar (1 TL'nin %10 altı → 1; 0,4 TL → 0):
    eşit hedef "zaten hedefte" demek olur, 0 ise servis tarafından reddedilir.
    Bu yüzden hedef ≥ 0,01 ve taban fiyattan KÜÇÜK olmalı; olmayan kısayol
    üretilmez."""
    if not taban_fiyat:
        return []
    kisayollar = []
    for yuzde in HEDEF_KISAYOL_YUZDELERI:
        yeni = round(taban_fiyat * (1 - yuzde / 100))
        if EN_KUCUK_HEDEF <= yeni < taban_fiyat:
            kisayollar.append((yuzde, yeni))
    return kisayollar


def hedef_secim_klavyesi(izleme_id: int, taban_fiyat: float | None) -> list[list[dict]]:
    """Yüzdelik kısayollar — kullanıcı rakam yazmak zorunda kalmasın.

    F5 — `taban_fiyat` hedefle karşılaştırılan tutardır (etkin fiyat: ürün
    fiyatı + ek maliyet); kısayollar onun %3, %5 ve %10 altı. Anlamsız
    kısayollar (`hedef_kisayollari`) çıkmaz; hiçbiri kalmazsa yalnızca
    "Elle yaz" durur."""
    satirlar = [[{
        "text": f"%{yuzde} altı → {kisa_tl(yeni)}",
        "callback_data": f"hs:{izleme_id}:{yeni}",
    }] for yuzde, yeni in hedef_kisayollari(taban_fiyat)]
    satirlar.append([{"text": "✍️ Elle yaz", "callback_data": f"he:{izleme_id}"}])
    return satirlar


# Hedef menüsünün düğme kodları — menü satırları bunlardan tanınır.
_HEDEF_MENU_KODLARI = frozenset({"hs", "he"})


def hedef_menusunu_kapat(klavye: list[list[dict]]) -> list[list[dict]]:
    """Klavyeden hedef menüsü düğmelerini çıkarır; kalan, kartın İLK hâli.

    Y1 — menü kartın klavyesinin YERİNE değil ALTINA açılır
    (`hedef_menusunu_ac`): ilk klavye mesajın kendisinde kalır, geri yüklemek
    için ne bellekte durum ne veritabanında kayıt gerekir. Uyarı kartındaki
    "Mağazaya git" bağlantısı (adresi düğmede, başka yerde yok) böylece
    hedef seçildikten sonra da yerinde durur. Bağlantı düğmeleri (`url`)
    hiç dokunulmadan kalır; boşalan satır düşer."""
    kalan = []
    for satir in klavye:
        yeni = [d for d in satir
                if callback_coz(d.get("callback_data") or "")[0]
                not in _HEDEF_MENU_KODLARI]
        if yeni:
            kalan.append(yeni)
    return kalan


def hedef_menusunu_ac(klavye: list[list[dict]], izleme_id: int,
                      taban_fiyat: float | None) -> list[list[dict]]:
    """Kartın mevcut klavyesinin altına hedef menüsünü ekler. Menü zaten
    açıksa önce kapatılır: iki kez basmak menüyü çoğaltmaz."""
    return hedef_menusunu_kapat(klavye) + hedef_secim_klavyesi(izleme_id, taban_fiyat)


def _kalin(metin: str) -> str:
    """Dış kaynaklı metni ESKİ Markdown'da (v1) kalın yazar.

    `md_kacir` burada İŞE YARAMAZ: v1 varlık İÇİNDE kaçış işlemez — kalının
    içindeki `\\_` ekranda ters bölüyle görünür, `\\*` ise kalını erken
    kapatıp mesajı ayrıştırılamaz hâle getirir. Kalının içinde `_ \\` [`
    zaten düz metindir (köprü de üretmez); tek sorun kalını kapatan `*`.
    O yüzden metin `*`lardan bölünür, her parça ayrı kalın yazılır ve `*`
    kalının DIŞINDA kaçışlı olarak durur.
    """
    return "\\*".join(f"*{p}*" if p else "" for p in metin.split("*"))


# Bu kadar saatten ESKİ uyarı iletilirken yaşı metnin başında söylenir.
# Sessiz saat ertelemesi (TR 00-08) en fazla ~8 saat geciktirir; onu
# aşan gecikme (worker/bot kapalıydı) "şimdi oldu" gibi okunmamalı.
GECIKME_SOYLE_SAAT = 12


def _yas_oneki(yazilma: datetime | None, simdi: datetime) -> str:
    """'N saat önce: ' / 'N gün önce: ' ya da (12 saat ve altı) boş metin.
    Aşağı yuvarlanır. Yalnızca rakam ve harf içerir — Markdown kaçışı
    gerekmez, yine de tek kaçış yeri kuralına uymak için `_govde`den geçer."""
    if yazilma is None:
        return ""
    yas = simdi - yazilma
    if yas <= timedelta(hours=GECIKME_SOYLE_SAAT):
        return ""
    if yas < timedelta(hours=24):
        metin = f"{int(yas.total_seconds() // 3600)} saat önce:"
    else:
        metin = f"{yas.days} gün önce:"
    return _govde(metin) + " "


def uyari_mesaji(uyari, simdi: datetime | None = None) -> str:
    """Uyarı kaydını Telegram mesajına çevirir.

    Metnin kendisi zaten `analiz.yorum()` ile üretilmişti — burada yalnızca
    başlık ve gövde birleştirilir. Cümleyi burada yeniden kurmak, web ile
    Telegram'ın farklı şeyler söylemesi demek olurdu.

    Başlık ve gövde kazınmış ürün/satıcı adını ve kullanıcının set adını HAM
    taşır; mesaj `parse_mode="Markdown"` ile gider. Kaçış YALNIZCA burada:
    veritabanındaki metin web'de ham gösterildiği için ona dokunulmaz.

    DÜRÜST GECİKME: uyarı yazıldıktan `GECIKME_SOYLE_SAAT`ten fazla sonra
    iletiliyorsa metin yaşıyla başlar ("3 gün önce: *başlık*"). `simdi`
    naive UTC'dir (test için verilebilir), varsayılan `utc_simdi()`.
    """
    onek = _yas_oneki(getattr(uyari, "created_at", None),
                      simdi if simdi is not None else utc_simdi())
    return f"{onek}{_kalin(uyari.baslik)}\n{_govde(uyari.mesaj)}"


_TR_BUYUK_HARF = str.maketrans({"İ": "i", "I": "ı"})


def arama_anahtari(metin: str) -> str:
    """Serbest arama için normalleştirilmiş metin; sorgu VE aday AYNI
    fonksiyondan geçer.

    Python'un `casefold()`u "İ"yi "i̇" (i + birleşik nokta, 2 karakter) yapar;
    "İphone" hiçbir "iphone"a eşleşmezdi. Önce Türkçe kuralı: İ→i, I→ı, sonra
    küçültme. Ardından `ı`, `i`ye katlanır: kural TEK BAŞINA uygulansaydı
    büyük harfle yazılmış ürün adı ("LOGITECH MX" → "logıtech mx") ve
    İngilizce klavyeyle yazılan sorgu ("Iphone" → "ıphone") küçük harfli
    "logitech"/"iphone" ile eşleşmez, eskiden çalışan aramalar bozulurdu.
    Bedeli: arama ı/i ayrımına duyarsızdır ("sık" ile "sik" aynı sayılır);
    telefonda Türkçe harfsiz yazan kullanıcı için bu istenen davranıştır."""
    return (metin.translate(_TR_BUYUK_HARF).casefold()
            .replace("\u0307", "").replace("\u0131", "i"))


def callback_gecerli_mi(veri: str) -> bool:
    return 0 < len(veri.encode("utf-8")) <= CALLBACK_SINIRI


def callback_coz(veri: str) -> tuple[str, list[str]]:
    """'hs:12:45000' → ('hs', ['12', '45000'])"""
    parcalar = veri.split(":")
    return parcalar[0], parcalar[1:]


# ── Link ile ekleme ───────────────────────────────────────────────

# Mesajdaki ilk http(s) adresi. Telegram linkleri metnin içine gömüyor
# ("şuna bak https://... fiyatı düştü"), bu yüzden mesajın tamamını URL
# saymak yerine ayıklıyoruz.
LINK = re.compile(r"https?://\S+")

# Linkten SONRA yazılan sayı hedef fiyat sayılır: "<link> 45000".
# Türkçe yazımı da kabul eder ("45.000" ve "45000,50"), çünkü kullanıcı
# fiyatı sitedeki gibi yazar.
_HEDEF = re.compile(r"(?:^|\s)(\d{1,3}(?:\.\d{3})*(?:,\d+)?|\d+(?:[.,]\d+)?)\s*$")


def link_ve_hedef(metin: str) -> tuple[str, float | None]:
    """Bot mesajından (url, hedef_fiyat) ayıklar. Hedef yoksa None.

    Hedefin ZORUNLU OLMAMASI bilinçli: telefonda link yapıştırmak tek
    hareket olmalı. Hedef sonradan karttaki düğmelerden konabiliyor.
    """
    eslesme = LINK.search(metin)
    url = eslesme.group(0) if eslesme else metin.strip()

    kalan = metin[eslesme.end():] if eslesme else ""
    sayi = _HEDEF.search(kalan)
    if not sayi:
        return url, None

    ham = sayi.group(1)
    # "45.000,50" → "45000.50";  "45.000" → "45000";  "45000,5" → "45000.5"
    if "," in ham:
        ham = ham.replace(".", "").replace(",", ".")
    elif ham.count(".") >= 1 and len(ham.rsplit(".", 1)[1]) == 3:
        ham = ham.replace(".", "")     # binlik ayracı
    try:
        hedef = float(ham)
    except ValueError:
        return url, None
    # "9"*400 → inf: sonlu olmayan değer hedef olamaz.
    return url, (hedef if math.isfinite(hedef) and hedef > 0 else None)


def eklendi_metni(izleme, hedef: float | None, ilk_fiyat_metni: str) -> str:
    """Ekleme onayı. Fiyat HENÜZ YOK: ürünü ekleyen istek sayfayı çekmez,
    tarama worker'ı çeker (K56). Bunu açıkça söylemek, kullanıcının "fiyat
    neden görünmüyor" diye ürünü bozuk sanmasını engelliyor.

    Y2 — ilk fiyatın NE ZAMAN okunacağı (`ilk_fiyat_metni`) servisten gelir
    (`servisler.tarama.tarayici_durumu`): "birkaç dakika içinde" sözü yalnızca
    zamanlayıcı yakın zamanda nabız bıraktıysa verilir. Burada DB'ye dokunulmaz."""
    ad = _kirp(izleme.product.ad, 60) if izleme.product else "ürün"
    satirlar = [f"✅ Takibe alındı: {_kalin(ad)}"]
    if hedef:
        satirlar.append(f"🎯 Hedef: {tl(hedef)}")
    satirlar.append(f"{_govde(ilk_fiyat_metni)}; hedefe düşünce haber vereceğim.")
    return "\n".join(satirlar)


# ── Elle hedef girişi (ForceReply akışı) ──────────────────────────
#
# Durum SÜREÇ BELLEĞİNDE tutulmuyor: hangi ürün olduğu, kullanıcının
# yanıtladığı mesajın İÇİNDE duruyor. Bot yeniden başlasa bile akış bozulmaz.

_HEDEF_ISTEK_IZI = re.compile(r"#(\d+)\b")


def hedef_iste_metni(izleme_id: int) -> str:
    """ForceReply ile gösterilen soru. `#<id>` izi ŞART: yanıtı hangi ürüne
    yazacağımızı bu satırdan okuyoruz."""
    return (f"✍️ Hedef fiyatı yaz  (#{izleme_id})\n\n"
            "Sadece sayı: `45000`  ·  `45.000` de olur.")


def hedef_isteginden_id(metin: str) -> int | None:
    """ForceReply kaynağından izleme kimliğini çıkarır. Bulamazsa None."""
    if "Hedef fiyatı yaz" not in metin:
        return None
    eslesme = _HEDEF_ISTEK_IZI.search(metin)
    return int(eslesme.group(1)) if eslesme else None


def sayi_coz(metin: str) -> float | None:
    """"45.000,50" → 45000.5. Kullanıcı fiyatı SİTEDEKİ gibi yazar."""
    ham = metin.strip().replace(" ", "").replace("₺", "").replace("TL", "")
    if not ham:
        return None
    if "," in ham:
        ham = ham.replace(".", "").replace(",", ".")
    elif ham.count(".") == 1 and len(ham.rsplit(".", 1)[1]) == 3:
        ham = ham.replace(".", "")          # binlik ayracı
    try:
        deger = float(ham)
    except ValueError:
        return None
    # `float()` "inf", "1e400" ve "nan"ı da kabul eder — hedef olamazlar.
    return deger if math.isfinite(deger) and deger > 0 else None


def hedef_kondu_metni(izleme, hedef: float) -> str:
    """Hedef yazıldıktan sonraki onay.

    F3 — "hedefte" kararı serviste (`izleme.hedef_durumu`), kartla aynı
    sözcükler: fiyatı eski ürün hedefin altında olsa da "HEDEFTE" denmez.
    Fiyatın yaşı da kartta olduğu gibi yazılır (hedefin üstünde olsa da).
    İzleme fiyat yaşı işlenmiş gelmeli (`izleme.izlemeleri_isle`).
    F5 — "Şu an" tutarı etkin fiyattır (ek maliyet dahil, işaretli)."""
    u = izleme.product
    ad = _kirp(u.ad, 50) if u else "ürün"
    satirlar = [f"🎯 {_kalin(ad)}", f"Hedef: {tl(hedef)}"]
    durum = izleme_svc.hedef_durumu(izleme)
    etkin = izleme_svc.etkin_fiyat(izleme)
    dahil = " (ek maliyet dahil)" if izleme.ek_maliyet else ""
    if durum == "hedefte":
        satirlar.append("Şu an HEDEFTE ✅")
    elif durum == "eski":
        satirlar.append(f"Şu an {tl(etkin)}{dahil} — fiyat eski, hedefte sayılmadı")
    elif durum == "uzak":
        satirlar.append(f"Şu an {tl(etkin)}{dahil} — "
                        f"{kisa_tl(etkin - izleme.hedef_fiyat)} kaldı")
    # Kartla aynı satır (`urun_karti`, B1/T2): yazılmamışsa yok.
    if yas := (getattr(u, "fiyat_yasi_metni", None) if u else None):
        satirlar.append(f"🕰 {yas}")
    return "\n".join(satirlar)
