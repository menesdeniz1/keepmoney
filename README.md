# KeepMoney

Personal price-tracking application with a web dashboard, Telegram integration,
price history, and multi-item budget alerts. Built with Python/FastAPI,
React/TypeScript, SQL databases, and Docker. Setup documentation below is in Turkish.

## English summary

KeepMoney tracks product prices on Turkish online stores, keeps a price history per product, and alerts when a single item hits its target or when a set of items (for example the parts of a PC build) fits a total budget. A web dashboard, a Telegram bot and a command-line tool all call the same service layer. A background worker fetches product pages, extracts and validates prices, and generates alerts.

**Status:** personal project that runs locally or with Docker Compose; it is not offered as a hosted service. Store selectors are tested against saved pages and were checked with one-off runs on real product links (see [`docs/DEVIR.md`](docs/DEVIR.md)). Code, comments, tests and docs are in Turkish on purpose; this section is the English overview.

**Key features**

- Price context for each product: 90-day low and median, all-time low, trend, and a fake-discount check (a price raised before a "sale").
- Set and budget tracking: alerts when the combined price of a set's members falls under a target budget, even if no single item has hit its own target.
- Several sources per product, cheapest one wins; candidate sources are suggested from a price aggregator and the user picks.
- A guard layer that re-reads suspicious prices before writing them and suppresses alerts on sparse data.
- Per-host throttling with exponential back-off, `robots.txt` checks, and a stop on bot walls instead of bypassing them.

**Tech stack:** Python 3.12+, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, requests and Playwright for fetching, BeautifulSoup/lxml, aiogram 3 (Telegram), structlog and Prometheus metrics; React 19, TypeScript, Vite, TanStack Query, Recharts and Tailwind 4 in `arayuz/`; SQLite for development, PostgreSQL and Caddy in Docker Compose. MIT licence.

**Architecture**

- Pure domain layer (`keepmoney/analiz.py`, `karar.py`, `fiyat.py`, `zaman.py`): no database, network or framework imports. `tests/test_katmanlar.py` enforces this by parsing imports with `ast`.
- Service layer (`keepmoney/servisler/`): every business rule lives here; the API routes (`keepmoney/api/`), the bot (`keepmoney/bot/`) and the CLI (`keepmoney/cli.py`) stay thin.
- Fetch pipeline: `worker.py` and `uyari_uretimi.py` run fetch, extract, validate, store and alert; `cekici.py` tries requests and falls back to Playwright; `ayikla.py` extracts prices in trust order (JSON-LD, site selector, meta tags, regex) using per-site rules in `keepmoney/siteler/*.yaml`.
- SSRF protection (`keepmoney/aglar.py`): only http/https, every resolved IP of the host must be public (private, loopback, link-local, CGNAT, NAT64 and IPv4-in-IPv6 forms are rejected), parser-differential URLs are refused, and each redirect hop is re-checked, in requests and inside Playwright through a request filter.
- Schema changes go through Alembic migrations in `migrations/`; tests check for a single migration head.
- 84 decision records with their reasons in [`docs/MIMARI.md`](docs/MIMARI.md).

**Build, run and test** (details in Turkish below and in [`docs/CALISTIRMA.md`](docs/CALISTIRMA.md))

```bash
pip install -r requirements.txt
cp .env.example .env && mkdir -p data && alembic upgrade head
uvicorn keepmoney.api.app:app --reload     # API on :8000
python -m keepmoney.zamanlayici            # price-fetching worker
pytest -q && ruff check .                  # backend tests and lint
cd arayuz && npm ci && npm run lint && npm test && npm run build   # frontend
docker compose up -d                       # full stack: Postgres, migrations, API, Caddy, worker, bot
```

**Verification:** GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs pytest on Linux and Windows and ruff on Linux, Playwright fetcher tests, browser end-to-end tests of the dashboard, and frontend lint, type check, Vitest, build and `npm audit` on every pull request. Pushes to `main` also run the suite against PostgreSQL with an upgrade/downgrade migration round trip, a Docker image check, and a full Docker Compose stack check. Tests use saved HTML pages and a fake fetcher, so they do not prove that a store still serves the same HTML today; `betikler/kaynak_dene.py` measures that against real links.

**Authorship:** written by Mücahid Enes Deniz by directing AI coding agents (Claude Code); most commits carry a `Co-Authored-By: Claude` trailer. He set the requirements and the design decisions, and merged the work through pull requests.

## Türkçe proje kılavuzu

**Kişisel fiyat ve bütçe takibi.** Ürünlerin fiyat geçmişini ve birden fazla
ürünün toplam hedef bütçesini izlemek için geliştirilen kişisel bir proje.

> Durum: **portföyde korunan pasif proje** (CI kapsamı ve uyarılar için
> yukarıdaki İngilizce özete bakın).
> **Henüz canlıda çalışmadı** — site seçicileri yalnızca tek seferlik bir
> gerçek link denemesiyle sınandı (sonuçlar: [`docs/DEVIR.md`](docs/DEVIR.md) §2).
> Seçici doğrulamasını
> [`betikler/kaynak_dene.py`](betikler/kaynak_dene.py) tek komuta indiriyor.
> **Projeye yeni bakıyorsan buradan başla:** [`docs/DEVIR.md`](docs/DEVIR.md)
> — durum, sıradaki iş, gerçek denemelerde yakalanmış tuzaklar.
>
> Kurulum ve canlıya alma: [`docs/CALISTIRMA.md`](docs/CALISTIRMA.md) ·
> kararların gerekçesi: [`docs/MIMARI.md`](docs/MIMARI.md) (81 karar kaydı)

---

## Ne yapar

| | |
|---|---|
| 🔗 **Herhangi bir link** | Sadece katalogdaki ürünler değil — küçük mağazanın linkini de yapıştır, izlemeye alsın. Okunabilmesi sitenin HTML'ine ve bot korumasına bağlı; kuralı olmayan sitede genel ayıklayıcı denenir |
| 📊 **Fiyat hafızası** | 90 günün dibi, medyanı, tüm zamanların dibi — "bu fiyat gerçekten iyi mi?" |
| 🎭 **Sahte indirim dedektörü** | Önce şişirilip sonra "indirilen" fiyatı yakalar |
| 📦 **Set / bütçe takibi** | "PC toplamam 84.000'in altına insin" — parçalar tek tek hedefte olmasa bile **toplam** yakalanır |
| 🛒 **Çoklu kaynak** | Aynı ürünü N mağazadan izler, **en ucuzunu** bildirir. Toplayıcıda arayıp adayları önerir — seçimi sen yaparsın |
| 🏪 **Pazar derinliği** | "14 satıcı · 2.si 41.500" — tek satıcının aykırı ucuz fiyatını yakalar; fiyat geçmişi olmayan üründe tek uyarı işareti |
| 📱 **İki yüz, tek beyin** | Web dashboard + Telegram botu — ikisi de aynı veriye bakar, birinden değiştirdiğin diğerinde görünür |

**Projenin odak noktası set/bütçe takibi:** tek ürün alarmının yanında
birden fazla ürünün toplam maliyetini hedef bütçeye göre izlemek.

---

## Neden bu proje var

İki öncül proje vardı ve ikisi de yarısını çözüyordu:

- **`tracker`** — Tek kullanıcı odaklı Telegram fiyat takip botu; web arayüzü yok.
- **`setprice`** — Web uygulaması. Güzel dashboard, çok kullanıcı, AI karar motoru. Ama şeması ölçeklenmiyor ve koruma katmanı zayıf.

KeepMoney, bu iki öncül projedeki ihtiyaçlardan hareketle çok kullanıcılı
bir veri modeli ve ortak web/Telegram akışları geliştirir.

Ayrıntılı gerekçe: [`docs/MIMARI.md`](docs/MIMARI.md)

---

## Kurulum

**Adım adım kurulum, test ve canlıya alma:
[`docs/CALISTIRMA.md`](docs/CALISTIRMA.md).** Aşağısı özet.

**Gereksinimler:** Python 3.12+, Node 22+ (arayüz derlemesi için), Docker
isteğe bağlı.

### Windows'ta çift tıkla

| Dosya | Ne yapar |
|---|---|
| **`kur.bat`** | Sanal ortam, paketler, **playwright + chromium**, `.env` + JWT anahtarı, şema, arayüz derlemesi — sonra doğrular |
| **`basla.bat`** | Ortamı kontrol eder, API + tarama worker'ını ayrı pencerelerde açar (token varsa botu da açar), tarayıcıyı açar |
| **`dur.bat`** | Başlatılan süreçleri (API, worker, varsa bot) kapatır |

İlk sefer `kur.bat`, sonrasında `basla.bat`. Ortamda bir eksik varsa
`basla.bat` **başlatmaz** ve ne yapılacağını söyler: eksik ortamla açılan
worker sessizce hiçbir fiyat okumaz.

### Yerelde, elle (~5 dakika)

```bash
git clone https://github.com/menesdeniz1/keepmoney && cd keepmoney
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install playwright && playwright install chromium   # `render: true` isteyen siteler onsuz okunamaz

cp .env.example .env                          # JWT anahtarını doldur (aşağıda)
mkdir -p data && alembic upgrade head         # şemayı kur
pytest                                        # test paketini çalıştır
```

Aşağıdaki dört komut sürekli çalışır — her birini **ayrı bir terminalde**
(sanal ortam etkinken, depo kökünden) başlat:

```bash
uvicorn keepmoney.api.app:app --reload        # 1) API      :8000
python -m keepmoney.zamanlayici               # 2) tarayıcı  (fiyatları BU çeker)
python -m keepmoney.bot                       # 3) bot (token varsa)
cd arayuz && npm install && npm run dev       # 4) arayüz   :5173
```

API dokümanı: http://localhost:8000/docs — yalnızca bu yerel `uvicorn`
çalıştırmasında. Docker/üretimde kapalıdır (vekil bu yollara 404 döner,
uygulama da `KEEPMONEY_ORTAM=uretim`de belgeleri kapatır).

Üretimdeki gibi tek adresten sunmak için arayüzü derle — API `statik/`
dizinini aynı kaynaktan sunar:

```bash
cd arayuz && npm run build && rm -rf ../statik && cp -r dist ../statik
```

### Docker ile (önerilen)

```bash
cp .env.example .env    # zorunlu: POSTGRES_PAROLA, KEEPMONEY_JWT_GIZLI_ANAHTAR, KEEPMONEY_ALAN_ADI (yerel deneme için `localhost`)
docker compose up -d    # servisler: veritabani, gocler, api, vekil (Caddy), tarayici, bot
```

Üretimde `KEEPMONEY_JWT_GIZLI_ANAHTAR` ZORUNLUDUR (yoksa uygulama açılmaz).
Elle yazma, üret: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
Uygulama ayarları `KEEPMONEY_` önekli ortam değişkenleriyle verilir — bkz.
[`keepmoney/ayarlar.py`](keepmoney/ayarlar.py); yalnızca betiklerin ve
compose'un okuduğu değişkenler `.env.example`ın sonunda ayrıca listeli.

### ⚠️ Canlıya çıkmadan önce: seçici doğrulaması

Testler kayıtlı HTML'e karşı koşar — "ayıklayıcı doğru mu" sorusunu
cevaplar, "site bugün hâlâ bu HTML'i mi veriyor" sorusunu **cevaplamaz**.
Bunu ölçen araç repoda:

```bash
python betikler/kaynak_dene.py --dosya linkler.txt --html-kaydet hata_html/
```

Site başına 5-10 gerçek ürün linki ver; araç okuma oranını, fiyatın hangi
yöntemle bulunduğunu ve kırık siteleri raporlar. Ayrıntı:
[`docs/CALISTIRMA.md` §3](docs/CALISTIRMA.md).

---

## Komut satırı (arayüzü açmadan / Claude ile kullanım)

Web ve Telegram'ın yanında üçüncü bir yüz: aynı servis katmanını çağıran ince
bir komut satırı arayüzü. Paneli açmadan terminalden, ya da terminal
kullanabilen bir kodlama asistanına ("birikenleri analiz et", "şu linki ekle",
"fiyatları şimdi kontrol et") iş yaptırmak için.

```bash
python -m keepmoney.cli durum                      # sistem özeti: göç, sayılar, kaynak durumları, e-posta gönderimi açık mı
python -m keepmoney.cli liste                      # izlemeler, güncel fiyat, hedef, sinyal
python -m keepmoney.cli detay 12                   # kaynaklar + fiyat analizi (90g dip, trend, yorum)
python -m keepmoney.cli ekle <url> --hedef 45000   # yeni izleme
python -m keepmoney.cli hedef 12 44000             # hedefi değiştir ('yok' ile temizle)
python -m keepmoney.cli firsatlar                  # iyi fiyattakiler
python -m keepmoney.cli setler                     # set / bütçe durumu
python -m keepmoney.cli karsilastir 1 --json       # setin adayları yan yana, fiyata göre sıralı
python -m keepmoney.cli set-olustur "Masa" --butce 60000 --izleme 12 13   # set kur, üyeleriyle
python -m keepmoney.cli set-ekle 1 14              # sete izleme ekle (set-cikar, set-sil de var)
python -m keepmoney.cli set-guncelle 1 --ad "Masa" --butce yok   # set adı/bütçesi ('yok': bütçeyi kaldır)
python -m keepmoney.cli uyarilar --okunmamis       # son uyarılar (--izleme 12, --tur DIP HEDEF ile süz)
python -m keepmoney.cli uyari-okundu 41 42         # uyarıları okundu işaretle (--hepsi de var)
python -m keepmoney.cli sustur 12 7                # 7 gün bu izleme için uyarı üretme ('yok': kaldır)
python -m keepmoney.cli kaynak-ara 12              # akakçe'de ara, adayları listele (ağa çıkar, yazmaz)
python -m keepmoney.cli kaynak-ekle 12 <url>       # seçtiğin adayı ürüne ikinci kaynak olarak bağla
python -m keepmoney.cli tara --izleme 12           # bu ürünü ŞİMDİ tara, bekleyen uyarıları Telegram'a ilet
python -m keepmoney.cli tara --set 1               # setin üyelerini ŞİMDİ tara
python -m keepmoney.cli tara --gunluk --sure 20    # bugün okunmamış ürünleri tara, 20 dk sonra yeni ürüne başlama
python -m keepmoney.cli aldim 12 43500             # 'aldım' işaretle (43500 = ödenen toplam, ek maliyet dahil): hedef/düşüş uyarıları durur, sete ödenen fiyatla girer; 14 gün içinde ödediğinin altına inerse bir kez haber verir (vazgec geri alır)
python -m keepmoney.cli ek-maliyet 12 250          # kargo vb. ek maliyet; hedef, acil fiyat ve set bütçesi fiyat + bu tutarla karşılaştırılır ('yok': kaldır); alınmış izlemede ödenen tutar değişmez
python -m keepmoney.cli kaynak-onayla 12           # "ürün değişmiş olabilir" / "okuma yöntemi zayıfladı" işaretini, linki kontrol ettikten sonra kaldır; --kaynak <id> verilmezse işaretli TÜM kaynaklar
python -m keepmoney.cli duraklat 12 13             # izlemeleri duraklat
python -m keepmoney.cli surdur 12                  # duraklatılmış izlemeyi sürdür
python -m keepmoney.cli sil 12 --evet              # takipten çıkar
```

Her komut `--json` ile makinenin okuyabileceği tek bir JSON belgesi basar.
Birden fazla hesap varsa hangisi adına çalışılacağı `--eposta` ya da
`KEEPMONEY_CLI_EPOSTA` ile verilir. **Yerel yönetici aracıdır, parola sormaz:**
veritabanına erişebilen zaten her şeyi yapabilir; ağa açık bir uç değildir.
Sürekli tarama için yine `python -m keepmoney.zamanlayici` gerekir — `tara`
tek seferlik bir turdur.
Duraklatma artık yalnızca uyarıyı değil taramayı da durdurur: aktif izlemesi
kalmayan ürün tarama turunda seçilmez (açık `tara --izleme/--set` yine tarar).

---

## Şu an ne çalışıyor

```
keepmoney/
  ── ALAN (üçüncü parti paket yok; Windows'ta `tzdata` gerekir) ──
  analiz.py     ⭐ "bu iyi fiyat mı" + insan cümlesi (yorum)
  karar.py      🛡  okumaya güvenilir mi, alarm gitmeli mi
  fiyat.py         TL parse ve biçimleme
  zaman.py      🇹🇷 saat dilimi politikası (DB'de UTC, gösterimde TR)
  ── UYGULAMA ───────────────────────────────────────────
  servisler/       use-case'ler: kullanici · izleme · urun · setler · uyari · disa_aktar ·
                   tarama (günlük seçim, tarayıcı nabzı) · ozet (hesap özeti) ·
                   iletim (Telegram kuyruğu) · saglik (okuma sağlığı) ·
                   ortak (paylaşılan para/doğrulama yardımcıları)
  worker.py     🔁 tarama motoru — çek, çıkar, doğrula, yaz
  uyari_uretimi.py
                🔔 taramanın son adımı — hedef/acil, yüzde, dip, sahte indirim,
                   alım sonrası, set ve kaynak bozuk uyarıları
  ── ALTYAPI ────────────────────────────────────────────
  models.py     🗄  şema — küresel ürün / kişisel izleme ayrımı
  db.py            bağlantı (SQLite → Postgres)
  ayikla.py        HTML → fiyat (güven zinciri) + puan + başlık
  cekici.py        requests → Playwright (`render: true` kuralında Playwright önce); engel görülünce zincir durur
  aglar.py         SSRF kapısı — iç ağ adresleri reddedilir, yönlendirmeler tek tek denetlenir
  robots.py        robots.txt kuralları (host başına önbellek)
  siteler.py       site kuralları (siteler/*.yaml — 13 kural: 11 mağaza + akakçe ve cimri)
  throttle.py      site kuyruğu + üstel geri çekilme
  eposta.py        parola sıfırlama ve adres doğrulama e-postası (SMTP)
  toplayici.py     akakçe araması — aday önerir, KULLANICI seçer
  hata_sayfalari.py
                   okunamayan sayfanın HTML'ini saklar, ağsız inceleme için
  yedek.py         otomatik günlük SQLite yedeği (doğrulanmış kopya)
  affiliate.py     ortaklık linkleri — kanonik URL'ye dokunmaz
  ── SUNUM ──────────────────────────────────────────────
  api/             FastAPI: rotalar, bağımlılıklar, koruma (hız sınırı + güvenlik başlıkları), statik arayüz sunumu, ölçüm
  semalar.py       Pydantic v2 API sözleşmesi
  ayarlar.py       tiplenmiş yapılandırma · guvenlik.py  JWT + bcrypt
  zamanlayici.py   tarama döngüsü (7/24 worker süreci)
  bot/             Telegram (aiogram 3) — kartlar saf, handler ince
  cli.py           komut satırı arayüzü — aynı servisler, `--json` çıktı
  gunluk.py        structlog · olcumler.py  Prometheus
arayuz/            React 19 + TS + Vite + TanStack Query + Recharts
migrations/        Alembic
betikler/          kurulum · yedekle · geri-yukle · kaynak_dene (seçici doğrulama) · yuk_testi · baglam_doldur · linkleri_ekle
tests/             otomatik testler; güncel sonuçlar Actions sayfasında
```

**Bağımlılık yönü içeri doğrudur.** Alan katmanı veritabanı, ağ ve framework
bilmez; bu yüzden testlerin çoğu hiçbir kurulum gerektirmez. Aynı iş kuralları
hem API'yi hem Telegram botunu besleyecek — iki yerde iki tanım oluşamaz.

### Tarama akışı

```
sırası gelen ürünleri seç        ← çok izlenen önce, uyarlanabilir aralık
  → robots.txt + host aralığı    ← izin yoksa ya da host cezalıysa kaynak atlanır
  → her kaynağı çek + çıkar      ← güven zinciri: json-ld > seçici > meta > regex
    → koruma katmanı             ← şüpheli fiyat 2. okumayla doğrulanır
      → temiz okumaları yaz      ← küresel fiyat geçmişi
        → en ucuz kaynağı seç
          → izleyicilere uyarı   ← hedef/acil · yüzde düşüş · 30g dibi · sahte indirim · set bütçesi · okunamayan kaynak
            → sonraki tarama zamanını ayarla
```

Tüm zincir gerçek ağa çıkmadan test ediliyor: worker'a sahte bir çekici
veriliyor, [`tests/test_worker.py`](tests/test_worker.py) yolları bu şekilde geçiyor.

Çekirdek katman bilerek **saf ve bağımsız** yazıldı: analiz ve karar fonksiyonları veritabanı, ağ veya framework bilmez. Böylece tarama worker'ı, API ve bot **aynı kodu** çağırır — üç yerde üç farklı "dip" tanımı oluşamaz.

### Örnek

```python
from datetime import date, datetime
from keepmoney.analiz import Okuma, fiyat_baglami

okumalar = [Okuma(datetime(2026, 8, g), f) for g, f in
            [(1, 52000), (3, 51500), (7, 49900), (10, 53000), (14, 48500)]]

# `bugun` verilmezse bugünün tarihi kullanılır; okumalar 90 günlük
# pencerenin dışında kalırsa sonuç None olur.
b = fiyat_baglami(okumalar, guncel=48500, bugun=date(2026, 8, 14))
print(f"{b.emoji} {b.etiket}")             # 🟢 dip bölgesi
print(f"90g dip: {b.dip90}")               # 48500
print(f"günlerin %{b.yuzdelik}'inden ucuz")  # %100
print(f"sahte indirim: {b.sahte_indirim}")   # False
print(f"trend: {b.trend_yonu}")              # sabit (son 3 günde tek okuma var: trend için yetersiz veri)
```

---

## Yol haritası

- [x] **Faz 0** — çekirdek: analiz, koruma, şema, testler
- [x] **Faz 1** — tarama motoru: çekme zinciri + çıkarım + koruma + uyarı üretimi
- [x] **Faz 2** — API: JWT kimlik, izleme/set/uyarı uçları, Alembic, kota
- [x] **Faz 3** — web arayüzü: Keepa tarzı grafik, yorum kartı, setler, bildirimler
- [x] **Faz 4** — Telegram botu: deep-link bağlama, kart/buton, outbox gönderimi
- [x] **Faz 5** — zamanlayıcı, structlog, Prometheus ölçümleri, Docker Compose
- [x] **Faz 6** — ortaklık linki altyapısı (etiketler boş), PWA

## Güvenlik

Açık bildirimi için herkese açık issue açma; özel bildirim kanalı ve kapsam
[`SECURITY.md`](SECURITY.md) içinde.

## Lisans

[MIT](LICENSE) © 2026 menesdeniz1. Kodu kullanabilir, değiştirebilir ve
dağıtabilirsin; telif ve lisans notunu koruman yeterli. Yazılım "olduğu gibi"
sunulur, garanti verilmez. İzlediğin mağaza sitelerinin kullanım koşullarına
ve `robots.txt` kurallarına uymak senin sorumluluğundadır.
