/**
 * F3 — izleme detayında hedef durumu. Karar sunucuda (`hedefte` /
 * `eski_fiyatla_hedef_alti`); sayfa kartla aynı yardımcıyı (`hedefRozeti`) ve
 * aynı metni kullanır, fiyatı hedefle kendisi karşılaştırmaz.
 */
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { IzlemeDetay as IzlemeDetayTipi, UrunDetay } from '../api/tipler'
import IzlemeDetay from '../sayfalar/IzlemeDetay'
import { izlemeDetay, urunDetay } from './fabrika'

const izlemeVerisi: { deger: IzlemeDetayTipi | null } = { deger: null }

vi.mock('../api/kancalar', () => ({
  useIzleme: () => ({
    data: izlemeVerisi.deger, isLoading: false, isError: false, error: null,
    refetch: () => undefined, isFetching: false,
  }),
  useIzlemeGuncelle: () => ({ mutate: () => undefined, isPending: false, isError: false }),
  useIzlemeSil: () => ({ mutate: () => undefined, isPending: false, isError: false }),
  useSetler: () => ({ data: [] }),
}))
vi.mock('../bilesenler/FiyatGrafigi', () => ({ default: () => null }))
vi.mock('../bilesenler/KaynakOnerileri', () => ({ default: () => null }))
vi.mock('../bilesenler/KaynakTablosu', () => ({ default: () => null }))
vi.mock('../bilesenler/UyariKurulumu', () => ({ default: () => null }))
vi.mock('../bilesenler/YorumKarti', () => ({ default: () => null }))
vi.mock('../bilesenler/CsvIndir', () => ({ default: () => null }))
// E1 — Alım bölümü kendi kancalarını ister; bu testin konusu hedef durumu.
vi.mock('../bilesenler/AlimBolumu', () => ({ default: () => null }))

function detayCiz(
  guncel: number | null,
  hedef: number | null,
  durum: {
    hedefte?: boolean
    eski_fiyatla_hedef_alti?: boolean
    fiyat_durumu_gosterim?: string | null
    eski_fiyat_aciklamasi?: string | null
  } = {},
  urunEk: Partial<UrunDetay> = {},
) {
  izlemeVerisi.deger = izlemeDetay({
    id: 3, hedef_fiyat: hedef, etkin_fiyat: guncel,
    ...durum,
    urun: urunDetay({
      ad: 'Monitör', guncel_fiyat: guncel, guncel_satici: 'Mağaza', gecmis_gun: 0,
      ...urunEk,
    }),
  })
  return render(
    <MemoryRouter initialEntries={['/izleme/3']}>
      <Routes>
        <Route path="/izleme/:id" element={<IzlemeDetay />} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('İzleme detayı — hedef durumu (F3)', () => {
  it('sunucu hedefte dediyse 🎯 hedefte', () => {
    detayCiz(900, 1000, { hedefte: true })
    expect(screen.getByTestId('hedef-durumu').textContent).toBe('🎯 hedefte')
  })

  it('fiyat eskiyse hedefin altında olsa da hedefte demez, açıklama title\'da', () => {
    // Kontrol noktası 2 — açıklama sunucudan: sunucu 9 derse title 9 der.
    detayCiz(800, 1000, {
      eski_fiyatla_hedef_alti: true,
      eski_fiyat_aciklamasi: 'Fiyat 9 günden eski: hedefin altında görünse de hedefte sayılmadı',
    })
    const el = screen.getByTestId('hedef-durumu')
    expect(el.textContent).toBe('🕰 fiyat eski — hedefte sayılmadı')
    expect(el.getAttribute('title')).toContain('9 günden eski')
    expect(screen.queryByText('🎯 hedefte')).toBeNull()
  })

  it('hedefe uzaksa kalan mesafe', () => {
    detayCiz(1200, 1000)
    expect(screen.getByTestId('hedef-durumu').textContent).toMatch(/^hedefe .*200.* kaldı$/)
  })

  it('hedef ya da fiyat yoksa durum satırı yok', () => {
    detayCiz(null, 1000)
    expect(screen.queryByTestId('hedef-durumu')).toBeNull()
  })
})

describe('İzleme detayı — fiyat yaşı ve durumu (T2)', () => {
  it('fiyat yokken nedeni sunucunun metniyle gösterir', () => {
    detayCiz(null, 1000, { fiyat_durumu_gosterim: 'stokta yok' },
      { fiyat_durumu: 'stokta_yok', fiyat_durumu_metni: 'stokta yok' })
    expect(screen.getByTestId('fiyat-durumu').textContent).toBe('stokta yok')
  })

  it('yaş metni sunucudan; hedef "fiyat eski" dediyse sunucu durum notu vermez', () => {
    detayCiz(800, 1000, { eski_fiyatla_hedef_alti: true, fiyat_durumu_gosterim: null }, {
      fiyat_bayat_gun: 9, fiyat_yasi_metni: '9 gün önceki fiyat',
      fiyat_ts: '2026-11-25T09:00:00', fiyat_eski: true,
      fiyat_durumu: 'eski', fiyat_durumu_metni: 'fiyat eski',
    })
    expect(screen.getByText('9 gün önceki fiyat')).toBeTruthy()
    expect(screen.queryByTestId('fiyat-durumu')).toBeNull()
  })
})
