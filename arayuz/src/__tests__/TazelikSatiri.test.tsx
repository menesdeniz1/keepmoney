/**
 * B1 — panelin üstündeki tazelik satırı: taze (silik), 24 saatten eski
 * (uyarı tonu), hiç okuma yok, uç hata (satır hiç yok, panel çalışıyor).
 */
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import type { SistemOzeti } from '../api/tipler'
import Panel from '../sayfalar/Panel'
import { sistemOzeti } from './fabrika'

const SAAT = 60 * 60 * 1000

/** Sunucunun biçimi: naive UTC, sonda `Z` yok. */
function onceIso(ms: number): string {
  return new Date(Date.now() - ms).toISOString().replace('Z', '')
}

function ozet(parca: Partial<SistemOzeti>): SistemOzeti {
  return sistemOzeti({ toplam_urun: 3, ...parca })
}

function paneliAc() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Panel />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.stubGlobal('matchMedia', (sorgu: string) => ({
    matches: false,
    media: sorgu,
    addEventListener: () => {},
    removeEventListener: () => {},
  }))
  vi.spyOn(api, 'izlemeler').mockResolvedValue([])
  vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
  vi.spyOn(api, 'setler').mockResolvedValue([])
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('Panel — tazelik satırı', () => {
  it('taze: son okuma ve eski ürün sayısı, silik tonda', async () => {
    vi.spyOn(api, 'sistemOzeti').mockResolvedValue(
      ozet({ son_basarili_okuma: onceIso(2 * SAAT), fiyati_eski_urun: 13, fiyat_eski_gun: 7 }),
    )
    paneliAc()
    const satir = await screen.findByTestId('tazelik-satiri')
    expect(satir.textContent).toBe(
      'Son başarılı okuma 2 saat önce · 13 ürünün fiyatı 7 günden eski')
    expect(satir.className).toContain('text-slate-400')
    expect(satir.className).not.toContain('amber')
  })

  it('"N günden eski" eşiği sunucudan: sunucu 9 derse metin 9 gün der', async () => {
    vi.spyOn(api, 'sistemOzeti').mockResolvedValue(
      ozet({ son_basarili_okuma: onceIso(2 * SAAT), fiyati_eski_urun: 2, fiyat_eski_gun: 9 }),
    )
    paneliAc()
    const satir = await screen.findByTestId('tazelik-satiri')
    expect(satir.textContent).toBe(
      'Son başarılı okuma 2 saat önce · 2 ürünün fiyatı 9 günden eski')
  })

  it('24 saatten eski: uyarı tonunda; eski ürün yoksa sayı yazılmaz', async () => {
    vi.spyOn(api, 'sistemOzeti').mockResolvedValue(
      ozet({ son_basarili_okuma: onceIso(50 * SAAT), fiyati_eski_urun: 0 }),
    )
    paneliAc()
    const satir = await screen.findByTestId('tazelik-satiri')
    expect(satir.textContent).toBe('Son başarılı okuma 2 gün önce')
    expect(satir.className).toContain('amber')
  })

  it('hiç okuma yoksa bunu söyler', async () => {
    vi.spyOn(api, 'sistemOzeti').mockResolvedValue(ozet({ son_basarili_okuma: null }))
    paneliAc()
    const satir = await screen.findByTestId('tazelik-satiri')
    expect(satir.textContent).toBe('Henüz hiç başarılı fiyat okuması yok')
  })

  it('uç hata verirse satır yok, panel yine çizilir', async () => {
    const cagri = vi.spyOn(api, 'sistemOzeti').mockRejectedValue(new Error('500'))
    paneliAc()
    await waitFor(() => expect(cagri).toHaveBeenCalled())
    expect(await screen.findByText('Takip listem')).toBeTruthy()
    // Hata yerleşsin diye bir mikro görev bekle; satır hâlâ yok.
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByTestId('tazelik-satiri')).toBeNull()
  })
})
