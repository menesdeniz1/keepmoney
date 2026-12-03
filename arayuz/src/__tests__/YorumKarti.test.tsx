/**
 * Bilinmeyen sunucu değeri çökmesi: `trend_yonu` tipte olmayan bir değer
 * gelince eskiden `undefined` bir bileşen render ediliyor ve tüm sayfa
 * çöküyordu. Artık varsayılan ikon + metin.
 */
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { Baglam, TrendYonu } from '../api/tipler'
import YorumKarti from '../bilesenler/YorumKarti'
import { baglam as baglamFabrika } from './fabrika'

function baglam(trend: string): Baglam {
  return baglamFabrika({
    sinyal: 'ucuz',
    yorum: 'Fiyat medyanın altında.',
    dip90: 900,
    medyan90: 1000,
    tum_zamanlar_dibi: 850,
    yuzdelik: 60,
    // Bilerek tipte olmayan değer de verilebilir (bilinmeyen sunucu değeri).
    trend_yonu: trend as TrendYonu,
    gun_sayisi: 30,
    sahte_indirim: false,
  })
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
