# KeepMoney — bu repoda Claude oturumu için kısa rehber

KeepMoney bu Mac'te tek kullanıcılı, yerel çalışan bir fiyat takipçisi:
FastAPI + SQLite (`data/keepmoney.sqlite`) + Playwright tarayıcı + Telegram botu.
Arka planda üç süreç var: `api` (127.0.0.1:8000), `tarayici` (`keepmoney.zamanlayici`:
fiyat okur, uyarı üretir ve Telegram'a gönderir) ve `bot` (Telegram komutları).
Senin işin kullanıcının sorularını cevaplamak ve isteklerini **yönetim CLI'ı
üzerinden** yerine getirmek. Taramanın yerine geçmezsin: fiyatlar arka planda okunur.

## Komutlar (repo kökünden)

```
.venv/bin/python -m keepmoney.yonet durum [--json] [--surecsiz]
.venv/bin/python -m keepmoney.yonet gecmis <izleme> [--gun 90] [--ham] [--json]
.venv/bin/python -m keepmoney.yonet uyarilar [--limit 20] [--tur DIP] [--izleme <izleme>] [--json]
.venv/bin/python -m keepmoney.yonet ekle <url> [--hedef 30000] [--acil 28000] [--json]
.venv/bin/python -m keepmoney.yonet hedef <izleme> <fiyat|sil> [--json]
.venv/bin/python -m keepmoney.yonet cikar <izleme> [--json]
```

- `<izleme>`: izleme numarası (`durum` çıktısında `[2]`) ya da ürün adından bir parça
  (`msi`, `karr`). Parça birden çok ürüne uyuyorsa komut numara ister.
- Fiyatlar sitedeki gibi yazılabilir: `30000`, `30.000`, `29.999,90`. "30 bin" gibi
  ifadeleri sayıya sen çevir.
- Analiz yapacaksan `--json` kullan. İnsan çıktısı yalnızca hızlı bakış içindir.
- Birden çok hesap varsa `--eposta` gerekir. Tek hesapta komut hesabı kendisi bulur.

| Kullanıcı ne der | Ne çalıştırırsın |
|---|---|
| "güncel durum", "fiyatlar ne alemde" | `durum`: fiyat, hedefe kalan, sinyal, son/sonraki kontrol, okunamayan kaynaklar, site sağlığı, Telegram bağlı mı, süreçler ayakta mı |
| "şu linki ekle, hedef 30 bin" | `ekle <url> --hedef 30000`. Fiyat bir sonraki turda (≤ 1 dk) okunur; sonra `durum` ile bak |
| "hedefi 28.500 yap" / "hedefi kaldır" | `hedef <izleme> 28500` / `hedef <izleme> sil` |
| "bunu takipten çıkar" | `cikar <izleme>`. Fiyat geçmişi silinmez |
| "fiyatı nasıl seyretti", "şimdi almalı mıyım" | `gecmis <izleme> --json` (gerekirse `--ham`) |
| "hangi bildirimler geldi" | `uyarilar` (Telegram'a iletildi mi bilgisiyle birlikte) |

## Analiz nasıl yapılır

- `gecmis --json` içindeki `gunluk` dizisinde **Türkiye günü başına en düşük fiyat**
  bulunur; grafikteki seri de budur. `ozet` alanı pencerenin en düşük, en yüksek, ilk
  ve son fiyatını verir. `baglam` alanı web'deki "iyi fiyat mı" analizinin aynısıdır:
  `sinyal` (dip/ucuz/pahali), `yuzdelik`, `dip90`, `medyan90`, `sahte_indirim`,
  `trend_yonu` ve hazır bir `yorum` cümlesi.
- `baglam` boşsa veri azdır (en az `analiz.MIN_GUN` = 5 gün gerekir). Bunu kullanıcıya
  açıkça söyle; birkaç okumadan trend uydurma.
- Kendi hesabını yaparken veriden çıkarılan ile tahmini ayır. Fiyatlar TL'dir.
  Zamanlar JSON'da UTC'dir (`+00:00`), kullanıcıya Türkiye saatiyle söyle.
- "Okunamıyor" sorusunda `durum`daki `okunamayanlar` ve `siteler` alanlarına bak.
  ENGELLI genelde bot duvarıdır; çözümü aynı ürünün akakçe sayfasını eklemektir.
- Yatırım tavsiyesi verme; fiyat verisini ve sistemin kendi sinyalini aktar.

## Dokunulmayacaklar

- **`.env` okunmaz, yazılmaz, içeriği gösterilmez.** İçinde JWT anahtarı ve Telegram
  bot token'ı var. Yalnızca `durum`un söylediği kadarını bilirsin (token tanımlı mı).
  Kökteki `token-yaz.command` dosyasına dokunma.
- **Veritabanına elle SQL ile yazılmaz** (`sqlite3 ... UPDATE/INSERT/DELETE` yok).
  Her yazma CLI ya da web/bot üzerinden servis katmanından geçer. Kota, URL
  kanonikleştirme, SSRF kapısı ve "hedef değişince bildirim durumunu sıfırla" gibi
  kurallar orada. Elle yazmak bunları atlar.
- **Göç (`alembic upgrade`) canlı veritabanında kullanıcı onayı olmadan çalıştırılmaz.**
- **Süreçler kendiliğinden durdurulmaz ya da yeniden başlatılmaz** (`dur.command`,
  `basla.command`, `kill`, `launchctl`). Kod değişikliği canlıya ancak yeniden
  başlatmayla geçer; bunu kullanıcıya söyle, kararı ona bırak.
- **Yazan komutlardan önce** (`ekle`, `hedef`, `cikar`) ne yapacağını bir cümleyle
  söyle; istek belirsizse (hangi ürün, hangi fiyat) sor.
- **Commit, push ve dal işlemleri kullanıcı onayı ister.**
- Testler canlı veritabanına bağlanmaz (`tests/conftest.py` engeller). Test koşarken
  `KEEPMONEY_VERITABANI_URL`'i `data/keepmoney.sqlite`ye yönlendirme.

## Servisler (açılışta otomatik başlatma)

- **Elle:** `basla.command` / `dur.command`. PID'ler `data/calisan.json` dosyasındadır.
- **7/24:** `./betikler/macos/kur-servis.sh` launchd işlerini kurar:
  `com.keepmoney.{api,tarayici,bot}` ve gece 03:30'da `com.keepmoney.yedek`.
  Diğer kipler: `--durum`, `--kaldir`, `--kuru DIZIN` (hiçbir şey kurmadan önizleme).
  basla.command süreçleri çalışırken kurulum yapmaz. Kurma ve kaldırma kullanıcının kararıdır.
- Loglar `data/loglar/` altındadır. Ayrıntılar `docs/CALISTIRMA.md` dosyasında.

## Geliştirme

- Testler: `.venv/bin/python -m pytest -q`. Lint: `.venv/bin/ruff check .`
- Arayüz testleri (Node 26'da): `NODE_OPTIONS=--no-experimental-webstorage npm test`
  (`arayuz/` içinde).
- Mimari kararlar `docs/MIMARI.md` dosyasında. İş kuralı `keepmoney/servisler/` altında
  durur; rota, bot ve CLI yalnızca onu çağırır.
