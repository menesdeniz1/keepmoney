/**
 * Okuma takibi — iki saf karar:
 *
 * 1. `yoklamaAraligi`: liste/detay sorgusu ne sıklıkla tazelensin? Yeni
 *    eklenen ürünün ilk fiyatı ~1 dk içinde gelir; kullanıcı sayfayı elle
 *    yenilemeden görmeli. Ama 35 ürünlük listeyi HER ZAMAN 12 sn'de bir
 *    çekmek sunucuyu boşuna yorar — yalnızca "birazdan gelecek" bir ürün
 *    varken yoklanır, yoksa `false` (TanStack Query yoklamayı durdurur).
 * 2. `bayatIzlemeler`: 24 saattir okunmamış ürünler. Worker durmuşsa ya da
 *    bir mağaza uzun süredir okunamıyorsa kullanıcı bunu panelde görmeli —
 *    eskimiş fiyatla karar vermesin.
 *
 * Bileşenden ayrı dosya: test kolaylığı ve `react-refresh/only-export-components`.
 */
import type { Izleme, UrunOzet } from '../api/tipler'
import { okumaBekleniyor } from './kaynakDurumu'

/** İlk okuma ~1 dk sürüyor; 12 sn, fiyatın geldiğini en geç bu kadar
 *  gecikmeyle göstermek ile sunucuya yük arasında makul orta nokta. */
export const YOKLAMA_ARALIGI_MS = 12_000

/** Bu kadar eski okuma "bayat" sayılır. */
export const BAYAT_ESIK_MS = 24 * 60 * 60 * 1000

type OkumaAlani = Pick<UrunOzet, 'okuma_durumu' | 'guncel_fiyat' | 'son_kontrol'>

/** Liste için: herhangi bir ürün okuma bekliyorsa aralık, yoksa false. */
export function yoklamaAraligi(
  izlemeler: { urun: OkumaAlani }[] | undefined,
): number | false {
  if (!izlemeler) return false
  return izlemeler.some((i) => okumaBekleniyor(i.urun)) ? YOKLAMA_ARALIGI_MS : false
}

/** Detay için: tek ürün. */
export function tekYoklamaAraligi(izleme: { urun: OkumaAlani } | undefined): number | false {
  if (!izleme) return false
  return okumaBekleniyor(izleme.urun) ? YOKLAMA_ARALIGI_MS : false
}

/** Sunucu naive UTC gönderir (bkz. bicim.ts::tarih). */
function utcMs(iso: string): number {
  return new Date(iso.endsWith('Z') ? iso : `${iso}Z`).getTime()
}

/**
 * Son okuması 24 saatten eski izlemeler.
 *
 * - Hiç okunmamış (`son_kontrol` null) ürün BAYAT DEĞİL — o "ilk okuma"
 *   hâlinde, kendi göstergesi var; iki uyarı aynı şeyi söylemesin.
 * - Duraklatılmış izleme sayılmaz: kullanıcı onu bilerek bekletiyor, "neden
 *   okunmuyor" uyarısı gürültü olur.
 */
export function bayatIzlemeler<T extends Pick<Izleme, 'aktif'> & { urun: Pick<UrunOzet, 'son_kontrol'> }>(
  izlemeler: T[] | undefined,
  simdi: number = Date.now(),
): T[] {
  if (!izlemeler) return []
  return izlemeler.filter((i) => {
    if (!i.aktif || i.urun.son_kontrol == null) return false
    const ms = utcMs(i.urun.son_kontrol)
    return Number.isFinite(ms) && simdi - ms > BAYAT_ESIK_MS
  })
}
