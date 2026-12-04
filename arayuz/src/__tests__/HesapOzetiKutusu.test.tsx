/**
 * T1 — panelin hesap özeti kutusu: sayıları sunucudan (`hesap`) olduğu gibi
 * gösterir, kendisi saymaz; toplam dışı döküm yalnızca sıfır olmayan
 * nedenlerle; izleme yoksa ya da uç hata verirse kutu yok.
 */
import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import Panel from '../sayfalar/Panel'
import { tl } from '../yardimcilar/bicim'
import { hesapOzeti, izleme, sistemOzeti } from './fabrika'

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
  vi.spyOn(api, 'kivilcimlar').mockResolvedValue({})
  vi.spyOn(api, 'setler').mockResolvedValue([])
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('Panel — hesap özeti kutusu (T1)', () => {
  it('sunucunun sayılarını gösterir; izleme listesinden yeniden saymaz', async () => {
    // Liste tek izleme dönüyor ama kutu sunucunun özetindeki 6'yı yazmalı:
    // sayım arayüzde değil, `hesap_ozeti`nde.
    vi.spyOn(api, 'izlemeler').mockResolvedValue([izleme()])
    vi.spyOn(api, 'sistemOzeti').mockResolvedValue(sistemOzeti({
      hesap: hesapOzeti({
        izlenen: 6, aktif: 5, duraklatilmis: 1, alinmis: 1, hedefte: 1,
        fiyatsiz: 1, fiyati_eski: 1, liste_toplami: 1900.5, toplama_giren: 2,
        disarida_kalan: 4, disarida_duraklatilmis: 1, disarida_alinmis: 1,
        disarida_fiyatsiz: 1, disarida_fiyati_eski: 1,
      }),
    }))
    paneliAc()
    const kutu = await screen.findByTestId('hesap-ozeti')
    expect(kutu.textContent).toContain('İzlenen: 6')
    expect(kutu.textContent).toContain('Hedefte: 1')
    expect(kutu.textContent).toContain(`Liste toplamı: ${tl(1900.5)} (2 ürün)`)
    expect(kutu.textContent).toContain(
      'Toplam dışı: 4 (1 duraklatılmış, 1 alınmış, 1 fiyatsız, 1 fiyatı eski)')
  })

  it('toplam dışı yoksa döküm satırı yok; sıfır nedenler yazılmaz', async () => {
    vi.spyOn(api, 'izlemeler').mockResolvedValue([izleme()])
    vi.spyOn(api, 'sistemOzeti').mockResolvedValue(sistemOzeti({
      hesap: hesapOzeti({ izlenen: 2, aktif: 2, liste_toplami: 300, toplama_giren: 2 }),
    }))
    paneliAc()
    const kutu = await screen.findByTestId('hesap-ozeti')
    expect(kutu.textContent).not.toContain('Toplam dışı')
  })

  it('hiç izleme yoksa kutu çizilmez', async () => {
    vi.spyOn(api, 'izlemeler').mockResolvedValue([])
    const cagri = vi.spyOn(api, 'sistemOzeti').mockResolvedValue(sistemOzeti())
    paneliAc()
    await waitFor(() => expect(cagri).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByTestId('hesap-ozeti')).toBeNull()
  })

  it('uç hata verirse kutu yok, panel yine çizilir', async () => {
    vi.spyOn(api, 'izlemeler').mockResolvedValue([])
    const cagri = vi.spyOn(api, 'sistemOzeti').mockRejectedValue(new Error('500'))
    paneliAc()
    await waitFor(() => expect(cagri).toHaveBeenCalled())
    expect(await screen.findByText('Takip listem')).toBeTruthy()
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.queryByTestId('hesap-ozeti')).toBeNull()
  })
})
