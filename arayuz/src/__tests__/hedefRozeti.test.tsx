/**
 * F3 — "hedefte" kararı SUNUCUDA (`izleme.hedefte`). Fiyat hedefin altında
 * olsa da sunucu fiyatı eski bulduysa (`eski_fiyatla_hedef_alti`) arayüz
 * "hedefte" demez, "fiyat eski" der; sıralamada hedeftekilerin önüne geçmez.
 */
import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import type { Izleme } from '../api/tipler'
import IzlemeKarti from '../bilesenler/IzlemeKarti'
import IzlemeTablosu from '../bilesenler/IzlemeTablosu'
import { EK_MALIYET_ACIKLAMASI, hedefRozeti, tl } from '../yardimcilar/bicim'
import { izlemeleriSirala } from '../yardimcilar/siralama'

function izleme(
  id: number,
  guncel: number | null,
  hedef: number | null,
  durum: Partial<Pick<Izleme, 'hedefte' | 'eski_fiyatla_hedef_alti'>> = {},
): Izleme {
  return {
    id,
    hedef_fiyat: hedef,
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
    hedefte: false,
    eski_fiyatla_hedef_alti: false,
    ek_maliyet: null,
    etkin_fiyat: guncel,
    ...durum,
    urun: {
      id,
      ad: `Ürün ${id}`,
      kategori: null,
      guncel_fiyat: guncel,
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
  }
}

const HEDEFTE = izleme(1, 900, 1000, { hedefte: true })
const ESKI = izleme(2, 800, 1000, { eski_fiyatla_hedef_alti: true })
const UZAK = izleme(3, 1200, 1000)

function sar(ogeler: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ogeler}</MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('hedefRozeti', () => {
  it('kararı sunucu alanlarından okur, kendisi karşılaştırmaz', () => {
    expect(hedefRozeti(HEDEFTE)).toEqual({ tur: 'hedefte' })
    expect(hedefRozeti(ESKI)).toEqual({ tur: 'eski' })
    expect(hedefRozeti(UZAK)).toEqual({ tur: 'kalan', fark: 200 })
    // Fiyat hedefin altında ama sunucu hedefte demediyse 🎯 yok.
    expect(hedefRozeti(izleme(4, 800, 1000))).toEqual({ tur: 'kalan', fark: -200 })
    expect(hedefRozeti(izleme(5, null, 1000))).toBeNull()
    expect(hedefRozeti(izleme(6, 800, null))).toBeNull()
  })
})

describe('IzlemeKarti / IzlemeTablosu — hedef rozeti', () => {
  it('kart: hedefte → 🎯, eski fiyat → "fiyat eski"', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(
      <>
        <IzlemeKarti izleme={HEDEFTE} />
        <IzlemeKarti izleme={ESKI} />
      </>,
    )
    expect(screen.getAllByText('🎯 hedefte')).toHaveLength(1)
    const eski = screen.getByText('🕰 fiyat eski — hedefte sayılmadı')
    expect(eski.getAttribute('title')).toContain('7 günden eski')
  })

  it('tablo: eski fiyatlı satırda 🎯 yok', () => {
    sar(
      <IzlemeTablosu
        izlemeler={[HEDEFTE, ESKI]}
        kivilcimlar={{}}
        siralama="ad"
        onSiralaDegistir={() => {}}
      />,
    )
    expect(screen.getAllByText('🎯 hedefte')).toHaveLength(1)
    expect(screen.getByText('🕰 fiyat eski')).toBeTruthy()
  })
})

describe('izlemeleriSirala — hedef_yakinlik (F3)', () => {
  it('eski fiyatlı ürün negatif farkıyla hedeftekilerin önüne geçmez', () => {
    const hedefte = izleme(1, 990, 1000, { hedefte: true })       // −10
    const eski = izleme(2, 500, 1000, { eski_fiyatla_hedef_alti: true }) // −500 ama eski
    const sonuc = izlemeleriSirala([UZAK, eski, hedefte], 'hedef_yakinlik', undefined)
    expect(sonuc.map((i) => i.id)).toEqual([1, 2, 3])
  })
})

describe('ek maliyet (F5)', () => {
  it('kalan mesafe etkin fiyattan; ham fiyat hedefin altında ama etkin üstündeyse kalan', () => {
    const ekli = { ...izleme(7, 950, 1000), ek_maliyet: 100, etkin_fiyat: 1050 }
    expect(hedefRozeti(ekli)).toEqual({ tur: 'kalan', fark: 50 })
    const pahali = { ...izleme(8, 1200, 1000), ek_maliyet: 300, etkin_fiyat: 1500 }
    expect(hedefRozeti(pahali)).toEqual({ tur: 'kalan', fark: 500 })
  })

  it('kartta "ek maliyet dahil" satırı yalnızca ek maliyet varken', () => {
    vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
    sar(
      <>
        <IzlemeKarti izleme={{ ...izleme(9, 950, 1000), ek_maliyet: 100, etkin_fiyat: 1050 }} />
        <IzlemeKarti izleme={izleme(10, 950, 1000)} />
      </>,
    )
    const satirlar = screen.getAllByTestId('ek-maliyet-satiri')
    expect(satirlar).toHaveLength(1)
    expect(satirlar[0]?.textContent).toBe(`ek maliyet dahil ${tl(1050)}`)
    expect(satirlar[0]?.getAttribute('title')).toBe(EK_MALIYET_ACIKLAMASI)
  })

  it('tabloda da aynı satır', () => {
    sar(
      <IzlemeTablosu
        izlemeler={[{ ...izleme(11, 950, 1000), ek_maliyet: 100, etkin_fiyat: 1050 }, UZAK]}
        kivilcimlar={{}}
        siralama="ad"
        onSiralaDegistir={() => {}}
      />,
    )
    expect(screen.getAllByTestId('ek-maliyet-satiri')).toHaveLength(1)
  })
})
