/**
 * Panel: izleme ekleme hatası `role="alert"` ile ve ağ kopunca ham
 * "Failed to fetch" yerine anlaşılır cümleyle gösterilir.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import Panel from '../sayfalar/Panel'

function json(govde: unknown) {
  return Promise.resolve(new Response(JSON.stringify(govde), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  }))
}

beforeAll(() => {
  window.matchMedia = ((q: string) => ({
    matches: true, media: q, addEventListener() {}, removeEventListener() {},
    addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia
})

afterEach(() => vi.unstubAllGlobals())

describe('Panel — ekleme hatası', () => {
  it('ağ kopunca anlaşılır cümle ve role=alert', async () => {
    vi.stubGlobal('fetch', vi.fn((url: string, ayar?: RequestInit) => {
      if (url === '/api/izlemeler' && ayar?.method === 'POST') {
        return Promise.reject(new TypeError('Failed to fetch'))
      }
      if (url === '/api/sistem/ozet') {
        return json({ toplam_urun: 0, bayat_urun: 0, son_basarili_okuma: null, fiyati_eski_urun: 0 })
      }
      if (url.includes('kivilcim')) return json({})
      return json([])
    }))
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter><Panel /></MemoryRouter>
      </QueryClientProvider>,
    )
    fireEvent.change(await screen.findByPlaceholderText(/https?:\/\/|Ürün|bağlantı|link/i), {
      target: { value: 'https://magaza.example/urun' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Takibe al/ }))
    const kutu = await screen.findByRole('alert')
    expect(kutu.textContent).toBe('Sunucuya ulaşılamadı.')
  })
})
