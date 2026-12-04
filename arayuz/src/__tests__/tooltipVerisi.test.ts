import { describe, expect, it } from 'vitest'

import type { FiyatNoktasi } from '../api/tipler'
import { magazaAdi, tooltipVerisiOlustur } from '../yardimcilar/tooltipVerisi'
import { fiyatNoktasi } from './fabrika'

describe('magazaAdi', () => {
  it('satıcı adı varsa onu döner', () => {
    expect(magazaAdi({ satici: 'Ucuz Mağaza', host: 'ucuz.com' })).toBe('Ucuz Mağaza')
  })

  it('satıcı adı yoksa host\'a düşer', () => {
    expect(magazaAdi({ satici: null, host: 'ucuz.com' })).toBe('ucuz.com')
  })
})

// T4 — fark sunucuda (`FiyatNoktasi.medyan_farki_yuzde`); burada yalnızca
// taşınır. Hesabın kendisi sunucu testlerinde (`test_t4_arayuz_kurallari.py`).
function nokta(ek: Partial<FiyatNoktasi> = {}): FiyatNoktasi {
  return fiyatNoktasi({ gun: '2026-01-01', fiyat: 900, stokta: true, ...ek })
}

describe('tooltipVerisiOlustur', () => {
  it('noktadaki medyan farkını aynen taşır (negatif)', () => {
    expect(tooltipVerisiOlustur(nokta({ medyan_farki_yuzde: -10 })).medyanFarki).toBe(-10)
  })

  it('noktadaki medyan farkını aynen taşır (pozitif, yuvarlamadan)', () => {
    const v = tooltipVerisiOlustur(nokta({ fiyat: 1100, medyan_farki_yuzde: 10.000000000000002 }))
    expect(v.medyanFarki).toBe(10.000000000000002)
  })

  it('nokta alanı null iken fark null — fiyat dolu olsa da kendisi hesaplamaz', () => {
    expect(tooltipVerisiOlustur(nokta({ medyan_farki_yuzde: null })).medyanFarki).toBeNull()
  })

  it('kabul ölçütü: tüm zamanlar dibi olan gün işaretlenir', () => {
    const v = tooltipVerisiOlustur(
      nokta({ gun: '2026-01-05', fiyat: 800 }),
      { tumZamanlarDibiTarih: '2026-01-05' },
    )
    expect(v.tumZamanlarDibiMi).toBe(true)
  })

  it('başka bir gün tüm zamanlar dibi olarak işaretlenmez', () => {
    const v = tooltipVerisiOlustur(
      nokta({ gun: '2026-01-06', fiyat: 800 }),
      { tumZamanlarDibiTarih: '2026-01-05' },
    )
    expect(v.tumZamanlarDibiMi).toBe(false)
  })

  it('tüm zamanlar dibi tarihi verilmemişse false döner', () => {
    const v = tooltipVerisiOlustur(nokta({ gun: '2026-01-05', fiyat: 800 }))
    expect(v.tumZamanlarDibiMi).toBe(false)
  })

  it('mağaza belirtilmemişse null döner (çok kaynaklı birleşik görünüm)', () => {
    expect(tooltipVerisiOlustur(nokta()).magaza).toBeNull()
  })

  it('mağaza belirtilmişse aynen taşınır', () => {
    const v = tooltipVerisiOlustur(nokta(), { magaza: 'Ucuz Mağaza' })
    expect(v.magaza).toBe('Ucuz Mağaza')
  })

  it('stok durumu ve gün aynen taşınır', () => {
    const v = tooltipVerisiOlustur(nokta({ fiyat: null, stokta: false }))
    expect(v.gun).toBe('2026-01-01')
    expect(v.fiyat).toBeNull()
    expect(v.stokta).toBe(false)
  })
})
