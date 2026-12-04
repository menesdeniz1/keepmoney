# Kontrol noktası 2: yüzde görünen sayının kaynağı

**Tarih:** 4 Aralık 2026 · **Dayanak:** `YOL_HARITASI.md` §6.2 ("Aşama 3
bittiğinde: Bir yüzde görünen her sayının servis kaynağı tek mi?").

**Kapsam:** `arayuz/src` (testler hariç, 72 dosya), `keepmoney/bot/`
(5 dosya), `keepmoney/cli.py`. Aranan: yüzün kendisinin hesapladığı sayı ya da
verdiği iş kuralı kararı, sunucudaki bir sabitin ya da kuralın kopyası (toplama,
sayma, yüzde, fark; gün/yüzde/oran eşikleri; sabit sayılı kullanıcı metinleri;
süzme/sıralamaya gömülü kural). Yöntem: sayı, eşik ve aritmetik için grep,
ardından isabetlerin elle okunması.

**Kararlar:** *tek kaynak* (sayı ya da karar sunucudan geliyor) ·
*kopya→düzeltildi* · *kopya→bırakıldı* (gerekçe ve öneriyle) · *kopya değil*
(salt biçim, gösterim tercihi ya da sunucu alanına göre süzme/sayma).

## Tablo

| Yer | Ne gösteriyor | Kaynak | Karar |
|---|---|---|---|
| `arayuz/src/yardimcilar/tazelik.ts:28` | "N ürünün fiyatı **7** günden eski" | `SistemOzeti.fiyat_eski_gun` ← `urun.FIYAT_ESKI_GUN` | kopya→düzeltildi |
| `arayuz/src/yardimcilar/bicim.ts` (eski `ESKI_FIYAT_ACIKLAMASI`), kullanan yerler `IzlemeKarti.tsx:111`, `IzlemeTablosu.tsx:165`, `IzlemeDetay.tsx:120` | "Fiyat **7** günden eski: …" rozet açıklaması (title) | `Izleme.eski_fiyat_aciklamasi` ← `izleme.eski_fiyat_aciklamasi` (`FIYAT_ESKI_GUN`) | kopya→düzeltildi |
| `arayuz/src/bilesenler/FiyatGrafigi.tsx:154` | "… ilk taramalar sürüyor": tarayıcının çalıştığını bilmeden söylüyordu | `SistemOzeti.tarayici_calisiyor` ← `tarama.tarayici_durumu` (nabız) | kopya→düzeltildi (yanlış iddia) |
| `keepmoney/cli.py` `tara --gunluk` yardımı | "en az **30** dk arayla yeniden okunur" | `tarama.TEYIT_ARASI` | kopya→düzeltildi |
| `keepmoney/bot/kartlar.py:85` `baglama_basarisiz` | "bağlantılar **10** dakika geçerlidir" | `ayarlar.telegram_baglama_omru_dk` (bağlantıyı üreten servisle aynı ayar) | kopya→düzeltildi |
| `arayuz/src/yardimcilar/uyariKurulumu.ts` (eski `YENIDEN_KUR_VARSAYILAN = 7`; form başlangıcı, özet cümlesi "N gün susar") | Yeniden kurma varsayılanı | `Izleme.yeniden_kur_etkin_gun` ← `izleme.yeniden_kur_etkin_gun` ← `analiz.yeniden_kur_etkin_gun` / `analiz.YENIDEN_KUR_VARSAYILAN_GUN` | kopya→düzeltildi: sabit saf `analiz.py`'ye taşındı (servisten `uyari_uretimi`'ni içe aktarmak döngüsel içe aktarma veriyordu); `uyari_uretimi` freni aynı yardımcıyı kullanıyor, eski adı içe aktarılabilir kaldı |
| `arayuz/src/yardimcilar/yenidenKurma.ts` | "N gün sonra yeniden uyarır" (son bildirim + gün − şimdi) | Gün sayısı `Izleme.yeniden_kur_etkin_gun` (sunucu); kalan gün arayüzde | kopya→düzeltildi (sayı): varsayılan artık sunucudan. Kalan günün kendisi hâlâ arayüzde hesaplanıyor (son bildirim + etkin gün − şimdi). Bu bir sabit kopyası değil, saat farkı hesabı. **Öneri:** gerekirse `yeniden_uyari_ts` alanı |
| `arayuz/src/yardimcilar/uyariKurulumu.ts:40` `yuzdeOnizlemesi` | "yaklaşık ₺X ve altı" (medyan × (1 − %/100)) | `uyari_uretimi` YÜZDE eşiğinin formül kopyası | kopya→bırakıldı: henüz kaydedilmemiş girdinin canlı önizlemesi, sunucuda karşılık gelen bir uç yok. **Öneri:** formül saf alan katmanında; gerekirse önizleme ucu |
| `arayuz/src/yardimcilar/tazelik.ts:13` `TAZELIK_UYARI_MS` (24 saat) | Tazelik satırının uyarı tonu | Yalnız arayüzde; sunucuda "sistem bayat" kararı yok (`BAYATLIK_SAAT` başka kavram: ürün başına) | kopya→bırakıldı: salt ton (renk), metin değişmiyor; düzeltmek yeni sunucu kuralı yazmak demek. **Öneri:** `SistemOzeti.tazelik_uyarisi` |
| `arayuz/src/yardimcilar/karsilastirma.ts:29` ve `cli.py` `_karsilastirma_satiri` | "2. satıcı %N pahalı", yuvarlanmış fark ≥ 1 ise | İki yüzde aynı eşik, serviste yok | kopya→bırakıldı: iki yüz kendi arasında tutarlı ama kural yüzlerde. **Öneri:** `karsilastir` satırına hazır metin alanı |
| `arayuz/src/yardimcilar/setButcesi.ts:29` `butceDurumu` | "bütçeyi ₺X (%N) aşıyor", eksik ya da boşsa nötr | `toplam`, `hedef_butce`, `eksik_uye` (sunucu); aşım kararı ve yüzdesi arayüzde | kopya→bırakıldı: girdiler sunucudan, "eksikken karar yok" ilkesi `setler.ozet` ile aynı. **Öneri:** set yanıtına `butce_farki`/`butce_farki_yuzde` |
| `arayuz/src/yardimcilar/kivilcimDegisim.ts:14`, `ustKutucuklar.ts:39,76` | Kartta % değişim; "bugün M fiyat değişti"; "son 30 günde en büyük düşüş" | Kıvılcım dizisi (sunucu), hesap arayüzde | kopya→bırakıldı: sunucuda karşılığı olan bir kural yok, kopya değil ama hesap yüzde. **Öneri:** ileride kıvılcım ucuna özet alanları |
| `arayuz/src/yardimcilar/bicim.ts:106`, `siralama.ts:108`, `cli.py` `k_ek_maliyet` | "hedefe ₺X kaldı" (etkin fiyat − hedef) | İki sunucu alanının farkı | kopya→bırakıldı: eşik ya da sabit yok, karar (`hedefte`) sunucudan. **Öneri:** gerekirse `hedefe_kalan` alanı (karşılaştırmadaki `hedefe_uzaklik_tl` gibi) |
| `arayuz/src/yardimcilar/kaynakDurumu.ts:52` `enUcuzAdayiSec` | "en ucuz" rozeti ve kalın çizgi | Kaynak `durum` ve `son_fiyat` (sunucu) | kopya→bırakıldı: sunucuda "en ucuz kaynak" alanı yok, tek arayüz tanımı. **Öneri:** ürün detayına `en_ucuz_kaynak_id` |
| `arayuz/src/yardimcilar/kaynakDurumu.ts:13` `DURUM_METNI`, `karsilastirma.ts:33` `ESKI_FIYAT_HEDEF_METNI` | Durum/neden metinleri | `urun.FIYAT_DURUMU_METNI` ve CLI'daki cümlelerle aynı sözcükler | kopya→bırakıldı: sayı ya da karar değil, metin eşlemesi; kapsam dışı |
| `SinyalRozeti.tsx:22`, `YorumKarti.tsx:72`, `UyariKurulumu.tsx:240`, `uyariKurulumu.ts:88,94` | "**90** günün dibi", "90 günlük medyan" | Analiz penceresi; API alan adlarında sabit (`dip90`, `medyan90`) | kopya→bırakıldı: pencere değişirse alan adları da değişir. **Öneri:** o gün `pencere_gun` alanı |
| `UstKutucuklar.tsx` / `ustKutucuklar.ts:8` `dipteKacUrun`, `Panel.tsx:132` | "N ürün dipte", "N ürün için geçmiş biriktiriliyor" | `urun.sinyal` (sunucu) | kopya değil: sunucu alanına göre sayma |
| `Panel.tsx:137`, `firsatlarBosDurum.ts:44` | "en ileride N gün", "~N gün içinde" | `gecmis_gun`, `firsat_icin_kalan_gun` (sunucu) | kopya değil: sunucu alanlarının en büyüğü / en küçüğü |
| `HesapOzetiKutusu.tsx`, bot `/durum`, CLI `durum` | İzlenen, hedefte, liste toplamı, dışarıda kalanlar | `ozet.hesap_ozeti` | tek kaynak |
| CLI `durum` "Fiyatı N günden eski ürün" | Eşik | `urun.FIYAT_ESKI_GUN` | tek kaynak |
| Yüzde uyarısı / fırsat kalan gün, medyan farkı, tek satıcı notları (T4) | Eşik ve yüzdeler | `UrunOzet`/`Kaynak` alanları | tek kaynak |
| Fiyat yaşı ve durum metinleri, set toplamı ve dışarıda özeti, alım sonrası bitiş (T2, T3, E1) | Metin ve tarih | Servis alanları | tek kaynak |
| `siralama.ts:108` (hedefe yakınlık, eski fiyat 0 sayılır), `suzme.ts:68` (okunamayan = fiyat yok) | Sıralama ve süzme | `hedefte`, `guncel_fiyat` (sunucu) | kopya değil: sunucu alanına göre sıralama/süzme |
| `Setler.tsx:135` | Bütçe çubuğunun doluluğu | `toplam / hedef_butce` | kopya değil: salt çubuk genişliği |
| `uyariKurulumu.ts:19` (3/7/30/hiç), bot `%15`, `%3/5/10` hedef kısayolları, "7 gün sustur" | Düğme ve seçenekler | Kullanıcının seçtiği parametre | kopya değil: gösterim tercihi |
| `grafikAraligi.ts` aralıklar ve varsayılan 90g, `uyariGruplama.ts:38` (bugün / bu hafta) | Grafik aralığı, gruplama | Gösterim | kopya değil: gösterim tercihi |
| bot `kartlar.py` `GECIKME_SOYLE_SAAT`, Telegram sınırları, `cli.py` biçim | Gecikme öneki, mesaj bölme, yuvarlama | Yüzün kendi biçimi | kopya değil: biçim |

## Değişikliklerin sunucu tarafı

- `/api/sistem/ozet`: iki yeni alan, `fiyat_eski_gun` ve `tarayici_calisiyor`
  (`bool | null`). Tarayıcı durumu okunamazsa uç düşmez, alan `null` gelir
  (`ozet.tarayici_calisiyor_mu`). Uca **+2 SELECT** eklendi (son nabız, son
  tur); izleme sayısından bağımsız.
- İzleme yanıtı (liste, detay, PATCH ve CLI `liste`/`detay --json`): yeni alan
  `eski_fiyat_aciklamasi`. Bellekte üretiliyor, liste ucunun sorgu sayısı
  değişmedi.
- İzleme yanıtı (liste, detay, PATCH ve CLI `liste`/`detay --json`): yeni
  alan `yeniden_kur_etkin_gun`. Kendi ayarı varsa o, yoksa
  `analiz.YENIDEN_KUR_VARSAYILAN_GUN`. Bellekte üretiliyor, liste ucunun
  sorgu sayısı değişmedi.
- Koruma: `tests/test_t4_arayuz_kurallari.py`, `arayuz/src` içinde
  "N günden eski" metni, `YENIDEN_KUR_VARSAYILAN` ve
  `yeniden_kur_gun ??` geri dönüşü kalmadığını tarıyor.

## Sonuç

Panel, kart, detay, CLI ve botta görünen eşik ve süre sabitleri artık
sunucudan geliyor; bilinen kopyaların hepsi düzeltildi. Kalan yüz
hesapları, gerekçeleri ve önerileriyle yukarıdaki tabloda.
