"""Okuma sağlığı (M1): "hangi mağaza ne zamandır, neden okunmuyor?"

Kaynak `okuma_denemeleri` (worker her denemede bir satır yazar, 90 günden
eskisini budar). CLI `durum` bu özeti çağırır; hesap yalnızca burada.

KAPSAM KURULUM GENELİ: kaynaklar ve denemeler küresel (bkz. models.py başı);
`durum`daki `kaynak_durumlari` gibi hesaba göre süzülmez.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import OkumaDenemesi, Source
from ..zaman import utc_simdi

# Özetin penceresi (gün).
PENCERE_GUN = 7

# "Başarılı deneme": sayfa sağlam okundu, site yanıt verdi — worker'ın
# "yanıt alınan" tanımıyla aynı (`Tarayici._kaynaklari_oku`): fiyat kabul
# edildi (ok), stokta yok, ya da fiyat okundu ve ikinci okuma teyidi
# bekleniyor (beklemede), ya da sayfa sağlam ama öne çıkan teklif yok
# (teklif-yok, MIMARI K83: worker `stok_yok` gibi başarılı okuma sayar).
# Geri kalan her sebep (`worker.OKUMA_SEBEPLERI`) hatadır.
BASARILI_SEBEPLER = ("ok", "stok_yok", "beklemede", "teklif-yok")


def saglik_ozeti(db: Session, simdi: datetime | None = None) -> dict:
    """Son `PENCERE_GUN` günde deneme görülen her host için:

    • `deneme`, `basarili`, `basari_orani` (0–1, 3 basamak) — pencere içi;
    • `son_basarili_okuma` — saklanan bütün denemelerde (≤ 90 gün) son
      başarılı denemenin zamanı; yoksa None. Pencereyle sınırlanmaz: "ne
      zamandır okunmuyor" sorusunun cevabı 7 günden eski olabilir;
    • `en_sik_hata`, `en_sik_hata_sayisi` — pencere içinde en sık hata
      sebebi (eşitlikte alfabetik ilk); hata yoksa None / 0.

    Sıra: başarı oranı artan (en sorunlu önce), sonra host. İki sorgu.
    """
    sinir = (simdi or utc_simdi()) - timedelta(days=PENCERE_GUN)
    satirlar = (db.query(Source.host, OkumaDenemesi.sebep, func.count(OkumaDenemesi.id))
                .join(Source, Source.id == OkumaDenemesi.source_id)
                .filter(OkumaDenemesi.ts >= sinir)
                .group_by(Source.host, OkumaDenemesi.sebep)
                .all())
    sayimlar: dict[str, Counter] = defaultdict(Counter)
    for host, sebep, sayi in satirlar:
        sayimlar[host][sebep] += sayi
    if not sayimlar:
        return {"pencere_gun": PENCERE_GUN, "hostlar": []}

    son_basari = dict(
        db.query(Source.host, func.max(OkumaDenemesi.ts))
        .join(Source, Source.id == OkumaDenemesi.source_id)
        .filter(Source.host.in_(list(sayimlar)),
                OkumaDenemesi.sebep.in_(BASARILI_SEBEPLER))
        .group_by(Source.host)
        .all())

    hostlar = []
    for host, sayim in sayimlar.items():
        deneme = sum(sayim.values())
        basarili = sum(sayim[s] for s in BASARILI_SEBEPLER)
        hatalar = sorted(((-n, s) for s, n in sayim.items()
                          if s not in BASARILI_SEBEPLER))
        hostlar.append({
            "host": host,
            "deneme": deneme,
            "basarili": basarili,
            "basari_orani": round(basarili / deneme, 3),
            "son_basarili_okuma": son_basari.get(host),
            "en_sik_hata": hatalar[0][1] if hatalar else None,
            "en_sik_hata_sayisi": -hatalar[0][0] if hatalar else 0,
        })
    hostlar.sort(key=lambda h: (h["basari_orani"], h["host"]))
    return {"pencere_gun": PENCERE_GUN, "hostlar": hostlar}
