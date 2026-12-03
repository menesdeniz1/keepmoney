"""Servis katmanının paylaşılan yardımcıları.

Burada yalnızca BİRDEN ÇOK servisin aynı kuralı uygulaması gereken şeyler
bulunur. Tek bir servise ait mantık kendi dosyasında kalır.
"""
from __future__ import annotations

import math
from typing import Any

from ..fiyat import tl
from ..models import PARA_UST_SINIR

# Para sütunları kuruşa yuvarlanır (bkz. `models._kurusa_yuvarla`): bunun
# altındaki pozitif bir tutar sessizce 0,0 olarak saklanırdı.
EN_KUCUK_TUTAR = 0.01


def para_sorunu(deger: Any, *, sifir_olabilir: bool = False) -> str | None:
    """Para girdisinin neden geçersiz olduğu (Türkçe, "Geçersiz X: " ardına
    eklenir); geçerliyse None. `None` değeri çağıranın işi (anlamı alana göre
    değişir: "temizle" ya da "yok").

    TEK KURAL, her para girdisi için (hedef, acil, ek maliyet, ödenen fiyat,
    set bütçesi): sayı (bool değil), sonlu, negatif değil — `sifir_olabilir`
    yoksa pozitif —, `EN_KUCUK_TUTAR`dan küçük pozitif değer YOK (kuruş
    altı) ve `PARA_UST_SINIR` aşılmaz. Şema (`semalar`) yalnızca HTTP yolunu
    korur; bot ve CLI servisi doğrudan çağırır.
    """
    if isinstance(deger, bool) or not isinstance(deger, (int, float)):
        return "pozitif, sonlu bir sayı olmalı"
    try:
        sayi = float(deger)
    except OverflowError:                 # float'a sığmayan dev tam sayı
        return "pozitif, sonlu bir sayı olmalı"
    if not math.isfinite(sayi) or sayi < 0 or (sayi == 0 and not sifir_olabilir):
        return "pozitif, sonlu bir sayı olmalı"
    if 0 < sayi < EN_KUCUK_TUTAR:
        return f"en az {tl(EN_KUCUK_TUTAR)} olmalı (kuruş altı tutar olmaz)"
    # Üst sınır: sütun PostgreSQL'de NUMERIC(12,2) (models.Para); sığmayan
    # değer veritabanında taşma hatası (500) verirdi. Şemadaki
    # `le=PARA_UST_SINIR` ile aynı sınır.
    if sayi > PARA_UST_SINIR:
        return f"en fazla {tl(PARA_UST_SINIR)} olabilir"
    return None


def bilinmeyen_alanlari_denetle(alanlar: dict, izinli: frozenset,
                                hata: type[Exception]) -> None:
    """Beyaz listede olmayan anahtar varsa `hata` yükseltir (hiçbir şey
    yazmadan). `alanlari_uygula` bunu kullanır; çağıranlar değişiklikten ÖNCE
    de çağırabilir ki yarım uygulama olmasın."""
    bilinmeyen = set(alanlar) - izinli
    if bilinmeyen:
        raise hata(f"Bu alanlar güncellenemez: {', '.join(sorted(bilinmeyen))}")


def alanlari_uygula(nesne: Any, alanlar: dict, izinli: frozenset,
                    temizlenebilir: frozenset, hata: type[Exception]) -> None:
    """Kısmi güncellemeyi (PATCH) güvenli biçimde uygular.

    İKİ KURAL, tek yerde:

    1. BEYAZ LİSTE. Yalnızca `izinli` alanlar yazılır. Eskiden her iki servis
       de `hasattr(nesne, ad)` ile karar veriyordu — yani modelin HER sütunu
       yazılabilirdi. Şema bilinmeyen anahtarı düşürdüğü için sömürülebilir
       değildi, ama korumayı tesadüfe bırakmak toplu atama (mass assignment)
       açığının klasik reçetesidir: şemaya `user_id` eklendiği gün kullanıcı
       kaydı başkasına taşıyabilir.

    2. AÇIK `null` = TEMİZLE. Rotalar `exclude_unset=True` ile çağırıyor,
       yani bir anahtarın VARLIĞI kullanıcının o alana bilerek dokunduğu
       anlamına gelir. `None`u "dokunulmadı" saymak, bir kez konan hedef
       fiyatın/bütçenin API'den bir daha SİLİNEMEMESİ demekti.

    Kural iki serviste kopyalanmıştı ve biri düzeltilip diğeri geride
    kalmıştı; ortak yardımcı tam da bunu engellemek için var.
    """
    bilinmeyen_alanlari_denetle(alanlar, izinli, hata)

    for ad, deger in alanlar.items():
        if deger is None and ad not in temizlenebilir:
            continue          # boolean/zorunlu alanda null anlamsız
        setattr(nesne, ad, deger)
