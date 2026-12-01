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
#
# DOCKER KURULUMU (compose.yaml): `veritabani` host'a port açmadığı için bu
# betik oradan bağlanamaz. Konteynerin içindeki pg_restore kullanılır
# (önce api/tarayici/bot durdurulur):
#   docker compose stop api tarayici bot
#   docker compose exec -T veritabani pg_restore -U keepmoney -d keepmoney \
#       --clean --if-exists --no-owner --no-privileges --single-transaction < dosya.dump
#   docker compose start api tarayici bot

set -euo pipefail

KAYNAK="${1:?Kullanım: geri-yukle.sh <yedek-dosyası>}"
: "${KEEPMONEY_VERITABANI_URL:?KEEPMONEY_VERITABANI_URL tanımlı olmalı}"

[[ -f "$KAYNAK" ]] || { echo "Dosya yok: $KAYNAK" >&2; exit 1; }

echo "!! Bu işlem hedef veritabanının İÇERİĞİNİ DEĞİŞTİRİR:"
echo "   $KEEPMONEY_VERITABANI_URL"
if [[ "$KEEPMONEY_VERITABANI_URL" == sqlite* ]]; then
    # Dosya YERİNDE DEĞİŞTİRİLİYOR. Açık bağlantısı olan bir süreç (API,
    # tarayıcı, bot) eski dosyaya yazmaya devam edebilir, WAL/journal
    # dosyaları yeni veritabanıyla karışabilir — sonuç bozuk ya da sessizce
    # eksik veri. Önce durdurulmalılar; bu betik onları KAPATMAZ. Uyarı
    # onaydan ÖNCE basılır: onaydan sonra söylemek geç olur.
    echo "!! SQLite: API, tarayıcı ve bot süreçleri ÇALIŞIYORSA ÖNCE DURDUR"
    echo "   (Windows: dur.bat · macOS: dur.command · elle başlatıldıysa pencereleri kapat)."
    echo "   Çalışırken geri yüklemek veritabanını bozabilir."
fi
# ONAYSIZ=1 yalnızca otomatik (betikli) tatbikat içindir; etkileşimli
# onayı atlar. Depoda bu betiği koşan bir test YOK — tatbikat elle yapılır.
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
    mv "$GECICI" "$HEDEF"
else
    PG_URL="$(python3 -c "import os,re; print(re.sub(r'^postgresql\+\w+://','postgresql://',os.environ['KEEPMONEY_VERITABANI_URL']))")"
    # --clean --if-exists: mevcut nesneleri düşürüp yeniden kurar.
    # --single-transaction: hepsi ya da hiçbiri. Onsuz yarıda kesilen bir
    # geri yükleme (bozuk döküm, bağlantı kopması) tabloları düşürülmüş ama
    # yeniden doldurulmamış bir veritabanı bırakır.
    pg_restore --clean --if-exists --no-owner --no-privileges \
               --single-transaction \
               --dbname="$PG_URL" "$KAYNAK"
fi

echo "Geri yüklendi. Şema sürümünü doğrula:  alembic current"
