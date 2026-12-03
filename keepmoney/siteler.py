"""Site kuralları — her mağaza için nasıl okunacağı.

Kurallar koda değil YAML'a yazılır (`siteler/*.yaml`). Sebep: bir site HTML'ini
değiştirdiğinde düzeltme kod değişikliği değil, config değişikliği olmalı —
deploy gerektirmeden, ürünü bilmeyen biri tarafından da yapılabilmeli.

Bir site burada TANIMLI OLMAK ZORUNDA DEĞİL: tanımsız domain varsayılan
kurallarla (json-ld → genel seçiciler → meta → regex) okunur. Config yalnızca
varsayılanın yetmediği yerde gerekir.
"""
from __future__ import annotations

import functools
from pathlib import Path
from urllib.parse import urlparse

import yaml

from .gunluk import log

logger = log("keepmoney.siteler")

SITELER_DIZINI = Path(__file__).resolve().parent / "siteler"

VARSAYILAN: dict = {
    "render": False,          # JS gerekiyor mu (Playwright)
    "bekleme_sn": 2,
    "toplayici": False,
}


def host_cikar(url: str) -> str:
    """URL'den normalize host: 'https://www.Amazon.com.tr/dp/X' → 'amazon.com.tr'

    `netloc` değil `hostname`: netloc port ve kullanıcı bilgisini de taşır
    ('amazon.com.tr:443') ve site kuralı bulunamıyordu.
    """
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return "bilinmiyor"
    host = host.removeprefix("www.")
    return host or "bilinmiyor"


@functools.lru_cache(maxsize=1)
def _tum_kurallar() -> dict[str, dict]:
    """siteler/*.yaml → {domain: kural}. Süreç ömrü boyunca bir kez okunur."""
    out: dict[str, dict] = {}
    if not SITELER_DIZINI.is_dir():
        return out
    for yol in sorted(SITELER_DIZINI.glob("*.yaml")):
        if yol.name.startswith("_"):
            continue                      # _SABLON.yaml gibi örnekler atlanır
        try:
            kural = yaml.safe_load(yol.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as e:
            # Bozuk YAML süreci düşürmemeli — bir dosyadaki girinti hatası
            # tüm taramayı durdurmaz. Ama SESSİZ de kalmamalı: dosya atlanınca
            # site "tanımsız" olur, varsayılan zincire düşer ve öğrenilmiş
            # seçici kaybolur. Dışarıdan görünüşü "site okumuyor" — kimse
            # kural dosyasına bakmaz.
            logger.error("site_kurali_bozuk", dosya=yol.name, hata=str(e))
            continue
        if not isinstance(kural, dict):
            # Liste, dize ya da sayı olan geçerli bir YAML (ör. yanlışlıkla
            # `- a`): `.get` çağrısı tüm yükleyiciyi çökertir ve BÜTÜN site
            # kuralları kaybolurdu. O dosya atlanır, diğerleri yüklenir.
            logger.warning("site_kurali_sozluk_degil", dosya=yol.name,
                           tur=type(kural).__name__)
            continue
        domain = str(kural.get("domain") or "").lower().replace("www.", "")
        if not domain:
            logger.error("site_kurali_domainsiz", dosya=yol.name)
            continue
        out[domain] = kural
    return out


def kural(url_veya_host: str) -> dict:
    """Bir URL ya da host için site kuralı. Tanımsızsa varsayılan döner.

    Alt alan adları üst kurala düşer: 'magaza.trendyol.com' → 'trendyol.com'.
    """
    host = url_veya_host if "://" not in url_veya_host else host_cikar(url_veya_host)
    host = host.lower().removeprefix("www.")
    kurallar = _tum_kurallar()

    if host in kurallar:
        return {**VARSAYILAN, **kurallar[host]}

    for domain, k in kurallar.items():
        if host.endswith("." + domain):
            return {**VARSAYILAN, **k}

    return dict(VARSAYILAN)


def cekim_adresi(url: str, site_kurali: dict | None = None) -> str:
    """Saklanan (kanonik) URL'den, isteğin GERÇEKTEN atılacağı adres.

    Kanonik URL `www.` taşımaz (bkz. `servisler/izleme.url_normalize`): iki
    kullanıcı aynı ürünü www'lu ve www'suz eklese de tek kaynağa düşsün diye.
    Çoğu site çıplak alan adını www'ya yönlendirir ve bu fark görünmez. Ama
    bazıları yönlendirmez: vatanbilgisayar.com çıplak adreste yalnızca ana
    sayfayı yönlendiriyor, ürün sayfaları ve robots.txt zaman aşımına düşüyor
    (ÖLÇÜLDÜ: Cloudflare 522). Site kuralında `www: true` varsa istek www'lu
    adrese atılır; saklanan URL DEĞİŞMEZ.
    """
    if site_kurali is None:
        site_kurali = kural(url)
    if not site_kurali.get("www"):
        return url
    p = urlparse(url)
    if not p.hostname or p.hostname.lower().startswith("www."):
        return url
    return p._replace(netloc="www." + p.netloc).geturl()


def toplayici_mi(url: str) -> bool:
    """Karşılaştırma sitesi mi? Bunlar tek sayfada N satıcının en ucuzunu
    verdiği için tarama bütçesinde önceliklidir."""
    return bool(kural(url).get("toplayici"))


def tanimli_siteler() -> list[str]:
    return sorted(_tum_kurallar())
