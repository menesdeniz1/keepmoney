/**
 * BACKLOG D3 — Fırsatlar sayfasının boş listesi ÜÇ FARKLI SEBEPTEN olabilir
 * ve üçü ayrı cümle ister; aynı ekranda hepsine "boş" demek yanıltıcı.
 * Saf mantık, `siralama.ts`/`suzme.ts` ile aynı katman ayrımı.
 */
import type { Izleme } from '../api/tipler'

export type FirsatBosDurumu =
  | { tur: 'hic_urun_yok' }
  | { tur: 'gecmis_yetersiz'; urunSayisi: number; kalanGun: number }
  | { tur: 'iyi_fiyat_yok' }
  | null

/**
 * `firsatlar` (D1'in süzülmüş listesi) boş değilse `null` — gösterilecek
 * bir boş durum yok. Boşsa, `izlemeler` (TÜM ürünler, süzülmemiş) hangi
 * sebebe göre karar verilir:
 *
 * 1. Hiç ürün yok.
 * 2. Ürün var ama HİÇBİRİNİN sinyali yok (`urun.sinyal === null` — A7'nin
 *    "biriktiriliyor" durumu, `worker.py`de gecmis_gun MIN_GUN'un altında
 *    kaldığı sürece sinyal hiç yazılmaz).
 * 3. En az bir ürünün sinyali var (yeterli geçmiş biriktirilmiş) ama
 *    hiçbiri dip/ucuz değil — hepsi "pahalı" ya da normal aralıkta.
 */
export function firsatlarBosDurumu(
  izlemeler: Izleme[] | undefined,
  firsatlar: Izleme[] | undefined,
): FirsatBosDurumu {
  if (!firsatlar || firsatlar.length > 0) return null
  if (!izlemeler) return null
  if (izlemeler.length === 0) return { tur: 'hic_urun_yok' }

  const sinyalliler = izlemeler.filter((i) => i.urun.sinyal !== null)
  if (sinyalliler.length === 0) {
    // T4 — eşik (`/api/firsatlar`'ın varsayılanı) sunucuda: ürün başına
    // `firsat_icin_kalan_gun`. En ilerideki ürünün kalanı gösterilir.
    const kalanlar = izlemeler
      .map((i) => i.urun.firsat_icin_kalan_gun)
      .filter((g): g is number => g != null)
    return {
      tur: 'gecmis_yetersiz',
      urunSayisi: izlemeler.length,
      kalanGun: kalanlar.length > 0 ? Math.min(...kalanlar) : 0,
    }
  }

  return { tur: 'iyi_fiyat_yok' }
}
