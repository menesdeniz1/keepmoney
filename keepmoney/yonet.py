"""Yönetim komut satırı — KeepMoney'i web arayüzü açmadan sorgulamak/yönetmek.

    .venv/bin/python -m keepmoney.yonet durum
    .venv/bin/python -m keepmoney.yonet ekle <url> --hedef 30000
    .venv/bin/python -m keepmoney.yonet hedef <izleme> 28500
    .venv/bin/python -m keepmoney.yonet cikar <izleme>
    .venv/bin/python -m keepmoney.yonet gecmis <izleme> [--gun 90] [--ham]
    .venv/bin/python -m keepmoney.yonet uyarilar [--limit 20]

Her alt komut `--json` alır (makine/yapay zekâ için), yoksa insan okur metin
basar. `<izleme>` izleme numarası ya da ürün adının bir parçasıdır.

İNCE KATMAN: iş kuralı BURADA YOK. Ekleme/çıkarma/hedef `servisler.izleme`
üzerinden yapılır — web ve Telegram botu da aynı fonksiyonları çağırıyor
(MIMARI K13). Yani kota, URL kanonikleştirme, SSRF kapısı, hedef değişince
bildirim durumunun sıfırlanması burada da aynen geçerli. Bu dosyaya bir iş
kuralı eklemek, kuralın üçüncü kopyasını açmak demektir.

CANLI WORKER İLE ÇAKIŞMA: yazan komutlar kısa tek işlemlerdir (bir commit);
SQLite WAL + `busy_timeout` (db.py) eşzamanlı yazarı bekletir, hata vermez.
Tarama arka planda sürer; eklenen ürün bir sonraki zamanlayıcı turunda
(≤ 1 dk) okunur.

Tek hesaplı kurulumda hesap kendiliğinden bulunur; birden çok hesap varsa
`--eposta` gerekir.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

KOK = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    # Ayarlar `.env`'i ve SQLite adresini (`./data/...`) ÇALIŞMA DİZİNİNE
    # göre çözer ve bu, aşağıdaki import'larda (`keepmoney.db`) olur. Başka
    # dizinden çağrılınca boş bir veritabanı dosyası yaratılmasın diye önce
    # repo köküne geçilir. Testlerde (import edilince) dokunulmaz.
    os.chdir(KOK)

from sqlalchemy import func
from sqlalchemy.orm import Session

from . import analiz
from .ayarlar import ayarlar
from .bot.kartlar import sayi_coz
from .fiyat import tl
from .models import Alert, DomainHealth, PriceReading, Product, User, Watch
from .servisler import izleme as izleme_svc
from .servisler import kullanici as kullanici_svc
from .servisler import urun as urun_svc
from .servisler import uyari as uyari_svc
from .zaman import tr_saat, utc_simdi

# Ürün bu kadar süredir okunmadıysa "bayat" (sistem/ozet ucuyla aynı eşik).
BAYAT_SAAT = 24

# Beklenen süreçler — basla.command / kur-servis.sh ikisi de bu adları verir.
SURECLER = ("api", "tarayici", "bot")
LAUNCHD_ONEK = "com.keepmoney."


class YonetHatasi(Exception):
    """Kullanıcıya gösterilecek hata (hesap/izleme bulunamadı vb.)."""


# ─────────────────────────── yardımcılar ───────────────────────────


def _tr_kucuk(s: str) -> str:
    """Arama için katlama: "MSI" ile "msi", "Işık" ile "isik" eşleşsin.
    Türkçe I/ı/İ/i ayrımı aramada gürültü — kullanıcı klavyesine göre yazar."""
    return s.replace("İ", "i").lower().replace("ı", "i")


def _utc_iso(dt: datetime | None) -> str | None:
    """DB'deki naive UTC → açık saat dilimli ISO (JSON tüketicisi tahmin etmesin)."""
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC).isoformat() if dt.tzinfo is None else dt.isoformat()


def _json_cevir(o: Any) -> Any:
    if isinstance(o, datetime):
        return _utc_iso(o)
    if isinstance(o, date):
        return o.isoformat()
    raise TypeError(f"JSON'a çevrilemez: {type(o).__name__}")


def _saat(dt: datetime | None, simdi: datetime | None = None) -> str:
    """İnsan biçimi, Türkiye saati: '01.12 16:09 (18 dk önce)'."""
    if dt is None:
        return "—"
    simdi = simdi or utc_simdi()
    fark = (simdi - dt).total_seconds()
    yon = "önce" if fark >= 0 else "sonra"
    fark = abs(fark)
    if fark < 90:
        goreli = "şimdi"
    elif fark < 5400:
        goreli = f"{round(fark / 60)} dk {yon}"
    elif fark < 172800:
        goreli = f"{round(fark / 3600)} sa {yon}"
    else:
        goreli = f"{round(fark / 86400)} gün {yon}"
    return f"{tr_saat(dt):%d.%m %H:%M} ({goreli})"


def _fiyat_arg(metin: str) -> float:
    deger = sayi_coz(metin)
    if deger is None:
        raise argparse.ArgumentTypeError(f"fiyat anlaşılamadı: {metin!r}")
    return deger


# ─────────────────────────── seçim ───────────────────────────


def hesap_bul(db: Session, eposta: str | None) -> User:
    if eposta:
        k = kullanici_svc.eposta_ile(db, eposta)
        if k is None:
            raise YonetHatasi(f"Bu e-postayla hesap yok: {eposta}")
        return k
    hesaplar = db.query(User).order_by(User.id).limit(10).all()
    if not hesaplar:
        raise YonetHatasi("Hiç hesap yok. Önce http://localhost:8000 adresinden kayıt ol.")
    if len(hesaplar) > 1:
        liste = ", ".join(h.email for h in hesaplar)
        raise YonetHatasi(f"Birden çok hesap var ({liste}); --eposta ile seç.")
    return hesaplar[0]


def izleme_sec(db: Session, k: User, ifade: str) -> Watch:
    """İzleme numarası ya da ürün adının bir parçası → tek izleme."""
    ifade = ifade.strip()
    if ifade.isdigit():
        try:
            return izleme_svc.izleme_getir(db, k, int(ifade))
        except izleme_svc.IzlemeHatasi as e:
            raise YonetHatasi(f"{ifade} numaralı izleme yok.") from e
    aranan = _tr_kucuk(ifade)
    adaylar = [w for w in izleme_svc.izlemeler(db, k)
               if w.product and aranan in _tr_kucuk(w.product.ad)]
    if not adaylar:
        raise YonetHatasi(f"Adında {ifade!r} geçen izleme yok.")
    if len(adaylar) > 1:
        liste = "; ".join(f"{w.id}: {w.product.ad[:50]}" for w in adaylar)
        raise YonetHatasi(f"{ifade!r} birden çok izlemeyle eşleşti — numara ver: {liste}")
    return izleme_svc.izleme_getir(db, k, adaylar[0].id)


# ─────────────────────────── süreçler ───────────────────────────


def _kurulum_modulu():
    """`betikler/kurulum.py` — süreç kaydı (`data/calisan.json`) ve sağlık
    yoklaması orada tanımlı; dur.command ve geri-yukle.sh de onu kullanıyor.
    Yalnızca stdlib import eder."""
    yol = KOK / "betikler" / "kurulum.py"
    spec = importlib.util.spec_from_file_location("keepmoney_kurulum", yol)
    modul = importlib.util.module_from_spec(spec)
    # @dataclass, sınıfın modülünü sys.modules'ta arar; kayıtsız modül patlar.
    sys.modules.setdefault(spec.name, modul)
    spec.loader.exec_module(modul)
    return modul


def _launchd_isleri() -> dict[str, int | None]:
    """`launchctl list` içindeki com.keepmoney.* işleri: ad → pid (yoksa None)."""
    if not shutil.which("launchctl"):
        return {}
    try:
        cikti = subprocess.run(["launchctl", "list"], capture_output=True,
                               text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    isler: dict[str, int | None] = {}
    for satir in cikti.splitlines():
        parca = satir.split()
        if len(parca) == 3 and parca[2].startswith(LAUNCHD_ONEK):
            ad = parca[2].removeprefix(LAUNCHD_ONEK)
            isler[ad] = int(parca[0]) if parca[0].isdigit() else None
    return isler


def surec_durumu() -> dict:
    """Arka plan süreçleri ayakta mı? İki başlatma yolu da yoklanır:
    basla.command (data/calisan.json) ve kur-servis.sh (launchd)."""
    kurulum = _kurulum_modulu()
    calisan: dict[str, dict] = {}
    kayit = kurulum.kayit_oku(KOK)
    if kayit and kurulum.kayit_gecerli_mi(kayit.get("acilis", 0.0), kurulum.acilis_ani()):
        for s in kayit.get("surecler", []):
            pid = int(s.get("pid", 0))
            if kurulum.surec_yasiyor_mu(pid, s.get("imaj", "")):
                calisan[s.get("ad", "?")] = {"pid": pid, "kaynak": "basla.command"}
    for ad, pid in _launchd_isleri().items():
        if pid and ad in SURECLER:
            calisan.setdefault(ad, {"pid": pid, "kaynak": "launchd"})
    beklenen = [s for s in SURECLER if s != "bot" or ayarlar().telegram_bot_token]
    return {
        "calisan": calisan,
        "eksik": [s for s in beklenen if s not in calisan],
        "api_cevap_veriyor": kurulum.saglik_yanit_verdi_mi(),
    }


# ─────────────────────────── durum ───────────────────────────


def _izleme_ozeti(w: Watch, simdi: datetime) -> dict:
    u = w.product
    fiyat, hedef = u.guncel_fiyat, w.hedef_fiyat
    kalan = (fiyat - hedef) if fiyat is not None and hedef is not None else None
    bayat = u.son_kontrol is None or u.son_kontrol < simdi - timedelta(hours=BAYAT_SAAT)
    return {
        "izleme_id": w.id,
        "urun_id": u.id,
        "ad": u.ad,
        "guncel_fiyat": fiyat,
        "satici": u.guncel_satici,
        "hedef_fiyat": hedef,
        "acil_fiyat": w.acil_fiyat,
        "dusus_yuzdesi": w.dusus_yuzdesi,
        # Pozitif: hedefe inmesi gereken tutar. Sıfır/negatif: hedefte.
        "hedefe_kalan": kalan,
        "hedefe_kalan_yuzde": round(kalan / fiyat * 100, 1) if kalan is not None and fiyat else None,
        "hedefte": kalan is not None and kalan <= 0,
        "aktif": bool(w.aktif),
        "sustur_bitis": w.sustur_bitis if w.sustur_bitis and w.sustur_bitis > simdi else None,
        "sinyal": u.sinyal,
        "yuzdelik": u.yuzdelik,
        "dip90": u.dip90,
        "medyan90": u.medyan90,
        "gecmis_gun": u.gecmis_gun,
        "son_kontrol": u.son_kontrol,
        "sonraki_kontrol": u.sonraki_kontrol,
        "bayat": bayat,
        "kaynaklar": [
            {"id": s.id, "host": s.host, "durum": s.durum, "son_fiyat": s.son_fiyat,
             "satici_sayisi": s.satici_sayisi, "hata_serisi": s.hata_serisi or 0,
             "son_kontrol": s.son_kontrol, "url": s.url}
            for s in u.sources
        ],
    }


def durum_verisi(db: Session, k: User, surecler: dict | None) -> dict:
    simdi = utc_simdi()
    izlemeler = izleme_svc.izlemeler(db, k, kaynaklarla=True)
    ozetler = [_izleme_ozeti(w, simdi) for w in izlemeler]
    okunamayanlar = [
        {"izleme_id": o["izleme_id"], "ad": o["ad"], **kaynak}
        for o in ozetler for kaynak in o["kaynaklar"] if kaynak["durum"] != "OK"
    ]
    siteler = []
    for d in db.query(DomainHealth).order_by(DomainHealth.domain).all():
        toplam = (d.basarili or 0) + (d.basarisiz or 0)
        siteler.append({
            "domain": d.domain, "basarili": d.basarili or 0, "basarisiz": d.basarisiz or 0,
            "basari_orani": round((d.basarili or 0) / toplam * 100, 1) if toplam else None,
            "son_durum": d.son_durum, "son_kontrol": d.son_kontrol,
        })
    bekleyen = (db.query(Alert)
                .filter(Alert.user_id == k.id, Alert.telegram_gonderildi.is_(False))
                .count())
    return {
        "zaman": simdi,
        "hesap": {"eposta": k.email, "telegram_bagli": k.telegram_chat_id is not None},
        "telegram_token_tanimli": bool(ayarlar().telegram_bot_token),
        "surecler": surecler,
        "tarama": {
            "son_okuma": db.query(func.max(Product.son_kontrol)).scalar(),
            "bayat_izleme": sum(o["bayat"] for o in ozetler),
            "telegrama_gitmemis_uyari": bekleyen,
            "okunmamis_uyari": uyari_svc.okunmamis_sayisi(db, k),
        },
        "izlemeler": ozetler,
        "okunamayanlar": okunamayanlar,
        "siteler": siteler,
    }


def durum_metni(v: dict) -> str:
    simdi = v["zaman"]
    s: list[str] = []
    sr = v["surecler"]
    if sr is not None:
        calisan = ", ".join(f"{ad} (pid {b['pid']}, {b['kaynak']})"
                            for ad, b in sr["calisan"].items()) or "hiçbiri"
        s.append(f"Süreçler: {calisan}")
        if sr["eksik"]:
            s.append(f"  ⚠ ÇALIŞMIYOR: {', '.join(sr['eksik'])}")
        s.append(f"  API /saglik: {'cevap veriyor' if sr['api_cevap_veriyor'] else 'CEVAP YOK'}")
    tg = "bağlı" if v["hesap"]["telegram_bagli"] else "BAĞLI DEĞİL"
    if not v["telegram_token_tanimli"]:
        tg += " (bot token'ı tanımlı değil — bildirim gitmez)"
    s.append(f"Hesap: {v['hesap']['eposta']} · Telegram {tg}")
    t = v["tarama"]
    s.append(f"Son okuma: {_saat(t['son_okuma'], simdi)} · bayat izleme: {t['bayat_izleme']}"
             f" · Telegram'a gitmemiş uyarı: {t['telegrama_gitmemis_uyari']}")
    s.append("")
    if not v["izlemeler"]:
        s.append("İzlenen ürün yok.")
    for o in v["izlemeler"]:
        bayrak = []
        if not o["aktif"]:
            bayrak.append("DURAKLATILDI")
        if o["sustur_bitis"]:
            bayrak.append(f"susturuldu → {_saat(o['sustur_bitis'], simdi)}")
        if o["bayat"]:
            bayrak.append("BAYAT")
        s.append(f"[{o['izleme_id']}] {o['ad'][:70]}" + (f"  ({', '.join(bayrak)})" if bayrak else ""))
        satir = f"    Fiyat {tl(o['guncel_fiyat'])}"
        if o["satici"]:
            satir += f" @ {o['satici']}"
        if o["hedef_fiyat"] is not None:
            satir += f" · hedef {tl(o['hedef_fiyat'])}"
            if o["hedefte"]:
                satir += " · HEDEFTE ✅"
            elif o["hedefe_kalan"] is not None:
                satir += f" · {tl(o['hedefe_kalan'])} kaldı (%{o['hedefe_kalan_yuzde']})"
        else:
            satir += " · hedef yok"
        s.append(satir)
        if o["sinyal"]:
            s.append(f"    Sinyal {o['sinyal']} · yüzdelik {o['yuzdelik']} · 90g dip "
                     f"{tl(o['dip90'])} · medyan {tl(o['medyan90'])} · {o['gecmis_gun']} gün veri")
        s.append(f"    Son kontrol {_saat(o['son_kontrol'], simdi)} · sonraki "
                 f"{_saat(o['sonraki_kontrol'], simdi) if o['sonraki_kontrol'] else 'sırada'}")
    if v["okunamayanlar"]:
        s.append("")
        s.append("Okunamayan kaynaklar:")
        for o in v["okunamayanlar"]:
            s.append(f"  [{o['izleme_id']}] {o['host']}: {o['durum']} (hata serisi "
                     f"{o['hata_serisi']}, son {_saat(o['son_kontrol'], simdi)})")
    if v["siteler"]:
        s.append("")
        s.append("Site sağlığı:")
        for d in v["siteler"]:
            oran = "—" if d["basari_orani"] is None else f"%{d['basari_orani']}"
            s.append(f"  {d['domain']:24s} {oran:>6s}  ({d['basarili']} ok / "
                     f"{d['basarisiz']} hata, son {d['son_durum']})")
    return "\n".join(s)


# ─────────────────────────── geçmiş ───────────────────────────


def gecmis_verisi(db: Session, w: Watch, gun: int, ham: bool) -> dict:
    u = w.product
    sinir = utc_simdi() - timedelta(days=gun)
    sinir_gun = tr_saat(sinir).date()
    # Servis katmanının kendi hesapları — günlük minimum (TR takvimi) ve
    # "iyi fiyat mı" bağlamı web'deki detay sayfasıyla birebir aynı.
    gecmis = urun_svc.okumalar(db, u.id)
    gunluk = [g for g in urun_svc.gunluk_seri(db, u.id, gecmis) if g["gun"] >= sinir_gun]
    fiyatlar = [g["fiyat"] for g in gunluk if g["fiyat"] is not None]
    veri = {
        "izleme_id": w.id, "urun_id": u.id, "ad": u.ad,
        "guncel_fiyat": u.guncel_fiyat, "hedef_fiyat": w.hedef_fiyat,
        "pencere_gun": gun,
        "ozet": {
            "gun_sayisi": len(fiyatlar),
            "en_dusuk": min(fiyatlar) if fiyatlar else None,
            "en_yuksek": max(fiyatlar) if fiyatlar else None,
            "ilk": fiyatlar[0] if fiyatlar else None,
            "son": fiyatlar[-1] if fiyatlar else None,
            "degisim_yuzde": (round((fiyatlar[-1] - fiyatlar[0]) / fiyatlar[0] * 100, 1)
                              if len(fiyatlar) > 1 else None),
        },
        "baglam": urun_svc.baglam(db, u, gecmis),
        "gunluk": gunluk,
        "kaynaklar": [{"id": s.id, "host": s.host, "durum": s.durum, "url": s.url}
                      for s in u.sources],
    }
    if ham:
        host = {s.id: s.host for s in u.sources}
        satirlar = (db.query(PriceReading)
                    .filter(PriceReading.product_id == u.id, PriceReading.ts >= sinir)
                    .order_by(PriceReading.ts).all())
        veri["okumalar"] = [{"ts": r.ts, "fiyat": r.fiyat, "stokta": r.stokta_var,
                             "kaynak_id": r.source_id, "host": host.get(r.source_id)}
                            for r in satirlar]
    return veri


def gecmis_metni(v: dict) -> str:
    o = v["ozet"]
    s = [f"[{v['izleme_id']}] {v['ad'][:70]}",
         f"Güncel {tl(v['guncel_fiyat'])} · hedef {tl(v['hedef_fiyat'])}",
         f"Son {v['pencere_gun']} gün: {o['gun_sayisi']} günlük veri · en düşük "
         f"{tl(o['en_dusuk'])} · en yüksek {tl(o['en_yuksek'])}"
         + (f" · ilk→son %{o['degisim_yuzde']}" if o["degisim_yuzde"] is not None else "")]
    b = v["baglam"]
    if b:
        s.append(f"Yorum: {b['yorum']}")
    else:
        s.append("Yorum: henüz yeterli geçmiş yok — 'iyi fiyat mı' yorumu için en az "
                 f"{analiz.MIN_GUN} günlük veri gerekir.")
    s.append("")
    for g in v["gunluk"]:
        s.append(f"  {g['gun']:%d.%m.%Y}  {tl(g['fiyat']) if g['stokta'] else 'stokta yok'}")
    for r in v.get("okumalar", []):
        fiyat = tl(r["fiyat"]) if r["stokta"] else "stokta yok"
        s.append(f"    {tr_saat(r['ts']):%d.%m %H:%M}  {fiyat:>14s}  {r['host']}")
    return "\n".join(s)


# ─────────────────────────── uyarılar ───────────────────────────


def uyari_verisi(db: Session, k: User, limit: int, tur: list[str] | None,
                 w: Watch | None, okunmamis: bool) -> list[dict]:
    kayitlar = uyari_svc.listele(db, k, sadece_okunmamis=okunmamis, limit=limit,
                                 tur=tur, watch_id=w.id if w else None)
    # Telegram iletim durumu servis sözlüğünde yok (web'in ihtiyacı değil);
    # aynı satırlardan tek sorguda eklenir.
    iletim = dict(db.query(Alert.id, Alert.telegram_gonderildi)
                  .filter(Alert.id.in_([a["id"] for a in kayitlar])).all())
    for a in kayitlar:
        a["telegram_gonderildi"] = bool(iletim.get(a["id"]))
    return kayitlar


def uyari_metni(kayitlar: list[dict]) -> str:
    if not kayitlar:
        return "Uyarı yok."
    s = []
    for a in kayitlar:
        tg = "Telegram ✓" if a["telegram_gonderildi"] else "Telegram ✗"
        s.append(f"{tr_saat(a['created_at']):%d.%m %H:%M}  {a['tur']:<13s} "
                 f"[izleme {a['watch_id'] or '—'}] {tg}")
        s.append(f"    {a['baslik']} — {a['mesaj']}".replace("\n", " "))
    return "\n".join(s)


# ─────────────────────────── yazan komutlar ───────────────────────────


def _izleme_kisa(w: Watch) -> dict:
    return {"izleme_id": w.id, "urun_id": w.product_id,
            "ad": w.product.ad if w.product else None,
            "guncel_fiyat": w.product.guncel_fiyat if w.product else None,
            "hedef_fiyat": w.hedef_fiyat, "acil_fiyat": w.acil_fiyat}


# ─────────────────────────── giriş noktası ───────────────────────────


def _ayristirici() -> argparse.ArgumentParser:
    ortak = argparse.ArgumentParser(add_help=False)
    ortak.add_argument("--json", action="store_true", help="makine okur JSON çıktı")
    ortak.add_argument("--eposta", help="birden çok hesap varsa hangisi")

    p = argparse.ArgumentParser(prog="python -m keepmoney.yonet",
                                description="KeepMoney yönetim komutları")
    alt = p.add_subparsers(dest="komut", required=True)

    d = alt.add_parser("durum", parents=[ortak], help="ürünler, fiyatlar, süreçler")
    d.add_argument("--surecsiz", action="store_true", help="süreç yoklamasını atla")

    e = alt.add_parser("ekle", parents=[ortak], help="yeni ürün linki izle")
    e.add_argument("url")
    e.add_argument("--hedef", type=_fiyat_arg, help="hedef fiyat (30000, 30.000, 29.999,90)")
    e.add_argument("--acil", type=_fiyat_arg, help="acil eşik (sessiz saati deler)")

    c = alt.add_parser("cikar", parents=[ortak], help="izlemeyi kaldır (fiyat geçmişi kalır)")
    c.add_argument("izleme", help="izleme numarası ya da ad parçası")

    h = alt.add_parser("hedef", parents=[ortak], help="hedef fiyatı değiştir")
    h.add_argument("izleme")
    h.add_argument("fiyat", help="yeni hedef ya da 'sil'")

    g = alt.add_parser("gecmis", parents=[ortak], help="fiyat geçmişi ve analiz")
    g.add_argument("izleme")
    g.add_argument("--gun", type=int, default=90, help="pencere (gün, varsayılan 90)")
    g.add_argument("--ham", action="store_true", help="tek tek okumaları da ver")

    u = alt.add_parser("uyarilar", parents=[ortak], help="üretilen bildirimler")
    u.add_argument("--limit", type=int, default=20)
    u.add_argument("--tur", action="append",
                   help="HEDEF, YUZDE, DIP, SAHTE_INDIRIM, SET_HEDEF, KAYNAK_BOZUK (tekrarlanabilir)")
    u.add_argument("--izleme", help="yalnızca bu izlemenin uyarıları")
    u.add_argument("--okunmamis", action="store_true")
    return p


def _calistir(db: Session, a: argparse.Namespace,
              surec_yoklayici: Callable[[], dict]) -> tuple[Any, str]:
    k = hesap_bul(db, a.eposta)
    if a.komut == "durum":
        v = durum_verisi(db, k, None if a.surecsiz else surec_yoklayici())
        return v, durum_metni(v)
    if a.komut == "gecmis":
        if a.gun < 1:
            raise YonetHatasi("--gun en az 1 olmalı")
        v = gecmis_verisi(db, izleme_sec(db, k, a.izleme), a.gun, a.ham)
        return v, gecmis_metni(v)
    if a.komut == "uyarilar":
        w = izleme_sec(db, k, a.izleme) if a.izleme else None
        v = uyari_verisi(db, k, a.limit, a.tur, w, a.okunmamis)
        return v, uyari_metni(v)
    if a.komut == "ekle":
        w = izleme_svc.ekle(db, k, a.url, hedef_fiyat=a.hedef, acil_fiyat=a.acil)
        v = _izleme_kisa(w)
        return v, (f"Eklendi: [{w.id}] {v['ad']} · hedef {tl(w.hedef_fiyat)}\n"
                   "Fiyat bir sonraki tarama turunda (≤ 1 dk) okunur; "
                   "`durum` ile bak.")
    if a.komut == "cikar":
        w = izleme_sec(db, k, a.izleme)
        v = _izleme_kisa(w)
        izleme_svc.sil(db, k, w.id)
        return v, f"Çıkarıldı: [{v['izleme_id']}] {v['ad']} (fiyat geçmişi saklanıyor)"
    if a.komut == "hedef":
        w = izleme_sec(db, k, a.izleme)
        eski = w.hedef_fiyat
        if a.fiyat.strip().lower() in ("sil", "yok", "kaldir", "kaldır"):
            yeni = None
        else:
            yeni = sayi_coz(a.fiyat)
            if yeni is None:
                raise YonetHatasi(f"Fiyat anlaşılamadı: {a.fiyat!r}")
        w = izleme_svc.guncelle(db, k, w.id, hedef_fiyat=yeni)
        v = {**_izleme_kisa(w), "eski_hedef": eski}
        return v, f"Hedef: [{w.id}] {v['ad'][:60]}: {tl(eski)} → {tl(w.hedef_fiyat)}"
    raise YonetHatasi(f"Bilinmeyen komut: {a.komut}")  # argparse buraya bırakmaz


def main(argv: list[str] | None = None,
         oturum_fabrikasi: Callable[[], Session] | None = None,
         surec_yoklayici: Callable[[], dict] = surec_durumu) -> int:
    a = _ayristirici().parse_args(argv)

    if oturum_fabrikasi is None:
        url = ayarlar().veritabani_url
        if url.startswith("sqlite:///") and not Path(url.removeprefix("sqlite:///")).is_file():
            print(f"Veritabanı yok: {url} — kurulum yapılmamış ya da yanlış dizin.",
                  file=sys.stderr)
            return 1
        from .db import SessionLocal
        oturum_fabrikasi = SessionLocal

    db = oturum_fabrikasi()
    try:
        veri, metin = _calistir(db, a, surec_yoklayici)
    except (YonetHatasi, izleme_svc.IzlemeHatasi) as hata:
        db.rollback()
        if a.json:
            print(json.dumps({"hata": str(hata)}, ensure_ascii=False))
        else:
            print(f"Hata: {hata}", file=sys.stderr)
        return 2
    finally:
        db.close()

    if a.json:
        print(json.dumps(veri, ensure_ascii=False, indent=2, default=_json_cevir))
    else:
        print(metin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
