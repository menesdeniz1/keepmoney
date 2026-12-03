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
 */
export function hedefRozeti(
  izleme: Pick<Izleme, 'hedefte' | 'eski_fiyatla_hedef_alti' | 'hedef_fiyat'> & {
    urun: Pick<Izleme['urun'], 'guncel_fiyat'>
  },
): HedefRozeti | null {
  if (izleme.hedefte) return { tur: 'hedefte' }
  if (izleme.eski_fiyatla_hedef_alti) return { tur: 'eski' }
  const guncel = izleme.urun.guncel_fiyat
  if (guncel === null || izleme.hedef_fiyat === null) return null
  return { tur: 'kalan', fark: guncel - izleme.hedef_fiyat }
}

/** Hedefe kalan mesafe — kullanıcı "ne kadar kaldı" diye soruyor. */
export function hedefeKalan(
  guncel: number | null,
  hedef: number | null,
): { hedefte: boolean; fark: number } | null {
  if (guncel === null || hedef === null) return null
  return { hedefte: guncel <= hedef, fark: guncel - hedef }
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
