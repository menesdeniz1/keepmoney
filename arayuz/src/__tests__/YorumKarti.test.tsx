/**
 * Bilinmeyen sunucu değeri çökmesi: `trend_yonu` tipte olmayan bir değer
 * gelince eskiden `undefined` bir bileşen render ediliyor ve tüm sayfa
 * çöküyordu. Artık varsayılan ikon + metin.
 */
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { Baglam } from '../api/tipler'
import YorumKarti from '../bilesenler/YorumKarti'

function baglam(trend: string): Baglam {
  return {
    sinyal: 'ucuz',
    yorum: 'Fiyat medyanın altında.',
    dip90: 900,
    medyan90: 1000,
    tum_zamanlar_dibi: 850,
    yuzdelik: 60,
    trend_yonu: trend,
    gun_sayisi: 30,
    sahte_indirim: false,
  } as unknown as Baglam
}

describe('YorumKarti', () => {
  it('bilinen trendin metnini gösterir', () => {
    render(<YorumKarti baglam={baglam('dusuyor')} gecmisGun={30} />)
    expect(screen.getByText('Fiyat düşüş eğiliminde')).toBeTruthy()
  })

  it('bilinmeyen trend değerinde ÇÖKMEZ, varsayılan metni gösterir', () => {
    render(<YorumKarti baglam={baglam('dalgali')} gecmisGun={30} />)
    expect(screen.getByText('Eğilim belirsiz')).toBeTruthy()
    expect(screen.getByText('Fiyat medyanın altında.')).toBeTruthy()
  })
})
