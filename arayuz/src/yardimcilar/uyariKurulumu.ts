/**
 * BACKLOG E3 — uyarı kurma arayüzü. Saf mantık (canlı önizleme, geçmiş
 * yeterlilik kontrolü, özet cümlesi), `siralama.ts`/`suzme.ts` ile aynı
 * katman ayrımı — test kolaylığı ve `react-refresh/only-export-components`
 * kuralından kaçınma.
 *
 * VERİ MODELİ: Hedef fiyat ve yüzde düşüş BİRBİRİNİ DIŞLAMAZ, İKİSİ BİRDEN
 * kurulabilir — worker.py (BACKLOG E2) tam da bunun için bir ÖNCELİK
 * sırası uyguluyor (acil → hedef → yüzde → dip): yalnızca TEK bir seçenek
 * hiç kurulabilseydi öncelik sırasına gerek kalmazdı. "Dip kırılınca"
 * KAPATILABİLEN bir seçenek DEĞİL — `Watch`te bunu temsil eden bir sütun
 * yok, worker her zaman uyguluyor; arayüzde sahte bir anahtar göstermek
 * yerine her zaman-açık bir bilgi satırı olarak sunuluyor.
 */
import type { Izleme } from '../api/tipler'
import { tl } from './bicim'

/**
 * `/api/firsatlar`'daki `FIRSAT_ESIGI_GUN` ile AYNI durum, FARKLI eşik:
 * worker.py'nin yüzde kuralı `baglam.gun_sayisi >= 7` şartına tabi (DIP
 * kuralıyla aynı eşik, BACKLOG E2) — hiçbir API alanında dışa açılmıyor,
 * burada elle eşleniyor. `worker.py`deki sayı değişirse burası da
 * güncellenmeli.
 */
export const YUZDE_ESIGI_GUN = 7

export const YENIDEN_KUR_SECENEKLERI: { deger: number; etiket: string }[] = [
  { deger: 3, etiket: '3 gün' },
  { deger: 7, etiket: '7 gün' },
  { deger: 30, etiket: '30 gün' },
  { deger: 0, etiket: 'hiç' },
]

// `Watch.yeniden_kur_gun`da `NULL` = "varsayılan" (E1'in model yorumu).
// Kullanıcı özellikle bir süre SEÇTİĞİNDE bunu her zaman AÇIK bir değer
// olarak göndeririz (null değil) — "seçtim" ile "hiç dokunmadım" farklı
// niyetlerdir.
export const YENIDEN_KUR_VARSAYILAN = 7

/** Kabul ölçütü: "Yüzde seçilince canlı önizleme". `medyan90 * (1 -
 *  yüzde/100)` — E2'nin worker.py'de kullandığı AYNI formül. */
export function yuzdeOnizlemesi(
  medyan90: number | null,
  yuzde: number | null,
): number | null {
  if (medyan90 == null || yuzde == null || !Number.isFinite(yuzde) || yuzde <= 0) {
    return null
  }
  return medyan90 * (1 - yuzde / 100)
}

/** Kabul ölçütü: "Geçmiş yetersizken yüzde seçeneği pasif". */
export function yuzdeKullanilabilirMi(gecmisGun: number | null): boolean {
  return gecmisGun != null && gecmisGun >= YUZDE_ESIGI_GUN
}

export interface UyariTaslagi {
  hedefFiyat: number | null
  yuzde: number | null
  yenidenKurGun: number
  /** F5 — elle girilen ek maliyet (kargo vb.); null = yok / kaldır. */
  ekMaliyet: number | null
}

type TaslakKaynagi = Pick<Izleme, 'hedef_fiyat' | 'dusus_yuzdesi' | 'yeniden_kur_gun' | 'ek_maliyet'>

/** Mevcut izlemeden başlangıç taslağı çıkarır — sayfa ilk açıldığında
 *  form GERÇEK kayıtlı durumla başlasın diye. */
export function taslakBaslangici(izleme: TaslakKaynagi): UyariTaslagi {
  return {
    hedefFiyat: izleme.hedef_fiyat,
    yuzde: izleme.dusus_yuzdesi,
    yenidenKurGun: izleme.yeniden_kur_gun ?? YENIDEN_KUR_VARSAYILAN,
    ekMaliyet: izleme.ek_maliyet,
  }
}

/** Kabul ölçütü: "Özet cümlesi seçili kuralları doğru anlatıyor".
 *
 * İKİSİ BİRDEN kuruluysa "ya da" ile birleşir (BACKLOG'un kendi örneği:
 * "₺5.500 altına inince ya da 90 günlük medyanın %15 altına düşünce").
 * HİÇBİRİ kurulu değilse yalnızca dip kuralı anlatılır — rearm cümlesi bu
 * durumda EKLENMEZ: DIP, `_hatirlatma_zamani`/cooldown KULLANMIYOR
 * (worker.py'de `son_bildirim_ts` güncellenmiyor), yani "N gün susar"
 * DIP-yalnız modda gerçeği yansıtmaz.
 *
 * F5 — ek maliyet varken hedef ek maliyet DAHİL tutarla karşılaştırılır
 * (sunucu, `izleme.etkin_fiyat`); cümle bunu söyler. Ek maliyet taslaktan
 * okunur: kaydedilecek olanı anlatır.
 */
export function ozetCumlesi(taslak: UyariTaslagi, medyan90: number | null): string {
  const kosullar: string[] = []

  if (taslak.hedefFiyat != null) {
    kosullar.push(taslak.ekMaliyet != null
      ? `ek maliyet dahil ${tl(taslak.hedefFiyat)} altına inince`
      : `${tl(taslak.hedefFiyat)} altına inince`)
  }
  if (taslak.yuzde != null) {
    const esik = yuzdeOnizlemesi(medyan90, taslak.yuzde)
    kosullar.push(
      `90 günlük medyanın %${taslak.yuzde} altına düşünce` +
        (esik != null ? ` (yaklaşık ${tl(esik)} ve altı)` : ''),
    )
  }

  if (kosullar.length === 0) {
    return 'Ürün 90 günün ya da tüm zamanların dibini kırınca haber verilir.'
  }

  const rearm =
    taslak.yenidenKurGun === 0
      ? 'bir daha haber verilmez'
      : `uyarıdan sonra ${taslak.yenidenKurGun} gün susar`
  return `${kosullar.join(' ya da ')} haber verilir; ${rearm}.`
}

/** Kaydet'e basınca sunucuya gidecek PATCH gövdesi — açık `null`, boş
 *  bırakılan alanı TEMİZLER (mevcut PATCH sözleşmesi, `ortak.py`). */
export function taslaktanPatchGovdesi(taslak: UyariTaslagi) {
  return {
    hedef_fiyat: taslak.hedefFiyat,
    dusus_yuzdesi: taslak.yuzde,
    yeniden_kur_gun: taslak.yenidenKurGun,
    // F5 — boş alan açık null: kayıtlı ek maliyeti kaldırır.
    ek_maliyet: taslak.ekMaliyet,
  }
}

// ── Form durumu ────────────────────────────────────────────────

/** Formun HAM durumu — kutular ve kullanıcının yazdığı metinler. Taslak
 *  (`UyariTaslagi`) bundan `formdanTaslak` ile türetilir. */
export interface UyariFormu {
  hedefAcik: boolean
  hedefMetin: string
  yuzdeAcik: boolean
  yuzdeMetin: string
  yenidenKurGun: number
  /** F5 — isteğe bağlı; boş = ek maliyet yok. */
  ekMaliyetMetin: string
}

/** Formun başlangıç durumu — `taslakBaslangici` üzerine kurulu (aynı
 *  mantık bileşende satır içinde ikinci kez yazılmasın). */
export function formBaslangici(izleme: TaslakKaynagi): UyariFormu {
  const t = taslakBaslangici(izleme)
  return {
    hedefAcik: t.hedefFiyat != null,
    hedefMetin: t.hedefFiyat != null ? String(t.hedefFiyat) : '',
    yuzdeAcik: t.yuzde != null,
    yuzdeMetin: t.yuzde != null ? String(t.yuzde) : '',
    yenidenKurGun: t.yenidenKurGun,
    ekMaliyetMetin: t.ekMaliyet != null ? String(t.ekMaliyet) : '',
  }
}

export const HEDEF_GECERSIZ_MESAJI =
  'Hedef fiyatı gir ya da "Hedef fiyat" kutusunun işaretini kaldır.'

export const EK_MALIYET_GECERSIZ_MESAJI =
  "Ek maliyet 0'dan büyük bir tutar olmalı; kaldırmak için alanı boş bırak."

/**
 * Formdan taslak + doğrulama hatası.
 *
 * HEDEF: kutu işaretliyken alan boş ya da geçersizse `hata` döner ve
 * bileşen GÖNDERMEZ. Eskiden `Number('') || null` → `hedef_fiyat: null`
 * gidiyor ve kayıtlı hedef SESSİZCE siliniyordu. Hedefi kaldırmanın doğru
 * yolu kutunun işaretini kaldırmak.
 *
 * YÜZDE: kutu kapalı ya da boş → null (kullanıcı açıkça temizledi). Geçmiş
 * 7 günden kısaysa (`yuzdeMumkunMu` false) kural worker'da ÇALIŞMAZ ve alan
 * arayüzde kilitli (kullanıcı değiştiremez): `taslak.yuzde` bu yüzden null
 * (özet/önizleme kuralı etkin göstermez) ama `kaydedilecek.yuzde` formdaki
 * KAYITLI değeri taşır. Kaydet'e `kaydedilecek` gider; aksi hâlde yeni
 * eklenmiş ürünün kayıtlı `dusus_yuzdesi` değeri başka bir alan değişince
 * sessizce silinirdi.
 *
 * EK MALİYET (F5): boş → null (kayıtlı ek maliyeti kaldırır); 0, negatif ya
 * da sayı olmayan değer `ekHata` döner ve bileşen GÖNDERMEZ (sunucu 0'ı
 * zaten reddeder; "ücretsiz" bilgisi tutulmuyor, kaldırmak boş bırakmaktır).
 */
export function formdanTaslak(
  form: UyariFormu,
  yuzdeMumkunMu: boolean,
): {
  taslak: UyariTaslagi
  /** Sunucuya gidecek taslak: `taslak` ile aynı, yalnızca yüzde alanı geçmiş
   *  kısa olsa da formdaki (kayıtlı) değeri korur. */
  kaydedilecek: UyariTaslagi
  hata: string | null
  ekHata: string | null
} {
  let hedefFiyat: number | null = null
  let hata: string | null = null
  if (form.hedefAcik) {
    const metin = form.hedefMetin.trim()
    const sayi = Number(metin)
    if (metin === '' || !Number.isFinite(sayi) || sayi <= 0) {
      hata = HEDEF_GECERSIZ_MESAJI
    } else {
      hedefFiyat = sayi
    }
  }
  const formYuzdesi = form.yuzdeAcik ? Number(form.yuzdeMetin) || null : null
  const yuzde = yuzdeMumkunMu ? formYuzdesi : null
  let ekMaliyet: number | null = null
  let ekHata: string | null = null
  const ekMetin = form.ekMaliyetMetin.trim()
  if (ekMetin !== '') {
    const sayi = Number(ekMetin)
    if (!Number.isFinite(sayi) || sayi <= 0) {
      ekHata = EK_MALIYET_GECERSIZ_MESAJI
    } else {
      ekMaliyet = sayi
    }
  }
  const taslak = { hedefFiyat, yuzde, yenidenKurGun: form.yenidenKurGun, ekMaliyet }
  return {
    taslak,
    kaydedilecek: { ...taslak, yuzde: formYuzdesi },
    hata,
    ekHata,
  }
}
