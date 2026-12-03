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

function izleme(urun: Partial<UrunOzet>): Izleme {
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
    hedefte: false,
    eski_fiyatla_hedef_alti: false,
    kilit_ts: null,
    ek_maliyet: null,
    etkin_fiyat: urun.guncel_fiyat === undefined ? 1000 : urun.guncel_fiyat,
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
      ...urun,
    },
  }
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
