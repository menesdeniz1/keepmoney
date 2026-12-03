/**
 * E1 — "Aldım" denmiş (kilitli) izleme panelde, kartta da tabloda da
 * "🧾 Alındı" rozetiyle görünür; kilitsizde rozet yok.
 */
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import type { Izleme } from '../api/tipler'
import IzlemeKarti from '../bilesenler/IzlemeKarti'
import IzlemeTablosu from '../bilesenler/IzlemeTablosu'
import { izleme as izlemeFabrika, urunOzet } from './fabrika'

// Bu dosyanın ürünü: 1000 TL'lik, bugün kontrol edilmiş bir kulaklık.
function izleme(ek: Partial<Izleme> = {}): Izleme {
  return izlemeFabrika({
    id: 1,
    etkin_fiyat: 1000,
    urun: urunOzet({
      ad: 'Kulaklık',
      guncel_fiyat: 1000,
      guncel_satici: 'magaza.com',
      son_kontrol: '2026-12-02T10:00:00',
    }),
    ...ek,
  })
}

const ALINMIS = { kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T10:00:00' }

function sar(ogeler: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ogeler}</MemoryRouter>
    </QueryClientProvider>,
  )
}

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

afterEach(() => {
  vi.restoreAllMocks()
})

describe('"🧾 Alındı" rozeti', () => {
  it('kartta kilitliyken görünür', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme(ALINMIS)} />)
    // Ödenen fiyat aynı etikette; ayrı "sabit" etiketi artık yok.
    const rozet = screen.getByText(/🧾 Alındı/)
    expect(rozet.textContent).toContain('·')
    expect(screen.queryByText(/sabit/)).toBeNull()
  })

  it('kartta kilitsizken yok', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme()} />)
    expect(screen.queryByText(/Alındı/)).toBeNull()
  })

  it('tabloda kilitliyken ad hücresinde görünür', () => {
    tablo(izleme(ALINMIS))
    const rozet = screen.getByText('🧾 Alındı')
    expect(rozet.closest('td')?.textContent).toContain('Kulaklık')
  })

  it('tabloda kilitsizken yok', () => {
    tablo(izleme())
    expect(screen.queryByText(/Alındı/)).toBeNull()
  })
})
