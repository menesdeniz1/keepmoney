# Mimari Kararlar

Bu belge **neden** böyle yapıldığını tutar. Kod ne yaptığını zaten söylüyor; buradaki kararlar ise ileride "bu neden böyle?" diye sorulduğunda cevap versin diye yazıldı. Bir kararı değiştirmeden önce gerekçesini oku.

---

## K1 — Küresel ürün / kişisel izleme ayrımı

**Karar:** Fiyat ve fiyat geçmişi **küresel** (`Product` / `Source` / `PriceReading`); hedef, susturma, set üyeliği **kişisel** (`Watch`).

**Alternatif (reddedildi):** `setprice`'ta olduğu gibi ürünü kullanıcıya bağlamak (`user_id` + `unique(user_id, url)`).

**Neden reddedildi — iki bağımsız sebep:**

1. **Maliyet.** 500 kişi aynı ekran kartını izliyorsa o sayfa 500 kez taranır. Scraping bu ürünün en pahalı kalemi; kullanıcı sayısıyla doğrusal büyüyen bir maliyet, ücretsiz bir servisi imkânsız kılar. Küresel modelde aynı sayfa **1 kez** taranır ve ürün paylaşımı arttıkça **kullanıcı başına maliyet düşer**.

2. **Değer.** Kişiye özel geçmişte yeni kullanıcı ilk gün boş grafik görür ve "bu iyi fiyat mı" sorusuna en az 5 gün cevap alamaz — yani ürünün ana vaadi ilk hafta çalışmaz. Küresel geçmişte kullanıcı ürünü eklediği an aylarca geriye giden grafiği görür.

**Bedeli:** Ürün kimliği artık paylaşılan bir kaynak. Bir kullanıcının ürün adını düzenlemesi herkesi etkiler → ad/kategori düzenlemesi ya moderasyona ya da kişisel bir "takma ad" alanına ihtiyaç duyacak. Bu bilinçli bir borç, Faz 3'te ele alınacak.

---

## K2 — Ürün ≠ URL

**Karar:** `Product` mantıksal üründür; `Source` onun bir mağazadaki sayfasıdır. Bir ürün N kaynak taşır, güncel fiyat bunların **en ucuzudur**.

**Neden:** Kullanıcının aradığı şey "şu ürün en ucuz nerede" — tek mağazayı izlemek sorunun yarısını çözer. Ayrıca dayanıklılık: bir kaynak ölse (404) veya bot duvarına takılsa ürün kör kalmaz.

**Ek fayda:** Toplayıcı siteler (`Source.toplayici = True`) tek sayfada N satıcının en ucuzunu verir — N mağaza taramaktan çok daha ucuz. Ölçeklenmede tercih edilen yol budur.

---

## K3 — Analiz katmanı saf fonksiyonlardan oluşur

**Karar:** `analiz.py` ve `karar.py` veritabanı, ORM, ağ veya framework bilmez. Girdi: veri sınıfları. Çıktı: veri sınıfları.

**Neden:**
- **Tek tanım.** Tarama worker'ı, API ve Telegram botu aynı fonksiyonu çağırır; üç yerde üç farklı "dip bölgesi" tanımı oluşamaz. (Öncül projelerde tam olarak bu olmuştu: `tracker`'ın `fiyat_baglami`'si ile `setprice`'ın `detect_bottom_zone`'u farklı şeyler hesaplıyordu.)
- **Test edilebilirlik.** 82 testin çoğu kurulum gerektirmeden, gerçek senaryolarla çalışıyor.
- **Taşınabilirlik.** SQLite → Postgres geçişi bu katmanı hiç etkilemez.

---

## K4 — Tüm analiz günlük minimumlar üzerinden

**Karar:** Hiçbir istatistik ham okuma listesi üzerinden hesaplanmaz; önce gün başına tek değere (o günün en düşüğü) indirgenir.

**Neden:** Tarama sıklığı ürüne göre değişir. Sık taranan ürün günde 48 okuma, seyrek taranan 2 okuma üretir. Ham listede birincinin fiyatları medyanı domine eder ve "günlerin %70'inden ucuz" gibi bir ifade anlamını yitirir. Gün başına tek değer, ürünler arası karşılaştırmayı da tutarlı kılar.

---

## K5 — Koruma katmanı: yanlış alarm > kaçırılmış fırsat

**Karar:** Şüpheli fiyat bildirime dönüşmez; ikinci okumayla doğrulanır. Aşırı sapmalarda 2-okuma onayı bile geçersizdir.

**Neden:** Kullanıcı bir kez "5.000 TL'ye düştü!" bildirimi alıp sayfada 50.000 TL görürse ürüne bir daha güvenmez. Kaçırılan bir fırsatın maliyeti ise sıfıra yakın — fiyat genelde bir süre düşük kalır.

**"Aşırı şüpheli" neden ayrı bir kategori:** Bozuk bir kaynak **düzelene kadar kendisiyle tutarlı kalır**. İki ardışık okumanın örtüşmesi doğruluk kanıtı değildir. İki gerçek vaka bu kuralı doğurdu:

- Bir mağaza linki genel kategori sayfasına düşmüştü; regex oradan hedefin çok altında **sabit** 1.260 TL okuyordu. Sayfa hep aynı yanlış değeri döndürdüğü için "tutarlı" sayılıp iki kez yanlış alarm gitti.
- Güvenilir bir json-ld kaynağında tek bir pazaryeri satıcısı ürünü gerçek değerinin 11 katına listelemişti; site bunu saatlerce "en ucuz" gösterdi. Kaynak güvenilirdi, veri hatalıydı.

Bu yüzden `dogrula()` üç durum döner: `temiz` / `beklemede` / `bozuk` — sonuncusundan çıkış yalnızca güvenilir kaynaktan makul bir okumayla mümkündür.

---

## K6 — Sahte indirim tespiti iki şartlıdır

**Karar:** Bull-trap için hem (a) fiyatın 90 günün medyanından %10+ pahalı olması, hem (b) son 14 günde daha yüksek bir fiyat görülmüş olması gerekir.

**Neden:** `setprice`'taki tek şartlı sürüm ("önceki fiyattan düşük ve medyandan pahalı") normal fiyat dalgalanmasını da tuzak sayıyordu — her küçük düşüş yanlış pozitif üretiyordu. İki şartın kesişimi "gerçekten bir indirim anlatısı var mı" sorusunu sorar.

---

## K7 — Telegram bağlama: deep-link token, elle chat ID değil

**Karar:** Kullanıcı chat ID'sini elle yazmaz. Web tek kullanımlık token üretir → `t.me/bot?start=<token>` → bot doğrular ve `chat_id`'yi kendisi yazar. `User.telegram_chat_id` tekil (unique).

**Neden:** Bot yalnızca bildirim gönderiyorken elle giriş zararsızdı. Ama bot **yazma yetkisi** kazandığı anda (hedef değiştirme, ürün silme) gelen mesajın `chat_id`'sinden kullanıcı çözülecek. Herkesin elle doldurabildiği bir alan bu durumda doğrudan hesap ele geçirme yoludur.

---

## K8 — Kuyrukta bekleme yerine erteleme

**Karar:** Bir hostun kuyruk beklemesi 180 saniyeyi aşacaksa o kontrol **atlanır**, beklenmez.

**Neden:** Cezalı bir hostun sırasını bekleyen görev worker slotunu dakikalarca işgal eder. Birkaç slot birden cezalı hosta denk gelince tüm tarama saatlerce kilitlenir — `tracker`'ın loglarında 15-57 dakikalık açıklanamayan sessizlikler tam olarak buydu.

---

## K9 — SQLite ile başla

**Karar:** Varsayılan SQLite; `KEEPMONEY_VERITABANI_URL` ile Postgres'e geçilir.

**Neden:** Asıl darboğaz her zaman scraping olacak, veritabanı değil. SQLite tek makinede birkaç bin kullanıcıyı taşır. Postgres'e geçiş noktası net: tarama worker'ını ayrı makineye alacağın gün — SQLite'ın tek yazar kısıtı orada bağlar.

*Güncelleme (Faz 2):* Migrasyon için Alembic kuruldu (bkz. K15). Katman zaten soyut olduğu için geçiş tek satırlık ayar değişikliği.

---

## K10 — Saat dilimi: DB'de UTC, her yerde Türkiye saati

**Karar:** Veritabanına naive UTC yazılır; kullanıcıya gösterilen ve analizde kullanılan her şey `Europe/Istanbul`. Tek dönüşüm noktası `zaman.py`.

**Neden önemli:** "Gün" sınırı günlük minimum hesabını doğrudan belirler. UTC gününe göre gruplasaydık, Türkiye saatiyle 01:00'de görülen bir fiyat düşüşü bir *önceki* günün minimumuna yazılırdı — kullanıcı "dün 48.500'dü" derken Türkiye gününü kastediyor, "son 30 günün dibi" bildirimi yanlış günü işaret ederdi.

**Neden DB'de UTC:** SQLite saat dilimi bilgisini saklamaz; yarı-aware bir şema en kötü seçenektir (bazı satırlar aware, bazıları değil). Tüm DB değerleri koşulsuz UTC kabul edilir.

**Kural:** Kodda `datetime.now()` / `date.today()` yasak — `zaman.py` fonksiyonları kullanılır. Linter'da DTZ kuralları bu yüzden kapalı (politika tek yerde, her modülde susturma gerekmesin diye).

---

## K11 — Koruma durumu kaynağa ait, kullanıcıya değil

**Karar:** 2-okuma doğrulaması ve "bozuk kaynak" sayacı `Source` tablosunda tutulur; cooldown/susturma `Watch`'ta.

**Neden:** "Bu okuma güvenilir mi?" nesnel bir sorudur — cevabı her kullanıcı için aynıdır. Kullanıcı başına tutulsaydı aynı şüpheli fiyat her izleyici için ayrı ayrı doğrulanır, N kat gereksiz istek atılırdı. "Bildirim gitmeli mi?" ise özneldir (kimin hedefi, kimin susturması) — o Watch'ta kalır.

---

## K12 — Tarama sıklığı sabit değil, uyarlanabilir

**Karar:** Her ürünün kendi `kontrol_araligi_dk` değeri var, her taramadan sonra yeniden hesaplanıyor: hedefe %10'dan yakınsa 30 dk, bir haftadır %1'den az oynadıysa 24 saat, aksi halde 3 saat. Sıra `izleyen_sayisi`'na göre — çok izlenen ürün önce.

**Güncelleme (Aralık 2026):** Tarama turu yalnızca en az bir **aktif** izlemesi olan ürünü seçer; duraklatma uyarıyla birlikte taramayı da durdurur (açık `tara --izleme/--set` isteği hariç). Sıranın ilk anahtarı artık odak: aktif izlemesi hedef fiyat taşıyan ya da bir sete üye olan ürün önce gelir; ardından hiç taranmamış, en çok gecikmiş, çok izlenen (`worker.py::taranacak_urunler`). Süzgeç `izleyen_sayisi` sayacıyla değil `watches` tablosu üzerinden `EXISTS` ile yazılır.

**Neden:** Ölçeklenmenin tek gerçek kaldıracı bu. Her ürünü saatte bir taramak 500 kullanıcıda imkânsız; ama izlenen ürünlerin çoğu aylarca kıpırdamıyor. Bütçe yetmediğinde en çok kişiyi etkileyen ürünün güncel kalması, herkesin eşit derecede bayat kalmasından iyidir.

---

## Öncül projelerden ne alındı, ne alınmadı

### `tracker`'dan alındı
`parse_tl` (TL binlik/ondalık ayrımı) · şüpheli + aşırı şüpheli koruması · 2-okuma doğrulaması · `HostThrottle` + üstel geri çekilme + erteleme · çoklu kaynak/en-ucuz seçimi · 90 günlük fiyat bağlamı · 30-gün-dibi sinyali · set toplamı kavramı

### `setprice`'tan alındı
Çok kullanıcılı ürün vizyonu · set/şablon kavramı · bull-trap fikri (şartı sıkılaştırılarak) · alert türleri · domain sağlık takibi

### Bilerek alınmadı
- **Excel katmanı** — proje artık DB merkezli, Excel köprüsü ölü ağırlık
- **AI karar motoru** — şimdilik hayır. Deterministik analiz `iyi_firsat` sinyalini zaten üretiyor; LLM katmanı ücretsiz kotalarla ölçeklenmez ve açıklanabilirliği düşürür. İleride "gerekçe metni yaz" rolüyle geri gelebilir, karar verici olarak değil.
- **Benchmark/performans skoru** — canlı veri kaynağı olmadan elle küratörlü 37 satırlık liste, kapsamı dar ve bakımı belirsiz bir özellikti
- **Celery/Redis** — tek worker süreci bu ölçekte yeterli; kuyruk altyapısı gerçek bir darboğaz görülmeden eklenmeyecek

---

## K13 — Katmanlar: bağımlılık yönü içeri doğru

**Karar:** Dört katman, tek yönlü bağımlılık.

```
SUNUM      api/ (rotalar) · [Faz 4] telegram botu
UYGULAMA   servisler/ — use-case'ler, iş kuralları
ALAN       analiz · karar · fiyat · zaman — SAF, sıfır bağımlılık
ALTYAPI    models · db · ayikla · cekici · siteler · throttle
```

**Kurallar:**
- `servisler/` içinde `fastapi` import edilmez. Aynı fonksiyonları Telegram botu da çağıracak; kural iki yerde yazılmasın.
- Rotalar iş kuralı içermez — servis çağırır, istisnayı HTTP koduna çevirir.
- Alan katmanı ORM bilmez; girdisi ve çıktısı veri sınıflarıdır.

**Neden:** Öncül projelerin en pahalı hatası, iş mantığının rota fonksiyonlarına yayılmasıydı — `setprice`'ta link çözümleme bloğu iki endpoint'te **birebir kopyalanmıştı** (~50 satır). Bot eklendiğinde üçüncü kopya kaçınılmazdı.

---

## K14 — API şemaları ORM modellerinden ayrı

**Karar:** `semalar.py` (Pydantic v2) ile `models.py` (SQLAlchemy) ayrı.

**Neden:** Veritabanı şeması iç mesele, API sözleşmesi dış mesele. `Watch.son_bildirim_ts` gibi iç alanlar dışarı sızmamalı; `yorum` gibi hesaplanan alanlar DB'de olmadığı halde dışarı verilmeli. Tek sınıfa bindirmek zamanla ya API'yi ya şemayı rehin alır.

---

## K15 — Alembic, `create_all` değil

**Karar:** Şema değişikliği migrasyonla yapılır. `create_all` yalnızca geliştirme ortamında, testlerde ve ilk kurulumda.

**Neden:** `create_all` VAR OLAN tabloyu güncellemez — modele kolon eklersin, üretimde sessizce eski şemayla çalışmaya devam eder ve hata ancak o kolona yazmaya kalkınca çıkar. `setprice`'ın "hafif otomatik migrasyon"u (ALTER TABLE ile kolon ekleme) bu yaranın üstünü kapatan bir yamaydı; kolon silme/tip değiştirme desteklemiyordu. Alembic `render_as_batch=True` ile SQLite'ta da tam yetenekli.

**Doğrulama:** `alembic check` — model ile migrasyonların uyuşup uyuşmadığını CI'da denetler.

---

## K16 — Kanonik URL, küresel ürün modelinin can damarı

**Karar:** Ekleme sırasında URL normalize edilir: şema/host sabitlenir, takip parametreleri (`utm_*`, `gclid`, `sellerId`, `boutiqueId`…) atılır.

**Neden:** Aynı ürünün linki kampanya etiketleriyle geliyor. Normalize edilmezse aynı sayfa N kez taranır (maliyet), fiyat geçmişi N'e bölünür (analiz bozulur) ve kullanıcı aynı ürünü iki kez ekleyebilir. K1'deki paylaşım kazancı tamamen buna bağlı.

---

## K17 — Ürün adı önce URL'den, sonra gerçek başlıktan

**Karar:** İzleme eklenirken ağa ÇIKILMAZ; ad URL'den türetilir ve `ad_gecici=True` işaretlenir. İlk başarılı taramada gerçek başlıkla değiştirilir, bayrak düşer.

**Neden:** İstek içinde sayfa çekmek kullanıcıyı 10-20 saniye bekletir ve mağaza yavaşsa istek zaman aşımına uğrar. Bayrak, kullanıcının sonradan düzelttiği adın taramalarca ezilmesini de önler.

---

## K18 — Yapılandırma tek kaynaktan; CI bunu denetler

**Karar:** Her ayar `ayarlar.py`'de tiplenmiş olarak tanımlıdır. Kodun başka hiçbir yerinde `os.environ` okunmaz — `db.py` dahil.

**Nasıl öğrenildi:** `ayarlar.py` eklendiğinde `db.py` eski hâliyle kaldı ve `os.environ["DATABASE_URL"]`i kendisi okumaya devam etti. İki doğruluk kaynağı oluştu: testler bir dosyaya, Alembic başka dosyaya yazdı. Yerelde hiçbir belirti yoktu (her iki dosya da vardı); CI temiz makinede `table domain_health already exists` ile patladı.

**Alınan önlemler:**
- `db.py` artık `ayarlar().veritabani_url` okuyor; regresyon testi ikisinin eşitliğini doğruluyor.
- `init_db()` yalnızca `ortam == "gelistirme"` iken çalışıyor. Testler kendi oturumlarını enjekte ediyor, dosya veritabanına hiç dokunmuyorlar.
- CI'da `alembic check` var: model ile migrasyon ayrışırsa build kırılır.

**Ders:** Yerelde geçen ama CI'da patlayan hata, neredeyse her zaman *kirli durumun gizlediği* bir hatadır. Temiz makinede çalışmayan şey aslında hiç çalışmıyordur.

---

## K19 — JWT anahtarı en az 32 bayt (RFC 7518 §3.2)

**Karar:** Üretimde kısa anahtar uygulamayı AÇILIŞTA durdurur; geliştirmede uyarı verir.

**Nasıl fark edildi:** PyJWT test çalıştırmasında `InsecureKeyLengthWarning` üretti — CI'ya koyduğum anahtar 16 baytlıktı. Uyarı testte çıktı ama aynı hata üretimde de yapılabilirdi ve orada sessiz kalırdı.

**Neden ölümcül:** HS256'da kırılan imza anahtarı, istediğin kullanıcı adına geçerli token üretmek demektir — yani tam hesap devralma. Doğrulamanın yeri açılış anıdır.

---

## K20 — Anahtar politikası: uzunluk değil, entropi

**Karar:** JWT imza anahtarı üretimde üç kontrolden geçer — en az **256 bit (32 bayt)**, en az 12 farklı karakter, ve şablon değeri içermemek. Uygulama kendi ürettiğinde **384 bit (48 bayt)** üretir.

**Sayı nereden geliyor:** RFC 7518 §3.2, HS256 için anahtarın "hash çıktısı kadar (256 bit) ya da daha büyük" olmasını **zorunlu** kılar. OWASP ve büyük kimlik sağlayıcılarının dokümanları aynı sayıyı verir. 256 bit tabandır, tartışmalı değildir.

**Neden 384 bit üretiyoruz:** Tabanı tam sınırda kullanmak, ileride HS384'e geçmek gerekirse anahtar yenilemek demektir. 16 bayt fazlanın maliyeti sıfır.

**Asıl mesele uzunluk değil:** İlk sürüm yalnızca bayt sayıyordu. `"a" * 64` bu kontrolden geçiyordu — 512 bit uzunluk, ~5 bit gerçek entropi. Anahtar bir **parola değil**, rastgele bir bit dizisidir; CSPRNG'den üretilmelidir. Entropiyi bir string'den kesin ölçmek mümkün değil, ama açıkça zayıf olanı yakalamak mümkün: tek karakterden ibaret olanlar ve `.env.example`'dan kopyalanıp unutulmuş `changeme` türü değerler.

**Neden açılışta patlatıyoruz:** Zayıf imza anahtarı = istediğin kullanıcı adına geçerli token üretmek = tam hesap devralma. Bu hatanın ortaya çıkacağı bir sonraki an, saldırının gerçekleştiği andır. Doğrulamanın yeri açılış anıdır.

**Sonraki adım (henüz yapılmadı):** Anahtar rotasyonu — imzalama için tek "aktif" anahtar, doğrulama için eski anahtarların da kabul edildiği bir liste. Kullanıcı sayısı anlamlı hâle gelince eklenecek; şimdi eklemek kullanılmayan karmaşıklık olurdu.

---

## K21 — CORS'un env'den okunması: neden `NoDecode`?

**Karar:** `Annotated[list[str], NoDecode]` + `field_validator`. Hem `a.com,b.com` hem `["a.com"]` biçimi çalışır. Üretimde `*` reddedilir.

**Sorun neydi:** pydantic-settings, karmaşık tipleri (list, dict) ortam değişkeninden okurken **JSON olarak çözmeye çalışır** ve bunu doğrulayıcılardan ÖNCE yapar. Yani `mode="before"` validator'ım hiç çalışmıyordu; `KEEPMONEY_CORS_KAYNAKLARI=https://a.com,https://b.com` `SettingsError` veriyordu. Ayar pratikte yalnızca JSON dizisiyle verilebiliyordu.

**Yaygın üç yaklaşım — üçü de meşru:**

| Yaklaşım | Artı | Eksi |
|---|---|---|
| **`NoDecode` + validator** *(seçtiğimiz)* | Kütüphanenin resmî hook'u; alan gerçek `list[str]` kalır | pydantic-settings'e özgü bir kavram bilmek gerekir |
| Alanı `str` tut, `@property` ile böl | En az sihir, en okunaklı | Tip artık sözleşmeyi anlatmıyor; iki isim gerekir |
| Hiç uğraşma, env'e JSON yaz | Sıfır kod | Deploy eden kişiye `["https://a.com"]` yazdırmak; tırnak/kaçış hataları |

Birinciyi seçtik çünkü alanın tipi `list[str]` kalıyor — API sözleşmesi ve IDE ipuçları doğru çalışıyor.

**Not:** Birçok ekip CORS'u uygulamada hiç yönetmez, ters vekilde (nginx/Caddy/Traefik) çözer. Bu da geçerli; tek sunuculu FastAPI kurulumunda uygulamada tutmak daha basit.

**`*` neden üretimde yasak:** `allow_origins=["*"]` ile `allow_credentials=True` birlikte **kullanılamaz** — CORS spesifikasyonu yasaklar, tarayıcı isteği reddeder. Starlette yapılandırmayı sessizce kabul eder; hata ancak üretimde "neden çalışmıyor" olarak görülür. Açılışta yakalamak çok daha ucuz.

---

## K22 — Oturum httpOnly çerezde, localStorage'da değil

**Karar:** Giriş, token'ı `httpOnly` + `SameSite=lax` çerez olarak kurar. API **iki** kaynağı da kabul eder: çerez (tarayıcı) ve `Authorization: Bearer` (programatik istemci, CLI, testler).

**Neden:** SPA'larda JWT'yi `localStorage`'da tutmak yaygındır ama zayıftır — sayfaya sızan herhangi bir üçüncü parti script token'ı okuyup dışarı gönderebilir. `httpOnly` çerezi JavaScript ne okuyabilir ne yazabilir. `SameSite=lax`, CSRF'in büyük kısmını kapatır (GET dışı istekler çapraz siteden çerez taşımaz). `secure` yalnızca üretimde açık, çünkü yerelde HTTP kullanılıyor ve secure çerez tarayıcıya hiç ulaşmaz.

**İkisini birden desteklemek** yaygın profesyonel kalıptır: web'e en güvenli yolu verir, entegrasyonlara standart yolu bırakır.

**Yapılmadı:** Token iptali (kara liste). `/cikis` çerezi siler ama token süresi dolana kadar teknik olarak geçerli kalır. Gerçek iptal, her istekte bir kara liste sorgusu demektir; kullanıcı sayısı anlamlı olunca eklenecek.

---

## K23 — Uyarı iletimi: outbox kalıbı

**Karar:** Worker `Alert` satırını yazar (`telegram_gonderildi=False`); ayrı bir gönderici döngüsü iletir ve bayrağı çevirir.

**Neden:** Worker'ın içinden HTTP çağırmak iki şeyi birden riske atar — Telegram yavaşsa tarama turu uzar, hata anında uyarı buharlaşır. Outbox kalıbı bunun standart cevabıdır: üretim ile iletim ayrı sorumluluklardır, arada dayanıklı bir kayıt vardır.

Gönderim başarısızsa bayrak çevrilmez → sonraki turda yeniden denenir. Telegram'ı bağlamamış kullanıcının uyarısı web'de duruyor; bayrağı çevirilir ki her turda boşuna denenmesin.

---

## K24 — Kuyruk (Redis/Celery/arq) YOK

**Karar değişikliği:** Önceki planda arq vardı; uygularken yanlış araç olduğu görüldü.

**Neden:** Kuyruk altyapısı, *"kullanıcı bir iş tetikler, N worker paylaşır"* problemini çözer. Bizim iş bu değil: periyodik olarak **sırası gelmiş** ürünleri taramak. Sıranın kendisi zaten veritabanında — `Product.son_kontrol + kontrol_araligi_dk`. Yani **DB kuyruğun ta kendisi.** Üstüne Redis koymak aynı bilgiyi ikinci bir yerde tutmak, yeni bir arıza noktası eklemek ve bir bileşen daha işletmek demekti.

**Geçiş yolu açık:** İkinci worker gerektiğinde `taranacak_urunler`'e Postgres'in `SELECT ... FOR UPDATE SKIP LOCKED`'ı eklenir — kuyruk kütüphanesi olmadan yatay ölçekleme. O gün gelmeden altyapı kurmak, kullanılmayan karmaşıklıktır.

**Güncelleme (K67):** Çoklu worker, `SKIP LOCKED` yerine veritabanından bağımsız süreli bir ürün kirasıyla (`Product.kira_bitis`) çözüldü — yine kuyruk kütüphanesi yok.

---

## K25 — Ortaklık (affiliate): kanonik URL'ye dokunulmaz

**Karar:** Ortaklık etiketi **tıklama anında** eklenir; `Source.url` temiz kalır.

**Neden mimari:** `Source.url` kanonik anahtardır (K16) — iki kullanıcının aynı ürüne düşmesi ona bağlı. Etiketi kalıcı yazsak: aynı ürün farklı etiketlerle farklı satırlara bölünür, scraper mağazaya ortaklık parametresiyle gider (gereksiz, bazı programlarda kural ihlali), ve etiket değişince tüm geçmiş bağı kopar.

**Üç kural testle korunuyor:**
1. **Tarafsızlık** — ortaklık, "en ucuz" seçimini etkilemez. `karar.en_iyi_kaynak` yalnızca fiyata bakar ve `affiliate` modülünü hiç tanımaz.
2. **Şeffaflık** — link arayüzde "ortaklık" rozetiyle işaretlenir, `rel="sponsored"` taşır ve altında açıklama vardır. Fiyat tavsiyesi veren bir üründe gizli komisyon, ürünün tüm iddiasını çürütür.
3. **Başkasının kodu ezilmez** — URL'de zaten bir ortaklık parametresi varsa dokunulmaz; bu, programdan atılma sebebidir.

---

## K26 — PWA: uygulama kabuğu önbelleklenir, API YANITLARI ASLA

**Karar:** `vite-plugin-pwa` ile precache; `/api`, `/metrics`, `/saglik` önbellek dışı.

**Neden elle service worker yazılmadı:** Bayat uygulama kabuğu, elle yazılan SW'lerin en yaygın hatasıdır — kullanıcı günlerce eski sürümü görür ve "temizle" demeden düzelmez. Plugin precache manifestini derlemeden üretir ve otomatik günceller.

**Neden API önbelleğe alınmaz:** Bu ürünün tüm iddiası fiyatın *güncel* olması. Önbellekten dünkü fiyat servis edilirse kullanıcı "dip" sanıp alır. Çevrimdışı çalışması gereken tek şey kabuktur.

---

## K27 — SSRF: her sıçrama doğrulanır, tek kapı yetmez

**Karar:** `aglar.py` tek doğrulama noktası; `url_sorunu()` şemayı, yazılı IP'yi ve **çözülmüş tüm A/AAAA kayıtlarını** denetler. Yönlendirmeler elle takip edilir ve **her adımda** yeniden doğrulanır.

**Tehdit:** Kullanıcı keyfi URL veriyor, sunucu ona istek atıyor — SSRF'in ders kitabı tanımı (OWASP A10). `https://169.254.169.254/latest/meta-data/iam/security-credentials/` bulut IAM anahtarlarını döndürür ve sayfa başlığı ürün adı olarak kullanıcıya geri gösterildiği için bu kör bir SSRF bile değil, doğrudan sızdırma kanalı.

**Neden tek kapı yetmedi (yaşandı):** İlk düzeltmede yalnızca `requests` yolu kapatıldı. `cloudscraper` yolunda tek bir `dogrula(url)` vardı ve yönlendirmeleri kütüphane takip ediyordu; Playwright yolunda tarayıcının kendisi takip ediyordu. Yani halka açık bir adres 302 ile iç ağa sapabiliyordu. **Ders:** koruma, ağa çıkan HER yolda olmalı ve kopyalanmamalı. Yönlendirme döngüsü artık requests/cloudscraper arasında paylaşılıyor, Playwright'ta ise yönlendirme ve alt kaynaklar dahil her istek `route` süzgecinden geçiyor.

**Kabul edilen artık risk:** DNS rebinding (doğrulama ile bağlantı arasında DNS cevabının değişmesi). Tam çözüm çözülen IP'ye bağlanıp Host başlığını elle vermek; requests'te ek taşıyıcı gerektiriyor. Pencere dar, yüzey sınırlı — kayda geçirildi.

---

## K28 — Hız sınırı bellekte, Redis'te değil (şimdilik)

**Karar:** Giriş/kayıt için süreç içi kayan pencere sayacı. IP+e-posta anahtarı.

**Neden yeterli:** Amaç kararlı bir saldırganı durdurmak değil — o mümkün değil. Amaç sözlük saldırısını **ekonomik olmaktan çıkarmak**. Tek instance'ta bu doğru çalışır ve sıfır bağımlılık getirir.

**Sınırı açıkça yazıyoruz:** Çok instance'ta her biri kendi sayacını tutar, efektif limit N katına çıkar; yeniden başlatmada sayaç sıfırlanır. Çok instance'a geçilen gün Redis'e taşınacak. Tek sayaç için bugünden koca bir bileşen işletmek, K24'teki kuyruk kararıyla aynı gerekçeyle reddedildi.

---

## K29 — Ölçümler: her SÜREÇ kendi ucunu yayınlar

**Karar:** `api` → `/metrics` (HTTP ölçümleri), `tarayici` → `:9100/metrics` (tarama ve kapsam ölçümleri). Prometheus iki hedefi ayrı toplar.

**Yakalanan hata:** Tarama sayaçları (`kaynak_okuma`, `fiyat_guveni`, `bayat_urun`…) `tarayici` sürecinde artıyordu ama `/metrics` yalnızca `api` sürecinde sunuluyordu. `prometheus_client`in kayıt defteri **süreç içidir** — API bu sayaçları hiçbir zaman göremezdi. Kod doğruydu, sayaçlar artıyordu, panolar boş kalıyordu. Bu, ölçüm olmamasından daha kötüdür: "ölçüyoruz" sanılır. Ürünün baştan beri yazdığı bir numaralı risk (scraping'in sessizce bozulması) tam da bu ölçümlerle görülecekti.

**Etiket kuralı:** HTTP ölçümlerinde **rota şablonu** (`/api/izlemeler/{izleme_id}`) kullanılır, ham yol değil. Ham yol her izleme kimliği için yeni bir zaman serisi doğurur — Prometheus'u şişiren en yaygın hata. Eşleşmeyen yol (404) hiç ölçülmez, yoksa rastgele URL deneyen bir tarayıcı tek başına ölçüm deposunu doldurur.

---

## K30 — Tarama kuyruğu: `sonraki_kontrol` sütunu

**Karar:** Sıradaki tarama zamanı satırda tutulur ve indekslenir; seçim `WHERE sonraki_kontrol IS NULL OR sonraki_kontrol <= now()`.

**Neden sütun:** `son_kontrol + kontrol_araligi_dk` her satırda farklı bir aralık demek ve bu hesabın SQLite ile PostgreSQL'de taşınabilir bir yazımı yok. Sonuç sütunda tutulunca seçim tek indeksli karşılaştırmaya iniyor. Aksi hâlde her tur (dakikada bir) **tüm ürün tablosu belleğe çekilip Python'da süzülüyordu** — 50 üründe fark edilmez, 50.000 üründe tarayıcıyı tek başına dize getirir. İş kuyruklarının `next_run_at`/`visible_at` deseni; K24'te yazılan "DB kuyruğun kendisidir" kararının eksik kalan yarısı.

**`son_kontrol`dan ayrı tutulur:** İkincisi "en son ne zaman okundu" olgusudur ve arayüzde gösterilir. Eskiden yeni bir abone geldiğinde `son_kontrol` sıfırlanıyordu — yani başkasının aylardır izlediği ürün, herkes için "hiç kontrol edilmemiş" görünüyordu.

---

## K31 — Bozuk kaynak bildirimi ÜRÜN seviyesinde

**Karar:** "Fiyat okunamıyor" uyarısı, ürünün **hiçbir** kaynağından fiyat gelmediğinde üretilir; kaynak başına değil.

**Yakalanan hata:** `KAYNAK_BOZUK` uyarı türü modelde tanımlı, arayüzde etiketi hazır, `karar.dogrula` "bozuk" deyip durumu işaretliyordu — ama **Alert satırını yazan kod hiç yoktu**. Kaynak sessizce bozulunca kullanıcı bayat fiyata bakmaya devam ediyordu. Aynı şekilde `hata_serisi` artırılıp sıfırlanıyor ama hiçbir kararda okunmuyordu.

**Neden ürün seviyesinde:** Bir kaynak bozulsa da ürünün başka çalışan kaynağı varsa kullanıcı doğru fiyatı görmeye devam eder; ona bildirim göndermek gürültüdür. Haber değeri, ekrandaki fiyatın o andan itibaren **bayat** olmasındadır. Tek turluk arıza da gürültüdür (site bakımda olabilir) — üst üste tekrarlayan arıza haberdir. `bozuk_uyarildi` bayrağı tekrar bildirimi engeller, kaynak düzelince düşer.

---

## K32 — Host aralığı: koruma, koruduğu yolla aynı renkte olmalı

**Karar:** `HostThrottle` API'si **senkrondur** ve tarama yolundan doğrudan çağrılır.

**Yakalanan hata:** Sıraya girme `async with throttle.slot(host)` biçiminde asenkron bir bağlam yöneticisiydi; oysa `Tarayici.kaynak_oku` senkron ve `asyncio.to_thread` içinden çalışıyor. O arayüzü çağırmak **yapısal olarak mümkün değildi** ve hiç çağrılmadı. Sonuç: modülün kendi başlığında "ölçekli scraping'de tek başarısızlık noktası budur" diye yazan korumanın birinci maddesi üretimde hiç devreye girmiyordu — tarayıcı bir turda aynı siteye 50 isteği arka arkaya atıyordu, yani korumanın engellemek için yazıldığı şeyin tam kendisi. Ceza (ikinci madde) çalışıyordu, aralık çalışmıyordu.

**Genel ders:** Bir korumanın eşzamanlılık modeli, koruduğu kod yolununkiyle uyuşmuyorsa o koruma **yoktur**. Testlerde `HostThrottle(min_gap=0)` enjekte ediliyor — bağımlılığın dışarıdan verilmesinin somut faydası.

---

## K33 — Kısmi güncelleme (PATCH) semantiği tek yerde

**Karar:** `servisler/ortak.alanlari_uygula` — beyaz liste + "açık `null` = temizle".

**İki hata birden:** (1) Alanlar `hasattr(nesne, ad)` ile kabul ediliyordu, yani modelin her sütunu yazılabilirdi; şema bilinmeyen anahtarı düşürdüğü için sömürülebilir değildi ama korumayı tesadüfe bırakmak toplu atama açığının klasik reçetesidir. (2) `None` "dokunulmadı" sayıldığı için bir kez konan hedef fiyat/bütçe API'den **bir daha silinemiyordu**.

**Neden ortak modül:** Aynı desen iki serviste kopyalanmıştı; biri düzeltilip diğeri geride kaldı. Rotalar `exclude_unset=True` ile çağırdığından bir anahtarın **varlığı** kullanıcının o alana bilerek dokunduğu anlamına gelir — kuralın tek bir yerde yaşaması gerekiyordu.

---

## K34 — Testler ÜRETİM veritabanında da koşar

**Karar:** Test motoru `KEEPMONEY_TEST_VERITABANI_URL` ile seçilebilir; CI aynı paketi hem SQLite hem gerçek PostgreSQL'e karşı koşturur.

**Neden:** "SQLite'ta geçiyor" ile "Postgres'te çalışıyor" aynı şey değildir ve aradaki farklar SESSİZDİR. İlk koşuşta çıkan gerçek hata bunu kanıtladı: uyarısı olan bir izlemeyi silmek Postgres'te yabancı anahtar ihlaliyle patlıyordu — yani "takipten çıkar" düğmesi, o üründen bir kez bile uyarı almış her kullanıcı için 500 dönerdi. SQLite yabancı anahtarları **varsayılan olarak zorlamadığı** için 346 testin hiçbiri görmemişti.

**İki katmanlı düzeltme:** (1) `alerts` yabancı anahtarlarına silme kuralları (`SET NULL` / `CASCADE`), (2) SQLite'ta `PRAGMA foreign_keys=ON`. İkincisi tek bir motora değil `Engine` SINIFINA bağlı: testler kendi motorlarını kuruyor ve yalnızca uygulama motoruna bağlansaydı testler yine gevşek kurallarla koşardı — düzeltme, düzeltmek istediği boşluğu kapatmazdı.

**Kodlama açıkça UTF-8:** SQL_ASCII bir veritabanı psycopg'ye metin yerine bytes döndürür ve sürücü katmanı AÇILIŞTA patlar; ayrıca Türkçe karakterler sessizce bozulur. `compose.yaml` ve CI artık `--encoding=UTF8` istiyor.

---

## K35 — İsteğe bağlı kod yolları da CI'da koşar

**Karar:** Playwright yolu, gerçek Chromium ile yerelde çalışan gerçek bir HTTP sunucusuna karşı test edilir (ayrı CI işi).

**Yakalanan durum:** `render: true` olan siteler (akakçe, trendyol…) tamamen bu yola bağlı ama paket isteğe bağlı olduğu için kod bir kez bile yürütülmemişti — SSRF route süzgeci dahil her şey teoriydi. "Testler yeşil" demek, çalıştırılmayan kod için hiçbir şey demek değildir.

**Testin kendisi de doğrulandı:** engelleme testi mutasyonla sınandı — süzgeç kapatılınca test kırılıyor, açılınca geçiyor. Sayfanın yüklenmesi tek başına hiçbir şey kanıtlamıyordu (istek engellense de engellenmese de sayfa yüklenir), o yüzden iptal edilen istekler doğrudan gözleniyor.

---

## K36 — Token'lar hash'lenmiş saklanır, parolalar bcrypt'le

**Karar:** Parola sıfırlama / e-posta doğrulama token'ları veritabanına SHA-256 hash'iyle yazılır.

**Neden hash:** Bu sütunlar paroladan farksız yetki taşır — geçerli sıfırlama token'ı olan kişi hesabı devralır. Ham saklanırsa bir veritabanı yedeği sızdığında ya da bir okuma açığında doğrudan hesap devralma olur.

**Neden bcrypt DEĞİL:** bcrypt'in yavaşlığı DÜŞÜK ENTROPİLİ girdiler (insan parolaları) içindir. Bu token 256 bit CSPRNG çıktısıdır — sözlük saldırısı diye bir şey yok. Hızlı hash hem yeterli hem doğrulamayı ucuz tutuyor. Kritik olan veritabanında ham token bulunmaması. (Parolalar elbette bcrypt'te kalıyor.)

**Hesap sayımı sızmaz:** sıfırlama isteği ucu, adres kayıtlı olsa da olmasa da aynı cevabı döner. Farklı cevap vermek saldırgana hangi adreslerin sistemde olduğunu söyler ve o liste doğrudan kimlik avı için kullanılır. Uç ayrıca hız sınırlı — sınırsız bırakılırsa birinin posta kutusuna bombardıman yapılabilir (taciz aracı).

---

## K37 — Hesap silme: kişisel veri gider, küresel hafıza kalır

**Karar:** Hesap silindiğinde izlemeler, setler ve uyarılar silinir; ürün ve fiyat geçmişi KALIR.

**Ayrımın gerekçesi:** Bir ekran kartının dünkü fiyatı kişisel veri değildir — kimseye ait değil, kimseyi tanımlamıyor. Üstelik o geçmiş diğer kullanıcıların hafızasıdır (K1: küresel ürün modeli). Silmek hem KVKK'nın istemediği bir şey hem de başkalarının verisini yok etmek olurdu. Silinen tek şey kişiye BAĞLANABİLEN veridir.

**Parola yeniden sorulur:** oturumu çalınmış birinin hesabı silmesini zorlaştırır ve yıkıcı işlemlerde niyeti teyit eder.

---

## K38 — robots.txt: uymanın maliyeti sıfır, uymamanın bedeli ürünün kendisi

**Karar:** Her kaynak okumadan önce `robots.txt` kontrol edilir; host başına 24 saat önbellekli.

**Neden:** Teknik bir zorunluluk değil — kimse zorlamaz. Ama yok saymak IP'nin kalıcı engellenmesine (ürünün tamamen çalışmaz hâle gelmesi) ve savunulabilir bir konumun kaybına mal olur. Uymak ise üretilen değerden hiçbir şey eksiltmiyor: fiyat sayfalarını `Disallow` eden site yok denecek kadar az; engellenen tipik yollar sepet, arama ve hesap sayfaları.

**Kararsızlıkta İZİN VERİLİR:** robots.txt bir YASAK BEYANIDIR; beyan yoksa yasak da yoktur. Sunucu hatası yüzünden taramayı durdurmak, geçici bir arızayı kalıcı veri kaybına çevirirdi.

**Ayrı bot adı** (`KeepMoneyBot`): site sahibi istediğinde yalnızca bizi engelleyebilmeli.

---

## K39 — Yedek doğrulanmazsa yedek değildir

**Karar:** Her yedek alındığı anda doğrulanır; geri yükleme betiği bütünlük kontrolünü ÜZERİNE YAZMADAN ÖNCE yapar.

**Neden bu ürün için kritik:** Asıl değer fiyat GEÇMİŞİDİR ve geçmiş yeniden üretilemez. Kod kaybolursa yeniden yazılır, sunucu kaybolursa yenisi kurulur; iki yıllık fiyat hafızası kaybolursa geri getirmenin yolu yoktur — ürünün tek gerçek varlığı odur.

**Doğrulanmamış yedek bir temennidir:** bozuk olduğu ancak felaket anında anlaşılır. Aynı sebeple geri yükleme betiği de düzenli TATBİKAT ister — denenmemiş prosedür, felaket anında ilk kez denenen prosedürdür.

**Betikler yazılıp bırakılmadı:** iki motorda da çalıştırıldı (yedek al → veriyi sil → geri yükle → verinin döndüğünü doğrula). Bu belgedeki diğer kararların aksine bu, bir tasarım tercihi değil bir kabul kriteridir.

---

## K40 — Arayüz API ile AYNI KAYNAKTAN sunulur

**Karar:** Derlenmiş arayüzü FastAPI'nin kendisi sunar (`api/statik.py`); ayrı bir statik sunucu ya da CDN yok.

**Yakalanan hata — bu belgedeki en ağır bulgulardan biri:** `Dockerfile` arayüzü derleyip imaja `/uygulama/statik` altına kopyalıyordu ama **hiçbir yerde mount edilmiyordu**. Yani `docker compose up` sonrası API ayaktaydı, `/api/*` çalışıyordu ve **web panosu tamamen erişilemezdi** — ürünün yarısı deploy edilmiş görünüp yok hükmündeydi. CSP'nin `default-src 'self'` olması ve Vite'ın geliştirme vekili de hep aynı kaynaktan sunumu VARSAYIYORDU; varsayım vardı, uygulaması yoktu.

**Aynı kaynak tercihi ayrı sunucudan daha basit:** httpOnly oturum çerezi çapraz kaynak sorunu olmadan taşınır (K22), CORS üretimde fiilen devre dışı kalır, CSP dar tutulabilir, dağıtım tek konteynerdir.

**SPA geri düşüşü `/api` önekini GÖLGELEMEZ:** `/izleme/12` adresini doğrudan yazan kullanıcıya `index.html` dönmeli (istemci tarafı yönlendirme), ama var olmayan bir API ucu HTML değil JSON 404 dönmeli — yoksa istemci "beklenmeyen yanıt" hatası verir. Yakalayıcı rota EN SONDA bağlanır; ondan sonra eklenen her rota ölü kalır ve bunu bir test koruyor.

---

## K41 — Yıkıcı işlem onay ister, çıkış sayfayı yeniler

**Karar:** Silme işlemleri `<dialog>` tabanlı onaydan geçer; çıkış ve hesap silme TAM SAYFA YENİLEME yapar.

**Onay neden:** "Seti sil" ve "Takipten çıkar" tek tıkla, onaysız çalışıyordu — yanlışlıkla tıklanan bir düğme aylarca biriken bir takibi geri alınamaz biçimde siliyordu. `<div role="dialog">` yerine yerel `<dialog>`: odak tuzağı, Esc ile kapanma ve arka planın etkisizleşmesi tarayıcıdan geliyor; elle ARIA kurmak aynı davranışın eksik bir taklidini üretirdi. Odak yıkıcı olmayan düğmede başlar.

**Tam yenileme neden — iki sebep:**
1. **Doğruluk.** `navigate('/giris')` ile React Router'ın "giriş yapılmışken `/giris` → `/`" kuralı YARIŞIYORDU: kullanıcı panele geri atılıyor, arka planda 401 yağıyor ve çıkış fiilen gerçekleşmiyordu. Aynı hata hesap silmede de vardı — silinmiş bir hesapla panoda kalınıyordu.
2. **Güvenlik.** Yeniden yükleme JS belleğindeki her şeyi (bileşen durumunda kalmış kişisel veri dahil) siler. Çıkışta bunu garanti etmek, önbelleği tek tek temizlemeye çalışmaktan sağlamdır.

**Oturum düşme işleyicisi de düzeltildi:** yalnızca `qc.clear()` çağırmak SONSUZ DÖNGÜ kuruyordu — önbellek temizlenince bağlı sorgular hemen yeniden çalışıyor, 401 alıyor, olayı yeniden tetikliyordu. Çözüm `ben`i açıkça `null` yapmak: uygulama giriş ekranına geçiyor, korumalı sorgular unmount oluyor, yeniden çekecek kimse kalmıyor.

---

## K42 — Hız sınırları ve statik dizin YAPILANDIRILABİLİR

**Karar:** Sınır değerleri ve arayüz dizini sabit yazılmaz, ayarlardan gelir.

**Neden:** Doğru sayı dağıtıma göre değişir — ofis NAT'ı arkasındaki tek IP ile halka açık bir kayıt sayfası aynı limiti kaldırmaz. Sabit yazılmış sınır, "yapılandırma" sayfasında görünmeyen ve değiştirmek için kod dağıtımı gerektiren bir karardır.

**SINIR KAPANMAZ:** uçtan uca testler limiti yalnızca kendi koşumları için genişletir; 429 davranışının kendisi ayrı testlerle doğrulanır. Ayarı "kapatılabilir" yapmak yerine "ayarlanabilir" yapmak, güvenliği yanlışlıkla devre dışı bırakmayı zorlaştırır.

---

## K43 — İstek kimliği ve merkezî hata yakalama

**Karar:** Her isteğe korelasyon kimliği bağlanır (`X-Request-ID`), işlenmemiş istisnalar tek yerden yakalanır.

**Yakalanan iki eksik:** (1) `gunluk.py` zaten `merge_contextvars` işlemcisini kuruyordu ama bağlama yazan kimse yoktu — altyapı vardı, kullanan yoktu; bir kullanıcı "hata aldım" dediğinde o isteğe ait log satırlarını toplamanın yolu yoktu. (2) Beklenmeyen hatalar Starlette'in varsayılan işleyicisine düşüyor, gövdesi düz metin oluyor ve iz kaydı yapılandırılmamış biçimde stderr'e gidiyordu.

**Kullanıcıya iz kaydı GÖSTERİLMEZ:** yığın izi iç yapıyı (dosya yolları, kütüphane sürümleri, hatta bağlantı dizesindeki sırlar) sızdırır. Kullanıcı yalnızca istek kimliğini görür ve desteğe onu söyler.

**Gelen `X-Request-ID` korunur:** ters vekil ya da çağıran servis zaten kimlik ürettiyse zincir kopmamalı.

---

## K44 — Bildirimler sayfalanır, sıralama KARARLI olmalı

**Karar:** `/api/uyarilar` `limit`/`offset` alır; üst sınır şemada zorlanır; sıralama `(created_at DESC, id DESC)`.

**Neden sayfalama:** Liste sabit 50'de kesiliyordu ve daha eski bildirimlere ulaşmanın hiçbir yolu yoktu — performans değil ERİŞİLEBİLİRLİK sorunuydu. Üst sınır ise performans: istemcinin `limit=100000` diyerek tabloyu belleğe çekmesi engellenmeli.

**Neden ikinci sıralama anahtarı:** Bir tarama turu aynı saniyede kolayca birden çok bildirim üretir. `created_at` tek başına kararlı sıralama vermez; sayfalar arasında kayıt tekrarlanır ya da tamamen atlanır. Bu, sayfalamanın en sinsi ve en sık atlanan hatasıdır.

---

## K45 — Kapatılamayan tek boşluk ÖLÇÜLEBİLİR hale getirilir

**Karar:** Gerçek ürün linklerine karşı çekme + çıkarım denemesi yapan bir tanı aracı yazıldı (`betikler/kaynak_dene.py`), ve bu aracın kendisi test edildi.

**Neden:** Test paketi kayıtlı HTML'e karşı koşuyor. Bu, "ayıklayıcı doğru yazılmış mı" sorusunu cevaplar; "trendyol.com bugün hâlâ bu HTML'i mi veriyor" sorusunu **cevaplamaz**. İkincisi ancak gerçek ağa çıkarak ölçülür ve bu ürünün en büyük sessiz arıza modu tam olarak orasıdır: seçici kırılır, fiyat okunmaz, kimse fark etmez, kullanıcı bayat veriye bakar.

Bu boşluğu "canlıda görürüz" diye bırakmak, kararı ölçüme değil umuda dayandırmaktır. Araç boşluğu kapatmıyor — ağa çıkmadan kapatılamaz — ama **ölçülebilir** kılıyor: canlıya alma kararının somut bir eşiği oluyor (okuma oranı %90+, hiçbir site KIRIK değil).

**Ayrı bir "test yolu" YAZILMADI.** Araç, tarama worker'ının kullandığı aynı `HttpCekici` ve aynı `ayikla.cikar` fonksiyonunu çağırır. Ayrı bir yol yazmak, tam da ölçmek istediğimiz şeyi ölçmemek olurdu — aracın yeşil, üretimin kırık olduğu bir dünya mümkün hale gelirdi.

**Araç robots.txt'ye uyar ve host aralığı uygular.** Elle test ederken bunları atlamak cazip; ama IP'yi tam da doğrulama yaparken yasaklatmak, aracı işe yaramaz hale getirir.

**Aracın kendisi test edildi** (`tests/test_kaynak_dene.py`, gerçek yerel HTTP sunucusuna karşı). İki sebep: (1) canlıya alma kararının dayanağı bu araç — yanlışsa yanlış bir güvenle canlıya çıkılır; (2) betikler test edilmediği için sessizce çürür, bir fonksiyon adı değişince ancak biri elle çalıştırdığında patlar.

---

## K46 — Gerçek linkler, sentetik testlerin göremediğini gösterdi

**Bağlam:** 422 test yeşilken, ilk gerçek link denemesi (4 link, 10 dakika) iki hata ortaya çıkardı. İkisi de sentetik girdiyle yazılmış testlerin yapısal olarak yakalayamayacağı türdendi.

**Bulgu 1 — kanonik URL bölünmesi (P1).** Amazon takip verisini sorgu dizesine değil YOLUN İÇİNE gömüyor:

```
/dp/B09CD32DNH/ref=pd_lpo_d_sccl_4/262-3702812-9941328?pd_rd_i=B0GZPNQ28H
/dp/B09CD32DNH
```

Bu ikisi aynı üründür ama farklı `Source` satırlarına düşüyordu. Sonuç: küresel fiyat geçmişi ikiye bölünür, "90 günün dibi" yanlış hesaplanır — yani ürünün TEMEL VAADİ olan küresel hafıza sessizce bozulur (K16'nın doğrudan ihlali). Ayrıca `pd_rd_i`, linkin GELDİĞİ ürünün ASIN'ini taşıyor; kanonik URL'ye alakasız bir ürün kimliği sızıyordu.

Mevcut testler bunu göremezdi: hepsi elle yazılmış temiz URL kullanıyordu. **Sentetik girdiyle yazılmış test, sentetik girdinin doğruluğunu ölçer.** Düzeltme `tests/test_url_kanonik.py` ile korunuyor — dosyadaki her URL tarayıcıdan kopyalanmış gerçek bir linktir.

**Bulgu 2 — engel tespiti dile bağlıydı.** Amazon'un captcha sayfasının görünür metninde `ENGEL_IZLERI`'ndeki hiçbir kelime yok; başlığı yalnızca "Amazon.com.tr". Sistem engellendiğini anlamıyor, "fiyat okunamadı" diyordu.

Bu kozmetik bir rapor hatası değil: engel sayılmadığı için ne throttle cezası ne `KAYNAK_BOZUK` uyarısı devreye giriyor — sistem duvara toslamaya devam ediyor. Üstelik yanlış teşhis yanlış çözüme götürür (seçici yazmaya çalışırsın, oysa geri çekilmelisin).

**Çözüm:** `ENGEL_YAPISAL` — ham HTML'de aranan, dile bağlı OLMAYAN imzalar (`/errors/validatecaptcha`, `captcha-delivery.com`, `/cdn-cgi/challenge-platform`). Form hedefleri ve sağlayıcı alan adları çeviriye tabi değildir; serbest kelimelerden çok daha güvenilirdir. Yanlış pozitif riski ayrıca test edildi: "Robot Süpürge" satan bir sayfa engel sayılmaz.

**Bulgu 3 — teşhis aracının kendisi üretimi yansıtmıyordu.** `kaynak_dene.py` ham linki deniyordu; oysa sistem linki önce kanonikleştirip ONU çekiyor. Yani üretimin hiç uğramayacağı bir adres ölçülüyordu — K45'te "olmaz" denen hatanın ta kendisi. Kanoniklestirme girdi işleme adımına taşındı ve tekilleştirme de kanonik hâl üzerinden yapılıyor.

**Genel ders:** Kayıtlı HTML'e karşı koşan test paketi, ayıklayıcının doğruluğunu ölçer; ürünün gerçek dünyada çalıştığını ölçmez. İkisi arasındaki fark, dört gerçek link ile on dakikada görünür oldu.

---

## K47 — robots.txt: okunamayan dosya yasak DEĞİLDİR

**Bulgu:** Hepsiburada ve n11 `robots.txt`'nin KENDİSİNE 403 dönüyor (WAF, bilinmeyen istemciyi eliyor). `urllib.robotparser.read()` 401/403 gördüğünde `disallow_all = True` yapıyor — 1996 taslağının davranışı. Sonuç: Türkiye'nin en büyük iki pazaryeri "robots.txt yasaklıyor" diye eleniyordu. Oysa o siteler hiçbir şey yasaklamamıştı.

Bu, modülün kendi dokümanıyla da çelişiyordu: "beyan yoksa yasak yoktur" yazıyor, kod tam tersini yapıyordu. Belgelenen niyet ile davranış arasındaki bu tür sessiz farklar, en pahalı hata türüdür — kimse koda bakıp yanlış olduğunu anlamaz, çünkü dokümana bakar.

**Karar 1 — indirmeyi kendimiz yapıyoruz, dürüst kimlikle.** `KeepMoneyBot/1.0 (+<site adresi>)`. Eskiden `Python-urllib/3.x` gidiyordu ve WAF'lar onu doğrudan eliyordu; yani kuralları hiç okuyamıyorduk. Tarayıcı taklidi ise burada ilkesel olarak yanlış olurdu: robots.txt okumanın bütün anlamı açık kimlikle davranmaktır. Site sahibi logunda bizi görüp ya kural yazabilmeli ya da iletişime geçebilmeli.

**Karar 2 — durum kodu politikası RFC 9309'a göre.**

| Kod | Anlam | Davranış |
|---|---|---|
| 200 | Kural beyan edilmiş | **Aynen uygulanır** |
| 4xx | Kısıtlama beyan edilmemiş (§2.3.1.3) | İzin, normal önbellek |
| 429 / 5xx | Geçici erişilemezlik | İzin, **kısa** önbellek (15 dk) |

Kısa önbellek ayrı bir karardır: beş dakikalık bir sunucu arızası, 24 saatlik önbellekle bir günlük veri kaybına dönüşürdü.

**Bu "robots.txt'yi umursama" DEĞİLDİR** ve sınırı teste bağlandı: 200 ile gelen `Disallow` aynen uygulanıyor. Sitenin gerçek iradesi ayrıca çekim anında da görülür — 403/429 dönen kaynak `engel_mi` ile yakalanır, throttle cezası yer, ısrar edilmez. Beyan edilmemiş bir yasağı varsaymak ise ürünün yarısını sebepsiz kapatmaktı.

**Testler HTTP seviyesinden sahteleniyor artık.** Eskiden `_oku` yamalanıyordu; "indirme başarısız olursa ne olur" sorusunun cevabı bu yüzden hiç sınanmamıştı. Sahtelemeyi ne kadar yukarıda yaparsan, altında kalan davranışı o kadar sınamamış olursun. `conftest.py`deki autouse susturma da bu dosya için devre dışı — yoksa politika yine sınanmamış kalırdı.

---

## K48 — Öncül projede kanıtlanmış bilgi port sırasında kaybolmuştu

**Bağlam:** `tracker` Amazon'u üretimde aylarca sorunsuz okudu. KeepMoney ilk gerçek denemede okuyamadı. Fark kodda değil, üç ayrıntıdaydı — ve üçü de "yeniden yazarken daha temiz yapalım" kararlarının bedeliydi.

**1. Amazon gerçek tarayıcı ister.** `tracker` HER isteği Playwright ile yapıyordu; KeepMoney'nin kuralında `render: false` yazıyordu. Ölçüm: `requests` ile ilk birkaç istek geçiyor, sonra Amazon captcha'ya düşürüyor (13 linklik denemede 6 sayfa 4 KB'lık captcha kabuğu; aynı link bir önceki koşuda 1,5 MB tam sayfa gelmişti). Captcha'ya düşmeyen sayfalarda bile buybox fiyatı JS ile geliyor.

**2. İki seçici eksikti.** `#apex_price span.a-price` ve `#apex_price .aok-offscreen` — renk/varyant seçicili "twister" şablonu için, gerçek bir vakadan öğrenilmiş. Bu tür bilgi tahminle bulunamaz; yalnızca üretimde kırılıp düzeltilerek elde edilir. Port ederken "gereksiz görünen" satırları atmak, o bedeli yeniden ödemek demektir.

**3. Toplayıcı kurgusu `tracker`'da ürünün merkezindeydi.** `products.yaml`: Akakçe linkini `urls` listesinin BAŞINA koy — tüm satıcıların en ucuzu tek sayfadadır, mağaza linki yedek kaynak olur. KeepMoney'nin şeması bunu destekliyor ama kullanım kalıbı hiçbir yerde anlatılmıyordu.

**Ayrıca ortaya çıkan sessiz üretim açığı:** `akakce`, `cimri`, `trendyol` (ve artık `amazon`) kuralları `render: true` istiyor, Docker imajında ise Playwright KURULU DEĞİLDİ. Zincir sessizce `requests`e düşüyor, o kaynaklardan hiç fiyat gelmiyor ve hiçbir log "eksik bağımlılık" demiyordu. En ağır sonucu: "10 mağaza yerine 1 toplayıcı sayfası oku" stratejisinin tamamı üretimde hiç çalışmayacaktı.

İki katmanlı düzeltme — imaj chromium kuruyor (~400 MB, pazarlık konusu değil) VE tarayıcı süreci açılışta eksikliği etkilenen siteleri sayarak uyarıyor. İkincisi olmadan aynı hata başka bir dağıtımda sessizce tekrarlanırdı.

**Ders:** Öncül projeden taşınan her "garip" ayar bir arıza kaydıdır. Gerekçesini anlamadan sadeleştirmek, o arızayı geri getirmektir.

---

## K49 — "Başarılı yanıt" ile "işe yarar yanıt" aynı şey değildir

**Bulgu:** İki Shopify mağazası tanı aracında 0,7 saniyede "bot koruması" sonucu verdi. O süre tek bir `requests` çağrısıdır — yani cloudscraper ve Playwright hiç denenmemişti.

Sebep `Cekim.basarili`nin tanımıydı: "gövde var ve kod 403/429 değil". Bot koruma sayfaları HTTP 200 ve dolu bir gövdeyle geliyor, dolayısıyla `basarili` onları GEÇERLİ sayıyor ve zincir ilk basamakta duruyordu. Yani `requests → cloudscraper → Playwright` merdiveninin varlık sebebi tam da bu sayfaları aşmaktı ve merdiven hiç kullanılmıyordu.

**Karar:** Zincir artık `_kullanilabilir()` ile ilerliyor — başarılı OLMAK yetmez, engel sayfası OLMAMAK da gerekir. Maliyeti kontrol altında tutan iki sınır teste bağlandı: temiz sayfada yükselme yapılmaz (Playwright ~8 sn/~250 MB), ölü sayfada (404) da yapılmaz — 404 gövdesi bot duvarı değildir.

Hiçbir katman geçemezse gövdesi OLAN yanıt döndürülür. Boş bir `Cekim` döndürmek "engellendik" ile "ağ koptu" farkını silerdi; ilki geri çekilme, ikincisi yeniden deneme gerektiriyor.

**Maliyet:** engel tespiti sayfayı ayrıştırıyor. `engel_mi` önce ucuz yapısal imzalara bakıyor, ayrıştırma yalnızca onlar tutmazsa oluyor — temiz sayfada ~100 ms. Bot duvarını ürün sayfası sanıp fiyat geçmişine yazmanın bedeliyle kıyaslanamaz.

---

## K50 — Ürün adı da sessizce yanlış okunabilir

**Bulgu:** Gerçek bir Amazon sayfasında ürün adı "Ürün özeti, temel ürün bilgilerini sunar…" diye okundu. Sayfanın ilk `<h1>`i ekran okuyucular için konmuş görünmez bir başlıktı ve doğru `<title>`ı gölgeliyordu.

Fiyat doğrulamasına harcanan onca emeğin yanında adın gözden kaçması tesadüf değil: fiyat sayısaldır, saçmalığı belli olur; ad ise metindir ve "biraz garip" görünmekle "tamamen yanlış" olmak arasındaki fark gözle ayırt edilmez. Ama sonucu ağır — kullanıcı listesinde tanımadığı bir ad görür ve neyi izlediğini anlamaz.

**Üç katmanlı düzeltme:** (1) görünmez başlıklar atlanır (`a11y`, `sr-only`, `offscreen`, `visually-hidden`), (2) kural dosyaları `baslik_secici` tanımlayabilir — Amazon için `#productTitle`, çünkü doğru ad ne og:title'da ne de bir `h1`de, (3) `" : "` ayracı site adı kırpmasına eklendi (Amazon'un başlık biçimi).

Yanlış pozitif ayrıca teste bağlandı: normal sayfalarda `h1` hâlâ doğru kaynak.

**Genel ilke:** bir alanın yanlış değeri gözle fark edilemiyorsa, doğruluğu koda gömülmeli — "bakınca anlarız" bir doğrulama stratejisi değildir.

---

## K51 — "Stokta yok" bir arıza değil, üçüncü bir durumdur

**Bulgu:** Gerçek denemede 13 linkin 2'si stoktan düşmüştü. Sistem ikisini de "fiyat okunamadı" diye işliyordu; tanı aracı ise "seçici güncellenmeli" diyerek asla tutmayacak bir seçici yazmaya gönderiyordu. (Bu tuzağa neredeyse düşüldü: Amazon sayfasındaki tek fiyatlar sponsorlu kutulardaydı ve oradan seçici yazmak, başka bir ürünün fiyatını bu ürüne yazmak olurdu.)

Fiyatın okunamaması iki apayrı olguyu örtüyordu: **ayıklayıcı bozulmuş olabilir** ya da **ürünün o an fiyatı yoktur**. Birincisi düzeltilecek bir arıza, ikincisi kullanıcıya söylenecek bir bilgi ("ürün tükendi"). Aynı kovaya konunca ikisi de doğru ele alınamıyordu.

**Yanlış alarm YOKTU** — `hata_serisi` bu yolda artmadığı için `KAYNAK_BOZUK` bildirimi tetiklenmiyordu. Gerçek zarar daha sessiz: kaynak süresiz "BEKLEMEDE"de kalıyor, kullanıcı sebebini hiç öğrenmiyordu.

**MASKELEME RİSKİ TASARIMIN MERKEZİNDE.** Bu özellik yanlış kurulursa kırık bir ayıklayıcıyı "ürün tükenmiş" diye gizler — düzeltilmesi gereken arızayı görünmez yapmak, hiç eklememekten kötüdür. Üç kural bunu engelliyor:

1. **Bulunan fiyat her zaman kazanır.** Stok işareti yalnızca fiyat bulunamadığında sorulur; yanlış bir tespit satılan ürünün fiyatını kaydetmemize engel olamaz.
2. **Yapılandırılmış beyan güçlü sinyaldir** (`schema.org/OutOfStock`, `itemprop=availability`) — sitenin kendi ifadesidir, tahmin değil.
3. **Serbest metin YALNIZCA `metin_alani` kapsamında aranır**, kapsam tanımlı değilse hiç aranmaz. 1,5 MB'lık bir sayfada "stokta yok" ifadesi sponsorlu kutuda ya da yorumlarda geçebilir; tüm belgede aramak tam da maskeleme demekti. Bu, regex fiyat okumasında zaten kullanılan korumanın aynısı.

**Worker'da başarılı okuma sayılır:** `hata_serisi` sıfırlanır ve host ödüllendirilir — site bizi engellemedi, ürün tükendi. Haftalarca stokta olmayan bir ürün yüzünden "fiyatını okuyamıyorum" uyarısı gitmemeli.

---

## K52 — Pazar derinliği: geçmişi olmayan ürünün tek savunması

**Boşluk:** Koruma katmanının bütün ölçütleri (`asiri_supheli`, ani düşüş/yükseliş, regex doğrulaması) SON İYİ FİYATA bakıyordu. Yeni eklenen bir üründe öyle bir fiyat yok — yani ilk okumada gelen absürt bir değeri hiçbir kural yakalayamıyordu. Üstelik o değer geçmişin BAŞLANGICI oluyor ve sonraki tüm "90 günün dibi" hesaplarını kirletiyordu.

Bu, ürünün en çok güvendiği anda en savunmasız olduğu yerdi: kullanıcı linki yapıştırır, ilk fiyatı görür, ona göre karar verir.

**Çözüm:** Toplayıcı sayfası (akakçe) aynı ürünü satan onlarca mağazayı tek sayfada listeliyor. "En ucuz 4.000 TL ama ikinci en ucuz 52.000 TL" tablosu, geçmiş olmadan da o 4.000'in gerçek olmadığını söyler — referans, pazarın kendisi.

| Ölçüt | Eşik | Sonuç |
|---|---|---|
| `fiyat_supheli` | 2. fiyat > en ucuzun **1,5 katı** | İkinci okumayla doğrula |
| `asiri_supheli` | 2. fiyat > en ucuzun **3 katı** | Bozuk — 2-okuma yolu GEÇERSİZ |

Üç katı eşiğinin `asiri_supheli`de olması kritik: bozuk bir liste kaydı ikinci okumada da aynı değeri döndürür, yani tutarlılık kontrolü onu doğrulayamaz (bkz. K-serisi "bozuk kaynak kendisiyle tutarlıdır" vakası).

**TEK SATICI TEK BAŞINA ŞÜPHE SEBEBİ DEĞİL.** Birçok ürünü gerçekten tek mağaza satıyor; öyle saymak her niş ürünü engellerdi. Sinyal, kıyaslanacak ikinci bir fiyatın VARLIĞINDA ve aradaki farkın büyüklüğünde.

**Kullanıcıya da gösteriliyor** — web ve Telegram'da aynı satır: "🏪 14 satıcı · 2.si 41.500". Koruma katmanının kullandığı veriyi kullanıcıdan saklamak, kararı denetlenemez kılardı.

---

## K53 — Toplayıcı eşleştirmesi ÖNERİDİR, otomatik bağlama değildir

**İhtiyaç:** Kullanıcı tek mağaza linki yapıştırıyor ama asıl sorusu "bu ürün en ucuz nerede". Ayrıca ölçümde görüldü ki Hepsiburada ve n11 gerçek tarayıcıyla bile 403 dönüyor — o mağazaların fiyatına ulaşmanın tek sağlam yolu toplayıcı.

**Karar: sistem arar, KULLANICI seçer.** Otomatik eşleştirme cazip ama "RTX 5070 Ti Prime" ile "RTX 5070 Ti Prime OC" ayrı ürünlerdir ve fiyatları %15 farklıdır. Yanlış eşleştirme, yanlış ürünün fiyatını doğru ürünün geçmişine yazar: grafik çizilir, "dip bölgesi" denir, kullanıcı yanlış ürüne bakarak alır. Hata SESSİZDİR ve geçmişe işlediği için geri alınamaz.

Öneri sunmak serbest; sessizce yanlış veri yazmak değil. Öncül proje (tracker) de tam olarak bunu yapıyordu: arar, ilk 3 adayı buton olarak sunar, kullanıcı doğrusunu seçer.

**Ayrıştırma sayfa yapısına değil URL kalıbına dayanıyor.** Akakçe ürün sayfaları daima `...-fiyati,<id>.html`; CSS sınıfları değişse de bu kalıp değişmiyor. Öncül projede aylarca çalışan yaklaşım buydu.

**`render` zorlanmıyor.** Arama sonuç sayfasındaki bağlantılar sunucu HTML'inde geliyor; toplayıcı bot duvarı çıkarırsa zincir zaten kendiliğinden tarayıcıya yükseliyor (K49). Pahalı yol yalnızca gerektiğinde ödeniyor.

**Eşzamanlılık sınırlı (semafor=2).** Tarayıcı motoru ~250 MB yiyor ve arama kullanıcı isteğiyle tetikleniyor; on kişi aynı anda ararsa API süreci belleği tüketip ölür ve TARAMA DA durur. Sıra beklemek, çökmekten iyidir.

**Kaynak ekleme geçici ürün YARATMIYOR.** İlk uygulama `kaynak_bul_veya_olustur` çağırıyordu; o fonksiyon adres yeniyse yanına bir `Product` da yaratıyor, sonra onu silmek gerekiyordu — ve `Product→Source` cascade'i yüzünden yeni kaynak da siliniyordu. Testte yakalandı. Kaynağı doğrudan mevcut ürüne bağlamak hem daha basit hem doğru.

---

## K54 — Kapasite ölçüldü: darboğaz API değil, tarama

**Neden ölçüldü:** "kaç kullanıcı kaldırır" sorusu canlıya hazırlık raporunda "ölçülmedi" diye duruyordu. Ölçülmemiş kapasite, olmayan kapasitedir.

**Kurgu:** 200 ürün, ürün başına 180 günlük geçmiş (36.000 okuma), tek uvicorn süreci, SQLite, ağ gecikmesi yok (`betikler/yuk_testi.py`).

| Uç | Tek istek (p50) | 16 eşzamanlı |
|---|---|---|
| `GET /api/izlemeler` (panel) | 4,6 ms | 115 rps · p95 204 ms |
| `GET /api/izlemeler/{id}` (grafik + analiz) | 7,5 ms | 55 rps · p95 414 ms |

**Bulgu:** uçların KENDİ maliyeti düşük (5-8 ms). Eşzamanlılıkta görülen 279 ms'lik gecikme işin süresi değil, KUYRUKTA BEKLEME — tek süreç ve tek SQLite yazarı. Yani darboğaz kod değil, süreç sayısı.

**Bunun anlamı:** panel günde birkaç kez açılan bir sayfa. 55 rps sürekli yük, günde milyonlarca isteğe karşılık gelir. Bu ürünün ölçek sınırı API tarafında DEĞİL — sınır tarama tarafında: her ürün günde birkaç kez çekiliyor, `render: true` siteler istek başına ~8 sn ve ~250 MB tüketiyor. Kapasite planlaması buraya yapılmalı, web katmanına değil.

**Süreç sayısını artırmak ŞU AN GÜVENLİ DEĞİL** ve sebebi belgelenmeli, çünkü `--workers 4` yazmak cazip ve iki şeyi sessizce bozar:

1. **Hız sınırı süreç belleğinde** (K24): dört süreç = dört ayrı sayaç = efektif limit dört katı. Giriş denemesi sınırı kâğıt üstünde kalır.
2. **Prometheus kayıt defteri süreç başına**: `/metrics` hangi sürece düştüyse onun sayaçlarını döndürür; değerler istekten isteğe zıplar ve ölçüm yanıltıcı hale gelir.

Yani yatay ölçekleme bir yapılandırma değişikliği değil, önce bu iki durumu süreç dışına taşımayı gerektiren bir iş. O gün gelene kadar tek süreç yeterli — ve bunu artık tahminle değil ölçümle biliyoruz.

**Ölçümün sınırı:** tek makinede, TLS ve ağ gecikmesi olmadan. Bu sayılar sunucu tarafının üst sınırı, uçtan uca kullanıcı deneyimi değil.

---

## K55 — İkincil bir kolaylık, kritik yolu kilitleyemez

**Yakalanan hata (kendi kodumda, gözden geçirmede):** toplayıcı aramasının eşzamanlılık sınırı semaforda BEKLEYEREK uygulanıyordu.

FastAPI senkron uçları sınırlı bir iş parçacığı havuzunda çalıştırıyor (varsayılan 40). Semaforda beklemek o parçacığı TUTAR. Kırk kullanıcı aynı anda "Başka mağazalarda ara" düğmesine bassa otuz sekizi havuzu işgal eder ve **tüm API durur** — yalnızca arama değil; panel de, giriş de, sağlık kontrolü de. Yük dengeleyici sağlıksız görür, trafiği keser.

Yani en ikincil özelliğin doluluğu, ürünün tamamını düşürebilirdi.

**Karar: kuyruğa girme, hızlı reddet.** Slot 0,5 sn içinde alınamazsa `503 + Retry-After: 5`. Kısa tolerans bilinçli — bir arama ~1 sn sürüyor ve hemen ardından gelen istek birkaç yüz milisaniye bekleyip geçebiliyor; asıl engellenen şey KUYRUK.

**Genel ilke:** paylaşılan bir kaynağı bekleyen her kod, o beklemenin neyi tuttuğunu bilmek zorundadır. İş parçacığı havuzunda bekleme, kuyruk değil kilittir.

Testler üç şeyi ayrı ayrı koruyor: slot doluyken beklenmediği (süre ölçülerek), reddin KALICI olmadığı, ve hata durumunda slotun SIZDIRILMADIĞI — sızan bir slot aramayı kalıcı olarak kilitlerdi.

---

## K56 — "Ulaşılamadı" ile "sonuç yok" farklı cevaplardır

**Yakalanan hata:** ürün gerçekten kurulup (uvicorn + SQLite, gerçek HTTP istekleri) uçtan uca denenirken çıktı. 595 test yeşildi ve ikisi de görünmüyordu, çünkü testlerde `toplayici.ara` taklit ediliyordu — yani ölçülen şey "fonksiyon doğru mu", "akış doğru mu" değildi.

Toplayıcı araması **her hatada boş liste** döndürüyordu. Ağ hatası, bot duvarı, gerçekten sonuç olmaması: üçü de `200 + []`. Arayüz üçüne birden **"bu ürün için eşleşme bulunamadı"** diyordu.

Sonuç: bir ağ hatası, kullanıcıya **ürünün hiçbir yerde satılmadığı** gibi görünüyordu. Kullanıcı yanlış sonuca varır ve elle link eklemeyi denemez — yani sistem hatayı gizleyerek kullanıcının düzeltme şansını da elinden alıyordu.

**İkinci sebep aynı sınıftan:** ürün adı ilk taramada okunuyor; o ana kadar `Product.ad` link kimliğidir (`B0BSLHZKB6`). Link eklenir eklenmez arama yapılırsa akakçe'de `B0BSLHZKB6` aranıyor ve sonuç **her zaman** boş. Ekranda yine "eşleşme bulunamadı" — kullanıcı özelliğin bozuk olduğunu sanır.

**Karar: boş liste TEK bir anlama gelir — "sayfa okundu, eşleşme yok".** Diğer durumların kendi cevabı var:

| Durum | Cevap | Kullanıcı ne görür |
|---|---|---|
| Sayfa okundu, eşleşme yok | `200 []` | "eşleşme bulunamadı" |
| Ürün adı henüz okunmadı | `409` + sebep | "önce ilk tarama gerekiyor" |
| Toplayıcıya ulaşılamıyor | `503` + `Retry-After` | "arama yapılamadı, linki elle ekleyebilirsin" |
| Eşzamanlılık sınırı dolu (K55) | `503` + `Retry-After` | aynı |

409 durumunda toplayıcıya istek **hiç gitmiyor**: sonucu baştan belli olan bir arama, dış siteye yük bindirmemeli.

**Genel ilke:** bir fonksiyonun "boş" dönüşü kaç farklı sebebi temsil ediyorsa, çağıran katman o kadar körleşir. Hata yutmak kodu sağlamlaştırmaz; yalnızca arızayı normal davranış gibi gösterir. `except: return []` yazmadan önce sorulacak soru şudur: **bu boşluğu gören kişi doğru sonuca varabilir mi?**

---

## K57 — Sezgisel kontroller yanlış pozitif ÜRETMEMELİ; eşikleri ölçerek seç

**Yakalanan hata (CI kırmızıydı):** belgelerimizin önerdiği komutla üretilmiş geçerli bir JWT anahtarı

```
zjeshocro0oBOrnEK0doOP8EeHVEi7mVjUwFv8ZVtjoFB6NVVFxvS1C5VwSN0lPz
```

"şablon/örnek değer içeriyor (`ornek`)" diye reddedildi: harfler küçültülünce `...0b(ornek)0doo...` beliriyor. Kullanıcı doğru şeyi yapıyor, uygulama açılmıyor ve hata mesajı onu yanlış yöne gönderiyor.

**Ölçüm:** 2.000.000 `token_urlsafe(48)` çıktısında eski kural **11 kez** yanlış pozitif verdi — ~1/182.000. Testin 20.000 örneği bunu ancak ~%10 ihtimalle yakalıyordu: hem sızdıran hem rastgele kırmızıya dönen bir test.

**İki çözüm denendi ve ikisi de yanlıştı:**

1. **Kalıbı uzatmak** — `ornek` ve `gizli` gerçek şablon kelimeleridir, listeden çıkarılamaz.
2. **Entropi eşiği** ("anahtar yeterince çeşitliyse taramayı atla") — **korumayı zayıflattı**: elle yazılmış `my-super-secret-key-1234567890-abcdefghijk` de çeşitlilik eşiğini aşıyor. Bu deneme bir testle kalıcılaştırıldı.

**Doğru çözüm arama biçimindeydi.** Ayırt edici işaret şu: şablon değerinde kelime **bütün bir harf dizisidir** ve **tutarlı yazılır** (`ornek-anahtar`, `MY-SECRET-KEY`). CSPRNG çıktısında ise kelime rastgele harflerin **içine gömülüdür** ve karışık yazılır (`BOrnEK`). Kısa kalıplar (<7) artık yalnızca bütün bir harf dizisiyle ve üç yazımdan biriyle (`ornek`/`ORNEK`/`Ornek`) eşleşiyor; uzun kalıplar aritmetik olarak zaten güvenli, onlarda alt dizi araması korundu.

**`xxxxxx` listeden çıkarıldı** — o bir kelime değil, **dolgu**, ve kelime kuralıyla kaçıyordu (`abc-xxxxxxxxxxxx-def` dizisi 12 karakter, 6'ya eşit değil). Yerine yapısal kural: aynı karakterin 6+ tekrarı. Eşik ölçüldü (500.000 örnekte 5 tekrar 2 kez görüldü, 6 tekrar 0). Koruma **genişledi**: listede hiç olmayan `aaaaaaaa` dolgusu da yakalanıyor.

Yeni kuralla 2.000.000 örnekte **0** yanlış pozitif; test örneklemi de ölçüme göre 200.000'e çıkarıldı.

**Genel ilke:** bir güvenlik sezgiseli kullanıcıyı yanlışlıkla engellediğinde bedel iki katıdır — kullanıcı doğru davranıp cezalandırılır ve mesaj onu yanlış yöne gönderir. Bu yüzden eşikler tahminle değil **ölçülerek** seçilir, ve yanlış pozitifi azaltan her değişiklik "gerçek tehdidi hâlâ yakalıyor muyum" karşı testiyle birlikte gelir.

---

## K58 — Kurulum bir belge değil, çalıştırılabilir bir betiktir

**Yakalanan hata:** kurulum `CALISTIRMA.md`de adım adım yazılıydı ve gerçek
kullanımda takıldı. Kullanıcı iki ayrı PowerShell penceresi açmak, ikisinde de
doğru klasöre `cd` yapmak, sanal ortamı etkinleştirmek ve iki ayrı komut
çalıştırmak zorundaydı. Olan şu: yeni pencere `C:\WINDOWS\system32`de açıldı,
`.\.venv\Scripts\Activate.ps1` bulunamadı, komutlar sistem Python'ında koştu ve
worker **tarayıcı motoru olmadan** açıldı. Ürünler tarandı, hiçbirinden fiyat
gelmedi — hata veren bir şey yoktu.

Belge doğruydu. Sorun belgenin yanlış olması değil, **her adımın sessizce
atlanabilmesiydi**.

**Karar: `kur.bat` / `basla.bat` / `dur.bat` + `betikler/kurulum.py`.** Altı
tasarım kuralı, hepsi bir arızadan geliyor:

**1. Mantık `.bat`ta değil Python'da.** `.bat` test edilemez; CI Linux'ta
koşuyor ve cmd.exe yok. `.bat` dosyalarında yalnızca "doğru klasöre geç" ve
"çalışır bir Python bul" var; gerisi `kurulum.py` ve `tests/test_kurulum.py`.
`.bat`ların değişmezleri (ilk satır `cd /d "%~dp0"`, `Activate` geçmemesi,
ASCII olması) ayrıca test ediliyor.

**2. `kurulum.py` modül düzeyinde yalnızca stdlib import eder.** `kur` komutu
`pip install`den ÖNCE, sistem Python'uyla çalışıyor. Oraya bir üçüncü parti
import'u eklemek, kurulum betiğini "kurulum yapılmadan çalışmaz" hale getirir.

**3. Sanal ortam etkinleştirilmez.** `Activate.ps1` PowerShell çalıştırma
politikasına takılıyor ve bu tuzağa iki kez düşüldü. Etkinleştirmenin tek
yaptığı PATH'i değiştirmek; `.venv\Scripts\python.exe` tam yoluyla çağrılınca
sonuç aynı, tuzak sıfır.

**4. Eksik ortamla BAŞLATILMAZ.** `basla`, `dogrula`yı geçmeden süreçleri
açmıyor — ve kontrol listesinde **chromium'un dosya olarak var olması** da
yer alıyor, paketin kurulu olması yetmiyor. Sebep K-öncesi bütün deneyimin
özeti: eksik ortamla açılan worker sessizce hiçbir fiyat okumaz ve *çalışıyor
görünen boş bir sistem, açık bir hatadan beterdir*.

**5. Süreçler PID ile izlenir, pencere başlığıyla değil.** İlk tasarım
`taskkill /FI "WINDOWTITLE eq KeepMoney API"` idi. **Ölçüldü ve yanlış çıktı:**
Windows 11'de konsolun sahibi `WindowsTerminal.exe`; o başlık python.exe'ye
değil terminal uygulamasına ait. Komut, KeepMoney'i değil kullanıcının açık
bütün sekmeleriyle terminalini kapatırdı. `basla`, PID'leri
`data/calisan.json`a yazıyor; `dur` öldürmeden önce PID'in **hâlâ bizim
python'umuz olduğunu** doğruluyor ve makine yeniden başlatılmışsa kayda
bayat diyor (PID'ler yeniden kullanılır — yanlış süreci öldürmek, hiçbir şey
öldürmemekten çok daha kötüdür).

**6. Yıkıcı adımlarda geri alınamazlık gözetilir.** `.env`deki mevcut JWT
anahtarının üzerine asla yazılmaz (yazılsaydı bütün oturumlar bir anda
düşerdi) ve `statik/` yalnızca içinde `index.html` varsa temizlenir — dizin
tanınmıyorsa silmek yerine hata verilir.

**Bir de ekran temizliği:** chromium'un yeri Playwright'a **ayrı süreçte**
soruluyor. `sync_playwright()` bu sürümde kapanırken kendi asyncio görevini
yarıda bırakıp yığın izi basıyor — ve bunu **başarılı** çağrıda da yapıyor.
"Her şey yerinde" diyen bir ekranın altındaki yığın izi, aracın kendisine olan
güveni bitirir. Yolu kendimiz hesaplamıyoruz: o mantığın tek doğru sahibi
Playwright, kopyalanmış bir yol hesabı er ya da geç yanlış "chromium yok"
hükmü verir.

**Genel ilke:** bir kurulum adımı atlandığında ürün *çalışmıyor* değil *boş
çalışıyorsa*, o adımın belgeye yazılması yetmez — çalıştırılabilir hale
getirilmeli ve **doğrulanmalı**.

---

## K59 — Testler geliştiricinin `.env` dosyasını OKUMAZ

**Yakalanan hata:** K58 doğrulanırken tam paket koşuldu ve yerelde iki test
kırmızıydı, CI'da yeşil:

- `test_uretimde_anahtarsiz_acilmaz` — test `monkeypatch.delenv` ile JWT
  anahtarını siliyor ve uygulamanın açılmamasını bekliyor. Ama `Ayarlar`
  `.env` de okuyor; geliştiricinin `.env`i anahtarı geri veriyor ve beklenen
  hata **hiç oluşmuyor**.
- `test_sistem_chromiumu_kullaniliyor` — `.env`deki boş satır
  (`KEEPMONEY_PLAYWRIGHT_CALISTIRILABILIR=`) ayarı `None` yerine `""` yapıyor.

CI'da `.env` yok, o yüzden orada görünmüyordu. **Aynı test paketi iki makinede
iki farklı cevap veriyordu.**

**Asıl tehlike ters yönde:** `.env` bir testi yanlışlıkla kırmızı yapabildiği
gibi, **kırık olması gereken bir testi yeşil de gösterebilir**. O durumda
kimse fark etmez.

**Karar: `tests/conftest.py`, `Ayarlar.model_config["env_file"]`i kapatıyor.**
Testlerde ayarların kaynağı yalnızca ortam değişkenleri ve `monkeypatch`.
"Her değişiklikten sonra `pytest -q`" ritüeli ancak sonuç makineye bağlı
değilse anlamlıdır.

**Genel ilke:** test ortamı, geliştiricinin makinesinden **miras almamalıdır**.
Ortamdan sızan her değer, testin ne ölçtüğünü belirsizleştirir.

---

## K60 — Test sonucu DUVAR SAATİNE bağlı olamaz

**Yakalanan hata:** K58 doğrulanırken paket gece yarısından sonra koşuldu ve
`test_worker.py`de altı test birden düştü; hepsi "uyarı üretilmedi" diyordu.
Sebep bir hata değil, **çalışan bir özellikti**: sessiz saatler
(00:00-08:00 TR) normal alarmı erteliyor (`worker.py::_watch_uyarilari`).

Yani paket her gece sekiz saat boyunca kırmızıydı — ve kimse fark etmemişti,
çünkü testler hep gündüz koşulmuştu. CI için de geçerli: 21:00-05:00 UTC
arasında tetiklenen bir push rastgele kırılırdı ve "flaky test" diye
geçiştirilirdi.

**İkinci ve daha sinsi bulgu:** sessiz saat kuralının **kendi testi yoktu**.
Uyarı testleri gündüz koştuğu için o satır hep `False` dönüyordu; yani kural
sınanmıyor, yalnızca *atlanıyordu*. Kuralı bozan bir değişiklik hiçbir testi
düşürmezdi.

**Karar:** uyarı testleri saati **sabitler** (`_gunduz` fikstürü, sabit bir
öğle vakti) — kuralı KAPATMADAN: gerçek `sessiz_saat_mi` çağrılmaya devam
ediyor, yalnızca "şimdi" sabit. Kuralın kendisi iki testle ayrıca sınanıyor:
gece normal alarmın ertelendiği (ve `son_bildirim_ts`in güncellenmediği —
sabah kendiliğinden tetiklensin diye) ve ACİL eşiğinin sessiz saati deldiği.

**Not (yapılmadı, bilinçli):** `_watch_uyarilari` saati iki kez okuyor —
`simdi = utc_simdi()` ve ayrıca `sessiz_saat_mi()` içinde `tr_simdi()`. İkinci
okuma enjekte edilebilir değil. `sessiz_saat_mi(..., simdi)` çağrısı hem
tutarlı hem test edilebilir olurdu; üretim davranışını bu iş kapsamında
değiştirmemek için test tarafında çözüldü.

**Genel ilke:** K59'un kardeşi. Ortamdan miras alınan her şey — `.env`, saat,
saat dilimi, makine hızı — testin neyi ölçtüğünü belirsizleştirir. "Bazen
kırmızı" olan bir paket, hiç bakılmayan bir pakete dönüşür.

---

## K61 — Okunmayan bir boru, sessiz kilitlenme mekanizmasıdır

**Yakalanan hata:** uçtan uca testler aylarca "flaky" sayıldı; tam dosya
koşusunda 32 testin 15'i `Page.goto … wait_until="networkidle" 30000ms`
ile düşüyor, tek başlarına 14 saniyede geçiyorlardı.

Sebep testlerde değil, onları besleyen fikstürdeydi: uvicorn
`stdout=subprocess.PIPE` ile açılıyor ve borudan koşum boyunca HİÇ
okunmuyordu. Uygulama istek başına bir INFO satırı yazıyor; boru tamponu
dolduğu anda yazma çağrısı BLOKE oluyor ve **sunucu bütünüyle donuyor** —
`/saglik` dahil hiçbir istek dönmüyor.

**Ölçüm:** aynı akış boruyla 16. turda kilitleniyor; çıktı dosyaya
yönlendirilince 25 tur sorunsuz. Düzeltmeden sonra paket
**15 kırık / 461 sn → 32 geçer / 63 sn**.

**Üç hipotez ölçümle ELENDİ** (hepsi makul görünüyordu):
- *veri birikmesi* — 0/5/20/30 üründe pano hep 0,5 sn'de networkidle'a oturdu,
- *DB havuzu sızıntısı* — 20 kayıt boyunca `checkedout` hep 0,
- *kopan istemci bağlantıları* — 60 yarım istek sunucuyu etkilemedi.

**Karar: alt süreç çıktısı ya OKUNUR ya DOSYAYA yönlendirilir.** Test
fikstürü artık geçici dizindeki `sunucu.log`a yazıyor; dosya bloke etmiyor
ve teşhis çıktısı da korunuyor (arıza anında son 2 KB teste basılıyor —
eski kod onu yalnızca süreç ölmüşse okuyabiliyordu).

**Genel ilke iki tane.** Birincisi: *test altyapısı da üretim kodu kadar
dikkat ister*; oradaki bir hata, ürün hakkında YANLIŞ bilgi üretir ve
"testler zaten kırıktı" alışkanlığı bütün paketi işe yaramaz hâle getirir.
İkincisi: **hata mesajının gösterdiği yer, arızanın olduğu yer değildir.**
"Sayfa yüklenmedi" diyen mesajın altında kilitlenmiş bir sunucu vardı.

---

## K62 — SPA geri düşüşü, DOSYA isteklerini yutmamalı

**Yakalanan hata:** `/{yol:path}` yakalayıcısı, bulunamayan HER yola
`index.html` döndürüyordu — dosya gibi görünenlere de. Tarayıcı istediği
JavaScript'in yerine HTML alınca hata **"Unexpected token '<'"** olur; yani
sorunun "dosya yok" olduğunu SÖYLEMEZ.

Bu, dağıtım sonrası en sinsi arızalardan biri: kullanıcının önbelleğindeki
eski `index.html` artık var olmayan bir parça dosyasını ister, `200` + HTML
alır ve ekran bembeyaz kalır. `sw.js` eksik olsaydı servis çalışanı da aynı
sebeple "unknown error" derdi.

**Karar:** yol bulunamadıysa ve **adında nokta varsa** 404. Uygulamanın
rotalarında nokta yoktur (`/izleme/12`, `/setler`, …) — bu varsayım bir
testle kayda geçti, noktalı bir rota eklenirse test kırmızıya döner.

`/api/*` zaten ayrıydı (aksi halde olmayan uç JSON yerine HTML dönerdi); bu
karar aynı ilkeyi statik varlıklara uyguluyor: **geri düşüş, yalnızca gerçek
bir belirsizlikte devreye girmeli.**

Bu katmanın hiç birim testi yoktu; `tests/test_statik.py` eklendi — geri
düşüş, kökteki gerçek dosyalar, API'nin gölgelenmemesi, önbellek başlığı ve
**yol geçişi** (`../` ile dizin dışına çıkma) dahil.

---

## K63 — İndeks, sorgu planı ÖLÇÜLEREK seçilir

**Ölçüm (SQLite `EXPLAIN QUERY PLAN`):**

```
SELECT ts, fiyat FROM price_readings WHERE product_id=? ORDER BY ts
  SEARCH price_readings USING INDEX ix_price_readings_product_id
  USE TEMP B-TREE FOR ORDER BY          ← her çağrıda bellekte sıralama
```

Aynı desen uyarı listesinde de vardı (`WHERE user_id=? ORDER BY created_at`).
İkisi de ürünün en sıcak okuma yolları: fiyat geçmişi hem grafikte hem HER
tarama turunda okunuyor, uyarı listesi panel her açıldığında.

**Karar:** `(product_id, ts)` ve `(user_id, created_at)` bileşik indeksleri.
Plandan sıralama adımı kalktı. Tek sütunluk indeksler KALDIRILDI — bileşiğin
en soldaki sütunu aynı işi görüyor ve sürekli büyüyen bir tabloda ikinci bir
ağaç bakımı bedava değil.

**Göç elle yazıldı, iki sebeple:**
1. **Önce yeni indeks kurulur, sonra eskisi düşer.** Tersi, üretimde
   (Postgres) tablonun bir süre indekssiz kalması demektir.
2. **`batch_alter_table` kullanılmadı.** O, SQLite'ın ALTER TABLE kısıtları
   için var ve tabloyu yeniden inşa edebiliyor; indeks işlemlerini iki
   veritabanı da doğrudan destekliyor. Ürünün en değerli tablosunu
   (fiyat geçmişi, yeniden üretilemez) gereksiz yere kopyalama riskine
   sokmanın sebebi yok.

**Genel ilke:** indeks tahminle değil **plana bakarak** eklenir; ve eklenen
her indeksin yazma tarafında bir bedeli olduğu için, kapsanan bir indeks
bırakılmaz.

## K64 — Bir ürün BİRDEN ÇOK sete girebilir

`Watch.set_id` tek bir sete işaret ediyordu. Bu belgelenmiş bir karar değildi
— en basit hâli önce yazılmış, sonra dokunulmamıştı. Kullanıcı fark etti:
aynı ekran kartı hem "PC Toplama" hem "Kara Cuma" listesinde olabilir; birini
seçmeye zorlamak modelin eksikliğiydi, kullanıcının hatası değil.

**Karar:** `set_uyeleri` ara tablosu (`watch_id`, `set_id`), her iki yönde de
`ON DELETE CASCADE`. `Watch.setler` ⇄ `WatchSet.watches`.

**Uyarı tarafında tek hassas nokta:** bekleme süresi (cooldown) SETİN
üzerinde durur, izlemenin değil. Bir izleme iki sette olduğunda her set
kendi bütçesine göre ayrı ayrı değerlendirilir; birinin uyarı üretmesi
diğerini susturmaz (`worker.py::_set_uyarisi` → `_tek_set_uyarisi`).

**Geri alma kayıpsız DEĞİL** ve bu bilinçli: çoklu üyelik tek sütuna sığmaz,
downgrade izleme başına en küçük `set_id`yi yazar. Göç dosyasında yazılı.

## K65 — Toplu işlem "ya hep ya hiç" değildir; atlananlar SEBEBİYLE bildirilir

Sete çoklu ürün ekleme ilk hâlinde tek bir geçersiz kalemde tüm isteği
reddediyordu. Kullanıcının itirazı doğruydu: sekiz ürün işaretlersin, biri
başka bir sekmede silinmiştir diye SEKİZİ birden kaybeder ve seçimi baştan
yaparsın. "Bir minik problem tüm sistemi bağlıyor."

**Ayrım:** atomiklik, yarım kalması TUTARSIZ BİR DURUM bırakan işlemler
içindir (para transferi, çift yazımlı kayıt). Set üyelikleri birbirinden
bağımsız; yarım kalmış bir set bozuk değil, yalnızca eksik bir listedir.

**Karar:** `uyeleri_ekle()` her kalemi tek tek işler ve
`{"eklendi": [...], "atlandi": [{"id": .., "sebep": ..}]}` döner. Sebep
alanı K56'nın devamı: "bir şeyler oldu" demek yerine hangi ürünün neden
alınmadığını söylemek. `zaten_uye` hata sayılmaz — sonuç istenen sonuçtur.

Var olmayan izleme ile BAŞKASININ izlemesi aynı cevabı alır
(`bulunamadi`): ayrım yapmak, id taramasıyla başkasının listesini
yoklamaya yarar.

## K66 — Arayüz soruyu kullanıcının sorduğu yönde sormalı

Sete ürün eklemenin tek yolu her ürünün detay sayfasına ayrı ayrı gidip
oradan set seçmekti — 8 parçalık bir PC için 8 sayfa. İşlev "vardı", ama
kullanılabilir değildi.

Kök sebep veri modelinin ekrana olduğu gibi yansıtılmasıydı: üyelik
`Watch` üzerinde durduğu için form da `Watch` üzerinde açılmıştı. Oysa
kullanıcı set kurarken **"bu sete hangi ürünler girer"** diye düşünüyor,
"bu ürün hangi sete gider" diye değil.

**Karar:** her iki yön de var, ama asıl akış setin içinde: setin kartında
üyeler listelenir (ad + fiyat + çıkar) ve "Ürün ekle" takip listesini onay
kutularıyla açar — çoklu seç, tek kaydet. Ürün detayındaki set kutuları
ikincil kolaylık olarak kalır.

Set üyeleri API yanıtına eklendi; **ek sorgu maliyeti yok**, üyeler
`selectinload` ile zaten yükleniyordu (bkz. `servisler/setler.py::_UYELERLE`).

---

## K67 — Çoklu worker: süreli ürün kirası, `SKIP LOCKED` değil

**Sorun:** `taranacak_urunler` + `tur_calistir` kilitsizdi; iki worker süreci
aynı anda çalışırsa sırası gelen ürünü ikisi de tarıyordu — çift okuma, çift
uyarı.

**Karar:** `Product.kira_bitis` (nullable tarih). Worker her ürünü taramadan
ÖNCE tek bir koşullu UPDATE ile kiralar:

    UPDATE products SET kira_bitis = :simdi + KIRA_SURESI_DK
    WHERE id = :id
      AND (kira_bitis IS NULL OR kira_bitis < :simdi)
      AND (sonraki_kontrol IS NULL OR sonraki_kontrol <= :simdi)

`rowcount == 1` değilse ürün atlanır. Kira hemen commit edilir (tarama
sürerken diğer worker'lar görsün), tarama bitince — hatada da — yalnızca
KENDİ kirası (`kira_bitis = <aldığı değer>`) kaldırılır. Seçim sorgusu da
kirası süren ürünü süzer, ama bu yalnızca boşa denemeyi azaltır; asıl kapı
UPDATE'tir.

**Neden `SKIP LOCKED` değil:** SQLite'ta yok; iki motorda farklı kod yolu
olurdu ve SQLite'ta (geliştirme, testler) çoklu worker hiç sınanamazdı.
Satır kilidi işlem boyunca tutulmak zorunda — tarama dakikalar sürüyor ve ağ
beklemesi boyunca açık işlem tutmak istemiyoruz. Süreli kira kilitsizdir ve
kendini iyileştirir: kirayı tutan worker çökerse ürün `KIRA_SURESI_DK`
(10 dk) sonra başkasına geçer.

**Neden koşulda "sırası gelmiş" da var:** A ve B aynı listeyi seçer, A
ürünü tarayıp kirayı bırakır; B'nin UPDATE'i kirasız satır görür. Sıra şartı
olmasa ürün aynı turda ikinci kez taranırdı. A'nın taraması `sonraki_kontrol`'ü
ileri aldığı için B'nin koşulu tutmaz.

**Bilinen sınır:** Bir ürünün taranması `KIRA_SURESI_DK`'yı aşarsa kira dolar
ve ikinci bir worker ürünü alabilir. Kira yenileme (heartbeat) eklenmedi;
süre, tek ürün taramasından beklenen sürenin çok üstünde seçildi (ölçülmedi).

**Tek yol:** `Tarayici.kirala_ve_tara` — `tur_calistir` ve CLI
`tara --izleme` ikisi de onu çağırır. CLI sıra şartı olmadan kiralar
(kullanıcı ürünü ŞİMDİ istiyor); ürün başka worker'daysa taramaz, çıkış kodu
0 ve JSON'da `kirada` listesiyle bildirir.

**Aynı desen uyarı iletiminde:** `Alert.gonderim_kira_bitis`
(`bot/gonderici._sahiplen`, `GONDERIM_KIRASI_DK` = 5). Her uyarı
göndermeden önce koşullu UPDATE (gönderilmemiş + eşik aşılmamış + kirasız)
ile sahiplenilir; başarıda ve başarısızlıkta (hız sınırı dahil) kira hemen
bırakılır. Süreç gönderim SIRASINDA çökerse o uyarı kira dolana kadar
bekler — gidip gitmediği bilinmiyor; süre dolunca yeniden denenir (en kötü
durumda çift mesaj, ama yalnızca çökme anında).

---

## K68 — Para PostgreSQL'de `NUMERIC(12,2)`, uygulamada yine `float`

**Karar:** TL tutarı taşıyan 12 sütun (`models.Para`) PostgreSQL'de
`NUMERIC(12, 2)` saklanır; `asdecimal=False` ile Python'a `float` döner. Alan
katmanı (`analiz`, `karar`, `fiyat`) değişmedi — Decimal'e geçiş yok, yalnızca
saklama tipi değişti. `Product.puan` para değil, `Float` kaldı.

**SQLite'ta `Float` kalır** (`Float().with_variant(Numeric(...), "postgresql")`):
SQLite dinamik tipli, `NUMERIC` bildirilse de ondalıklı değeri REAL saklar —
kazanç yok. Modelde düz `Numeric` deseydik `alembic check` SQLite'ta FLOAT ≠
NUMERIC görürdü ve bunu kapatmanın tek yolu `batch_alter_table` ile tabloyu
yeniden kurmaktı (DEVIR §5.19 tuzağı). Göç (`8f3a6c2d1e95`) bu yüzden yalnızca
PostgreSQL'de `ALTER COLUMN ... TYPE NUMERIC(12,2)` yapar, SQLite'ta iki yönde de
no-op'tur. `env.py`de tip karşılaştırmasını kapatmak reddedildi: her sütunun
gerçek tip farkını da körleştirirdi.

**PostgreSQL'de sonuçları:** değerler kuruşa yuvarlanır; 10 milyar TL ve üstü
yazılamaz ("numeric field overflow"). Ayıklayıcı zaten 100 milyonun üstünü
reddediyor (`fiyat.MAKUL_UST_SINIR`). Kullanıcı girdisi (hedef, acil, kilitli
fiyat, set bütçesi) `models.PARA_UST_SINIR` (9.999.999.999,99, DAHİL) ile
sınırlı: şemada `le=` (422), serviste `izleme._degerleri_dogrula` (bot yolu).
`lt=10_000_000_000` değil, çünkü değer yazılırken kuruşa yuvarlanır ve
…,996 sınırın altında görünüp 10 milyara yuvarlanarak yine taşar.

---

## K69 — Sessiz saat uyarının yazılmasını değil iletimini yönetir

**Sorun:** 00:00–08:00 (TR) arasında acil olmayan uyarı hiç YAZILMIYORDU
(`worker._watch_uyarilari` erken dönüyordu). Varsayım "durum güncellenmediği
için sabah taraması kendiliğinden tetikler" idi. Worker elle açıldığı için
sabah taraması çoğu zaman yoktu; ayrıca sabaha kadar geri yükselen fiyat ve
o anki olaya bağlı uyarılar (DIP, sahte indirim) sabah zaten oluşmuyordu.
Okumaların üçte biri bu saatlerde — olaylar sessizce kayboluyordu.

**Karar:** Uyarı her saatte yazılır (web'de ve CLI'da hemen görünür).
Sessiz saatte yazılan acil olmayan geçişin bütün uyarıları (HEDEF, YUZDE,
DIP, SAHTE_INDIRIM, SET_HEDEF, ALIM_SONRASI, KAYNAK_BOZUK; fiyat okunamayan
turdaki set uyarısı dahil)
`Alert.iletim_sonrasi = zaman.sessiz_saat_bitisi(...)` ile yazılır;
`bot/gonderici.bekleyenleri_gonder` bu an gelene kadar uyarıyı SORGUDA eler
(Python'da elenseydi `created_at` sıralı, `limit`li kuyruğun başını tıkardı).
Acil geçişte `iletim_sonrasi` NULL: bugünkü gibi hemen gider. Sessiz saat
dışında da NULL.

Bekleme frenleri (`son_bildirim_ts` / `_hatirlatma_zamani`, DIP'in 24 saat
freni, setin 4 saatlik freni) değişmedi ve artık gece yazılan uyarı için de
işler — amaçlanan bu: sabah aynı olay için ikinci uyarı çıkmaz.

İki istisna ACİL'i korur. ACİL'in 3 saatlik freni, izlemenin en son
HEDEF/YUZDE uyarısı hâlâ iletilmemiş ve ertelenmişse uygulanmaz (kullanıcıya
henüz ulaşmamış bildirim fren sayılmaz; yoksa 02:00'nin ertelenmiş HEDEF'i
03:00'teki ACİL'i bastırırdı). ACİL yazılınca aynı izlemenin ertelenmiş ve
iletilmemiş bütün uyarıları serbest bırakılır (`iletim_sonrasi = NULL`), ACİL
ile birlikte oluşturulma sırasıyla gider; başka izlemelere dokunulmaz.

**Dürüst gecikme:** Uyarı yazıldıktan 12 saatten FAZLA sonra iletiliyorsa
(worker/bot kapalıydı) Telegram metni yaşıyla başlar: "N saat önce:" ya da
"N gün önce:" (`kartlar.uyari_mesaji`, `GECIKME_SOYLE_SAAT`). Sessiz saat
ertelemesi en fazla ~8 saattir, öneki tetiklemez.

**Reddedilen:** "Sabah taraması tetikler" varsayımını korumak — worker'ın
sabah açık olmasına ve olayın sabaha kadar sürmesine bağlıydı; ikisi de
garanti değil.

---

## K70 — Seyrek geçmişte cümle okunan günü sayar, takvimi iddia etmez

**Sorun:** Worker elle açıldığı için okuma günleri aylara dağılıyor. Analiz üç
yerde takvim günüyle konuşuyordu. 80 güne yayılmış 5 okuma "Son 2 ayın en
düşüğü · tarihsel olarak iyi bir alım noktası" diyordu; aradaki kampanyalar hiç
görülmemiş olabilir. Arayüzdeki "N/7 gün" göstergesi tüm zamanların okuma
gününü sayıyordu, sinyal kapısı ise son 90 günü. Gösterge yüzde uyarısını
açtırıp worker hiç çalmayabiliyordu.

**Karar (yol haritası D1, D2, F4):**

- "Kaç gündür en düşük" zinciri, okuma olmayan 14 günden uzun boşlukta kesilir
  (`analiz.ZINCIR_BOSLUK_GUN`). Pencerede böyle bir boşluk varsa cümle "son N
  günün" yerine "okuma yapılan N günün" der (`Baglam.seyrek`).
- Kapsama = okuma günü / ilk okumadan bugüne takvim günü. 1/3'ün altında
  (`DUSUK_KAPSAMA_ESIGI`) "tarihsel olarak iyi bir alım noktası" yazılmaz,
  yerine "Geçmiş seyrek okundu (81 günün 5'inde); arada kaçan fiyat olabilir."
  gelir. Telegram, web ve CLI aynı `yorum()` çıktısını kullandığı için cümle
  her yüzde aynıdır.
- Pencere tek sabittir (`analiz.PENCERE_GUN = 90`). Gösterge, sinyal kapısı ve
  sahte indirim denetimi aynı sayıyı kullanır. Bağlam hesaplanamayan turda
  saklanan sinyal sütunları boşaltılır, eski rozet kalmaz.

Sinyal eşikleri, `MIN_GUN` ve uyarı üretimi değişmedi. Boşluksuz seride çıktı
birebir aynı (40.000 rastgele seride eski ve yeni kod karşılaştırıldı).

**Reddedilen:** Boş günleri tahminle doldurmak ya da eşikleri düşürmek (yol
haritası §8 "Asla"). Düşük kapsamada DIP uyarısını bastırmak ayrı bir karar;
yalnızca metne çekince eklendi.

---

## K71 — Bayat fiyat "hedefte" sayılmaz; kararı tek kural verir

**Sorun:** Fiyatı haftalardır okunamayan ürün (engel, kırık seçici) son bilinen
fiyatıyla "hedefte" sayılıyor, fırsat listesine giriyor, set toplamına
katılıyordu. "Hedefte" kararını sekiz yüz kendisi veriyordu (fiyat ≤ hedef).
Bot günler sonra açılınca 11 gün önceki "hedefte" uyarısını iletiyordu.

**Karar (yol haritası F3):**

- Tek yaş tanımı: son fiyatlı okuma `FIYAT_ESKI_GUN` (7) günden eskiyse fiyat
  eskidir (`servisler/urun.py::fiyat_eski_mi`). Yaş hesaplanmadan sorulursa
  `FiyatYasiBilinmiyor` yükselir. Bu kapıyı unutan yeni bir yol fiyatı
  sessizce taze saymaz.
- Tek hedef kuralı: `servisler/izleme.py::hedef_durumu` → yok / uzak / eski /
  hedefte. Her yüz kararı servisten ya da API alanından okur.
  `IzlemeYaniti.hedefte` alanının varsayılanı yok; doldurulmadan dönen yanıt
  doğrulamada düşer.
- Eski fiyatlı ürün fırsat listesinden çıkar. Kilitsiz set üyesinin fiyatı
  eskiyse toplam eksik sayılır ve "bütçeye girdi" denmez. Kilitli üye ödenen
  fiyatla girer.
- Gönderici 7 günden eski uyarıyı iletmez ve ona dokunmaz (bayrak, sayaç,
  kira). Eleme sorguda yapılır, `limit`li kuyruğun başını tıkamaz. Uyarı web'de
  ve CLI'da görünmeye devam eder.

**Reddedilen:** Eski fiyatı silmek (geçmiş kaybolur) ya da "hedefte" deyip
yanına uyarı koymak. Yol haritası §8: bayat ya da eksik fiyatla "hedefte /
bütçeye girdi" denmez.

---

## K72 — "Aldım" fiyat uyarısını susturur; alım sonrası tek uyarı

**Sorun:** `kilitli` / `kilitli_fiyat` set toplamında çalışıyordu ama hiçbir
yüzden ayarlanamıyordu. Worker kilide bakmıyordu: alınan ürüne hedef ve dip
uyarısı gitmeye devam ediyordu. Alım tarihi tutulmuyordu ve sonradan
kurulamaz.

**Karar (yol haritası E1):**

- `watches.kilit_ts` kilitlenme anında yazılır, kilit açılınca silinir, zaten
  kilitliyken değişmez. Kural tek yerde: `servisler/izleme.py::guncelle`.
  `aldim` fiyat verilmezse güncel fiyatı kullanır; `vazgec` üçünü birden
  temizler.
- Kilitli izlemeye fiyat uyarısı (hedef/acil, yüzde, dip, sahte indirim)
  üretilmez. Set uyarısı sürer; üye sete ödenen fiyatla girer.
- Tek istisna `ALIM_SONRASI`: alımdan sonraki 14 günde (14. gün dahil, Türkiye
  takvim günü) fiyat ödenenin altına inerse bir kez. "Bir kez" yeni sütunla
  değil, `Alert` tablosundan sorulur. `vazgec` + yeniden `aldim` yeni pencere
  açar. Pencerenin bitişi tek fonksiyondan gelir
  (`izleme.alim_sonrasi_bitisi`); web ve CLI "şu tarihe kadar" notunu
  oradan yazar.
- Kapatma yolu duraklatmaktır; yeni ayar eklenmedi.

**Reddedilen:** Kilitli izlemeye uyarıları sürdürmek (alınmış ürün için
gürültü). İade edilemeyen ürün için ayrı ayar eklenmedi; var olan duraklatma
aynı işi görüyor.

---

## K73 — Kural sağlığı işarettir, uyarı değil

**Sorun:** Site sayfasını değiştirince fiyat çoğu zaman tümden kaybolmuyor.
JSON-LD gidiyor ama seçici ya da sayfa metni (regex) aynı sayıyı daha zayıf
bir yöntemle bulmaya devam ediyor. Ya da link başka bir ürüne yönleniyor
(varyant, kaldırılmış ilan) ve yeni fiyat koruma katmanından geçecek kadar
yakın. İkisi de sessizdi: `son_guven` yazılıyor ama hiçbir yüzde
görünmüyordu, sayfadaki ad hiç karşılaştırılmıyordu.

**Karar (yol haritası F7):**

- Kaynak başına referans ve seri tutulur (`sources`'ta 5 sütun). Okuma yöntemi
  (json-ld > seçici > meta > regex) art arda 2 okuma referansın altında
  kalırsa "okuma yöntemi zayıfladı" işareti konur. Sayfadaki ad art arda
  2 okuma referanstan belirgin farklıysa "ürün değişmiş olabilir" işareti
  konur. Kurallar `karar.py`'de, saftır.
- Referans kendiliğinden alçalmaz ve kaymaz. Küçük adımlarla değişen başlık da
  ilk referansa göre ölçülür. Yöntem referansı yalnızca art arda iki daha
  güçlü okumayla yükselir.
- **Yalnızca işaret.** Okuma reddedilmez, yeni uyarı türü ya da yolu yok.
  Fiyat uyarılarının gövdesine tek bir `⚠️` satırı eklenir. Kullanıcı zaten
  gelen uyarıda görür; ayrı bir "ürün değişti" uyarısı gürültü ve yeni fren
  mantığı demekti.
- İşareti kullanıcı kaldırır (`kaynak-onayla`, API, web düğmesi). Şimdiki ad
  ve yöntem yeni referans olur. Regex'in "düşük güven" notu onayla kalkmaz:
  sayfa metninden okunan sayı taksit ya da kargo tutarı olabilir.

**Bilinen sınırlar:** Eşikler (2 okuma, %50 ortak belirteç) ölçülmemiş
başlangıç değerleridir. Engel algılamasından kaçan bir ara sayfa iki tur
üst üste gelirse yanlış "ürün değişmiş olabilir" işareti çıkar. `sources`
satırı küresel olduğundan onay, aynı linki izleyen öbür hesapları da etkiler.

**Neden red değil:** eşikler ölçülmemişken başlığı değişen okumayı reddetmek,
yanlış alarmda doğru ürünün geçmişinde boşluk bırakırdı. İşaret ise yalnızca
dikkat ister.

---

## K74 — Ek maliyet hedefle kıyasa girer, fiyat serisine girmez

**Sorun:** Hedef yalnızca mağaza fiyatıyla karşılaştırılıyordu. Kargo ya da
montaj ücreti olan üründe gerçek ödeme hedefin üstündeyken "hedefte"
deniyordu. Set bütçesi bu tutarları hiç saymıyordu.

**Karar (yol haritası F5):**

- `watches.ek_maliyet` izleme başınadır, kişiseldir; > 0 ya da boş.
- Etkin fiyat = güncel fiyat + ek (`fiyat.ek_maliyetle`; kural
  `servisler/izleme.etkin_fiyat`). Hiçbir yere yazılmaz.
- **Hedefle yapılan her kıyas etkin fiyatla:** hedef ve acil kararı, set
  toplamı ve bütçesi, set karşılaştırması, ALIM_SONRASI, tarama aralığındaki
  hedefe yakınlık. Hedefin anlamı "ödemeye razı olunan toplam".
- **Ürünün ortak serisinin özellikleri ham kalır:** sinyal, dip, medyan,
  yüzdelik, YUZDE, DIP, sahte indirim, fırsatlar, koruma katmanı. Bunlar
  kullanıcılar arasında ortak ürüne aittir; kişisel bir tutar onları
  değiştiremez.
- `kilitli_fiyat` ödenen toplamdır; kilitli üyeye ek bir daha eklenmez.
- Ek değişikliği bildirim frenini sıfırlamaz, tek başına uyarı üretmez.
- Manşet fiyat mağaza fiyatıdır; ek varsa etiketli ikinci satır eklenir. Ek
  girilmemiş izlemede hiçbir sayı ve metin değişmez.

**Reddedilen:**

- **Kaynak ya da satıcı başına ek maliyet:** kaynak kullanıcılar arasında
  ortaktır; en ucuz kaynak seçimi ve geçmişin anlamı değişirdi.
- **Kargoyu otomatik okumak:** yol haritası §7. Satıcıya ve adrese göre
  değişiyor, doğrulanmadı.
- **Ek maliyet tarihçesi:** set geçmişine bugünkü ek sabit uygulanır.

---

## K75 — Nokta, ancak geçerli binlik gruplamasıysa binliktir

**Sorun (kod analizi, 3 Aralık 2026):** `parse_tl` "tek nokta + sonrasında
3 hane" kuralını gruplamaya bakmadan uyguluyordu. '1299.990' 1.299.990,
'0,500' 500, '1.2.3' 123 okunuyordu: koruma katmanı yakalamazsa yanlış
fiyat geçmişe yazılır.

**Karar:**

- Nokta yalnızca GEÇERLİ binlik gruplamasıysa binliktir: ilk grup 1–3 hane
  (sıfırla başlamaz), sonrakiler tam 3 hane. Aksi hâlde ondalıktır.
  Virgüle aynı kural simetrik uygulanır.
- Bozuk gruplama ('1.2.3', '1.299 .90') sayı üretmez, `None` döner.
  Yanlış fiyattansa "fiyat yok" doğrudur.
- Sonuç kuruşa yuvarlanır; '0.001' gibi kuruş altı tutar `None`.

**Bilinen sınır:** JSON-LD'de dize olarak gelen "149.985" hâlâ binlik
okunur. schema.org noktayı her zaman ondalık sayar. Ama JSON-LD'ye "1.299"
yazan Türk siteleri var; kuralı değiştirmek onları bozardı.

---

## K76 — robots.txt kendi RFC 9309 eşleştiricimizle okunur

**Sorun:** `urllib.robotparser` `*` jokerini ve sondaki `$`'ı tanımıyor ve
"ilk eşleşen kural" uyguluyor; RFC 9309 ise "en uzun eşleşen" der. Sonuçta
jokerli yasaklar hiç uygulanmıyordu (izinli sanılıyordu) ve Disallow ile
Allow çakışınca sıraya göre yanlış karar veriliyordu.

**Karar:** `robots.RobotsKurallari`:

- `*` joker, sondaki `$` çapa.
- En uzun eşleşen kural kazanır; eşitlikte Allow.
- Adımızın grubu varsa `*` grubunun yerine o kullanılır; aynı ajanın
  grupları birleştirilir.
- Kuralda kodlu `%2A` ve `%24`, URL'deki harfi harfine `*` ve `$` ile
  eşleşir (§2.2.3).
- 429 yanıtı 24 saat değil 1 saat önbelleğe alınır (geçici bir durumdur).

**Bilinen sınırlar:**

- `Crawl-delay` yok sayılır (RFC'de de yok).
- Ajan eşleşmesi öneklidir.
- `/a/b` kuralı `/a%2Fb`'yi de engeller. Bu yalnızca fazla kısıtlama
  yönünde bir fark.

---

## K77 — Bildirim frenleri: aynı düşüş bir kez, "hiç" diyene ACİL bir kez

**Sorun:** Üç bildirim kuralı açık kalıyordu:

- HEDEF bildiriminden sonraki taramada HEDEF freni tutuyor, ama zincirin
  sonraki halkası DIP aynı düşüşü ikinci kez yazıyordu.
- ACİL, `yeniden_kur_gun = 0` ("bir daha hatırlatma") ayarını deliyordu:
  ACİL koşulu sürdükçe bildirim yeniden gidebiliyordu.
- ACİL koşulu, ACİL uyarısı yazılmasa bile gece ertelemesini kapatıyordu.
- Telegram'a ulaşılamayan bir kesinti (~5 dk) deneme sayacını yakıp
  uyarıları kalıcı olarak düşürüyordu.

**Karar:**

- Son 24 saatte (`DIP_BEKLEME_SAAT`) HEDEF ya da YUZDE gittiyse ve fiyat
  bildirilenin altına inmediyse DIP yazılmaz. Bildirilenin altına inen fiyat
  yeni bir olaydır; DIP'in kendi frenleri işler.
- "Hiç" seçiminde ACİL bir kez gider: son bildirim zaten ACİL düzeyindeyse
  (etkin fiyatla kıyas) bir daha gitmez. Ek düşüş istisnası (%3) "hiç"te de
  kapalıdır.
- Gece ertelemesi yalnızca ACİL uyarısı gerçekten yazıldığında kalkar.
- Gönderimde ağ hatası, zaman aşımı ve Telegram 5xx `GeciciHata` sayılır:
  sayaç artmaz, tur durur, bir sonraki turda yeniden denenir. Kalıcı
  hatalar (403, geçersiz sohbet) eskisi gibi sayılır.

---

## K78 — Değer hatası 400, yokluk 404; para girdisi en az bir kuruş

**Sorun:**

- Set servisi "kayıt yok" ile "değer geçersiz"i aynı istisnayla
  (`SetHatasi`) bildiriyordu. Güncelleme rotası ikisini de 404 yapıyordu;
  oluşturma rotası ise istisnayı hiç yakalamıyordu (500).
- Para alanları `gt=0` ile 0.001'i kabul ediyor, sütun bunu 0.0'a
  yuvarlıyordu: hedef "0" olarak saklanıyordu.

**Karar:**

- Servisin değer hatası `GecersizDeger`'dir. `izleme`'de zaten böyleydi,
  `setler`'e de eklendi. Servisin ana hata sınıfından türer: bot ve CLI'nin
  `except` blokları değişmez, API ise bunu 400'e eşler.
- Para girdisinin tek kuralı `servisler/ortak.para_sorunu`'dur: sonlu, ≥ 0,01,
  ≤ `PARA_UST_SINIR`. Şema aynı sınırları uygular (`semalar.PARA_ALT_SINIR`).
  Şema ve servis ayrışırsa servisin reddi 400 olur, 500 değil.
- Kimlikler int4 aralığındadır (`semalar.Kimlik`). Aralık dışı kimlik 422
  döner; eskiden sürücüde taşma olup 500 dönüyordu.
- Set toplamı ve bütçe karşılaştırması kuruş tamsayısıyla yapılır
  (`setler.kurusla_topla`, `butce_icinde_mi`). Float artığı bütçeye tam eşit
  seti "aştı" saydırıyordu.

---

## K79 — Toplama girmeyen set üyesi: `hedefte` değişmez, sebep yanında

**Sorun:**

- Set özetinin üye satırı fiyatı gösteriyordu ama bayat fiyatlı, fiyatsız
  ya da şu an satın alınamayan üyenin toplama girmediğini söylemiyordu.
  Satırların toplamı yazan toplamı tutmuyor, neden tutmadığı görünmüyordu.
- Karşılaştırma satırında çelişki vardı: STOKTA_YOK üyede `hedefte` True
  iken `toplama_girer` False. `izleme.hedefte_mi` satın alınabilirliğe
  bakmıyor, `setler.uye_fiyati` bakıyor.

**Karar:**

- Üye satırına (özet ve karşılaştırma) `toplama_girer`, `disarida_sebebi`
  (`eski_fiyat` | `fiyat_yok` | `satin_alinamaz` | `duraklatildi`) ve `disarida_metni`
  eklenir. Üçü de `uye_fiyati`'nın karar adımlarından türer: adımlar
  `setler._uye_fiyati_ve_sebebi`'ne toplandı, `uye_fiyati` onu çağırır
  (davranışı aynı). Sebep dolu ⇔ `uye_fiyati(w) is None`.
- Karşılaştırma satırındaki `hedefte` DEĞİŞMEZ. Toplama girmeyen üyede
  sebep metni her yüzde `hedefte` bilgisinin yanında gösterilir (CLI
  `karsilastir`: "hedefte · satın alınamıyor, toplama girmiyor"; web:
  Hedef hücresinde).
- Metin tek yerde: `setler.DISARIDA_METNI`; web ve CLI `disarida_metni`
  alanını gösterir, kendisi üretmez (T2'deki `fiyat_durumu_metni` düzeni).

**Neden:**

- `hedefte` ile `toplama_girer` iki ayrı soruya cevap verir. `hedefte`:
  "bu ürünün fiyatı hedefimin altında mı?" (`izleme.hedef_durumu`, liste
  ve detayla aynı kural). `toplama_girer`: "bu fiyat set toplamına
  sayılıyor mu?". Stokta olmayan ürünün son fiyatı hedefin altındaysa
  birincinin cevabı evet, ikincinin hayırdır; ikisini tek alana sıkıştırmak
  bilgi kaybettirir.
- `hedefte`'yi False yapmak mevcut alanın anlamını değiştirirdi: aynı
  izleme listede "hedefte", karşılaştırmada "hedefte değil" görünürdü ve
  API/`--json` tüketicileri sessizce farklı bir değer alırdı. Sözleşmede
  alan eklemek güvenli, var olanın değerini değiştirmek değil.

**Sonuç:**

- Özet satırlarında `toplama_girer` olanların fiyatları kuruşla toplanınca
  (`kurusla_topla`, K78) özet toplamı çıkar; girmeyenler `eksik_uye`dir.
  Bu değişmez kural testle korunur (`tests/test_set_toplama_girer.py`).
- Bot set göstermez; SET_HEDEF uyarısı yalnızca bütün üyeler toplama
  girdiğinde yazıldığı için orada sebep gösterilecek üye yoktur.

---

## K80 — Seyrek veride DIP ve SAHTE_INDIRIM yazılmaz; SAHTE_INDIRIM DIP'in freniyle

**Sorun:**

- K70 düşük kapsamada (okunan gün / kapsanan takvim günü < 1/3) yorum
  cümlesine çekince ekledi, uyarı üretimini bilerek değiştirmedi. 63 güne
  yayılmış 8 okumada dip "kırılınca" DIP uyarısı gidiyordu; aradaki
  günlerde daha düşük fiyat olmuş olabilir.
- SAHTE_INDIRIM, DIP'in gün şartını ve frenini taşımıyordu: en az okuma
  günü yoktu (bağlamın kendi kapısı `MIN_GUN` = 5 yetiyordu), 24 saatlik
  tür freni yoktu.

**Karar (yol haritası S3-a, V2):**

- DIP ve SAHTE_INDIRIM'in ortak koşulları tek yardımcıda:
  `uyari_uretimi.UyariUretici._tarihsel_uyari_serbest`. Sırayla: bağlam var
  ve en az `analiz.UYARI_EN_AZ_GUN` (7) okuma günü; `baglam.dusuk_kapsama`
  değil; son `DIP_BEKLEME_SAAT` (24) içinde aynı türde uyarı yok
  (`_yakin_uyari_var`, tür başına). Tetikleyici olay (dip kırıldı /
  şişirilmiş fiyattan düşüş) dalda kalır.
- K77'nin "aynı düşüş bir kez" freni (`_ayni_fiyat_icin_bildirildi`)
  yalnızca DIP dalında kalır, SAHTE_INDIRIM'e uygulanmaz: "hedefe indi ama
  indirim sahte" HEDEF/YUZDE'nin tekrarı değil tamamlayıcı bilgisidir.
- Kapsama bilinmiyorsa (`kapsam_gun == 0`) kapsama koşulu engellemez;
  `dusuk_kapsama`'nın tanımı değişmedi.
- HEDEF/ACİL, YUZDE, ALIM_SONRASI, SET_HEDEF ve kaynak sağlığı uyarıları
  değişmedi. Yüzlerdeki sinyal, rozet ve çekince cümlesi (F4) değişmedi.
  Yeni kullanıcı metni yok.

**Neden:**

- İkisi de "bu fiyat geçmişe göre şöyle" iddiasıdır. Geçmişin çoğu
  görülmediyse iddia kurulamaz; K70'in cümleye koyduğu çekince bildirimde
  yoktu ve bildirim, cümleden daha güçlü bir söz verir.
- Koşullar kopyalansaydı iki dal zamanla ayrışırdı. Tek yardımcı bunu
  önler; K77 bilinçli olarak dışında (yukarıda).
- Fren tür başına: bir DIP uyarısı SAHTE_INDIRIM'i durdurmaz. İki tür
  pratikte aynı fiyatta oluşmaz (biri dipte, öteki medyanın %10 üstünde);
  ortak fren yalnızca birbirini yanlışlıkla susturabilirdi.
- Alternatif (b) (hedefsiz izlemede "son doğrulanmış okumadan beri %X
  düşüş" varsayılanı) reddedildi: yeni bir gürültü kaynağı olur.

**Sonuç:**

- Düşük kapsamada DIP ve SAHTE_INDIRIM yazılmaz; ürün yeterince sık
  okununca kendiliğinden geri gelir.
- SAHTE_INDIRIM: 5-6 okuma gününde artık yazılmaz; aynı izlemeye 24 saat
  içinde ikinci kez yazılmaz. HEDEF/YUZDE ile aynı turda ya da ardından
  yazılmaya devam eder.
- DIP'in davranışı kapsama koşulu dışında aynı. Testler:
  `tests/test_v2_seyrek_veri_uyari.py`.

---

## K81 — "Tarayıcı çalışıyor" kararı zamanlayıcının nabzından

**Sorun:**

- Bot ve arayüz yeni eklenen ürün için "ilk fiyat birkaç dakika içinde
  okunacak" diyordu ama tarayıcının açık olup olmadığını bilmiyordu.
- İlk çözüm son tur kaydının yaşına bakıyordu. Üç yerde yanıltıyordu: boş
  tur kayıt yazmadığı için yeni kurulumda açık worker "çalışmıyor"
  görünüyordu; bütün ürünleri seyrek aralıkta olan açık worker da öyle;
  kapalı worker'la bir kez elle `tara` çalıştırmak ise söz verdiriyordu.

**Karar:**

- Karar NABIZDAN verilir (`servisler/tarama.py`: `nabiz_birak`,
  `tarayici_durumu`). Zamanlayıcı her tikte, ürün tarasa da taramasa da
  nabız bırakır: tik başında, turda her ürünün ardından ve tik sonunda.
  Tek seferlik CLI `tara` nabız bırakmaz.
- Şema değişmedi: nabız, `tarama_turlari`'nda `tetik = "nabiz"` olan ve
  yerinde güncellenen tek satırdır. Güncelleme `UPDATE`, satır yoksa
  `INSERT`; lehçeye özgü upsert yok.
- Eşik 10 dakika (`TARAYICI_CALISIYOR_ESIGI`): son nabız bundan yeniyse
  "çalışıyor". Nabız hiç yoksa (eski veritabanı, worker yeni sürümle hiç
  açılmamış) karar "çalışmıyor"dur; metin "kapalı" demez, yalnızca bilineni
  söyler.
- Yüzler bu kararı servisten okur: bot ekleme onayı, `/api/sistem/ozet`
  `tarayici_calisiyor` alanı (grafiğin "ilk taramalar sürüyor" cümlesi).
  Durum okunamazsa alan `null` gelir ve yüz iddia etmeyen metni gösterir.

**Neden:**

- Tur kaydı "ürün tarandı" bilgisidir, "süreç ayakta" bilgisi değil; ikisi
  ayrı sorular.
- Ayrı tablo ya da sütun bir göç isterdi; tek satır için değmez.
- Nabız tur içinde ürün başına atıldığı için eşiğin turun tamamını
  örtmesi gerekmez. 10 dakika, tek bir ürünün en kötü okuma süresini payla
  örter.

**Sonuç:**

- Kapanan worker için en çok 10 dakika daha "çalışıyor" denir.
- Worker eski sürümle çalışıyorsa nabız bırakmaz: yeni sürüme geçince
  worker'ın yeniden başlatılması gerekir.
- İki worker ilk nabzı aynı anda yazarsa iki satır oluşabilir; zararsız,
  sonraki her güncelleme ikisini de tazeler ve okuma en yenisini alır.
- Uzun bir turun ortasında eklenen ürün ancak o tur bitince alınır;
  "birkaç dakika" sözü o durumda kısa kalabilir (açık, DEVIR §4).

---

## K82 — Çok kaynaklı geçmiş: kaynak başına günlük en düşük, okunmayan kaynak bir gün taşınır

**Sorun:**

- `analiz.gunluk_minimumlar` günün en düşüğünü kaynağa bakmadan alıyordu.
  A mağazası 1000, B 1200 TL iken bir gün yalnızca B okunabildiyse
  (engel, hata, sıra gelmedi) ürünün günlük serisi o gün 1200'e çıkıp
  ertesi gün 1000'e "düşüyordu": olmayan bir hareket. Grafik, dip/medyan/
  yüzdelik, "son N günün en düşüğü", trend, dip kırılması ve uyarılar bu
  seriden beslenir. Kırmızı testte A her gün 1000 iken yorum cümlesi
  "Son 8 günün en düşüğü" diyordu (`en_dusuk_gun` 8, doğrusu 0).
- `guncel_fiyat` için aynı sorun K-kaydı olmadan worker'da çözülmüştü
  (`KAYNAK_TAZELIK_SAAT` = 24: bu tur okunamayan ama son başarılı okuması
  24 saatten yeni ve durumu OK olan kaynağın fiyatı da aday); seri bu
  kuralı izlemiyordu.

**Karar (yol haritası V1):**

- Kaynak başına günlük en düşük tutulur (`Okuma.source_id`). Ürünün bir
  günü şunların en düşüğüdür: o gün fiyatı okunan kaynakların günlük en
  düşüğü ve o gün **hiç satırı olmayan** kaynağın **bir önceki takvim
  günündeki** en düşüğü.
- Taşıma **yalnızca bir gün**. İki gün üst üste okunamayan kaynağın fiyatı
  artık bilinmiyor sayılır; seri o gün gerçekten okunan fiyata geçer.
- O gün **stokta yok** okunan kaynak taşınmaz: okundu ve alınabilir
  değildi. Stokta-yok satırları analize `fiyat=None` okuma olarak girer;
  fiyat hesaplarının hiçbiri onları görmez, yalnızca taşımayı keser.
- **Engelli / hata veren** kaynak satır bırakmaz; "okunmadı" sayılır, bir
  gün taşınır.
- Taşıma **yeni gün yaratmaz**: hiçbir kaynaktan fiyat gelmeyen gün seride
  yine yoktur. `gun_sayisi`, `kapsam_gun`, `seyrek` ve "N/7 gün" göstergesi
  okuma günlerine göre kalır.
- Şema değişmedi: `price_readings.source_id` ve `stokta_var` zaten vardı.
  Worker'ın sınırlı geçmişi (`_okuma_gecmisi`) pencere dışını artık
  (gün, kaynak) başına tek satıra indirir; sonuç tam geçmişle yine aynı.
- Tek kaynaklı üründe (ve `source_id` doldurmayan çağıranlarda) sonuç
  önceki tanımla aynıdır: taşınacak başka kaynak yok.
- Kuralı dört yüz kullanır: detay grafiği ve bağlam (`urun.okumalar`),
  worker (`_okuma_gecmisi`), izleme kıvılcımı (`izleme.kivilcimlar`) ve set
  geçmişi (`setler.gecmis`) (V1b). Servislerdeki satır → okuma dönüşümü tek
  yerde: `analiz.okuma_satiri`. Pencereli iki seri (kıvılcım, set) sorguyu
  bir Türkiye günü önceden başlatır ve `analiz.pencere_gunluk_minimumlari`
  ile kurar: ilk günün taşıması pencere dışındaki dünden gelir, o gün
  çıktıda yoktur. Worker `worker.py`'deki kendi dönüşümünü koruyor (aynı
  kural; yardımcıya bağlanması ayrı iş).

**Neden:**

- Bir gün, `KAYNAK_TAZELIK_SAAT`'in (24 saat) gün ölçeğindeki karşılığı:
  seri, kartta gösterilen `guncel_fiyat`'la aynı tazelik kuralını izler.
  Daha uzun taşıma, kapanan ya da kalıcı engellenen ucuz mağazanın eski
  fiyatıyla seriyi günlerce aşağıda tutar ve sahte "dip" üretirdi.
- Stokta yok, `_taze_onceki_okumalar`'daki `durum != "OK"` dışlamasıyla
  aynı: o gün o fiyattan alınamıyordu, seri yükseldiyse bu gerçek bir
  harekettir.
- Yeni gün yaratmamak değişikliği dar tutar: yalnızca çok kaynaklı ürünün
  okunan günlerinin değeri değişir, gün sayısına bağlı kapılar (MIN_GUN,
  UYARI_EN_AZ_GUN, K70 kapsaması) etkilenmez.
- Taşıma her gün yalnızca kaynağın **kendi** dünkü değerine bakar, taşınmış
  değere bakmaz; zincirleme taşıma olmaz.

**Sonuç:**

- Çok kaynaklı üründe tek kaynağın bir günlük okunamaması grafiği,
  sinyalleri ve uyarıları oynatmaz. Seri yalnızca aşağı yönde değişebilir
  (önceki tanımdan büyük olamaz).
- Gün içi sıra bilinmez: aynı gün hem fiyatlı hem stokta-yok satırı olan
  kaynak o gün fiyatlı sayılır ve ertesi gün taşınabilir.
- Gün ölçeği saatlik kuraldan kaba: dün sabah okunan kaynak bugün akşam
  `guncel_fiyat`'a (24 saat) aday değilken seride taşınır. Bugünün noktası
  bu yüzden kart fiyatının altında kalabilir.
- Mağaza başına çizgiler (`kaynak_serileri`) değişmedi; taşıma yalnızca
  birleşik seride.
- Çok kaynaklı üründe kıvılcım, set geçmişi ve detay grafiği aynı gün
  için aynı değeri verir. Kıvılcım sınırı "şu andan N gün önce"dir, gün
  başına yuvarlanmaz: tek kaynaklı üründe ilk gün eskisi gibi yarım kalır
  (yalnızca sınırdan sonraki okumalar); çok kaynaklı üründe ilk gün TAM gün
  sayılır. Yarım gün taşımayı bozuyordu: ilk gün sınırdan önce okunan
  (stokta yok ya da pahalanmış) kaynak "okunmadı" sanılıp dünkü fiyatı
  taşınıyor, o gün hiçbir mağazada görülmemiş bir fiyat çıkıyordu. "Çok
  kaynaklı" tanımı `gunluk_minimumlar`'ınkiyle aynı (`analiz._cok_kaynakli`:
  girdide fiyatlı okuması olan en az iki kaynak).
- Sorgu sayıları değişmedi: kaynak kimliği ve stok bilgisi mevcut JOIN'e
  sütun olarak eklendi (kıvılcım 1 sorgu + kimlik; set geçmişi ölçüldü, 6
  SELECT).
- Testler: `tests/test_v1_cok_kaynakli_gecmis.py`,
  `tests/test_v1b_kivilcim_set_gecmisi.py`.

## K83 — Öne çıkan teklifi olmayan Amazon sayfası: "teklif yok", stokta yok yolundan

**Sorun:**

- `hata_html/`'deki 31 Amazon sayfasının 18'inde ürünün öne çıkan teklifi
  (buybox) yoktu: buybox'ta yalnızca "Satın Alma Seçeneklerini Gör"
  (`#buybox-see-all-buying-choices`), fiyat kutuları boş. Ürünün kendi
  fiyatı HTML'in hiçbir yerinde yok: gömülü JSON'daki fiyatların hepsi
  sponsorlu reklamlara (başka ASIN) ait, "Diğer satıcılar" bölümü boş.
  Amazon'un kendi A+ karşılaştırma tablosu bu ürünü "—" ile gösteriyor.
- Bu sayfalar "fiyat-yok" sınıflanıyordu: kırık seçiciyle AYNI etiket.
  Worker hata serisini artırıyor, sonunda KAYNAK_BOZUK uyarısı üretiyordu;
  oysa düzeltilecek bir şey yoktu.

**Karar (yol haritası V5):**

- Kural dosyası anahtarı `teklifsiz_secici` (Amazon:
  `#buybox-see-all-buying-choices`). `Cikarim.teklif_yok` ancak fiyat
  okunamadıysa, sayfa engel/ölü/stokta yok değilse ve seçici sayfadaysa
  True. Fiyat okunan sayfada asla True olmaz: fiyat kazanır.
- Worker `teklif_yok`'u `stok_yok` ile AYNI yoldan işler: başarılı okuma,
  kaynak durumu mevcut `STOKTA_YOK`, fiyatsız `stokta_var=False` satırı,
  hata serisi ve `bozuk_uyarildi` sıfırlanır, host ödüllendirilir, KAYNAK_BOZUK
  yok. Ayırt eden tek şey SEBEP: M1 deneme kaydında ve `tara` ürün
  satırında `teklif-yok`; `hata_sayfalari`/`kaynak_dene --incele` de
  `teklif-yok` yazar. M8 saklamasında `stok_yok` gibi "okunamayan" sayılmaz
  (sayfa sınıflandı, saklanmaz).
- Sponsorlu karusel, "Diğer satıcılar" ya da benzer ürün fiyatı ürün
  fiyatı diye OKUNMAZ.

**Neden:**

- **Ayrı durum kodu açılmadı:** kullanıcı açısından iki durum aynı — ürün
  o an bu kaynaktan alınabilir bir fiyatla satılmıyor. Yeni bir
  `Source.durum` değeri şemaya, API'ye, arayüz rozetlerine, bota ve sağlık
  özetine dokunurdu; davranışta farkı olmayan bir ayrım için bu bedel
  ağır. Teşhis için gereken ayrım (arıza mı, satıcı yok mu) deneme
  sebebinde kalır.
- **Başka satıcı/sponsorlu fiyat okunmuyor:** sponsorlu fiyat BAŞKA bir
  ürünün fiyatıdır; "Diğer satıcılar" fiyatı buybox fiyatı değildir
  (ikinci el, yurt dışı, kargo farkı). İkisi de doğru ürünün geçmişine
  yanlış değer yazar; dip/medyan ve uyarılar ondan kirlenir. Yanlış
  fiyattansa fiyatsız gün iyidir.

**Sonuç:**

- 31 sayfalık korpusta: 18 `teklif-yok`, 10 `engelli` (captcha), 3
  `stok_yok`. Hepsi testli (`tests/test_v5b_engel_teklif_n11.py`).
- `servisler/saglik.py::BASARILI_SEBEPLER` `teklif-yok`u içerir: `cli durum`
  sağlık özeti bu denemeleri başarılı sayar (worker'la aynı tanım).
- Amazon dışındaki sitelerde davranış değişmez: anahtar tanımlı değilse
  `teklif_yok` hiç True olmaz.

## K84 — Tur içi sıra: cezalı host ertelenir, hostu hazır olan ürün önce

**Bağlam:** İlk gerçek `tara --gunluk` turu (4 Aralık 2026, 40 ürün) 534 sn
sürdü; yalnızca 104 sn'si çekimdi. 154 sn cezalı bir hostun kalan cezası
uyunarak beklendi (ceza 180 sn'lik erteleme eşiğinin altına inince), ~276 sn
aynı hosta art arda gelen ürünler arasındaki nezaket aralığında geçti. Ceza
bitiminde yeniden denenen iki host da yine engelledi.

**Karar:**

- **Ceza olağan aralıktan ayrı tutulur** (`HostThrottle._ceza_bitis`). Ceza
  sürdükçe host o turda eşiksiz ertelenir (`ertelenmeli_mi`); ceza bitince
  olağan aralık eskisi gibi uyunarak beklenir. Başarılı okuma ceza bitişini
  kaldırmaz. K8'in devamı: engelleyen mağaza aynı turda ikinci kez denenmez.
- **Tur ürünleri `Tarayici.hazir_olan_sirayla` ile alınır.** Her adımda
  öncelik sırasındaki ilk "hostu hazır" ürün; hiçbiri hazır değilse en kısa
  bekleyen (saf kural `karar.siradaki_urun`; çok kaynaklı üründe bekleme en
  yavaş kaynağınki). Ertelenecek host hazır sayılır: o kaynak uyumadan
  geçilir. Üç döngü de bunu kullanır: zamanlayıcı turu, `tara --gunluk`,
  `tara --set/--izleme`.
- **Öncelik sırasını üreten yerler değişmez** (`taranacak_urunler`,
  `servisler/tarama.py`); onların çıktısı girdidir. `--limit` öncelik
  sırasının ilk N ürününü SEÇER; kural yalnızca o N ürünün sırasını değiştirir.
- **Üreteç uyumaz.** Bekleme seçilen ürünün kaynağında `throttle.bekle` ile
  yapılır; durdurma işareti ve `--sure` eskisi gibi ürünler arasında
  denetlenir, ürün başına kira ve commit birimi aynı kalır.

**Neden:**

- **Statik serpiştirme seçilmedi:** öncelik katmanı korunarak yapılan sabit
  serpiştirme benzetimde 261 sn veriyor, çünkü odak katmanında tek host 5
  ürün taşıyor. Dinamik kural 169 sn veriyor ve sırayı yalnızca bekleme
  varken bozuyor: hostu hazır olan odak ürün hiçbir zaman odak dışı bir
  ürünün arkasında beklemez.
- **Eşzamanlılık seçilmedi:** sınır host başına nezaket aralığı; tek iş
  parçacığı idealin 2–20 sn yakınına geliyor, SQLite tek yazar.

**Sonuç:**

- Benzetimde 534 → ~170 sn (aynı engel durumu). Sahada (5 Aralık 2026,
  37 ürünlük `tara --gunluk`): 145 sn; denemeler arası en uzun boşluk
  154 → 21 sn, engelleyen hosta tur başına tek istek.
- `tara --json` içindeki `urunler` satırları artık tarama sırasıyla gelir
  (seçim sırasıyla değil); alanlar aynı.
- Bilinen sınırlar: host düzeyinde kalıcı bekleme yok (M2 kaynak başına ve
  seri ≥ 3'te başlar). Sıra kararı yalnızca throttle'a bakar; kalıcı engel
  beklemesindeki ya da robots'un yasakladığı kaynağın hostu soğuyorsa ürün
  gereksiz yere arkaya kayabilir (yalnızca sıra etkilenir). Hostlar turun
  başında bir kez okunur.

