/**
 * Ayarlar: Telegram bağlantı süresi sunucudan gelir (sabit "10 dakika" değil),
 * hesap silme parolası bir <form> içinde (Enter ile gönderilir), hatalar
 * `role="alert"` ile ve ağ kopunca anlaşılır cümleyle gösterilir.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import Ayarlar from '../sayfalar/Ayarlar'
import { kullanici } from './fabrika'

const KULLANICI = kullanici({
  eposta: 'a@b.com', eposta_dogrulandi: true, created_at: '2026-01-01T00:00:00',
})

function json(durum: number, govde: unknown) {
  return Promise.resolve(new Response(JSON.stringify(govde), {
    status: durum, headers: { 'Content-Type': 'application/json' },
  }))
}

function ciz(ozel: (url: string, ayar?: RequestInit) => Promise<Response> | null) {
  const f = vi.fn((url: string, ayar?: RequestInit) => {
    const y = ozel(url, ayar)
    if (y) return y
    if (url === '/api/auth/ben') return json(200, KULLANICI)
    if (url === '/api/sistem/yapilandirma') return json(200, { eposta_gonderimi: true })
    return json(200, {})
  })
  vi.stubGlobal('fetch', f)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><Ayarlar /></MemoryRouter>
    </QueryClientProvider>,
  )
  return f
}

afterEach(() => vi.unstubAllGlobals())

describe('Ayarlar', () => {
  it('Telegram bağlantı süresi API yanıtından gelir', async () => {
    ciz((url) => url === '/api/auth/telegram/baglanti'
      ? json(200, { baglanti: 'https://t.me/bot?start=abc', gecerlilik_dk: 25 })
      : null)
    fireEvent.click(await screen.findByRole('button', { name: "Telegram'a bağla" }))
    const metin = await screen.findByText(/dakika geçerli/)
    expect(metin.textContent).toMatch(/25 dakika geçerli/)
    expect(metin.textContent).not.toMatch(/10 dakika/)
  })

  it('bağlantı üretimi ağ hatasında anlaşılır cümle, role=alert', async () => {
    ciz((url) => url === '/api/auth/telegram/baglanti'
      ? Promise.reject(new TypeError('Failed to fetch'))
      : null)
    fireEvent.click(await screen.findByRole('button', { name: "Telegram'a bağla" }))
    const kutu = await screen.findByRole('alert')
    expect(kutu.textContent).toBe('Sunucuya ulaşılamadı.')
  })

  it('hesap silme parolası form içinde: Enter (submit) ile gönderilir', async () => {
    const f = ciz((url, ayar) => url === '/api/auth/hesap' && ayar?.method === 'DELETE'
      ? json(400, { detail: 'Parola hatalı' })
      : null)
    fireEvent.click(await screen.findByRole('button', { name: /Hesabımı silmek istiyorum/ }))
    const alan = screen.getByPlaceholderText(/Onaylamak için parolanı yaz/) as HTMLInputElement
    fireEvent.change(alan, { target: { value: 'parola1234' } })
    const form = alan.closest('form')
    expect(form).not.toBeNull()
    fireEvent.submit(form!)

    const kutu = await screen.findByRole('alert')
    expect(kutu.textContent).toBe('Parola hatalı')
    await waitFor(() => {
      const cagri = f.mock.calls.find(([u]) => u === '/api/auth/hesap')
      expect(cagri).toBeDefined()
      expect(JSON.parse((cagri![1] as RequestInit).body as string)).toEqual({ parola: 'parola1234' })
    })
  })

  it('parola boşken form gönderilse de istek atılmaz', async () => {
    const f = ciz(() => null)
    fireEvent.click(await screen.findByRole('button', { name: /Hesabımı silmek istiyorum/ }))
    const alan = screen.getByPlaceholderText(/Onaylamak için parolanı yaz/)
    fireEvent.submit(alan.closest('form')!)
    expect(f.mock.calls.some(([u]) => u === '/api/auth/hesap')).toBe(false)
  })
})
