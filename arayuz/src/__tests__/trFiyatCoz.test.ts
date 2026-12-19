/**
 * Madde 5 — tr-TR fiyat çözümleme. Kurallar `keepmoney/bot/kartlar.py::sayi_coz`
 * ile aynı (belirsiz "45.5" dahil); fark: çok noktalı binlik ("1.234.567")
 * burada kabul edilir.
 */
import { describe, expect, it } from 'vitest'

import { hedefCokDusukMu, trFiyatCoz } from '../yardimcilar/bicim'

describe('trFiyatCoz', () => {
  it.each([
    ['45.000', 45000],
    ['45.000,50', 45000.5],
    ['45000', 45000],
    ['45,5', 45.5],
    ['1.234.567', 1234567],
    ['1.234.567,89', 1234567.89],
    ['  45.000 ₺ ', 45000],
    ['45.000 TL', 45000],
    ['45000,5', 45000.5],
    ['0,5', 0.5],
  ])('%s → %d', (metin, beklenen) => {
    expect(trFiyatCoz(metin)).toBe(beklenen)
  })

  it('belirsiz "45.5": noktadan sonra 3 hane yok → ondalık (botla aynı)', () => {
    expect(trFiyatCoz('45.5')).toBe(45.5)
    expect(trFiyatCoz('45.50')).toBe(45.5)
  })

  it.each(['', '   ', 'abc', '0', '0,0', '-5', '-45.000', '45.00.0', '1.23.456', '45,5,5', '4,5.000'])(
    '%j → null',
    (metin) => {
      expect(trFiyatCoz(metin)).toBeNull()
    },
  )
})

describe('hedefCokDusukMu', () => {
  it('güncel fiyatın yarısının altı → true', () => {
    expect(hedefCokDusukMu(4500, 45000)).toBe(true)
    expect(hedefCokDusukMu(22499, 45000)).toBe(true)
  })
  it('yarısı ve üstü → false', () => {
    expect(hedefCokDusukMu(22500, 45000)).toBe(false)
    expect(hedefCokDusukMu(40000, 45000)).toBe(false)
  })
  it('güncel fiyat ya da hedef bilinmiyorsa sorulmaz', () => {
    expect(hedefCokDusukMu(100, null)).toBe(false)
    expect(hedefCokDusukMu(null, 45000)).toBe(false)
  })
})
