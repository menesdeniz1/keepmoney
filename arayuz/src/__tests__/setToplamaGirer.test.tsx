/**
 * T3 — set üyesi toplama giriyor mu? Sebep ve metni SUNUCUDAN
 * (`servisler/setler.py::DISARIDA_METNI`); arayüz yalnızca gösterir.
 * K79 — karşılaştırmada `hedefte` değişmez, sebep onun yanında görünür.
 */
import { fireEvent, render, screen, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import KarsilastirmaTablosu from '../bilesenler/KarsilastirmaTablosu'
import Setler from '../sayfalar/Setler'
import { karsilastirmaSatiri, kmSet, setUyesi } from './fabrika'

const ESKI = 'fiyat eski, toplama girmiyor'
const YOK = 'fiyat yok, toplama girmiyor'
const ALINAMAZ = 'satın alınamıyor, toplama girmiyor'

afterEach(() => vi.unstubAllGlobals())

describe('KarsilastirmaTablosu — toplama girmeyen aday', () => {
  function ciz() {
    render(
      <MemoryRouter>
        <KarsilastirmaTablosu satirlar={[
          karsilastirmaSatiri({
            izleme_id: 1, ad: 'Giren', fiyat: 900, etkin_fiyat: 900, toplama_girer: true,
            hedef_fiyat: 1000, hedefe_uzaklik_tl: -100, hedefte: true,
          }),
          karsilastirmaSatiri({
            izleme_id: 2, ad: 'Stoksuz', fiyat: 700, etkin_fiyat: 700,
            hedef_fiyat: 1000, hedefe_uzaklik_tl: -300, hedefte: true,
            toplama_girer: false, disarida_sebebi: 'satin_alinamaz', disarida_metni: ALINAMAZ,
          }),
          karsilastirmaSatiri({
            izleme_id: 3, ad: 'Hedefsiz', fiyat: 800, etkin_fiyat: 800,
            toplama_girer: false, disarida_sebebi: 'eski_fiyat', disarida_metni: ESKI,
          }),
        ]} />
      </MemoryRouter>,
    )
  }

  it('STOKTA_YOK üyede "hedefte" kalır, sebep yanında', () => {
    ciz()
    const s = within(screen.getByTestId('karsilastirma-satiri-2'))
    expect(s.getByText('hedefte')).toBeTruthy()
    expect(s.getByText(ALINAMAZ)).toBeTruthy()
  })

  it('hedefi olmayan üyede de sebep görünür', () => {
    ciz()
    expect(within(screen.getByTestId('karsilastirma-satiri-3')).getByText(ESKI)).toBeTruthy()
  })

  it('toplama giren üyede sebep metni yok', () => {
    ciz()
    const s = within(screen.getByTestId('karsilastirma-satiri-1'))
    expect(s.queryByText(/toplama girmiyor/)).toBeNull()
  })
})

describe('Setler — üye satırı', () => {
  it('toplama girmeyen üyede sunucunun sebep metni görünür', async () => {
    const SET = kmSet({
      id: 1, ad: 'PC', toplam: 100, uye_sayisi: 3, eksik_uye: 2,
      uyeler: [
        setUyesi({ izleme_id: 10, ad: 'Klavye', fiyat: 100 }),
        setUyesi({
          izleme_id: 11, ad: 'Monitör', fiyat: 800,
          toplama_girer: false, disarida_sebebi: 'eski_fiyat', disarida_metni: ESKI,
        }),
        setUyesi({
          izleme_id: 12, ad: 'Fare', fiyat: null,
          toplama_girer: false, disarida_sebebi: 'fiyat_yok', disarida_metni: YOK,
        }),
      ],
    })
    vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(new Response(
      JSON.stringify(url === '/api/setler' ? [SET] : []),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    ))))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter><Setler /></MemoryRouter>
      </QueryClientProvider>,
    )
    fireEvent.click(await screen.findByRole('button', { name: /İçindekiler/ }))

    const satir = (ad: string) => within(screen.getByRole('link', { name: ad }).closest('li')!)
    expect(satir('Monitör').getByText(ESKI)).toBeTruthy()
    // Fiyatsız üyede eski "fiyat yok" yerine aynı sözün sebepli hâli — bir kez.
    expect(satir('Fare').getByText(YOK)).toBeTruthy()
    expect(satir('Fare').queryByText('fiyat yok')).toBeNull()
    expect(satir('Klavye').queryByText(/toplama girmiyor/)).toBeNull()
  })
})

describe('Setler — kart başlığı (bulgu 4)', () => {
  function ciz(set: ReturnType<typeof kmSet>) {
    vi.stubGlobal('fetch', vi.fn((url: string) => Promise.resolve(new Response(
      JSON.stringify(url === '/api/setler' ? [set] : []),
      { status: 200, headers: { 'Content-Type': 'application/json' } },
    ))))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter><Setler /></MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('başlık sunucunun özetini aynen gösterir, eksik sayısından cümle kurmaz', async () => {
    // eksik_uye bilerek özetle tutarsız: arayüz saysaydı "2 …" yazardı.
    ciz(kmSet({
      id: 1, ad: 'PC', uye_sayisi: 3, eksik_uye: 2,
      disarida_ozeti: 'sunucunun başlık metni',
    }))
    expect(await screen.findByText('3 ürün · sunucunun başlık metni')).toBeTruthy()
    expect(screen.queryByText(/okunamadı/)).toBeNull()
  })

  it('özet null ise eksik_uye > 0 olsa da başlıkta ek söz yok', async () => {
    ciz(kmSet({ id: 1, ad: 'PC', uye_sayisi: 3, eksik_uye: 1, disarida_ozeti: null }))
    expect(await screen.findByText('3 ürün')).toBeTruthy()
    expect(screen.queryByText(/okunamadı|toplama girmiyor/)).toBeNull()
  })
})
