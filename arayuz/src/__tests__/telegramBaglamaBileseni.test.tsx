/**
 * Bağlama panelinin davranışı: sunucunun kalan süresinden geri sayım,
 * HER ZAMAN görünen `/start KOD` + kopyalama, süre dolunca yeni kod,
 * ve panel açıkken `ben` yoklanıp bağlantının fark edilmesi.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import TelegramBaglama from '../bilesenler/TelegramBaglama'

const BEN = {
  id: 1, eposta: 'a@b.c', eposta_dogrulandi: true, telegram_bagli: false,
}

function sunucu(opts: { kalan_sn: number; bagliSonra?: number }) {
  let benCagri = 0
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const yanit = (veri: unknown) =>
      new Response(JSON.stringify(veri), { status: 200, headers: { 'Content-Type': 'application/json' } })
    if (url === '/api/auth/ben') {
      benCagri += 1
      const bagli = opts.bagliSonra !== undefined && benCagri > opts.bagliSonra
      return yanit({ ...BEN, telegram_bagli: bagli })
    }
    if (url === '/api/auth/telegram/baglanti' && init?.method === 'POST') {
      return yanit({
        baglanti: 'https://t.me/km_bot?start=KOD123',
        gecerlilik_dk: 10,
        kod: 'KOD123',
        kalan_sn: opts.kalan_sn,
      })
    }
    return new Response('{}', { status: 404 })
  })
  vi.stubGlobal('fetch', fetchMock)
  return { fetchMock, benCagrisi: () => benCagri }
}

function ciz() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <TelegramBaglama />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('TelegramBaglama', () => {
  it('kod üretince adımlar, /start KOD ve sunucunun kalan süresi görünür', async () => {
    sunucu({ kalan_sn: 581 })
    ciz()
    fireEvent.click(await screen.findByRole('button', { name: "Telegram'a bağla" }))
    expect(await screen.findByRole('link', { name: "Telegram'da aç" }))
      .toHaveProperty('href', 'https://t.me/km_bot?start=KOD123')
    expect(screen.getByTestId('start-metni').textContent).toBe('/start KOD123')
    expect(screen.getByText(/9:41/)).toBeTruthy()
    expect(screen.getByTestId('qr')).toBeTruthy()
  })

  it('Kopyala düğmesi /start KOD metnini panoya yazar ve geri bildirim verir', async () => {
    sunucu({ kalan_sn: 600 })
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    ciz()
    fireEvent.click(await screen.findByRole('button', { name: "Telegram'a bağla" }))
    fireEvent.click(await screen.findByRole('button', { name: 'Kopyala' }))
    expect(await screen.findByRole('button', { name: 'Kopyalandı' })).toBeTruthy()
    expect(writeText).toHaveBeenCalledWith('/start KOD123')
  })

  it('süre dolunca "Süre doldu" ve "Yeni kod üret" çıkar', async () => {
    sunucu({ kalan_sn: 2 })
    ciz()
    fireEvent.click(await screen.findByRole('button', { name: "Telegram'a bağla" }))
    await screen.findByText(/0:02/)
    await act(async () => { await vi.advanceTimersByTimeAsync(3000) })
    expect(screen.getByText(/Süre doldu/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Yeni kod üret' })).toBeTruthy()
  })

  it('panel açıkken ben yoklanır; bağlanınca "Telegram bağlandı" görünür', async () => {
    // İlk ben çağrısı (sayfa açılışı) bağlı değil, sonrakiler bağlı.
    const s = sunucu({ kalan_sn: 600, bagliSonra: 1 })
    ciz()
    fireEvent.click(await screen.findByRole('button', { name: "Telegram'a bağla" }))
    await screen.findByRole('link', { name: "Telegram'da aç" })
    expect(s.benCagrisi()).toBe(1)
    await act(async () => { await vi.advanceTimersByTimeAsync(3100) })
    expect(await screen.findByText('✓ Telegram bağlandı')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Bağlantıyı kaldır' })).toBeTruthy()
    // Bağlandıktan sonra yoklama durur.
    const sonra = s.benCagrisi()
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
    expect(s.benCagrisi()).toBe(sonra)
  })

  it('sunucu hatası (ör. bot token yok) mesajı gösterilir', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) =>
      url === '/api/auth/ben'
        ? new Response(JSON.stringify(BEN), { status: 200 })
        : new Response(JSON.stringify({ detail: 'Telegram botu yapılandırılmamış' }), { status: 503 })))
    ciz()
    fireEvent.click(await screen.findByRole('button', { name: "Telegram'a bağla" }))
    expect((await screen.findByRole('alert')).textContent).toContain('Telegram botu yapılandırılmamış')
  })
})
