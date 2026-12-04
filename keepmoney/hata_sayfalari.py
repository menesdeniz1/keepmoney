"""M8 — okunamayan sayfaların HTML'i: diske saklama ve ağsız inceleme.

Geliştirmede gerçek siteye istek atılmıyor (YOL_HARITASI §3). Ayıklayıcıyı,
site kurallarını ve F7 eşiklerini sınamak için gerçek sayfa örneği gerekiyor;
bu modül, sahibinin başlattığı taramada sayfası gelip okunamayan (ya da F7
işareti taşıyan) okumanın HTML'ini `<kök>/<host>/<sha1>.html` altına yazar
ve o klasörü AĞA ÇIKMADAN aynı ayıklama hattından (`ayikla.cikar`) geçirir.

Saklanan HTML kişisel veri ya da oturum izi taşıyabilir: kök `.gitignore`'da
(`hata_html/`). Depoya girecek örnekler S4'e göre küçültülüp arındırılarak
ayrıca konur; bu modül onları üretmez.

GÜVENLİK: host dış veriden gelir. Klasör adı beyaz listeyle kurulur, Windows
ayrılmış adları ve sondaki nokta engellenir, uzunluk kırpılır ve yazmadan
önce hedefin kökün İÇİNDE olduğu `resolve` ile ayrıca doğrulanır. Dosya adı
içeriğin sha1'idir; dış metin taşımaz.

SAKLAMA TARAMAYI DÜŞÜRMEZ: disk dolu, izin yok gibi her `OSError` loglanır
ve `None` döner.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import ayikla, siteler

log = logging.getLogger("keepmoney.hata_sayfalari")

KLASOR_ADI = "hata_html"

# ── Tavanlar ─────────────────────────────────────────────────────
# Yol haritası "üst sınır ve budama vardır" diyor, sayı vermiyor; bunlar
# başlangıç değerleri. Gerçek bir Amazon ürün sayfası ~1,5 MB geliyor
# (bkz. betikler/kaynak_dene.py), tek sayfa tavanı onun birkaç katı.
TEK_SAYFA_AZAMI_BAYT = 5 * 1024 * 1024          # bundan büyük sayfa yazılmaz
TOPLAM_AZAMI_BAYT = 200 * 1024 * 1024
TOPLAM_AZAMI_DOSYA = 500
HOST_BASINA_AZAMI_DOSYA = 50

# Klasör adı olarak host: en çok bu kadar karakter (Windows'ta MAX_PATH payı).
HOST_AZAMI_UZUNLUK = 64

# Bu modülün yazdığı dosyalar; budama YALNIZCA bunlara dokunur. Kökteki
# başka dosyalar (ör. `kaynak_dene --html-kaydet`in `<domain>-<hash>.html`
# dosyaları) sayılmaz ve silinmez.
_SHA1_ADI = re.compile(r"^[0-9a-f]{40}\.html$")
_IZINSIZ = re.compile(r"[^a-z0-9.-]")
_WINDOWS_AYRILMIS = frozenset(
    {"con", "prn", "aux", "nul",
     *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))})


def guvenli_host(host: str | None) -> str:
    """Dış veriden gelen host'u tek bir güvenli klasör adına çevirir.

    Beyaz liste (a-z, 0-9, `.`, `-`); geri kalan her şey (ayraçlar, `:`
    sürücü/port ayracı, NUL, Unicode) `_` olur. Ardışık noktalar teke iner,
    baştaki/sondaki nokta ve tire atılır (`..` ve Windows'un sessizce
    kırptığı sondaki nokta kalmaz). Windows ayrılmış adı (`con`, `nul.x`,
    `com1`…) `_` önekiyle ayrılır. Boş kalırsa `_bilinmeyen`."""
    ad = _IZINSIZ.sub("_", (host or "").strip().lower())
    ad = re.sub(r"\.{2,}", ".", ad)
    ad = ad[:HOST_AZAMI_UZUNLUK].strip(".-")
    if not ad:
        return "_bilinmeyen"
    if ad.split(".", 1)[0] in _WINDOWS_AYRILMIS:
        ad = "_" + ad
    return ad


VARSAYILAN_KOK = Path(__file__).resolve().parent.parent / KLASOR_ADI


def varsayilan_depo(ortam: str | None = None) -> SayfaDeposu | None:
    """CLI `tara`nın deposu: depo kökündeki `hata_html/` (`.gitignore`'da).

    `ortam == "test"` iken `None` (saklama kapalı): testler depoya dosya
    bırakmasın; saklamayı sınayan test kökü `SayfaDeposu(tmp_path)` ile verir.
    `ortam` verilmezse `ayarlar().ortam`."""
    if ortam is None:
        from .ayarlar import ayarlar
        ortam = ayarlar().ortam
    if ortam == "test":
        return None
    return SayfaDeposu(VARSAYILAN_KOK)


class SayfaDeposu:
    """`<kok>/<host>/<sha1>.html` deposu: yazma, tekilleştirme, budama."""

    def __init__(self, kok: Path | str, *,
                 tek_sayfa_azami_bayt: int = TEK_SAYFA_AZAMI_BAYT,
                 toplam_azami_bayt: int = TOPLAM_AZAMI_BAYT,
                 toplam_azami_dosya: int = TOPLAM_AZAMI_DOSYA,
                 host_basina_azami_dosya: int = HOST_BASINA_AZAMI_DOSYA):
        if min(tek_sayfa_azami_bayt, toplam_azami_bayt, toplam_azami_dosya,
               host_basina_azami_dosya) < 1:
            raise ValueError("saklama tavanları pozitif olmalı")
        if tek_sayfa_azami_bayt > toplam_azami_bayt:
            raise ValueError("tek sayfa tavanı toplam tavanı aşamaz")
        self.kok = Path(kok)
        self.tek_sayfa_azami_bayt = tek_sayfa_azami_bayt
        self.toplam_azami_bayt = toplam_azami_bayt
        self.toplam_azami_dosya = toplam_azami_dosya
        self.host_basina_azami_dosya = host_basina_azami_dosya

    # ── yazma ────────────────────────────────────────────────────

    def sakla(self, host: str | None, html: str | None) -> Path | None:
        """Sayfayı yazar; yazılan (ya da zaten var olan) dosyanın yolunu döner.

        `None`: gövde boş, tek sayfa tavanını aşıyor ya da disk hatası (loglanır,
        istisna FIRLATMAZ). Aynı içerik (aynı sha1) ikinci kez yazılmaz ve
        tarihi değişmez: budama sırası ilk görülüşe göredir."""
        if not html:
            return None
        veri = html.encode("utf-8", errors="replace")
        if len(veri) > self.tek_sayfa_azami_bayt:
            log.info("Hata sayfası saklanmadı (%d bayt > %d): %s",
                     len(veri), self.tek_sayfa_azami_bayt, host)
            return None
        try:
            return self._yaz(guvenli_host(host), veri)
        except OSError as e:
            log.warning("Hata sayfası saklanamadı (%s): %s", host, e)
            return None

    def _yaz(self, klasor_adi: str, veri: bytes) -> Path | None:
        kok = self.kok.resolve()
        klasor = (kok / klasor_adi).resolve()
        if klasor.parent != kok:
            # `guvenli_host` bunu imkânsız kılıyor; ikinci kilit.
            log.warning("Hata sayfası kök dışına yazılmak istendi, reddedildi: %r",
                        klasor_adi)
            return None
        hedef = klasor / f"{hashlib.sha1(veri).hexdigest()}.html"
        if hedef.exists():
            return hedef
        klasor.mkdir(parents=True, exist_ok=True)
        # Önce geçici dosya, sonra yerine taşı: disk dolarsa yarım sayfa
        # (ve onunla çakışan sha1 adı) kalmasın.
        gecici = klasor / f".{hedef.stem}.tmp"
        try:
            gecici.write_bytes(veri)
            os.replace(gecici, hedef)
        except OSError:
            gecici.unlink(missing_ok=True)
            raise
        self._buda(klasor, hedef)
        return hedef

    # ── budama ───────────────────────────────────────────────────

    @staticmethod
    def _yonetilen(dosya: Path, kok: Path) -> bool:
        """`kok` (çözümlenmiş) altındaki `<host>/<sha1>.html` dosyası mı ve
        GERÇEK yolu da orada mı? Host klasörü ya da dosya bir bağsa
        (junction/symlink) gerçek yol başka yerdedir: o dosya sayılmaz,
        silinmez; bağın kendisine de dokunulmaz."""
        if not _SHA1_ADI.match(dosya.name) or dosya.parent.parent != kok:
            return False
        try:
            return dosya.is_file() and dosya.resolve(strict=True) == dosya
        except OSError:
            return False

    def dosyalar(self) -> list[Path]:
        """Bu deponun yönettiği dosyalar (`<kök>/<host>/<sha1>.html`; bağ
        üzerinden görünenler hariç), en eskiden en yeniye."""
        kok = self.kok.resolve()
        if not kok.is_dir():
            return []
        bulunan = [d for d in kok.glob("*/*.html") if self._yonetilen(d, kok)]
        return sorted(bulunan, key=lambda d: (d.stat().st_mtime_ns, d.name))

    def _buda(self, klasor: Path, yeni: Path) -> None:
        """Önce host tavanı, sonra toplam adet ve boyut; en eski silinir.
        Az önce yazılan dosya aday değildir (kaba zaman damgalı dosya
        sisteminde eşit tarihli dosyalar ada göre sıralanır)."""
        kok = self.kok.resolve()
        host_dosyalari = sorted(
            (d for d in klasor.glob("*.html")
             if d != yeni and self._yonetilen(d, kok)),
            key=lambda d: (d.stat().st_mtime_ns, d.name))
        fazla = len(host_dosyalari) + 1 - self.host_basina_azami_dosya
        for d in host_dosyalari[:max(fazla, 0)]:
            self._sil(d)

        hepsi = [(d, d.stat().st_size) for d in self.dosyalar()]
        toplam = sum(b for _, b in hepsi)
        adet = len(hepsi)
        for d, boyut in hepsi:
            if adet <= self.toplam_azami_dosya and toplam <= self.toplam_azami_bayt:
                break
            if d == yeni:
                continue
            self._sil(d)
            adet -= 1
            toplam -= boyut

    @staticmethod
    def _sil(dosya: Path) -> None:
        """Yalnızca `_yonetilen` dosya gelir. Boşalan host klasörü, gerçek
        yolu kendisiyse (bağ değilse) kaldırılır."""
        try:
            dosya.unlink(missing_ok=True)
            klasor = dosya.parent
            if klasor.resolve() == klasor and not any(klasor.iterdir()):
                klasor.rmdir()
        except OSError as e:
            log.warning("Eski hata sayfası budanamadı (%s): %s", dosya, e)


# ── ağsız inceleme ───────────────────────────────────────────────

@dataclass
class IncelemeSonucu:
    dosya: str
    host: str
    kural_var: bool
    sonuc: str                 # fiyat | stok_yok | teklif-yok | engelli | olu | fiyat-yok
    fiyat: float | None
    guven: str
    baslik: str | None


def _dosyanin_hostu(dosya: Path) -> str:
    """`<host>/<sha1>.html` → klasör adı; `kaynak_dene --html-kaydet`in
    `<domain>-<hash>.html` adı → `<domain>` (`kaynak_dene.incele` ile aynı
    kural; tutmazsa site kuralı bulunamaz ve öyle raporlanır)."""
    if _SHA1_ADI.match(dosya.name):
        return dosya.parent.name
    return dosya.name.rsplit("-", 1)[0]


def klasoru_incele(klasor: Path | str) -> list[IncelemeSonucu]:
    """Klasördeki (alt klasörler dahil) bütün `.html` sayfalarını AĞA
    ÇIKMADAN `ayikla.cikar`dan geçirir. Site kuralı host'tan bulunur
    (`siteler.kural`); worker'ın kullandığı aynı çıkarım fonksiyonu."""
    # Çözümlenir: `--incele .` host klasörünün içinden verilirse
    # `Path(".").parent.name` boş kalıyor ve site kuralı sessizce uygulanmıyordu.
    klasor = Path(klasor).resolve()
    if not klasor.is_dir():
        raise FileNotFoundError(f"klasör yok: {klasor}")
    sonuclar = []
    for dosya in sorted(klasor.rglob("*.html")):
        if not dosya.is_file():
            continue
        host = _dosyanin_hostu(dosya)
        kural = siteler.kural(host)
        html = dosya.read_text(encoding="utf-8", errors="replace")
        c = ayikla.cikar(html, kural)
        if c.engelli:
            sonuc = "engelli"
        elif c.olu:
            sonuc = "olu"
        elif c.stok_yok:
            sonuc = "stok_yok"
        elif c.teklif_yok:
            sonuc = "teklif-yok"
        elif c.fiyat is None:
            sonuc = "fiyat-yok"
        else:
            sonuc = "fiyat"
        sonuclar.append(IncelemeSonucu(
            dosya=dosya.relative_to(klasor).as_posix(), host=host,
            # Tanımlı kural `domain` taşır; varsayılan zincir taşımaz.
            kural_var="domain" in kural, sonuc=sonuc, fiyat=c.fiyat, guven=c.guven,
            baslik=c.baslik))
    return sonuclar
