/**
 * T4 — arayüzün eskiden kendisi hesapladığı kurallar sunucu alanı oldu:
 * medyan farkı (`medyan_farki_yuzde`) ve yüzde düşüş uyarısının en az gün
 * eşiği (`yuzde_uyarisi_kullanilabilir`, `yuzde_uyarisi_kalan_gun`).
 * Bileşenler alanı gösterir; alan null iken fiyat ve medyan dolu olsa bile
 * farkı kendisi hesaplamaz.
 */
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import type { Izleme, UrunOzet } from '../api/tipler'
import IzlemeKarti from '../bilesenler/IzlemeKarti'
import IzlemeTablosu from '../bilesenler/IzlemeTablosu'
import UyariKurulumu from '../bilesenler/UyariKurulumu'
import Firsatlar from '../sayfalar/Firsatlar'
import { izleme as izlemeFabrika, urunOzet } from './fabrika'

vi.mock('../api/kancalar', async (asil) => ({
  ...(await asil<typeof import('../api/kancalar')>()),
  useIzlemeGuncelle: () => ({
    mutate: vi.fn(), isPending: false, isError: false, isSuccess: false, error: null,
  }),
}))

// Bu dosyanın ürünü: fiyatı ve medyanı dolu (eski formülle -%10 olurdu).
function izleme(urun: Partial<UrunOzet>): Izleme {
  return izlemeFabrika({
    id: 1,
    urun: urunOzet({
      ad: 'Kulaklık', guncel_fiyat: 900, medyan90: 1000, guncel_satici: 'magaza.com',
      sinyal: 'dip', ...urun,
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

function tablo(i: Izleme) {
  sar(
    <IzlemeTablosu
      izlemeler={[i]} kivilcimlar={{}} siralama="ad" onSiralaDegistir={() => {}}
    />,
  )
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('medyan farkı — sunucunun alanı', () => {
  it('kart alanı gösterir', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme({ medyan_farki_yuzde: -12.34 })} />)
    expect(screen.getByText('↓%12,3')).toBeTruthy()
  })

  it('kart: alan null iken fiyat ve medyan dolu olsa da fark yok', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme({ medyan_farki_yuzde: null })} />)
    expect(screen.queryByText(/medyana göre/)).toBeNull()
    expect(screen.queryByText(/%10,0/)).toBeNull()
  })

  it('tablo alanı gösterir; null iken tire', () => {
    tablo(izleme({ medyan_farki_yuzde: 7.25 }))
    expect(screen.getByText('↑%7,3')).toBeTruthy()
  })

  it('tablo: alan null iken fiyat ve medyan dolu olsa da fark yok', () => {
    tablo(izleme({ medyan_farki_yuzde: null }))
    expect(screen.queryByText(/%10,0/)).toBeNull()
  })

  it('Fırsatlar satırı alanı gösterir; null iken göstermez', async () => {
    const dolu = izlemeFabrika({
      id: 1, urun: urunOzet({ id: 1, ad: 'Dolu', sinyal: 'dip', medyan_farki_yuzde: -20 }),
    })
    const bos = izlemeFabrika({
      id: 2,
      urun: urunOzet({
        id: 2, ad: 'Bos', sinyal: 'dip', guncel_fiyat: 900, medyan90: 1000,
        medyan_farki_yuzde: null,
      }),
    })
    vi.spyOn(api, 'firsatlar').mockResolvedValue([dolu, bos])
    vi.spyOn(api, 'izlemeler').mockResolvedValue([dolu, bos])
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<Firsatlar />)
    expect(await screen.findByText('medyana göre ↓%20,0')).toBeTruthy()
    expect(screen.getAllByText(/medyana göre/)).toHaveLength(1)
  })
})

describe('yüzde düşüş uyarısı — en az gün eşiği sunucuda', () => {
  function kurulum(urun: Partial<UrunOzet>) {
    const i = izleme(urun)
    render(<UyariKurulumu izleme={i} urun={i.urun} />)
    return screen.getByRole('checkbox', { name: /Yüzde düşüş/ }) as HTMLInputElement
  }

  it('kullanılamıyorsa kutu kilitli ve kalan gün sunucudan', () => {
    const kutu = kurulum({
      gecmis_gun: 3, yuzde_uyarisi_kullanilabilir: false, yuzde_uyarisi_kalan_gun: 4,
    })
    expect(kutu.disabled).toBe(true)
    expect(screen.getByText(/~4 gün kaldı/)).toBeTruthy()
  })

  it('kalan gün gecmis_gun\'dan yeniden hesaplanmaz', () => {
    kurulum({ gecmis_gun: 3, yuzde_uyarisi_kullanilabilir: false, yuzde_uyarisi_kalan_gun: 9 })
    expect(screen.getByText(/~9 gün kaldı/)).toBeTruthy()
  })

  it('kalan gün yoksa genel cümle', () => {
    kurulum({ gecmis_gun: null, yuzde_uyarisi_kullanilabilir: false, yuzde_uyarisi_kalan_gun: null })
    expect(screen.getByText('Yeterli geçmiş birikince kullanılabilir.')).toBeTruthy()
  })

  it('alan doğruysa gün sayısı az görünse de kutu açık', () => {
    const kutu = kurulum({
      gecmis_gun: 0, yuzde_uyarisi_kullanilabilir: true, yuzde_uyarisi_kalan_gun: 0,
    })
    expect(kutu.disabled).toBe(false)
    expect(screen.queryByText(/gün kaldı/)).toBeNull()
  })
})
