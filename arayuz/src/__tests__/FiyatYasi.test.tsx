/**
 * B1/T2 — "N gün önceki fiyat" ve fiyat durumu metni kartta, tabloda ve
 * detayda yalnızca sunucunun metninden (`fiyat_yasi_metni`,
 * `fiyat_durumu_metni`) görünür; arayüz kuralı yeniden hesaplamaz, metni
 * kendisi kurmaz (CLI ve bot aynı metni yazar).
 */
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import type { Izleme, UrunOzet } from '../api/tipler'
import FiyatDurumuNotu from '../bilesenler/FiyatDurumuNotu'
import IzlemeKarti from '../bilesenler/IzlemeKarti'
import IzlemeTablosu from '../bilesenler/IzlemeTablosu'
import Firsatlar from '../sayfalar/Firsatlar'
import { izleme as izlemeFabrika, urunOzet } from './fabrika'

// Bu dosyanın ürünü: fiyatlı, bugün kontrol edilmiş bir kulaklık.
function izleme(urun: Partial<UrunOzet>, ek: Partial<Izleme> = {}): Izleme {
  return izlemeFabrika({
    id: 1,
    urun: urunOzet({
      ad: 'Kulaklık',
      guncel_fiyat: 1000,
      guncel_satici: 'magaza.com',
      son_kontrol: '2026-12-02T10:00:00',
      ...urun,
    }),
    ...ek,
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

const BAYAT = {
  fiyat_ts: '2026-08-23T09:00:00',
  fiyat_bayat_gun: 102,
  fiyat_yasi_metni: '102 gün önceki fiyat',
}
const ESKI = {
  ...BAYAT, fiyat_eski: true, fiyat_durumu: 'eski' as const, fiyat_durumu_metni: 'fiyat eski',
}
const FIYATSIZ = {
  guncel_fiyat: null, fiyat_durumu: 'engelli' as const, fiyat_durumu_metni: 'bot duvarı',
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('IzlemeKarti — fiyat yaşı ve durumu', () => {
  it('fiyat_yasi_metni doluyken metin ve tam tarih başlığı', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme(BAYAT)} />)
    const metin = screen.getByText('102 gün önceki fiyat')
    expect(metin.getAttribute('title')).toContain('2026')
    expect(metin.getAttribute('title')).toContain('Ağustos')
  })

  it('metin sunucudan aynen: arayüz sayıdan cümle kurmaz', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme({ ...BAYAT, fiyat_yasi_metni: 'sunucu metni' })} />)
    expect(screen.getByText('sunucu metni')).toBeTruthy()
    expect(screen.queryByText(/gün önceki fiyat/)).toBeNull()
  })

  it('fiyat_yasi_metni null iken metin yok (fiyat_ts eski olsa bile)', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme({ fiyat_ts: '2026-08-23T09:00:00', fiyat_bayat_gun: 5 })} />)
    expect(screen.queryByText(/gün önceki fiyat/)).toBeNull()
  })

  it('fiyat yokken nedeni gösterir', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme(FIYATSIZ)} />)
    expect(screen.getByTestId('fiyat-durumu').textContent).toBe('bot duvarı')
  })

  it('eski fiyatta hedef rozeti yoksa "fiyat eski" notu görünür', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme(ESKI)} />)
    expect(screen.getByTestId('fiyat-durumu').textContent).toBe('fiyat eski')
  })

  it('hedef rozeti "fiyat eski" dediyse not tekrarlanmaz (CLI ve bot gibi)', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme(ESKI, { hedef_fiyat: 1100, eski_fiyatla_hedef_alti: true })} />)
    expect(screen.queryByTestId('fiyat-durumu')).toBeNull()
    expect(screen.getByText('🕰 fiyat eski — hedefte sayılmadı')).toBeTruthy()
  })

  it('kullanılabilir fiyatta durum notu yok', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<IzlemeKarti izleme={izleme({})} />)
    expect(screen.queryByTestId('fiyat-durumu')).toBeNull()
  })
})

describe('IzlemeTablosu — fiyat yaşı ve durumu', () => {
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

  it('fiyat_yasi_metni doluyken fiyat hücresinde metin var', () => {
    tablo(izleme(BAYAT))
    expect(screen.getByText('102 gün önceki fiyat')).toBeTruthy()
  })

  it('fiyat_yasi_metni null iken metin yok', () => {
    tablo(izleme({}))
    expect(screen.queryByText(/gün önceki fiyat/)).toBeNull()
  })

  it('fiyat yokken nedeni fiyat hücresinde', () => {
    tablo(izleme(FIYATSIZ))
    expect(screen.getByTestId('fiyat-durumu').textContent).toBe('bot duvarı')
  })
})

describe('FiyatDurumuNotu', () => {
  it('hedef rozeti "fiyat eski" dediyse eski notu tekrarlanmaz, başka neden kalır', () => {
    const { rerender } = render(<FiyatDurumuNotu urun={ESKI} eskiSoylendi />)
    expect(screen.queryByTestId('fiyat-durumu')).toBeNull()
    rerender(
      <FiyatDurumuNotu
        urun={{ fiyat_durumu: 'stokta_yok', fiyat_durumu_metni: 'stokta yok' }}
        eskiSoylendi
      />,
    )
    expect(screen.getByTestId('fiyat-durumu').textContent).toBe('stokta yok')
  })
})

describe('Fırsatlar — fiyat yaşı ve durumu', () => {
  it('fırsat satırı da sunucunun yaş ve durum metnini gösterir', async () => {
    const stoksuz = izleme({
      ...BAYAT, sinyal: 'dip', fiyat_durumu: 'stokta_yok', fiyat_durumu_metni: 'stokta yok',
    })
    vi.spyOn(api, 'firsatlar').mockResolvedValue([stoksuz])
    vi.spyOn(api, 'izlemeler').mockResolvedValue([stoksuz])
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<Firsatlar />)
    expect(await screen.findByText('102 gün önceki fiyat')).toBeTruthy()
    expect(screen.getByTestId('fiyat-durumu').textContent).toBe('stokta yok')
  })

  it('fiyat kullanılabilir ve bugün okunmuşsa ek metin yok', async () => {
    const taze = izleme({ sinyal: 'dip' })
    vi.spyOn(api, 'firsatlar').mockResolvedValue([taze])
    vi.spyOn(api, 'izlemeler').mockResolvedValue([taze])
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(<Firsatlar />)
    expect(await screen.findByText('Kulaklık')).toBeTruthy()
    expect(screen.queryByText(/gün önceki fiyat/)).toBeNull()
    expect(screen.queryByTestId('fiyat-durumu')).toBeNull()
  })
})
