/**
 * Kontrol noktası 2 — geçmiş iki günden azken grafik "ilk taramalar sürüyor"
 * demeyi yalnızca sunucu tarayıcının çalıştığını söylediğinde yapar
 * (`/api/sistem/ozet.tarayici_calisiyor`). Çalışmıyorsa ya da durum
 * bilinmiyorsa (yüklenmedi, hata, sunucu okuyamadı) iddia etmeyen metin.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import FiyatGrafigi from '../bilesenler/FiyatGrafigi'
import { grafikVeriYokMetni } from '../yardimcilar/grafikAraligi'
import { sistemOzeti } from './fabrika'

const CALISIYOR = 'Grafik için en az iki günlük veri gerekiyor — ilk taramalar sürüyor.'
const IDDIASIZ = 'Grafik için en az iki günlük veri gerekiyor — tarayıcı çalıştıkça veri birikir.'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('grafikVeriYokMetni', () => {
  it('yalnızca sunucu "çalışıyor" derse ilk taramalar sürüyor der', () => {
    expect(grafikVeriYokMetni(true)).toBe(CALISIYOR)
    expect(grafikVeriYokMetni(false)).toBe(IDDIASIZ)
    expect(grafikVeriYokMetni(null)).toBe(IDDIASIZ)
    expect(grafikVeriYokMetni(undefined)).toBe(IDDIASIZ)
  })
})

function ciz(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}>
      <FiyatGrafigi gecmis={[]} />
    </QueryClientProvider>,
  )
}

describe('FiyatGrafigi — veri yetersizken', () => {
  it('tarayıcı çalışıyorsa mevcut cümle aynen', async () => {
    vi.spyOn(api, 'sistemOzeti').mockResolvedValue(sistemOzeti({ tarayici_calisiyor: true }))
    ciz()
    expect(await screen.findByText(CALISIYOR)).toBeTruthy()
  })

  it('tarayıcı çalışmıyorsa iddia etmez', async () => {
    const cagri = vi.spyOn(api, 'sistemOzeti')
      .mockResolvedValue(sistemOzeti({ tarayici_calisiyor: false }))
    ciz()
    await vi.waitFor(() => expect(cagri).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.getByText(IDDIASIZ)).toBeTruthy()
    expect(screen.queryByText(CALISIYOR)).toBeNull()
  })

  it('özet yüklenirken ve hata verince iddia etmez', async () => {
    const cagri = vi.spyOn(api, 'sistemOzeti').mockRejectedValue(new Error('500'))
    ciz()
    // Yüklenirken.
    expect(screen.getByText(IDDIASIZ)).toBeTruthy()
    await vi.waitFor(() => expect(cagri).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    // Hata yerleştikten sonra.
    expect(screen.getByText(IDDIASIZ)).toBeTruthy()
    expect(screen.queryByText(CALISIYOR)).toBeNull()
  })

  it('sunucu durumu okuyamadıysa (null) iddia etmez', async () => {
    const cagri = vi.spyOn(api, 'sistemOzeti')
      .mockResolvedValue(sistemOzeti({ tarayici_calisiyor: null }))
    ciz()
    await vi.waitFor(() => expect(cagri).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(screen.getByText(IDDIASIZ)).toBeTruthy()
  })

  it('yeniden çekim hata verirse eski "çalışıyor" bilgisiyle iddia etmez', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const cagri = vi.spyOn(api, 'sistemOzeti')
      .mockResolvedValueOnce(sistemOzeti({ tarayici_calisiyor: true }))
      .mockRejectedValue(new Error('500'))
    ciz(qc)
    expect(await screen.findByText(CALISIYOR)).toBeTruthy()
    await qc.invalidateQueries()
    await vi.waitFor(() => expect(cagri).toHaveBeenCalledTimes(2))
    expect(await screen.findByText(IDDIASIZ)).toBeTruthy()
    expect(screen.queryByText(CALISIYOR)).toBeNull()
  })
})
