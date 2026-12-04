/**
 * BACKLOG B5 — grafik tooltip'ini zenginleştirir: tarih · fiyat · o günkü
 * medyana göre fark · hangi mağaza · stok durumu. Saf mantık — `FiyatGrafigi.
 * tsx` bunu hem fare hover'ında (recharts'ın `Tooltip content`i) hem
 * dokunmatik "sabitle" modunda AYNI şekilde kullanır, ikisi arasında
 * ıraksama olmasın diye.
 *
 * T4 — medyan farkı sunucuda hesaplanır (`FiyatNoktasi.medyan_farki_yuzde`,
 * ürünün canlı bağlamındaki medyanla); burada yalnızca taşınır.
 */
import type { FiyatNoktasi, Kaynak } from '../api/tipler'

export interface TooltipVerisi {
  gun: string
  fiyat: number | null
  stokta: boolean
  /** `null` = o gün için medyan bilinmiyor (yeterli geçmiş yok). */
  medyanFarki: number | null
  /** `null` = hangi mağazadan geldiği bilinmiyor (çok kaynaklı BİRLEŞİK
   *  görünüm — bkz. `FiyatGrafigi.tsx`, B3'ün "Mağazalara ayır"ı tam bu
   *  soruyu cevaplamak için var). */
  magaza: string | null
  tumZamanlarDibiMi: boolean
}

/** Kullanıcıya satıcı ismi host'tan daha anlamlı; yoksa host'a düşer. */
export function magazaAdi(kaynak: Pick<Kaynak, 'satici' | 'host'>): string {
  return kaynak.satici ?? kaynak.host
}

export function tooltipVerisiOlustur(
  nokta: Pick<FiyatNoktasi, 'gun' | 'fiyat' | 'stokta' | 'medyan_farki_yuzde'>,
  opts: {
    tumZamanlarDibiTarih?: string | null
    magaza?: string | null
  } = {},
): TooltipVerisi {
  return {
    gun: nokta.gun,
    fiyat: nokta.fiyat,
    stokta: nokta.stokta,
    medyanFarki: nokta.medyan_farki_yuzde,
    magaza: opts.magaza ?? null,
    tumZamanlarDibiMi: !!opts.tumZamanlarDibiTarih && nokta.gun === opts.tumZamanlarDibiTarih,
  }
}
