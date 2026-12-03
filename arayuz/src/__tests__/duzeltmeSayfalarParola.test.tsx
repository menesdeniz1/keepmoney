/**
 * Parola BAYT sınırı: sunucu 72 BAYT uyguluyor, tarayıcının `maxLength`i
 * KARAKTER sayıyor — 40 "ş" = 80 bayt. Kayıt ve parola sıfırlamada gönderimden
 * ÖNCE yakalanıp sunucunun mesajıyla uyumlu Türkçe hata gösterilir.
 * Ayrıca giriş formunda hata kutusu `role="alert"` ve ağ hatası anlaşılır.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { parolaBaytSorunu } from '../api/istemci'
import Giris from '../sayfalar/Giris'
import ParolaSifirla from '../sayfalar/ParolaSifirla'

const UZUN = 'ş'.repeat(40) // 40 karakter, 80 bayt

function ciz(ui: React.ReactNode, adres = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[adres]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

function sahteFetch(yanit?: () => Promise<Response>) {
  const f = vi.fn((url: string) => {
    if (url === '/api/sistem/yapilandirma') {
      return Promise.resolve(new Response(JSON.stringify({ eposta_gonderimi: true }), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      }))
    }
    return yanit ? yanit() : Promise.resolve(new Response('{}', { status: 200 }))
  })
  vi.stubGlobal('fetch', f)
  return f
}

afterEach(() => vi.unstubAllGlobals())

describe('parolaBaytSorunu', () => {
  it('72 bayta kadar sorun yok; ötesinde sunucuyla uyumlu mesaj', () => {
    expect(parolaBaytSorunu('a'.repeat(72))).toBeNull()
    expect(parolaBaytSorunu('ş'.repeat(36))).toBeNull() // tam 72 bayt
    expect(parolaBaytSorunu(UZUN)).toMatch(/en fazla 72 bayt/)
    expect(parolaBaytSorunu(UZUN)).toMatch(/2 bayt/)
  })
})

describe('Giris — kayıt', () => {
  it('72 bayttan uzun parolayı GÖNDERMEDEN reddeder', async () => {
    const f = sahteFetch()
    ciz(<Giris />)
    fireEvent.click(screen.getByRole('button', { name: /Hesabım yok/ }))
    fireEvent.change(screen.getByPlaceholderText('E-posta'), { target: { value: 'a@b.com' } })
    fireEvent.change(screen.getByPlaceholderText(/Parola/), { target: { value: UZUN } })
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: /Hesap oluştur/ }))

    const kutu = await screen.findByRole('alert')
    expect(kutu.textContent).toMatch(/en fazla 72 bayt/)
    expect(f.mock.calls.some(([u]) => String(u).includes('/auth/kayit'))).toBe(false)
  })
})

describe('Giris — hata kutusu', () => {
  it('ağ kopunca "Failed to fetch" yerine anlaşılır cümle, role=alert', async () => {
    sahteFetch(() => Promise.reject(new TypeError('Failed to fetch')))
    ciz(<Giris />)
    fireEvent.change(screen.getByPlaceholderText('E-posta'), { target: { value: 'a@b.com' } })
    fireEvent.change(screen.getByPlaceholderText(/Parola/), { target: { value: 'parola1234' } })
    fireEvent.click(screen.getByRole('button', { name: /Giriş yap/ }))

    const kutu = await screen.findByRole('alert')
    expect(kutu.textContent).toBe('Sunucuya ulaşılamadı.')
  })
})

describe('ParolaSifirla', () => {
  it('72 bayttan uzun parolayı GÖNDERMEDEN reddeder', async () => {
    const f = sahteFetch()
    ciz(<ParolaSifirla />, '/parola-sifirla?token=abcdefghijklmnopqrstu')
    fireEvent.change(screen.getByPlaceholderText(/Yeni parola \(en az/), { target: { value: UZUN } })
    fireEvent.change(screen.getByPlaceholderText(/Yeni parola \(tekrar/), { target: { value: UZUN } })
    fireEvent.click(screen.getByRole('button', { name: /Parolayı değiştir/ }))

    const kutu = await screen.findByRole('alert')
    expect(kutu.textContent).toMatch(/en fazla 72 bayt/)
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u).includes('/auth/parola/sifirla'))).toBe(false))
  })
})
