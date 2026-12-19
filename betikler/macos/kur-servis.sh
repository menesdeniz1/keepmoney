#!/bin/bash
# ===================================================================
#  KeepMoney'i macOS'ta 7/24 calisan bir servis yapar (launchd)
# ===================================================================
#
#  NEDEN launchd, Docker degil:
#    • 8 GB M1'de Docker Desktop tek basina ~2 GB yiyor; ustune chromium
#      (istek basina ~250 MB) eklenince makine surunur.
#    • launchd, macOS'un kendi servis yoneticisi: acilista baslatir,
#      surec olurse YENIDEN BASLATIR, log dosyasi tutar.
#    • Tek kullanicilik kurulumda Postgres'e gerek yok; SQLite yeterli
#      ve yedegi TEK DOSYA (bkz. docs/CALISTIRMA.md).
#
#  UC AYRI SERVIS, cunku ariza modlari farkli (bkz. compose.yaml):
#    api      → web arayuzu
#    tarayici → fiyat okuma dongusu (asil is)
#    bot      → Telegram (token varsa)
#
#  KULLANIM
#    ./betikler/macos/kur-servis.sh              kur ve baslat
#    ./betikler/macos/kur-servis.sh --kaldir     durdur ve kaldir
#    ./betikler/macos/kur-servis.sh --durum      calisiyor mu
#    ./betikler/macos/kur-servis.sh --kuru DIZIN HICBIR SEY KURMAZ: plist'leri
#                                                DIZIN'e yazar, calistiracagi
#                                                launchctl komutlarini basar
# ===================================================================
set -euo pipefail

KOK="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$KOK/.venv/bin/python"
LOG="$KOK/data/loglar"
PLIST_DIZIN="$HOME/Library/LaunchAgents"
ONEK="com.keepmoney"
ALAN="gui/$(id -u)"
KURU=""

servisler=(api tarayici bot)
# `yedek` de kaldirilmali ama servis degil, zamanlanmis is.
kaldirilacaklar=(api tarayici bot yedek)

kullanim() { sed -n '2,25p' "$0"; exit 1; }

# launchctl'i KURU kipte calistirmaz, yalnizca ne yapacagini basar.
lc() {
  if [ -n "$KURU" ]; then
    echo "  [kuru] launchctl $*"
  else
    launchctl "$@"
  fi
}

# Is yukluyse kaldirir ve GERCEKTEN inene kadar bekler. `bootout` hemen
# donuyor ama is arkada iniyor; hemen ardindan gelen `bootstrap` o zaman
# "Bootstrap failed: 5: Input/output error" verir.
indir() {
  local etiket="$ALAN/$ONEK.$1"
  if [ -n "$KURU" ]; then lc bootout "$etiket"; return 0; fi
  launchctl bootout "$etiket" 2>/dev/null || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    launchctl print "$etiket" >/dev/null 2>&1 || return 0
    sleep 0.5
  done
}

# `.env` degerini uygulamanin okudugu gibi okur (kurulum.py env_degeri):
# cevreleyen tirnaklar atilir, tirnaksizsa satir ici ` #` yorumu atilir.
# BOSLUK SILINMEZ: iCloud yolu ("Mobile Documents") bosluk icerir.
# `.env` kabuga SOURCE EDILMIYOR: icinde `KeepMoney <noreply@...>` gibi
# degerler var ve `<` kabukta yonlendirmedir.
env_oku() {
  local satir ham
  satir=$(grep -E "^[[:space:]]*$1[[:space:]]*=" "$KOK/.env" 2>/dev/null | tail -1 || true)
  [ -n "$satir" ] || return 0
  ham="${satir#*=}"
  ham="${ham#"${ham%%[![:space:]]*}"}"
  ham="${ham%"${ham##*[![:space:]]}"}"
  if [ ${#ham} -ge 2 ] && { [[ "$ham" == \"*\" ]] || [[ "$ham" == \'*\' ]]; }; then
    ham="${ham:1:${#ham}-2}"
  else
    ham="${ham%% #*}"
    ham="${ham%"${ham##*[![:space:]]}"}"
  fi
  printf '%s' "$ham"
}

# plist icine yazilan her deger XML'e kacirilir (yolda `&` olabilir).
xml() { local s="${1//&/&amp;}"; s="${s//</&lt;}"; printf '%s' "${s//>/&gt;}"; }

durum() {
  local s satir pid cikis
  for s in "${kaldirilacaklar[@]}"; do
    # `grep -q` borunun ortasinda erken cikar; `pipefail` ile launchctl'in
    # SIGPIPE'i "kurulu degil" diye okunurdu. Tam etiket eslesmesi awk ile.
    satir=$(launchctl list | awk -v e="$ONEK.$s" '$3 == e')
    if [ -n "$satir" ]; then
      pid=$(echo "$satir" | awk '{print $1}')
      cikis=$(echo "$satir" | awk '{print $2}')
      if [ "$pid" != "-" ]; then
        echo "  $s: CALISIYOR (pid $pid)"
      elif [ "$s" = "yedek" ]; then
        echo "  $s: zamanli (her gece 03:30; son cikis kodu $cikis) — log: $LOG/$s.log"
      else
        echo "  $s: DURMUS (son cikis kodu $cikis) — log: $LOG/$s.log"
      fi
    else
      echo "  $s: kurulu degil"
    fi
  done
}

kaldir() {
  for s in "${kaldirilacaklar[@]}"; do
    indir "$s"
    rm -f "$PLIST_DIZIN/$ONEK.$s.plist"
  done
  echo "Servisler kaldirildi. (Veritabani ve loglar DURUYOR.)"
}

case "${1:-}" in
  --kaldir) kaldir; exit 0 ;;
  --durum)  durum;  exit 0 ;;
  --kuru)
    [ -n "${2:-}" ] || kullanim
    mkdir -p "$2"
    KURU=1
    PLIST_DIZIN="$(cd "$2" && pwd)"
    echo "KURU CALISMA: hicbir sey kurulmuyor; plist'ler → $PLIST_DIZIN"
    ;;
  --help|-h) kullanim ;;
  "") : ;;
  *) kullanim ;;
esac

# ── Onkosullar ────────────────────────────────────────────────────
[ -x "$PY" ] || { echo "HATA: $PY yok. Once kur.command calistir."; exit 1; }
if [ -n "$KURU" ]; then
  # dogrula canli veritabanina baglanir; kuru kipte dokunulmuyor.
  echo "  [kuru] \"$PY\" \"$KOK/betikler/kurulum.py\" dogrula   (atlandi)"
else
  "$PY" "$KOK/betikler/kurulum.py" dogrula || {
    echo
    echo "Ortam eksik; servis kurulmadi. Yukaridaki cozumleri uygula."
    exit 1
  }
fi

# basla.command ile acilmis surecler calisirken servis kurmak: launchd'nin
# api'si 8000'i alamayip 30 sn'de bir yeniden dener, tarayici ise IKINCI
# bir tarama dongusu olarak ayni siteleri iki kat sorgular. Kurulmaz.
cakisma=""
if [ -f "$KOK/data/calisan.json" ]; then
  canli=$("$PY" - "$KOK/data/calisan.json" <<'PY' 2>/dev/null || true
import json, os, sys
try:
    kayit = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
for s in kayit.get("surecler", []):
    try:
        os.kill(int(s["pid"]), 0)
        print(f"{s['ad']}={s['pid']}", end=" ")
    except Exception:
        pass
PY
)
  [ -z "$canli" ] || cakisma="basla.command surecleri calisiyor (${canli% })"
fi
if ! launchctl print "$ALAN/$ONEK.api" >/dev/null 2>&1; then
  tutan=$(lsof -nP -iTCP:8000 -sTCP:LISTEN 2>/dev/null | awk 'NR==2{print $1" pid "$2}' || true)
  [ -z "$tutan" ] || cakisma="${cakisma:+$cakisma; }8000 portu dolu ($tutan)"
fi
if [ -n "$cakisma" ]; then
  echo "UYARI: $cakisma."
  echo "       Once dur.command calistir (ya da .venv/bin/python betikler/kurulum.py dur)."
  [ -n "$KURU" ] || exit 1
fi

[ -n "$KURU" ] || mkdir -p "$LOG" "$PLIST_DIZIN"

# `.env` icinde KEEPMONEY_DINLEME varsa onu kullan (telefondan erisim).
HOST=$(env_oku KEEPMONEY_DINLEME)
HOST=${HOST:-127.0.0.1}
echo "API dinleme adresi: $HOST"

# Telegram token'i yoksa bot servisi kurulmaz — token olmadan surekli
# yeniden baslayip log doldururdu. Deger degiskene alinmaz, yalnizca
# bos olup olmadigina bakilir.
if [ -z "$(env_oku KEEPMONEY_TELEGRAM_BOT_TOKEN | head -c1)" ]; then
  echo "Telegram token'i yok → bot servisi ATLANIYOR (.env'e yazip tekrar calistir)."
  servisler=(api tarayici)
  # Onceki kurulumdan kalan bot isi tokensiz cokme dongusune girmesin.
  indir bot
  [ -n "$KURU" ] || rm -f "$PLIST_DIZIN/$ONEK.bot.plist"
fi

# launchd'nin PATH'i /usr/bin:/bin:/usr/sbin:/sbin. Venv onde: yedekle.sh'in
# `python3`'u venv'inki olsun (Komut Satiri Araclari kurulu degilse
# /usr/bin/python3 bir kurulum penceresi acip basarisiz olur).
YOL="$KOK/.venv/bin:/usr/bin:/bin:/usr/sbin:/sbin"

# Kullanim: plist_yaz AD EK_XML ARGUMAN...
# Argumanlar DIZI olarak gelir: kok yolunda bosluk olsa da bolunmez.
plist_yaz() {
  local ad="$1" ek="$2"; shift 2
  local parca argumanlar=""
  for parca in "$@"; do
    argumanlar+="    <string>$(xml "$parca")</string>"$'\n'
  done
  local zaman
  if [ "$ad" = yedek ]; then
    zaman='  <!-- Her gece 03:30. KeepAlive YOK: bu tek seferlik bir is, servis degil. -->
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>30</integer></dict>'
  else
    zaman='  <key>RunAtLoad</key><true/>
  <!-- Surec olurse yeniden baslat. Asil sebep bu: elektrik kesintisi,
       cokme ya da ag hatasi sonrasi sistem kendi kendine toparlasin. -->
  <key>KeepAlive</key><true/>
  <!-- Cokme dongusune girerse saniyede bir yeniden baslatmasin. -->
  <key>ThrottleInterval</key><integer>30</integer>'
  fi
  cat > "$PLIST_DIZIN/$ONEK.$ad.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$ONEK.$ad</string>

  <!-- Komut, kabuk YOLUYLA degil dogrudan calistirilir. -->
  <key>ProgramArguments</key>
  <array>
${argumanlar}  </array>

  <!-- Calisma dizini SART: .env ve sqlite:///./data/... buna gore okunur. -->
  <key>WorkingDirectory</key><string>$(xml "$KOK")</string>

  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>$(xml "$YOL")</string>
$ek  </dict>

  <key>StandardOutPath</key><string>$(xml "$LOG/$ad.log")</string>
  <key>StandardErrorPath</key><string>$(xml "$LOG/$ad.log")</string>
$zaman
</dict>
</plist>
PLIST
  plutil -lint -s "$PLIST_DIZIN/$ONEK.$ad.plist" >/dev/null \
    || { echo "HATA: $ONEK.$ad.plist gecersiz"; exit 1; }
}

# Komutlar kurulum.py komut_basla ile AYNI (basla.command'in actigi).
for s in "${servisler[@]}"; do
  case "$s" in
    api)      arg=("$PY" -m uvicorn keepmoney.api.app:app --host "$HOST" --port 8000) ;;
    tarayici) arg=("$PY" -m keepmoney.zamanlayici) ;;
    bot)      arg=("$PY" -m keepmoney.bot) ;;
  esac
  plist_yaz "$s" "" "${arg[@]}"
  indir "$s"
  lc bootstrap "$ALAN" "$PLIST_DIZIN/$ONEK.$s.plist"
  echo "  $s kuruldu"
done

# ── Gunluk yedek (03:30) ──────────────────────────────────────────
#
# Bu urunde asil deger FIYAT GECMISIDIR ve yeniden uretilemez: kod
# kaybolursa yazilir, Mac kaybolursa yenisi alinir, iki yillik fiyat
# hafizasi kaybolursa geri getirmenin yolu YOKTUR.
DB_URL=$(env_oku KEEPMONEY_VERITABANI_URL)
DB_URL=${DB_URL:-sqlite:///./data/keepmoney.sqlite}
YEDEK_DIZIN=$(env_oku KEEPMONEY_YEDEK_DIZIN)
YEDEK_DIZIN=${YEDEK_DIZIN:-$KOK/yedekler}
# plist'te `~` acilmaz.
case "$YEDEK_DIZIN" in "~"|"~/"*) YEDEK_DIZIN="$HOME${YEDEK_DIZIN#\~}" ;; esac

plist_yaz yedek \
"    <key>KEEPMONEY_VERITABANI_URL</key><string>$(xml "$DB_URL")</string>
    <key>YEDEK_DIZIN</key><string>$(xml "$YEDEK_DIZIN")</string>
" "$KOK/betikler/yedekle.sh"
indir yedek
lc bootstrap "$ALAN" "$PLIST_DIZIN/$ONEK.yedek.plist"
echo "  yedek kuruldu (her gece 03:30 → $YEDEK_DIZIN)"

if [ -n "$KURU" ]; then
  echo
  echo "KURU CALISMA bitti. Yazilan plist'ler:"
  ls -1 "$PLIST_DIZIN"/"$ONEK".*.plist
  exit 0
fi

echo
echo "Durum:"
sleep 2
durum

cat <<SON

Loglar: $LOG/
Durdurmak icin:  $0 --kaldir

SIRADAKI ADIM — MAC UYUMASIN:
  Sistem Ayarlari > Kilit Ekrani > "Ekran kapaliyken uyut" = Asla
  ve/veya:  sudo pmset -a sleep 0 disksleep 0
  Mac uyursa tarama DURUR; kapak kapaliyken calismasi icin guc kablosu
  takili olmali.
SON
