/**
 * API sözleşmesi — backend `keepmoney/semalar.py` ile birebir.
 *
 * Elle yazıldı, üretilmedi. Sebep: OpenAPI'den tip üretmek (openapi-typescript)
 * bir adım daha kurulum ve senkron derdi getiriyor; sözleşme bu boyutta elle
 * takip edilebilir. Alan sayısı ikiye katlanırsa üretime geçilir.
 */

export type Sinyal = 'dip' | 'ucuz' | 'pahali'
export type TrendYonu = 'dusuyor' | 'yukseliyor' | 'sabit'
/** T2 — fiyat yok ya da kullanılamıyorsa nedenin kodu (`semalar.FiyatDurumu`).
 *  Gösterilecek metin her zaman sunucudan (`fiyat_durumu_metni`). */
export type FiyatDurumu =
  | 'bekliyor'
  | 'stokta_yok'
  | 'engelli'
  | 'olu'
  | 'hata'
  | 'eski'
  | 'bilinmiyor'
/** T3 — set üyesinin toplama girmeme sebebi (`semalar.DisaridaSebebi`).
 *  Gösterilecek metin her zaman sunucudan (`disarida_metni`). */
export type DisaridaSebebi = 'eski_fiyat' | 'fiyat_yok' | 'satin_alinamaz' | 'duraklatildi'
export type UyariTuru =
  | 'HEDEF'
  | 'YUZDE'
  | 'DIP'
  | 'SAHTE_INDIRIM'
  | 'SET_HEDEF'
  | 'KAYNAK_BOZUK'
  | 'ALIM_SONRASI'

export interface Kullanici {
  id: number
  eposta: string
  telegram_bagli: boolean
  eposta_dogrulandi: boolean
  created_at: string
}

/** `GET /api/sistem/yapilandirma` — kimliksiz, kuruluma ait (kullanıcıya değil). */
export interface SistemYapilandirmasi {
  /** `false` → SMTP yok; sıfırlama/doğrulama bağlantıları e-postayla gitmez. */
  eposta_gonderimi: boolean
}

/** `/api/sistem/ozet` — tarama kapsamı ve fiyat tazeliği (B1). */
export interface SistemOzeti {
  toplam_urun: number
  /** Son 24 saatte başarılı okuması olmayan ürün (kurulum geneli). */
  bayat_urun: number
  /** Kurulumdaki fiyatlı son okumanın zamanı (naive UTC); hiç yoksa null. */
  son_basarili_okuma: string | null
  /** Kullanıcının fiyatı olan ürünlerinden fiyatı `fiyat_eski_gun` günden
   *  eski olanlar. */
  fiyati_eski_urun: number
  /** T1 — hesap özeti; sayılar yalnızca sunucudan (`servisler/ozet.py`). */
  hesap: HesapOzeti
  /** Kontrol noktası 2 — "fiyatı eski" eşiği (gün; `urun.FIYAT_ESKI_GUN`).
   *  "N günden eski" metnindeki N buradan. */
  fiyat_eski_gun: number
  /** Tarayıcı şu an çalışıyor mu (sunucu, nabız); okunamadıysa null. */
  tarayici_calisiyor: boolean | null
}

/**
 * T1 — `servisler/ozet.py::hesap_ozeti`. CLI `durum` ve bot `/durum` aynı
 * sayıları gösterir; arayüz yeniden saymaz. Duraklatılmış, alınmış, fiyatsız
 * ve fiyatı eski izlemeler `liste_toplami`na girmez; `disarida_*` dökümü
 * (öncelik sırasıyla tek neden) `disarida_kalan`ı verir.
 */
export interface HesapOzeti {
  izlenen: number
  aktif: number
  duraklatilmis: number
  alinmis: number
  hedefte: number
  fiyatsiz: number
  fiyati_eski: number
  liste_toplami: number
  toplama_giren: number
  disarida_kalan: number
  disarida_duraklatilmis: number
  disarida_alinmis: number
  disarida_fiyatsiz: number
  disarida_fiyati_eski: number
}

export interface SetGuncelleGirdi {
  ad?: string
  hedef_butce?: number | null
}

export interface Kaynak {
  id: number
  url: string
  host: string
  satici: string | null
  son_fiyat: number | null
  durum: 'OK' | 'ENGELLI' | 'OLU' | 'HATA' | 'BEKLEMEDE' | 'STOKTA_YOK'
  son_kontrol: string | null
  /** Mağazaya gidiş linki — ortaklık etiketi varsa burada. */
  cikis_url: string
  /** true ise kullanıcıya AÇIKÇA "ortaklık bağlantısı" olarak gösterilir. */
  ortaklik: boolean
  /** Toplayıcıda aynı ürünü satan mağaza sayısı (toplayıcı değilse null). */
  satici_sayisi: number | null
  /**
   * Toplayıcıda ikinci en ucuz fiyat. En ucuzdan belirgin yüksekse, o "en
   * ucuz" muhtemelen hatalı girilmiş TEK bir listedir — kullanıcı bunu
   * görmeli, çünkü geçmişi olmayan üründe elimizdeki tek uyarı işareti bu.
   */
  ikinci_fiyat: number | null
  /** 2. fiyatın bu kaynağın en ucuzuna göre farkı (%, bir ondalık). */
  ikinci_fark_yuzde: number | null
  /** Fark %10'u aşıyor: fiyat tek satıcıya bağlı (kural sunucuda). */
  tek_satici_notu: boolean
  /** T4 — 2. fiyat en ucuzun 1,5 katından fazla: "tek satıcı belirgin ucuz"
   *  (kural sunucuda, bot kartıyla aynı). Doğruyken %10 notu ayrıca yazılmaz. */
  tek_satici_belirgin_ucuz: boolean
  // ── F7 — kural sağlığı. Kurallar ve cümleler sunucuda; arayüz yalnızca
  // gösterir. Yalnızca işaret: okuma reddedilmez.
  /** Fiyatın okunduğu yöntem (json-ld | secici | meta | regex); kaynak
   *  OK/BEKLEMEDE değilse ya da bilinmiyorsa null. */
  guven: string | null
  /** İnsan metni ("yapısal veri", "sayfa metni" …). */
  guven_metni: string | null
  /** Yalnızca sayfa metninden okunuyor (regex). */
  guven_zayif: boolean
  /** Okuma yöntemi iki ardışık okumada referansın altına düştü. */
  guven_dustu: boolean
  /** Düşüş varken önceki yöntem, yoksa null. */
  guven_referans: string | null
  /** Sayfadaki ad iki ardışık okumada referanstan farklı. */
  urun_degismis_olabilir: boolean
  baslik_referans: string | null
  son_baslik: string | null
  /** "Kontrol ettim, işareti kaldır" gösterilir. */
  onaylanabilir: boolean
  /** Kaynağın tek sağlık cümlesi; yoksa null. */
  saglik_notu: string | null
}

/**
 * Toplayıcı aramasından çıkan aday. Sunucuda HİÇBİR ŞEYE yazılmaz —
 * kullanıcı seçene kadar sistem bağ kurmaz. Otomatik eşleştirme yok:
 * benzer adlı iki ürünün fiyatını karıştırmak, grafiğe işleyen ve geri
 * alınamayan bir veri hatası olurdu.
 */
export interface KaynakOnerisi {
  ad: string
  url: string
}

export interface FiyatNoktasi {
  gun: string
  // BACKLOG B4 — `null` = o gün stokta yoktu (`stokta: false` ile birlikte
  // gelir); grafik çizgiyi bu noktada keser.
  fiyat: number | null
  stokta: boolean
  /** T4 — o günün fiyatının ürünün canlı bağlamındaki medyana göre farkı
   *  (%, sunucuda hesaplanır); bağlam/fiyat yoksa null. */
  medyan_farki_yuzde: number | null
}

/** "Bu iyi bir fiyat mı?" — ürünün kalbi. */
export interface Baglam {
  sinyal: Sinyal
  emoji: string
  /** Kullanıcıya gösterilecek insan cümlesi. Backend üretir — tek kaynak. */
  yorum: string
  dip90: number
  medyan90: number
  yuzdelik: number
  tum_zamanlar_dibi: number
  tum_zamanlar_dibi_tarih: string
  /** "Kaç gündür bu kadar ucuz değildi" — 0 = rekor değil. */
  en_dusuk_gun: number
  gun_sayisi: number
  sahte_indirim: boolean
  trend_yonu: TrendYonu
  iyi_firsat: boolean
}

export interface UrunOzet {
  id: number
  ad: string
  kategori: string | null
  guncel_fiyat: number | null
  guncel_satici: string | null
  puan: number | null
  yorum_sayisi: number | null
  son_kontrol: string | null
  /**
   * BACKLOG A4: worker'ın her taramada hesaplayıp attığı bağlam artık
   * saklanıyor — kart, ürüne tıklamadan bu beşini gösterebilir. `null`
   * ikisinden biri demek: geçmiş `gecmis_gun < 7` (A7'nin "biriktiriliyor"
   * hâli) ya da ürün hiç taranmadı. `UrunDetay.baglam` (canlı hesap) bunun
   * yerini TUTMAZ — kart bu saklanan değeri, detay sayfası anlık hesabı
   * gösterir; ikisi arasında bir tarama turu kadar fark olabilir.
   */
  sinyal: Sinyal | null
  dip90: number | null
  medyan90: number | null
  yuzdelik: number | null
  gecmis_gun: number | null
  /**
   * B1 — fiyatın GERÇEK yaşı: fiyatlı son okumanın zamanı (naive UTC).
   * `son_kontrol` fiyat okunmasa da yenilenir; bu alan yenilenmez.
   */
  fiyat_ts: string | null
  /**
   * "N gün önceki fiyat" metnindeki N: fiyatın okunduğu andan bu yana geçen
   * tam 24 saatlik dilim sayısı; 24 saatten yeniyse null (T2). Arayüz kuralı yeniden HESAPLAMAZ; metni
   * `fiyat_yasi_metni`nden gösterir.
   */
  fiyat_bayat_gun: number | null
  /** T2 — "N gün önceki fiyat" metni (sunucuda kurulur, aynen gösterilir). */
  fiyat_yasi_metni: string | null
  /** F3 — fiyatlı son okuma `FIYAT_ESKI_GUN` günden eski mi; null: yaş hesaplanmadı. */
  fiyat_eski: boolean | null
  /** T2 — fiyat yok ya da kullanılamıyorsa nedeni; kullanılabilirse null. */
  fiyat_durumu: FiyatDurumu | null
  fiyat_durumu_metni: string | null
  // ── T4 — kurallar sunucuda (`servisler/urun.py::ozet_alanlarini_yaz`);
  // arayüz yalnızca gösterir, yeniden hesaplamaz.
  /** Güncel fiyatın 90 günlük medyana göre farkı (%, yuvarlanmamış); fiyat
   *  ya da medyan yoksa (ya da medyan 0) null. */
  medyan_farki_yuzde: number | null
  /** Yüzde düşüş uyarısı için yeterli okuma günü var mı. */
  yuzde_uyarisi_kullanilabilir: boolean
  /** Yüzde düşüş uyarısının eşiğine kalan gün; gün sayısı bilinmiyorsa null. */
  yuzde_uyarisi_kalan_gun: number | null
  /** Fırsatlar listesinin varsayılan eşiğine kalan gün; null: hesaplanmadı. */
  firsat_icin_kalan_gun: number | null
}

/** BACKLOG B2 — geçmişin kaynak bazında bölünmüş hâli. Tek kaynaklı
 *  üründe boş dizi döner (bkz. `UrunDetay.seriler`). */
export interface KaynakSerisi {
  kaynak_id: number
  host: string
  noktalar: FiyatNoktasi[]
}

export interface UrunDetay extends UrunOzet {
  kaynaklar: Kaynak[]
  gecmis: FiyatNoktasi[]
  // BACKLOG B2/B3 — mağaza başına ayrı çizgi için. `gecmis` KALIYOR:
  // kıvılcım ve varsayılan (birleşik) görünüm onu kullanmaya devam ediyor.
  seriler: KaynakSerisi[]
  baglam: Baglam | null
  /** F7 — güncel fiyatı veren kaynağın sağlık cümlesi; yoksa null. */
  saglik_notu: string | null
}

export interface Izleme {
  id: number
  hedef_fiyat: number | null
  acil_fiyat: number | null
  aktif: boolean
  kilitli: boolean
  kilitli_fiyat: number | null
  sustur_bitis: string | null
  // Bir ürün BİRDEN ÇOK sette olabilir.
  set_idler: number[]
  // BACKLOG E1/E3 — hedef_fiyat ile BİRLİKTE kurulabilir (worker.py'nin
  // öncelik sırası: acil → hedef → yüzde → dip, ikisi birbirini
  // dışlamaz). `yeniden_kur_gun`: `null` = varsayılan (sunucuda), `0` = "hiç".
  dusus_yuzdesi: number | null
  yeniden_kur_gun: number | null
  /** Kontrol noktası 2 — ETKİN yeniden kurma süresi (gün; 0 = "hiç"):
   *  `yeniden_kur_gun` varsa o, yoksa sunucudaki varsayılan
   *  (`analiz.yeniden_kur_etkin_gun`). Arayüz varsayılanı tutmaz. */
  yeniden_kur_etkin_gun: number
  // BACKLOG E4 — arayüzün "N gün sonra yeniden uyarır" hesabı için. Salt
  // okunur: PATCH'te YOK, yalnızca `yeniden_kur: true` komutuyla sıfırlanır.
  son_bildirim_ts: string | null
  // F3 — "hedefte" kararı SUNUCUDA (`servisler/izleme.py::hedef_durumu`):
  // hedef var, fiyat var, fiyat ≤ hedef VE fiyat eski değil (`urun.FIYAT_ESKI_GUN`). Arayüz
  // kendi karşılaştırmasını yapmaz.
  hedefte: boolean
  // Fiyat hedefin altında ama eski olduğu için hedefte sayılmadı.
  eski_fiyatla_hedef_alti: boolean
  /** E1 — "Aldım" zamanı (naive UTC); kilitsizken ve E1'den önce
   *  kilitlenenlerde null. Yalnızca `aldim`/`vazgec` yazar. */
  kilit_ts: string | null
  // F5 — elle girilen ek maliyet (kargo vb.); yoksa null.
  ek_maliyet: number | null
  // Ürün fiyatı + ek maliyet (sunucu, `izleme.etkin_fiyat`) — hedef/acil
  // kararı ve "hedefe kalan" bununla. Fiyat yoksa null.
  etkin_fiyat: number | null
  /** Bulgu 6 — gösterilecek fiyat durumu metni (sunucu,
   *  `servisler/izleme.py::fiyat_durumu_gosterim`): hedef satırı zaten
   *  "fiyat eski" diyorsa null, aksi hâlde `urun.fiyat_durumu_metni`.
   *  Arayüz aynen gösterir, kendisi bastırmaz. */
  fiyat_durumu_gosterim: string | null
  /** Kontrol noktası 2 — "fiyat eski" rozetinin açıklaması, eşik sayısıyla
   *  (sunucu, `servisler/izleme.py::eski_fiyat_aciklamasi`); hedef satırı
   *  "fiyat eski" demiyorsa null. Arayüz eşiği kendisi yazmaz. */
  eski_fiyat_aciklamasi: string | null
  urun: UrunOzet
}

export interface IzlemeDetay extends Omit<Izleme, 'urun'> {
  urun: UrunDetay
  /** Alım sonrası "ödediğinin altına indi" penceresinin sonu; o uyarı artık
   * gelemiyorsa (kilitsiz, duraklatılmış, susturulmuş, süre dolmuş) `null`.
   * Kural sunucuda: `servisler/izleme.py::alim_sonrasi_bitisi`. */
  alim_sonrasi_bitis: string | null
}

export interface SetUyesi {
  izleme_id: number
  ad: string
  /** F5 — kilitsiz üyede ek maliyet dahil (etkin) fiyat; kilitlide ödenen. */
  fiyat: number | null
  /** `fiyat`a eklenmiş ek maliyet; kilitli üyede null. */
  ek_maliyet: number | null
  kilitli: boolean
  // BACKLOG F1 — üye satırına sinyal rozeti (A6).
  sinyal: Sinyal | null
  yuzdelik: number | null
  gecmis_gun: number | null
  // BACKLOG F4 — şablon kontrol listesi bununla eşleştirir.
  kategori: string | null
  // T3 — `fiyat` görünse de toplama sayılmayabilir; karar ve metin sunucuda
  // (`servisler/setler.py::uye_fiyati`). Giren üyede sebep ve metin null.
  toplama_girer: boolean
  disarida_sebebi: DisaridaSebebi | null
  disarida_metni: string | null
}

export interface KmSet {
  id: number
  ad: string
  hedef_butce: number | null
  // BACKLOG F4 — `SABLONLAR`daki bir anahtarla eşleşmiyorsa (ya da null'sa)
  // şablonsuz set gibi davranılır.
  sablon: string | null
  toplam: number
  eksik_uye: number
  /** Bulgu 4 — başlığın toplama girmeyen üye özeti (sunucu,
   *  `servisler/setler.py::disarida_ozeti`); eksik yoksa null. Arayüz
   *  aynen gösterir, kendisi saymaz. */
  disarida_ozeti: string | null
  hedefte: boolean
  uye_sayisi: number
  uyeler: SetUyesi[]
}

/**
 * BACKLOG F2 — set toplamının bir günkü değeri.
 * `eksik=true` ⟺ `toplam=null`: bir üyenin o gün fiyatı bilinmiyor, kısmi
 * toplam yerine grafikte KESİK bırakılır (bkz. `SetGecmisGrafigi`).
 */
export interface SetGecmisNoktasi {
  gun: string
  toplam: number | null
  eksik: boolean
}

/**
 * B3 — karşılaştırma tablosunun bir adayı (`GET /setler/{id}/karsilastir`).
 * Alanların hepsi sunucuda hesaplanır (`servisler/setler.py::karsilastir`);
 * arayüz yalnızca biçimler. `fiyat === null` iken `fiyat_yok_sebebi` kaynak
 * durum kodudur; gösterilecek metin `fiyat_durumu_metni` (T2, sunucudan).
 */
export interface KarsilastirmaSatiri {
  izleme_id: number
  urun_id: number | null
  ad: string
  kategori: string | null
  kilitli: boolean
  aktif: boolean
  fiyat: number | null
  // F5 — sıra ve hedefe uzaklık bununla (ek maliyet dahil; kilitlide
  // ödenen). `fiyat` mağaza fiyatı kalır (pazar alanlarıyla aynı birim).
  etkin_fiyat: number | null
  ek_maliyet: number | null
  toplama_girer: boolean
  // T3 / K79 — toplama girmeyen satırda neden; `hedefte` bundan etkilenmez,
  // sebep onun yanında gösterilir. Metin sunucudan.
  disarida_sebebi: DisaridaSebebi | null
  disarida_metni: string | null
  satici: string | null
  kaynak_durumu: string | null
  fiyat_yok_sebebi: string | null
  fiyat_durumu: FiyatDurumu | null
  fiyat_durumu_metni: string | null
  satici_sayisi: number | null
  ikinci_fiyat: number | null
  /** 2. satıcının en ucuza göre farkı (%, bir ondalık). */
  ikinci_fark_yuzde: number | null
  /** Fark %10'u aşıyor: fiyat tek satıcıya bağlı (kural sunucuda). */
  tek_satici_notu: boolean
  hedef_fiyat: number | null
  /** fiyat − hedef (bilgi; "hedefte" kararı `hedefte` alanında). */
  hedefe_uzaklik_tl: number | null
  hedefe_uzaklik_yuzde: number | null
  // F3 — karar sunucuda: kilitsiz üyede fiyat ≤ hedef VE fiyat eski (`FIYAT_ESKI_GUN`)
  // değil; kilitli üyede ödenen ≤ hedef. Eski fiyatla hedef altıysa
  // `eski_fiyatla_hedef_alti`.
  hedefte: boolean
  eski_fiyatla_hedef_alti: boolean
  fiyat_ts: string | null
  fiyat_bayat_gun: number | null
  fiyat_yasi_metni: string | null
  son_kontrol: string | null
  puan: number | null
  yorum_sayisi: number | null
  sinyal: Sinyal | null
  yuzdelik: number | null
  gecmis_gun: number | null
}

/** B3 — `uyeler` sunucunun sırasıyla: fiyatlılar artan, fiyatsızlar sonda. */
export interface SetKarsilastirma {
  id: number
  ad: string
  hedef_butce: number | null
  uye_sayisi: number
  uyeler: KarsilastirmaSatiri[]
}

/** Toplu üyelik sonucu — KISMİ BAŞARI taşır: eklenenler ve sebepleriyle
 *  atlananlar. "Bir şeyler oldu" demek yerine hangi ürünün neden alınmadığı
 *  söylenir. */
export interface UyelikSonucu {
  eklendi: number[]
  atlandi: { id: number; sebep: string }[]
}

export interface Uyari {
  id: number
  tur: UyariTuru
  baslik: string
  mesaj: string
  okundu: boolean
  created_at: string
  watch_id: number | null
  // BACKLOG G3 — "Mağazaya git": o an en ucuz kaynağın çıkış linki, sunucuda
  // hesaplanır (bkz. keepmoney/servisler/urun.py::en_ucuz_magaza_url).
  // İzleme silinmişse ya da okunabilir kaynak yoksa `null`.
  magaza_url: string | null
}

export interface IzlemeEkleGirdi {
  url: string
  hedef_fiyat?: number | null
  acil_fiyat?: number | null
  set_idler?: number[] | null
}

/** E1 — `POST /izlemeler/{id}/aldim` gövdesi; `fiyat` yoksa güncel fiyat. */
export interface AldimGirdi {
  fiyat?: number
}

export interface IzlemeGuncelleGirdi {
  hedef_fiyat?: number | null
  acil_fiyat?: number | null
  aktif?: boolean
  kilitli?: boolean
  kilitli_fiyat?: number | null
  set_idler?: number[] | null
  sustur_gun?: number | null
  dusus_yuzdesi?: number | null
  yeniden_kur_gun?: number | null
  // F5 — açık null kaldırır; 0 sunucuda reddedilir.
  ek_maliyet?: number | null
  // BACKLOG E4 — "tek tıkla şimdi yeniden kur" komutu, sütun değil.
  yeniden_kur?: boolean
}
