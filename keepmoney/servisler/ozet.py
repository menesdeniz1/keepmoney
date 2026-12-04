"""Özetler (T1): "kaç izleme, kaçı hedefte, toplam ne?" — TEK hesap.

CLI `durum`, bot `/durum` ve web paneli (`/api/sistem/ozet` → `hesap`) bu
sayıları yalnızca GÖSTERİR; yüzlerde yerel sayım ya da toplam yoktur. Eskiden
bot toplamı kendisi topluyor, duraklatılmış, alınmış ve fiyatı eski
izlemeleri de katıyordu (Yol Haritası 2, §2 bulgusu).

Yeni kural YAZILMAZ, var olanlar birleştirilir:

- "Hedefte": `izleme.hedefte_mi` (F3; fiyatı eski ürün hedefte sayılmaz).
- "Fiyatı eski" (bayat fiyat): `urun.fiyati_eski_mi` — fiyatlı son okuma
  `urun.FIYAT_ESKI_GUN` günden eski. Set toplamı (`setler.uye_fiyati`) ve
  `tazelik_ozeti.fiyati_eski_urun` aynı tanımı kullanır.
- "Duraklatılmış": `Watch.aktif` doğru değil — fırsatlar
  (`izleme.firsatlar`), worker'ın tarama seçimi ve `bayat_urun_sayisi` ile
  aynı süzgeç.
- "Alınmış": `Watch.kilitli` ("aldım", E1; `izleme.aldim`).
- Toplam kuruşla (`setler.kurusla_topla`, K78).

Kurulum geneli sayımlar (`kurulum_sayilari`, `urun_sayisi`) da burada:
eskiden CLI `durum` ve `/api/sistem/ozet` bu sorguları yüzde kuruyordu
(G7 izin listesi).
"""
from __future__ import annotations

import logging

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import Product, Source, User, Watch
from . import izleme as izleme_svc
from . import tarama as tarama_svc
from . import urun as urun_svc
from .setler import kurusla_topla

log = logging.getLogger(__name__)

# Toplam dışı nedenler, ÖNCELİK SIRASIYLA: bir izleme birden çok nedene
# uyuyorsa (duraklatılmış VE fiyatı eski) ilk uyan sayılır; böylece
# `disarida_*` alanlarının toplamı `disarida_kalan`a eşittir.
TOPLAM_DISI_NEDENLER = ("duraklatilmis", "alinmis", "fiyatsiz", "fiyati_eski")

_NEDEN_METNI = {
    "duraklatilmis": "duraklatılmış",
    "alinmis": "alınmış",
    "fiyatsiz": "fiyatsız",
    "fiyati_eski": "fiyatı eski",
}


def toplam_disi_nedeni(w: Watch) -> str | None:
    """İzleme liste toplamına girmiyorsa nedeni (`TOPLAM_DISI_NEDENLER`),
    giriyorsa None.

    Ürüne fiyat yaşı yazılmış olmalı (`urun.fiyat_yasini_isle`; `izleme.
    izlemeler()` yazar); yazılmamışsa `urun.FiyatYasiBilinmiyor` yükselir.
    """
    if not w.aktif:
        return "duraklatilmis"
    if w.kilitli:
        return "alinmis"
    if w.product is None or w.product.guncel_fiyat is None:
        return "fiyatsiz"
    if urun_svc.fiyati_eski_mi(w.product):
        return "fiyati_eski"
    return None


def izlemelerden_ozet(izlemeler: list[Watch]) -> dict:
    """`hesap_ozeti`nin hesap kısmı; izlemeler fiyat yaşı işlenmiş gelmeli.

    Alanlar:
      • `izlenen`: izleme sayısı (duraklatılmış ve alınmış dahil).
      • `aktif` / `duraklatilmis`: `Watch.aktif`e göre; toplamları `izlenen`.
      • `alinmis`: kilitli ("aldım") izleme sayısı.
      • `hedefte`: `izleme.hedefte_mi` doğru olanlar (bütün izlemeler
        üzerinden; kural değişmedi).
      • `fiyatsiz`: ürünün güncel fiyatı yok (bütün izlemeler üzerinden).
      • `fiyati_eski`: fiyatı var ama eski (bütün izlemeler üzerinden;
        `tazelik_ozeti.fiyati_eski_urun` ile aynı sayı).
      • `liste_toplami`: toplama giren izlemelerin ürün fiyatlarının
        (`guncel_fiyat`, ek maliyetsiz) kuruşla toplamı.
      • `toplama_giren`: toplama giren izleme sayısı.
      • `disarida_kalan`: toplama girmeyen izleme sayısı
        (`izlenen - toplama_giren`).
      • `disarida_<neden>`: `disarida_kalan`ın nedenlere dökümü (öncelik:
        `TOPLAM_DISI_NEDENLER`); toplamları `disarida_kalan`.
    """
    disarida = dict.fromkeys(TOPLAM_DISI_NEDENLER, 0)
    fiyatlar: list[float] = []
    for w in izlemeler:
        neden = toplam_disi_nedeni(w)
        if neden is None:
            fiyatlar.append(w.product.guncel_fiyat)
        else:
            disarida[neden] += 1
    aktif = sum(1 for w in izlemeler if w.aktif)
    fiyatsiz = sum(1 for w in izlemeler
                   if w.product is None or w.product.guncel_fiyat is None)
    fiyati_eski = sum(1 for w in izlemeler
                      if w.product is not None and w.product.guncel_fiyat is not None
                      and urun_svc.fiyati_eski_mi(w.product))
    return {
        "izlenen": len(izlemeler),
        "aktif": aktif,
        "duraklatilmis": len(izlemeler) - aktif,
        "alinmis": sum(1 for w in izlemeler if w.kilitli),
        "hedefte": sum(1 for w in izlemeler if izleme_svc.hedefte_mi(w)),
        "fiyatsiz": fiyatsiz,
        "fiyati_eski": fiyati_eski,
        "liste_toplami": kurusla_topla(fiyatlar),
        "toplama_giren": len(fiyatlar),
        "disarida_kalan": sum(disarida.values()),
        **{f"disarida_{n}": sayi for n, sayi in disarida.items()},
    }


def hesap_ozeti(db: Session, kullanici: User) -> dict:
    """Kullanıcının hesap özeti — üç yüzün gösterdiği TEK hesap.

    Alanlar ve tanımları: `izlemelerden_ozet`. Sorgu sayısı izleme
    sayısından bağımsızdır (`izleme.izlemeler`: izlemeler + ürünler + setler
    + fiyat yaşı).
    """
    return izlemelerden_ozet(izleme_svc.izlemeler(db, kullanici))


def disarida_parcalari(ozet: dict) -> list[str]:
    """Toplam dışı dökümün okunur parçaları, sıfır olanlar atlanır:
    `["1 duraklatılmış", "2 fiyatı eski"]`. Bot ve CLI aynı metni yazar."""
    return [f"{ozet[f'disarida_{n}']} {_NEDEN_METNI[n]}"
            for n in TOPLAM_DISI_NEDENLER if ozet[f"disarida_{n}"]]


# ─────────────────────────── kurulum geneli ───────────────────────────

def urun_sayisi(db: Session) -> int:
    """Kurulumdaki ürün sayısı (`/api/sistem/ozet.toplam_urun`)."""
    return db.query(Product).count()


def kurulum_sayilari(db: Session) -> dict:
    """CLI `durum`un kurulum geneli sayımları: tablo sayıları ve kaynak
    durumu dağılımı (anahtar metne çevrilmiş; durumu boş kaynak "None")."""
    dagilim = dict(db.query(Source.durum, func.count(Source.id))
                   .group_by(Source.durum).all())
    return {
        "sayilar": {"kullanici": db.query(User).count(),
                    "urun": urun_sayisi(db),
                    "kaynak": db.query(Source).count(),
                    "izleme": db.query(Watch).count()},
        "kaynak_durumlari": {str(k): v for k, v in dagilim.items()},
    }


def tarayici_calisiyor_mu(db: Session) -> bool | None:
    """`/api/sistem/ozet.tarayici_calisiyor`: tarayıcı (zamanlayıcı) şu an
    çalışıyor sayılır mı — karar `tarama.tarayici_durumu`nda (nabız).

    Durum okunamazsa (kilitli SQLite, göçü uygulanmamış `tarama_turlari`)
    None döner ve hata loglanır: özetin geri kalanı düşmesin (bot
    `link_ekle`'deki korumanın karşılığı). Yüzler None'ı "bilinmiyor" sayar
    ve iddia etmeyen metni gösterir. Oturumdaki hatalı sorgu PostgreSQL'de
    işlemi bozabileceği için çağıran bunu SON sorgu olarak çağırır."""
    try:
        return tarama_svc.tarayici_durumu(db).calisiyor
    except Exception:
        log.exception("Tarayıcı durumu okunamadı; sistem özeti onsuz dönüyor")
        return None
