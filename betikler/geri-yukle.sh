#!/usr/bin/env bash
#
# Yedekten geri yükleme.
#
# BU BETİK DÜZENLİ OLARAK DENENMELİDİR. Denenmemiş bir geri yükleme
# prosedürü, felaket anında ilk kez denenen prosedürdür — ve o an öğrenmek
# için en kötü andır. Ayda bir boş bir veritabanına geri yükleyip satır
# sayılarına bak.
#
#   ./betikler/geri-yukle.sh yedekler/keepmoney-20260815-033000.dump

set -euo pipefail

KAYNAK="${1:?Kullanım: geri-yukle.sh <yedek-dosyası>}"
: "${KEEPMONEY_VERITABANI_URL:?KEEPMONEY_VERITABANI_URL tanımlı olmalı}"

[[ -f "$KAYNAK" ]] || { echo "Dosya yok: $KAYNAK" >&2; exit 1; }

KOK="$(cd "$(dirname "$0")/.." && pwd)"

# ── SQLite: çalışan KeepMoney süreci varken geri yükleme YAPILMAZ ─────────
#
# Veritabanı WAL kipinde (keepmoney/db.py). Açık bir bağlantı varken dosyayı
# değiştirmek iki yoldan yanlış veri üretir: (1) çalışan süreç eski dosyaya
# yazmaya devam eder, (2) hedefin yanında kalan `-wal` geri yüklenen dosyaya
# UYGULANIR — yedekte olmayan satırlar sessizce geri gelir, integrity_check
# yine "ok" der (ölçüldü). Süreçler projenin MEVCUT iki yoluyla aranır:
#   • basla.command → data/calisan.json (betikler/kurulum.py, dur.command'ın
#     okuduğu kayıt) + API /saglik yoklaması
#   • betikler/macos/kur-servis.sh → launchd işleri com.keepmoney.*
calisan_surecler() {
    python3 - "$KOK" <<'PY' || true
import pathlib
import sys

kok = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(kok / "betikler"))
import kurulum  # noqa: E402 — yalnızca stdlib import eder

kayit = kurulum.kayit_oku(kok)
if kayit and kurulum.kayit_gecerli_mi(kayit.get("acilis", 0.0),
                                      kurulum.acilis_ani()):
    for s in kayit.get("surecler", []):
        pid = int(s.get("pid", 0))
        if kurulum.surec_yasiyor_mu(pid, s.get("imaj", "")):
            print(f"   {s.get('ad', '?')}  pid={pid}  (basla.command)")
if kurulum.saglik_yanit_verdi_mi():
    print(f"   API {kurulum.SAGLIK_URL} cevap veriyor")
PY
    if command -v launchctl >/dev/null 2>&1; then
        launchctl list 2>/dev/null | awk '
            $3 ~ /^com\.keepmoney\.(api|tarayici|bot)$/ && $1 != "-" {
                printf "   %s  pid=%s  (launchd servisi)\n", $3, $1 }' || true
    fi
}

if [[ "$KEEPMONEY_VERITABANI_URL" == sqlite* ]]; then
    CALISAN="$(calisan_surecler)"
    if [[ -n "$CALISAN" ]]; then
        echo "KeepMoney hâlâ çalışıyor — geri yükleme YAPILMADI:" >&2
        echo "$CALISAN" >&2
        echo "Önce durdur:  dur.command  ya da  ./betikler/macos/kur-servis.sh --kaldir" >&2
        exit 1
    fi
fi

echo "!! Bu işlem hedef veritabanının İÇERİĞİNİ DEĞİŞTİRİR:"
echo "   $KEEPMONEY_VERITABANI_URL"
# ONAYSIZ=1 yalnızca otomatik tatbikat içindir (bkz. testler).
if [[ "${ONAYSIZ:-}" != "1" ]]; then
    read -r -p "Devam etmek için 'evet' yaz: " onay
    [[ "$onay" == "evet" ]] || { echo "İptal edildi."; exit 1; }
fi

if [[ "$KEEPMONEY_VERITABANI_URL" == sqlite* ]]; then
    HEDEF="${KEEPMONEY_VERITABANI_URL#sqlite:///}"
    GECICI="$(mktemp)"
    if [[ "$KAYNAK" == *.gz ]]; then
        gunzip -c "$KAYNAK" > "$GECICI"
    else
        cp "$KAYNAK" "$GECICI"
    fi

    # Bütünlük kontrolü geri yüklemeden ÖNCE yapılır: bozuk bir yedekle
    # çalışan veritabanının üzerine yazmak, tek felaketi ikiye çıkarır.
    python3 - "$GECICI" <<'PY' || { echo "Yedek bozuk — geri yükleme YAPILMADI." >&2; rm -f "$GECICI"; exit 1; }
import sqlite3
import sys

with sqlite3.connect(sys.argv[1]) as b:
    sonuc = b.execute("PRAGMA integrity_check").fetchone()[0]
sys.exit(0 if sonuc == "ok" else 1)
PY

    mkdir -p "$(dirname "$HEDEF")"

    # Üzerine yazmadan önce MEVCUT veritabanının güvenlik kopyası: yanlış
    # yedeği seçmek, geri yüklemenin kendisini felakete çevirmesin. SQLite
    # yedek API'si kullanılıyor, `cp` değil: çökmeden kalan `-wal` içindeki
    # commit edilmiş veri ancak böyle kopyaya girer. Dosya bozuksa (geri
    # yükleme sebebi tam da bu olabilir) API düşer; o zaman ham dosyalar
    # olduğu gibi kopyalanır — hiçbir şey kopyalanmadan silinmez.
    if [[ -f "$HEDEF" ]]; then
        ONCEKI="$HEDEF.geri-yukleme-oncesi-$(date +%Y%m%d-%H%M%S)"
        if python3 - "$HEDEF" "$ONCEKI" 2>/dev/null <<'PY'
import sqlite3
import sys

kaynak = sqlite3.connect(sys.argv[1])
hedef = sqlite3.connect(sys.argv[2])
try:
    kaynak.backup(hedef)
    ok = hedef.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
finally:
    hedef.close()
    kaynak.close()
sys.exit(0 if ok else 1)
PY
        then
            echo "Mevcut veritabanının kopyası: $ONCEKI"
        else
            rm -f "$ONCEKI"
            mkdir -p "$ONCEKI.ham"
            for dosya in "$HEDEF" "$HEDEF-wal" "$HEDEF-shm"; do
                [[ -f "$dosya" ]] && cp -p "$dosya" "$ONCEKI.ham/"
            done
            echo "Mevcut veritabanı okunamadı; ham dosyalar kopyalandı: $ONCEKI.ham/"
        fi
    fi

    # Bayat WAL/SHM geri yüklenen dosyaya UYGULANMASIN (bkz. yukarıdaki not).
    # İçlerindeki commit edilmiş veri güvenlik kopyasına girdi.
    rm -f "$HEDEF-wal" "$HEDEF-shm"
    mv "$GECICI" "$HEDEF"
else
    PG_URL="$(python3 -c "import os,re; print(re.sub(r'^postgresql\+\w+://','postgresql://',os.environ['KEEPMONEY_VERITABANI_URL']))")"
    # --clean --if-exists: mevcut nesneleri düşürüp yeniden kurar.
    pg_restore --clean --if-exists --no-owner --no-privileges \
               --dbname="$PG_URL" "$KAYNAK"
fi

echo "Geri yüklendi. Şema sürümünü doğrula:  alembic current"
