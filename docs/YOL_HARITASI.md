# Yol Haritası 2 — sistem ve uygulama

*3 Aralık 2026 · **onaylandı (4 Aralık 2026)** · tamamlanan ilk yol haritası:
`YOL_HARITASI.2026-12-03-tamamlandi.md`*

> **Durum (4 Aralık 2026):** Aşama 1–4 tamam ve `main`'de. Aşama 5'ten V2
> bitti (#95). Kontrol noktası 2 yapıldı (#96,
> [`KONTROL_NOKTASI_2.md`](KONTROL_NOKTASI_2.md)). V1 (#102, #105), V3
> (#101), V4'ün sinerji kısmı ve V5'in Amazon/HB/n11 kısmı (#103, #106) da
> bitti. Bekleyenler: V4'ün gerçek linki olmayan beş sitesi, V5'in
> Trendyol/HB kanonik URL kuralı (kanıt yok), V6 (tetiklenmedi); kontrol
> noktası 1 ve 3 bir haftalık tur verisi ve ilk gerçek uyarıyla yapılır.
> **5 Aralık 2026:** optimizasyon incelemesi yapıldı (veritabanı, bellek,
> disk, algoritma, tarama, API, test süresi); sonucu Aşama 6. O1–O4 aynı
> gün bitti (#110, #111); O5–O7 tetikleyicisini bekliyor. O1 + O2 sahada
> ölçüldü: tur 534 → 145 sn. Aynı gün izleme listesi 9 aktif ürüne indi
> (31'i duraklatıldı; DEVIR §4).
> Görev başına ayrıntı:
> [`DEVIR.md`](DEVIR.md) §4.

Öneriler üç bakıştan çıktı: tarama motoru ve veri, kullanım yüzleri
(CLI, web, Telegram), mühendislik sağlığı. Her bakış kodu bağımsız okudu.
Buradaki kod iddialarını lead `dosya:satır` düzeyinde tek tek kontrol etti.
Kontrol edilemeyenler "doğrulanmadı" diye işaretli. Belge ayrıca bağımsız
bir eleştirmenden geçti; 12 bulgusu lead tarafından kodda doğrulanıp işlendi.

Bu belgede ürün kararı yok (hangi ürüne hedef konacağı, hangisinin silineceği
gibi). Sahibinin isteği sistemin ve uygulamanın kendisini geliştirmek.

**İçindekiler:** 1 Amaç · 2 Bugünkü durum · 3 İlkeler · 4 Aşamalar ve görevler ·
5 Başarı göstergeleri · 6 Kontrol noktaları · 7 Çıkarılanlar · 8 Asla ·
9 Riskler · 10 Onay

---

## 1. Amaç ve ölçüt

İlk yol haritası özellikleri tamamladı (#37–#53). Bu tur o özelliklerin
üstünde durduğu makineyi sağlamlaştırıyor. Hedefler:

- Tarama motoru dürüst ve verimli olsun.
- Aynı soruya her yüz aynı cevabı versin.
- Yüzlerde kaza olmasın.
- Kod tabanı rahat değişsin.

Her görev şu sorulardan en az birini iyileştirir:

1. **Güven** — gördüğüm fiyata güvenebiliyor muyum?
2. **Zamanlama** — doğru anda haberim oluyor mu?
3. **Karar** — almak kolaylaşıyor mu?
4. **Zahmet** — beni uğraştırıyor mu?
5. **Sistem sağlığı** — kod, test, bağımlılık ve geliştirme hızı.

## 2. Bugünkü durum

> 3 Aralık 2026'da koddan ölçüldü. Gerçek veritabanına ve mağaza sitelerine
> dokunulmadı.
>
> **Kod analizinden sonra (4 Aralık):** Bu belge yazıldıktan sonra yapılan
> satır satır kod analizinin (`KOD_ANALIZI_2026-12-03.md`) doğrulanmış hataları
> H1–H6 olarak düzeltildi (#54–#63). Bu belgedeki `dosya:satır` atıfları ve
> ölçüler o düzeltmelerden sonraki koda (`fa2f369`) göre yenilendi. M2, M5 ve
> T3 tarifleri yeni kurallara (MIMARI K75–K78) göre güncellendi. Bilerek
> atlanan maddeler raporun §9'unda.

### Ana bulgu: motor sessizce yanlış şeyler yapıyor, yüzler aynı sayıyı söylemiyor

| Bulgu | Kanıt | Soru |
|---|---|---|
| Hiçbir kaynaktan fiyat okunamayan ürün 30 dakika sonra yeniden kuyruğa giriyor. Süreç içi host cezası bunu worker açıkken saatte bire indiriyor, ama ceza bellekte: CLI'daki her `tara` yeni bir `Tarayici` kurduğu için sıfırdan başlıyor | `worker.py:725-726`, `throttle.py:89-90`, `cli.py:713`, `worker.py:137` | 5, ilke |
| Yalnızca son durum tutuluyor (`Source.durum`, `DomainHealth.son_durum`). Deneme geçmişi ve ayrıntılı sebep yok; tur özeti yalnızca log'a yazılıyor | `zamanlayici.py:91-100`, `worker.py:280-306` | 1, 5 |
| 5xx dönen ama gövdesi olan sayfa "başarılı çekim" sayılıyor, sonra "fiyat yok" diye sınıflanıyor | `cekici.py:96` (yalnızca 403/429 eleniyor) | 1 |
| Teyit bekleyen ("beklemede") fiyat normal okuma gibi sayılıyor; teyit bir sonraki olağan aralığı (3 saat, sabit fiyatta 24 saate kadar) bekliyor | `worker.py:594-596` | 2 |
| Telegram'a iletim turun tamamı bitince yapılıyor | `zamanlayici.py:90, 102` | 2 |
| CLI `tara` ile üretilen uyarılar Telegram'a hiç gitmiyor; iletimi yalnızca worker yapıyor. Sahibi okumayı çoğunlukla CLI ile yapıyor | `zamanlayici.py:110-119` (tek çağıran) | 2 |
| Bot `/durum` toplamları kendisi hesaplıyor. Liste toplamına duraklatılan, alınan ve bayat fiyatlı izlemeler de giriyor | `bot/kartlar.py:146-158` | 1 (K13'e aykırı) |
| Telegram'da "Takipten çıkar" onay sormadan siliyor | `bot/uygulama.py:468-485` | 4 |
| Fiyatın okunduğu gün son kontrol günüyse servis yaşı boş döndürüyor; web ve bot kartında yaş satırı çıkmıyor, CLI yalnızca son kontrol zamanını yazıyor. Worker kapalıyken fiyat taze görünüyor | `servisler/urun.py:45-59` | 1 |
| `tara` yalnızca sayı döndürüyor; hangi ürünün neden okunamadığını söylemiyor | `cli.py:740-745` | 4 |
| SAHTE_INDIRIM'de DIP'teki 24 saatlik fren ve 7 gün şartı yok (5 okuma günü yetiyor) | `worker.py:1048-1055`, `analiz.py:220` | 1 |
| Engel sayfası, 403 ya da 429 görülünce çekici zinciri requests → cloudscraper → Playwright diye tırmanıyor. Kodun kendi belgesi bu merdivenin "varlık sebebi"nin bot koruma sayfalarını aşmak, cloudscraper'ın da "Cloudflare atlatma denemesi" olduğunu yazıyor. Ağsız benzetimde 403 dönen sayfa için üç katmanın üçü de denendi | `cekici.py:10, 125-135, 448-462` | ilke (bkz. S1) |

### Kod tabanı: sağlıklı ama dört yerde sürtünme var

Katmanlar büyük ölçüde kurala uyuyor:

- Alan modülleri yalnızca standart kütüphaneyi kullanıyor.
- Yüzler büyük ölçüde servisi çağırıyor. İstisnalar birkaç sayım ve özet
  sorgusu: `cli.py:100, 784-803`, `bot/gonderici.py:188, 206`,
  `api/rotalar/sistem.py:132, 153`.

Ölçümler:

- Hızlı test koşusu ~66 sn sürüyor (2243 test).
- vitest ~8 sn sürüyor (482 test).
- `npm audit --omit=dev` sıfır açık veriyor.

Sürtünme şu dört yerde:

| Bulgu | Kanıt | Soru |
|---|---|---|
| Açık beş Dependabot PR'ının (#32–#36) beşinde de `arayuz` ve `uctan-uca` kırmızı. Kuyruk limiti 5, yani yeni npm PR'ı açılamıyor. #32 ile #33 birbirini bekliyor. `@vitest/ui` hiç kullanılmıyor | `gh pr checks 32..36`, `.github/dependabot.yml:16, 30`, `arayuz/package.json:26` | 5 |
| `worker.py` 1436 satır. Uyarı üretimi ~450 satır; kod analizinden önceki son 8 commit'in 7'si oraya dokunmuştu, H2 düzeltmeleri de oraya girdi. Gövde notu birleştirmesi elle tekrarlanıyor | `worker.py:1012, 1024, 1044, 1053` | 5 |
| Her yeni yanıt alanı 8–10 vitest dosyasında elle fikstür güncellemesi istiyor. Sekiz ayrı test fabrikası var. Tip kayması ise yok (23 arayüz OpenAPI ile karşılaştırıldı) | F5 commit'i `25298af` | 5 |
| Uçtan uca testlerde 16 anlık `in sayfa.content()` kontrolü ve 19 sabit bekleme var. #52'de dalgalanma bu kalıptan çıktı | `tests/test_e2e_arayuz.py` | 5 |

Ayrıca:

- Her test koşusunda iki kullanımdan kaldırma uyarısı çıkıyor: anyio
  eklentisinin `CallSpec2`'si (pytest 10'da kalkacak) ve starlette
  TestClient'ın httpx'i ("`httpx2` kurun").
- Dal korumasında `strict: false`.
- `DEVIR.md`'nin son satırları bayat: "18 vitest", "`gh` kurulu değil" ve
  "depo özel" diyor; depo herkese açık (`gh repo view` ile doğrulandı).

## 3. İlkeler

**Kısıtlar (değişmez, ilk yol haritasından)**

- Worker yalnızca sahibi istediğinde açılır; kalıcı görev, servis ya da sunucu yok.
- Bot duvarı aşılmaz; engelli mağaza daha sık denenmez.
- Fiyat okuma ve uyarı kararı kural + istatistik kalır; karar yoluna dil modeli
  girmez.
- Çok kullanıcılı, PostgreSQL ve Docker kodu sökülmez; o yöne yeni iş de
  eklenmez.
- `.env` sahibinindir; içine o yazar.

**Bu tura özgü**

- Geliştirme sırasında gerçek mağaza sitelerine istek atılmaz. Motor işleri
  sahte çekiciyle ve kayıtlı sayfalarla sınanır (M8).
- Gerçek veritabanı yalnızca göç anında, önce yedeklenerek ve kopyada
  denenmiş göçle değişir.
- Ürün verisine dayanan bitti ölçütü sentetik veriyle ya da kopyada sağlanır.

**Çalışma düzeni** (aynı)

- Her görev ayrı dal ve PR; `main`'e CI yeşilken girer.
- Bir görev iki koşul sağlanmadan bitmiş sayılmaz:
  - Bitti ölçütleri karşılanmış olur.
  - `pytest` ve `ruff check` yeşil olur; arayüz değiştiyse `tsc`, `vitest` ve
    `eslint` de yeşil olur.
- İş kuralı servis katmanında yaşar. Arayüz, bot ve CLI aynı servis çıktısını
  gösterir.
- Şema değişikliği şu üçünü gerektirir: yeni Alembic göçü, gerçek veriyle göç
  testi ve önceden alınmış yedek.
- Görevde yazmayan davranış değişikliği yapılmaz; gerekli görülürse önerilir.

**Emek ölçeği:** K = en çok 1 gün · O = 2–4 gün · B = 5 gün ve üstü.

---

## 4. Aşamalar ve görevler

| Aşama | Ne | Ne zaman | Emek |
|---|---|---|---|
| 0 | Sahibinin kararları | Hemen | kod yok |
| 1 | Zemin: geliştirme sağlığı | Onaydan sonra ilk | ~7 gün |
| 2 | Tarama motoru: dürüst ve verimli | Aşama 1'den sonra | ~8 gün |
| 3 | Tek gerçek: kurallar servis katmanında | Aşama 2'den sonra | ~8 gün |
| 4 | Yüzlerde kaza ve boşluk | Aşama 3'ten sonra | ~6 gün |
| 5 | Tetikleyicili işler | Tetikleyicisi gelince | tek tek |

Aşama 1–4 sırayla yapılır. Aşama 1 önde, çünkü:

- G3 `worker.py`'nin uyarı bölümünü ayırıyor. Uyarıya dokunan görevler (M5,
  Y3, V2) ondan sonra küçülür. Motor görevleri de aynı dosyada olduğu için
  G3 önce biter.
- Arayüz görevleri (T1–T4) yeni bağımlılık sürümleriyle yazılır.

Aşama içinde birbirine dokunmayan görevler paralel yürüyebilir. Her görevin
"Dosyalar" satırı buna bakmak için.

### Aşama 0 — Sahibinin kararları

Yalnızca sistemle ilgili kararlar. **S1–S7 sahibi tarafından tablodaki
önerilerle onaylandı (4 Aralık 2026).** S3'te (a) seçildi. S6 bir depo
ayarı; sahibi açar.

| # | Karar | Onaylanan |
|---|---|---|
| S1 | **Engelde zincir dursun mu?** Bugün engel sayfası ya da 403/429 görülünce zincir cloudscraper'a, sonra gerçek tarayıcıya tırmanıyor; kodun belgesi bunun amacını bot koruma sayfalarını aşmak diye yazıyor. "Bot duvarı aşılmaz" ilkesiyle çelişiyor | Evet. Engel görülünce zincir durur, kaynak engelli sayılır. Üst katmana yalnızca "sayfa geldi ama fiyat yok, JS gerekebilir" durumunda geçilir. cloudscraper zincirden çıkar. Bazı kaynaklar okunmaz hâle gelebilir; etkisi M1 kaydıyla ölçülür |
| S2 | **Okuma alışkanlığı** (eski H3). M7'deki `tara --gunluk` geniş kapsamlı; `CLAUDE.md` bugün yalnızca istenince ve dar kapsamla (`--izleme`, `--set`) taramaya izin veriyor | Oturum başında Claude `durum --json` ile bayat fiyat sayısını söyler ve taramayı önerir; `tara --gunluk` yalnızca sahibi "evet" derse koşar. `CLAUDE.md`'ye "`--gunluk` istenince çalışabilir" diye eklenir. Kendiliğinden tarama yok |
| S3 | **Seyrek veride uyarı politikası** (F4'ten kalan) | (a) Kapsama düşükken DIP ve SAHTE_INDIRIM yazılmasın. Alternatif (b): hedefsiz izlemelerde "son doğrulanmış okumadan beri en az %X düşüş" varsayılan kuralı. Önerim (a): (b) yeni gürültü kaynağı olur |
| S4 | **Kayıtlı sayfa örnekleri nerede dursun?** (M8) | Ham sayfalar bugünkü gibi `hata_html/` altında kalır (`.gitignore:20`; bugün 70 sayfa var). Depo herkese açık (doğrulandı); oraya yalnızca küçültülmüş ve kişisel veriden arındırılmış parçalar girer |
| S5 | **Açık istekte geri çekilme.** `tara --izleme <id>` engelli kaynaktaki beklemeyi aşsın mı? | Yalnızca tek `--izleme <id>` isteğinde; `--set`, çok id, tur ve `--gunluk` aşmaz. Aşınca da tek istek atılır, engelde tırmanma olmaz (S1). Host başına en az 1 saat ara kalır |
| S6 | **Dal korumasında `strict: true`.** PR'ın CI'ı en güncel `main`'e göre koşsun mu? Bugün iki paralel PR ayrı ayrı yeşilken birlikte `main`'i kırabilir; örneğin aynı `down_revision`'a bağlı iki göç. Bu henüz yaşanmadı | Evet. Bedeli: `main` ilerlediyse PR yeniden koşar (~5 dk). Depo ayarı olduğu için sahibi açar |
| S7 | **CLI taraması uyarıyı iletsin mi?** Bugün `tara`nın ürettiği uyarılar worker açılana kadar bekliyor; `CLAUDE.md` "Telegram'a göndermez" diyor | Evet: `tara` sonunda bekleyen uyarılar sessiz saat kuralına uyarak iletilir; `CLAUDE.md` güncellenir (M5) |
| S8 | Önceki listeden devam edenler: H4 (web oturum süresi `.env`'de) ve F2 (Akakçe geçmiş araştırması; gerçek siteye istek gerektirir) | Değişiklik yok, sahibinde |

### Aşama 1 — Zemin: geliştirme sağlığı

#### G1 — Dependabot kuyruğunu boşalt *(K–O)* · soru 5

- **Sorun:** Beş büyük sürüm PR'ı kırmızı ve kuyruğu tıkıyor (bkz. §2).
  Sebepler:
  - #32 (plugin-react 6) vite 8 istiyor, #33 (vite 8) ise plugin-react 6
    istiyor; `npm ci` ERESOLVE ile düşüyor.
  - #36 (@vitest/ui 5) vitest 5 istiyor; paket zaten kullanılmıyor.
  - #34 (recharts 3) `FiyatGrafigi.tsx` 324 ve 326. satırlarda iki tip hatası
    veriyor.
- **Yapılacak:**
  - `@vitest/ui` kaldırılır, #36 kapanır.
  - vite 8 ile @vitejs/plugin-react 6 tek PR'da alınır.
    `dependabot.yml`'e `vite` ve `@vitejs/*` için büyük sürümleri de kapsayan
    bir grup eklenir.
  - recharts 3: `FiyatGrafigi.tsx` ve `SetGecmisGrafigi.tsx` düzeltilir.
    Davranışı uçtan uca grafik testleri doğrular; testler `.recharts-*` sınıf
    adlarına bağlı.
- **Bitti:**
  - Üç güncelleme `main`'de, CI yeşil.
  - #32, #33, #34 ve #36 birleşmiş ya da yerine geçen PR'la kapanmış.
  - `npm audit --omit=dev` sıfır açık.
- **Dosyalar:** `arayuz/package.json`, lock, `vite.config.ts`, iki grafik
  bileşeni, `.github/dependabot.yml`.

#### G2 — Tailwind 4 *(O)* · soru 5 · bağımlılık: G1

- **Sorun:** #35'te derleme `src/index.css`'te düşüyor (v4'te PostCSS
  eklentisi ayrı paket). Tailwind 4'te varsayılanı değişen sınıflar var:
  `shadow-sm` 3, yalın `rounded` 20, yalın `border` 78 kez geçiyor.
- **Yapılacak:**
  - `npx @tailwindcss/upgrade` ile başlanır.
  - `tailwind.config.js` içindeki dip, ucuz ve pahalı renkleri taşınır.
  - autoprefixer çıkar.
  - Görsel regresyon testi yok, ekranlar elle karşılaştırılır. Panel, detay,
    setler ve fırsatlar ekranlarının açık ve koyu temada önce/sonra ekran
    görüntüleri PR'a eklenir.
- **Bitti:** #35 kapanmış, CI yeşil, ekran görüntüleri PR'da.
- **Dosyalar:** `arayuz/` yapılandırma dosyaları, `src/index.css`, sınıf
  adı değişen bileşenler.

#### G3 — Uyarı üretimini `worker.py`'den ayır *(O)* · soru 5

- **Sorun:** `worker.py`'deki `Tarayici` sınıfı beş iş yapıyor:
  - kira ve kuyruk
  - kaynak okuma
  - ürün tarama
  - uyarı üretimi (~450 satır)
  - geçmiş ve aralık

  Her yeni "not satırı" özelliği aynı satırları düzenliyor (`{saglik}{tek_satici}`,
  `worker.py:1012, 1024, 1044, 1053`). Paralel çalışmada çakışma buradan çıkıyor.
- **Yapılacak:**
  - Uyarı üretimi yeni bir modüle taşınır, `keepmoney/uyari_uretimi.py`.
    Gidecekler:
    - `uyari_uret`'ten `_uyari_ekle`'ye kadarki metotlar
    - iletim erteleme yardımcıları
    - set ve alım sonrası yardımcıları
    - `_bozuk_kaynak_uyar` (`worker.py:733-766`)

    Davranış değişmez. `_baslik_isle` okuma yoluna ait, `worker.py`'de kalır.
  - Gövde notları tek fonksiyondan gelir: `govde_notlari(urun) -> list[str]`.
  - Testlerdeki `worker.utc_simdi` ve `worker.sessiz_saat_mi` yamaları yeni
    hedefe taşınır. Taşınmazsa yama sessizce boşa düşer.
- **Bitti:**
  - Hızlı koşu aynı test sayısıyla yeşil.
  - `worker.py`'de uyarı metni kurulmuyor.
  - `grep -nE 'setattr\(\w+, "(utc_simdi|sessiz_saat_mi)"' tests/`
    taramasındaki her isabet elle kontrol edilmiş. Testler modülü takma adla
    yamaladığı için (`w`, `wmod`, `worker_modulu`) düz grep yetmez.
- **Dosyalar:** `worker.py`, yeni `uyari_uretimi.py`, `tests/test_worker.py`,
  `tests/test_bot.py`, `tests/test_cli.py`.
- **Not:** Bu iş sürerken başka bir görev `worker.py`'ye dokunmaz.

#### G4 — Test uyarılarını sıfırla *(K)* · soru 5

- **Yapılacak:**
  - `pyproject.toml`'a `addopts = "-p no:anyio"` eklenir. Testler anyio'yu
    kullanmıyor.
  - httpx2 yerelde denenir. Uyarı kalkar ve tüm testler geçerse
    `requirements.txt`'te `httpx` yerine yazılır; geçmezse rapor edilir.
- **Bitti:** Hızlı koşu sıfır uyarıyla yeşil.
- **Dosyalar:** `pyproject.toml`, `requirements.txt`.

#### G5 — Uçtan uca testlerde bekleyen kontroller *(K)* · soru 5

- **Yapılacak:**
  - 16 adet `in sayfa.content()` kontrolü `expect(...).to_be_visible()`
    biçimine çevrilir.
  - 19 sabit bekleme, beklenen durumun `expect`'iyle değiştirilir.
  - Olumsuz kontrollerden önce olumlu bir sinyal beklenir.
- **Bitti:**
  - `grep -c "in sayfa.content()"` ve `grep -c wait_for_timeout` sıfır döner;
    gerekçeli istisnalar yorumla işaretli.
  - Tam paket yerelde arka arkaya üç kez yeşil.
- **Dosyalar:** `tests/test_e2e_arayuz.py`.

#### G6 — Vitest fikstür fabrikası ve sözleşme bekçisi *(K)* · soru 5

- **Yapılacak:**
  - Yeni `arayuz/src/__tests__/fabrika.ts`: tüm alanları varsayılanla dolu,
    `Partial` ile ezilebilen fabrikalar. Sekiz ayrı fabrika buna geçer.
  - Yeni `tests/test_arayuz_sozlesmesi.py`: `tipler.ts` arayüzlerini açık bir
    eşleme tablosuyla OpenAPI yanıt modelleriyle karşılaştırır. Fark varsa
    alanı söyleyerek düşer.
  - `/api/sistem/ozet`'e `response_model` eklenir.
  - Tip üretimine (openapi-typescript) geçilmez; ölçülen kayma sıfır.
- **Bitti:**
  - Yeni bir yanıt alanı tek fabrika dosyasına eklenerek bütün vitest
    paketinde geçer.
  - Sözleşme testi yeşil.
- **Dosyalar:** `arayuz/src/__tests__/`, `tests/`, `semalar.py`,
  `api/rotalar/sistem.py`.

#### G7 — Kuralları teste bağla *(K)* · soru 5

- **Yapılacak:**
  - AST testi, iki kural:
    - Alan modülleri (`analiz`, `karar`, `fiyat`, `zaman`) sqlalchemy,
      requests, fastapi, aiogram ve `.models` içe aktaramaz.
    - Yüzler (`cli`, `bot/`, `api/rotalar/`) sorgu kuramaz. Bugünkü
      istisnalar (§2) gerekçeli bir izin listesiyle başlar; T1 sayım
      sorgularını servise taşıdıkça liste küçülür.
  - Göç bekçisi: Alembic tek head'e sahip olmalı.
  - Yeni göç testleri `tests/gocler/test_<rev>.py` olarak ayrı dosyaya
    yazılır. Ortak yardımcılar o dizinin `conftest.py`'sine taşınır.
- **Bitti:** Kuralı bozan sahte bir içe aktarma testte düşüyor (testin
  testi). Bekçi testleri yeşil.
- **Dosyalar:** yeni `tests/test_katmanlar.py`, `tests/test_gocler.py`,
  yeni `tests/gocler/`.

#### G8 — Bayat belgeler *(K)* · soru 5

- **Yapılacak:**
  - `DEVIR.md`'nin son satırları ve "Her değişiklikten sonra" bölümü
    `CLAUDE.md` ile eşitlenir: hızlı koşu ile tam paket ayrımı.
  - `BACKLOG.md`'nin başına "arşiv, tamamlandı" notu konur.
  - `DEVIR.md`'deki "depo özel" ifadesi düzeltilir; depo herkese açık.
- **Bitti:** `DEVIR.md`'de "18 vitest", "`gh` kurulu değil" ve "depo özel"
  geçmez.
- **Dosyalar:** `docs/DEVIR.md`, `docs/BACKLOG.md`.

### Aşama 2 — Tarama motoru: dürüst ve verimli

#### M1 — Okuma denemeleri kalıcı kaydedilsin *(O)* · soru 1, 5

- **Sorun:** Bir kaynağın neden okunamadığı yalnızca o anki log'da kalıyor
  (`zamanlayici.py:91-100`). Kaynak tablosunda yalnızca son durum ve hata serisi
  tutuluyor. "Hangi mağaza ne zamandır, neden okunmuyor?" sorusunun cevabı yok.
- **Yapılacak:**
  - Her denemeye bir satır: `okuma_denemeleri` (kaynak, zaman, yöntem, HTTP
    kodu, sebep, süre, tur). Ürün tarayan her tura bir satır (boş turlar yazılmaz): `tarama_turlari` (başlangıç,
    bitiş, sayılar, tetik: tur / izleme / set / günlük).
  - 90 günden eski denemeler budanır.
  - `durum --json`'a `saglik_ozeti` eklenir: son 7 günde kaynak başına başarı
    oranı, son başarılı okuma ve en sık hata sebebi.
  - Yeni Alembic göçü; kopyada ileri/geri denenir, önce yedek alınır.
- **Bitti:**
  - Sahte çekiciyle koşan turdan sonra iki tabloda beklenen satırlar oluşur.
  - `durum --json` alanı testli.
  - Göç gerçek verinin kopyasında ileri ve geri çalışır.
- **Dosyalar:** `models.py`, `worker.py`, `zamanlayici.py`, `servisler/`
  (sağlık özeti), `cli.py`, yeni göç.

#### M2 — Engelde dur, kalıcı geri çekil *(O)* · soru 1, 5 · karar: S1, S5

- **Sorun:**
  - Engel görülünce zincir üç katman tırmanıyor (§2, `cekici.py:448-462`);
    her deneme üç istek.
  - `worker.py:725-726` hiçbir kaynaktan cevap gelmezse ürünü 30 dakika sonra
    yeniden kuyruğa alıyor. Süreç içi host cezası (5 → 60 dk,
    `throttle.py:89-90`) bunu worker açıkken saatte bire indiriyor. Yine de
    engelli mağaza günde ~24 deneme, ~72 istek alıyor. Bu "engelli mağaza
    daha sık denenmez" ilkesine aykırı.
  - Ceza bellekte. CLI'daki her `tara` yeni bir `Tarayici` ve yeni bir
    `HostThrottle` kuruyor (`cli.py:713`, `worker.py:137`); engelli host her
    çağrıda yeniden deneniyor.
- **Önkoşul karşılandı:** Cloudflare'in JS-algılama betiği eskiden normal
  sayfayı "engelli" yapıyordu (kod analizi §4 #1). Bu kuralla birleşseydi
  çalışan bir mağaza haftalarca beklemeye düşerdi. #62'de giderildi; M2'nin
  testleri bu betiği içeren bir sayfanın engel SAYILMADIĞINI da sınar.
- **Yapılacak:**
  - S1'e göre: engel (403/429/`engel_mi`) görülünce zincir durur.
  - Kaynak bazında kalıcı bekleme: `son_kontrol + min(2^(hata_serisi−3) gün,
    7 gün)`. Mevcut `hata_serisi` alanı kullanılır, yeni sütun gerekmez.
    Bekleme veritabanında olduğu için CLI ve worker aynı kurala uyar.
  - Ürünün tüm kaynakları beklemedeyse ürün aralığı en erken kaynağa göre
    kurulur.
  - Açık istekte (S5): bekleme yalnızca tek `tara --izleme <id>` isteğinde
    aşılır. `--set`, çok id, tur ve `--gunluk` aşmaz. Aşınca da tek istek
    atılır, engelde tırmanma olmaz; host başına en az 1 saat ara kalır.
- **Bitti:**
  - Test: 403 dönen kaynakta tek katman çağrılır (S1).
  - Test: S5'in tek `--izleme` istisnası ve 1 saatlik host arası.
  - Test: engelli kaynak üç başarısızlıktan sonra gün ölçeğinde ertelenir ve
    yedi günü aşmaz; başarılı okuma seriyi sıfırlar.
  - Test: yeni bir `Tarayici` örneğiyle de beklemedeki engelli kaynak
    çağrılmaz.
- **Dosyalar:** `cekici.py`, `worker.py`, `karar.py` (saf aralık hesabı).

#### M3 — Sayfa sınıflandırması dürüst olsun *(K)* · soru 1

- **Sorun:**
  - `cekici.py:96` yalnızca 403 ve 429'u eliyor. 500, 502 ve 503 gövdeleri
    ayıklayıcıya gidiyor, sonuç "fiyat yok" olarak kaydediliyor.
  - F7'nin başlık takibi bu sayfalarda da çalışıyor, bu yüzden geçici bir hata
    sayfası "ürün değişmiş olabilir" serisini besleyebilir.
- **Yapılacak:**
  - 5xx ayrı bir sebep olur ("sunucu-hatasi") ve okuma sayılmaz.
  - Başlık takibi yalnızca fiyat ya da stok sinyali olan sayfada çalışır.
- **Bitti:** Testlerde 503 gövdesi fiyat-yok sayılmaz ve `baslik_farkli_seri`
  artmaz.
- **Dosyalar:** `cekici.py`, `worker.py`.

#### M4 — Teyit okuması daha erken, ama aynı turda değil *(K)* · soru 1, 2

- **Sorun:** Koruma katmanının "beklemede" dediği fiyat sıçraması cevap
  alınmış sayılıyor (`worker.py:594-596`). Teyit bir sonraki olağan aralığa
  (3 saat, sabit fiyatta 24 saat) kalıyor. Worker elle açılıp kısa süre
  çalıştığı için teyit çoğu zaman hiç gelmiyor.
- **Yapılacak:**
  - Kaynaklardan biri beklemedeyse ürün aralığı `ARALIK_MIN_DK` (30 dk) olur.
  - Teyit zamanla ayrışır; aynı turda yeniden okuma yapılmaz. Aynı sayfa
    saniyeler sonra aynı ayıklayıcıdan geçerse yanlış okuma kendini teyit
    eder. `karar.py:161-163` bunu açıkça yasaklıyor.
  - `tara --gunluk` (M7) beklemedeki kaynağı en az 30 dk ara şartıyla
    yeniden okur.
- **Bitti:** Test: beklemede kalan kaynağın ürünü 30 dk sonraya kurulur;
  aynı tur içinde ikinci çağrı yapılmaz.
- **Dosyalar:** `worker.py`, `cli.py`.

#### M5 — Uyarılar beklemesin *(K–O)* · soru 2 · karar: S7

- **Sorun:**
  - `_uyarilari_ilet` yalnızca `tur_calistir` bittikten sonra çağrılıyor
    (`zamanlayici.py:90, 102`). Uzun bir turda ilk ürünün hedef uyarısı turun
    sonunu bekliyor.
  - `bekleyen_uyari` ölçümü artık hiç gitmeyecek eski uyarıları da sayıyor
    (F3'ten kalan).
  - CLI `tara` ile üretilen uyarıları hiçbir şey iletmiyor; iletimi yalnızca
    worker yapıyor (`zamanlayici.py:110-119`).
- **Yapılacak:**
  - İletim, tur sürerken belirli aralıkla ya da ürün başına tetiklenir.
  - Ölçüm yalnızca gidecek uyarıları sayar.
  - S7'ye göre `tara` sonunda bekleyen uyarılar iletilir (sessiz saat
    kuralı aynen); `CLAUDE.md`'deki "Telegram'a göndermez" cümlesi
    güncellenir.
  - Gönderimin bugünkü kuralları korunur (MIMARI K77):
    - Ağ hatası, zaman aşımı ve Telegram 5xx `GeciciHata`'dır. Ara iletimde
      de deneme sayacını yakmaz. İletim döngüsünü durdurur ama taramayı
      durdurmaz; bekleyenler bir sonraki tetikte yeniden denenir.
    - Gece ertelemesi (`iletim_sonrasi`) olan uyarı ara iletimde de bekler.
      Erteleme yalnızca ACİL uyarısı gerçekten yazılınca kalkar.
- **Bitti:**
  - Testte ilk ürünün uyarısı ikinci ürün taranmadan iletim kuyruğundan
    çıkar.
  - Ölçüm testli.
  - CLI taramasından sonra uyarı sahte postacıya gider (S7).
  - Ara iletimde `GeciciHata` gelince tarama sürer, sayaç artmaz.
- **Dosyalar:** `zamanlayici.py`, `worker.py`, `cli.py`, `bot/gonderici.py`,
  `CLAUDE.md`.

#### M7 — `tara --gunluk` *(K)* · soru 2, 4 · karar: S2

- **Sorun:** Okuma günü sistemin tek darboğazı. Bugün okunmamış ürünleri tek
  komutla taratmanın yolu yok. `tara` ya tam tur yapıyor ya da tek tek id
  istiyor.
- **Yapılacak:**
  - `tara --gunluk [--sure DK]`: bugün (Türkiye günü) hiç okunmamış aktif
    ürünler önce gelir, süre dolunca durur.
  - Seçim servis katmanında yapılır: `bugun_okunmamis_urunler`.
  - Engelli kaynaklar M2'ye uyar.
- **Bitti:** Test: bugün okunmuş ürün seçilmez, süre sınırı turu keser, JSON
  çıktısı ürün listesi verir.
- **Dosyalar:** `cli.py`, `servisler/` (seçim), `CLAUDE.md` (komut listesi).

#### M8 — Kayıtlı sayfa korpusunu worker'a bağla *(K)* · soru 1, 5 · karar: S4

- **Sorun:** Şu işler gerçek sayfa örneği olmadan ölçülemiyor ve sınanamıyor:
  - ayıklayıcı ve site kuralları
  - F7 eşikleri
  - Amazon ve Trendyol/HB sorunları (DEVIR §4.3–4.4)

  Geliştirmede gerçek siteye istek atılmıyor. Elde `hata_html/` altında 70
  gerçek sayfa var (`.gitignore`'da). `betikler/kaynak_dene.py` `--html-kaydet`
  ve ağsız `--incele` seçeneklerini zaten sunuyor; worker bu yolu kullanmıyor.
- **Yapılacak:**
  - Sahibinin başlattığı taramada başarısız ya da işaretli okumanın sayfası
    `hata_html/<host>/<sha1>.html` altına yazılır. Üst sınır ve
    budama vardır.
  - `kaynak_dene --incele` bir klasördeki bütün sayfaları ağsız koşar.
  - Depoya girecek küçültülmüş örnekler S4'e göre `tests/sayfalar/` altına
    konur. **Yapıldı** (`v5-kayitli-sayfalar`): 10 örnek, testleri
    `tests/test_v5_kayitli_sayfalar.py` (boyut tavanı ve kişisel veri
    kalıpları dahil).
- **Bitti:**
  - Sahte çekiciyle başarısız okuma bir dosya bırakır ve sınırı aşmaz.
  - Klasörlü `--incele` testli ve ağ çağırmıyor.
- **Dosyalar:** `worker.py`, `betikler/kaynak_dene.py`, `.gitignore` (gerekirse).

### Aşama 3 — Tek gerçek: kurallar servis katmanında

#### T1 — Tek hesap özeti *(O)* · soru 1, 4

- **Sorun:** "Kaç izleme, kaçı hedefte, toplam ne?" sorusunu üç yüz ayrı
  hesaplıyor. Bot `/durum` toplamı kendisi topluyor ve duraklatılan, alınan,
  bayat fiyatları da katıyor (`bot/kartlar.py:146-158`).
- **Yapılacak:**
  - `servisler/ozet.py::hesap_ozeti` eklenir. CLI `durum`, bot `/durum` ve web
    panel kutuları bunu gösterir.
  - Bayat ve duraklatılmış izlemeler toplamın dışında kalır, dışarıda kalan
    sayısı ayrıca verilir.
- **Bitti:** Üç yüzün aynı veriyle aynı sayıyı verdiğini gösteren test.
  Botta yerel toplam kalmaz.
- **Dosyalar:** `servisler/ozet.py` (yeni), `bot/kartlar.py`, `cli.py`, ilgili
  API rotası, `arayuz/` panel.

#### T2 — Fiyat durumu ve gerçek yaş her yüzde *(K–O)* · soru 1

- **Sorun:**
  - "Fiyat neden yok?" (engelli / stokta yok / bekliyor / bayat) yalnızca set
    karşılaştırmasında söyleniyor.
  - Fiyatın okunduğu gün son kontrol günüyse `fiyat_bayat_gun` boş dönüyor
    (`servisler/urun.py:45-59`). Worker kapalıyken bugün okunmuş fiyatla dün
    okunmuş fiyat ayırt edilmiyor.
  - Şemada `fiyat_eski` yok.
- **Yapılacak:**
  - `UrunOzet`'e `fiyat_durumu` (tek kaynaklı neden metni) ve `fiyat_eski`
    eklenir.
  - Yaş, son kontrol gününe göre değil, fiyatın okunduğu ana göre söylenir.
    Bu, B1'in metnini değiştirir; onay bu belgeyle verilir.
- **Bitti:** Servis testleri; CLI, web ve bot aynı metni gösterir.
- **Dosyalar:** `servisler/urun.py`, `semalar.py`, yüzler.

#### T3 — Set üyesi toplama giriyor mu? *(K)* · soru 3

- **Sorun:**
  - Set özeti üye fiyatını gösteriyor (`servisler/setler.py:266-283`). Ama
    bayat fiyatlı, fiyatsız ya da şu an satın alınamayan üye toplama
    girmiyor ve satırda bu söylenmiyor. `toplama_girer` yalnızca
    karşılaştırma tablosunda var (`servisler/setler.py:345`).
  - Karşılaştırma satırında çelişki var: STOKTA_YOK üyede `hedefte` True
    iken `toplama_girer` False olabiliyor. `izleme.hedefte_mi` satın
    alınabilirliğe bakmıyor, `setler.uye_fiyati` bakıyor (kod analizi §4,
    "Servis").
- **Yapılacak:**
  - Set özetinin üye satırına `toplama_girer` ve `disarida_sebebi` eklenir
    (`eski_fiyat`, `fiyat_yok`, `satin_alinamaz`). İkisi de `uye_fiyati`
    kuralından türetilir; ayrı bir kural yazılmaz. CLI, web ve bot bunu
    gösterir.
  - Satırdaki çelişki kalkar: toplama girmeyen üyede ya `hedefte` False
    olur ya da `disarida_sebebi` yanında gösterilir. Hangisi seçilirse
    MIMARI'ye karar olarak yazılır.
- **Bitti:**
  - Bayat, fiyatsız ve STOKTA_YOK üyeyle servis testi.
  - Değişmez kural testi: `toplama_girer` olan üyelerin etkin fiyatlarının
    kuruş toplamı (`kurusla_topla`, K78) özet toplamına eşittir.
- **Dosyalar:** `servisler/setler.py`, `semalar.py`, `cli.py`, `arayuz/`.

#### T4 — Arayüzün kendi hesapladığı kurallar servise *(O)* · soru 1

- **Sorun:** Bazı kuralları arayüz kendisi hesaplıyor:
  - F6'daki güçlü tek satıcı koşulu (`sayfalar/IzlemeDetay.tsx:320`,
    `ikinci_fiyat > son_fiyat * 1.5`)
  - medyan farkı, beş yerde ayrı ayrı (`IzlemeKarti.tsx:42`,
    `IzlemeTablosu.tsx:103`, `Firsatlar.tsx:99`, `siralama.ts:139`,
    `tooltipVerisi.ts:37`)
  - sabit "7 gün" ve dip süzgeci (yüzler bakışının bulgusu; lead satırını
    görmedi)

  Bot ve CLI aynı cevabı veremiyor.
- **Yapılacak:** Her kural servis çıktısında alan olur, arayüz yalnızca
  gösterir.
- **Bitti:** `arayuz/src` içinde bu eşiklerin sabiti kalmaz; servis testleri
  ve vitest güncel.
- **Dosyalar:** `servisler/`, `semalar.py`, `arayuz/src`.
- **Sıra:** G1–G2 bağımlılık güncellemelerinden sonra (Aşama 1'de).

#### T5 — `tara` ürün başına sonuç versin *(K)* · soru 4 · bağımlılık: M1

- **Sorun:** `cli.py:740-745` yalnızca sayı döndürüyor.
- **Yapılacak:** JSON ve metin çıktısında ürün başına satır: yeni fiyat ya da
  sebep, yöntem, sonraki deneme zamanı.
- **Bitti:** CLI testi; `CLAUDE.md` özet akışı bu çıktıyı kullanır.
- **Dosyalar:** `cli.py`, `worker.py` (`TaramaSonucu`).

### Aşama 4 — Yüzlerde kaza ve boşluk

#### Y1 — Telegram'da tek elle güvenlik *(K–O)* · soru 4

- **Sorun:**
  - "Takipten çıkar" onaysız siliyor (`bot/uygulama.py:468-485`).
  - "Hedefi değiştir"den sonra "Mağazaya git" düğmesi geri gelmiyor (D3'ten
    kalan).
  - "Hedef güncellendi" bildirimi tutarı "45,000 ₺" biçiminde yazıyor
    (`bot/uygulama.py:251`).
  - `/liste` id göstermiyor.
- **Yapılacak:**
  - Silme iki adımlı olur: onay düğmesi ve vazgeç.
  - Klavye geri yüklenir.
  - Tutarlar tek `tl()` biçimine geçer.
  - `/liste` id gösterir.
- **Bitti:** Bot testleri: onaysız silme yok; hedef sonrası klavye ilk hâliyle
  aynı.
- **Dosyalar:** `bot/uygulama.py`, `bot/kartlar.py`.

#### Y2 — Söz verilen süreler gerçeği söylesin *(K)* · soru 4 · bağımlılık: M1

- **Sorun:** Bazı metinler "birkaç dakika içinde" diye söz veriyor
  (örnek `bot/kartlar.py:473`). Worker elle açıldığı için bu sözler çoğu zaman
  tutmuyor.
- **Yapılacak:** Metinler, worker'ın son tur zamanına (M1'in
  `tarama_turlari` tablosu) göre koşullu olur. Bugün kodda "worker açık mı"
  bilgisi yok.
- **Bitti:** Worker kapalı ve açık iki durum için metin testi.
- **Dosyalar:** ilgili servis, bot ve arayüz metinleri.

#### Y3 — Küçük hatalar *(K)* · soru 1, 4

- **Yapılacak:**
  - `hedef` ve `aldim` eksi tutarı işaretsiz okuyor (`parse_tl("-500")` 500
    dönüyor). Eksi tutar reddedilir.
  - Kişisel veri dökümüne `kilitli_fiyat`, `kilit_ts` ve `ek_maliyet`
    eklenir.
  - Fiyatı okunamayan kilitli izlemeye "kaynak bozuk" uyarısı gitmez (E1'den
    kalan).
- **Bitti:** Her biri için test.
- **Dosyalar:** `cli.py`, `fiyat.py`, `servisler/`, `worker.py`.

#### Y4 — CLI ve API boşlukları *(O)* · soru 4

- **Sorun:** Web ve botta olup CLI'da olmayan işler var:
  - uyarıyı okundu işaretlemek
  - uyarıları izlemeye ya da türe göre süzmek
  - set adı ve bütçesini güncellemek
  - susturmak
  - Akakçe karşılığı arayıp eklemek

  Sahibi uygulamayı çoğunlukla Claude üzerinden CLI ile kullanıyor.
- **Yapılacak:**
  - Yeni komutlar: `uyari-okundu`, `uyarilar --izleme/--tur`, `set-guncelle`,
    `sustur`, `kaynak-ara` / `kaynak-ekle`.
  - Hepsi mevcut servisi çağırır.
  - Veri değiştirenler `CLAUDE.md`'deki "veriyi değiştirir" listesine girer.
- **Bitti:** Komut başına CLI testi; `CLAUDE.md` güncel.
- **Dosyalar:** `cli.py`, `CLAUDE.md`.

### Aşama 5 — Tetikleyicili işler

| # | İş | Tetikleyici | Emek |
|---|---|---|---|
| V1 | **Bitti (MIMARI K82).** Çok kaynaklı geçmiş: günlük seri o gün hangi kaynak okunduysa ona kayıyor. Kaynak başına günlük en düşük değer tutulur, seri bunlardan kurulur | Bir ürüne ikinci kaynak eklendiğinde ya da F2'den önce | O |
| V2 | **Bitti (#95, MIMARI K80).** S3 kararına göre seyrek veri uyarı politikası. SAHTE_INDIRIM'e DIP'teki fren ve gün şartı da eklenir | S3 cevaplanınca | K |
| V3 | **Ölçüldü, eşik değişmedi ([`F7_OLCUMU.md`](F7_OLCUMU.md), `betikler/f7_olc.py`).** %50 ortak belirteç 71 sayfada pay içinde: aynı ürün ≥ 0,62, farklı ürün ≤ 0,46. Renk varyantı (üst küme başlık) hiçbir eşikte yanmıyor; karar sahibinde. "2 okuma" eşikleri ölçülemedi: sayfalarda başlık/yöntem dalgalanması yok, okuma geçmişi tutulmuyor | M8'den sonra; bugün 70 sayfa var | K |
| V4 | Hiç sınanmamış site kuralları (eski F8). **sinerji sınandı ve düzeltildi** (3 gerçek sayfa; seçici hiç tutmuyordu, tükenmiş üründe 1,00 TL yer tutucu okunuyordu — DEVIR §4.3). incehesap, itopya, mediamarkt, cimri, tebilon: gerçek sayfa yok, bekliyor | O siteden ilk gerçek link eklendiğinde | K |
| V5 | Amazon'da fiyatın HTML'de olmadığı sayfalar; Trendyol/HB kanonik URL kuralı (DEVIR §4.3–4.4). **Amazon ölçüldü:** 18 sayfada öne çıkan teklif (buybox) yok, ürünün kendi fiyatı HTML'in hiçbir yerinde yok → hiçbir şey eklenmedi; ayrı sınıflama `teklif-yok` **uygulandı** (MIMARI K83; stokta yok yolundan, yeni durum kodu yok). **Trendyol/HB kanonik:** kanıt yok, dokunulmadı; HB Akamai duvarı artık engel imzası (10/10 `engelli`). n11'in boş fiyat kutusu için gömülü veri okuması eklendi (DEVIR §4.3) | M8'den sonra; `hata_html/`'de 31 Amazon sayfası hazır | K–O |
| V6 | Tur içinde mağazaları serpiştirmek (eski M6). **Tetiklendi (5 Aralık 2026):** M1 verisi turun ~%80'inin uyku olduğunu gösterdi. Yeniden yapılanma gerekmiyor (44 ürünün 44'ü tek kaynaklı; yalnızca ürün sırası yetiyor): iş O1 + O2 olarak Aşama 6'ya taşındı. Kaynak düzeyinde serpiştirme ancak çok kaynaklı ürünler çoğalırsa | Aşama 6, O2 | O |

### Aşama 6 — Hız ve verim (optimizasyon incelemesi, 5 Aralık 2026)

Projenin tamamı ölçülerek incelendi (gerçek veritabanının kopyası, iki yıllık
sentetik büyütme, `hata_html/`'deki 71 kayıtlı sayfa, CI koşu süreleri; ağa
çıkılmadı). Sonuç iki yerde toplandı: **tarama turunun ~%80'i uyku** ve
**uçtan uca testlerde test başına 1,56 sn sabit kayıt maliyeti**. Veritabanı,
bellek, disk, API ve alan katmanında iki yıllık birikimde bile bozulan bir
şey bulunmadı; oradaki fikirler §7'de gerekçesiyle duruyor.

**Ölçülen taban (4 Aralık `tara --gunluk` turu, `tarama_turlari` #1):**
534 sn, 40 ürün, 27 deneme, 13 erteleme.

| Kalem | Süre | Pay |
|---|---|---|
| Gerçek çekim (`okuma_denemeleri.sure_ms` toplamı) | 104 sn | %20 |
| Cezalı hostun kalan cezasını uyuyarak beklemek (tek seferde) | 154 sn | %29 |
| Aynı hosta art arda gelen ürünler arasında nezaket aralığı | ~276 sn | ~%52 |

Ağ dışı iş ürün başına 25 ms (iki yıllık veride 70 ms), 16 sorgu, 3,1
commit: turda 1–3 sn, yani darboğaz değil. Aşağıdaki kazançlar bu tek turun
sırası ve süreleriyle kurulan benzetimden gelir; sahada ölçülmedi.

#### O1 — Cezalı host beklenmez, ertelenir *(K)* · **bitti (#111, MIMARI K84)**

- **Sorun:** Engel yiyen hosta 300 sn ceza yazılır, ama erteleme kararı
  yalnızca "kalan bekleme > 180 sn"dir (`throttle.py:58-59`). Ceza 180 sn'nin
  altına inince aynı hostun sıradaki kaynağı ertelenmek yerine uyunarak
  beklenir (`worker.py:552` geçer, `:591` uyur). Ölçülen turda 154 sn uyku;
  ceza bitiminde yeniden denenen iki host da yine engellendi (2/2) ve cezası
  600 sn'ye katlandı.
- **Yapılacak:** Ceza ile olağan aralık bugün aynı alana (`_musait`) yazılıyor
  ve ayırt edilemiyor; `_ceza` da ceza bittikten sonra sıfırlanmıyor.
  `cezalandir` ayrı bir `_ceza_bitis[host]` yazar; `ertelenmeli_mi` = "ceza
  sürüyor" ya da "bekleme > `MAX_KUYRUK_BEKLEME`". Eşik yok: engelleyen mağaza
  aynı turda ikinci kez denenmez (K8 ile aynı yön).
- **Bitti:** Birim testi: `cezalandir(host)` sonrası saat 130 sn ve 290 sn
  ilerletildiğinde `ertelenmeli_mi(host)` True; ceza bitince olağan aralık
  beklemesi ertelenmez; `kaynak_oku` uyumadan erteleme döner. Sahada: sonraki
  `tara --gunluk` turunda ardışık iki deneme arasında 60 sn'den uzun boşluk yok.
- **Kazanç:** 534 → ~390 sn; engelleyen hosta tur başına bir istek daha az.
- **Bilinen sınır:** Host düzeyinde kalıcı bekleme yok (M2 kaynak başına ve
  seri ≥ 3'te başlar). O1 bunu ne açar ne kapatır; kalıcı engelleyen çok
  kaynaklı hostta kaynakların tek tek beklemeye girmesi daha çok koşu alır.
- **Dosyalar:** `throttle.py`, `worker.py`.

#### O2 — Öncelik sırasıyla "hostu hazır olanı seç" *(K–O)* · **bitti (#111, MIMARI K84)**

- **Sorun:** Tur ürünleri seçim sırasıyla tek tek tarar; sıra hostu bilmez.
  Aynı host arka arkaya gelince her ürün 20–40 sn uyur: turun ~%52'si.
- **Yapılacak:** Her adımda öncelik sırasındaki ilk "hostu hazır" ürün alınır;
  hiçbiri hazır değilse en erken hazır olana kadar uyunur. Öncelik sırasını
  üreten yerler (`Tarayici.taranacak_urunler`, `servisler/tarama.py`)
  değişmez; onların çıktısı girdidir. Saf karar `karar.py`'de yeni bir işlev,
  tek çağrı noktası `Tarayici`'de bir üreteç; üç döngü ona geçer
  (`worker.py` `tur_calistir`, `cli.py` `--gunluk`, `cli.py` `--set/--izleme`).
  `--gunluk` döngüsü sıra numarasına bağlı ("kalan" listesi, `--limit`);
  kimlik ve sayaç üzerinden yeniden yazılır. Kira ve commit birimi aynı kalır.
- **Neden statik serpiştirme değil:** Katman içi (odak / diğer) statik
  serpiştirme 261 sn veriyor, çünkü odak katmanında tek host 5 ürün taşıyor.
  Dinamik kural 169 sn veriyor ve son odak ürünün bitişi bugünkü sırayla aynı
  (155'e karşı 157 sn): odak ürün, hostu hazırken hiçbir zaman odak dışı
  ürünün arkasında beklemez.
- **Bitti:** Saf işlevin birim testi (hazır host varken bekleyen seçilmez;
  eşit hazırlıkta öncelik sırası korunur; girdi kümesi = çıktı kümesi) ve
  mevcut `--gunluk` / `--sure` / `--limit` testleri yeşil. Sahada: aynı engel
  durumunda 40 ürünlük tur `tarama_turlari`'nda ≤ ~4 dk.
- **Ölçülen (5 Aralık `tara --gunluk`, 37 ürün, aynı engel durumu):** tur
  145 sn, çekim 76 sn, denemeler arası en uzun boşluk 21 sn (önce 154 sn).
- **Kazanç:** O1 ile birlikte 534 → ~170 sn (−%68). En kalabalık host yeniden
  okunur hale gelirse ~380–460 sn (varsayıma duyarlı); alt sınırı o hostun
  kaynak sayısı × nezaket aralığı belirler.
- **Dosyalar:** `karar.py`, `worker.py`, `cli.py`.

#### O3 — Uçtan uca testte kayıt adımı `networkidle` beklemesin *(K)* · **bitti (#110)**

- **Sorun:** 96 testin 88'i `_kayit_ol` ile arayüzden hesap açar;
  `test_e2e_arayuz.py:195` `goto(..., wait_until="networkidle")` tek başına
  574 ms (500 ms sessizlik beklemesi). CI'ın PR darboğazı `uctan-uca` (~270 sn).
- **Yapılacak:** Yalnızca o satırda `domcontentloaded`; sonraki tıklama öğeyi
  zaten bekler. Dosyadaki diğer 49 `networkidle`'a dokunulmaz (ölçülmedi).
- **Bitti:** `tests/test_e2e_arayuz.py` üç ardışık koşuda yeşil ve süre
  ≤ ~160 sn (bugün 199,5 sn).
- **Kazanç:** −44 sn (−%22), kapsam değişikliği sıfır.
- **Ölçülen:** üç ardışık yerel koşu 154,9 / 156,1 / 157,1 sn, 96 test yeşil.

#### O4 — Test HTTP sunucusu kapanışı 0,5 sn beklemesin *(K)* · **bitti (#110)**

- **Sorun:** `tests/test_kaynak_dene.py:81` ve `tests/test_kurulum.py:478`
  `serve_forever()` varsayılan yoklama aralığıyla; her kapanış tam 0,5 sn.
- **Yapılacak:** `serve_forever(poll_interval=0.01)`.
- **Bitti:** Hızlı koşunun `--durations=25` çıktısında 0,50 sn'lik kapanış
  satırı kalmaz. **Kazanç:** −5,5 sn.

#### Tetikleyicili

| # | İş | Tetikleyici | Emek |
|---|---|---|---|
| O5 | Engellenen (403/429) Playwright yanıtında fiyat seçicisi beklenmez (`cekici.py:582-583`). Engelli çekim ort. 8,7 sn, başarılısı 3,6 sn; ölçülen turda 5 deneme = 43 sn. Risk: kendiliğinden çözülen doğrulama sayfası bekleme sayesinde okunuyor olabilir, veri yok | O1 + O2 sonrası bir turda hâlâ ≥ 3 engelli Playwright denemesi varsa | K |
| O6 | `ayikla.cikar` sayfayı bir kez ayrıştırsın (bugün 6–7, çekiciyle ~10 tam ayrıştırma; 1,4 MB sayfada 0,7–0,9 sn CPU, 40 MB geçici bellek). Bitti ölçütü: kayıtlı sayfaların hepsinde çıktı öncesiyle birebir aynı | O2 sonrası ürün başı ağ dışı süre turun ≥ %10'u olursa | K–O |
| O7 | Uçtan uca testlerde hesabı API ile açmak (çerez tarayıcı bağlamına geçiyor, 12/12 doğrulandı; ek −48 sn). Arayüzden kayıt bugün yalnızca örtük sınanıyor; ayrı bir kayıt testi yazılması gerekir | `windows` işi kalıcı olarak ~170 sn'nin altına inerse ya da yerel tam paket süresi dert olursa | K |

**Sahibine notlar (görev değil):**

- Yerel panelin servis ettiği `statik/` paketi 3 Aralık derlemesi; sonrasında
  arayüze 11 commit girdi ve eklenen 7 metinden 6'sı o pakette yok.
  `KEEPMONEY_ARAYUZ_DIZINI` elle başka yere çevrilmediyse panel bayat;
  kurulum adımı (`kur`) yeniden koşulunca güncellenir.
- `data/` altında 21 Ağustos'tan kalma dokuz dosya (~1,1 MB) DEVIR §5.18
  deneyinin artığı: eski şema, sıfır izleme, yalnızca test hesapları.
  Silinebilir. `hata_html/` (44 MB) silinmemeli: V3, V5 ve O6 ölçümlerinin
  tek gerçek sayfa külliyatı.

---

## 5. Başarı göstergeleri

| Gösterge | Bugün | Hedef |
|---|---|---|
| Engelli kaynağa günlük HTTP isteği (worker açıkken) | ~72 (24 deneme × 3 katman) | en çok 1 (M2) |
| CLI taramasından Telegram'a giden uyarı | 0 | hepsi (S7, M5) |
| Geçmişi ve sebebi saklanan başarısız deneme | yok (yalnızca son durum) | hepsi, 90 gün (M1) |
| Bot, CLI ve web "liste toplamı" farkı | var | yok (T1) |
| Onaysız silme yolu | 1 | 0 (Y1) |
| Arayüzde kural sabiti (1,5 kat, 7 gün…) | 4+ | 0 (T4) |
| Kırmızı Dependabot PR'ı | 5 | 0 (G1–G2) |
| Test koşusundaki kullanımdan kaldırma uyarısı | 2 | 0 (G4) |
| Uçtan uca testte anlık kontrol + sabit bekleme | 16 + 19 | 0 (G5) |
| Yeni yanıt alanı için dokunulan vitest dosyası | 8–10 | 1 (G6) |
| `worker.py` satırı | 1436 | ~1000 (G3) |

## 6. Kontrol noktaları

1. **Aşama 2 bittiğinde:** M1 kaydıyla bir haftalık gerçek tur verisi
   okunur. S1 (engelde durma) etkisi ve tur süresi ölçülür; V6 ve Aşama 5'in
   sırası buna göre değişebilir.
2. **Aşama 3 bittiğinde:** Bir yüzde görünen her sayının servis kaynağı
   tek mi? `arayuz/src` ve `bot/` taranır. **Yapıldı (#96):** yedi yerdeki
   beş kural kopyası kaynağına bağlandı; denetim ve bilerek bırakılanlar
   [`KONTROL_NOKTASI_2.md`](KONTROL_NOKTASI_2.md)'de.
3. **İlk gerçek uyarıda:** M5'in gecikmesi ve S3 politikası gerçek veriyle
   gözden geçirilir.

## 7. Çıkarılanlar

| Fikir | Neden çıktı |
|---|---|
| Uyarı kararına dil modeli | İlke: karar yolu kural + istatistik |
| Worker'ı kalıcı yapmak, zamanlanmış görev | Sahibinin kısıtı; okuma günü S2 + M7 ile artıyor |
| Engelli mağaza için daha güçlü çekici ya da proxy | İlke: bot duvarı aşılmaz |
| Çok kullanıcı, PostgreSQL ve Docker yönünde iş | İlke |
| Teyidi aynı turda yeniden okumak (ilk M4 önerisi) | Aynı sayfa aynı ayıklayıcıdan geçince yanlış okuma kendini teyit eder (`karar.py:161-163`) |
| Her Claude oturumunda kendiliğinden tarama | "Yalnızca istendiğinde" kuralı; S2 bunun yerine öneri getiriyor |
| Yeni ürün özelliği (kategori, şablon, tasarruf defteri) | Bu tur sistem turu; ilk yol haritasında gerekçeyle çıkarıldı |
| TS tiplerini OpenAPI'den üretmek | Ölçülen kayma sıfır; asıl dert fikstür tekrarı (G6) |
| `cli.py`, `servisler/izleme.py`, `semalar.py`'yi bölmek | Çakışma oralarda değil; sıcak nokta `worker.py` (G3) |
| pytest-xdist | Kurulu değil, kazanç ölçülemedi; PR süresini `uctan-uca` ve `windows` belirliyor. Hızlı koşu ~2 dk'yı geçerse yeniden bakılır. (Uçtan uca testlerde API ile giriş 5 Aralık'ta ölçüldü: O3 ve O7) |
| WAL + `synchronous=NORMAL` | 40 ürünlük turda 2,83 → 2,50 sn; tur 534 sn. `data/` altındaki elle dosya kopyası yedekleri WAL'da güvensiz olur |
| `price_readings` budama ya da seyreltme, VACUUM | İki yılda 5 MB (günde bir okuma) ya da 38 MB (günde sekiz); boş sayfa yok. Geçmiş ürünün varlığı (K39) |
| Yeni indeks, API önbelleği, sayfalama | N+1 yok; 40 izlemede en yavaş uç 10 ms, iki yıl sonra 28 ms |
| "Son fiyat zamanı" sorgusunu ürün başına `LIMIT 1` yapmak | Bugün 7 ms kazanç. `price_readings` > ~50.000 satır ya da `/api/izlemeler` medyanı > 50 ms olursa yeniden bakılır; eşdeğerlik yalnızca SQLite'ta doğrulandı |
| Commit sayısını azaltmak (ürün başına 3,1) | Tüm ağ dışı tur yükü 1–3 sn; kira ve commit birimi K67'nin güvencesi |
| Tarama için eşzamanlılık ya da iş parçacığı | Sınır host başına nezaket aralığı; O2 tek iş parçacığıyla idealin 2–20 sn yakınına geliyor. SQLite tek yazar |
| Playwright'ta görsel/font/CSS engelleme | Ölçülmedi; başarılı çekim zaten 3,6 sn. Bot tespiti riski |
| Arayüz paketini bölmek, recharts'ı değiştirmek | Yerel ağ; recharts zaten tembel yükleniyor |
| `gunluk_minimumlar` yinelemesini önlemek, `alerts` budama, log döndürme | Ürün başı ağ dışı yük 25–70 ms; 525 uyarıda uç 8,5 ms; log dosyası yok |
| Python kilit dosyası | CI'ın en yeni sürümü kurması bilinçli politika; G4 bilinen iki riski kapatıyor |
| mypy/pyright, kapsam ölçümü | Kurulu değil, ilk gürültü ölçülemedi; ihtiyaç doğarsa ayrı karar |
| Yeni güvenlik işi | Tehlikeli çağrı yok, iki audit CI'da sıfır, yalnızca 127.0.0.1'e bağlanıyor |

## 8. Asla

İlk yol haritasının listesi aynen geçerli. Ek olarak:

- Geliştirme ya da test sırasında gerçek mağaza sitelerine istek atmak.
- Kayıtlı ham sayfaları herkese açık depoya koymak.
- Başarısız okumayı "fiyat yok" gibi bir okuma sonucu saymak.

## 9. Riskler

| Risk | Sonucu | Karşılığı |
|---|---|---|
| M1 tabloları büyür | SQLite dosyası şişer | 90 günlük budama; tur başına tek satır |
| M2 gerçekten açılmış bir mağazayı geç fark eder | Fiyat birkaç gün gecikir | Bekleme en çok 7 gün; S5 açık istekle aşılır |
| S1'de zincir engelde durunca bazı kaynaklar okunmaz | Okunan kaynak azalır | M1 kaydıyla ölçülür; okunmayan kaynak dürüstçe "engelli" görünür |
| T1/T4 sırasında yüzlerin metni değişir | Alışılmış ekran değişir | Değişen metinler PR'da listelenir |
| G3 taşımasında test yamaları eski hedefte kalır | Testler geçer ama saat sabitlenmez | Bitti ölçütündeki grep; taşıma sırasında başka iş `worker.py`'ye dokunmaz |
| Tailwind 4 sessiz görsel kayma yapar | Ekranlar bozulur, test yakalamaz | Önce/sonra ekran görüntüleri (G2) |
| Emek tahminleri iyimser (toplam ~29 gün) | Tur uzar | Aşama sonlarındaki kontrol noktaları; Aşama 4 kısaltılabilir |

## 10. Onay

Sahibi 4 Aralık 2026'da onayladı:

- Aşama 1–4'ün bu sırayla yapılması.
- Aşama 5'in tetikleyicileriyle beklemesi.
- §7 ve §8'deki listeler.
- S1–S7 kararları, tablodaki önerilerle.
