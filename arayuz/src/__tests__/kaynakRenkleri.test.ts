import { describe, expect, it } from 'vitest'

import type { KaynakSerisi } from '../api/tipler'
import {
  anahtar, birlesikVeri, gorunurFiyatAraligi,
} from '../yardimcilar/kaynakRenkleri'

describe('anahtar', () => {
  it('kaynak id\'sini önekli bir sütun adına çevirir', () => {
    expect(anahtar(12)).toBe('k12')
  })
})

describe('birlesikVeri', () => {
  const seriler: KaynakSerisi[] = [
    { kaynak_id: 1, host: 'a.com', noktalar: [
      { gun: '2026-01-01', fiyat: 1000, stokta: true, medyan_farki_yuzde: null },
      { gun: '2026-01-02', fiyat: 950, stokta: true, medyan_farki_yuzde: null },
    ] },
    { kaynak_id: 2, host: 'b.com', noktalar: [
      { gun: '2026-01-02', fiyat: 1200, stokta: true, medyan_farki_yuzde: null },
    ] },
  ]

  it('tüm günlerin birleşimini, sıralı olarak döner', () => {
    const veri = birlesikVeri(seriler)
    expect(veri.map((r) => r.gun)).toEqual(['2026-01-01', '2026-01-02'])
  })

  it('her satırda yalnızca o gün verisi olan kaynakların sütunu dolu', () => {
    const veri = birlesikVeri(seriler)
    expect(veri[0]).toEqual({ gun: '2026-01-01', k1: 1000 })
    expect(veri[1]).toEqual({ gun: '2026-01-02', k1: 950, k2: 1200 })
  })

  it('boş seri listesinde boş tablo döner', () => {
    expect(birlesikVeri([])).toEqual([])
  })

  it('BACKLOG B4: stok-yok noktası (fiyat null) sütuna null olarak yazılır', () => {
    const stokYokluSeriler: KaynakSerisi[] = [
      { kaynak_id: 1, host: 'a.com', noktalar: [
        { gun: '2026-01-01', fiyat: null, stokta: false, medyan_farki_yuzde: null },
      ] },
    ]
    expect(birlesikVeri(stokYokluSeriler)).toEqual([
      { gun: '2026-01-01', k1: null },
    ])
  })
})

describe('gorunurFiyatAraligi', () => {
  const seriler: KaynakSerisi[] = [
    { kaynak_id: 1, host: 'ucuz.com', noktalar: [
      { gun: '2026-01-01', fiyat: 800, stokta: true, medyan_farki_yuzde: null },
      { gun: '2026-01-02', fiyat: 850, stokta: true, medyan_farki_yuzde: null },
    ] },
    { kaynak_id: 2, host: 'pahali.com', noktalar: [
      { gun: '2026-01-01', fiyat: 2000, stokta: true, medyan_farki_yuzde: null },
      { gun: '2026-01-02', fiyat: 2100, stokta: true, medyan_farki_yuzde: null },
    ] },
  ]

  it('tüm kaynaklar görünürken ikisinin de aralığını kapsar', () => {
    expect(gorunurFiyatAraligi(seriler, new Set())).toEqual({ enDusuk: 800, enYuksek: 2100 })
  })

  it('BACKLOG B3 kabul ölçütü: pahalı kaynak gizlenince aralık daralır', () => {
    expect(gorunurFiyatAraligi(seriler, new Set([2]))).toEqual({ enDusuk: 800, enYuksek: 850 })
  })

  it('ucuz kaynak gizlenince aralık yükselir', () => {
    expect(gorunurFiyatAraligi(seriler, new Set([1]))).toEqual({ enDusuk: 2000, enYuksek: 2100 })
  })

  it('hepsi gizlenince null döner', () => {
    expect(gorunurFiyatAraligi(seriler, new Set([1, 2]))).toBeNull()
  })

  it('BACKLOG B4: stok-yok noktalarının null fiyatı aralık hesabını bozmaz', () => {
    const stokYokluSeriler: KaynakSerisi[] = [
      { kaynak_id: 1, host: 'a.com', noktalar: [
        { gun: '2026-01-01', fiyat: 800, stokta: true, medyan_farki_yuzde: null },
        { gun: '2026-01-02', fiyat: null, stokta: false, medyan_farki_yuzde: null },
      ] },
    ]
    // Mutasyon süzgeci olmasa `Math.min(800, null)` `null`ı 0'a çevirip
    // `enDusuk: 0` verirdi.
    expect(gorunurFiyatAraligi(stokYokluSeriler, new Set()))
      .toEqual({ enDusuk: 800, enYuksek: 800 })
  })
})

