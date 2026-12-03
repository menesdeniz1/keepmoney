/**
 * B1 — "N gün önceki fiyat" metni kartta ve tabloda yalnızca sunucu
 * `fiyat_bayat_gun`ü doldurduğunda görünür; arayüz kuralı yeniden
 * hesaplamaz (fiyat_ts eski olsa bile alan null ise metin yok).
 */
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import type { Izleme, UrunOzet } from '../api/tipler'
import IzlemeKarti from '../bilesenler/IzlemeKarti'
import IzlemeTablosu from '../bilesenler/IzlemeTablosu'
import { izleme as izlemeFabrika, urunOzet } from './fabrika'

// Bu dosyanın ürünü: fiyatlı, bugün kontrol edilmiş bir kulaklık.
function izleme(urun: Partial<UrunOzet>): Izleme {
  return izlemeFabrika({
    id: 1,
    urun: urunOzet({
      ad: 'Kulaklık',
      guncel_fiyat: 1000,
      guncel_satici: 'magaza.com',
      son_kontrol: '2026-12-02T10:00:00',
      ...urun,
    }),
  })
}

function sar(ogeler: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ogeler}</MemoryRouter>
    </QueryClientProvider>,
  )
}

const BAYAT = { fiyat_ts: '2026-08-23T09:00:00', fiyat_bayat_gun: 102 }

afterEach(() => {
  vi.restoreAllMocks()
})

describe('IzlemeKarti — fiyat yaşı', () => {
  it('fiyat_bayat_gun doluyken "N gün önceki fiyat" ve tam tarih başlığı', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme(BAYAT)} />)
    const metin = screen.getByText('102 gün önceki fiyat')
    expect(metin.getAttribute('title')).toContain('2026')
    expect(metin.getAttribute('title')).toContain('Ağustos')
  })

  it('fiyat_bayat_gun null iken metin yok (fiyat_ts eski olsa bile)', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme({ fiyat_ts: '2026-08-23T09:00:00' })} />)
    expect(screen.queryByText(/gün önceki fiyat/)).toBeNull()
  })
})

describe('IzlemeTablosu — fiyat yaşı', () => {
  function tablo(i: Izleme) {
    sar(
      <IzlemeTablosu
        izlemeler={[i]}
        kivilcimlar={{}}
        siralama="ad"
        onSiralaDegistir={() => {}}
      />,
    )
  }

  it('fiyat_bayat_gun doluyken fiyat hücresinde metin var', () => {
    tablo(izleme(BAYAT))
    expect(screen.getByText('102 gün önceki fiyat')).toBeTruthy()
  })

  it('fiyat_bayat_gun null iken metin yok', () => {
    tablo(izleme({}))
    expect(screen.queryByText(/gün önceki fiyat/)).toBeNull()
  })
})
