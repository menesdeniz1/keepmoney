#!/usr/bin/env python3
"""V3 — F7 (kural sağlığı) eşiklerini kayıtlı gerçek sayfalarla ölçer. AĞSIZ.

NEDEN VAR: "ürün değişmiş olabilir" (başlık) ve "okuma yöntemi zayıfladı"
(güven) işaretlerinin eşikleri (`karar.BASLIK_ORTAK_ESIK` = 0,5,
`BASLIK_DEGISIM_ESIGI` = `GUVEN_DUSUS_ESIGI` = 2 okuma) tahminle seçildi
(MIMARI K73). Bu betik `hata_html/` gibi bir klasördeki sayfaları worker'ın
kullandığı çıkarım hattından (`ayikla.cikar`) geçirir, başlık çiftleri kurar
ve kuralın bu çiftlerde ne dediğini eşik eşik sayar. Sonuçlar ve yorum:
`docs/F7_OLCUMU.md`.

KULLANIM
    python betikler/f7_olc.py <klasör> [--ayrinti]

Çift sınıfları:
    ayni    aynı ürün (ASIN ya da kanonik URL yolu aynı) — işaret YANMAMALI
              zaman  : aynı ürünün zaman sırasıyla ardışık iki kaydı
              kaynak : aynı ürünün farklı başlık kaynakları (site seçicisi,
                       og:title, h1, <title>; hepsi `_baslik_temizle`den
                       geçmiş). "Sayfa şablonu değişti, ayıklayıcı başka
                       kaynağa düştü" durumunun vekili.
              ham    : temizlenmemiş <title> (mağaza son ekiyle) ile çıkarım
                       başlığı. Worker bunu görmez; belirteçlemenin son eke
                       dayanıklılığını gösterir.
    farkli  farklı ürünlerin temsilci başlıkları — YANMALI
    hata    bot duvarı / hata / ölü sayfa başlığı ile ürün başlığı — YANMALI
            (worker bugün bunları zaten beslemiyor; bkz. `besler`)

Saf hesap kısmı (`olc`, `degisti_mi`, `ciftleri_kur`, `esik_tablosu`,
`baslik_seri_isaretleri`, `guven_seri_isaretleri`) üretim kuralının
(`karar.py`) kendisini kullanır; testi `tests/test_f7_olc.py`, sentetik
başlıklarla. Gerçek sayfa metni depoya girmez.
"""
from __future__ import annotations

import argparse
import contextlib
import itertools
import pathlib
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

# Betik repo kökünden bağımsız çalışsın (bkz. kaynak_dene.py).
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from keepmoney import karar  # saf alan katmanı: veritabanı ve ağ yok

ESIKLER = (0.3, 0.4, 0.5, 0.6, 0.7)
OKUMA_ESIKLERI = (1, 2, 3)


# ─────────────────────────────── saf hesap ───────────────────────────────

@dataclass(frozen=True)
class Olcum:
    """Bir başlık çiftinin `karar.baslik_degisti_mi` bileşenleri.
    `oran` None: taraflardan birinde `BASLIK_EN_AZ_BELIRTEC`ten az belirteç
    var, kural karar vermez."""
    oran: float | None
    rakam_catismasi: bool


def olc(a: str | None, b: str | None) -> Olcum:
    """`karar.baslik_degisti_mi`nin eşikten bağımsız kısmı (aynı belirteçler,
    aynı oran seçimi: ≥3 belirteçte örtüşme katsayısı, altında Jaccard)."""
    r, y = karar.baslik_belirtecleri(a), karar.baslik_belirtecleri(b)
    kucuk = min(len(r), len(y))
    if kucuk < karar.BASLIK_EN_AZ_BELIRTEC:
        return Olcum(None, False)
    ortak = len(r & y)
    oran = (ortak / kucuk if kucuk >= karar.BASLIK_ORTUSME_EN_AZ
            else ortak / len(r | y))
    rd = {t for t in r if t.isdigit()}
    yd = {t for t in y if t.isdigit()}
    return Olcum(oran, bool(rd - yd and yd - rd))


def degisti_mi(o: Olcum, esik: float) -> bool:
    """`esik` = `BASLIK_ORTAK_ESIK` iken `karar.baslik_degisti_mi` ile aynı."""
    if o.oran is None:
        return False
    return o.oran < esik or o.rakam_catismasi


@dataclass(frozen=True)
class Cift:
    sinif: str            # ayni | farkli | hata
    alt: str              # zaman | kaynak | ham | ayni-host | capraz-host
    host: str
    a: str
    b: str


@dataclass
class Sayfa:
    """Bir kayıtlı sayfanın ölçüme giren özeti (HTML taşımaz)."""
    dosya: str
    host: str
    zaman: float
    durum: str                     # fiyat | stok_yok | fiyat-yok | engelli | olu
    guven: str
    urun: str | None = None        # ASIN ya da kanonik yol; hata sayfasında None
    baslik: str | None = None      # `ayikla.cikar` başlığı (worker'ın gördüğü)
    kaynaklar: dict[str, str] = field(default_factory=dict)
    ham_baslik: str | None = None  # temizlenmemiş <title>

    @property
    def besler(self) -> bool:
        """Worker bu okumada `baslik_izle`yi çağırır mı? Yalnızca fiyat ya da
        stok sinyali olan sayfada (worker.py, M3)."""
        return self.durum in ("fiyat", "stok_yok")


def temsilci(sayfalar: list[Sayfa]) -> str | None:
    """Ürünün en sık görülen çıkarım başlığı."""
    sayac = Counter(s.baslik for s in sayfalar if s.baslik)
    return sayac.most_common(1)[0][0] if sayac else None


def ciftleri_kur(sayfalar: list[Sayfa]) -> list[Cift]:
    urunler: dict[str, list[Sayfa]] = defaultdict(list)
    for s in sayfalar:
        if s.urun:
            urunler[s.urun].append(s)
    ciftler: list[Cift] = []

    for grup in urunler.values():
        grup = sorted(grup, key=lambda s: (s.zaman, s.dosya))
        host = grup[0].host
        basliklar = [s.baslik for s in grup if s.baslik]
        ciftler += [Cift("ayni", "zaman", host, a, b)
                    for a, b in itertools.pairwise(basliklar)]
        cesitler = sorted({v for s in grup for v in
                           [s.baslik, *s.kaynaklar.values()] if v})
        ciftler += [Cift("ayni", "kaynak", host, a, b)
                    for a, b in itertools.combinations(cesitler, 2)]
        hamlar = sorted({(s.ham_baslik, s.baslik) for s in grup
                         if s.ham_baslik and s.baslik and s.ham_baslik != s.baslik})
        ciftler += [Cift("ayni", "ham", host, h, b) for h, b in hamlar]

    temsilciler = sorted((g[0].host, t) for g in urunler.values()
                         if (t := temsilci(g)))
    for (h1, t1), (h2, t2) in itertools.combinations(temsilciler, 2):
        ciftler.append(Cift("farkli", "ayni-host" if h1 == h2 else "capraz-host",
                            h1 if h1 == h2 else f"{h1}~{h2}", t1, t2))

    hatalar = sorted({(s.host, s.baslik or s.ham_baslik) for s in sayfalar
                      if not s.urun and (s.baslik or s.ham_baslik)})
    for (hh, ht), (uh, ut) in itertools.product(hatalar, temsilciler):
        ciftler.append(Cift("hata", "ayni-host" if hh == uh else "capraz-host",
                            hh, ht, ut))
    return ciftler


def esik_tablosu(ciftler: list[Cift], esikler=ESIKLER
                 ) -> dict[tuple[str, str], dict[float, int]]:
    """(sınıf, alt) → eşik → işaret yanan çift sayısı."""
    tablo: dict[tuple[str, str], dict[float, int]] = defaultdict(
        lambda: dict.fromkeys(esikler, 0))
    for c in ciftler:
        o = olc(c.a, c.b)
        satir = tablo[(c.sinif, c.alt)]
        for e in esikler:
            satir[e] += degisti_mi(o, e)
    return dict(tablo)


def baslik_seri_isaretleri(basliklar: list[str | None], okuma_esigi: int,
                           esik: float = karar.BASLIK_ORTAK_ESIK) -> int:
    """Zaman sıralı başlık dizisinde "ürün değişmiş olabilir" işaretli okuma
    sayısı. `karar.baslik_izle` ile aynı durum makinesi; yalnızca eşikler
    parametre."""
    referans, seri, isaretli = None, 0, 0
    for yeni in basliklar:
        if not yeni:
            pass
        elif not referans:
            referans, seri = yeni, 0
        elif degisti_mi(olc(referans, yeni), esik):
            seri += 1
        else:
            seri = 0
        isaretli += seri >= okuma_esigi
    return isaretli


def guven_seri_isaretleri(guvenler: list[str | None], okuma_esigi: int) -> int:
    """Zaman sıralı yöntem dizisinde "okuma yöntemi zayıfladı" işaretli okuma
    sayısı (`karar.guven_izle` + `guven_dustu_mu`, eşik parametre)."""
    referans, seri, onceki, isaretli = None, 0, None, 0
    for yeni in guvenler:
        referans, seri = karar.guven_izle(referans, onceki, yeni, seri)
        onceki = yeni      # worker `son_guven`i her ayrıştırılan okumada yazar
        sira = karar.GUVEN_SIRASI
        isaretli += (referans in sira and yeni in sira
                     and sira[yeni] < sira[referans] and seri >= okuma_esigi)
    return isaretli


# ───────────────────────────── sayfa okuma (G/Ç) ─────────────────────────

_ASIN = re.compile(r"/dp/([A-Z0-9]{10})")
_ASIN_GIRDI = re.compile(r'name="ASIN"[^>]*value="([A-Z0-9]{10})"')


def _urun_kimligi(corba, html: str) -> str | None:
    """ASIN; yoksa kanonik (ya da og:url) adresin host+yolu. Sorgu dizgisi
    ATILIR: kimlik için gereksiz, kişisel iz taşıyabilir."""
    adresler = []
    for secici, nitelik in (('link[rel="canonical"]', "href"),
                            ('meta[property="og:url"]', "content")):
        el = corba.select_one(secici)
        if el and el.get(nitelik):
            adresler.append(el[nitelik])
    for adres in adresler:
        if m := _ASIN.search(adres):
            return m.group(1)
    if m := _ASIN_GIRDI.search(html):
        return m.group(1)
    for adres in adresler:
        p = urlsplit(adres)
        if p.netloc and p.path.strip("/"):
            return (p.netloc.removeprefix("www.") + unquote(p.path)).rstrip("/")
    return None


def sayfa_oku(dosya: pathlib.Path, kok: pathlib.Path) -> Sayfa:
    # Üretim yardımcıları — ayrı bir "ölçüm yolu" yazılmaz.
    from keepmoney import ayikla, siteler
    from keepmoney.hata_sayfalari import _dosyanin_hostu

    host = _dosyanin_hostu(dosya)
    kural = siteler.kural(host)
    html = dosya.read_text(encoding="utf-8", errors="replace")
    c = ayikla.cikar(html, kural)
    durum = ("engelli" if c.engelli else "olu" if c.olu else
             "stok_yok" if c.stok_yok else "fiyat-yok" if c.fiyat is None
             else "fiyat")
    corba = ayikla._corba(html)
    ham = (" ".join(corba.title.get_text(" ", strip=True).split())
           if corba.title else None) or None

    kaynaklar: dict[str, str] = {}
    for ad, secici in (("secici", kural.get("baslik_secici")),
                       ("og", 'meta[property="og:title"]')):
        el = corba.select_one(secici.split(",")[0]) if secici else None
        metin = (el.get("content") if ad == "og" else
                 el.get_text(" ", strip=True)) if el else None
        if metin:
            kaynaklar[ad] = ayikla._baslik_temizle(metin)
    for h1 in corba.find_all("h1", limit=5):
        if not ayikla._gorunmez_mi(h1) and h1.get_text(strip=True):
            kaynaklar["h1"] = ayikla._baslik_temizle(h1.get_text(" ", strip=True))
            break
    if ham:
        kaynaklar["title"] = ayikla._baslik_temizle(ham)

    urun = None if durum in ("engelli", "olu") else _urun_kimligi(corba, html)
    return Sayfa(dosya=dosya.relative_to(kok).as_posix(), host=host,
                 zaman=dosya.stat().st_mtime, durum=durum, guven=c.guven,
                 urun=urun, baslik=c.baslik,
                 kaynaklar=kaynaklar if urun else {},
                 ham_baslik=ham)


def klasoru_oku(klasor: pathlib.Path) -> list[Sayfa]:
    kok = klasor.resolve()
    if not kok.is_dir():
        raise FileNotFoundError(f"klasör yok: {kok}")
    return [sayfa_oku(d, kok) for d in sorted(kok.rglob("*.html")) if d.is_file()]


# ──────────────────────────────── rapor ──────────────────────────────────

def _oran_metni(o: Olcum) -> str:
    if o.oran is None:
        return "  —  "
    return f"{o.oran:.2f}" + ("R" if o.rakam_catismasi else " ")


def rapor(sayfalar: list[Sayfa], ayrinti: bool = False) -> None:
    print(f"Sayfa: {len(sayfalar)}")
    print("\n1) Host başına durum, okuma yöntemi (güven) ve başlık beslemesi")
    print(f"  {'host':<22}{'sayfa':>6}{'ürün':>6}{'besler':>8}  durumlar / yöntemler")
    for host in sorted({s.host for s in sayfalar}):
        g = [s for s in sayfalar if s.host == host]
        durum = ", ".join(f"{k}={v}" for k, v in sorted(Counter(s.durum for s in g).items()))
        guven = ", ".join(f"{k}={v}" for k, v in sorted(Counter(s.guven for s in g).items()))
        urun = len({s.urun for s in g if s.urun})
        print(f"  {host:<22}{len(g):>6}{urun:>6}{sum(s.besler for s in g):>8}  "
              f"{durum}  |  {guven}")

    urunler: dict[str, list[Sayfa]] = defaultdict(list)
    for s in sayfalar:
        if s.urun:
            urunler[s.urun].append(s)
    print(f"\n2) Ürünler: {len(urunler)} farklı ürün "
          f"({sum(len(g) > 1 for g in urunler.values())} tanesi birden çok kayıtlı)")
    for g in sorted(urunler.values(), key=lambda g: (g[0].host, temsilci(g) or "")):
        farkli = len({s.baslik for s in g if s.baslik})
        print(f"  {g[0].host:<18} kayıt={len(g):<3} farklı başlık={farkli}  "
              f"{(temsilci(g) or '')[:60]}")

    ciftler = ciftleri_kur(sayfalar)
    tablo = esik_tablosu(ciftler)
    print("\n3) Başlık kuralı: işaret yanan çift / çift sayısı (rakam kuralı dahil)")
    print(f"  {'sınıf':<8}{'alt':<13}{'çift':>5}  "
          + "".join(f"{e:>8.2f}" for e in ESIKLER) + "   beklenen")
    sayilar = Counter((c.sinif, c.alt) for c in ciftler)
    for anahtar in sorted(tablo):
        beklenen = "yanmamalı" if anahtar[0] == "ayni" else "yanmalı"
        print(f"  {anahtar[0]:<8}{anahtar[1]:<13}{sayilar[anahtar]:>5}  "
              + "".join(f"{tablo[anahtar][e]:>8}" for e in ESIKLER) + f"   {beklenen}")

    print("\n4) Oran payı (R = rakam kuralı da yakıyor, — = karar yok)")
    for sinif in ("ayni", "farkli", "hata"):
        oranlar = [olc(c.a, c.b) for c in ciftler if c.sinif == sinif]
        sayisal = [o.oran for o in oranlar if o.oran is not None]
        if sayisal:
            print(f"  {sinif:<8} en düşük={min(sayisal):.2f}  en yüksek={max(sayisal):.2f}"
                  f"  karar yok={sum(o.oran is None for o in oranlar)}"
                  f"  rakam kuralı={sum(o.rakam_catismasi for o in oranlar)}")

    esik = karar.BASLIK_ORTAK_ESIK
    print(f"\n5) Bugünkü eşikte ({esik}) yanlış sonuçlar")
    yanlis = [c for c in ciftler
              if degisti_mi(olc(c.a, c.b), esik) == (c.sinif == "ayni")]
    for c in yanlis:
        tur = "YANLIŞ ALARM" if c.sinif == "ayni" else "KAÇIRMA"
        print(f"  {tur:<12} {c.sinif}/{c.alt} {c.host}  oran={_oran_metni(olc(c.a, c.b))}")
        print(f"      a: {c.a}\n      b: {c.b}")
    if not yanlis:
        print("  yok")

    print("\n6) Zaman serisi (yalnızca worker'ın beslediği okumalar, dosya zamanı"
          " sırasıyla): işaretli okuma sayısı")
    print(f"  {'okuma eşiği':<14}" + "".join(f"{e:>8.2f}" for e in ESIKLER)
          + "   | güven")
    for n in OKUMA_ESIKLERI:
        satir = []
        for e in ESIKLER:
            satir.append(sum(baslik_seri_isaretleri(
                [s.baslik for s in sorted(g, key=lambda s: s.zaman) if s.besler],
                n, e) for g in urunler.values()))
        guven = sum(guven_seri_isaretleri(
            [s.guven for s in sorted(g, key=lambda s: s.zaman)], n)
            for g in urunler.values())
        print(f"  {n:<14}" + "".join(f"{x:>8}" for x in satir) + f"   | {guven:>5}")
    print("  Ürün başına yöntem dizileri:")
    for g in sorted(urunler.values(), key=lambda g: (g[0].host, temsilci(g) or "")):
        dizi = [s.guven for s in sorted(g, key=lambda s: s.zaman)]
        print(f"    {g[0].host:<18} {(temsilci(g) or '')[:34]:<34} "
              + " ".join(dizi))

    if ayrinti:
        print("\n7) Bütün çiftler")
        for c in ciftler:
            print(f"  {c.sinif}/{c.alt:<12} {_oran_metni(olc(c.a, c.b))}  "
                  f"{c.a[:50]!r} ~ {c.b[:50]!r}")


def main(argv: list[str] | None = None) -> int:
    with contextlib.suppress(AttributeError, ValueError):
        sys.stdout.reconfigure(encoding="utf-8")       # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("klasor", type=pathlib.Path)
    ap.add_argument("--ayrinti", action="store_true", help="bütün çiftleri yaz")
    args = ap.parse_args(argv)
    rapor(klasoru_oku(args.klasor), ayrinti=args.ayrinti)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
