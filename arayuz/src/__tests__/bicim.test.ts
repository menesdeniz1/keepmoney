import { describe, expect, it } from 'vitest'

import { kisaTl, tl, yuzde } from '../yardimcilar/bicim'

describe('TL biçimleme', () => {
  it('tr-TR biçiminde para gösterir', () => {
    expect(tl(26450.5)).toContain('26.450,50')
    expect(tl(null)).toBe('—')
  })

  it('kısa biçim ondalık göstermez', () => {
    expect(kisaTl(26450.5)).not.toContain(',50')
  })
})

describe('yuzde', () => {
  it('yön işaretiyle gösterir', () => {
    expect(yuzde(-4.23)).toBe('↓%4,2')
    expect(yuzde(2.1)).toBe('↑%2,1')
  })
})
