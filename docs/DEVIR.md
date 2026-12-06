# Devir Dokümanı — KeepMoney

Bu belge projenin devir notudur: projeyi devralan birinin (ya da aylar sonra
geri dönen yazarın) ihtiyaç duyduğu bağlam. Burada duran şey "ne var" değil,
**"neden öyle" ve "sırada ne var"**. Kod zaten okunabilir; kaybolan şey karardır.

Beş belge birlikte okunur:

| Belge | Ne anlatır |
|---|---|
| **DEVIR.md** (bu) | Durum, sıradaki iş, tuzaklar, çalışma ritmi |
| [`YOL_HARITASI.md`](YOL_HARITASI.md) | Onaylı plan: aşamalar, görevler, bitti ölçütleri, bekleyen kararlar |
| [`MIMARI.md`](MIMARI.md) | 81 tasarım kararı ve gerekçesi (K1–K81) |
| [`CALISTIRMA.md`](CALISTIRMA.md) | Kurulum, çalıştırma, seçici doğrulama, canlıya alma |
| [`KONTROL_NOKTASI_2.md`](KONTROL_NOKTASI_2.md) | "Kural tek yerde mi?" denetimi: arayüz, bot ve CLI'da bulunan kopyalar, bilerek bırakılanlar |

---

## 1. Proje ne yapıyor

Türkiye pazarı için **Keepa benzeri fiyat takipçisi**. Kullanıcı bir ürün
linki yapıştırır; sistem fiyatı düzenli okur, geçmişini tutar, **"gerçekten
ucuzladı mı yoksa şişirilmiş indirim mi"** ayrımını yapar ve hedefe düşünce
haber verir.

Üç yüzü var: **web arayüzü** (React), **Telegram botu** (isteğe bağlı),
**tarama motoru** (worker).

Öncül proje: [`menesdeniz1/tracker`](https://github.com/menesdeniz1/tracker) —
tek dosyalık, Telegram-only, üretimde aylarca çalıştı. KeepMoney onun
katmanlı ve çok kullanıcılı yeniden yazımı. **tracker'ın öğrendiği bilgiler
kıymetlidir**; port sırasında birkaçı kaybolmuştu ve gerçek denemelerde
tek tek geri getirildi (bkz. §5).

---

## 2. Durum — ölçülmüş, tahmin değil

### Kod ve testler

- **Tam test paketi yeşil** — uçtan uca arayüz dosyası DAHİL (gerçek
  tarayıcı + gerçek sunucu). Güncel sayı ve süre için CI'a bak.
- **CI 8 iş**: `test`, `windows`, `postgres`, `tarayici-motoru`,
  `uctan-uca`, `arayuz`, `imaj` (Docker imajı derlenip container ayağa
  kaldırılıyor, chromium ve arayüz doğrulanıyor), `yigin` (API, worker ve
  vekil birlikte ayağa kalkıyor). **PR'da beşi koşar**; `postgres`, `imaj`
  ve `yigin` yalnızca `main`'e push'ta ve elle tetiklemede. Göç ya da Docker
  dosyası değiştiren PR'da birleştirmeden önce elle tetikle:
  `gh workflow run CI --ref <dal>`
- **81 mimari karar** belgeli (`MIMARI.md`)
- 3 Aralık 2026'da satır satır kod analizi yapıldı
  (`KOD_ANALIZI_2026-12-03.md`). Doğrulanmış bulgular H1–H6 PR'larıyla
  (#54–#63) düzeltildi; atlananlar raporun §9'unda gerekçesiyle duruyor.
- Göçler artık GERÇEK VERİYLE test ediliyor (`tests/test_gocler.py`) —
  `alembic check` şemayı doğrular, veriyi değil (§5.19)

### Gerçek linklerle okuma oranı

> **Bu tablo 20–23 Ağustos 2026 ölçümüdür** ve o günden beri yeniden
> koşulmadı. Kurulumun 3 Aralık 2026 durumu (`cli durum`): 44 kaynak —
> 26 OK · 7 ENGELLI · 4 STOKTA_YOK · 1 HATA · 6 BEKLEMEDE; son başarılı okuma
> 2 Aralık; izlenen ürünlerden 12'sinin fiyatı 7 günden eski. Fiyatın yaşı
> artık her yüzde yazıyor (yol haritası B1), güncel sayı için `cli durum`.

37 gerçek link (kullanıcının PC toplama tablosundan), `betikler/kaynak_dene.py
--dosya linkler.txt`:

| Site | Sonuç | Not |
|---|---|---|
| n11.com | **5/5** | Kural dosyası ilk kez gerçek sayfayla doğrulandı (Aralık 2026: fiyat kutusu boş gelen 2 kayıtlı sayfa gömülü `window.model`den okunuyor — §4.3) |
| idefix.com | **2/2** | Kural dosyası yok, varsayılan zincir |
| gamer.gen.tr | **1/1** | Kural dosyası YOK — varsayılan zincir json-ld'den okudu |
| trendyol.com | **1/1** | `render: true`, playwright ile 9,2 sn |
| ikea.com.tr | **1/1** | Kural dosyası yok, varsayılan zincir |
| amazon.com.tr | **10/17** | 3'ü stokta yok (arıza değil), 4'ü gerçek iş (§4.2) |
| hepsiburada.com | 0/3 | Bot duvarı 403 — **tasarım gereği akakçe'den okunuyor** |
| sinerji.gen.tr | 0/3 | **YENİ BİLGİ:** bot duvarı. Kural dosyası var ama işe yaramıyor |
| pttavm.com | 0/2 | Bot duvarı (Cloudflare "Attention Required") |
| shop.nurus.com | 0/1 | Shopify bot duvarı |
| wraithesports.com | 0/1 | Shopify bot duvarı |

**Ham oran %54. Aracın kendi ayrımı: 4 gerçek iş · 10 bot duvarı · 3 stokta
yok · 0 ölü link.** Yani okunamayan 17 satırın 13'ü kod hatası değil.

**Kanonik URL birleştirme GERÇEK linklerde doğrulandı (K16):** aynı ASIN'in
üç farklı biçimi (`/dp/`, `/gp/product/`, takip parametreli uzun hâl) tek
kaynağa düştü — `B0DVGVZZYY`, `B0B7CMZ3QH` ve `B0F7RD9D4V` için ayrı ayrı.

### Uçtan uca doğrulanmış akışlar

Gerçek uvicorn + SQLite + gerçek HTTP ile denendi:

- Kayıt → giriş → ürün ekleme → listeleme
- **Kanonik URL birleştirme (K16):** aynı ASIN'in üç farklı biçimi
  (`/slug/dp/ASIN/ref=...`, `/gp/product/ASIN?th=1&psc=1&utm_...`) **tek
  kaynağa** düştü → `https://amazon.com.tr/dp/B0BSLHZKB6`, tek ürün
- Tarama turu (`Tarayici.tur_calistir`)
- **Bozuk kaynak uyarısı:** 3. üst üste hatada tam bir kez tetikleniyor,
  tekrarlamıyor

### Doğrulanmamış tek alan

**Zaman içindeki davranış.** Worker hiç günlerce çalışmadı. Grafikler
oluşuyor mu, uyarılar doğru anda mı geliyor, veritabanı nasıl büyüyor —
bunlar ancak çalıştırılarak öğrenilir. **Kalan en büyük bilinmeyen budur.**

Worker yalnızca sahibi istediğinde açılır; kalıcı görev, servis ya da sunucu
kurulmaz (yol haritası §3). Okuma gününün artıp artmadığı yol haritasındaki
kontrol noktalarıyla izlenir.

---

## 3. Mimari — bir sayfada

```
sunum      api/ (FastAPI)      bot/ (aiogram)      arayuz/ (React 19 + Vite)
              │                    │
uygulama      └──── servisler/ ────┘        izleme, urun, uyari, setler, kullanici
                        │
alan          analiz · karar · fiyat · zaman        SAF PYTHON, bağımlılık yok
                        ▲
altyapı       models · db · ayikla · cekici · siteler · throttle · robots · toplayici
```

Bağımlılık **içe doğru**. Alan katmanı hiçbir şey bilmez; test edilmesi en
kolay ve en kritik yer orasıdır.

### Bilinmesi zorunlu dört kavram

**1. Kanonik URL = küresel ürün kimliği (K16).** İki kullanıcı aynı ürünü
farklı linkle eklerse **aynı kayda** düşmeli. Bölünme bu üründeki en pahalı
sessiz hatadır: fiyat geçmişi ikiye ayrılır, "en düşük fiyat" yanlış hesaplanır
ve kimse fark etmez. `servisler/izleme.py::url_normalize`.

**2. Güven zinciri.** `json-ld → secici → meta → regex`. Regex **son çare** ve
düşük güven: sayfadaki ilk `12.345,67 TL` kalıbını alır — taksit tutarı,
kargo bedeli veya sponsorlu ürün olabilir. `metin_alani` ile kapsamı daraltılır;
o seçici sayfada yoksa regex adımı **atlanır** (yanlış fiyattansa "yok" doğrudur).

**3. Yükselme merdiveni.** `requests → playwright` (cloudscraper M2'de çıktı).
Engel (403/429 ya da güçlü engel imzası) görülünce zincir DURUR ve kaynak
engelli sayılır; üst katmana yalnızca gövde yoksa ya da "zayıf iz + fiyat yok"
durumunda geçilir. Engelli kaynak gün ölçeğinde bekler
(`karar.engel_beklemesi`). Kritik ayrım:
**başarılı ≠ kullanılabilir**. Bot duvarları HTTP 200 ve dolu gövdeyle gelir;
`_kullanilabilir()` içeriğe bakar, yoksa merdiven ilk basamakta dururdu.

**4. Toplayıcı önceliği (akakçe).** Tek sayfada N satıcının en ucuzu.
Hepsiburada/n11 gibi sert bot duvarlı mağazaların fiyatına ulaşmanın **en
sağlam yolu**. Ayrıca "kaç satıcı var, ikincisi kaça" bilgisi, fiyat geçmişi
olmayan üründeki **tek uyarı işaretidir** (K52).

---

## 4. Sıradaki iş — öncelik sırasıyla

> **Güncel plan [`YOL_HARITASI.md`](YOL_HARITASI.md)'dedir: Yol Haritası 2
> (sistem ve uygulama), sahibi 4 Aralık 2026'da S1–S7 kararlarıyla birlikte
> onayladı.** Bu bölümün geri kalanı o belgeden önce yazıldı; çeliştiği yerde
> yol haritası geçerlidir.
>
> **Yol Haritası 2 durumu (4 Aralık 2026):**
>
> - **Bitti ve `main`'de:** Aşama 1'in tamamı (G1–G8) · Aşama 2: M1, M2, M3,
>   M4, M5, M7, M8 · Aşama 3: T1, T2 (#89), T3 (#90), T4 (#91), T5 · Aşama 4:
>   Y1, Y2 (#92), Y3, Y4 · zincirin kod incelemesi düzeltmeleri (#93). Aşama
>   1–4 tamam. T2 için `t2-fiyat-durumu` dalındaki "YARIM" commit'in üstüne
>   devam edildi (ayrıntı #89'da).
> - **Aşama 5:** V2 bitti (#95, karar kaydı MIMARI K80: düşük kapsamada DIP
>   ve SAHTE_INDIRIM yazılmaz; SAHTE_INDIRIM'e gün şartı ve 24 saatlik tür
>   freni). V3 ölçüldü ([`F7_OLCUMU.md`](F7_OLCUMU.md), `betikler/f7_olc.py`
>   ağsız): `hata_html/`'deki 71 sayfada %50 başlık eşiği pay içinde (aynı
>   ürün ≥ 0,62, farklı ürün ≤ 0,46), eşik değişmedi. Renk varyantı (bir
>   başlık ötekinin üst kümesi) hiçbir eşikte yanmıyor; ürün kararı sahibinde.
>   "2 okuma" eşikleri ölçülemedi: sayfalarda dalgalanma yok, kaynak başına
>   okuma geçmişi tutulmuyor. Yan bulgular (uygulanmadı): Amazon
>   `#pqv-ingress` h1'i görünmez sayılmıyor, Hepsiburada "Güvenlik" sayfası
>   içerikten engel tanınmıyor, sinerji'de `meta` 1,00 TL yer tutucu okuyor
>   (son ikisi sonradan giderildi: #103, #106).
>   **Hâlâ bekleyenler:** V4'ün kalan beş sitesi (incehesap, itopya,
>   mediamarkt, cimri, tebilon: o siteden gerçek link yok), V5'in
>   Trendyol/HB kanonik URL kuralı (bölünme kanıtı yok) ve kontrol noktası
>   1 ile 3 (bir haftalık tur verisi, ilk gerçek uyarı). V6 5 Aralık'ta
>   tetiklendi ve Aşama 6'nın O1 + O2'si olarak bitti (#111, MIMARI K84).
> - **V1 bitti** (#102, MIMARI K82): günlük seri
>   kaynak başına günlük en düşükten kurulur; o gün okunamayan kaynağın dünkü
>   değeri bir gün taşınır, stokta yok okunan taşınmaz, taşıma yeni gün
>   yaratmaz. Tek kaynaklı üründe sonuç aynı. İzleme kıvılcımı
>   (`izleme.kivilcimlar`) ve set geçmişi (`setler.gecmis`) da aynı kurala
>   bağlandı (V1b, #105): üç yüz aynı gün için
>   aynı değeri verir, sorgu sayıları değişmedi. Worker dahil dört yer satırı
>   tek dönüşümden (`analiz.okuma_satiri`) geçirir.
> - **Kontrol noktası 2 yapıldı** ([`KONTROL_NOKTASI_2.md`](KONTROL_NOKTASI_2.md)):
>   arayüz, bot ve CLI'da sunucu kuralının kopyası arandı; yedi yerde bulunan
>   beş kural kaynağına bağlandı (yeniden kurma varsayılanı artık yalnızca
>   `analiz.YENIDEN_KUR_VARSAYILAN_GUN`, arayüze `yeniden_kur_etkin_gun` ile
>   gider · "N günden eski" `urun.FIYAT_ESKI_GUN`'dan · grafik "ilk taramalar
>   sürüyor" demeyi `/api/sistem/ozet` `tarayici_calisiyor` alanına bağlar ·
>   CLI `tara --gunluk` yardımı ve bot bağlama süresi kendi sabitlerinden).
>   Bilerek bırakılanlar gerekçesiyle o belgede.
> - **Açık kalan:** uzun bir turun ortasında eklenen ürün ancak o tur bitince
>   alınır; "birkaç dakika" sözü o durumda kısa kalabilir.
> - **Zincirin kod incelemesi (4 Aralık 2026) ve düzeltmeleri** (#93): bot ekleme onayı durum sorgusu
>   patlasa da gider · "tarayıcı çalışıyor" kararı zamanlayıcının nabzına
>   dayanır (boş tur ve tek seferlik CLI `tara` artık yanıltmaz) · `/liste`
>   Telegram sınırının altında parçalara bölünür · set kartı başlığı servisten
>   gelir, satırlarla çelişmez · fiyat yaşı takvim gününe değil geçen tam 24
>   saatlik dilime göre · "gösterilecek fiyat durumu" izleme düzeyinde tek
>   servis alanı (`fiyat_durumu_gosterim`).
> - **CI notu:** `tarayici-motoru` işi `playwright install --with-deps
>   chromium` adımında dört koşuda 10 dakikalık zaman aşımına takılıyordu;
>   neden koşucunun apt aynasının yavaşlamasıydı. #94'ten beri önce yalnızca
>   tarayıcı iner, sistem bağımlılıkları ancak tarayıcı açılamazsa kurulur.
> - **M8 örnekleri, V4 (sinerji) ve V5 (Amazon) — #103:**
>   `tests/sayfalar/` altında 10 küçültülmüş, kişisel veriden
>   arındırılmış örnek (S4; dosya başına ≤ 4 KB, tavan ve kişisel veri
>   kalıpları testle denetleniyor). `hata_html/`'deki 71 sayfa ağsız
>   ölçüldü; sonuçlar §4.3–4.4'te. Okuma: 20/71 — engelli 12 · fiyat-yok 31
>   · ölü 4 · stokta yok 4.
> - **V5 devamı — #106:** HB Akamai duvarı engel
>   imzası oldu; Amazon "öne çıkan teklif yok" ayrı sebep (`teklif-yok`,
>   MIMARI K83); n11'in gömülü sayfa verisinden fiyat (kural anahtarı
>   `gomulu_fiyat`). Aynı 71 sayfa: **okuma 22/71 — engelli 22 · teklif-yok
>   18 · stokta yok 4 · ölü 4 · fiyat-yok 1** (n11 kategori sayfası).
>   `cli durum` sağlık özeti `teklif-yok` denemesini başarılı sayar
>   (`servisler/saglik.py::BASARILI_SEBEPLER`).
> - **Göç:** M1 `b8e4d1f6a2c9` göçünü getirdi (`tarama_turlari`,
>   `okuma_denemeleri`). Sahibinin gerçek veritabanına (`data/keepmoney.sqlite`)
>   4 Aralık 2026'da uygulandı (yedek:
>   `data/keepmoney.yedek-2026-12-04-m1-oncesi.sqlite`).
> - **Gerçek veride ilk `tara --gunluk` (4 Aralık 2026):** 40 ürün, ~9 dk;
>   19 kaynak okundu, 8 başarısız, 13 ertelendi. hepsiburada, trendyol ve
>   pttavm 403; Amazon'da iki deneme engelli çıkınca kalan kaynaklar o turda
>   denenmedi (S1). Sinerji'de tükenmiş üründen okunmuş 1,00 TL kaydı elle
>   temizlendi (yedek: `data/keepmoney.yedek-2026-12-04-sinerji-1tl-oncesi.sqlite`);
>   ürün yeniden okununca `stok_yok` geldi.
> - **Aşama 6 (hız ve verim, 5 Aralık 2026):** optimizasyon incelemesi
>   yapıldı; ölçümler ve reddedilen fikirler `YOL_HARITASI.md` Aşama 6 ve
>   §7'de. O1–O4 bitti. O1 + O2 (#111, MIMARI K84): cezalı host o turda
>   uyunmadan ertelenir; tur ürünleri `Tarayici.hazir_olan_sirayla` ile
>   "hostu hazır olan önce" alınır (öncelik sırası ve `--limit` kümesi
>   değişmez, `tara --json` `urunler` satırları tarama sırasıyla gelir).
>   **Sahada ölçüldü (5 Aralık `tara --gunluk`, `tarama_turlari` #3):** tur
>   534 → 145 sn (benzetim ~170 demişti), çekim 76 sn, denemeler arası en
>   uzun boşluk 154 → 21 sn, engelleyen hosta giden istek 2 → 1. O3 + O4
>   (#110): uçtan uca testler yerelde 199,5 → ~156 sn. O5–O7 tetikleyicili.
> - **İzleme listesi küçüldü (5 Aralık 2026):** sahibi yalnızca masa ve
>   monitörleri istedi; öbür 31 izleme `duraklat` ile duraklatıldı
>   (silinmedi; geçmiş ve hedefler yerinde, `surdur` ile döner; yedek:
>   `data/keepmoney.yedek-2026-12-05-duraklatma-oncesi.sqlite`). Aktif 9
>   izleme "Masa + monitör" setinde; engelli hostlarda tek ürün kaldı.
>   Sonucu: günlük tur ~1 dk'nın altına iner, kontrol noktası 1'in ölçeceği
>   tur süresi sorunu ve O5'in tetikleyicisi bu listeyle pratikte kalmadı.
> - **Telegram:** sahibi botlarını kapattı; `.env`'deki bot anahtarı
>   boşaltıldı. `tara` sonundaki iletim `yapilandirilmamis` döner, uyarılar
>   panelde ve `cli uyarilar`'da kalır. Yeniden açmak için
>   [`CALISTIRMA.md`](CALISTIRMA.md)'deki bot kurulumu.
> - **Depo incelemesi (6 Aralık 2026):** üç düzeltme. #113: n11'in gömülü
>   ürün nesnesi "tükendi" diyorsa dolu fiyat kutusu da `stok_yok` sayılır.
>   #114: KAYNAK_BOZUK da sessiz saatte ertelenir (K69); duraklatılmış
>   kilitsiz set üyesi özette de toplama girmez (yeni `disarida_sebebi`
>   `duraklatildi`; rozet ile SET_HEDEF artık aynı kuraldan).
> - **Rakip karşılaştırması (6 Aralık 2026):** tek promptluk telefon
>   alışverişi challenge'ında genel amaçlı bir ajan, bugünkü cevap
>   kalitesinde öndeydi. Görülen açıklar, iş açılırsa sırasıyla: (1) soğuk
>   başlangıç: yeni üründe geçmiş yok, akakçe'nin fiyat geçmişi okunmuyor;
>   (2) akakçe'den yalnızca ilk satır okunuyor (satıcı adları, stok, kargo
>   yok); (3) acil eşik CLI'dan kurulamıyor; (4) "alternatiflerden hangisi
>   önce bütçeye girerse" kuralı yok (set bütçesi toplam içindir). Sahibi
>   o gün projeyi bu makinede kullanmayı bıraktı.
> - **Yolda öğrenilenler:** (1) `postgres` işi PR'da koşmaz; M2'nin testleri
>   açtığı oturumu kapatmadığı için `main`'de 15 dakikada zaman aşımına
>   düşüyordu. `conftest.py`'deki `motor` fikstürü artık şemayı yıkmadan önce
>   `close_all_sessions()` çağırıyor (#80). Göç ya da oturum kullanan test
>   ekleyen PR'da birleştirmeden önce `gh workflow run CI --ref <dal>`.
>   (2) Windows'ta `time.monotonic` ~15,6 ms adımlarla ilerler; süre ölçen
>   testte kısa `sleep` kararsızdır (#85).
> - **Görünür davranış değişiklikleri** (ayrıntı ilgili PR'da): `tara` (CLI)
>   sonunda bekleyen uyarıları Telegram'a iletir (M5) · `tara` okunamayan
>   sayfayı `hata_html/<host>/` altına saklar (M8) · bot "Takipten çıkar" onay
>   ister, `/liste` id gösterir (Y1) · bot `/durum` toplamı duraklatılmış,
>   alınmış ve fiyatı eski izlemeleri katmaz; web paneline hesap özeti kutusu
>   geldi (T1) · "N gün önceki fiyat" artık fiyatın okunduğu ana göre (son
>   kontrol günü karara girmez; N = geçen tam 24 saatlik dilim);
>   fiyat yok ya da kullanılamıyorsa nedeni (bekliyor, stokta yok, bot
>   duvarı, fiyat eski…) web, CLI ve botta aynı metinle (T2) · set üyesi
>   toplama girmiyorsa satırında sebebiyle yazar, `hedefte` değeri değişmez
>   (T3, K79) · set kartı başlığı "N tanesi henüz okunamadı" yerine sebebi
>   söyler ("1 üyenin fiyatı eski, toplama girmiyor") · `/liste` uzun listede
>   birden çok mesaj gönderir · bot ekleme onayı "birkaç dakika içinde" sözünü yalnızca
>   zamanlayıcının son 10 dakikada nabız bıraktıysa verir (nabız: her tikte
>   `tarama_turlari`nda yerinde güncellenen tek `tetik = "nabiz"` satırı),
>   yoksa son turun yaşını söyler; durum okunamazsa onay söz vermeden gider
>   (Y2).
>
> **İlk yol haritası tamamlandı ve arşivlendi**
> ([`YOL_HARITASI.2026-12-03-tamamlandi.md`](YOL_HARITASI.2026-12-03-tamamlandi.md)).
> Ardından gelen kod analizinin düzeltmeleri #54–#63'te
> (`KOD_ANALIZI_2026-12-03.md` §9).
>
> **İlk yol haritasından tamamlananlar (3 Aralık 2026):** A1 günlük otomatik
> yedek · A2 tarama yalnızca aktif izlemeli ürünü seçer, odak ürünler önce;
> `duraklat` / `surdur` / `tara --set` · A3 sessiz saatte uyarı yazılır,
> iletimi sabaha ertelenir (K69) · B1 fiyatın gerçek yaşı web, CLI ve botta ·
> B2 `karsilastir <set_id>` · C1 çözülemeyen e-posta uyarısı gizlendi · C2
> PR'da beş iş · C3 belge güncellemesi.
>
> **Aynı gün, sahibinin "yol haritasını her şeyiyle tamamla" isteğiyle
> tetikleyiciler beklenmeden:** B3 karşılaştırma tablosu web'de · D1 seyrek
> geçmişte cümle "okuma yapılan N gün" der · D2 gösterge ile sinyal kapısı
> aynı 90 günlük pencereyi sayar (D1, D2 ve F4 için K70) · D3 Telegram
> uyarısında "Mağazaya git", hedef ve sustur düğmeleri · E1 `aldim` /
> `vazgec` CLI, web ve botta; kilitli izlemeye fiyat uyarısı yok, alımdan
> sonraki 14 günde tek uyarı (K72) · F1 adı okunamamış üründe Akakçe araması
> linkten ya da elle sorguyla · F3 7 günden eski fiyat "hedefte", fırsat ve
> set toplamına girmez, 7 günden eski uyarı Telegram'a iletilmez (K71) · F4
> düşük kapsamada çekinceli cümle · F5 izleme başına ek maliyet (kargo vb.);
> hedef, set bütçesi ve alım sonrası uyarısı ek dahil, sinyaller ham (K74) ·
> F6 fiyat tek satıcıya bağlıysa not · F7 okuma yöntemi zayıflarsa ya da
> sayfadaki ad belirgin değişirse kaynak işaretlenir, `kaynak-onayla` ile
> kalkar; yeni uyarı yok (K73).
>
> **İlk yol haritasından kalanlar** Yol Haritası 2'ye taşındı: H4 ve F2
> S8'de, F8 V4'te. Asıl eksik hâlâ okuma günü: sinyal için bir ürünün 90 günlük
> pencerede 5 okuma günü olmalı.

> **Eski 4.1 (tek tık kurulum) YAPILDI:** `kur.bat` / `basla.bat` / `dur.bat`
> + `betikler/kurulum.py` + 66 test (K58). Ölçüldü: kurulum baştan sona
> çalıştırıldı, uygulama açıldı, `dur.bat` ikisini de kapattı. Liste bir
> kaydı — worker'ı günlerce çalıştırmayı bekleten şey tam da buydu.
>
> **Set arayüzü YENİDEN KURULDU (K64-K66):** ürün artık birden çok sette
> olabilir; set kartı içindekileri gösteriyor ve "Ürün ekle" takip listesini
> onay kutularıyla açıyor — çoklu seç, tek kaydet, atlananlar sebebiyle
> bildiriliyor. Kullanıcının tespitiydi: arayüz soruyu ters soruyordu.

### 4.1 ⭐ Worker'ı günlerce çalıştır — KISMEN ÖLÇÜLDÜ

**İlk gerçek koşu yapıldı (20-23 Ağustos, ~6 saat açık).** Ölçülenler:

- 51 okuma, 21 üründe geçmiş, veritabanı **144 KB** — büyüme sorun değil
- 4 üründe fiyat değişti; en büyüğü 26.999 → 45.499 (yükseliş)
- **0 uyarı üretildi ve bu DOĞRU.** HyperX'te %7,2 düşüş oldu ama
  `worker.py` (`_watch_uyarilari`) dip uyarısı için `gun_sayisi >= 7` şart koşuyor; düşüş 2.
  günde gerçekleşti. Sistem 4 günlük veriyle "rekor" demeyi reddetti (K57).
- Kaynak durumları: 20 OK · 6 ENGELLI · 3 STOKTA_YOK · 6 BEKLEMEDE

**Ortaya çıkan gerçek eksik:** kullanıcı bir hafta boyunca sessizlik görüyor
ve bunun kural mı arıza mı olduğunu ayırt edemiyor. Arayüz "geçmiş
biriktiriliyor, N/7 gün" demeli — bkz. `docs/BACKLOG.md` A7.

**Hâlâ ölçülmemiş:** haftalar süren davranış, grafiklerin dolması, yanlış
"dibe vurdu" uyarısı çıkıp çıkmadığı, `basarisiz` sayısının zamanla artışı.
Worker açık kalmaya devam etmeli.

`basla.bat` çift tıkla API'yi ve worker'ı açıyor. Açık bıraktıkça şunlara bak:

- Fiyat geçmişi grafikleri oluşuyor mu
- Uyarılar mantıklı mı — özellikle **yanlış "dibe vurdu" uyarısı** var mı
- `tarama_turu` log satırlarında `basarisiz` sayısı zamanla artıyor mu
- Veritabanı boyutu

### 4.2 Arayüz — Keepa refleksleri

Plan `docs/ARAYUZ-PLANI.md`, **task listesi `docs/BACKLOG.md`**
(34 task / 8 epik / ~11 gün, dosya ve kabul ölçütü seviyesinde).

Uygulama tohumlanmış kopyada gerçek tarayıcıyla açılıp yedi ekranı incelendi,
Keepa'nın özellikleri araştırıldı. **O incelemedeki en büyük kusur:** analiz
motoru (`analiz.fiyat_baglami` — dip/ucuz/pahalı sinyali, medyan, yüzdelik,
sahte indirim) panelde hiç görünmüyordu; worker her taramada hesaplayıp
atıyordu. **Artık giderildi:** `worker.py` (`urun_tara`) bağlamı taze okumada
ürüne yazıyor (BACKLOG A2) ve arayüz bunu `SinyalRozeti` (kart, tablo,
fırsatlar, setler) ve `YorumKarti` (izleme detayı) ile gösteriyor.

Üç katmanlık plan ayrı dosyada. Katman 1 (kartta sinyal + kıvılcım, grafikte
zaman aralığı, listeyi sıralama) iki-üç günlük iş ve yeni bağımlılık
gerektirmiyor — algılanan kalitedeki en büyük sıçrama orada.

### 4.3 Amazon MSI monitör — tek gerçek bilinmeyen

`https://amazon.com.tr/dp/B0BSLHZKB6` — okunamıyor. Bilinenler:

- Sayfa **1451 KB**, başlık ve `h1` doğru → captcha değil, doğru ürün sayfası
- Altı `fiyat_secici` seçicisinin altısı da **0 eşleşme**
- `#centerCol` **var ama 1134 karakter** (buybox'lı normal sayfada binlerce)
- Kolon metninde ürün adı, puan, enerji sınıfı ve buybox'ın **"Güvenli işlem ·
  İade Politikası" dipnotu** var — ama fiyat satırı yok
- Fiyat adaylarının hepsi `sp_detail_* < anonCarousel1` (sponsorlu karusel)

**Denenen ve İŞE YARAMAYAN:** fiyat elemanı için ek bekleme eklendi
(`cekici.py::_fiyati_bekle`). Süre 4,8sn → 9,9sn çıktı, yani ek bekleme
çalıştı ama eleman hiç gelmedi. **Zamanlama hipotezi çürütüldü.** (Düzeltme
yine de kaldı: yavaş sayfalara karşı doğru bir koruma ve testi var.)

> **V5 SONUCU (Aralık 2026, `hata_html/`'deki 31 Amazon sayfası, ağsız):**
> 10 captcha kabuğu (engelli) · 3 gerçek "Şu anda mevcut değil" (stok_yok)
> · **18 öne çıkan teklifi (buybox) OLMAYAN sayfa** (MSI ×6, Logitech Z407
> ×6, Keychron ×2, HyperX ×3, Ryzen ×1 — fiyat-yok). 18'inin 18'inde
> buybox'ta yalnızca `#buybox-see-all-buying-choices` ("Satın Alma
> Seçeneklerini Gör") var; `#corePrice_desktop` ve `#apex_desktop` boş.
> **Ürünün kendi fiyatı HTML'in HİÇBİR yerinde yok:** gömülü JSON'daki
> `priceAmount`/`buyingPrice` değerlerinin hepsi sponsorlu reklam nesnesi
> (`advertiserIdNS`, başka ASIN), ürünün ASIN'inin geçtiği ~200 yerin
> hiçbirinde fiyat yok, "Diğer satıcılar" (`#mbc`, `olpLinkWidget`) boş.
> En güçlü kanıt Amazon'un kendi A+ karşılaştırma tablosu: aynı tabloda
> buybox'ı olan modeller fiyatla ve "Sepete Ekle" ile, bu ürün ise "—" ve
> "Satın Alma Seçenekleri" ile duruyor. Yani bu bir seçici ya da zamanlama
> sorunu değil; **Amazon o an ürüne öne çıkan teklif atamamış.** Okunacak
> güvenilir bir fiyat olmadığı için kurala/ayıklayıcıya HİÇBİR ŞEY
> eklenmedi (karusel/diğer satıcı fiyatı okumak yasak). Çapraz doğrulama
> yapılamadı: korpusta fiyatı okunan tek Amazon sayfası yok.
>
> **Sınıflama UYGULANDI (MIMARI K83):** kural anahtarı
> `teklifsiz_secici: "#buybox-see-all-buying-choices"`, `Cikarim.teklif_yok`.
> Worker bu sayfaları stokta yok yolundan işler (kaynak `STOKTA_YOK`, fiyat
> yazılmaz, hata serisi sıfırlanır, KAYNAK_BOZUK yok); deneme ve `tara`
> ürün satırı sebebi `teklif-yok`. `kaynak_dene --incele` 18 sayfayı
> `teklif-yok` yazar. M8: stokta yok gibi saklanmaz. Örnek:
> `tests/sayfalar/amazon_teklifsiz.html`.

**YENİ KANIT (37 linklik koşu):** bu imza tek ürüne özgü DEĞİL. Aynı desen
üç üründe birden görüldü — MSI monitör (`B0BSLHZKB6`), Keychron klavye
(`B0F7RD9D4V`) ve Ryzen 7800X3D (`B0CJML6LQZ`): `#centerCol` var ama içinde
yalnızca ürün adı, puan ve buybox'ın "Güvenli işlem · İade Politikası"
dipnotu duruyor; fiyat satırı HİÇ YOK. Bütün fiyat adayları sponsorlu
karusellerde (`sp_detail_*`).

Yani seçici kırık değil: **Amazon bu sayfalarda fiyatı HTML'e koymuyor.**
Aynı koşuda 10 Amazon linki sorunsuz okundu, yani sorun sayfaya özgü.

**Sıradaki adım:** kaydedilmiş HTML'lerde "Diğer satıcılar" bloğu arandı —
üç sayfadan yalnızca birinde var. Oradan okunacak fiyat buybox fiyatı
DEĞİLDİR; yazılacaksa ayrı ve düşük güvenli bir kaynak olarak yazılmalı,
yoksa yanlış fiyat doğru ürünün geçmişine girer.

**Ama acele etme:** akakçe aynı ürünü **25.999,00** okuyor ve 16 satıcı
gösteriyor. Ürünün pratik cevabı zaten var. Bu bir *merak*, blokaj değil.

### 4.3 Hiç gerçek sayfayla denenmemiş siteler

> **V4 — sinerji SINANDI (Aralık 2026, 3 gerçek sayfa, bot duvarı değil):**
> eski `.product-price` seçicisi üç sayfanın hiçbirinde yoktu; fiyatlar
> genel `span.price` ve meta etiketinden tesadüfen geliyordu. JSON-LD
> (`{...};` — sonda `;`) ayrıştırılamıyordu. Sonuç: **tükenmiş üründe
> sayfanın 1,00 TL yer tutucu meta fiyatı ürün fiyatı diye okunuyordu.**
> Düzeltme: `ayikla._ld_bloklari` baştaki geçerli JSON değerlerini alır
> (`_ld_ardisik_degerler`), kural `fiyat_secici: ".priceWrapper span.price"`.
> Şimdi: 2 stoktaki ürün JSON-LD'den görünen fiyatla aynı (35.132,72 ·
> 699,00), tükenmiş ürün `stok_yok` (fiyat yazılmaz), başlıklar doğru.
> 1,00 TL koruması JSON-LD'ye bağlı kalmasın diye yeni kural anahtarı
> `tukendi_secici` (`satista_secici`nin tersi): sinerji'de
> `.productActions .stockAlert` ("Stoğa Gelince Haber Ver") — gerçek
> sayfalarda tükenmiş üründe 1/1 var, stoktakilerde 0/2. Bulunursa sayfadaki
> fiyat yok sayılır, ürün "stokta yok" okunur.
> `incehesap`, `itopya`, `mediamarkt`, `cimri`, `tebilon` için gerçek sayfa
> hâlâ YOK — dokunulmadı.
>
> **n11 (Aralık 2026):** 2 kayıtlı ürün sayfasında `.newPrice` boş, fiyat
> yalnızca gömülü `window.model.product`ta. Nesnenin `skuUrl` yolu
> sayfanın kanonik yoluyla aynı (ana ürün kanıtı); fiyat dizesi "TL".
> Yeni kural anahtarı `gomulu_fiyat` (yalnız n11'de): seçiciler tutmazsa
> `displayPrice` okunur, güven `meta`. Aynı nesnedeki "SEPETTE" rozetli
> sepet fiyatı (`finalPrice`, 2.543,80) okunmaz — kutuda hangisinin
> göründüğü kaydedilen sayfadan kanıtlanamadı. Kategori sayfası
> ("Soğutucu & Fan") eşleşmez, fiyat okunmaz.
> İsteğe bağlı `gomulu_fiyat.tukendi` ({alan: değer}): ana ürün nesnesi
> (yol eşleşmesini geçmiş olan) tükendi diyorsa gömülü fiyat OKUNMAZ ve
> ürün `stok_yok` sayılır — sayfada metin sinyali olmasa da. n11'de
> `outOfStock: true` YA DA `availableToBuy: false`; 2 gerçek (stokta)
> sayfada `outOfStock: false`, `availableToBuy: true`, `stock: 43`
> ölçüldü. Tükenmiş gerçek n11 sayfası henüz YOK. Bozuk girdi
> (dengesiz `[` taşıyan URL, aşırı derin iç içe betik/JSON-LD) okumayı
> çökertmez: kanıt/blok yok sayılır.

`incehesap`, `itopya`, `mediamarkt`, `cimri`, `tebilon`, `sinerji` — kural
dosyaları var ama **hiç gerçek linkle sınanmadı**. Seçiciler tracker'dan
geldi veya tahmin. `cimri_com.yaml` bu durumu açıkça yazıyor ve bir test
onu zorunlu tutuyor.

Kullanıcı zamanla link ekleyecek. **Sen kendin link uydurma** — gerçek
sayfayla doğrulanmamış seçici, doğrulanmış gibi görünür ve daha kötüdür.

### 4.4 Trendyol/Hepsiburada kanonik URL kuralı — KANIT BEKLİYOR

Amazon'da `kanonik_yol_kalibi` ile çözülen ürün-bölünmesi sorunu bu sitelerde
de olabilir (`-p-<id>` kimliği, değişken slug). **Ama kanıt yok.** Amazon'daki
bölünmeyi kullanıcının gerçek link listesi göstermişti.

**Yanlış yazılan bir kural iki AYRI ürünü birleştirir — bölmekten beter,
çünkü yanlış ürünün fiyatı doğru ürünün geçmişine yazılır.** Kanıt gelmeden
dokunma.

> **Aralık 2026 (V5):** hâlâ kanıt yok, dokunulmadı. `hata_html/`'deki 10
> Hepsiburada sayfasının 10'u da 1,8 KB'lık **Akamai bot duvarı**:
> başlık "Hepsiburada | Güvenlik", gövdede tek bir
> `static.hepsiburada.net/security/HBBlockandCaptcha.html` iframe'i.
> **Bu duvar hiçbir engel imzasına uymuyor ve "fiyat-yok" sınıflanıyor**
> — yani throttle cezası ve "bot duvarı" teşhisi devreye girmiyor.
> **Uygulandı:** yapısal güçlü imza `ayikla.ENGEL_IFRAME`
> (`_iframe_duvari_mi`): `src`'sinde `hbblockandcaptcha` taşıyan bir
> iframe VAR **ve** sayfanın görünür metni (betik/stil hariç) 500
> karakterden kısa. 10/10 sayfa `engelli` (host cezası, "bot duvarı"
> teşhisi). Korpusta başka hiçbir sayfanın sınıfı değişmedi. Örnek:
> `tests/sayfalar/hepsiburada_bot_duvari.html`.
> Neden ham alt dize değil: adı bir betikte anan sağlam ürün sayfası
> fiyatı okunsa da `engelli` olurdu. Neden zayıf imza (`g-recaptcha`
> yolu) değil: zayıf iz `cekici._engel_goruldu`'da sayılmaz, duvara
> karşı Playwright'a tırmanılırdı (M2/S1: duvarda dur).

---

## 5. Tuzaklar — hepsi gerçek denemelerde yakalandı

Bunlar teorik değil; her biri çalışan bir sistemde ortaya çıktı ve çoğu
**sessizdi** (hata vermedi, yanlış sonuç üretti).

**5.1 — Sentetik test ≠ gerçek site.** 422 test yeşilken gerçek linklerin
%75'i okunamıyordu. Testler ayıklayıcının *doğruluğunu* ölçer, sitenin *bugün
ne döndürdüğünü* değil. `kaynak_dene.py` bu boşluk için var ve **atlanamaz**.

**5.2 — Kanonik URL bölünmesi.** `?srsltid=` (Google Shopping tıklama kimliği,
her tıklamada değişir), `/ref=` yol eki, `/slug/dp/ASIN` ile `/dp/ASIN` farkı.
Hepsi gerçek link listelerinde yakalandı. **Ama `variant=` ATILMAZ** —
Shopify'da varyant ayrı üründür.

**5.3 — Başarılı ≠ kullanılabilir.** Bot duvarları HTTP 200 döner. İki Shopify
mağazası 0,7 saniyede "bot koruması" sonucu vermişti — o süre tek bir
`requests` çağrısıdır, yani tarayıcı hiç denenmemişti.

**5.4 — Regex fiyatı "okundu" görünür ama arıza olabilir.** Seçicisi OLAN bir
sitede regex'e düşmek, seçicinin KIRILDIĞI anlamına gelir. Gerçek bir koşuda
Amazon'dan 9.999,23 okunurken akakçe aynı ürüne 6.370 diyordu.

**5.5 — Sessiz devre dışı kalma.** `metin_alani` sayfada yoksa hem regex son
çaresi hem "stokta yok" araması **sessizce kapanır**. `saticilar_secici`
kırılırsa "tek satıcı aykırı ucuz" koruması sessizce kapanır. Tanı aracı
ikisini de artık raporluyor.

**5.6 — Yumuşak 404.** vatanbilgisayar kaldırılmış ürüne **HTTP 200** ile
"404 - File or directory not found" başlıklı sayfa döndürüyor. Tek işaret
`<title>`.

**5.7 — Güvenlik sezgiselinde yanlış pozitif (K57).** Belgelerimizin önerdiği
komutla üretilmiş geçerli bir JWT anahtarı reddedildi (içinde şans eseri
"ornek" geçiyordu). Ölçüldü: **1/182.000**. Eşikler tahminle değil **ölçülerek**
seçilir; yanlış pozitifi azaltan her değişiklik "gerçek tehdidi hâlâ yakalıyor
muyum" karşı testiyle gelir.

**5.8 — Boş cevabın tek anlamı olmalı (K56).** Toplayıcı araması ağ hatasını,
bot duvarını ve gerçekten sonuç olmamasını aynı `200 []` ile bildiriyordu;
ekranda üçü de "eşleşme bulunamadı" oluyordu. Bir ağ hatası, ürünün hiçbir
yerde satılmadığı gibi görünüyordu.

**5.9 — Rapor her satırı arıza saymamalı.** 5 okunamayan satır, ürün beş
yerinden bozukmuş izlenimi veriyordu; gerçekte 1 gerçek iş vardı. Yanlış
önceliklendirme pahalıdır.

**5.10 — Kendi tanı aracımda eksik kanıttan kesin hüküm.** Aday listesi 8'de
kesiliyor ama "TÜM fiyatlar sponsorlu" hükmü o kesik liste üzerinden
veriliyordu. Sponsorlu karusel DOM'da erken geldiği için sekiz yeri de o
dolduruyordu.

**5.11 — Windows farklıdır.** Sistem tz veritabanı yok (`tzdata` zorunlu),
NTFS'te `:` içeren dosya adı sessizce alternate data stream'e yazar, stdout
cp1252 olduğu için Türkçe çıktı `--help`'te bile çökebilir. CI'da ayrı bir
`windows` işi var — **kaldırma**.

**5.12 — Playwright "opsiyonel" değil.** `requirements.txt`'te yorum satırında
duruyor çünkü API onu kullanmıyor. Ama **worker onsuz Türkiye'nin ana
sitelerinin hiçbirinden fiyat okuyamaz**. Gerçek kurulumda bu atlandı; worker
tek satır uyarı verip çalışmaya devam etti ve hiçbir üründen fiyat gelmedi.

**5.13 — Windows 11'de konsol penceresinin sahibi python değil.** `dur.bat`ın
ilk tasarımı `taskkill /FI "WINDOWTITLE eq KeepMoney API"` idi. Ölçüldü:
`tasklist /V` o başlığı **`WindowsTerminal.exe`** üzerinde gösteriyor; python
sürecinin başlığı `N/A`. Yani komut, KeepMoney'i değil kullanıcının terminal
uygulamasını (açık bütün sekmeleriyle) kapatırdı. Süreçler artık PID ile
izleniyor ve öldürmeden önce PID'in bizim python'umuz olduğu doğrulanıyor.

**5.14 — Geliştiricinin `.env`i test sonucunu değiştiriyordu.** `Ayarlar`
`.env` okuyor; CI'da o dosya yok, yerelde var. İki test yerelde kırmızıydı
(`test_uretimde_anahtarsiz_acilmaz`, `test_sistem_chromiumu_kullaniliyor`) ve
CI'da yeşil. Asıl tehlike ters yönde: `.env` **kırık olması gereken bir testi
yeşil de gösterebilir**. `conftest.py` artık `.env` okumasını kapatıyor (K59).

**5.15 — Playwright'ın sync API'si başarılı çağrıda bile yığın izi basıyor.**
`sync_playwright()` kapanırken kendi asyncio görevini yarıda bırakıyor ve
süreç sonunda "Task was destroyed but it is pending!" + `TargetClosedError`
yazıyor — sorgu BAŞARILIYKEN de. Kurulum doğrulaması bu yüzden chromium'un
yerini ayrı bir süreçte soruyor: "Her şey yerinde" diyen ekranın altındaki
yığın izi, aracın kendisine olan güveni bitirir.

**5.16 — Test paketi her gece 00:00-08:00 arasında kırmızıya dönüyordu.**
Sessiz saatler (00:00-08:00 TR) normal alarmı erteliyor — gerçek ve istenen
davranış. Ama `test_worker.py`deki uyarı testleri saati sabitlemiyordu: yerel
saat 00:04'te altı test birden düştü ve hepsi "uyarı üretilmedi" diyordu. CI
için de geçerliydi; 21:00-05:00 UTC arasında tetiklenen her koşu rastgele
kırılırdı. Testler artık saati sabitliyor (kuralı KAPATMADAN) ve sessiz saat
kuralının kendisi ayrıca test ediliyor — o satırın hiç doğrudan testi yoktu,
uyarı testleri gündüz koştuğu için tesadüfen geçiyordu. Ders K59'un aynısı:
**test sonucu ortamdan (makineden, saatten) miras almamalı.**

**5.17 — Yerelde "ruff temiz", CI'da kırmızı.** `kurulum.py` shebang'li ama
çalıştırma biti yoktu; ruff'ın EXE001 kuralı Windows'ta HİÇ uygulanmıyor
(NTFS'te POSIX izin biti yok), Linux'ta uygulanıyor. Yani lint bile platforma
göre farklı cevap veriyor. Depoya betik eklerken:
`git update-index --chmod=+x <dosya>`.

**5.18 — Uçtan uca sunucusu, LOG BORUSU dolunca kilitleniyordu.** `sunucu`
fikstürü uvicorn'u `stdout=PIPE` ile açıyor ve borudan hiç okumuyordu.
Uygulama istek başına bir INFO satırı yazıyor; Windows'ta boru tamponu
dolduğu anda yazma çağrısı BLOKE oluyor ve sunucu tamamen donuyor —
`/saglik` dahil. Testler bunu "Page.goto … networkidle 30000ms" diye
görüyordu, yani hata mesajı yanlış yeri gösteriyordu ve arıza aylarca
"flaky e2e" sayıldı.

Ölçüm: boruyla 16. turda kilit, dosyayla 25 tur sorunsuz. Düzeltmeden sonra
paket **15 kırık / 461 sn → 32 geçer / 63 sn**.

Ders: **bir alt sürecin çıktısını boruya bağlıyorsan ya oku ya dosyaya
yönlendir.** Okunmayan boru, sessiz bir kilitlenme mekanizmasıdır. Bir de
şu: hata mesajının gösterdiği yer, arızanın olduğu yer değildir.

**5.19 — Göç "başarılı" göründü, taşınan veri silinmişti.** `Watch.set_id` →
`set_uyeleri` göçünün ilk hâli ara tabloyu kurup satırları yazıyor, SONRA
sütunu düşürüyordu. SQLite sütun düşürmeyi desteklemediği için Alembic o
adımda `watches` tablosunu DROP edip yeniden kuruyor; yabancı anahtarlar açık
olduğundan (bkz. `db.py`) `set_uyeleri` üzerindeki ON DELETE CASCADE
tetiklendi ve **yeni taşınan satırlar sessizce silindi**. Göç hatasız
tamamlandı, `alembic check` temiz dedi, üyelikler gitti. Aynı tuzak
`downgrade`de de vardı ve ancak `tests/test_gocler.py` yazılınca yakalandı.

Doğru sıra: **oku → şemayı değiştir → yaz.** Veri hiçbir anda silinebilecek
bir tabloda beklemesin. Ve: `alembic check` yalnızca "şema modelle uyuşuyor
mu" der; **verinin taşındığını ancak gerçek veriyle koşan bir test söyler.**

**5.20 — Yeşil test, yanlış sebepten yeşil olabilir.** Setin eksik üyesini
sınayan test iki üyeli bir set kurduğunu sanıyordu; SQLAlchemy'nin autoflush
uyarısı incelenince görüldü ki test, set BOŞ kalsa da aynen geçerdi (boş set
hedefte sayılmaz, uyarı yine çıkmaz). Ölçüldü: üyelikler aslında yazılıyordu,
yani uyarı yanlış alarmdı — ama test kendi önkoşulunu doğrulamadığı için bunu
söyleyemiyordu. Testler artık kurulumun gerçekten kurulduğunu da iddia ediyor
(`assert len(s.watches) == 2`). **Bir testin geçmesi, ölçmek istediği şeyi
ölçtüğü anlamına gelmez.**

**5.21 — `wait_for_function` uygulamanın CSP'sine takılır.** Playwright dizge
alan `wait_for_function`u sayfada `eval` ile koşuyor; uygulamanın
`script-src 'self'` politikası buna izin vermiyor. Bu bir kısıt değil,
korumanın çalıştığının kanıtı — beklemeyi `expect(locator).to_have_count(...)`
ile yap. Ayrıca **kontrollü onay kutularında `check()` değil `click()`**
kullan: işaret ancak sunucu cevabı gelip sorgu tazelenince döndüğü için
`check()` "durumu değişmedi" diye patlar.


**5.22 — Birden çok worker güvenli, ama kira süresi bir varsayımdır (K67).**
Ürün taraması (`Tarayici.kirala_ve_tara`: `tur_calistir` ve
`cli tara --izleme`) `Product.kira_bitis` ile, Telegram iletimi
(`bot/gonderici.bekleyenleri_gonder`) `Alert.gonderim_kira_bitis` ile
sahipleniliyor; iki süreç aynı ürünü taramaz, aynı uyarıyı iki kez
göndermez. Sınırlar: tek ürün taraması `KIRA_SURESI_DK`'yı (10 dk), tek
gönderim `GONDERIM_KIRASI_DK`'yı (5 dk) aşarsa kira dolar ve ikinci süreç
aynı işi alabilir (kira yenileme yok). Gönderim sırasında çöken sürecin
uyarısı kira dolana kadar bekler. Çoklu süreç gerçek PostgreSQL'de henüz
denenmedi.

**5.23 — Para sütunları lehçeye göre farklı tipte (K68).** PostgreSQL'de
`NUMERIC(12,2)`, SQLite'ta `FLOAT` (`models.Para`). Yeni bir TL sütunu
eklerken `Float` değil `Para` kullan; `8f3a6c2d1e95` göçünün listesi geçmiştir,
yeni sütunun göçü kendi tipini yazar.

**5.24 — "N gün önce" anından kesilen sorgu ilk günü yarım bırakır.** Gün gün
gruplanacak okumaları `utc_simdi() - timedelta(days=N)` ile kesmek, ilk
Türkiye gününün sabah okumalarını dışarıda bırakır. O günün minimumu yanlış
çıkar ya da üye "eksik" görünür. Sınırı `zaman.tr_gun_baslangici` ile gün
başına yuvarla (set geçmişi böyle).

**5.25 — Servis istisnasının sınıfı HTTP kodunu belirler (K78).** Rotalar
`except XHatasi → 404` yazıyor. Servise yeni bir değer doğrulaması
eklerken `XHatasi` değil `GecersizDeger` yükselt; yoksa "değer geçersiz"
"bulunamadı" (404) olarak döner.
---

## 6. Çalışma ritmi ve kurallar

### Çalışma düzeni

- Geliştirme ortamı Windows / PowerShell; CI ayrıca Linux ve PostgreSQL'de koşar
- Ana dal **`main`**
- **Kod, yorum, commit mesajı, belge hepsi Türkçe**
- Belgelerde uzun teorik anlatım yerine **somut adım ve gerekçe**
- Çalışan bir şeyi "iyileştirmek" için bozma: **düzeltilemeyecek şeyi zorlama**

### Kod kuralları

- SOLID / DRY / KISS, katmanlı mimari, bağımlılık içe doğru
- Yorumlar **NEDEN**'i anlatır, NE'yi değil. Gerçek bir vakadan geliyorsa
  o vakayı yaz — bu depodaki yorumların çoğu böyle ve değeri buradan geliyor
- Modern kütüphaneler, güncel sürümler
- Saat dilimi: **Europe/Istanbul**, Türkiye pazarı, TL

### Asla yapılmayacaklar

Görünürde başarı üretmek için: testi devre dışı bırakmak, kırık testi
gerekçesiz silmek, özelliği yorum satırına almak, istisnayı yutmak, işlevi
sahteyle değiştirmek, cevabı sabit kodlamak, lint kuralını global kapatmak,
güvensiz tip bastırma eklemek, güvenlik uyarısını yok saymak, doğrulamayı
kaldırmak, derleyici hatasını gizlemek, yer tutucu veri döndürmek,
**çalıştırmadan "bitti" demek**.

Gizli bilgi (anahtar, token, parola) **asla** commit edilmez. `.env` git'e
girmez; `.env.example` yalnızca güvenli yer tutucu içerir.

### Her değişiklikten sonra

Komutlar `CLAUDE.md`'deki "Geliştirme" bölümüyle aynıdır; iki koşu var:

```powershell
# Hızlı koşu (~1 dk): gerçek tarayıcı testleri hariç. Çalışırken bunu kullan.
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --ignore=tests/test_e2e_arayuz.py --ignore=tests/test_playwright.py
# Tam paket (~5 dk, Playwright dahil): PR açmadan önce bir kez.
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
.venv\Scripts\python.exe -m ruff check .
cd arayuz ; npx tsc --noEmit ; npx vitest run ; npx eslint src ; cd ..
```

Testler kodu ölçer, ortamı değil. Ortamın kendisini (paketler, chromium,
şema, `.env`) ayrıca sorabilirsin:

```powershell
.\.venv\Scripts\python.exe betikler\kurulum.py dogrula
```

Push ettikten sonra **CI'ı KONTROL ET** (`gh pr checks <no>` ya da
`gh run list --branch <dal>`). Bir dönem üç commit boyunca CI kırmızıydı ve
fark edilmedi — çünkü yalnızca yerel testler koşturuluyordu. PR'da beş iş
koşar; `postgres`, `imaj` ve `yigin` için bkz. §2.

### Gerçek link denemesi

```powershell
python betikler/kaynak_dene.py --dosya linkler.txt --html-kaydet hata_html
python betikler/kaynak_dene.py --incele hata_html\<dosya>.html
```

`--incele` ağa çıkmaz; kaydedilmiş HTML'i istediğin kadar çözümleyebilirsin.
Seçici yazarken gereken döngü budur.

---

## 7. Hızlı dosya haritası

| Yol | Ne |
|---|---|
| `keepmoney/ayikla.py` | Fiyat/başlık/stok çıkarımı, güven zinciri, pazar derinliği |
| `keepmoney/cekici.py` | Yükselme merdiveni, SSRF korumalı yönlendirme, Playwright |
| `keepmoney/karar.py` | Şüpheli fiyat, aykırı pazar, uyarı kararları |
| `keepmoney/servisler/izleme.py` | **Kanonik URL** (K16), kaynak ekleme |
| `keepmoney/worker.py` | Tarama turu, bozuk kaynak tespiti, uyarı üretimi |
| `keepmoney/toplayici.py` | Akakçe araması (öneri sunar, **otomatik bağlamaz**) |
| `keepmoney/siteler/*.yaml` | Site kuralları — düzeltme kod değil config işidir |
| `betikler/kaynak_dene.py` | **Tanı aracı.** En çok kullanılan dosya |
| `betikler/kurulum.py` | Kurulum/çalıştırma mantığı — `kur.bat`, `basla.bat`, `dur.bat` bunu çağırır |
| `kur.bat` · `basla.bat` · `dur.bat` | Çift tıkla kurulum / çalıştırma / durdurma (kök dizin) |
| `arayuz/src/` | React 19 + TS + Vite + TanStack Query |
| `tests/test_statik.py` | SPA sunumu: geri düşüş, API gölgelenmesi, yol geçişi |

---

*Son ölçüm (4 Aralık 2026, `9b7d386`): hızlı koşu 2850 test yeşil, vitest 529
test yeşil, `ruff`, `tsc` ve `eslint` temiz; `main`'de CI'ın sekiz işi de
yeşil. Depo herkese açık (`menesdeniz1/keepmoney`) ve CI bu makineden `gh`
ile izleniyor. Docker yerelde kurulu değil; imajı CI'daki `imaj` işi `main`'e
her push'ta ve elle tetiklemede derleyip ayağa kaldırıyor.*
