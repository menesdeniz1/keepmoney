"""TL fiyat ayrıştırma ve biçimleme — sistemin en kritik saf fonksiyonları.

Bir fiyatı yanlış okumak, yanlış alarm göndermekten daha kötüdür: bozuk değer
geçmişe yazılır ve aylarca "dip" hesabını zehirler. Bu yüzden parse tarafı
tolerant değil, MUHAFAZAKÂRDIR — emin olamadığı girdiye None döner.
"""
import re

# Üst sınır: 100 milyon TL üstü bir perakende fiyatı gerçek değildir; bu tür
# değerler neredeyse her zaman parse hatasıdır (birleşmiş iki sayı, telefon
# numarası, ürün kodu vb.).
MAKUL_UST_SINIR = 100_000_000


def parse_tl(s) -> float | None:
    """TL fiyat metnini sayıya çevirir. Kritik ayrım:

    '53.599 TL'    → nokta binlik ayracı  → 53599.0
    '53.599,50 TL' → virgül ondalık       → 53599.5
    '599.5 TL'     → nokta ondalık        → 599.5
    '2,399.00 TL'  → EN yerelli site      → 2399.0

    Kural: hem nokta hem virgül varsa SONDAKİ işaret ondalıktır; tek işaret
    varsa ve sonrasında tam 3 hane varsa binliktir. Nokta için ek şart:
    ancak GEÇERLİ binlik gruplamasıysa (ilk grup 1–3 hane, sonrakiler tam 3)
    binliktir — '1299.990' → 1299.99, '1.299' → 1299.

    Bu ayrım Türk e-ticaret siteleri için hayati: aynı sayfada '53.599' (elli
    üç bin) ile '599.5' (beş yüz doksan dokuz buçuk) yan yana geçebiliyor.
    """
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return _kurusa(float(s))

    temiz = _fiyat_adayi(str(s))
    if temiz is None:
        return None
    return _sayi_coz(temiz)


# Tire ailesi: ASCII tire-eksi, Unicode eksi (U+2212), rakam tiresi, en/em
# tire, küçük ve tam genişlik tire-eksi. Klavyeden, kopyala-yapıştırdan ya da
# telefonun otomatik düzeltmesinden hangisi gelirse gelsin "eksi" okunur.
_EKSI_ISARETLERI = "-−‒–—﹣－"
_EKSI_ONEKI = re.compile(rf"^[^\d]*[{_EKSI_ISARETLERI}]")


def eksi_tutar_mi(s: str) -> bool:
    """KULLANICININ yazdığı tutar eksi işaretli mi? İlk rakamdan önce bir
    eksi işareti varsa evet: '-500', ' −45.000,50', '₺-500', 'TL -500'.
    '45000-' ya da '1.299-1.499' hayır (işaret ilk rakamdan sonra).

    Bilerek `parse_tl`'in DIŞINDA: `parse_tl` mağaza sayfasından fiyat
    ayıklamanın da temelidir ve orada işareti yorumlamaz ('-500 TL' → 500,
    '1.299-1.499 TL' → 1499). Reddi oraya koymak ayıklama davranışını
    değiştirirdi. Kullanıcı girdisini okuyan yüz (CLI) tutarı `parse_tl`'e
    vermeden önce buna sorar."""
    return bool(_EKSI_ONEKI.match(str(s)))


# Sayı grubu. İlk seçenek boşlukla ayrılmış binlikler ('1 299,90', NBSP ve
# dar boşluk dahil) — eski "rakam dışı her şeyi sil" davranışının
# kapsadığı ve korunması gereken biçim. İkincisi sıradan grup, üçüncüsü
# tam kısmı olmayan '.99'.
# Kuruş kuyruğu (_KURUS): kuruşu ayrı etikette duran fiyat
# (`52.999<sup>,90</sup> TL`) get_text(" ") ile '52.999 ,90 TL' gelir.
# Ayraç + 1-2 hane, araya yalnız boşluk girerek, AYNI fiyatın parçasıdır —
# yoksa '90' ayrı aday sayılır ve fiyatın yalnız kuruşu dönebilir.
_KURUS = r"(?:\s*[.,]\s*\d{1,2}(?![\d.,]))"
_SAYI = re.compile(
    r"(?<![\d.,])(?:"
    rf"\d{{1,3}}(?:[   ]\d{{3}})+(?:[.,]\d+|{_KURUS})?(?![\d.,]*\d)"
    rf"|\d+(?:[.,]\d+)*{_KURUS}?"
    r"|[.,]\d+)"
)
_HARF = "A-Za-zÇĞİÖŞÜçğıöşü"
_BIRIM_SONRA = re.compile(rf"\s*(?:TL(?![{_HARF}])|₺)")
_BIRIM_ONCE = re.compile(rf"(?:(?<![{_HARF}])TL|₺)\s*$")
# '3 x 433,00 TL' / '108,25 TL x 12' — taksit/adet çarpımı: hangi sayı ürün
# fiyatı belli değil. Para birimi işareti çarpımın iki yanında da olabilir.
_CARPIM = re.compile(
    rf"\d\s*(?:(?:TL(?![{_HARF}])|₺)\s*)?[xX×*]\s*(?:₺\s*)?\d"
)


def _birim_once_mi(once: str) -> bool:
    """'₺1.299' / 'TL 1.299' — işaret sayıdan ÖNCE. Ama '1.299 TL 3 taksit'te
    TL zaten önündeki sayıya aittir; arkasındaki 3'e ikinci kez bağlanmaz."""
    m = _BIRIM_ONCE.search(once)
    return bool(m) and not re.search(r"\d\s*$", once[:m.start()])


def _fiyat_adayi(metin: str) -> str | None:
    """Metindeki TEK fiyat adayını (ham sayı grubu) döner; emin değilse None.

    Eskiden rakam dışı her şey silinip kalanlar birleştiriliyordu:
    '%15 indirim 1.299 TL' → 151299. Artık sayı grupları ayrı ayrı ele alınır:
      • yüzde işaretli grup ('%20', '20 %') fiyat değildir, atılır;
      • tek grup kalırsa o fiyattır;
      • birden çoksa, TL/₺ işaretine bitişik TEK grup varsa o seçilir;
      • aksi hâlde (ya da çarpım kalıbı varsa) None — tahmin yok.
    """
    if _CARPIM.search(metin):
        return None
    adaylar = []
    for m in _SAYI.finditer(metin):
        once, sonra = metin[:m.start()], metin[m.end():]
        if re.search(r"%\s*$", once) or re.match(r"\s*%", sonra):
            continue
        birimli = bool(_BIRIM_SONRA.match(sonra) or _birim_once_mi(once))
        adaylar.append((re.sub(r"\s", "", m.group()), birimli))
    if len(adaylar) == 1:
        return adaylar[0][0]
    birimliler = [a for a, b in adaylar if b]
    return birimliler[0] if len(birimliler) == 1 else None


_BINLIK = {
    ".": re.compile(r"[1-9]\d{0,2}(?:\.\d{3})+"),
    ",": re.compile(r"[1-9]\d{0,2}(?:,\d{3})+"),
}


def _binlik_gruplamasi_mi(temiz: str, ayrac: str = ".") -> bool:
    """Ayraç (`.` Türkçe, `,` İngilizce) GEÇERLİ binlik gruplaması mı?
    Virgül için de aynı kural: '1299,990' → 1299.99, '0,500' → 0.5,
    '1,299' → 1299.

    Nokta(lar) için ayrıntı: İlk grup 1–3 hane,
    sonraki her grup tam 3 hane; ilk grup '0' ile BAŞLAYAMAZ. '1.299',
    '12.999.000' → evet; '1299.990' (ilk grup 4 hane), '599.5', '0.999'
    (sıfırla başlıyor) → hayır: nokta ondalıktır. Eskiden yalnız
    "noktadan sonra 3 hane" bakılıyordu ve JSON-LD'deki '1299.990'
    1.299.990 TL okunuyordu."""
    return _BINLIK[ayrac].fullmatch(temiz) is not None


def _sayi_coz(temiz: str) -> float | None:
    """Tek sayı grubunu ('53.599,50', '2,399.00', '599.5') float'a çevirir."""
    if "," in temiz and "." in temiz:
        if temiz.rfind(",") > temiz.rfind("."):      # 53.599,50
            temiz = temiz.replace(".", "").replace(",", ".")
        else:                                        # 53,599.50
            temiz = temiz.replace(",", "")
    elif temiz.count(",") > 1:                       # 1,053,599
        if not _binlik_gruplamasi_mi(temiz, ","):    # 1,2,3: tahmin yok
            return None
        temiz = temiz.replace(",", "")
    elif "," in temiz:                               # 53599,50 | 53,599
        if _binlik_gruplamasi_mi(temiz, ","):        # 53,599 binlik
            temiz = temiz.replace(",", "")
        else:                                        # 1299,990 | 0,500 ondalık
            temiz = temiz.replace(",", ".")
    elif "." in temiz:                               # 53.599 binlik | 599.5 ondalık
        if _binlik_gruplamasi_mi(temiz):             # 1.053.599 | 53.599
            temiz = temiz.replace(".", "")
        elif temiz.count(".") > 1:                   # 1.2.3: ne binlik ne ondalık
            return None

    try:
        v = float(temiz)
    except ValueError:
        return None
    return _kurusa(v)


def _kurusa(v: float) -> float | None:
    """Okunan fiyatı KURUŞA yuvarlar ve makul aralıkta mı diye bakar.

    Bazı siteler kuruş altı hane veriyor (JSON-LD'de `149.985`: KDV hesabı,
    JS kayan nokta artığı). Para sütunları PostgreSQL'de NUMERIC(12,2):
    veritabanı bunu 149.99 saklar, ama aynı turda Python'daki değer 149.985
    kalır ve dünkü (yuvarlanmış) okumayla karşılaştırılır — fiyat hiç
    değişmediği halde "dip kırıldı" / "fiyat düştü" çıkardı. Sınırda bir kez
    yuvarlanır; iki veritabanında da aynı değer dolaşır.
    """
    v = round(v, 2)
    return v if 0 < v < MAKUL_UST_SINIR else None


def tl(v: float | None) -> str:
    """Tam biçim: 26.450,00 TL"""
    if v is None:
        return "—"
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " TL"


def kisa_tl(v: float | None) -> str:
    """Kompakt biçim (buton/rozet içi): 26.450₺ — ondalık yok, dar alanda
    fiyatın TAMAMI görünsün."""
    if v is None:
        return "—"
    return f"{v:,.0f}".replace(",", ".") + "₺"


def ek_maliyetle(fiyat: float | None, ek_maliyet: float | None) -> float | None:
    """Mağaza fiyatı + elle girilen ek maliyet (F5).

    Fiyat yoksa None; ek yoksa fiyatın KENDİSİ (yuvarlanmaz: ek girilmemiş
    izlemede hiçbir sayı değişmesin); ikisi de varsa kuruşa yuvarlı toplam
    (18999.9 + 0.2 = 19000.100000000002 — yuvarlamasız 19.000,10 hedefi
    "uzak" kalırdı)."""
    if fiyat is None:
        return None
    if ek_maliyet is None:
        return fiyat
    return round(fiyat + ek_maliyet, 2)


def ek_dahil_metni(fiyat: float | None, ek_maliyet: float | None) -> str:
    """Fiyat ve ek maliyet tek parça metin (F5).

    Ek yok → `tl(fiyat)` (bugünkü metin, bayt bayt); fiyat yok, ek var →
    "— (+500,00 TL ek maliyet)"; ikisi var →
    "18.499,00 TL + 500,00 TL ek maliyet = 18.999,00 TL". Yalnızca sayı ve
    sabit kelime: Markdown v1 kaçışı gerekmez."""
    if ek_maliyet is None:
        return tl(fiyat)
    if fiyat is None:
        return f"{tl(None)} (+{tl(ek_maliyet)} ek maliyet)"
    return (f"{tl(fiyat)} + {tl(ek_maliyet)} ek maliyet = "
            f"{tl(ek_maliyetle(fiyat, ek_maliyet))}")


def yuzde(v: float) -> str:
    """Değişim gösterimi: -4.23 → '↓%4,2' · 2.1 → '↑%2,1'"""
    ok = "↓" if v < 0 else "↑"
    return f"{ok}%{abs(v):.1f}".replace(".", ",")
