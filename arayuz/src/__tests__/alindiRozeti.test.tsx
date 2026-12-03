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

function izleme(ek: Partial<Izleme> = {}): Izleme {
  return {
    id: 1,
    hedef_fiyat: null,
    acil_fiyat: null,
    aktif: true,
    kilitli: false,
    kilitli_fiyat: null,
    sustur_bitis: null,
    set_idler: [],
    dusus_yuzdesi: null,
    yeniden_kur_gun: null,
    son_bildirim_ts: null,
    kilit_ts: null,
    ek_maliyet: null,
    etkin_fiyat: 1000,
    hedefte: false,
    eski_fiyatla_hedef_alti: false,
    urun: {
      id: 1,
      ad: 'Kulaklık',
      kategori: null,
      guncel_fiyat: 1000,
      guncel_satici: 'magaza.com',
      puan: null,
      yorum_sayisi: null,
      son_kontrol: '2026-12-02T10:00:00',
      sinyal: null,
      dip90: null,
      medyan90: null,
      yuzdelik: null,
      gecmis_gun: null,
      fiyat_ts: null,
      fiyat_bayat_gun: null,
    },
    ...ek,
  }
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
