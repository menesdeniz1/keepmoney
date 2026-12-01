/**
 * Bildirimler sayfası — URL parametresi çözümü ve sayfa birleştirme.
 * Saf mantık; `Uyarilar.tsx` kullanır.
 */
import type { Uyari } from '../api/tipler'

/**
 * `?watch_id=` parametresini çözer. Yalnızca POZİTİF TAM SAYI kabul edilir;
 * aksi hâlde parametre yok sayılır. Eskiden `Number('abc')` → `NaN` sunucuya
 * gidiyor, 422 dönüyor ve sayfa boş kalıyordu.
 */
export function watchIdCoz(deger: string | null): number | null {
  if (deger == null || !/^[1-9]\d*$/.test(deger)) return null
  const sayi = Number(deger)
  return Number.isSafeInteger(sayi) ? sayi : null
}

/**
 * Ofset tabanlı sayfaları tek listede birleştirir, `id` ile TEKİLLEŞTİRİR.
 *
 * Neden gerekli: ilk sayfa çekildikten sonra araya yeni bir uyarı girerse
 * ofsetler bir kayar ve önceki sayfanın son öğesi sonraki sayfanın başında
 * TEKRAR gelir — React aynı `key`i iki kez görür. İlk görülen kopya
 * (daha yeni sayfadaki) korunur, sıralama bozulmaz.
 */
export function uyariSayfalariniBirlestir(sayfalar: Uyari[][]): Uyari[] {
  const gorulen = new Set<number>()
  const sonuc: Uyari[] = []
  for (const sayfa of sayfalar) {
    for (const u of sayfa) {
      if (gorulen.has(u.id)) continue
      gorulen.add(u.id)
      sonuc.push(u)
    }
  }
  return sonuc
}
