# Yol Haritası — kişisel kullanım

*3 Aralık 2026 · üç bakışın (karar ve bütçe, veri güveni, sadeleştirme) iki
turluk tartışmasının sonucu; rakamlar aynı gün veritabanından ölçüldü*

KeepMoney kişisel bir araç: tek kullanıcısı sahibi, amacı ona fayda sağlamak.
Halka açık ürün, çok kullanıcı ve gelir modeli hedef değil. "Sapasağlam"ın
buradaki anlamı dört soru:

1. **Güven** — gördüğüm fiyata güvenebiliyor muyum?
2. **Zamanlama** — doğru anda haberim oluyor mu?
3. **Karar** — hangisini, ne zaman alacağıma karar vermek kolaylaşıyor mu?
4. **Zahmet** — beni uğraştırıyor mu?

---

## 1. Ana bulgu: eksik olan özellik değil, okuma

| Ölçüm | Değer |
|---|---|
| Fiyat okunan gün sayısı (3,5 ayda) | **5** (20–23 Ağustos, 2 Aralık) |
| Fiyatlı okuma | 73 |
| Bugüne kadar üretilen uyarı | **0** |
| Sinyali olan ürün | 0 / 44 |
| Hedef fiyatı olmayan izleme | 33 / 40 |
| "Aldım" (kilitli), acil fiyat, yüzde eşiği kullanan izleme | 0 / 40 |
| Birden çok mağazadan izlenen ürün | 0 / 44 |

Analiz motoru sağlam ama aç:

- Sinyal (dip / ucuz / pahalı) son 90 günde en az **5 ayrı okuma günü** ister
  (`analiz.py:32`), dip ve yüzde uyarısı **7** (`worker.py:865, 912`). Sayılan
  takvim günü değil, okuma yapılan gün.
- Ağustos okumaları 90 günlük pencereden çıktı. Bugün her ürünün penceresinde
  en çok bir gün var; ilk sinyal için dört okuma günü daha gerekiyor.
- Geçmiş istemeyen tek uyarı **hedef fiyat** uyarısı (`worker.py:887-895`). O da
  33 izlemede kurulu değil.

Yani bugün hangi özellik eklenirse eklensin sistem susmaya devam eder. İlk iş
okuma gününü artırmak ve adaylara hedef koymak; ikisi de kod gerektirmiyor.

Worker'ın yalnızca istendiğinde açılması bilinçli bir tercih ve burada veri
kabul ediliyor. Okuma günü iki yolla artar: uygulama (`basla.bat`) daha sık
açılır ya da her Claude oturumunda odak seti bir kez taranır (bkz. §6).

## 2. Tartışmadan ne çıktı

Üç bakış ilk turda ayrı öneri yazdı, ikinci turda birbirinin iddialarını koddan
denetleyip tartıştı. Önceki taslağa göre değişenler:

- **Set içinde "yuva" şeması çıktı.** İki setin de bütçesi yok, yani yuvanın
  düzelteceği toplam hiçbir uyarıyı beslemiyor; adaylar eşdeğer de değil (20 bin
  TL'lik 2K ile 38 bin TL'lik 4K aynı yuvada). Yerine şemasız karşılaştırma
  tablosu. Öneren bakış da ikinci turda vazgeçti.
- **"Toplu duraklatma taramayı azaltır" yanlıştı.** Tarama seçimi izlemeye hiç
  bakmıyor (`worker.py:161-168`); duraklatılan ürün taranmaya devam ediyor.
- **"Öneri akışı var" eksikti.** Akakçe karşılığı arama ucu, adı hiç okunamamış
  üründe 409 dönüyor (`api/rotalar/izlemeler.py:135-139`); yani tam da engelli
  mağazalarda kilitli.
- **Tek kullanıcı ayarı çıktı.** Yerelde girişi kapatmak kimliksiz bir yol açar;
  gerçek sürtünme (7 günlük oturum) var olan bir ayarla çözülüyor.
- **Kargo alanı, "aldım" akışı, tasarruf defteri ertelendi.** Bugün kullanımları
  sıfır; ihtiyaç doğduğunda yapılacaklar listesinde.

Bir endişe doğrulamada düştü: izleme kotası kodda 30 görünüyor ama bu kurulumda
etkin değer 200.

---

## 3. Şimdi

Sıra önemli: yedek önce gelir, çünkü sonraki işler veriye dokunur.

### 0 — Kodsuz, bugün

- Dokuz adayın hepsine hedef fiyat (39, 40, 43, 44 eksik). Kargo hedefe dahil
  düşünülür.
- 43 (Ofisimi) hiç okunamıyor: Akakçe karşılığı varsa o eklenir, 43 silinir.
- Her oturumda odak seti taranır (`tara --izleme 36 … 44`).

Not: 40 numaralı Samsung G6 2 Aralık'ta 20.299 TL okundu; bu, aynı sınıftaki
37 ve 38 için konan hedeflerin (22.500 ve 21.000) altında. Hedefi olmadığı için
sistem haber vermedi. 15 satıcının ikincisi 23.999 TL; yani fiyat tek satıcıya
ait ve dünkü okuma, almadan önce yeniden bakılmalı.

### 1 — Yedek: açılışta ve her göçten önce *(küçük)*

Tüm veri tek SQLite dosyasında; iki yedek de elle alındı ve canlı dosyayla aynı
klasörde. `betikler/yedekle.sh` bash ve cron varsayıyor.

- `basla` ve veri değiştiren CLI komutları günde bir kez `yedekler/` altına
  kopya alır, son 7'yi tutar; `alembic upgrade` öncesi zorunlu.

**Bitti ölçütü:** uygulama iki ayrı gün açıldığında `yedekler/` altında iki
dosya var; sekizinci yedek en eskisini siliyor.

### 2 — Odak taraması *(küçük)*

- `tara --set <id>`
- Tur sırasında odak setin ürünleri önce
- Aktif izlemesi olmayan ürün taranmaz. Sayaçla değil `EXISTS` ile: `izleyen_sayisi`
  güvenilmez olduğu için bilerek kullanılmıyor (`worker.py:149-152`)
- CLI'ya `duraklat` / `surdur` (servis hazır)

**Bitti ölçütü:** duraklatılan ürün bir sonraki turda taranmıyor · `tara --set 2`
yalnızca set üyelerini okuyor · izleyeni olmayan 4 ürün seçilmiyor.

### 3 — Fiyatın gerçek yaşı *(küçük–orta)*

`son_kontrol` stokta-yok ve teyit bekleyen yanıtta da yenileniyor; 29 numaralı
izleme "2 Aralık'ta kontrol edildi" diyor ama fiyatı 23 Ağustos'tan. Set 1'in
toplamı da Ağustos fiyatına dayanıyor.

- Şema değişmeden `fiyat_ts`: fiyatlı son okumanın zamanı
- Kart, CLI ve bot "N gün önceki fiyat" yazar
- Panelde ve `durum` çıktısında tek satır: son başarılı okuma ne zaman, kaç
  ürünün fiyatı 7 günden eski

**Bitti ölçütü:** 29 numaralı izleme üç yüzde de fiyatının Ağustos'tan kaldığını
söylüyor.

### 4 — Karşılaştırma tablosu *(küçük)*

- `karsilastir <set_id>` (ve `--json`): aday × fiyat, satıcı, 2. satıcıya fark,
  hedefe fark, fiyat yaşı
- Şema ve göç yok; geçmiş istemez, ilk günden çalışır
- Adayları ayırmak için kod gerekmez: "Monitör adayları" ve "Masa adayları"
  diye iki set yeter

**Bitti ölçütü:** `karsilastir 2` dokuz adayı tek tabloda gösteriyor; 40
numarada "2. satıcı %18 pahalı" görünüyor.

### 5 — Sessiz saatte uyarı kaybolmasın *(küçük)*

00:00–08:00 arası uyarı hiç yazılmıyor (`worker.py:870-873`); sabah yeniden
taranacağı varsayılıyor. Worker elle açıldığı için bu varsayım tutmuyor.

- Uyarı yazılır, yalnızca Telegram iletimi sabaha ertelenir

**Bitti ölçütü:** gece 02:00'de hedefe inen fiyat web'de hemen görünüyor,
Telegram'a 08:00'den sonra gidiyor.

### 6 — Günlük sürtünme *(küçük)*

- Web oturumu 7 gün sürüyor ve yenilenmiyor (`ayarlar.py:39`). `.env`'e
  `KEEPMONEY_JWT_OMUR_DK` ile 30–90 gün yazmak yeter (sahibi yapar)
- E-posta gönderimi kapalıyken Ayarlar'daki çözülemeyen "doğrulanmadı" uyarısı
  gizlenir

### 7 — Geliştirme döngüsü *(küçük)*

- CI'da `postgres`, `imaj` ve `yigin` işleri yalnızca ilgili dosyalar
  değiştiğinde koşar; SQLite göç testleri her PR'da kalır. Zorunlu kontrol
  ayarı birlikte değişmeli, yoksa koşmayan iş PR'ı bekletir
- Dependabot: Docker çıkar, pip ve npm aylık
- Yerelde hızlı koşu: gerçek tarayıcı testleri varsayılan dışı

---

## 4. Sonra — tetikleyicisi gelince

| İş | Ne zaman | Emek |
|---|---|---|
| Boşluklu geçmişte dürüst cümle: "N günün en düşüğü" yerine "okuma yapılan N gün"; `gecmis_gun` 90 günlük pencereyi saysın; bağlam yokken eski sinyal silinsin | İlk ürün 5 okuma gününe ulaşmadan | küçük |
| Telegram uyarısına mağaza linki ve düğmeler | İlk gerçek uyarıdan önce | küçük |
| "Aldım": CLI komutu, tarih, alınan ürüne uyarının kesilmesi | Alım haftası | küçük |
| Öneri ucundaki 409 kilidi: link adından arama | İkinci engelli aday çıktığında | küçük |
| Akakçe fiyat geçmişi: yarım günlük yazılı araştırma (gerçek sayfaya istek gerekir, sahibinin onayıyla) | Okuma günü birikmeye başladıktan sonra | küçük |
| Bayat fiyat "hedefte / fırsat / set toplamı" iddiası üretmesin; eski uyarı sonradan iletilmesin | Fiyat yaşı etiketi yerleştikten sonra | orta |
| Analize kapsama bilgisi (okuma günü / takvim günü) | Sinyaller görünmeye başlayınca | orta |
| Kargo / ek maliyet alanı | Hedefe katmak yetmediğinde | küçük |

## 5. Çıkarıldı

- **Yuva şeması** — tek seferlik 1 + 1 alım için kalıcı model ve gerçek veriye
  dokunan göç.
- **Geçmişsiz "al / bekle" cümlesi** — bir günlük veriyle yargı gürültü; değerli
  iki bilgi (hedefe fark, 2. satıcıya fark) tabloya sütun oldu.
- **Elle fiyat girişi ve yer imi** — elle giriş iki haftada bırakılır; yer imi
  doğrulanmamış bir yol.
- **Tasarruf defteri, kampanya takvimi, günlük özet, otomatik kargo okuma.**
- **Yarım özelliklerin (`kategori`, set şablonu) üstüne yeni iş.**

## 6. Asla

- Sinyal eşiklerini düşürmek ya da boş günleri tahminle doldurmak. İki günlük
  veride her fiyat diptir.
- Otomatik eşleşen, içe aktarılan ya da elle girilen fiyatı işaretsiz kendi
  serimize yazmak.
- Yerelde girişi kapatmak.
- Bot duvarı aşmak; engelli mağazayı daha sık denemek.
- Çok kullanıcılı, PostgreSQL ya da Docker kodunu sökmek. O yöne yeni yatırım
  da yok.
- Worker için kalıcı görev.

## 7. Sahibinin kararları

- Dokuz adayın hedef fiyatları (özellikle 40)
- 43 (Ofisimi): Akakçe karşılığı aransın mı, silinsin mi
- "Her oturumun başında odak setini tara" için kalıcı izin (verilirse
  `CLAUDE.md`'ye yazılır; bugünkü kural "yalnızca istendiğinde")
- `.env`'de oturum süresi
- Eski 31 izleme: 2. adımdan sonra duraklatmak taramayı da durdurur, ama o
  ürünlerin geçmişi birikmez
