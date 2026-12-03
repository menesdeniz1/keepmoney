/**
 * Oturum uygulama AÇIKKEN düşünce (OTURUM_BITTI) ekran ANINDA giriş
 * sayfasına geçmeli. Eskiden `qc.clear()` App'in `useBen` gözlemcisini
 * silinmiş eski sorguya bağlı bırakıyordu: giriş ekranı ancak başka bir
 * sayfaya geçilince çıkıyordu. Gerçek `App`, sahte `fetch`.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import App from '../App'

const KULLANICI = {
  id: 1, eposta: 'a@b.com', telegram_bagli: false,
  eposta_dogrulandi: true, created_at: '2026-01-01T00:00:00',
}

function yanit(durum: number, govde: unknown) {
  return Promise.resolve(new Response(JSON.stringify(govde), {
    status: durum, headers: { 'Content-Type': 'application/json' },
  }))
}

beforeAll(() => {
  // Tema yardımcıları `matchMedia` ister; jsdom'da yok.
  window.matchMedia = ((q: string) => ({
    matches: true, media: q, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia
})

afterEach(() => vi.unstubAllGlobals())

describe('oturum süresi dolunca', () => {
  it('giriş ekranı ANINDA gelir ve istek sayısı artmaz', async () => {
    let oturumVar = true
    const cagrilar: string[] = []
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      cagrilar.push(url)
      if (url === '/api/auth/ben') {
        return oturumVar
          ? yanit(200, KULLANICI)
          : yanit(401, { detail: 'Geçersiz veya eksik oturum' })
      }
      if (url === '/api/auth/giris') {
        oturumVar = true
        return yanit(200, { erisim_tokeni: 'x' })
      }
      if (url === '/api/sistem/yapilandirma') return yanit(200, { eposta_gonderimi: true })
      // Oturum bittikten sonra korumalı her uç 401 döner.
      if (!oturumVar) return yanit(401, { detail: 'Geçersiz veya eksik oturum' })
      if (url.startsWith('/api/izlemeler')) return yanit(200, url.includes('kivilcim') ? {} : [])
      if (url === '/api/setler') return yanit(200, [])
      if (url === '/api/uyarilar/sayi') return yanit(200, { okunmamis: 0 })
      if (url === '/api/sistem/ozet') {
        return yanit(200, {
          toplam_urun: 0, bayat_urun: 0, son_basarili_okuma: null, fiyati_eski_urun: 0,
        })
      }
      return yanit(200, [])
    }))

    const qc = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: 60_000, refetchOnWindowFocus: false },
      },
    })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/']}>
          <App />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    await screen.findByText('Takip listem')
    // Oturum "dolar": sonraki her korumalı istek 401. Bir sorguyu bayatlatmak
    // 401'i ve OTURUM_BITTI olayını tetikler.
    oturumVar = false
    await qc.invalidateQueries({ queryKey: ['setler'] })

    // Sayfa değiştirmeden, kısa sürede giriş ekranı görünmeli.
    await waitFor(
      () => expect(screen.getByRole('button', { name: /Giriş yap/ })).toBeTruthy(),
      { timeout: 1000 },
    )

    // İstek yağmuru yok: giriş ekranı oturunca sayı sabit kalır.
    await new Promise((r) => setTimeout(r, 100))
    const once = cagrilar.length
    await new Promise((r) => setTimeout(r, 600))
    expect(cagrilar.length).toBe(once)

    // Yeniden giriş: panel geri gelir.
    fireEvent.change(screen.getByPlaceholderText('E-posta'), { target: { value: 'a@b.com' } })
    fireEvent.change(screen.getByPlaceholderText(/Parola/), { target: { value: 'parola1234' } })
    fireEvent.click(screen.getByRole('button', { name: /Giriş yap/ }))
    await screen.findByText('Takip listem')
  })
})
