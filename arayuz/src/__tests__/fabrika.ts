/**
 * Test fikstür fabrikası (Yol Haritası 2, G6) — API yanıt tiplerinin
 * (`api/tipler.ts`) TEK tam kurulum yeri.
 *
 * Her fabrika bütün alanları varsayılanla doldurur; test yalnızca konusu
 * olan alanları `Partial<…>` ile ezer. Sunucuya yeni bir yanıt alanı
 * eklendiğinde fikstür güncellemesi YALNIZCA bu dosyada yapılır — test
 * dosyalarında tam nesne literali yazılmaz.
 *
 * Varsayılanlar bilerek nötr: kimlikler 1, sayılar/metinler `null`, işaretler
 * `false` (yalnızca `aktif: true`, `durum: 'OK'`). Bir test belirli bir değere
 * dayanıyorsa (ör. "fiyat 1000", "ürün adı Kulaklık") onu kendi dosyasında
 * açıkça ezer.
 *
 * İki türetme var, ikisi de sunucunun sözleşmesini taklit eder:
 *   • `izleme().id` verilmezse `urun.id` olur (testler çoğunlukla tek ürün
 *     başına tek izleme kurar),
 *   • `izleme().etkin_fiyat` verilmezse `urun.guncel_fiyat` olur (ek maliyet
 *     yokken sunucunun `izleme.etkin_fiyat`ı budur; ek maliyetli test
 *     `etkin_fiyat`ı kendisi verir).
 *
 * Sözleşmenin sunucu tarafı `tests/test_arayuz_sozlesmesi.py`de bekçide.
 */
import type {
  Baglam,
  FiyatNoktasi,
  HesapOzeti,
  Izleme,
  IzlemeDetay,
  KarsilastirmaSatiri,
  Kaynak,
  KaynakOnerisi,
  KaynakSerisi,
  KmSet,
  Kullanici,
  SetGecmisNoktasi,
  SetKarsilastirma,
  SetUyesi,
  SistemOzeti,
  SistemYapilandirmasi,
  UrunDetay,
  UrunOzet,
  Uyari,
  UyelikSonucu,
} from '../api/tipler'

export function urunOzet(ek: Partial<UrunOzet> = {}): UrunOzet {
  return {
    id: 1,
    ad: 'Ürün',
    kategori: null,
    guncel_fiyat: null,
    guncel_satici: null,
    puan: null,
    yorum_sayisi: null,
    son_kontrol: null,
    sinyal: null,
    dip90: null,
    medyan90: null,
    yuzdelik: null,
    gecmis_gun: null,
    fiyat_ts: null,
    fiyat_bayat_gun: null,
    fiyat_yasi_metni: null,
    fiyat_eski: false,
    fiyat_durumu: null,
    fiyat_durumu_metni: null,
    medyan_farki_yuzde: null,
    yuzde_uyarisi_kullanilabilir: false,
    yuzde_uyarisi_kalan_gun: null,
    firsat_icin_kalan_gun: null,
    ...ek,
  }
}

export function urunDetay(ek: Partial<UrunDetay> = {}): UrunDetay {
  return {
    ...urunOzet(),
    kaynaklar: [],
    gecmis: [],
    seriler: [],
    baglam: null,
    saglik_notu: null,
    ...ek,
  }
}

/** `Izleme` ile `IzlemeDetay`in ortak (ürün dışı) alanları — tek yerde. */
function izlemeAlanlari(urun: UrunOzet): Omit<Izleme, 'urun'> {
  return {
    id: urun.id,
    hedef_fiyat: null,
    acil_fiyat: null,
    aktif: true,
    kilitli: false,
    kilitli_fiyat: null,
    sustur_bitis: null,
    set_idler: [],
    dusus_yuzdesi: null,
    yeniden_kur_gun: null,
    // Sunucunun bugünkü varsayılanı (`yeniden_kur_gun` null iken etkin gün);
    // süreye bakan test kendisi ezer.
    yeniden_kur_etkin_gun: 7,
    son_bildirim_ts: null,
    hedefte: false,
    eski_fiyatla_hedef_alti: false,
    kilit_ts: null,
    ek_maliyet: null,
    etkin_fiyat: urun.guncel_fiyat,
    fiyat_durumu_gosterim: null,
    eski_fiyat_aciklamasi: null,
  }
}

export function izleme(ek: Partial<Izleme> = {}): Izleme {
  const urun = ek.urun ?? urunOzet()
  return { ...izlemeAlanlari(urun), urun, ...ek }
}

export function izlemeDetay(ek: Partial<IzlemeDetay> = {}): IzlemeDetay {
  const urun = ek.urun ?? urunDetay()
  return { ...izlemeAlanlari(urun), alim_sonrasi_bitis: null, urun, ...ek }
}

export function kaynak(ek: Partial<Kaynak> = {}): Kaynak {
  return {
    id: 1,
    url: 'https://magaza.com/u',
    host: 'magaza.com',
    satici: null,
    son_fiyat: null,
    durum: 'OK',
    son_kontrol: null,
    cikis_url: 'https://magaza.com/u',
    ortaklik: false,
    satici_sayisi: null,
    ikinci_fiyat: null,
    ikinci_fark_yuzde: null,
    tek_satici_notu: false,
    tek_satici_belirgin_ucuz: false,
    guven: null,
    guven_metni: null,
    guven_zayif: false,
    guven_dustu: false,
    guven_referans: null,
    urun_degismis_olabilir: false,
    baslik_referans: null,
    son_baslik: null,
    onaylanabilir: false,
    saglik_notu: null,
    ...ek,
  }
}

export function kaynakOnerisi(ek: Partial<KaynakOnerisi> = {}): KaynakOnerisi {
  return { ad: 'Ürün', url: 'https://magaza.com/u', ...ek }
}

export function fiyatNoktasi(ek: Partial<FiyatNoktasi> = {}): FiyatNoktasi {
  return { gun: '2026-01-01', fiyat: null, stokta: true, medyan_farki_yuzde: null, ...ek }
}

export function kaynakSerisi(ek: Partial<KaynakSerisi> = {}): KaynakSerisi {
  return { kaynak_id: 1, host: 'magaza.com', noktalar: [], ...ek }
}

export function baglam(ek: Partial<Baglam> = {}): Baglam {
  return {
    sinyal: 'ucuz',
    emoji: '',
    yorum: '',
    dip90: 0,
    medyan90: 0,
    yuzdelik: 0,
    tum_zamanlar_dibi: 0,
    tum_zamanlar_dibi_tarih: '2026-01-01',
    en_dusuk_gun: 0,
    gun_sayisi: 0,
    sahte_indirim: false,
    trend_yonu: 'sabit',
    iyi_firsat: false,
    ...ek,
  }
}

export function setUyesi(ek: Partial<SetUyesi> = {}): SetUyesi {
  return {
    izleme_id: 1,
    ad: 'Ürün',
    fiyat: null,
    ek_maliyet: null,
    kilitli: false,
    sinyal: null,
    yuzdelik: null,
    gecmis_gun: null,
    kategori: null,
    toplama_girer: true,
    disarida_sebebi: null,
    disarida_metni: null,
    ...ek,
  }
}

export function kmSet(ek: Partial<KmSet> = {}): KmSet {
  return {
    id: 1,
    ad: 'Set',
    hedef_butce: null,
    sablon: null,
    toplam: 0,
    eksik_uye: 0,
    disarida_ozeti: null,
    hedefte: false,
    uye_sayisi: 0,
    uyeler: [],
    ...ek,
  }
}

export function setGecmisNoktasi(ek: Partial<SetGecmisNoktasi> = {}): SetGecmisNoktasi {
  return { gun: '2026-01-01', toplam: null, eksik: false, ...ek }
}

export function karsilastirmaSatiri(ek: Partial<KarsilastirmaSatiri> = {}): KarsilastirmaSatiri {
  return {
    izleme_id: 1,
    urun_id: 1,
    ad: 'Ürün',
    kategori: null,
    kilitli: false,
    aktif: true,
    fiyat: null,
    etkin_fiyat: null,
    ek_maliyet: null,
    toplama_girer: false,
    disarida_sebebi: null,
    disarida_metni: null,
    satici: null,
    kaynak_durumu: null,
    fiyat_yok_sebebi: null,
    fiyat_durumu: null,
    fiyat_durumu_metni: null,
    satici_sayisi: null,
    ikinci_fiyat: null,
    ikinci_fark_yuzde: null,
    tek_satici_notu: false,
    hedef_fiyat: null,
    hedefe_uzaklik_tl: null,
    hedefe_uzaklik_yuzde: null,
    hedefte: false,
    eski_fiyatla_hedef_alti: false,
    fiyat_ts: null,
    fiyat_bayat_gun: null,
    fiyat_yasi_metni: null,
    son_kontrol: null,
    puan: null,
    yorum_sayisi: null,
    sinyal: null,
    yuzdelik: null,
    gecmis_gun: null,
    ...ek,
  }
}

export function setKarsilastirma(ek: Partial<SetKarsilastirma> = {}): SetKarsilastirma {
  return { id: 1, ad: 'Set', hedef_butce: null, uye_sayisi: 0, uyeler: [], ...ek }
}

export function uyelikSonucu(ek: Partial<UyelikSonucu> = {}): UyelikSonucu {
  return { eklendi: [], atlandi: [], ...ek }
}

export function uyari(ek: Partial<Uyari> = {}): Uyari {
  return {
    id: 1,
    tur: 'HEDEF',
    baslik: 'Uyarı',
    mesaj: '',
    okundu: false,
    created_at: '2026-01-01T00:00:00',
    watch_id: null,
    magaza_url: null,
    ...ek,
  }
}

export function hesapOzeti(ek: Partial<HesapOzeti> = {}): HesapOzeti {
  return {
    izlenen: 0,
    aktif: 0,
    duraklatilmis: 0,
    alinmis: 0,
    hedefte: 0,
    fiyatsiz: 0,
    fiyati_eski: 0,
    liste_toplami: 0,
    toplama_giren: 0,
    disarida_kalan: 0,
    disarida_duraklatilmis: 0,
    disarida_alinmis: 0,
    disarida_fiyatsiz: 0,
    disarida_fiyati_eski: 0,
    ...ek,
  }
}

export function sistemOzeti(ek: Partial<SistemOzeti> = {}): SistemOzeti {
  return {
    toplam_urun: 0,
    bayat_urun: 0,
    son_basarili_okuma: null,
    fiyati_eski_urun: 0,
    hesap: hesapOzeti(),
    // Sunucunun bugünkü eşiği; metindeki sayıya bakan test kendisi ezer.
    fiyat_eski_gun: 7,
    tarayici_calisiyor: null,
    ...ek,
  }
}

export function sistemYapilandirmasi(
  ek: Partial<SistemYapilandirmasi> = {},
): SistemYapilandirmasi {
  return { eposta_gonderimi: true, ...ek }
}

export function kullanici(ek: Partial<Kullanici> = {}): Kullanici {
  return {
    id: 1,
    eposta: 'a@ornek.com',
    telegram_bagli: false,
    eposta_dogrulandi: true,
    created_at: '2026-01-01T00:00:00',
    ...ek,
  }
}
