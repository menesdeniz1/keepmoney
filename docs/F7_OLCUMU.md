# F7 eşik ölçümü (Yol Haritası 2, V3)

**Tarih:** 4 Aralık 2026 · **Betik:** `betikler/f7_olc.py <klasör>` (ağsız;
test: `tests/test_f7_olc.py`) · **Veri:** `hata_html/` (depoda yok,
`.gitignore`).

**Kısa sonuç:** Eşiklerin hiçbiri değiştirilmedi. Bu veride başlık eşiğinin
(%50 ortak belirteç) **yanlış olduğunu gösteren bir örnek yok**. Aynı ürünün
gerçek başlık farkları en düşük 0,62'de kaldı, farklı ürünler en yüksek
0,46'ya çıktı. 0,5 bu aralığın içinde, 0,6 da içinde, 0,7 bir yanlış alarm
ekliyor. Ölçümün gösterdiği kaçırma eşikten değil, oran türünden geliyor:
renk varyantı, örtüşme katsayısında 1,0 veriyor (§3.3). **"2 okuma" eşikleri
(başlık ve güven) bu veriyle ölçülemiyor.** Sayfalarda tek bir başlık ya da
yöntem dalgalanması yok (§1, §4).

---

## 1. Veri ölçüme yetiyor mu?

| Gereken çift | Bu veride | Hüküm |
|---|---|---|
| (a) Aynı ürün, farklı zaman | 8 ürün birden çok kayıtlı, 30 ardışık çift; **hepsinde başlık bayt bayt aynı** (16–21 Ağustos) | Ölçülemez. Gerçek başlık kayması hiç yok, yalnızca "aynı başlıkta yanmıyor" doğrulanır |
| (a′) Aynı ürün, farklı başlık kaynağı (vekil) | 8 çift (site seçicisi / og:title / h1 / `<title>`) + 14 çift temizlenmemiş `<title>` | Kısmen. "Şablon değişti, ayıklayıcı başka kaynağa düştü" durumunun vekili; gerçek bir sayfadaki gerçek farkları içeriyor |
| (b) Farklı ürün | 15 ürün: aynı mağazada 32 çift, mağazalar arasında 73 çift | Az ama kullanılabilir. Aynı mağazada çiftlerin 28'i Amazon'dan geliyor. Biri gerçek varyant çifti (HyperX Black ve Black-Red, farklı ASIN) |
| (c) Hata / bot duvarı / ölü sayfa ile ürün | 4 ayrı hata başlığı × 15 ürün = 60 çift | Yeterli; ama worker bugün bu sayfaların başlığını zaten **beslemiyor** (§2) |
| Güven (okuma yöntemi) dizisi | Fiyatlı okuma yalnızca 3 host'ta, 21 sayfa; ürün başına yöntem hiç değişmiyor | Ölçülemez: zayıflama olayı yok |

Sayfaların dökümü (71 sayfa; ölçüm sırasında süren tarama bir n11 sayfası
ekledi, ilk sayım 70'ti):

| Host | Sayfa | Ürün | `baslik_izle`yi besler | Durum | Yöntem |
|---|---:|---:|---:|---|---|
| amazon.com.tr | 31 | 8 | 3 | engelli 10, fiyat-yok 18, stok_yok 3 | yok 31 |
| hepsiburada.com | 10 | 0 | 0 | fiyat-yok 10 ("Hepsiburada \| Güvenlik") | yok 10 |
| n11.com | 3 | 2 | 0 | fiyat-yok 3 | yok 3 |
| pttavm.com | 2 | 0 | 0 | engelli 2 (Cloudflare) | yok 2 |
| shop.nurus.com | 9 | 1 | 9 | fiyat 9 | meta 9 |
| sinerji.gen.tr | 3 | 3 | 3 | fiyat 3 | meta 1, secici 2 |
| vatanbilgisayar.com | 4 | 0 | 0 | olu 4 | yok 4 |
| wraithesports.com | 9 | 1 | 9 | fiyat 9 | meta 9 |

"Ürün" ASIN'dir, ASIN yoksa kanonik adresin (ya da og:url'nin) host+yoludur.
Sorgu dizgisi atılır. Engelli ve ölü sayfaların ürünü yoktur. "Besler":
worker başlığı yalnızca fiyatlı ya da stokta-yok okumada izler (`worker.py`,
M3). n11'deki "Soğutucu & Fan" bir kategori sayfasıdır, kanonik adresi
olduğu için ürün sayıldı.

**Hüküm:** Başlık eşiğinin **ayırma gücü** için veri sınırda yeterli. 15
ürün ve 105 farklı-ürün çifti var; aynı ürün tarafını yalnızca 22 vekil çift
temsil ediyor. **Art arda okuma eşikleri (2 okuma) için veri yok.** Ne başlık
ne yöntem, aynı üründe tek bir kez bile değişmemiş. Bunu ölçmek için aynı
kaynağın haftalarca süren okuma dizisi gerekir. Veritabanındaki
`sources.son_baslik` ve `son_guven` yalnızca son değeri tutuyor, dizi
saklanmıyor.

## 2. Yöntem

1. Klasördeki her sayfa worker'ın çıkarım hattından (`ayikla.cikar`, site
   kuralıyla) geçirildi. Ağa çıkılmadı.
2. Aynı sayfadan dört başlık kaynağı ayrıca çıkarıldı: kural seçicisi
   (Amazon `#productTitle`), og:title, görünür ilk h1 ve `<title>`. Hepsi
   `_baslik_temizle`den geçti. Ayrıca temizlenmemiş `<title>` alındı.
3. Çiftler kuruldu: §1'deki (a), (a′), (b), (c). "Farklı ürün" tarafında her
   ürün için en sık görülen çıkarım başlığı kullanıldı.
4. Her çift için üretim kuralının bileşenleri hesaplandı (`karar.baslik_belirtecleri`):
   - 3 ve üstü belirteçte örtüşme katsayısı, altında Jaccard;
   - iki yönlü rakam kuralı.

   Kural eşik eşik uygulandı. Betiğin hesabı, eşik 0,5 iken
   `karar.baslik_degisti_mi` ile aynı sonucu veriyor (testli).
5. Zaman dizileri dosya değişiklik zamanına göre sıralandı. Başlık için
   `baslik_izle`, güven için `guven_izle` durum makinesi koşuldu ve 1, 2, 3
   okuma eşiğinde işaretli okumalar sayıldı.

## 3. Başlık eşiği (`BASLIK_ORTAK_ESIK`)

### 3.1 Eşik tablosu

İşaret yanan çift / çift sayısı. Rakam kuralı dahil.

| Sınıf | Alt | Çift | 0,30 | 0,40 | **0,50** | 0,60 | 0,70 | Beklenen |
|---|---|---:|---:|---:|---:|---:|---:|---|
| aynı | zaman | 30 | 0 | 0 | **0** | 0 | 0 | yanmamalı |
| aynı | kaynak | 8 | 1 | 2 | **2** | 2 | 3 | yanmamalı |
| aynı | ham `<title>` | 14 | 0 | 1 | **1** | 1 | 1 | yanmamalı |
| farklı | aynı mağaza | 32 | 31 | 31 | **31** | 31 | 31 | yanmalı |
| farklı | mağazalar arası | 73 | 71 | 71 | **73** | 73 | 73 | yanmalı |
| hata | aynı mağaza | 8 | 8 | 8 | **8** | 8 | 8 | yanmalı |
| hata | mağazalar arası | 52 | 51 | 52 | **52** | 52 | 52 | yanmalı |

Oran payı:

- **Aynı ürün** tarafında gerçek bir başlık farkının en düşük oranı
  **0,62**. Nurus'ta og:title "U-DO Yükseklik Ayarlı HDF Toz Boya Çalışma
  Masası", h1 ise "U-Do Sit&Stand Yükseklik Ayarlı Standart Kontrol Panelli
  Çalışma Masası - HDF Toz Boya". h1'in " - " sonrası temizlemede düşüyor.
  0,7 eşiği bu çifti yakar.
- **Farklı ürün** tarafında varyant dışındaki en yüksek oran **0,46**:
  Keychron B1 Pro ile Aula F87 Pro. İkisi de klavye ve aynı sözcükleri
  taşıyor; rakam kuralı bu çifti zaten yakıyor. Rakam kuralı olmadan en
  yüksek oran **0,40**: HyperX kulaklık ile KlasseGear mousepad, ortak
  sözcükleri "black" ve "gaming". Aynı mağazadaki farklı ürün çiftleri
  (varyant hariç) 0,3'ün altında kalıyor. 105 farklı-ürün çiftinin 42'sini
  rakam kuralı da yakıyor.
- **Hata** başlıkları en çok 0,33'e çıkıyor: "Amazon.com.tr" ile Kingston
  başlığının sonundaki "-32TR".

0,5 eşiği yalnızca aşağıdaki dört örnekte yanlış sonuç veriyor. Hiçbiri
eşiğin yerinden kaynaklanmıyor.

### 3.2 Bugünkü eşikte yanlış sonuçlar

| Tür | Çift | Oran | Neden | Eşikle çözülür mü |
|---|---|---:|---|---|
| Yanlış alarm (vekil) | Amazon Ryzen 7 7800X3D: `#productTitle` ~ ilk görünür h1 "Ürün özeti, temel ürün bilgilerini sunar…" | 0,00 | Sayfanın ilk h1'i (`id="pqv-ingress"`) ekran okuyucu metni; görünmezlik sınıfı taşımadığı için `GORUNMEZ_IZLERI` atlamıyor. Worker'da önce `#productTitle` denendiği için bugün etkisiz; seçici kırılırsa ayıklayıcı bu metne düşer | Hayır. Bu durumda işaretin yanması **istenen** sonuç (başlık okuması bozuldu), yalnızca adı yanlış |
| Yanlış alarm | n11 kategori sayfası: "Soğutucu & Fan" ~ "Soğutucu & Fan - Kasa & Laptop Fanı - n11" | 0,33 | `_baslik_temizle` ayraç öncesini ancak 15 karakter ve üstündeyse kırpıyor ("Soğutucu & Fan" 14). Kısa başlık 2 belirteçli kalıyor; 3'ün altında örtüşme katsayısı yerine Jaccard kullanıldığı için son ek oranı düşürüyor | 0,3'te yanmaz ama o eşik farklı ürünleri kaçırır (§3.1). Kategori sayfası fiyatsız olduğu için worker'da beslenmiyor |
| Yanlış alarm (ham) | Aynı n11 çifti, temizlenmemiş `<title>` | 0,33 | Aynı neden | — |
| **Kaçırma** | Amazon: "HyperX Cloud III S Wireless **Black** Gaming Headset…" ~ "…**Black-Red**…" (farklı ASIN) | **1,00** | Bir başlık ötekinin belirteçlerini kapsıyor. Örtüşme katsayısı kesişimi küçük kümeye böler ve 1,0 verir; rakam yok, rakam kuralı da yakmaz | **Hayır, hiçbir eşikte.** Oran türünün bilinçli özelliği ("başlığın eki düşerse örtüşme katsayısı bunu yutar"): aynı özellik son ek düşmesini yutuyor (14 ham çiftin 13'ü 1,00) |

### 3.3 Belirteçleme

Büyük/küçük harf, Türkçe karakter ve noktalamada sorun görülmedi: "İşlemci"
→ `islemci`, "Kulaklığı" → `kulakligi`, "Türkçe" → `turkce`, "16:9" →
`16 9`. Mağaza son eki iki katmanda ayıklanıyor. `_baslik_temizle`
" : Amazon.com.tr: Bilgisayar" ve " | Nurus" eklerini kesiyor. Kesilemeyen
ek (sinerji'nin ", PRO-BLACK-XXL" stok kodu, Corsair `<title>`ındaki uzun
devam) örtüşme katsayısında 1,00 veriyor. 120 karakterde kırpılmış
başlıkların (Logitech, WD) son yarım sözcüğü atılıyor ("si", "Mesafe").

Bilgi kaybı olan ama bu veride yanlış sonuç üretmeyen iki davranış:

- **Tek harfli belirteçler atılıyor.** "Cloud III **S**", "B1" → `1`,
  "7800**X**3**D**" → `7800 3`, "Z407" → `407`, "Q Klavye". "Cloud III" ile
  "Cloud III S" belirteç düzeyinde aynı ürün.
- **Harf-rakam sınırında bölünme var.** "7800X3D" ile "7800X" `{7800, 3}` ve
  `{7800}` olur. Rakam kuralı iki yönlü fark istediği için yakmaz, oran
  1,00 olur. Bu örnek sentetiktir, veride yok. HyperX kaçırmasıyla aynı aile:
  **bir başlık ötekinin üst kümesiyse kural hiç yanmaz.**

Açık bir belirteçleme hatası (bug) bulunmadı.

## 4. Okuma yöntemi eşiği (`GUVEN_DUSUS_ESIGI`, 2 okuma)

Host başına yöntem dağılımı §1'deki tabloda. Fiyatlı 21 okumanın 19'u
`meta`, 2'si `secici`. `json-ld` ve `regex` hiç yok.

**Verinin söyleyebildiği:**

- Aynı kaynağın tekrar okumalarında yöntem sabit kalıyor. Nurus 9 okumada
  9/9 `meta`, Wraith 9 okumada 9/9 `meta`, 16–21 Ağustos arası. Bu iki üründe
  1, 2 ya da 3 okuma eşiğinin hiçbiri işaret üretmiyor, yani yanlış alarm
  yok. Ama dalgalanma da olmadığı için 2 okumanın 1 okumaya karşı neyi
  önlediği görülmüyor.
- Yöntem sırası doğruluğu göstermiyor. Sinerji'de Lian Li kasası `meta`
  güveniyle **1,00 TL** okunuyor (`product:price:amount` = "1.00", yer
  tutucu). Yöntem regex'in üstünde ama değer yanlış. Kaynağın referansı
  baştan `meta` olacağı için F7 bunu görmez; yakalanacaksa koruma katmanı
  (`karar.dogrula`) yakalar.
- Shopify sayfaları (Nurus, Wraith) JSON-LD'de `ProductGroup` taşıyor ama
  fiyat varyantlarda (`hasVariant`). Ayıklayıcı oraya inmiyor, yöntem bu
  yüzden `meta`. Bu davranış ileride değişirse referans "art arda iki
  güçlü okuma" kuralıyla yükselir, işaret yanmaz.
- Amazon'un 31 sayfasının hiçbirinde fiyat okunmuyor (V5). Amazon'da yöntem
  izlenmiyor; başlık yalnızca 3 stokta-yok sayfada besleniyor.

**Söyleyemediği:** 2 okumanın doğru sayı olup olmadığı. Bir yöntem
zayıflaması olayı hiç kaydedilmemiş. Bu eşiğin ölçülmesi için kaynak başına
okuma yöntemi geçmişi gerekiyor, bugün yalnızca son değer tutuluyor.

## 5. Sonuç ve öneriler (hiçbiri uygulanmadı)

1. **`BASLIK_ORTAK_ESIK` = 0,5 kalsın.** Ölçülen pay 0,46 (farklı) ile 0,62
   (aynı) arasında; 0,5 ve 0,6 ikisi de pay içinde. Değiştirmeyi
   gerektiren bir yanlış alarm ya da kaçırma örneği yok.
2. **`BASLIK_DEGISIM_ESIGI` ve `GUVEN_DUSUS_ESIGI` = 2 kalsın; "ölçülmedi"
   notu da kalsın.** Bu veri onları ölçemiyor.
3. **Karar senin (davranış değişikliği):** Varyant kaçırması (HyperX
   Black ↔ Black-Red). Renk ya da ek kelimeyle ayrılan varyant hiçbir
   eşikte yakalanmıyor. Fiyat takibinde renk varyantı çoğu zaman aynı
   fiyattadır; bu yüzden bunun "ürün değişti" sayılması gerekip gerekmediği
   bir ürün kararı. Sayılacaksa rakam kuralına benzer tek yönlü bir kural
   gerekir, örneğin yeni başlıkta referansta olmayan renk sözcüğü. Ama
   bunun bedeli son ek düşmesini yutma özelliğini daraltmak olur ve önce
   ölçülmesi gerekir.
4. **Ayıklayıcı bulguları (F7 dışı, rapor):**
   - Amazon `#pqv-ingress` h1'i görünmez sayılmıyor (§3.2).
   - Hepsiburada'nın "Güvenlik" sayfası (10/10) içerikten engel olarak
     tanınmıyor (`ayikla.engel_mi` False), `fiyat-yok` sayılıyor. Sayfalarla
     birlikte HTTP kodu saklanmadığı için worker'ın bu okumaları 403/429
     üzerinden yine de engelli sayıp saymadığı bu veriden belli değil.
     Sayılmıyorsa M2 engel beklemesi devreye girmez.
   - Sinerji'de `meta` ile okunan 1,00 TL yer tutucu fiyatı (§4).
5. **İleride ölçüm için:** 2 okuma eşiğini ölçecek veri, kaynak başına
   başlık ve yöntem geçmişidir. Bunu M8 deposu sağlamıyor: yalnızca
   başarısız ya da işaretli okumaları saklıyor. Okuma geçmişi gerekirse
   ayrı bir iş olarak ele alınmalı.

## 6. Tekrar koşmak

```powershell
.venv\Scripts\python.exe betikler\f7_olc.py hata_html            # özet
.venv\Scripts\python.exe betikler\f7_olc.py hata_html --ayrinti  # bütün çiftler
```

Bu belgedeki sayılar 71 sayfalık klasörden alındı. Tarama yeni sayfa
ekledikçe sayılar değişir; tablo başlıkları betiğin çıktısıyla bire bir
aynıdır.
