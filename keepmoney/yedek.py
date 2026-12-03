"""Otomatik günlük yedek — SQLite dosyasının doğrulanmış kopyası.

Tüm veri tek SQLite dosyasında ve fiyat geçmişi yeniden üretilemez. Yedek
elle alındığında unutulur; bu modül veri yazan her girişte (CLI komutları,
`basla`, `kur`) "bugünün yedeği var mı?" diye bakar, yoksa alır.

    python -m keepmoney.yedek            # tek satır sonuç, çıkış kodu 0
    python -m keepmoney.yedek --zorunlu  # sonuç `hata` ise çıkış kodu 1

KURALLAR
  • Yalnızca DOSYA tabanlı SQLite. PostgreSQL, bellek içi SQLite ya da henüz
    oluşmamış dosya → `atlandi` (hata değil). PostgreSQL'in yedeği
    `betikler/yedekle.sh`.
  • Hedef: veritabanı dosyasının klasöründe `yedekler/`. Geçici veritabanıyla
    koşan testler böylece kendi geçici klasörlerine yazar.
  • Ad: `<veritabanı adı>-YYYY-AA-GG.sqlite` (gerçek kurulumda
    `keepmoney-YYYY-AA-GG.sqlite`) — Türkiye günü (zaman.py, K10).
  • Kopya `sqlite3` yedek API'siyle, salt-okur kaynaktan; önce ÇAĞRIYA ÖZGÜ
    bir `.tmp`e yazılır (eşzamanlı iki çağrı aynı dosyayı ezmesin),
    `PRAGMA integrity_check` "ok" değilse SİLİNİR (MİMARİ K39: doğrulanmayan
    yedek yedek değildir). Çökmeden kalan eski `.tmp`ler bir sonraki yedekte
    temizlenir.
  • Döndürme: yalnızca bu veritabanının ad kalıbına uyan dosyalardan en
    yeni 7'si kalır — ek yedek dizininde de. Kalıba uymayan dosyaya (elle
    alınmış yedekler) DOKUNULMAZ.
  • `gunluk_yedek` ASLA istisna fırlatmaz: yedek, asıl komutu engellememeli.
"""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import shutil
import sqlite3
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from .zaman import tr_bugun

SAKLANAN_YEDEK = 7
YEDEK_KLASORU = "yedekler"
# Kaynak başka bir süreçte kilitliyse en çok bu kadar beklenir; sonra `hata`.
# Yedek asıl komutu (ya da `basla`yı) süresiz bekletmemeli.
KOPYA_ZAMAN_ASIMI_SN = 15
# Kaynak bağlantının tek bir kilit denemesinde bekleyeceği süre (busy_timeout).
_KAYNAK_KILIT_BEKLEME_SN = 1.0
_SQLITE_DONE = getattr(sqlite3, "SQLITE_DONE", 101)
# Çökmüş bir yedekten kalan geçici dosya bu süreden sonra artık sayılır; daha
# yenisine başka bir süreç yazıyor olabilir, dokunulmaz.
_ESKI_GECICI_SN = 3600

Durum = Literal["alindi", "vardi", "atlandi", "hata"]


@dataclass
class YedekSonucu:
    durum: Durum
    yol: Path | None = None
    sebep: str | None = None


class _Atla(Exception):
    """Bu kurulumda günlük yedek uygulanmaz (sebep mesajda)."""


class _KopyaZamanAsimi(Exception):
    """Kaynak KOPYA_ZAMAN_ASIMI_SN içinde kopyalanamadı (kilitli)."""


def yedek_adi(stem: str, gun: date) -> str:
    """`<veritabanı adı>-YYYY-AA-GG.sqlite` — gerçek kurulumda `keepmoney-…`.

    Ad veritabanının adını taşır: aynı klasördeki başka bir SQLite dosyasının
    (test artıkları) yedeği, gerçek veritabanının o günkü yedeğini "vardı"
    diye ATLATMASIN."""
    return f"{stem}-{gun.isoformat()}.sqlite"


def _ad_kalibi(stem: str) -> re.Pattern[str]:
    # Kalıp bilerek dar: yalnızca bu modülün BU veritabanı için ürettiği adlar
    # döndürülür (silinir) ve sayılır.
    return re.compile(re.escape(stem) + r"-(\d{4}-\d{2}-\d{2})\.sqlite")


def _gecici_kalibi(stem: str) -> re.Pattern[str]:
    # `<ad>-YYYY-AA-GG.sqlite[.<benzersiz>].tmp` — `_gecici_yol`un ürettikleri
    # (ve eski sürümün ortak `.tmp`si).
    return re.compile(re.escape(stem)
                      + r"-\d{4}-\d{2}-\d{2}\.sqlite(?:\.[\w-]+)?\.tmp")


def _gecici_yol(hedef: Path) -> Path:
    """Çağrıya özgü geçici ad: eşzamanlı iki yedek aynı `.tmp`yi ezmesin.
    Aynı klasörde kalır ki `os.replace` atomik olsun."""
    return hedef.with_name(f"{hedef.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp")


def _eski_gecicileri_sil(klasor: Path, stem: str) -> None:
    """Çökmeden kalmış eski geçici dosyaları siler; en iyi çaba."""
    if not klasor.is_dir():
        return
    kalip = _gecici_kalibi(stem)
    sinir = time.time() - _ESKI_GECICI_SN
    for yol in klasor.iterdir():
        if not kalip.fullmatch(yol.name):
            continue
        with contextlib.suppress(OSError):
            if yol.is_file() and yol.stat().st_mtime < sinir:
                yol.unlink()


def _veritabani_dosyasi(url) -> Path:
    """URL'den SQLite dosya yolu; dosya tabanlı SQLite değilse `_Atla`."""
    from sqlalchemy.engine import make_url

    if url is None:
        from .ayarlar import ayarlar
        url = ayarlar().veritabani_url
    u = make_url(url)
    if u.get_backend_name() != "sqlite":
        raise _Atla(f"SQLite değil ({u.get_backend_name()}); "
                    "bu motorun yedeği betikler/yedekle.sh")
    vt = u.database or ""
    if not vt or vt == ":memory:":
        raise _Atla("bellek içi SQLite")
    if vt.startswith("file:"):
        raise _Atla("URI biçimli SQLite adresi desteklenmiyor")
    # Göreli yol, SQLAlchemy'nin yaptığı gibi çalışma dizinine göre çözülür.
    return Path(vt)


def _yedek_klasoru(vt: Path) -> Path:
    return vt.parent / YEDEK_KLASORU


def _yedekler(vt: Path) -> list[tuple[date, Path]]:
    """Bu veritabanının ad kalıbına TAM uyan yedekleri — eskiden yeniye."""
    return _klasordeki_yedekler(_yedek_klasoru(vt), vt.stem)


def _klasordeki_yedekler(klasor: Path, stem: str) -> list[tuple[date, Path]]:
    if not klasor.is_dir():
        return []
    kalip = _ad_kalibi(stem)
    bulunan = []
    for yol in klasor.iterdir():
        m = kalip.fullmatch(yol.name)
        if not m or not yol.is_file():
            continue
        try:
            gun = date.fromisoformat(m.group(1))
        except ValueError:
            continue                # 2026-13-45 gibi: bizim ürettiğimiz değil
        bulunan.append((gun, yol))
    return sorted(bulunan)


def _butunluk_denetimi(yol: Path) -> str:
    """`PRAGMA integrity_check` sonucu; sağlamsa "ok"."""
    with contextlib.closing(sqlite3.connect(yol)) as bag:
        satirlar = bag.execute("PRAGMA integrity_check").fetchall()
    return "; ".join(str(s[0]) for s in satirlar)


def _kopyala(kaynak: Path, hedef: Path) -> None:
    """sqlite3 yedek API'siyle kopya; kaynak önce salt-okur açılır.

    `mode=ro` başarısızsa (OperationalError) BİR kez `mode=rw` denenir. Sebep
    "sıcak" geri alma günlüğü: yazma ortasında öldürülen süreç `-journal`
    bırakırsa SQLite onu ilk okumada geri sarmak zorundadır ve salt-okur
    bağlantı bunu yapamaz ("attempt to write a readonly database"). Yedek hiç
    alınamaz, `kur` göçü de tekrar tekrar engellenirdi. Geri sarma yalnızca
    commit edilmemiş işi atar — sonraki her bağlantının zaten yapacağı şey.
    `rwc` DEĞİL: dosya yoksa boş veritabanı yaratmasın.

    Kaynak başka süreçte kilitliyse `backup()` kilit bırakılana kadar döner
    durur; `progress` geri çağrısı (CPython onu BUSY adımlarında da çağırır)
    süre aşılınca istisna fırlatıp kopyayı keser.
    """
    bitis = time.monotonic() + KOPYA_ZAMAN_ASIMI_SN
    kilitli = f"veritabanı kilitli, {KOPYA_ZAMAN_ASIMI_SN} sn içinde kopyalanamadı"

    def ilerleme(durum: int, kalan: int, toplam: int) -> None:
        # BUSY adımlarında `kalan`/`toplam` 0 gelir (sayfa sayısı henüz
        # okunamadı); bu yüzden ölçüt "bitti mi", kalan sayfa değil.
        if durum != _SQLITE_DONE and time.monotonic() > bitis:
            raise _KopyaZamanAsimi(kilitli)

    def dene(kip: str) -> None:
        hedef.unlink(missing_ok=True)
        uri = kaynak.resolve().as_uri() + f"?mode={kip}"
        with contextlib.closing(sqlite3.connect(
                uri, uri=True, timeout=_KAYNAK_KILIT_BEKLEME_SN)) as k, \
                contextlib.closing(sqlite3.connect(hedef)) as h:
            k.backup(h, progress=ilerleme)

    try:
        try:
            dene("ro")
        except sqlite3.OperationalError:
            dene("rw")
    except sqlite3.OperationalError as e:
        if "locked" in str(e) or "busy" in str(e):
            raise _KopyaZamanAsimi(f"{kilitli} ({e})") from e
        raise


def _dondur(vt: Path) -> list[str]:
    """Bu veritabanının en yeni SAKLANAN_YEDEK dışındaki yedeklerini siler;
    silinemeyenleri döner. Başka veritabanının yedeklerine dokunmaz."""
    return _klasoru_dondur(_yedek_klasoru(vt), vt.stem)


def _klasoru_dondur(klasor: Path, stem: str) -> list[str]:
    """`_dondur`un klasör sürümü: ana dizin ve ek dizin AYNI politikayı
    kullanır (ek dizin eskiden hiç budanmıyor, sınırsız büyüyordu)."""
    sorunlar = []
    yedekler = _klasordeki_yedekler(klasor, stem)
    for _, yol in yedekler[:-SAKLANAN_YEDEK]:
        try:
            yol.unlink()
        except OSError as e:
            sorunlar.append(f"{yol.name} silinemedi: {e}")
    return sorunlar


def _ek_kopya(dosya: Path, ek_dizin: str, stem: str) -> list[str]:
    """Yedeği ek dizine kopyalar, ek dizini ana dizindeki politikayla budar.
    Budama notlarını döner (kopya başarısızsa istisna fırlar, budanmaz)."""
    hedef_klasor = Path(ek_dizin)
    hedef_klasor.mkdir(parents=True, exist_ok=True)
    gecici = _gecici_yol(hedef_klasor / dosya.name)
    try:
        shutil.copy2(dosya, gecici)
        os.replace(gecici, hedef_klasor / dosya.name)
    finally:
        gecici.unlink(missing_ok=True)
    _eski_gecicileri_sil(hedef_klasor, stem)
    return [f"ek dizin: {n}" for n in _klasoru_dondur(hedef_klasor, stem)]


def gunluk_yedek(url=None, *, bugun: date | None = None,
                 ek_dizin: str | None = None) -> YedekSonucu:
    """Bugünün yedeği yoksa alır. İstisna fırlatmaz.

    `url`: str ya da SQLAlchemy `URL`; yoksa `ayarlar().veritabani_url`.
    `ek_dizin`: ikinci hedef; None ise `ayarlar().yedek_ek_dizini`, "" kapalı.
    """
    gecici: Path | None = None
    try:
        vt = _veritabani_dosyasi(url)
        if not vt.is_file():
            return YedekSonucu("atlandi", sebep=f"veritabanı dosyası yok: {vt}")

        klasor = _yedek_klasoru(vt)
        hedef = klasor / yedek_adi(vt.stem, bugun or tr_bugun())
        if hedef.exists():
            return YedekSonucu("vardi", yol=hedef)

        klasor.mkdir(parents=True, exist_ok=True)
        gecici = _gecici_yol(hedef)             # çağrıya özgü: yarışta çakışmaz
        _eski_gecicileri_sil(klasor, vt.stem)   # çökmüş eski denemelerin artığı
        _kopyala(vt, gecici)
        denetim = _butunluk_denetimi(gecici)
        if denetim != "ok":
            return YedekSonucu("hata", sebep=f"bütünlük denetimi başarısız: {denetim}")
        try:
            os.replace(gecici, hedef)
        except OSError:
            # Eşzamanlı başka bir çağrı yedeği bizden önce yerine koymuş olabilir;
            # Windows'ta aynı hedefe iki `replace` birbirini reddedebilir
            # (PermissionError). Hedef varsa iş görülmüştür: geçici dosya
            # `finally`de silinir.
            if hedef.is_file():
                return YedekSonucu("vardi", yol=hedef)
            raise
        gecici = None

        notlar = _dondur(vt)
        if ek_dizin is None:
            from .ayarlar import ayarlar
            ek_dizin = ayarlar().yedek_ek_dizini
        if ek_dizin:
            try:
                notlar += _ek_kopya(hedef, ek_dizin, vt.stem)
            except Exception as e:
                notlar.append(f"ek dizine kopyalanamadı ({ek_dizin}): {e}")
        return YedekSonucu("alindi", yol=hedef, sebep="; ".join(notlar) or None)
    except _Atla as e:
        return YedekSonucu("atlandi", sebep=str(e))
    except _KopyaZamanAsimi as e:
        return YedekSonucu("hata", sebep=str(e))
    except Exception as e:
        return YedekSonucu("hata", sebep=f"{type(e).__name__}: {e}")
    finally:
        if gecici is not None:
            with contextlib.suppress(OSError):
                gecici.unlink(missing_ok=True)


def son_yedek_tarihi(url=None) -> date | None:
    """Yedek klasöründeki en yeni (kalıba uyan) yedeğin günü. İstisna fırlatmaz."""
    try:
        yedekler = _yedekler(_veritabani_dosyasi(url))
    except Exception:
        return None
    return yedekler[-1][0] if yedekler else None


def sonuc_satiri(s: YedekSonucu) -> str:
    parcalar = [f"yedek: {s.durum}"]
    if s.yol is not None:
        parcalar.append(str(s.yol))
    if s.sebep:
        parcalar.append(s.sebep)
    return " — ".join(parcalar)


def main(argv: list[str] | None = None) -> int:
    for akis in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            akis.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="python -m keepmoney.yedek",
                                description="Bugünün SQLite yedeğini al (yoksa).")
    p.add_argument("--zorunlu", action="store_true",
                   help="yedek alınamazsa çıkış kodu 1 (göçten önce)")
    a = p.parse_args(argv)
    s = gunluk_yedek()
    print(sonuc_satiri(s))
    return 1 if a.zorunlu and s.durum == "hata" else 0


if __name__ == "__main__":
    raise SystemExit(main())
