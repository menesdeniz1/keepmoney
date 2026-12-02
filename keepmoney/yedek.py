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
  • Ad: `keepmoney-YYYY-AA-GG.sqlite` — Türkiye günü (zaman.py, K10).
  • Kopya `sqlite3` yedek API'siyle, salt-okur kaynaktan; önce `.tmp`e yazılır,
    `PRAGMA integrity_check` "ok" değilse SİLİNİR (MİMARİ K39: doğrulanmayan
    yedek yedek değildir).
  • Döndürme: yalnızca bu modülün ad kalıbına uyan dosyalardan en yeni 7'si
    kalır. Kalıba uymayan dosyaya (elle alınmış yedekler) DOKUNULMAZ.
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
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from .zaman import tr_bugun

SAKLANAN_YEDEK = 7
YEDEK_KLASORU = "yedekler"
# Kalıp bilerek dar: yalnızca bu modülün ürettiği adlar döndürülür (silinir).
_AD_KALIBI = re.compile(r"keepmoney-(\d{4}-\d{2}-\d{2})\.sqlite")

Durum = Literal["alindi", "vardi", "atlandi", "hata"]


@dataclass
class YedekSonucu:
    durum: Durum
    yol: Path | None = None
    sebep: str | None = None


class _Atla(Exception):
    """Bu kurulumda günlük yedek uygulanmaz (sebep mesajda)."""


def yedek_adi(gun: date) -> str:
    return f"keepmoney-{gun.isoformat()}.sqlite"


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


def _yedekler(klasor: Path) -> list[tuple[date, Path]]:
    """Klasördeki, ad kalıbına TAM uyan yedekler — eskiden yeniye."""
    if not klasor.is_dir():
        return []
    bulunan = []
    for yol in klasor.iterdir():
        m = _AD_KALIBI.fullmatch(yol.name)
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
    """Salt-okur kaynaktan sqlite3 yedek API'siyle kopya."""
    uri = kaynak.resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as k, \
            contextlib.closing(sqlite3.connect(hedef)) as h:
        k.backup(h)


def _dondur(klasor: Path) -> list[str]:
    """En yeni SAKLANAN_YEDEK dışındakileri siler; silinemeyenleri döner."""
    sorunlar = []
    yedekler = _yedekler(klasor)
    for _, yol in yedekler[:-SAKLANAN_YEDEK]:
        try:
            yol.unlink()
        except OSError as e:
            sorunlar.append(f"{yol.name} silinemedi: {e}")
    return sorunlar


def _ek_kopya(dosya: Path, ek_dizin: str) -> None:
    hedef_klasor = Path(ek_dizin)
    hedef_klasor.mkdir(parents=True, exist_ok=True)
    gecici = hedef_klasor / (dosya.name + ".tmp")
    try:
        shutil.copy2(dosya, gecici)
        os.replace(gecici, hedef_klasor / dosya.name)
    finally:
        gecici.unlink(missing_ok=True)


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
        hedef = klasor / yedek_adi(bugun or tr_bugun())
        if hedef.exists():
            return YedekSonucu("vardi", yol=hedef)

        klasor.mkdir(parents=True, exist_ok=True)
        gecici = hedef.with_name(hedef.name + ".tmp")
        gecici.unlink(missing_ok=True)          # yarıda kalmış eski deneme
        _kopyala(vt, gecici)
        denetim = _butunluk_denetimi(gecici)
        if denetim != "ok":
            return YedekSonucu("hata", sebep=f"bütünlük denetimi başarısız: {denetim}")
        os.replace(gecici, hedef)
        gecici = None

        notlar = _dondur(klasor)
        if ek_dizin is None:
            from .ayarlar import ayarlar
            ek_dizin = ayarlar().yedek_ek_dizini
        if ek_dizin:
            try:
                _ek_kopya(hedef, ek_dizin)
            except Exception as e:
                notlar.append(f"ek dizine kopyalanamadı ({ek_dizin}): {e}")
        return YedekSonucu("alindi", yol=hedef, sebep="; ".join(notlar) or None)
    except _Atla as e:
        return YedekSonucu("atlandi", sebep=str(e))
    except Exception as e:
        return YedekSonucu("hata", sebep=f"{type(e).__name__}: {e}")
    finally:
        if gecici is not None:
            with contextlib.suppress(OSError):
                gecici.unlink(missing_ok=True)


def son_yedek_tarihi(url=None) -> date | None:
    """Yedek klasöründeki en yeni (kalıba uyan) yedeğin günü. İstisna fırlatmaz."""
    try:
        yedekler = _yedekler(_yedek_klasoru(_veritabani_dosyasi(url)))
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
