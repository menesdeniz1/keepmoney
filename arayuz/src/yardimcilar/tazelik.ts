/**
 * B1 — panelin üstündeki tek satırlık tazelik özeti.
 *
 * `/api/sistem/ozet` eskiden hiçbir yüzden çağrılmıyordu: worker günlerdir
 * kapalıyken panel bunu söylemiyordu. Sayılar sunucuda hesaplanır
 * (`servisler/urun.py::tazelik_ozeti`); burada yalnızca cümle kurulur.
 * "N günden eski" eşiği de sunucudan (`fiyat_eski_gun`, Kontrol noktası 2).
 */
import type { SistemOzeti } from '../api/tipler'
import { goreliZaman, isoZamani } from './bicim'

/** Son başarılı okuma bundan eskiyse satır uyarı tonuna geçer. */
export const TAZELIK_UYARI_MS = 24 * 60 * 60 * 1000

export interface TazelikSatiri {
  metin: string
  uyari: boolean
}

export function tazelikSatiri(ozet: SistemOzeti, simdi: number = Date.now()): TazelikSatiri {
  const son = ozet.son_basarili_okuma
  if (!son) {
    return { metin: 'Henüz hiç başarılı fiyat okuması yok', uyari: true }
  }
  const zaman = isoZamani(son).getTime()
  const parcalar = [`Son başarılı okuma ${goreliZaman(son)}`]
  if (ozet.fiyati_eski_urun > 0) {
    parcalar.push(`${ozet.fiyati_eski_urun} ürünün fiyatı ${ozet.fiyat_eski_gun} günden eski`)
  }
  return { metin: parcalar.join(' · '), uyari: simdi - zaman > TAZELIK_UYARI_MS }
}
