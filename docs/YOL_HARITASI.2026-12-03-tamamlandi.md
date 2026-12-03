# Yol Haritası — kişisel kullanım

*3 Aralık 2026 · **onaylandı (3 Aralık 2026) · TAMAMLANDI, arşiv** · yerine
geçen: [`YOL_HARITASI.md`](YOL_HARITASI.md) (Yol Haritası 2) · önceki sürüm:
`YOL_HARITASI.yedek-2026-12-03.md` (depoda değil)*

Rakamlar 3 Aralık 2026'da veritabanından ve koddan ölçüldü. Öneriler üç
bakışın (karar ve bütçe, veri güveni, sadeleştirme) iki turluk tartışmasından
çıktı; buradaki her kod iddiası ya lead tarafından ya da en az iki bakış
tarafından bağımsız doğrulandı.

**İçindekiler:** 1 Amaç · 2 Bugünkü durum · 3 İlkeler · 4 Aşamalar ve görevler ·
5 Başarı göstergeleri · 6 Kontrol noktaları · 7 Çıkarılanlar · 8 Asla ·
9 Riskler · 10 Onay

---

## 1. Amaç ve ölçüt

KeepMoney kişisel bir araç: tek kullanıcısı sahibi, amacı ona fayda sağlamak.
Halka açık ürün, çok kullanıcı ve gelir modeli hedef değil. "Sapasağlam"ın
buradaki anlamı dört soru; her görev bunlardan en az birini iyileştirir.

1. **Güven** — gördüğüm fiyata güvenebiliyor muyum?
2. **Zamanlama** — doğru anda haberim oluyor mu?
3. **Karar** — hangisini, ne zaman alacağıma karar vermek kolaylaşıyor mu?
4. **Zahmet** — beni uğraştırıyor mu?

## 2. Bugünkü durum

> Bu bölüm onay anının ölçümüdür ve öyle bırakıldı. Yapılan işler §4'te görev
> başına işaretli.

### Ana bulgu: eksik olan özellik değil, okuma

| Ölçüm | Değer |
|---|---|
| Fiyat okunan gün sayısı (3,5 ayda) | **5** (20–23 Ağustos, 2 Aralık) |
| Fiyatlı okuma | 73 |
| Bugüne kadar üretilen uyarı | **0** |
| Sinyali olan ürün | 0 / 44 |
| Hedef fiyatı olmayan izleme | 33 / 40 |
| "Aldım" (kilitli), acil fiyat, yüzde eşiği kullanan izleme | 0 / 40 |
| Birden çok mağazadan izlenen ürün | 0 / 44 |
| Kaynak durumları | 26 OK · 7 engelli · 6 beklemede · 4 stokta yok · 1 hata |

- Sinyal (dip / ucuz / pahalı) son 90 günde en az **5 ayrı okuma günü** ister
  (`keepmoney/analiz.py:32`); dip ve yüzde uyarısı **7**
  (`keepmoney/worker.py:865, 912`). Sayılan takvim günü değil, okuma yapılan gün.
- Ağustos okumaları 90 günlük pencereden çıktı. Bugün her ürünün penceresinde
  en çok bir gün var; ilk sinyal için dört okuma günü daha gerekiyor.
- Geçmiş istemeyen tek uyarı **hedef fiyat** uyarısı (`worker.py:887-895`); o da
  33 izlemede kurulu değil.
- Gece 00:00–08:00 arasında uyarı hiç yazılmıyor (`worker.py:870-873`).
  Okumaların üçte biri bu saatlerde yapılmış; yani gece yapılan taramada fiyat
  hedefe inse de haber çıkmıyor.

Sonuç: hangi özellik eklenirse eklensin sistem bu hâliyle susar. İlk iş okuma
gününü artırmak ve adaylara hedef koymak.

### Aktif adaylar (2 Aralık okuması)

| # | Ürün | Fiyat | Hedef | Hedefe uzaklık |
|---|---|---|---|---|
| 36 | MSI MPG 272URX QD-OLED | 37.999 | 35.500 | 2.499 (%6,6) |
| 37 | Asus ROG Strix XG27AQDMES | 23.598 | 22.500 | 1.098 (%4,7) |
| 38 | LG UltraGear 27GX704A | 24.999 | 21.000 | 3.999 (%16,0) |
| 39 | Asus ROG Strix XG27ACDMS | 29.369,62 | — | hedef yok |
| 40 | Samsung Odyssey OLED G6 | 20.299 | — | hedef yok; 2. satıcı 23.999 |
| 41 | Karr O-Flex Çift Motorlu 180×80 | 18.499 | 18.000 | 499 (%2,7) |
| 42 | IKEA MITTZON 160×80 | 27.499 | 25.000 | 2.499 (%9,1) |
| 43 | Ofisimi Uprise Comfort | okunamıyor | — | bot duvarı |
| 44 | IKEA TROTTEN | 15.999 | — | hedef yok |

40 numaranın fiyatı, aynı sınıftaki 37 ve 38 için konan hedeflerin altında;
hedefi olmadığı için sistem haber vermedi. Fiyat tek satıcıya ait (ikincisi %18
pahalı) ve dünkü okuma.

## 3. İlkeler

**Kısıtlar (değişmez)**

- Worker yalnızca sahibi istediğinde açılır; kalıcı görev, servis, sunucu yok.
- Bot duvarı aşılmaz; engelli mağaza daha sık denenmez.
- Fiyat okuma ve uyarı kararı kural + istatistik kalır; karar yoluna dil modeli
  girmez.
- Çok kullanıcılı, PostgreSQL ve Docker kodu sökülmez; o yöne yeni iş de
  eklenmez.
- `.env` sahibinindir; içine o yazar.

**Çalışma düzeni**

- Her görev ayrı dal ve PR; `main`'e CI yeşilken girer.
- Bir görev, bitti ölçütleri sağlanmadan ve şunlar yeşil olmadan bitmiş sayılmaz:
  `pytest`, `ruff check`, arayüz değiştiyse `tsc`, `vitest`, `eslint`.
- İş kuralı servis katmanında yaşar; arayüz, bot ve CLI aynı servis çıktısını
  gösterir.
- Şema değişikliği = yeni Alembic göçü + gerçek veriyle göç testi + önce yedek.
- Görevde yazmayan davranış değişikliği yapılmaz; gerekli görülürse önerilir.
- Yeni davranışın testi yoksa görev kapanmaz.

**Emek ölçeği:** K = en çok 1 gün · O = 2–4 gün.

---

## 4. Aşamalar ve görevler

| Aşama | Ne | Ne zaman | Emek |
|---|---|---|---|
| 0 | Kararlar ve kodsuz hazırlık | Hemen | kod yok |
| 1 | Veriyi koru, okumayı ucuzlat | Onaydan sonra ilk | ~3 gün |
| 2 | Gördüğüne güven, adayları kıyasla | Aşama 1'den sonra | ~3 gün |
| 3 | Sürtünmeyi azalt | Aşama 2'den sonra | ~1,5 gün |
| 4 | İlk sinyalden önce | Bir ürün 4 okuma gününe ulaşınca | ~2 gün |
| 5 | Alım haftası | Sahibi "alıyorum" dediğinde | ~1,5 gün |
| 6 | İhtiyaç doğarsa | Tetikleyicisi gelince | tek tek |

Aşama 1–3 sırayla yapılır. Aşama 4–6 takvime değil tetikleyiciye bağlıdır.

### Aşama 0 — Kararlar ve kodsuz hazırlık

Kod gerektirmez; sistemi ilk günden çalışır hâle getiren kısım budur.

| # | Karar | Önerim |
|---|---|---|
| H1 | Dokuz adayın hedef fiyatları (39, 40, 43, 44 eksik). Kargo hedefe dahil düşünülür | Sahibi belirler; 40 için bugün |
| H2 | 43 (Ofisimi) hiç okunamıyor | Akakçe karşılığı bir kez aransın; varsa o eklenir ve 43 silinir, yoksa 43 silinir |
| H3 | Okuma düzeni: her Claude oturumunun başında odak seti bir kez taransın mı? Bugünkü kural "yalnızca istendiğinde" | Evet; `CLAUDE.md`'ye yazılır. Okuma gününü artırmanın en ucuz yolu |
| H4 | Web oturumu 7 günde düşüyor (`keepmoney/ayarlar.py:39`) | `.env`'e `KEEPMONEY_JWT_OMUR_DK=43200` (30 gün); sahibi yazar |
| H5 | Aktif bakılmayan 31 izleme | Taranmaya devam etsin. A2'den sonra odak öne geçtiği için yük olmuyor; duraklatmak geçmiş birikimini durdurur |
| H6 | CI'da zorunlu kontrol listesinin değişmesi (bkz. C2) | Evet — **onaylandı ve uygulandı (3 Aralık 2026)** |

H1 ve H3 onaylanır onaylanmaz uygulanır; her oturumda `tara --izleme 36 … 44`
(A2'den sonra `tara --set`).

### Aşama 1 — Veriyi koru, okumayı ucuzlat

#### A1 — Otomatik yedek *(K)* · soru 1, 4

**Neden.** Tüm veri tek SQLite dosyasında ve fiyat geçmişi yeniden üretilemez.
Bugüne kadarki iki yedek elle alındı ve canlı dosyayla aynı klasörde duruyor.
`betikler/yedekle.sh` bash ve cron varsayıyor; Windows'ta kendiliğinden
çalışmıyor. Sonraki görevler şema ve veriye dokunduğu için bu görev ilk.

**Yapılacak**

- `keepmoney/yedek.py`: `gunluk_yedek()` — SQLite ise `sqlite3` yedek API'siyle
  veritabanının yanındaki `yedekler/` klasörüne (kurulumda `data/yedekler/`)
  `keepmoney-YYYY-AA-GG.sqlite` üretir; o günün yedeği varsa atlar;
  kopyada `PRAGMA integrity_check` koşar (doğrulanmayan yedek yedek değildir,
  K39); son 7'yi tutar. PostgreSQL'de hiçbir şey yapmaz.
- Çağrı noktaları: `betikler/kurulum.py::komut_basla` (süreçler açılmadan önce),
  `komut_kur`'daki `alembic upgrade` öncesi, CLI'nın veri yazan komutları
  (`ekle`, `hedef`, `sil`, `set-*`, `tara`, A2'nin `duraklat` / `surdur`'u).
- İsteğe bağlı ikinci hedef: `KEEPMONEY_YEDEK_EK_DIZINI` verilmişse aynı dosya
  oraya da kopyalanır (bulut eşitlenen bir klasör gibi).
- Yedek klasörü zaten `.gitignore`'da (`data/`).

**Dosyalar:** `keepmoney/yedek.py` (yeni) · `keepmoney/cli.py` ·
`keepmoney/ayarlar.py` · `.env.example` · `betikler/kurulum.py` ·
`tests/test_yedek.py` (yeni) · `tests/test_cli.py` · `tests/test_kurulum.py` ·
`docs/CALISTIRMA.md` §6

**Kapsam dışı:** PostgreSQL yedeği (betik zaten var), zamanlanmış yedek.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026)

- [x] İki ayrı günde çalıştırılınca `yedekler/` altında iki dosya var
- [x] Aynı gün ikinci çağrı yeni dosya üretmiyor
- [x] Sekizinci yedek en eskisini siliyor
- [x] Bozuk kopya (bütünlük denetimi başarısız) silinip hata olarak bildiriliyor,
      komut yine de çalışıyor
- [x] `durum --json` çıktısında son yedeğin tarihi var

#### A2 — Odak taraması; duraklatma taramayı da durdursun *(K)* · soru 2, 4

**Neden.** Tarama seçimi izlemeye hiç bakmıyor
(`worker.py::taranacak_urunler`, `:161-168`): duraklatılan ürün ve izleyeni
kalmamış 4 ürün taranmaya devam ediyor; sıra odağı bilmiyor. CLI'da yalnızca
`tara --izleme <id…>` var; duraklatma hiçbir CLI komutunda yok.

**Yapılacak**

- `taranacak_urunler`: yalnızca en az bir **aktif** izlemesi olan ürün seçilir.
  Süzgeç `EXISTS` ile yazılır; `izleyen_sayisi` sayacı bilerek kullanılmaz
  (`worker.py:149-152`: sayaç sapmış olabilir, yanlış bir 0 ürünü sessizce
  taramadan çıkarır).
- Sıra: hedefi olan ya da bir sete üye izlemelerin ürünleri önce; sonra bugünkü
  sıra.
- CLI: `tara --set <set_id>`; `duraklat <id…>`; `surdur <id…>` (servis hazır:
  `keepmoney/servisler/izleme.py:601-604`).
- `tara --izleme` ve `tara --set` açık istektir: duraklatılmış izlemeyi de tarar.
- `CLAUDE.md` komut listesi ve `README.md` güncellenir.

**Dosyalar:** `keepmoney/worker.py` · `keepmoney/cli.py` ·
`tests/test_worker.py` · `tests/test_cli.py` · `CLAUDE.md` · `README.md`

**Kapsam dışı:** "odak set" diye ayrı bir işaret ya da şema; öncelik kuralı
mevcut alanlardan türetilir.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026)

- [x] Tüm izlemeleri duraklatılmış ürün turda seçilmiyor; biri sürdürülünce
      yeniden seçiliyor
- [x] İzleyeni olmayan ürün seçilmiyor
- [x] İki kullanıcılı testte birinin duraklatması diğerinin aktif izlemesini
      etkilemiyor
- [x] Hedefli ya da set üyesi ürün, aynı gecikmedeki diğer ürünlerden önce geliyor
- [x] `tara --set 2` yalnızca set üyelerini okuyor; başkasının seti 404 / hata
- [x] `duraklat` ve `surdur` çıktısı `--json` ile aynı alanları veriyor

**Bilinen sınır:** `bayat_urun` sayaçları (`zamanlayici.py`, `/api/sistem/ozet`)
son 24 saatte okunmayan her ürünü sayıyor; artık taranmayan duraklatılmış ve
izleyensiz ürünler de bu sayıya giriyor. B1 ile birlikte aynı `EXISTS`
koşuluna bağlanacak.

#### A3 — Sessiz saatte uyarı kaybolmasın *(K–O)* · soru 2

**Neden.** 00:00–08:00 arasında acil olmayan uyarı hiç yazılmıyor; kod "durum
güncellenmediği için sabah kendiliğinden tetiklenir" diye varsayıyor
(`worker.py:870-873`). Worker elle açıldığı için sabah taraması çoğu zaman yok:
dip uyarısı, sahte indirim uyarısı ve sabaha kadar geri yükselen fiyat kayboluyor.
Okumaların üçte biri bu saatlerde.

**Yapılacak**

- Sessiz saat kuralı uyarının **yazılmasını** değil **Telegram'a iletimini**
  yönetir: uyarı her saatte yazılır ve web'de, CLI'da hemen görünür.
- `alerts.iletim_sonrasi` (nullable tarih): sessiz saatte yazılan acil olmayan
  uyarıda bir sonraki 08:00 olur. `keepmoney/bot/gonderici.py::bekleyenleri_gonder`
  yalnızca bu alanı boş ya da geçmiş olan uyarıyı seçer. Acil uyarı bugünkü gibi
  hemen gider.
- Gecikmiş iletim dürüst olsun: yazıldıktan 12 saatten sonra iletilen uyarının
  başına yaşı eklenir ("3 gün önce:").
- Yeni Alembic göçü. `alerts` tablosu bugün boş ve başka tablo ona bağlı değil.

**Dosyalar:** `keepmoney/models.py` · `migrations/versions/…` (yeni) ·
`keepmoney/worker.py` · `keepmoney/bot/gonderici.py` · `keepmoney/bot/kartlar.py` ·
`tests/test_worker.py` · `tests/test_bot.py` · `tests/test_gocler.py` ·
`docs/MIMARI.md` (yeni karar)

**Kapsam dışı:** eski uyarının hiç iletilmemesi (bkz. F3).

**Bitti ölçütü** — tamamlandı (3 Aralık 2026)

- [x] Saat 02:00'ye sabitlenen testte hedefe inen fiyat uyarı satırı üretiyor
- [x] Aynı uyarı 07:59'da iletilmiyor, 08:00'de iletiliyor
- [x] Acil uyarı 02:00'de hemen iletiliyor
- [x] Bekleme süresi (4 saat) ve "aynı taramada tek uyarı" kuralı değişmedi
- [x] 12 saatten eski uyarının Telegram metni yaşını söylüyor
- [x] Göç gerçek veriyle iki yönde test edildi

### Aşama 2 — Gördüğüne güven, adayları kıyasla

#### B1 — Fiyatın gerçek yaşı *(K–O)* · soru 1

**Neden.** `Product.son_kontrol` yanıt alınan her turda yenileniyor
(`worker.py:584-585`), fiyat okunmasa da: stokta-yok yanıtı "kontrol edildi"
sayılıyor. 29 numaralı izleme "2 Aralık'ta kontrol edildi" diyor ama fiyatı
23 Ağustos'tan. Set 1'in toplamı da Ağustos fiyatına dayanıyor. Fiyatı olan 31
ürünün 13'ünde fiyat 7 günden eski ve hiçbir yüz bunu fiyatın yaşı olarak
söylemiyor.

**Yapılacak**

- Şema değişmeden `fiyat_ts`: ürünün fiyatlı son okumasının zamanı. Liste için
  tek gruplu sorgu (ürün başına sorgu açılmaz).
- `UrunOzet` ve `UrunDetay`'a `fiyat_ts`; kart, tablo, CLI (`liste`, `detay`) ve
  bot kartı "N gün önceki fiyat" yazar. `son_kontrol` ile aynı günse ek metin yok.
- `/api/sistem/ozet` ve CLI `durum`: son başarılı okuma zamanı ve fiyatı 7 günden
  eski ürün sayısı. Panelin üstünde tek satır (uç bugün hiçbir yüzden
  çağrılmıyor).

**Dosyalar:** `keepmoney/servisler/urun.py` · `keepmoney/servisler/izleme.py` ·
`keepmoney/semalar.py` · `keepmoney/api/rotalar/sistem.py` · `keepmoney/cli.py` ·
`keepmoney/bot/kartlar.py` · `arayuz/src/bilesenler/IzlemeKarti.tsx` ·
`arayuz/src/bilesenler/IzlemeTablosu.tsx` · `arayuz/src/sayfalar/Panel.tsx` ·
`arayuz/src/api/*` · testler

**Kapsam dışı:** bayat fiyatın "hedefte / fırsat / set toplamı" iddiasını
bastırmak (F3).

**Bitti ölçütü** — tamamlandı (3 Aralık 2026)

- [x] 29 numaralı izleme web'de, CLI'da ve botta fiyatının Ağustos'tan kaldığını
      söylüyor (gerçek veride CLI: "102 gün önceki fiyat, 23.08.2026"; web ve
      bot aynı servis alanını okuyor, testlerle doğrulandı)
- [x] Bugün okunan üründe ek metin yok
- [x] Liste ucunun sorgu sayısı en çok bir artıyor (sayaçlı test)
- [x] Panel satırı worker iki gün kapalıyken bunu söylüyor

Ek olarak: bayat ürün sayacı (`zamanlayici`, `/api/sistem/ozet`) artık yalnızca
aktif izlemesi olan ürünü sayıyor (A2'deki "bilinen sınır" kapandı); tanım
`servisler/urun.py::bayat_urun_sayisi`.

#### B2 — Karşılaştırma tablosu *(K)* · soru 3 · bağımlılık: B1

**Neden.** Dokuz aday tek sette; alınacak olan 1 + 1. Set toplamı (198.261 TL)
bir şey söylemiyor. Karar için gereken bilgi (hedefe uzaklık, ikinci satıcı,
fiyatın yaşı) hiçbir yerde yan yana değil; pazar derinliği yalnızca detay
sayfasında ve bot kartında.

**Yapılacak**

- `keepmoney/servisler/setler.py::karsilastir(db, set)`: üye başına fiyat,
  satıcı, satıcı sayısı, 2. fiyat ve farkı (%), hedef ve hedefe uzaklık (TL, %),
  fiyat yaşı, kaynak durumu, puan ve yorum sayısı; varsa sinyal. Fiyata göre
  sıralı. Geçmiş istemez.
- CLI: `karsilastir <set_id>` (ve `--json`).
- Şema, göç, yuva yok. Adayları ayırmak için iki set yeter ("Monitör adayları",
  "Masa adayları").

**Dosyalar:** `keepmoney/servisler/setler.py` · `keepmoney/cli.py` ·
`tests/test_setler.py` (yeni) · `tests/test_cli.py` · `CLAUDE.md`

**Bitti ölçütü** — tamamlandı (3 Aralık 2026; ilk üçü gerçek veride denendi)

- [x] `karsilastir 2` dokuz adayı tek tabloda gösteriyor
- [x] 40 numarada "2. satıcı %18 pahalı" görünüyor
- [x] Fiyatı olmayan üye (43) tabloda sebebiyle duruyor ("bot duvarı"),
      sıralamayı bozmuyor
- [x] Başkasının seti dönmüyor

#### B3 — Aynı tablo web'de *(K–O, isteğe bağlı)* · soru 3 · bağımlılık: B2

Setler sayfasında set kartının altında B2'nin çıktısı tablo olarak;
`GET /api/setler/{id}/karsilastir`. Kararlar çoğunlukla Claude üzerinden
veriliyorsa atlanabilir.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026, sahibinin "yol haritasını her
şeyiyle tamamla" isteğiyle): [x] tablo masaüstünde ve 390 px genişlikte
taşmadan görünüyor (uçtan uca test; dar ekranda tablo kendi kutusunda kayar).

### Aşama 3 — Sürtünmeyi azalt

#### C1 — Çözülemeyen e-posta uyarısı *(K)* · soru 4

**Neden.** Ayarlar sayfasında "E-posta adresin doğrulanmadı" uyarısı kalıcı
(`arayuz/src/sayfalar/Ayarlar.tsx:94-116`); bu kurulumda e-posta gönderimi kapalı
olduğu için doğrulamak mümkün değil.

**Yapılacak:** `eposta_gonderimi === false` iken uyarı ve düğme gizlenir
(yapılandırma zaten çekiliyor). Yeni ayar yok.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026): [x] SMTP'siz kurulumda
uyarı yok · [x] SMTP'li kurulumda bugünkü gibi görünüyor (vitest).

#### C2 — Geliştirme döngüsünü hafiflet *(K)* · soru 4 · karar: H6

**Neden.** Her push ve her PR'da 8 iş koşuyor (`.github/workflows/ci.yml:3`
`on: [push, pull_request]`, yani PR dalında her iş iki kez). `postgres`, `imaj`
ve `yigin` sahibinin kullanmadığı yığını sınıyor. Tam yerel koşu ~6 dakika.

**Yapılacak**

- Tetikleyici: `pull_request` + yalnızca `main`'e `push` (çift koşu biter).
- `postgres`, `imaj`, `yigin`: `main`'e push'ta ve elle tetiklemede koşar; PR'da
  koşmaz. Dal korumasındaki zorunlu kontrol listesinden çıkarılır (yoksa koşmayan
  iş PR'ı sonsuza kadar bekletir). Göç değiştiren PR'da elle tetiklenir.
- SQLite göç testleri (`tests/test_gocler.py`) her PR'da kalır.
- Dependabot: Docker çıkar; pip ve npm aylık.
- Yerelde hızlı koşu: gerçek tarayıcı testleri hariç komut `CLAUDE.md`'de;
  tam paket PR öncesi bir kez.

**Dosyalar:** `.github/workflows/ci.yml` · `.github/dependabot.yml` ·
`CLAUDE.md` · dal koruma ayarı

**Bitti ölçütü** — tamamlandı (3 Aralık 2026): [x] bir PR'da 5 iş koşuyor ve
birleşebiliyor · [x] `main`'e push'ta 8 iş koşuyor · [x] hızlı koşu komutu
2 dakikanın altında: 1461 test 51 sn. Önce 3 dk 07 sn idi; 39 saniyelik tek
test düzeltilince 2 dk 28 sn, testlerde bcrypt maliyeti 4'e indirilince 51 sn
(sahibinin onayıyla; üretim maliyeti değişmedi, ayrı testle korunuyor).

#### C3 — Belgeleri gerçeğe çek *(K)* · soru 4

`docs/DEVIR.md` §2 hâlâ "CI 7 iş" ve Ağustos okuma oranını yazıyor; §4
"sıradaki iş" bu yol haritasını göstermiyor. `CLAUDE.md`'ye yeni komutlar ve
(H3 onaylanırsa) oturum başı tarama kuralı girer.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026): [x] DEVIR §2 ve §4 bu belgeyle
çelişmiyor · [x] `CLAUDE.md` komut listesi `cli.py` ayrıştırıcısıyla aynı
(eksik olan `sil` eklendi). H3 onaylanmadığı için oturum başı tarama kuralı
yazılmadı.

### Aşama 4 — İlk sinyalden önce

**Tetikleyici:** herhangi bir ürün 90 günlük pencerede 4 okuma gününe ulaştığında.
Bugün cümle ve sinyal üretilemediği için bu işler şimdi yapılmıyor; ilk cümle
çıkmadan önce yapılmalı.

> Tetikleyici gelmeden yapıldı: sahibi 3 Aralık 2026'da yol haritasının
> tamamını istedi. D1–D3 aynı gün birleşti.

#### D1 — Boşluklu geçmişte dürüst cümle *(K)* · soru 1, 3

**Neden.** "Kaç gündür en düşük" süresi takvim günüyle sayılıyor
(`analiz.py:206-217`): 80 güne yayılmış 5 okuma "son 2 ayın en düşüğü, tarihsel
olarak iyi bir alım noktası" cümlesini üretiyor (sentetik veriyle denendi). Aradaki
kampanyalar hiç görülmemiş olabilir.

**Yapılacak:** süre zinciri okuma olmayan uzun boşlukta kesilir; cümle "okuma
yapılan N gün içinde" der. Eşikler değişmez.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026): [x] 80 güne yayılı 5 okuma
"2 ayın en düşüğü" demiyor, "okuma yapılan 5 günün" diyor · [x] kesintisiz 30
günlük veride cümle bugünküyle harfi harfine aynı. Boşluk sınırı
`analiz.ZINCIR_BOSLUK_GUN = 14`: 14 gün zinciri kesmez, 15 gün keser.

#### D2 — Gösterge ile kapı aynı sayıyı kullansın *(K)* · soru 1

**Neden.** `gecmis_gun` tüm zamanların okuma günlerini sayıyor
(`worker.py:629`, `_okuma_gecmisi`), sinyal kapısı ise son 90 günü
(`analiz.py:289, 328`). Arayüz "7/7 gün" gösterip yüzde uyarısını açabilir, worker
çalmaz. Ayrıca bağlam hesaplanamadığında eski `sinyal` silinmiyor
(`worker.py:631`): penceresi boşalan üründe eski rozet kalır.

**Yapılacak:** gösterge 90 günlük penceredeki okuma gününü kullanır; bağlam
yokken saklanan sinyal sütunları boşaltılır.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026): [x] 100 gün önce 6 günlük, son
90 günde 1 günlük veride gösterge 1 diyor ve rozet yok. Pencere tek sabitte
(`analiz.PENCERE_GUN`). Göç yok: kurulumdaki ürünlerin göstergesi bir sonraki
taramada yeni anlamıyla yazılır.

#### D3 — Telegram uyarısına mağaza linki ve düğmeler *(K)* · soru 2, 4

**Neden.** Uyarı düz metin gidiyor (`bot/gonderici.py:155`); en ucuz mağaza
linki yalnızca web ve CLI yanıtında. Telefonda uyarıdan mağazaya tek dokunuşla
gidilemiyor.

**Yapılacak:** uyarıya "Mağazaya git" bağlantı düğmesi ve ürün kartındaki
düğmeler (sustur, hedef). İzlemesi silinmiş uyarıda düğme gösterilmez.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026): [x] üretilen her geri çağrı
kodunun işleyicisi var (mevcut regresyon testi yeni klavyeyi de kapsıyor) ·
[x] silinmiş izlemede düğmesiz metin gidiyor. Mağaza adresi web, CLI ve
Telegram'da tek fonksiyondan gelir (`servisler/uyari.py::magaza_url`).
Telegram klavyeli mesajı reddederse aynı metin bir kez düğmesiz gönderilir.

### Aşama 5 — Alım haftası

**Tetikleyici:** sahibi adaylardan birini almaya karar verdiğinde.

#### E1 — "Aldım" *(K–O)* · soru 3, 4

**Neden.** `kilitli` / `kilitli_fiyat` serviste ve set toplamında çalışıyor ama
hiçbir yüzden ayarlanamıyor (yalnızca ham API). Worker kilide bakmıyor: alınan
ürüne hedef ve dip uyarısı gitmeye devam eder (`worker.py:831-832`). Alım tarihi
tutulmuyor ve sonradan kurulamaz.

**Yapılacak**

- CLI `aldim <id> [fiyat]` ve `vazgec <id>`; web kartında ve bot klavyesinde düğme.
- `watches.kilit_ts` (nullable; yeni göç).
- Worker kilitli izlemeye fiyat uyarısı üretmez.
- İsteğe bağlı: alımdan sonraki N gün (varsayılan 14) fiyat ödenenin altına
  inerse tek uyarı, sonra susar. İade edilemeyecek üründe kapatılabilir.

**Bitti ölçütü** — tamamlandı (3 Aralık 2026, tetikleyici gelmeden): [x]
"aldım" denen ürün set toplamına ödenen fiyatla giriyor · [x] kilitli izlemeye
hedef uyarısı çıkmıyor · [x] `vazgec` eski duruma döndürüyor.

İsteğe bağlı madde de yapıldı: alımdan sonraki 14 günde (14. gün dahil) fiyat
ödenenin altına inerse tek `ALIM_SONRASI` uyarısı gider. Kapatmak için izleme
duraklatılır. Düğmeler web'de ürün sayfasında, botta ürün klavyesinde
("🧾 Aldım" / "↩️ Vazgeç"). Gerekçe: `MIMARI.md` K72.

### Aşama 6 — İhtiyaç doğarsa

| # | İş | Tetikleyici | Emek | Durum (3 Aralık 2026) |
|---|---|---|---|---|
| F1 | Akakçe karşılığı arama ucundaki kilit: adı hiç okunamamış üründe 409 dönüyor (`api/rotalar/izlemeler.py:135-139`); link adından ya da elle girilen sorguyla arama. Eşleşme her zaman onayla eklenir | İkinci engelli aday | K | ✔ yapıldı. Linkten türetme kuralı gerçek Akakçe'ye karşı sınanmadı; sonuç zayıfsa elle sorgu |
| F2 | Akakçe fiyat geçmişi: yarım günlük **yazılı** araştırma (gerçek sayfaya istek gerekir; sahibinin onayıyla). İçe aktarma kodu ancak D1 bittikten ve sonuç olumluysa, ayrı işaretli seri olarak | Okuma günü birikmeye başladıktan sonra | K | ⏸ sahibinin onayını bekliyor (gerçek siteye istek) |
| F3 | Bayat fiyat iddia üretmesin: fiyatı 7 günden eski ürün "hedefte", fırsat ve set toplamına girmesin; çok eski uyarı Telegram'a iletilmesin | B1 yerleştikten sonra | O | ✔ yapıldı (K71) |
| F4 | Analize kapsama bilgisi (okuma günü / takvim günü); düşük kapsamada cümle çekinceli | Sinyaller görünmeye başlayınca | O | ✔ yapıldı (K70). Düşük kapsamada DIP uyarısını bastırmak ayrı karar, yapılmadı |
| F5 | Kargo / ek maliyet alanı | Hedefe katmak yetmediğinde | K | ✔ yapıldı (K74). CLI `ek-maliyet`, API ve web formu; hedef, set bütçesi ve alım sonrası uyarısı ek dahil, sinyaller ham |
| F6 | Tek satıcı uyarısı: en ucuz ile 2. fiyat farkı %10'u aşınca kartta ve uyarıda not; seçici kırılınca eski pazar bilgisi boşaltılsın (`worker.py:404-407`) | B2 kullanılmaya başlayınca | K–O | ✔ yapıldı |
| F7 | Kural sağlığı: `son_guven` üç yüzde görünsün, düşüşü işaretlensin; ürün başlığı belirgin değişirse "ürün değişmiş olabilir" | İlk yanlış fiyat şüphesinde | O | ✔ yapıldı (K73). Yeni uyarı yolu yok, yalnızca işaret ve mevcut uyarıda not satırı; eşikler ölçülmemiş |
| F8 | Hiç sınanmamış site kuralları (incehesap, itopya, mediamarkt, cimri, tebilon) | O siteden ilk gerçek link eklendiğinde | K | ⏸ gerçek link bekliyor; link uydurulmaz |

F1 ve F3–F7 tetikleyicileri gelmeden, sahibinin "yol haritasını her
şeyiyle tamamla" isteğiyle yapıldı.

---

## 5. Başarı göstergeleri

`durum --json` ve veritabanından ölçülür.

| Gösterge | Bugün | Hedef |
|---|---|---|
| Hedefi olan aktif aday | 5 / 9 | 9 / 9 (Aşama 0) |
| Odak setin son 14 gündeki okuma günü | 1 | en az 5 |
| Sinyali olan ürün | 0 | en az 1 (5. okuma gününde) |
| Üretilen uyarı | 0 | ilk gerçek hedef uyarısı |
| Otomatik yedek | 0 | son 7 gün |
| Fiyatı 7 günden eski olup yaşını söylemeyen ürün | 13 / 31 | 0 (B1) |

## 6. Kontrol noktaları

Her birinde bu belge gözden geçirilir; gerekirse sıra değişir.

1. **Aşama 1–2 bittiğinde:** okuma günü artıyor mu? Artmıyorsa sorun kod değil
   alışkanlık; H3 yeniden konuşulur.
2. **Beşinci okuma gününde:** ilk sinyaller mantıklı mı? Aşama 4 bitmiş olmalı.
3. **İlk alımdan sonra:** karar gerçekten araçla mı verildi, hangi bilgi
   eksikti? Aşama 6'nın sırası buna göre belirlenir.

## 7. Çıkarılanlar

| Fikir | Neden çıktı |
|---|---|
| Set içinde yuva şeması | İki setin de bütçesi yok; düzelteceği toplam hiçbir uyarıyı beslemiyor. Adaylar eşdeğer değil. Tek seferlik alım için kalıcı model ve gerçek veriye dokunan göç |
| Geçmişsiz "al / bekle" cümlesi | Bir günlük veriyle yargı gürültü; değerli iki bilgi B2'de sütun oldu |
| Tek kullanıcı ayarı | Yerelde kimliksiz yol açar; gerçek sürtünme var olan ayarla çözülüyor |
| Elle fiyat girişi, yer imi | Elle giriş sürdürülmez; yer imi doğrulanmamış bir yol |
| Tasarruf defteri | Karşılaştırılacak referans (ilk fiyat, medyan) keyfî |
| Kampanya takvimi, günlük özet | Worker elle açılıyor; sabit takvim bayatlar |
| Kargoyu otomatik okumak | Satıcıya ve adrese göre değişir; doğrulanmadı |
| Set şablonu ve `kategori` üstüne iş | `kategori` hiç yazılmıyor; yarım özellik |

## 8. Asla

- Sinyal eşiklerini düşürmek ya da boş günleri tahminle doldurmak.
- Otomatik eşleşen, içe aktarılan ya da elle girilen fiyatı işaretsiz kendi
  serimize yazmak.
- Bayat ya da eksik fiyatla "hedefte / bütçeye girdi" demek.
- Yerelde girişi kapatmak.
- Bot duvarı aşmak; engelli mağazayı daha sık denemek.
- Çok kullanıcılı, PostgreSQL ya da Docker kodunu sökmek.
- Worker için kalıcı görev.

## 9. Riskler

| Risk | Sonucu | Karşılığı |
|---|---|---|
| Okuma günü artmaz | Sinyal hiç gelmez; yapılan her şey görünmez kalır | H3; kontrol noktası 1 |
| Göç gerçek veriyi bozar (SQLite tabloyu yeniden kurar) | Geçmiş kaybı | A1 önce; her göçe gerçek veriyle test |
| Akakçe sayfası değişir | Beş monitör adayının fiyatı okunmaz | Bozuk kaynak uyarısı var; F7 |
| Tek satıcının aykırı fiyatı hedef uyarısı tetikler | Yanlış "hedefte" | Koruma katmanı var; B2 ve F6 farkı gösterir |
| PostgreSQL yolu PR'da sınanmadığı için sessizce bozulur | Kullanılmayan yol kırılır | `main`'de koşmaya devam eder; göç PR'ında elle tetiklenir |

## 10. Onay

Onaylanan şey: Aşama 1–3'ün bu sırayla yapılması, Aşama 4–6'nın
tetikleyicileriyle beklemesi, §7 ve §8'deki listeler.

**Sahibi 3 Aralık 2026'da onayladı.** H6 da aynı gün onaylandı (zorunlu
kontrol listesi beş işe indi, bkz. C2).

Hâlâ cevap bekleyenler: **H1–H5** (Aşama 0), **F2** (gerçek siteye istek
gerektirir) ve **F8** (gerçek link gerektirir). B3 ve Aşama 4–6'nın geri
kalanı, sahibi 3 Aralık 2026'da yol haritasının tamamını istediği için
tetikleyicileri beklenmeden yapıldı.
