/**
 * "Hepsini okundu işaretle" düğmesi yalnızca YÜKLENEN sayfalara bakıyordu:
 * ilk 50 bildirim okunmuşsa, daha eskilerde okunmamış olsa bile düğme pasifti.
 * Pasiflik artık okunmamış SAYISINA (`/uyarilar/sayi`) bağlı.
 */
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import Uyarilar from '../sayfalar/Uyarilar'
import { uyari as uyariFabrika } from './fabrika'

function uyari(id: number) {
  return uyariFabrika({
    id, tur: 'HEDEF', baslik: `Uyarı ${id}`, mesaj: 'm', okundu: true,
    created_at: '2026-01-01T00:00:00',
  })
}

function json(govde: unknown) {
  return Promise.resolve(new Response(JSON.stringify(govde), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  }))
}

function ciz(okunmamis: number, ilkSayfa: unknown[]) {
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (url === '/api/uyarilar/sayi') return json({ okunmamis })
    if (url.startsWith('/api/uyarilar?')) return json(ilkSayfa)
    return json([])
  }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><Uyarilar /></MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('Uyarilar — "Hepsini okundu işaretle"', () => {
  it('yüklenen sayfada okunmamış yok ama sayı > 0 ise etkin', async () => {
    ciz(3, Array.from({ length: 50 }, (_, i) => uyari(i + 1)))
    await screen.findByText('Uyarı 1')
    const dugme = screen.getByRole('button', { name: 'Hepsini okundu işaretle' })
    await waitFor(() => expect((dugme as HTMLButtonElement).disabled).toBe(false))
  })

  it('okunmamış sayısı 0 ve yüklenenlerde de yoksa pasif', async () => {
    ciz(0, [uyari(1)])
    await screen.findByText('Uyarı 1')
    // Sayı yanıtının oturması için kısa bekleme.
    await new Promise((r) => setTimeout(r, 50))
    const dugme = screen.getByRole('button', { name: 'Hepsini okundu işaretle' })
    expect((dugme as HTMLButtonElement).disabled).toBe(true)
  })
})
