"""Katman kuralları — `CLAUDE.md` "Geliştirme" bölümündeki iki kural, AST ile.

KURAL A — ALAN KATMANI SAF. `keepmoney/analiz.py`, `karar.py`, `fiyat.py`,
`zaman.py` şunları içe aktaramaz: `sqlalchemy`, `requests`, `fastapi`,
`aiogram` ve modeller (`keepmoney.models`; `from .models import X`,
`from . import models`, `from keepmoney import models` biçimleri dahil).
Fonksiyon içindeki geç içe aktarmalar da sayılır (`ast.walk`).

KURAL B — YÜZLER SORGU KURAMAZ. `keepmoney/cli.py`, `keepmoney/bot/` ve
`keepmoney/api/rotalar/` altında "sorgu kurmak" şu iki şeyden biridir:

  1. SQL yapı kurucusu çağrısı: `sqlalchemy`den gelen `select`, `insert`,
     `update`, `delete`, `text`, `exists`, `union`, `union_all` ya da
     `func.<herhangi>` çağrısı. Ad, dosyadaki `sqlalchemy` içe
     aktarmalarından çözülür (`from sqlalchemy import select`,
     `import sqlalchemy as sa` → `sa.select`); yani `router.delete(...)`
     gibi aynı adlı başka çağrılar SAYILMAZ.
  2. Oturum üzerinde sorgu yöntemi: alıcısı ne olursa olsun `.query(`,
     `.execute(`, `.scalar(`, `.scalars(` çağrısı. (Yüzlerde bu adlarla
     başka bir API kullanılmıyor; kullanılırsa yanlış pozitif olarak
     burada ayıklanmalı.)

  SAYILMAYANLAR (bilinçli): `db.get(Model, id)` (birincil anahtarla tek
  kayıt; `dict.get` ile ayırt edilemez), `db.add/delete/commit/refresh`
  (yazma, sorgu kurma değil), `sqlalchemy.inspect`, `db.connection()`.
  Zincirli `.filter/.where/.order_by/.count()` ayrı isabet değildir; zincirin
  başındaki `query(`/`select(` sayılır.

Bugünkü istisnalar aşağıdaki İZİN LİSTESİNDE, (dosya, fonksiyon) ile
anahtarlı ve beklenen İSABET SAYISIYLA. Satır numarası kullanılmaz: başka
değişikliklerle kayar. Liste yalnızca küçülmeli: bir kayıt artık hiçbir
isabete denk gelmiyorsa (ya da sayısı azaldıysa) test düşer — kaydı sil /
sayıyı düşür. Yeni bir yüz sorgusu gerekiyorsa önce kuralı servise taşımayı
dene (`keepmoney/servisler/`); olmuyorsa gerekçesiyle buraya ekle.
"""
from __future__ import annotations

import ast
import pathlib
import textwrap
from dataclasses import dataclass

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
PAKET = KOK / "keepmoney"

# ─────────────────────────── Kural A ───────────────────────────

ALAN_MODULLERI = ("analiz.py", "karar.py", "fiyat.py", "zaman.py")
YASAK_ICE_AKTARMALAR = ("sqlalchemy", "requests", "fastapi", "aiogram",
                        "keepmoney.models")


def _mutlak(modul: str | None, seviye: int, paket: str) -> str:
    """`from ..x import y`deki modül adını paket içinde mutlak ada çevirir."""
    if not seviye:
        return modul or ""
    taban = paket.split(".")
    taban = taban[:len(taban) - (seviye - 1)] if seviye > 1 else taban
    return ".".join([*taban, *([modul] if modul else [])])


def _yasak_mi(ad: str) -> str | None:
    for yasak in YASAK_ICE_AKTARMALAR:
        if ad == yasak or ad.startswith(yasak + "."):
            return yasak
    return None


def alan_ihlalleri(kaynak: str, dosya: str = "<kaynak>",
                   paket: str = "keepmoney") -> list[str]:
    """Kaynaktaki yasak içe aktarmalar: `"dosya:satır: ad"` listesi.

    `paket`, göreli içe aktarmaların çözüldüğü pakettir (alan modülleri
    `keepmoney/` doğrudan altında).
    """
    ihlaller = []
    for dugum in ast.walk(ast.parse(kaynak)):
        adaylar: list[str] = []
        if isinstance(dugum, ast.Import):
            adaylar = [a.name for a in dugum.names]
        elif isinstance(dugum, ast.ImportFrom):
            modul = _mutlak(dugum.module, dugum.level, paket)
            # `from keepmoney import models` → modül de, alt ad da aday.
            adaylar = [modul] + [f"{modul}.{a.name}" for a in dugum.names]
        for aday in adaylar:
            if _yasak_mi(aday):
                ihlaller.append(f"{dosya}:{dugum.lineno}: {aday}")
                break
    return ihlaller


@pytest.mark.parametrize("ad", ALAN_MODULLERI)
def test_alan_katmani_yasak_ice_aktarma_yapmaz(ad):
    yol = PAKET / ad
    assert yol.exists(), f"alan modülü bulunamadı: {yol}"
    ihlaller = alan_ihlalleri(yol.read_text(encoding="utf-8"),
                              dosya=f"keepmoney/{ad}")
    assert ihlaller == [], (
        "Alan katmanı saf olmalı (CLAUDE.md, Geliştirme) — yasak içe "
        "aktarma:\n" + "\n".join(ihlaller))


# ─────────────────────────── Kural B ───────────────────────────

SQL_KURUCULARI = frozenset({"select", "insert", "update", "delete", "text",
                            "exists", "union", "union_all", "func"})
OTURUM_SORGULARI = frozenset({"query", "execute", "scalar", "scalars"})


@dataclass(frozen=True)
class Isabet:
    fonksiyon: str   # iç içe tanımlar noktayla: `Sinif.yontem`, modül düzeyi `<modul>`
    satir: int
    ne: str          # `select`, `func.count`, `.query` ...


def _sqlalchemy_adlari(agac: ast.AST) -> dict[str, str]:
    """Yerel ad → `sqlalchemy...` tam adı (dosyanın her yerindeki içe aktarmalar)."""
    adlar: dict[str, str] = {}
    for d in ast.walk(agac):
        if isinstance(d, ast.Import):
            for a in d.names:
                if a.name.split(".")[0] == "sqlalchemy":
                    adlar[(a.asname or a.name).split(".")[0]] = (
                        a.name if a.asname else "sqlalchemy")
        elif isinstance(d, ast.ImportFrom) and not d.level and d.module \
                and d.module.split(".")[0] == "sqlalchemy":
            for a in d.names:
                adlar[a.asname or a.name] = f"{d.module}.{a.name}"
    return adlar


def _noktali(dugum: ast.AST) -> list[str] | None:
    parcalar = []
    while isinstance(dugum, ast.Attribute):
        parcalar.append(dugum.attr)
        dugum = dugum.value
    if isinstance(dugum, ast.Name):
        return [dugum.id, *reversed(parcalar)]
    return None


def sorgu_isabetleri(kaynak: str) -> list[Isabet]:
    """Kaynakta "sorgu kurma" sayılan çağrılar (tanım: belge dizgisi)."""
    agac = ast.parse(kaynak)
    sa_adlari = _sqlalchemy_adlari(agac)
    isabetler: list[Isabet] = []

    def gez(dugum: ast.AST, yigin: tuple[str, ...]) -> None:
        if isinstance(dugum, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            yigin = (*yigin, dugum.name)
        if isinstance(dugum, ast.Call):
            ne = _sorgu_mu(dugum.func, sa_adlari)
            if ne:
                isabetler.append(Isabet(".".join(yigin) or "<modul>",
                                        dugum.lineno, ne))
        for cocuk in ast.iter_child_nodes(dugum):
            gez(cocuk, yigin)

    gez(agac, ())
    return isabetler


def _sorgu_mu(hedef: ast.AST, sa_adlari: dict[str, str]) -> str | None:
    parcalar = _noktali(hedef)
    if parcalar and parcalar[0] in sa_adlari:
        tam = sa_adlari[parcalar[0]].split(".") + parcalar[1:]
        for i, p in enumerate(tam):
            if p in SQL_KURUCULARI:
                return ".".join(tam[i:])
    if isinstance(hedef, ast.Attribute) and hedef.attr in OTURUM_SORGULARI:
        return f".{hedef.attr}"
    return None


def _yuz_dosyalari() -> list[pathlib.Path]:
    dosyalar = [PAKET / "cli.py",
                *sorted((PAKET / "bot").rglob("*.py")),
                *sorted((PAKET / "api" / "rotalar").rglob("*.py"))]
    return [d for d in dosyalar if d.exists()]


@dataclass(frozen=True)
class Izin:
    dosya: str        # `keepmoney/` altından göreli, `/` ayraçlı
    fonksiyon: str
    sayi: int         # beklenen isabet sayısı — artarsa da azalırsa da düşer
    gerekce: str
    yol_haritasinda: bool   # docs/YOL_HARITASI.md §2'de biliniyor muydu


IZIN_LISTESI: tuple[Izin, ...] = (
    Izin("cli.py", "_kullanici", 1,
         "Hesap belirtilmemişse 'tek kullanıcı var mı' diye ilk iki kullanıcı "
         "okunuyor (`.query`). T1: kullanıcı servisine taşınabilir.",
         True),
    Izin("cli.py", "k_durum", 6,
         "`durum` komutunun sayımları: kaynak durumu dağılımı (`.query` + "
         "`func.count`) ve dört tablo sayımı (`.query`×4). T1: özet servisine "
         "taşınacak sayım sorguları.",
         True),
    Izin("bot/gonderici.py", "bekleyenleri_gonder", 2,
         "Telegram iletim kuyruğu: bekleyen uyarıların seçimi ve chat_id'lerin "
         "tek sorguda çözümü (`.query`×2).",
         True),
    Izin("bot/gonderici.py", "_sahiplen", 2,
         "Çoklu süreçte çift gönderimi önleyen tek koşullu atomik "
         "`UPDATE alerts ... WHERE` (`update` + `.execute`). Gönderici aslında "
         "yüz değil iletim döngüsü; kiralama servis/worker katmanına "
         "taşınabilir. YOL HARİTASINDA YOKTU.",
         False),
    Izin("api/rotalar/sistem.py", "saglik", 2,
         "Sağlık ucu veritabanına gerçekten dokunmak için `SELECT 1` atıyor "
         "(`text` + `.execute`); iş kuralı değil, bağlantı yoklaması. "
         "YOL HARİTASINDA YOKTU.",
         False),
    Izin("api/rotalar/sistem.py", "domain_sagligi", 1,
         "Domain sağlığı listesi (`.query`). T1: servise taşınabilir.",
         True),
    Izin("api/rotalar/sistem.py", "ozet", 1,
         "Toplam ürün sayımı (`.query(...).count()`). T1: tazelik özeti "
         "servisine taşınacak sayım.",
         True),
)


def _yuz_sayimlari() -> tuple[dict[tuple[str, str], list[Isabet]], list[str]]:
    sayim: dict[tuple[str, str], list[Isabet]] = {}
    for yol in _yuz_dosyalari():
        goreli = yol.relative_to(PAKET).as_posix()
        for i in sorgu_isabetleri(yol.read_text(encoding="utf-8")):
            sayim.setdefault((goreli, i.fonksiyon), []).append(i)
    return sayim, [d.relative_to(PAKET).as_posix() for d in _yuz_dosyalari()]


def test_yuzler_izin_listesi_disinda_sorgu_kurmaz():
    sayim, _ = _yuz_sayimlari()
    izinli = {(i.dosya, i.fonksiyon): i.sayi for i in IZIN_LISTESI}
    fazla = []
    for anahtar, isabetler in sorted(sayim.items()):
        if len(isabetler) > izinli.get(anahtar, 0):
            dosya, fonk = anahtar
            ayrinti = ", ".join(f"{i.ne} (satır {i.satir})" for i in isabetler)
            fazla.append(f"keepmoney/{dosya} · {fonk}: {len(isabetler)} isabet, "
                         f"izin {izinli.get(anahtar, 0)} — {ayrinti}")
    assert fazla == [], (
        "Yüzler (cli/bot/api.rotalar) sorgu kuramaz; kuralı "
        "keepmoney/servisler/ altına taşı (CLAUDE.md, Geliştirme):\n"
        + "\n".join(fazla))


def test_izin_listesi_bayat_kayit_tasimaz():
    """Liste yalnızca küçülür: sorgusu servise taşınmış kayıt silinmeli."""
    sayim, dosyalar = _yuz_sayimlari()
    bayat = []
    for izin in IZIN_LISTESI:
        assert izin.dosya in dosyalar, f"izin listesinde olmayan dosya: {izin.dosya}"
        bulunan = len(sayim.get((izin.dosya, izin.fonksiyon), []))
        if bulunan < izin.sayi:
            bayat.append(f"keepmoney/{izin.dosya} · {izin.fonksiyon}: izin "
                         f"{izin.sayi}, bulunan {bulunan} — kaydı küçült/sil")
    assert bayat == [], "İzin listesi bayat:\n" + "\n".join(bayat)


def test_izin_listesi_tekil_ve_gerekceli():
    anahtarlar = [(i.dosya, i.fonksiyon) for i in IZIN_LISTESI]
    assert len(anahtarlar) == len(set(anahtarlar))
    assert all(i.gerekce.strip() and i.sayi > 0 for i in IZIN_LISTESI)


def test_yuz_taramasi_bos_degil():
    """Tarama yolu kırılırsa (dosya taşındı) test sessizce yeşil kalmasın."""
    dosyalar = {d.relative_to(PAKET).as_posix() for d in _yuz_dosyalari()}
    assert "cli.py" in dosyalar
    assert any(d.startswith("bot/") for d in dosyalar)
    assert any(d.startswith("api/rotalar/") for d in dosyalar)


# ─────────────────────── testin testi ───────────────────────

def _k(metin: str) -> str:
    return textwrap.dedent(metin)


@pytest.mark.parametrize("kaynak, beklenen", [
    ("import sqlalchemy\n", "sqlalchemy"),
    ("import sqlalchemy.orm as orm\n", "sqlalchemy.orm"),
    ("from sqlalchemy import select\n", "sqlalchemy"),
    ("import requests\n", "requests"),
    ("from fastapi import Depends\n", "fastapi"),
    ("from aiogram.types import Message\n", "aiogram.types"),
    ("from .models import Watch\n", "keepmoney.models"),
    ("from . import models\n", "keepmoney.models"),
    ("from keepmoney import models\n", "keepmoney.models"),
    ("from keepmoney.models import Watch\n", "keepmoney.models"),
    ("def f():\n    import sqlalchemy\n", "sqlalchemy"),  # geç içe aktarma
])
def test_kural_a_yasak_ice_aktarmayi_yakalar(kaynak, beklenen):
    ihlaller = alan_ihlalleri(kaynak, dosya="keepmoney/zaman.py")
    assert len(ihlaller) == 1
    assert ihlaller[0].startswith("keepmoney/zaman.py:")
    assert beklenen in ihlaller[0]


def test_kural_a_temiz_kaynak_gecer():
    kaynak = _k("""
        from __future__ import annotations
        import statistics
        from datetime import date
        from .zaman import tr_gun
        from . import karar
        import requests_mock_degil_bu  # önek benzerliği yasak değil
        def f():
            from .fiyat import parse_tl
    """)
    assert alan_ihlalleri(kaynak) == []


@pytest.mark.parametrize("kaynak, ne", [
    ("from sqlalchemy import select\ndef f(db):\n    return db.scalars(select(A))\n",
     {"select", ".scalars"}),
    ("import sqlalchemy as sa\ndef f(db):\n    sa.select(A)\n", {"select"}),
    ("from sqlalchemy import func\ndef f():\n    func.count(A.id)\n", {"func.count"}),
    ("import sqlalchemy as sa\ndef f():\n    sa.func.max(A.id)\n", {"func.max"}),
    ("from sqlalchemy import update as guncelle\ndef f():\n    guncelle(A)\n",
     {"update"}),
    ("def f(db):\n    db.query(A).all()\n", {".query"}),
    ("def f(oturum):\n    oturum.execute(x)\n", {".execute"}),
    ("def f(db):\n    db.scalar(x)\n", {".scalar"}),
    ("def f():\n    from sqlalchemy import text\n    text('SELECT 1')\n", {"text"}),
])
def test_kural_b_yuzdeki_sorguyu_yakalar(kaynak, ne):
    isabetler = sorgu_isabetleri(kaynak)
    assert {i.ne for i in isabetler} == ne
    assert {i.fonksiyon for i in isabetler} == {"f"}


def test_kural_b_ic_ice_fonksiyon_adini_verir():
    kaynak = _k("""
        class Komut:
            def calis(self, db):
                async def ic():
                    db.query(A)
                return ic
        db.query(B)
    """)
    assert {(i.fonksiyon, i.ne) for i in sorgu_isabetleri(kaynak)} == {
        ("Komut.calis.ic", ".query"), ("<modul>", ".query")}


def test_kural_b_temiz_kaynak_gecer():
    kaynak = _k("""
        from fastapi import APIRouter
        from sqlalchemy import inspect
        from sqlalchemy.orm import Session
        router = APIRouter()

        @router.delete("/x")
        def sil(db: Session, d: dict):
            d.get("a")
            db.get(Model, 1)
            db.add(Model())
            db.delete(nesne)
            db.commit()
            inspect(nesne).identity
            servis.select(1)      # sqlalchemy'den değil
            update(1)             # içe aktarılmamış ad
            return servis.listele(db)
    """)
    assert sorgu_isabetleri(kaynak) == []
