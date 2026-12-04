/**
 * F6 — tek satıcı notu. Karar sunucuda (`tek_satici_notu`); arayüz yalnızca
 * alanı okur, yeniden hesaplamaz. İki yüz: set karşılaştırma tablosu ve
 * izleme detayındaki pazar satırı.
 */
import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { IzlemeDetay as IzlemeDetayTipi, Kaynak, KarsilastirmaSatiri } from '../api/tipler'
import KarsilastirmaTablosu from '../bilesenler/KarsilastirmaTablosu'
import IzlemeDetay from '../sayfalar/IzlemeDetay'
import {
  izlemeDetay, kaynak as kaynakFabrika, karsilastirmaSatiri, urunDetay,
} from './fabrika'

// ── İzleme detayı: veri kancası ve sayfanın ağır alt bileşenleri sahte ──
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
vi.mock('../bilesenler/AlimBolumu', () => ({ default: () => null }))

// Bu dosyanın kaynağı: tek satıcı notu geçerli bir toplayıcı (akakce) kaynağı.
function kaynak(ek: Partial<Kaynak>): Kaynak {
  return kaynakFabrika({
    id: 7, url: 'https://akakce.com/u', host: 'akakce.com', satici: 'Mağaza',
    son_fiyat: 10000, cikis_url: 'https://akakce.com/u',
    satici_sayisi: 5, ikinci_fiyat: 11200, ikinci_fark_yuzde: 12, tek_satici_notu: true,
    ...ek,
  })
}

function detayCiz(k: Kaynak) {
  izlemeVerisi.deger = izlemeDetay({
    id: 3,
    urun: urunDetay({
      ad: 'Monitör', guncel_fiyat: 10000, guncel_satici: 'Mağaza', kaynaklar: [k],
      gecmis_gun: 0,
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

describe('İzleme detayı — tek satıcı notu', () => {
  it('not geçerliyse fark yüzdesiyle görünür', () => {
    detayCiz(kaynak({}))
    expect(screen.getByTestId('tek-satici-7').textContent).toContain(
      'fiyat tek satıcıya bağlı (2. satıcı %12,0 pahalı)')
  })

  it('not geçerli değilse görünmez', () => {
    detayCiz(kaynak({ ikinci_fiyat: 10500, ikinci_fark_yuzde: 5, tek_satici_notu: false }))
    expect(screen.queryByTestId('tek-satici-7')).toBeNull()
    expect(screen.getByText(/5 satıcı/)).toBeTruthy()
  })

  it('güçlü uyarı varken not ayrıca yazılmaz', () => {
    detayCiz(kaynak({
      ikinci_fiyat: 16000, ikinci_fark_yuzde: 60, tek_satici_belirgin_ucuz: true,
    }))
    expect(screen.queryByTestId('tek-satici-7')).toBeNull()
    expect(screen.getByText(/tek satıcı belirgin ucuz/)).toBeTruthy()
  })

  // T4 — 1,5 kat eşiği sunucuda (`tek_satici_belirgin_ucuz`); arayüz
  // fiyatlardan yeniden hesaplamaz.
  it('güçlü uyarı alanı yanlışsa fiyat 1,5 katı aşsa da yazılmaz, not görünür', () => {
    detayCiz(kaynak({
      ikinci_fiyat: 16000, ikinci_fark_yuzde: 60, tek_satici_belirgin_ucuz: false,
    }))
    expect(screen.queryByText(/tek satıcı belirgin ucuz/)).toBeNull()
    expect(screen.getByTestId('tek-satici-7').textContent).toContain(
      'fiyat tek satıcıya bağlı (2. satıcı %60,0 pahalı)')
  })

  it('güçlü uyarı alanı doğruysa fiyatlar eşiği aşmasa da yazılır', () => {
    detayCiz(kaynak({ tek_satici_belirgin_ucuz: true }))
    expect(screen.getByText(/tek satıcı belirgin ucuz/)).toBeTruthy()
    expect(screen.queryByTestId('tek-satici-7')).toBeNull()
  })
})

// ── Karşılaştırma tablosu ──

// Bu dosyanın satırı: fiyatlı, tek satıcı notu geçerli bir aday.
function satir(ek: Partial<KarsilastirmaSatiri>): KarsilastirmaSatiri {
  return karsilastirmaSatiri({
    izleme_id: 1, ad: 'Monitör A', fiyat: 10000, toplama_girer: true, satici: 'magaza.com',
    kaynak_durumu: 'OK', satici_sayisi: 4,
    ikinci_fiyat: 11200, ikinci_fark_yuzde: 12, tek_satici_notu: true,
    ...ek,
  })
}

function tabloCiz(satirlar: KarsilastirmaSatiri[]) {
  return render(
    <MemoryRouter>
      <KarsilastirmaTablosu satirlar={satirlar} />
    </MemoryRouter>,
  )
}

describe('Karşılaştırma tablosu — tek satıcı notu', () => {
  it('sunucu alanı doğruysa not görünür', () => {
    tabloCiz([satir({})])
    expect(screen.getByTestId('tek-satici-1').textContent).toContain('fiyat tek satıcıya bağlı')
  })

  it('sunucu alanı yanlışsa görünmez — fark büyük olsa da yeniden hesaplanmaz', () => {
    tabloCiz([satir({ ikinci_fark_yuzde: 40, tek_satici_notu: false })])
    expect(screen.queryByTestId('tek-satici-1')).toBeNull()
    expect(screen.getByText('2. satıcı %40 pahalı')).toBeTruthy()
  })
})
