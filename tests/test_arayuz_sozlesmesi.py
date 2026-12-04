"""Arayüz–API sözleşme bekçisi (Yol Haritası 2, G6).

`arayuz/src/api/tipler.ts` elle yazılıyor (tip üretimine geçilmedi: ölçülen
kayma sıfırdı). Bu test kaymanın sıfır KALMASINI bekler: `tipler.ts`'teki her
`export interface`, AÇIK eşleme tablosundaki (`ESLEME`) OpenAPI şemasıyla
(`app.openapi()["components"]["schemas"]`) karşılaştırılır.

NE KARŞILAŞTIRILIR
  • Alan ADLARI — her arayüzde, her iki yönde:
      - yanıt arayüzleri (`YANIT`): küme eşitliği. Arayüzde olup şemada
        olmayan alan "fazla", şemada olup arayüzde olmayan "eksik" diye
        adıyla raporlanır.
      - istek arayüzleri (`ISTEK`): arayüz şemanın ALT kümesi olmalı (arayüz
        sunucunun tanımadığı bir alan gönderemez) ve şemanın zorunlu
        alanlarını içermeli. Arayüzün göndermediği isteğe bağlı alanlar
        `ISTEKTE_GONDERILMEYEN` listesinde gerekçesiyle durur; listede
        olmayan bir eksik yine düşürür.
  • null OLABİLİRLİK — yalnızca güvenle çıkarılabilen biçimde: TS tarafında
    alan tipinin en üst düzeyindeki `| null`; OpenAPI tarafında
    `anyOf`/`oneOf` içinde `{"type": "null"}`.
      - yanıtta eşitlik (sunucu null döndürebiliyorsa arayüz bunu bilmeli;
        arayüz null bekliyor ama sunucu asla döndürmüyorsa o da kayma),
      - istekte tek yön: arayüz null gönderebiliyorsa şema null kabul etmeli.
  • İsteğe BAĞLILIK (`?`) — yalnızca istekte: şemada zorunlu alan arayüzde
    `?` olamaz. Yanıtta karşılaştırılMAZ: Pydantic varsayılanı olan alanı
    OpenAPI'de "zorunlu değil" diye işaretler ama FastAPI yanıtta her alanı
    yazar; arayüzün yanıt tiplerinde `?` yok ve olmamalı.

NE KARŞILAŞTIRILMAZ (bilinen sınırlar)
  • Alan TİPLERİ (number/string, literal birleşimler, iç içe nesne tipi).
    Ör. `Kaynak.durum` birleşimi ya da `UyelikSonucu.atlandi` içindeki satır
    içi nesne (`list[dict]` — şemada alan bilgisi yok) bakılmaz.
  • `tipler.ts` dışındaki satır içi tipler (`istemci.ts` içindeki
    `{ erisim_tokeni: string }` gibi).
  • `export type` takma adları (yalnızca dize birleşimleri; ayrıştırıcı
    bunları tanır ve atlar, başka biçimde bir `type` görürse düşer).

Ayrıştırıcı bilinçli olarak dar: dosyanın bugünkü biçimine yeter (interface,
`extends X`, `extends Omit<X, 'a' | 'b'>`, `ad?: tip` satırları, yorumlar,
çok satırlı dize birleşimi takma adları). Tanımadığı bir yapı görürse SESSİZCE
ATLAMAZ, `AyristirmaHatasi` ile düşer — atlanan bir alan, kaymayı gizlerdi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from keepmoney.api.app import uygulama_olustur

TIPLER = Path(__file__).resolve().parents[1] / "arayuz" / "src" / "api" / "tipler.ts"

# ── Eşleme tablosu: TS arayüz adı → OpenAPI şema adı ──────────────────
YANIT: dict[str, str] = {
    "Kullanici": "KullaniciYaniti",
    "SistemYapilandirmasi": "SistemYapilandirmasi",
    "SistemOzeti": "SistemOzeti",
    "HesapOzeti": "HesapOzeti",
    "Kaynak": "KaynakYaniti",
    "KaynakOnerisi": "KaynakOnerisi",
    "FiyatNoktasi": "FiyatNoktasi",
    "Baglam": "BaglamYaniti",
    "UrunOzet": "UrunOzet",
    "KaynakSerisi": "KaynakSerisi",
    "UrunDetay": "UrunDetay",
    "Izleme": "IzlemeYaniti",
    "IzlemeDetay": "IzlemeDetay",
    "SetUyesi": "SetUyesi",
    "KmSet": "SetYaniti",
    "SetGecmisNoktasi": "SetGecmisNoktasi",
    "KarsilastirmaSatiri": "KarsilastirmaSatiri",
    "SetKarsilastirma": "KarsilastirmaYaniti",
    "UyelikSonucu": "UyelikSonucu",
    "Uyari": "UyariYaniti",
}
ISTEK: dict[str, str] = {
    "SetGuncelleGirdi": "SetGuncelleIstegi",
    "IzlemeEkleGirdi": "IzlemeEkleIstegi",
    "AldimGirdi": "AldimIstegi",
    "IzlemeGuncelleGirdi": "IzlemeGuncelleIstegi",
}
ESLEME = {**YANIT, **ISTEK}

# Yalnızca arayüzde yaşayan (OpenAPI karşılığı olmayan) arayüzler, gerekçeli.
# Bugün boş: `tipler.ts`'teki her arayüzün bir şeması var.
YALNIZCA_ARAYUZ: dict[str, str] = {}

# İstek arayüzünün bilerek göndermediği, şemada isteğe bağlı alanlar.
ISTEKTE_GONDERILMEYEN: dict[tuple[str, str], str] = {
    ("SetGuncelleGirdi", "sablon"):
        "Arayüz set şablonunu yalnızca oluştururken seçtiriyor (Setler.tsx, "
        "`SetIstegi`); sonradan şablon değiştirme ekranı yok.",
}

# OpenAPI'de olup `tipler.ts`'te arayüzü olmayan şemalar, gerekçeli. Yeni bir
# şema eklendiğinde ya eşlenir ya buraya gerekçesiyle yazılır.
YALNIZCA_API: dict[str, str] = {
    "KayitIstegi": "Gövde arayüzde satır içi kuruluyor (istemci.ts).",
    "GirisIstegi": "Gövde arayüzde satır içi kuruluyor (istemci.ts).",
    "TokenYaniti": "Arayüz yalnızca `erisim_tokeni`ni satır içi tiple okur; "
                   "oturum çerezle sürer.",
    "TokenIstegi": "E-posta doğrulama gövdesi satır içi (istemci.ts).",
    "ParolaSifirlamaIstegi": "Gövde satır içi (istemci.ts).",
    "ParolaSifirlamaUygulaIstegi": "Gövde satır içi (istemci.ts).",
    "HesapSilmeIstegi": "Gövde satır içi (istemci.ts).",
    "TelegramBaglamaYaniti": "Satır içi tiple okunuyor (istemci.ts).",
    "KaynakEkleIstegi": "Gövde satır içi (istemci.ts).",
    "SetIstegi": "Gövde satır içi (istemci.ts `setOlustur`).",
    "UyelikIstegi": "Gövde satır içi (istemci.ts).",
    "DomainSagligi": "Arayüz `/api/sistem/domainler` ucunu kullanmıyor.",
    "HTTPValidationError": "FastAPI'nin 422 gövdesi; arayüz `detail`i genel "
                           "hata yolundan okur.",
    "ValidationError": "FastAPI'nin 422 gövdesinin satırı.",
}


# ── Ayrıştırıcı ───────────────────────────────────────────────────────
class AyristirmaHatasi(AssertionError):
    pass


@dataclass(frozen=True)
class Alan:
    ad: str
    istege_bagli: bool
    null_olabilir: bool
    tip: str


def _yorumlari_sil(metin: str) -> str:
    """Yorumları siler; dize literallerinin İÇİNDEKİ `//` ve `/*` yorum
    sayılmaz (eskiden `x: 'a//b' | null` satırında `| null` siliniyordu).
    Blok yorumlar satır sayısını koruyarak boşaltılır (hata satırı doğru
    kalsın). Satır sonunda kapanmayan dize literali → `AyristirmaHatasi`."""
    out: list[str] = []
    i, n, satir = 0, len(metin), 1
    while i < n:
        k = metin[i]
        if metin.startswith("//", i):
            while i < n and metin[i] != "\n":
                i += 1
            continue
        if metin.startswith("/*", i):
            son = metin.find("*/", i + 2)
            if son == -1:
                raise AyristirmaHatasi(f"tipler.ts:{satir}: kapanmayan blok yorum")
            satir_sayisi = metin.count("\n", i, son)
            out.append("\n" * satir_sayisi)
            satir += satir_sayisi
            i = son + 2
            continue
        if k in "'\"`":
            son = i + 1
            while son < n and metin[son] not in (k, "\n"):
                son += 1
            if son >= n or metin[son] != k:
                raise AyristirmaHatasi(f"tipler.ts:{satir}: kapanmayan dize literali")
            out.append(metin[i:son + 1])
            i = son + 1
            continue
        if k == "\n":
            satir += 1
        out.append(k)
        i += 1
    return "".join(out)


def _ust_duzey_bol(tip: str, ayirici: str) -> list[str]:
    """`tip`i yalnızca parantez/köşeli/süslü/açılı ayraç DIŞINDAKİ
    `ayirici` karakterlerinden böler."""
    parcalar, derinlik, bas = [], 0, 0
    for i, k in enumerate(tip):
        if k in "<({[":
            derinlik += 1
        elif k in ">)}]":
            derinlik -= 1
        elif k == ayirici and derinlik == 0:
            parcalar.append(tip[bas:i])
            bas = i + 1
    parcalar.append(tip[bas:])
    return [p.strip() for p in parcalar]


_INTERFACE = re.compile(
    r"^export interface (\w+)(?: extends (Omit<(\w+),\s*((?:'\w+'\s*\|?\s*)+)>|\w+))? \{$")
_ALAN = re.compile(r"^(\w+)(\?)?:\s*(.+)$")
_DIZE_BIRLESIMI = re.compile(r"^(?:\|\s*)?'\w+'(?:\s*\|\s*'\w+')*$")
_DIZE_LITERALI = re.compile(r"""'[^']*'|"[^"]*"|`[^`]*`""")
_SADE_DIZE = re.compile(r"^'\w+'$")


def tipleri_ayristir(kaynak: str) -> dict[str, dict[str, Alan]]:
    """`tipler.ts` → {arayüz adı: {alan adı: Alan}} (miras çözülmüş)."""
    satirlar = _yorumlari_sil(kaynak).split("\n")
    arayuzler: dict[str, dict[str, Alan]] = {}
    i = 0

    def hata(no: int, neden: str) -> AyristirmaHatasi:
        return AyristirmaHatasi(
            f"tipler.ts:{no + 1}: ayrıştırılamadı ({neden}): {satirlar[no].strip()!r}. "
            "Ayrıştırıcıyı bu yapıyı tanıyacak biçimde genişlet; sessizce atlanmaz.")

    while i < len(satirlar):
        satir = satirlar[i].strip()
        if not satir:
            i += 1
            continue
        m_tip = re.match(r"^export type (\w+) =\s*(.*)$", satir)
        if m_tip:
            govde = m_tip.group(2)
            j = i
            # Çok satırlı birleşim: sonraki satırlar `|` ile başlar.
            while j + 1 < len(satirlar) and satirlar[j + 1].strip().startswith("|"):
                j += 1
                govde += " " + satirlar[j].strip()
            if not _DIZE_BIRLESIMI.match(govde.strip()):
                raise hata(i, "yalnızca dize birleşimi `type` takma adları tanınır")
            i = j + 1
            continue
        m = _INTERFACE.match(satir)
        if not m:
            raise hata(i, "beklenen `export interface` ya da `export type`")
        ad, ust, omit_ust, omit_alanlar = m.group(1), m.group(2), m.group(3), m.group(4)
        alanlar: dict[str, Alan] = {}
        if ust:
            kaynak_ad = omit_ust or ust
            if kaynak_ad not in arayuzler:
                raise hata(i, f"üst arayüz `{kaynak_ad}` daha önce tanımlanmamış")
            alanlar = dict(arayuzler[kaynak_ad])
            if omit_ust:
                for cikan in re.findall(r"'(\w+)'", omit_alanlar):
                    if cikan not in alanlar:
                        raise hata(i, f"Omit edilen `{cikan}` üstte yok")
                    del alanlar[cikan]
        i += 1
        kendi: set[str] = set()
        while True:
            if i >= len(satirlar):
                raise hata(i - 1, f"`{ad}` kapanmadan dosya bitti")
            satir = satirlar[i].strip()
            if satir == "}":
                i += 1
                break
            if not satir:
                i += 1
                continue
            ma = _ALAN.match(satir)
            if not ma:
                raise hata(i, "beklenen `ad: tip` ya da `ad?: tip`")
            alan_ad, soru, tip = ma.group(1), ma.group(2), ma.group(3).strip()
            # Üye ayırıcısı: TS hem `;` hem `,` kabul eder (eskiden yalnızca `;`
            # soyuluyordu; `number | null,` "null olamaz" okunuyordu).
            if tip.endswith((";", ",")):
                tip = tip[:-1].strip()
            if tip.count("{") != tip.count("}") or tip.count("<") != tip.count(">"):
                raise hata(i, "çok satırlı alan tipi tanınmaz")
            # Dize literali yalnızca `'kelime'` biçiminde: içinde `|`, `//`,
            # boşluk vb. olan literal, birleşim bölmesini yanıltabilir.
            for dize in _DIZE_LITERALI.findall(tip):
                if not _SADE_DIZE.match(dize):
                    raise hata(i, f"yalnızca 'kelime' biçiminde dize literali tanınır: {dize}")
            parcalar = _ust_duzey_bol(tip, "|")
            # `null` yalnızca üst düzeyde tek başına bir parça olarak okunur;
            # `(number | null)`, `Array<string | null>` gibi iç içe biçimler
            # güvenle yorumlanamaz → düş (sessizce "null olamaz" okunmasın).
            for parca in parcalar:
                if parca != "null" and re.search(r"\bnull\b", parca):
                    raise hata(i, f"`null` iç içe bir yapıda: {parca}")
            if alan_ad in kendi:
                raise hata(i, f"`{alan_ad}` iki kez tanımlanmış")
            kendi.add(alan_ad)
            alanlar[alan_ad] = Alan(alan_ad, bool(soru), "null" in parcalar, tip)
            i += 1
        if ad in arayuzler:
            raise hata(i - 1, f"`{ad}` iki kez tanımlanmış")
        arayuzler[ad] = alanlar
    return arayuzler


# ── OpenAPI tarafı ────────────────────────────────────────────────────
def _null_olabilir(ozellik: dict) -> bool:
    secenekler = ozellik.get("anyOf") or ozellik.get("oneOf") or []
    return ozellik.get("type") == "null" or any(
        s.get("type") == "null" for s in secenekler)


@pytest.fixture(scope="module")
def semalar() -> dict[str, dict]:
    return uygulama_olustur().openapi()["components"]["schemas"]


@pytest.fixture(scope="module")
def arayuzler() -> dict[str, dict[str, Alan]]:
    return tipleri_ayristir(TIPLER.read_text(encoding="utf-8"))


def farklar(ts_ad: str, ts: dict[str, Alan], sema_ad: str, sema: dict,
            *, istek: bool) -> list[str]:
    """Okunur fark satırları; boş liste = uyumlu."""
    ozellikler: dict[str, dict] = sema.get("properties", {})
    zorunlu = set(sema.get("required", []))
    yer = f"{ts_ad} (tipler.ts) ↔ {sema_ad} (OpenAPI)"
    out: list[str] = []
    for alan in sorted(set(ts) - set(ozellikler)):
        out.append(f"{yer}: `{alan}` arayüzde FAZLA (şemada yok)")
    for alan in sorted(set(ozellikler) - set(ts)):
        if istek and alan not in zorunlu and (ts_ad, alan) in ISTEKTE_GONDERILMEYEN:
            continue
        out.append(f"{yer}: `{alan}` arayüzde EKSİK (şemada var)")
    for alan in sorted(set(ts) & set(ozellikler)):
        t, o = ts[alan], ozellikler[alan]
        sn = _null_olabilir(o)
        if istek:
            if t.null_olabilir and not sn:
                out.append(f"{yer}: `{alan}` arayüzde null gönderilebilir, şema null kabul etmiyor")
            if alan in zorunlu and t.istege_bagli:
                out.append(f"{yer}: `{alan}` şemada zorunlu, arayüzde isteğe bağlı (`?`)")
        else:
            if t.null_olabilir != sn:
                out.append(
                    f"{yer}: `{alan}` null olabilirlik farklı — arayüz "
                    f"{'null olabilir' if t.null_olabilir else 'null olamaz'}, şema "
                    f"{'null olabilir' if sn else 'null olamaz'}")
            if t.istege_bagli:
                out.append(f"{yer}: `{alan}` yanıt arayüzünde `?` — FastAPI yanıtta her alanı yazar")
    return out


# ── Testler ───────────────────────────────────────────────────────────
def test_esleme_tablosu_tum_arayuzleri_kapsar(arayuzler):
    """`tipler.ts`'e eklenen her arayüz ya eşlenir ya gerekçeyle
    `YALNIZCA_ARAYUZ`e yazılır — eşlenmemiş arayüz sessizce bekçinin dışında
    kalmasın."""
    eslenmemis = set(arayuzler) - set(ESLEME) - set(YALNIZCA_ARAYUZ)
    assert not eslenmemis, f"Eşleme tablosunda olmayan arayüzler: {sorted(eslenmemis)}"
    olmayan = (set(ESLEME) | set(YALNIZCA_ARAYUZ)) - set(arayuzler)
    assert not olmayan, f"tipler.ts'te artık olmayan arayüzler tabloda: {sorted(olmayan)}"
    # Yol haritasının ölçümü: 23 arayüz (G6'da eklenen SistemOzeti şeması dahil);
    # T1 `HesapOzeti`ni (SistemOzeti.hesap) ekledi.
    assert len(ESLEME) == 24


def test_esleme_tablosu_tum_semalari_kapsar(semalar):
    """Yeni bir OpenAPI şeması (ör. yeni bir `response_model`) ya bir
    arayüze eşlenir ya da `YALNIZCA_API`ye gerekçesiyle yazılır."""
    eslenen = set(ESLEME.values())
    assert len(eslenen) == len(ESLEME), "İki arayüz aynı şemaya eşlenmiş"
    sinifsiz = set(semalar) - eslenen - set(YALNIZCA_API)
    assert not sinifsiz, f"Sınıflandırılmamış OpenAPI şemaları: {sorted(sinifsiz)}"
    eskimis = (eslenen | set(YALNIZCA_API)) - set(semalar)
    assert not eskimis, f"OpenAPI'de artık olmayan şemalar tabloda: {sorted(eskimis)}"


@pytest.mark.parametrize("ts_ad", sorted(ESLEME))
def test_arayuz_openapi_ile_uyumlu(ts_ad, arayuzler, semalar):
    sema_ad = ESLEME[ts_ad]
    fark = farklar(ts_ad, arayuzler[ts_ad], sema_ad, semalar[sema_ad],
                   istek=ts_ad in ISTEK)
    if fark:
        # `pytrace=False`: çıktıda yalnızca fark satırları (hangi arayüzde
        # hangi alan) görünsün, fikstür dökümü değil.
        pytest.fail("Arayüz–API sözleşme kayması:\n  " + "\n  ".join(fark), pytrace=False)


def test_istekte_gonderilmeyen_listesi_bayatlamaz(arayuzler, semalar):
    """Gerekçeli istisna, alan arayüze eklendiğinde ya da şemadan
    kalktığında listeden de çıkarılmalı."""
    for (ts_ad, alan) in ISTEKTE_GONDERILMEYEN:
        assert ts_ad in ISTEK
        assert alan in semalar[ISTEK[ts_ad]].get("properties", {}), (ts_ad, alan)
        assert alan not in arayuzler[ts_ad], (ts_ad, alan)


# ── Ayrıştırıcının kendi testleri ─────────────────────────────────────
def test_ayristirici_miras_omit_ve_null():
    kaynak = """
export type Renk = 'a' | 'b'
export type Uzun =
  | 'X'
  | 'Y'
/** belge */
export interface A {
  id: number
  // yorum
  ad: string | null
  liste: { id: number; sebep: string }[]
}
export interface B extends A {
  ek?: number | null
}
export interface C extends Omit<A, 'ad' | 'liste'> {
  ad: B
}
"""
    t = tipleri_ayristir(kaynak)
    assert set(t["B"]) == {"id", "ad", "liste", "ek"}
    assert t["B"]["ek"].istege_bagli and t["B"]["ek"].null_olabilir
    assert t["A"]["ad"].null_olabilir and not t["A"]["liste"].null_olabilir
    assert set(t["C"]) == {"id", "ad"} and not t["C"]["ad"].null_olabilir


@pytest.mark.parametrize("kaynak", [
    "export interface A extends B, C {\n}\n",          # çoklu miras
    "export interface A {\n  [k: string]: number\n}\n",  # dizin imzası
    "export interface A {\n  f(): void\n}\n",           # yöntem
    "export interface A {\n  x: {\n    y: number\n  }\n}\n",  # çok satırlı tip
    "export type T = { a: number }\n",                  # nesne takma adı
    "export interface A<T> {\n  x: T\n}\n",             # genel arayüz
    "export interface A {\n  x: number\n",              # kapanmamış
    "export interface A {\n  x: (number | null)\n}\n",  # parantezli birleşim
    "export interface A {\n  x: Array<number | null>\n}\n",  # iç içe null
    "export interface A {\n  x: 'a//b' | null\n}\n",    # dize içinde //
    "export interface A {\n  x: 'a|b' | null\n}\n",     # dize içinde |
    "export interface A {\n  x: 'acik | null\n}\n",     # kapanmayan dize
])
def test_ayristirici_tanimadigini_atlamaz_duser(kaynak):
    with pytest.raises(AyristirmaHatasi):
        tipleri_ayristir(kaynak)


def test_ayristirici_virgulle_biten_uyeyi_dogru_okur():
    """`;` gibi `,` de üye ayırıcısı: son parça `null,` kalıp null
    olabilirlik kaybolmasın."""
    t = tipleri_ayristir(
        "export interface A {\n  x: number | null,\n  y: string;\n  z: number,\n}\n")
    assert t["A"]["x"].null_olabilir and t["A"]["x"].tip == "number | null"
    assert not t["A"]["y"].null_olabilir and not t["A"]["z"].null_olabilir


def test_null_kaymasi_uc_yazimda_da_yakalanir():
    """Şema null olamaz derken arayüz null olabilir diyor: bu gerçek kayma
    hiçbir yazımda sessizce `[]` dönmemeli — ya doğru okunup raporlanır ya
    ayrıştırıcı düşer."""
    sema = {"properties": {"x": {"type": "integer"}}, "required": ["x"]}
    # 1) Virgülle biten üye: doğru okunur → fark raporlanır.
    t = tipleri_ayristir("export interface A {\n  x: number | null,\n}\n")
    assert any("`x` null olabilirlik farklı" in f
               for f in farklar("A", t["A"], "AY", sema, istek=False))
    # 2) Parantezli birleşim ve 3) dize içinde `//`: ayrıştırıcı düşer.
    for kaynak in ("export interface A {\n  x: (number | null)\n}\n",
                   "export interface A {\n  x: 'a//b' | null\n}\n"):
        with pytest.raises(AyristirmaHatasi):
            tipleri_ayristir(kaynak)


def test_fark_raporu_alan_adini_soyler():
    ts = {"id": Alan("id", False, False, "number"),
          "yeni": Alan("yeni", False, False, "string")}
    sema = {"properties": {"id": {"type": "integer"},
                           "kayip": {"anyOf": [{"type": "string"}, {"type": "null"}]}},
            "required": ["id"]}
    fark = farklar("X", ts, "XYaniti", sema, istek=False)
    assert any("`yeni` arayüzde FAZLA" in f for f in fark)
    assert any("`kayip` arayüzde EKSİK" in f for f in fark)
