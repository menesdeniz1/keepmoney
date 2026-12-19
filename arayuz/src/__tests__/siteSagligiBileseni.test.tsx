import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import SiteSagligi from '../bilesenler/SiteSagligi'

function ciz(yanit: () => Response) {
  vi.stubGlobal('fetch', vi.fn(async () => yanit()))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <SiteSagligi />
    </QueryClientProvider>,
  )
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('SiteSagligi', () => {
  it('alan adı, oran, son durum ve göreli zaman gösterir', async () => {
    const onDkOnce = new Date(Date.now() - 10 * 60_000).toISOString().replace('Z', '')
    ciz(() => new Response(JSON.stringify([
      { domain: 'ornek.com', basarili: 39, basarisiz: 1, son_durum: 'OK',
        son_kontrol: onDkOnce, basari_orani: 97.5 },
      { domain: 'kotu.com', basarili: 1, basarisiz: 9, son_durum: 'ENGELLI',
        son_kontrol: null, basari_orani: 10 },
    ]), { status: 200 }))
    expect(await screen.findByText('ornek.com')).toBeTruthy()
    expect(screen.getByText('%97,5').dataset.seviye).toBe('iyi')
    expect(screen.getByText('%10').dataset.seviye).toBe('kotu')
    expect(screen.getByText('Okunuyor')).toBeTruthy()
    expect(screen.getByText('10 dk önce')).toBeTruthy()
    expect(screen.getByText('hiç denenmedi')).toBeTruthy()
  })

  it('boş liste için boş durum', async () => {
    ciz(() => new Response('[]', { status: 200 }))
    expect(await screen.findByText(/Henüz hiçbir siteden okuma yapılmadı/)).toBeTruthy()
  })

  it('hata durumunda mesaj ve tekrar dene', async () => {
    ciz(() => new Response(JSON.stringify({ detail: 'Sunucu hatası' }), { status: 500 }))
    expect((await screen.findByRole('alert')).textContent).toContain('Sunucu hatası')
    expect(screen.getByRole('button', { name: 'Tekrar dene' })).toBeTruthy()
  })
})
