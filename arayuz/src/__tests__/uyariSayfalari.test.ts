import { describe, expect, it } from 'vitest'

import type { Uyari } from '../api/tipler'
import { uyariSayfalariniBirlestir, watchIdCoz } from '../yardimcilar/uyariSayfalari'

describe('watchIdCoz', () => {
  it('pozitif tam sayıyı çözer', () => {
    expect(watchIdCoz('5')).toBe(5)
    expect(watchIdCoz('1234')).toBe(1234)
  })

  it('geçersiz değerde parametre yok sayılır (NaN sunucuya gitmez)', () => {
    for (const d of [null, '', 'abc', '0', '-3', '1.5', '5abc', ' 5', '1e3', '007']) {
      expect(watchIdCoz(d)).toBeNull()
    }
  })

  it('güvenli tam sayı sınırını aşan değer yok sayılır', () => {
    expect(watchIdCoz('99999999999999999999')).toBeNull()
  })
})

describe('uyariSayfalariniBirlestir', () => {
  const u = (id: number) => ({ id }) as Uyari

  it('sayfaları sırayla birleştirir', () => {
    const sonuc = uyariSayfalariniBirlestir([[u(5), u(4)], [u(3), u(2)]])
    expect(sonuc.map((x) => x.id)).toEqual([5, 4, 3, 2])
  })

  it('ofset kayması yüzünden iki sayfada gelen öğeyi TEK kez tutar (ilk görüleni)', () => {
    const ilk = { id: 4, mesaj: 'ilk' } as unknown as Uyari
    const tekrar = { id: 4, mesaj: 'tekrar' } as unknown as Uyari
    const sonuc = uyariSayfalariniBirlestir([[u(5), ilk], [tekrar, u(3)]])
    expect(sonuc.map((x) => x.id)).toEqual([5, 4, 3])
    expect(sonuc[1]).toBe(ilk)
  })

  it('boş girdide boş liste', () => {
    expect(uyariSayfalariniBirlestir([])).toEqual([])
    expect(uyariSayfalariniBirlestir([[]])).toEqual([])
  })
})
