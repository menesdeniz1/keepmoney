/**
 * F3 — izleme detayında hedef durumu. Karar sunucuda (`hedefte` /
 * `eski_fiyatla_hedef_alti`); sayfa kartla aynı yardımcıyı (`hedefRozeti`) ve
 * aynı metni kullanır, fiyatı hedefle kendisi karşılaştırmaz.
 */
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { IzlemeDetay as IzlemeDetayTipi } from '../api/tipler'
import IzlemeDetay from '../sayfalar/IzlemeDetay'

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
  durum: { hedefte?: boolean; eski_fiyatla_hedef_alti?: boolean } = {},
) {
  izlemeVerisi.deger = {
    id: 3, hedef_fiyat: hedef, acil_fiyat: null, aktif: true, kilitli: false,
    kilitli_fiyat: null, sustur_bitis: null, set_idler: [], dusus_yuzdesi: null,
    yeniden_kur_gun: null, son_bildirim_ts: null,
    hedefte: false, eski_fiyatla_hedef_alti: false, ek_maliyet: null, etkin_fiyat: guncel,
    ...durum,
    urun: {
      ad: 'Monitör', guncel_fiyat: guncel, guncel_satici: 'Mağaza', son_kontrol: null,
      puan: null, yorum_sayisi: null, kaynaklar: [], gecmis: [], seriler: [],
      baglam: null, gecmis_gun: 0, fiyat_ts: null, fiyat_bayat_gun: null,
    },
  } as unknown as IzlemeDetayTipi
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
    detayCiz(800, 1000, { eski_fiyatla_hedef_alti: true })
    const el = screen.getByTestId('hedef-durumu')
    expect(el.textContent).toBe('🕰 fiyat eski — hedefte sayılmadı')
    expect(el.getAttribute('title')).toContain('7 günden eski')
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
