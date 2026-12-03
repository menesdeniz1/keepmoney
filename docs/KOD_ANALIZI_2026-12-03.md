# KeepMoney — satır satır kod analizi (3 Aralık 2026)

> main = `c841a10`. Bu belge bir durum fotoğrafıdır; analiz sırasında hiçbir
> kod değiştirilmedi. **Düzeltme durumu için bkz. §9** (aynı gün, H1–H6).
> **✔** işaretli bulgular yeniden üretildi: betik çalıştırıldı ya da fonksiyon
> doğrudan çağrıldı ve sonuç lead tarafından ikinci kez kontrol edildi.
> İşaretsiz olanlar kod okumasına ya da yalnızca worker'ın çalıştırdığı betiğe
> dayanıyor.

## 1. Kısa hüküm

**Genel not: 4/5. Temel sağlam, sıfırdan kurmayı gerektiren hiçbir şey yok.**

- Katmanlar gerçekten ayrı: alan katmanı saf, iş kuralı serviste, sahiplik her
  sorguda denetleniyor.
- Test duvarı kalın: 1822 pytest ve 372 vitest geçiyor; ruff, tsc ve eslint
  temiz.
- Zayıf nokta **sayfadan doğru fiyatı okuma** (parça 2, not 3/5). Bazı sayfa
  biçimlerinde fiyat hiç okunamıyor, yanlış okunuyor ya da sayfa yanlışlıkla
  "engelli" sayılıyor.
- Bunun ardından **uyarı motorunun uç durumları** geliyor (çift bildirim,
  sessiz kalan ikinci arıza) ve **arayüzde iki önbellek/oturum hatası**.
- Güvenlikte acil açık yok. En somut risk: herkese açık depoda `.gitignore`
  `.env.local` / `.env.production` dosyalarını korumuyor.

## 2. Ölçümler

| Ölçü | Değer |
|---|---|
| Python uygulama kodu (`keepmoney/`) | 14.201 satır |
| Python testleri (`tests/`) | 26.468 satır (kodun ~1,9 katı) |
| Arayüz kodu (test hariç) / arayüz testleri | 8.987 / 4.447 satır |
| Site kuralı (YAML) / Alembic göçü | 14 / 20 |
| pytest (hızlı koşu) | 1822 geçti, 63 sn, 2 uyarı |
| vitest | 40 dosya, 372 test geçti |
| ruff / tsc / eslint | temiz |
| Fonksiyon sayısı | 638 |
| 100 satırı aşan fonksiyon | 5: `worker.kaynak_oku` 198, `kaynak_dene.incele` 198, `worker._watch_uyarilari` 135, `izleme.guncelle` 105, `gonderici.bekleyenleri_gonder` 101 |
| 60 satırı aşan fonksiyon | 22 |
| TODO/FIXME | 0 |
| `except Exception` | 39 |
| noqa / type:ignore / eslint-disable | 2 / 0 |

## 3. Parça notları

| # | Parça | Not | Tek cümle |
|---|---|---|---|
| 1 | Tarama döngüsü (`worker`, `zamanlayici`) | 4 | Akış doğru, ama uyarı kurallarının uç durumlarında çift ya da kayıp bildirim var. |
| 2 | Çekim ve ayıklama (`cekici`, `ayikla`, `robots`, `aglar`) | **3** | SSRF koruması örnek düzeyde (5/5); fiyat ayıklama ve robots yorumlama hatalı (2–3/5). |
| 3 | Alan katmanı ve veri (`fiyat`, `analiz`, `models`, `yedek`, göçler) | 4 | Saf ve iyi sınanmış; `parse_tl` 3 ondalıkta 1000 kat okuyor. |
| 4 | Servis katmanı (`servisler/`) | 4 | Sahiplik ve sorgu sayısı sağlam; float set toplamı ve birkaç doğrulama eksiği var. |
| 5 | API ve güvenlik (`api/`) | 4 | Kimlik doğrulama katmanlı; büyük sayı ve `%00` girdileri 500 veriyor, çıkışta token iptal edilmiyor. |
| 6 | CLI ve Telegram botu | 4 | Sahte callback'e kapalı, kaçışlama tutarlı; Türkçe "İ" araması ve eksi tutarlar hatalı. |
| 7 | Betikler ve altyapı (`kurulum`, CI, Docker) | 4 | `shell=True` yok, Docker root değil; `.gitignore` ve CI zaman aşımı eksik. |
| 8 | Arayüz: API katmanı ve sayfalar | 4 | Token JS'te tutulmuyor, XSS yüzeyi yok; oturum düşmesi ve detay önbelleği hatalı. |
| 9 | Arayüz: bileşenler ve yardımcılar | 4 | Biçimlendirme ve gün hesabı doğru; birkaç sessiz veri kaybı ve gösterilmeyen hata var. |

## 4. En önemli doğrulanmış hatalar

Sıralama ölçütü, senin kullanımına etkisi.

| # | Hata | Yer | Kanıt | Etki |
|---|---|---|---|---|
| 1 | Cloudflare'in JS-algılama betiği (`/cdn-cgi/challenge-platform/scripts/jsd/`) normal sayfayı **engelli** yapıyor. Fiyat okunmuş olsa bile `cikar.engelli=True` dönüyor. | `ayikla.py:47-51, 521` | ✔ | Taslaktaki S1/M2 "engelde zinciri durdur + kalıcı geri çekilme" bu hatayla birleşirse çalışan bir mağaza haftalarca taranmaz. **M2'den önce düzeltilmeli.** |
| 2 | HEDEF uyarısından sonraki taramada **aynı düşüş için ikinci kez DIP** gönderiliyor. | `worker.py:976-1020` | ✔ `['HEDEF','DIP']` | Çift bildirim. |
| 3 | `stok_yok` dalı `bozuk_uyarildi` bayrağını sıfırlamıyor. | `worker.py:384-414, 499` | ✔ | Bir kaynak düzelip yeniden bozulursa ikinci arıza sessiz kalır. |
| 4 | Ham satır sonu içeren JSON-LD sessizce atılıyor. | `ayikla.py:276-286` | ✔ `(None,'yok')`; `strict=False` çözer | O sitelerde fiyat okunamıyor. |
| 5 | Genel seçiciler `metin_alani` kapsamının dışına çıkıyor. | `ayikla.py:334-345` | ✔ öneri karuselindeki 99,90, `secici` güveniyle okundu | **Yanlış fiyat**, yüksek güvenle. |
| 6 | `parse_tl('1299.990')` → 1.299.990. JSON-LD'de dize fiyat 3 ondalıklıysa 1000 kat. | `fiyat.py:111-114`, `ayikla.py:299` | ✔ | Geçmişi olmayan üründe sıçrama koruması da yakalamaz. Sahada ne sıklıkla görüldüğü bilinmiyor. |
| 7 | Set toplamı float. Bütçeye tam eşitken `hedefte=False` (3899.7000000000003). | `setler.py:169-194`, `worker.py:1229-1244` | ✔ | "Set bütçe altında" uyarısı kaçar. |
| 8 | Oturum uygulama açıkken düşerse ekran giriş sayfasına geçmiyor; kullanıcı kırık panelde kalıyor. Kod yorumu "anında geçer" diyor. | `App.tsx:36-43` | ✔ `GIRIS_EKRANI_GORUNDU=false`, tıklayınca geçiyor; döngü yok (15 istek sabit) | Kafa karıştırıcı ekran. E2E testi sayfayı yeniden yüklediği için yakalamıyor. |
| 9 | Set üyelik mutasyonları ürün detay önbelleğini (`['izleme', id]`) geçersiz kılmıyor. | `kancalar.ts:329-366` | ✔ `["izleme",5] isInvalidated=false` | 60 sn içinde detaydan başka bir sete tıklanırsa setten çıkarılan üyelik geri eklenebilir (son adım kod okumasıyla). |
| 10 | Fiyat geçmişi 7 günün altındayken uyarı ayarında Kaydet, kayıtlı `dusus_yuzdesi`'ni null yapıyor. | `uyariKurulumu.ts:193` | ✔ kod | Sessiz veri kaybı. |
| 11 | "Bugün değişen" sayacı `son_kontrol`'e bakıyor. | `ustKutucuklar.ts:24-38` | ✔ kod | Fiyat okunamayan taramada dünkü değişimi bugün sayıyor; `fiyat_ts` kullanılmalı. |
| 12 | CLI eksi tutarları işaretsiz okuyor. | `hedef`, `aldim`, `ekle --hedef`, `set-olustur --butce` (`cli.py:281-286, 794-798`) | ✔ | Yanlış hedef ya da bütçe kaydı. |
| 13 | Bot serbest aramasında "İphone" eşleşmiyor (`casefold` → `i̇phone`). | `bot/uygulama.py:528-531` | ✔ | Türkçe büyük harfle arama boş döner. |
| 14 | Telegram hesabı devralmada, eski sahibin id'si büyükse IntegrityError. | `kullanici.py:114-122` | ✔ | Bağlama başarısız; devralma da kullanıcıya sorulmadan oluyor. |
| 15 | API'de büyük tamsayı (yol id, offset, `izleme_id`, `set_idler`, JWT `sub`) ve `GET /a%00b` → **500**. 500 yanıtlarında güvenlik ve CORS başlıkları yok. | `statik.py:70`, `app.py:78` | ✔ | 4xx olmalı. |
| 16 | KVKK dışa aktarmada `kilitli`, `kilitli_fiyat`, `kilit_ts`, `ek_maliyet`, `sustur_bitis` yok; izleme başına ek sorgu (N+1). | `kullanici.py:254-285` | ✔ | Eksik dışa aktarma. |
| 17 | Bottan gelen `http://[::1` servis katmanında ValueError fırlatıyor; bot yalnızca `IzlemeHatasi` yakalıyor. | `izleme.py:90` | ✔ | İşlenmeyen hata. |
| 18 | `robots.txt` joker ve `$` kalıplarını yok sayıyor (fail-open). Disallow+Allow sırasını yanlış değerlendiriyor. Crawl-delay kullanılmıyor. | `robots.py:125-130` | ✔ | Nezaket kuralı: bazı yasak yollar taranabilir. |

### İkinci sıradaki hatalar (kısa)

**Tarama:**
- ACİL bayrağı, ACİL uyarısı yazılmasa bile gece ertelemesini kapatıyor.
- ACİL, `yeniden_kur_gun=0` ayarını deliyor ✔.
- Taranırken silinen ürün turu düşürüyor ✔.
- Windows'ta nazik kapanma yok (`add_signal_handler`).
- `_sonraki_aralik` duraklatılmış ve kilitli izlemenin hedefine bakıyor.

**Ayıklama:**
- `stok_yok_mu` öneri listesindeki OutOfStock'a kanıyor.
- `puan_ayikla` öneri ürünün puanını alıyor; `reviewCount` 1234.0 → 12340.
- Çok teklifli JSON-LD'de ilk teklif alınıyor.
- `cikar` aynı HTML'yi 6 kez ayrıştırıyor (341 KB'da 1,35 sn).
- Dict olmayan bir YAML tüm kural yükleyicisini çökertiyor.

**Servis:**
- "hedefte" ile "toplama girer" STOKTA_YOK üründe farklı sonuç veriyor ✔.
- Fırsatlar duraklatılmış ve alınmış izlemeleri de listeliyor ✔.
- `guncelle` hata verince oturumda yarım değişiklik kalıyor ✔.
- Set geçmişinin son noktası özet toplamını tutmuyor ✔.
- Boşluk set adı kabul ediliyor ✔.
- Kuruş altı tutar 0,0 olarak saklanıyor (hedef 0.001 → 0.0) ✔.
- İzleme başına kaynak sınırı yok (60 URL → 60×201).

**Gönderici:**
- Geçici ağ hatası da deneme sayacını yakıyor; 5 dakikalık kesinti uyarı
  kaybettirebilir.
- Belirsiz hatadan sonra yeniden gönderim çift mesaj üretebilir.

**Arayüz:**
- UyariKarti üç mutasyonun hiçbir hatasını göstermiyor ✔.
- Setler'de hata kutusu bayat hata gösterebiliyor; üye çıkarma hatası
  görünmüyor.
- 422 ayrıntısı "Girdi geçersiz"e indirgeniyor: 40 "ş"lik parola
  açıklamasız reddediliyor.
- "Hepsini okundu" düğmesi yalnızca yüklenen sayfalara bakıyor.
- `tl(NaN)`, `kisaTl(0.4)="₺0"`, "2026'e".

**Yedek:**
- Eşzamanlı yedeklemede kaybeden taraf "hata" dönüyor.
- Ek yedek dizini (Drive) hiç budanmıyor.

## 5. Güvenlik

Acil açık yok. Öncelik sırasıyla:

1. **`.gitignore` yalnızca `.env`'i kapsıyor.** `.env.local`, `.env.production`
   ve `arayuz/.env.local` git'e girebilir; depo herkese açık. ✔
2. **Çıkış token'ı iptal etmiyor.** Çıkıştan sonra bearer 200 alıyor ✔.
   `jwt.decode` `exp` alanını zorunlu tutmuyor: exp'siz token 200 ✔.
3. **Sırlar düz `str`.** `repr(Ayarlar)` hepsini yazdırıyor ✔. `bot-dene` hata
   metnini yazdırıyor; aiogram hatası token içerebilir. `telegram_token` ham
   saklanıyor (diğer token'lar hash'li).
4. **`yuk_testi.py` ortamdaki `KEEPMONEY_VERITABANI_URL`'yi kullanıyor.**
   Ortamda gerçek DB tanımlıysa sahte veri yazabilir. Bu bir veri güvenliği
   sorunu.
5. **Düşük önem:**
   - Keyfi HTTP yöntemi ölçümde yeni seri açıyor ✔.
   - Giriş hız sınırında yarış var (sınır 8, eşzamanlı 19 deneme).
   - `fec0::/10` SSRF kapısından geçiyor.
   - Sunucu tarafında Origin denetimi yok (SameSite=Lax'a dayanıyor).
   - `/auth/giris` token'ı gövdede de dönüyor; Gizlilik metnindeki "JS hiç
     göremez" ifadesi abartılı.
   - 0.0.0.0 modunda açık kayıt ve açık `/metrics` için uyarı yok.

## 6. Bakım ve yanıltıcı kod

**Ölü kod:**
- `olcumler.okuma_suresi`, `HostThrottle.ceza_durumu`
- `callback_gecerli_mi`
- `karar.alarm_gerekli`
- `jwt_kullanici_id`
- `sablonEtiketi`
- 2 affiliate fonksiyonu (affiliate fiilen devre dışı)

**Kodla çelişen yorumlar:**
- `zamanlayici.py:17` "çok süreç güvenli" diyor; throttle süreç içi.
- `App.tsx` "anında giriş ekranına geçer" diyor.
- `eslint.config.js` "no-floating-promises" diyor; kural yok ✔.
- `vite.config.ts` hem tip denetiminin dışında hem tip hatası içeriyor ✔.
- `baglam_doldur` için "worker ile aynı" yorumu yanlış.
- `kartlar` "SAF" diyor; değil.

**Tekrar eden kod:**
- Türkçe sayı ayrıştırıcı 4 yerde ve sonuçlar farklı: "45,000" botta 45,
  CLI'da 45.000.
- Arayüzde kopyalanmış sunucu kuralları: 7 gün (4 yerde), 24 saat tazelik,
  rearm, bütçe kararı (`hedefte` alanı API'den geliyor ama okunmuyor),
  `SUSTUR_GUN`, medyan farkı (4 kopya).

**Altyapı:**
- CI'da `timeout-minutes` ve `concurrency` yok ✔.
- Playwright işleri sessizce atlanabiliyor; Chromium iki kez indiriliyor.
- `.dockerignore` kalıpları yalnızca kök düzeyde; dev bağımlılıkları imaja
  giriyor.
- İkinci `basla` süreçleri öksüz bırakıyor.

**Veri:**
- SQLite'ta WAL ve busy_timeout yok.
- Sayısal ayarlarda alt sınır yok (`jwt_omur_dk=-5` kabul ediliyor).
- Bazı bayraklar nullable.
- İki eski göçün downgrade'i veriyle IntegrityError veriyor; pratik etkisi
  düşük.

## 7. Güçlü yanlar (kanıtlı)

**Katmanlar ve servis:**
- Alan katmanı (`analiz`, `karar`, `fiyat`, `zaman`) DB, ağ ya da framework
  içe aktarmıyor.
- Pencere ve gece yarısı sınırları doğru; Türkiye günü sunucunun saat
  diliminden bağımsız.
- Sahiplik her sorguda denetleniyor. 8 türde sahte bot callback'i denendi,
  hiçbiri başkasının izlemesine dokunamadı.
- Servis sorgu sayıları izleme sayısından bağımsız (5–6).

**Güvenlik:**
- SSRF kapısı 19 uç durumda doğru davranıyor.
- `shell=True` yok; yol geçişi engelli.
- Parola ve token'lar SHA-256 ile ve sabit zamanlı karşılaştırılıyor;
  zamanlama eşitlemesi var.
- Token JS'te tutulmuyor (httpOnly çerez). `dangerouslySetInnerHTML` ve
  `eval` yok; dış bağlantılarda noopener var.

**Veri ve altyapı:**
- Yedek atomik ve `integrity_check`'li.
- Head'den `f421`'e kadar 16 geri alma adımı veriyle sorunsuz.
- `.env.example` ile `ayarlar.py` birebir uyuşuyor.
- Docker root olmayan kullanıcıyla çalışıyor; compose sırları zorunlu kılıyor.

**Testler:**
- Playwright gerçek Chromium testleri 21/21 geçiyor.
- Arayüz tipleri (`tipler.ts`) sunucu şemasıyla (`semalar.py`) alan alan
  uyuşuyor.

## 8. Yeni yol haritası taslağına etkisi

`docs/YOL_HARITASI_TASLAK.md` (4 Aralık'ta onaylanıp `YOL_HARITASI.md` oldu)
bu hataların çoğunu içermiyor. Öneri: Aşama 1'e
(Zemin) bir **"H — doğrulanmış hatalar"** görev grubu eklemek, Aşama 2'deki
motor işinden önce.

| Görev | İçerik | Bağımlılık |
|---|---|---|
| H1 Ayıklama doğruluğu | jsd yanlış engeli, JSON-LD `strict=False`, `metin_alani` kapsamı, `parse_tl` 3 ondalık, stok_yok ItemList, puan ayıklama, dict olmayan YAML | **M2'den önce zorunlu** (jsd) |
| H2 Uyarı motoru | HEDEF→DIP tekilleştirme, `bozuk_uyarildi` sıfırlama, ACİL/`yeniden_kur`, ACİL ve gece ertelemesi, silinmiş ürün | M5 ile aynı dosyalar, ondan önce |
| H3 Para ve servis | Set toplamını kuruş tamsayısıyla karşılaştırma, Telegram devralma, `[::1` → IzlemeHatasi, KVKK alanları + N+1, fırsatlar süzmesi, `guncelle` geri alma, kaynak kotası, kuruş altı → 422 | T3 ile birlikte düşünülmeli |
| H4 Yüzler | CLI eksi tutar, bot "İ" araması, API büyük sayı ve `%00` → 4xx, 500'de başlıklar, ortak Türkçe sayı ayrıştırıcı | Y4'e yakın |
| H5 Arayüz | Oturum düşmesi, set → detay önbelleği, `dusus_yuzdesi` kaybı, "bugün değişen", mutasyon hatalarının gösterimi, 422 ayrıntısı | T4 ile aynı dosyalar |
| H6 Güvenlik ve altyapı | `.gitignore` `.env.*`, JWT `exp` zorunlu + çıkışta iptal (`ver` artırma), `repr` gizleme, `yuk_testi` koruması, CI `timeout-minutes`/`concurrency`, eslint kuralı, `vite.config` tip denetimi, robots joker/`$` | G4/G7 ile birlikte |

Taslaktaki T3'ün tarifi eksik: "hedefte" ile "toplama girer" farkı yalnızca
STOKTA_YOK durumunda ortaya çıkıyor. Y3'e de KVKK'daki N+1 sorununun eklenmesi
gerekiyor.

## 9. Düzeltme durumu (3 Aralık 2026)

Doğrulanmış bulgular dokuz dalda düzeltildi. Her düzeltmenin önce başarısız
olan bir testi var: `tests/test_duzeltme_*.py` ve
`arayuz/src/__tests__/duzeltme*.test.ts(x)`. Dokuz dal birleştirilmeden önce
tek dalda birlikte denendi: 2228 pytest, 482 vitest ve 21 Playwright testi
geçti; ruff, tsc ve eslint temiz. Kararlar: `MIMARI.md` K75–K78.

| Grup | PR | Kapsam |
|---|---|---|
| H1 Ayıklama | #62 | §4 #1, #4, #5, #6, #18. Stok ve puan yalnızca ana ürüne bakar (puan bulunamazsa ItemList dışına düşer). `reviewCount` 1234.0. Sözlük olmayan YAML. `fec0::/10`. |
| H2 Tarama | #60 | §4 #2, #3. ACİL ve gece ertelemesi; ACİL ve "hiç". Taranırken silinen ürün. Windows kapanma sinyali. `_sonraki_aralik` duraklatılmış/kilitli hedef. |
| H3 Servis | #58 | §4 #7, #14, #16, #17. Fırsatlar süzmesi. `guncelle` önce doğrular. Boşluk set adı. Kuruş altı tutar. |
| H3 Veri | #55 | Sırlar `repr` dışında. Sayısal ayarlara alt sınır. Eşzamanlı yedek. Ek yedek dizini budama. `busy_timeout`. |
| H4 API | #54 | §4 #15. JWT `exp`/`sub` zorunlu. Keyfi HTTP yöntemi. `Cache-Control: no-store`. E-postada Date/Message-ID. |
| H4 CLI ve bot | #61 | §4 #12, #13. `hd:` düğmesi. Gönderimde geçici hata sayacı yakmaz. Yüzde kısayolu. `tara` silinen ürünü atlar. |
| H5 Sayfalar | #59 | §4 #8, #9. 422 ayrıntısı. Setler hata kutusu ve üye çıkarma hatası. "Hepsini okundu". `no-floating-promises`. `vite.config` tip denetimi. |
| H5 Bileşenler | #56 | §4 #10, #11. UyariKarti hataları. `tl(NaN)`, `kisaTl(0.4)`, "2026'e". `sablonEtiketi`. |
| H6 Altyapı | #57 | §5.1, §5.4. CI `timeout-minutes`/`concurrency`. `.dockerignore`. Kurulumda token maskeleme, açık adres uyarısı, öksüz süreç. |
| Takip | #63 | Set rotalarında değer hatası 400 (404/500 değil). Set geçmişi Türkiye günü başından. `_sonraki_aralik` yorumu. Belgeler. |

**Bilerek atlananlar ve sebepleri:**

- **Göç gerektirenler:** `telegram_token`'ın hash'li saklanması, nullable
  bayraklar ve iki eski göçün downgrade'i. Her biri gerçek veride göç
  öncesi yedek ve ayrı bir PR ister.
- **Çıkışta token iptali (§5.2):** `ver` artırmak tüm cihazların oturumunu
  düşürür. Tek kullanıcılı kurulumda risk düşük; davranış seçimi ayrı iş.
- **Ürün kararı isteyenler:**
  - İzleme başına kaynak sınırı (sınırın değeri).
  - Telegram devralmayı kullanıcıya sormak (devralmadaki IntegrityError
    düzeltildi).
  - Bota yanıt olarak gönderilen linkin aramaya düşmesi (yanıtın neye
    bağlanacağı).
  - Çok teklifli JSON-LD'de hangi teklifin alınacağı.
- **Ayrı iş:**
  - 4 Türkçe sayı ayrıştırıcısını birleştirmek: "45,000" gibi girdilerde
    yüzlerden birinin davranışı değişir.
  - "hedefte" ile "toplama girer" farkı ve arayüzde kopyalanmış sunucu
    kuralları (taslak T3/T4).
  - WAL kipi: yedek akışını etkiler; `busy_timeout` eklendi.
  - `cikar`'ın aynı HTML'yi 6 kez ayrıştırması: doğruluk değil, başarım
    sorunu.
- **Düşük önem:**
  - Giriş hız sınırındaki yarış.
  - Sunucu tarafında Origin denetimi.
  - Dev bağımlılıklarının imaja girmesi.
  - Belirsiz gönderim hatasından sonra çift mesaj.
  - Playwright için "tarayıcı zorunlu" kipi (CI'a Chromium açılış adımı
    eklendi).
  - `Crawl-delay` (RFC 9309'da yok; host throttle zaten var).
  - Kalan ölü kod: `HostThrottle.ceza_durumu`, `callback_gecerli_mi`.

## Ek A — Yöntem

- Kod 9 bağımsız parçaya bölündü. Her parçayı ayrı bir worker
  (sonnet/high) baştan sona okudu ve şüphelendiği hatalar için scratchpad'de
  yeniden üretme betiği yazdı.
- Lead, her parçanın önemli iddialarını betikleri ikinci kez çalıştırarak ya
  da kodu okuyarak kontrol etti.
- Gerçek veritabanı (`data/keepmoney.sqlite`) açılmadı ve mağaza sitelerine
  istek atılmadı. API yoklamaları bellek içi SQLite ile yapıldı.
- İşlem notu: parça 8'in worker'ı depo genelinde bir adres ararken `grep`
  `.env`'e de girdi. Ekrana sır olmayan tek bir satır düştü (gönderen e-posta
  ayarının adı); dosya bilerek açılmadı.
