/**
 * F5 — ek maliyet gösterim yardımcıları. Hesap sunucuda (`etkin_fiyat`);
 * burada yalnızca metin ve grafikteki hedef çizgisinin konumu.
 */
import { describe, expect, it } from 'vitest'

import { ekMaliyetSatiri, grafikHedefi, tl } from '../yardimcilar/bicim'

describe('ekMaliyetSatiri', () => {
  it('ek maliyet ve etkin fiyat varken satır, yoksa null', () => {
    expect(ekMaliyetSatiri({ ek_maliyet: 500, etkin_fiyat: 18999 }))
      .toBe(`ek maliyet dahil ${tl(18999)}`)
    expect(ekMaliyetSatiri({ ek_maliyet: null, etkin_fiyat: 18499 })).toBeNull()
    expect(ekMaliyetSatiri({ ek_maliyet: 500, etkin_fiyat: null })).toBeNull()
  })
})

describe('grafikHedefi', () => {
  it('ek maliyet yoksa hedefin kendisi, varsa hedef − ek', () => {
    expect(grafikHedefi(18000, null)).toBe(18000)
    expect(grafikHedefi(18000, 500)).toBe(17500)
  })

  it('hedef yoksa ya da ek hedefi tüketiyorsa çizgi yok', () => {
    expect(grafikHedefi(null, 500)).toBeNull()
    expect(grafikHedefi(500, 500)).toBeNull()
    expect(grafikHedefi(400, 500)).toBeNull()
  })
})
