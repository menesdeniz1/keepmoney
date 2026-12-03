/** Biçimleme yardımcıları — hepsi tr-TR. */
import type { Izleme } from '../api/tipler'

const TL = new Intl.NumberFormat('tr-TR', {
  style: 'currency',
  currency: 'TRY',
  maximumFractionDigits: 2,
})

const TL_KISA = new Intl.NumberFormat('tr-TR', {
  style: 'currency',
  currency: 'TRY',
  maximumFractionDigits: 0,
})

export function tl(deger: number | null | undefined): string {
  if (deger === null || deger === undefined) return '—'
  return TL.format(deger)
}

export function kisaTl(deger: number | null | undefined): string {
  if (deger === null || deger === undefined) return '—'
  return TL_KISA.format(deger)
}

/** Sunucu naive UTC gönderir; kullanıcıya Türkiye saatiyle gösterilir. */
export function tarih(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`)
  return d.toLocaleDateString('tr-TR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'Europe/Istanbul',
  })
}

/** Tam tarih ve saat (Türkiye) — `title` gibi ayrıntı yerleri için. */
export function tarihSaat(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`)
  return d.toLocaleString('tr-TR', {
    day: '2-digit',
    month: 'long',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'Europe/Istanbul',
  })
}

export function goreliZaman(iso: string | null | undefined): string {
  if (!iso) return 'hiç'
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`)
  const dakika = (Date.now() - d.getTime()) / 60000
  if (dakika < 1) return 'az önce'
  if (dakika < 60) return `${Math.round(dakika)} dk önce`
  if (dakika < 60 * 48) return `${Math.round(dakika / 60)} saat önce`
  return `${Math.round(dakika / 1440)} gün önce`
}

export function yuzde(deger: number): string {
  const ok = deger < 0 ? '↓' : '↑'
  return `${ok}%${Math.abs(deger).toFixed(1).replace('.', ',')}`
}

/** "fiyat eski" rozetinin açıklaması (title) — sunucudaki 7 günlük eşik. */
export const ESKI_FIYAT_ACIKLAMASI =
  'Fiyat 7 günden eski: hedefin altında görünse de hedefte sayılmadı'

export type HedefRozeti =
  | { tur: 'hedefte' }
  | { tur: 'eski' }
  | { tur: 'kalan'; fark: number }

/**
 * F3 — kart/tablodaki hedef rozeti. "Hedefte" kararı SUNUCUNUN
 * (`izleme.hedefte`; fiyat 7 günden eskiyse hedefin altında olsa da yanlış).
 * Burada yalnızca okunur: `hedefte` → 🎯, `eski_fiyatla_hedef_alti` → "fiyat
 * eski", ikisi de değilse ve hedef/fiyat varsa kalan mesafe; yoksa null.
 *
 * F5 — kalan mesafe ETKİN fiyattan (sunucunun `etkin_fiyat`ı: ürün fiyatı +
 * ek maliyet), hedef kararıyla aynı tutar.
 */
export function hedefRozeti(
  izleme: Pick<Izleme, 'hedefte' | 'eski_fiyatla_hedef_alti' | 'hedef_fiyat' | 'etkin_fiyat'>,
): HedefRozeti | null {
  if (izleme.hedefte) return { tur: 'hedefte' }
  if (izleme.eski_fiyatla_hedef_alti) return { tur: 'eski' }
  if (izleme.etkin_fiyat === null || izleme.hedef_fiyat === null) return null
  return { tur: 'kalan', fark: izleme.etkin_fiyat - izleme.hedef_fiyat }
}

/** F5 — "ek maliyet dahil" satırının açıklaması (title). */
export const EK_MALIYET_ACIKLAMASI =
  'Ürün fiyatı + elle girilen ek maliyet (kargo vb.). Hedef, acil fiyat ve set bütçesi bununla karşılaştırılır.'

/** F5 — manşet fiyatın altındaki "ek maliyet dahil X" satırı; ek maliyet ya
 *  da fiyat yoksa null (ek girilmemiş izlemede hiçbir metin değişmez). */
export function ekMaliyetSatiri(
  i: Pick<Izleme, 'ek_maliyet' | 'etkin_fiyat'>,
): string | null {
  if (i.ek_maliyet === null || i.etkin_fiyat === null) return null
  return `ek maliyet dahil ${tl(i.etkin_fiyat)}`
}

/** F5 — grafikteki hedef çizgisi. Grafik HAM mağaza fiyatlarını çizer;
 *  ek maliyet varken doğru eşik `hedef − ek`tir. Hedef yoksa ya da ek
 *  hedefi tüketiyorsa (hedef − ek ≤ 0) çizgi yok. */
export function grafikHedefi(hedef: number | null, ek: number | null): number | null {
  if (hedef == null) return null
  if (ek == null) return hedef
  return hedef - ek > 0 ? hedef - ek : null
}

/**
 * Bir zamanın Türkiye takvim GÜNÜ, "YYYY-MM-DD" anahtarı olarak.
 *
 * Sunucu naive UTC gönderir. `Intl.DateTimeFormat` ile 'Europe/Istanbul'
 * dilimine çevirip biçimlemek, tarayıcının kendi yerel saatine güvenmekten
 * (kullanıcı başka bir dilimde olabilir) daha güvenilir — bkz. C4
 * (`ustKutucuklar.ts::bugunDegisenSayisi`) ve G1 (`uyariGruplama.ts`),
 * ikisi de AYNI gün tanımına ihtiyaç duyuyor.
 */
export function turkiyeGunAnahtari(tarih: Date): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Istanbul' }).format(tarih)
}
