/**
 * H5 — bileşen hata gösterimi: UyariKarti mutasyon hataları (madde 2),
 * Duzen çıkış hatası (madde 4). Kırmızı → yeşil.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiHatasi, api } from '../api/istemci'
import type { Uyari } from '../api/tipler'
import Duzen from '../bilesenler/Duzen'
import UyariKarti from '../bilesenler/UyariKarti'
import { uyari } from './fabrika'

function sarmala(ic: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ic}</MemoryRouter>
    </QueryClientProvider>
  )
}

const UYARI: Uyari = uyari({
  id: 9, tur: 'HEDEF', baslik: 'Hedefe ulaştı', mesaj: 'm', okundu: false,
  created_at: '2026-12-03T10:00:00', watch_id: 5,
})

beforeEach(() => {
  // jsdom'da <dialog> showModal/close yoksa Onay'ın efekti patlar.
  const p = HTMLDialogElement.prototype as unknown as Record<string, unknown>
  if (typeof p.showModal !== 'function') {
    p.showModal = function (this: HTMLDialogElement) { this.setAttribute('open', '') }
  }
  if (typeof p.close !== 'function') {
    p.close = function (this: HTMLDialogElement) { this.removeAttribute('open') }
  }
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('UyariKarti — mutasyon hataları görünür', () => {
  it('silme başarısızsa onay kutusu açık kalır ve hata görünür', async () => {
    vi.spyOn(api, 'izlemeSil').mockRejectedValue(new ApiHatasi('sunucu reddetti', 409))
    render(sarmala(<UyariKarti u={UYARI} />))

    fireEvent.click(screen.getByRole('button', { name: /Takipten çıkar/ }))
    const kutu = document.querySelector('dialog') as HTMLDialogElement
    expect(kutu.hasAttribute('open')).toBe(true)

    // Onay kutusundaki "Takipten çıkar" düğmesi (ikincisi).
    const dugmeler = screen.getAllByRole('button', { name: /Takipten çıkar/ })
    fireEvent.click(dugmeler[dugmeler.length - 1]!)

    await waitFor(() => expect(screen.getByRole('alert').textContent)
      .toBe('Silinemedi: sunucu reddetti'))
    expect(kutu.hasAttribute('open')).toBe(true)
  })

  it('silme hatası ağ hatasında ham "Failed to fetch" yerine anlaşılır metin gösterir', async () => {
    vi.spyOn(api, 'izlemeSil').mockRejectedValue(new TypeError('Failed to fetch'))
    render(sarmala(<UyariKarti u={UYARI} />))

    fireEvent.click(screen.getByRole('button', { name: /Takipten çıkar/ }))
    const dugmeler = screen.getAllByRole('button', { name: /Takipten çıkar/ })
    fireEvent.click(dugmeler[dugmeler.length - 1]!)

    await waitFor(() => expect(screen.getByRole('alert').textContent)
      .toBe('Silinemedi: Sunucuya ulaşılamadı.'))
  })

  it('onay kutusu kapatılıp yeniden açılınca eski hata gösterilmez', async () => {
    vi.spyOn(api, 'izlemeSil').mockRejectedValue(new ApiHatasi('hata1', 409))
    render(sarmala(<UyariKarti u={UYARI} />))

    fireEvent.click(screen.getByRole('button', { name: /Takipten çıkar/ }))
    let dugmeler = screen.getAllByRole('button', { name: /Takipten çıkar/ })
    fireEvent.click(dugmeler[dugmeler.length - 1]!)
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: 'Vazgeç' }))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
    dugmeler = screen.getAllByRole('button', { name: /Takipten çıkar/ })
    fireEvent.click(dugmeler[0]!)
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('susturma hatası görünür', async () => {
    vi.spyOn(api, 'izlemeGuncelle').mockRejectedValue(new ApiHatasi('Susturulamadı', 422))
    render(sarmala(<UyariKarti u={UYARI} />))

    fireEvent.click(screen.getByRole('button', { name: '7 gün sustur' }))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Susturulamadı'))
  })

  it('okundu işaretleme hatası görünür', async () => {
    vi.spyOn(api, 'uyariOkundu').mockRejectedValue(new ApiHatasi('Okundu yapılamadı', 400))
    render(sarmala(<UyariKarti u={UYARI} />))

    fireEvent.click(screen.getByRole('button', { name: 'Okundu' }))
    await waitFor(() => expect(screen.getByRole('alert').textContent)
      .toContain('Okundu yapılamadı'))
  })

  it('silme başarılıysa onay kutusu kapanır', async () => {
    vi.spyOn(api, 'izlemeSil').mockResolvedValue(undefined as never)
    render(sarmala(<UyariKarti u={UYARI} />))

    fireEvent.click(screen.getByRole('button', { name: /Takipten çıkar/ }))
    const kutu = document.querySelector('dialog') as HTMLDialogElement
    const dugmeler = screen.getAllByRole('button', { name: /Takipten çıkar/ })
    fireEvent.click(dugmeler[dugmeler.length - 1]!)
    await waitFor(() => expect(kutu.hasAttribute('open')).toBe(false))
    expect(screen.queryByRole('alert')).toBeNull()
  })
})

describe('Duzen — çıkış', () => {
  const asilKonum = window.location

  function konumuSahtele() {
    const atama = vi.fn()
    Object.defineProperty(window, 'location', {
      configurable: true,
      value: { ...asilKonum, assign: atama },
    })
    return atama
  }

  afterEach(() => {
    Object.defineProperty(window, 'location', { configurable: true, value: asilKonum })
  })

  function ciz() {
    vi.spyOn(api, 'ben').mockResolvedValue({ id: 1, eposta: 'a@b.c' } as never)
    vi.spyOn(api, 'okunmamisSayisi').mockResolvedValue({ okunmamis: 0 })
    render(sarmala(<Duzen />))
  }

  it('çıkış isteği başarısızsa /giris’e gitmez ve hata gösterir', async () => {
    const atama = konumuSahtele()
    vi.spyOn(api, 'cikis').mockRejectedValue(new TypeError('Failed to fetch'))
    ciz()

    fireEvent.click(screen.getByRole('button', { name: 'Çıkış yap' }))
    await waitFor(() => expect(screen.getByRole('alert').textContent)
      .toContain('Çıkış yapılamadı'))
    expect(screen.getByRole('alert').textContent).toContain('Sunucuya ulaşılamadı.')
    expect(atama).not.toHaveBeenCalled()
  })

  it('çıkış başarılıysa /giris’e tam sayfa gider', async () => {
    const atama = konumuSahtele()
    vi.spyOn(api, 'cikis').mockResolvedValue(undefined)
    ciz()

    fireEvent.click(screen.getByRole('button', { name: 'Çıkış yap' }))
    await waitFor(() => expect(atama).toHaveBeenCalledWith('/giris'))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('çıkış isteği 401 dönerse (oturum zaten yok) /giris’e gider', async () => {
    const atama = konumuSahtele()
    vi.spyOn(api, 'cikis').mockRejectedValue(new ApiHatasi('Oturum yok', 401))
    ciz()

    fireEvent.click(screen.getByRole('button', { name: 'Çıkış yap' }))
    await waitFor(() => expect(atama).toHaveBeenCalledWith('/giris'))
  })

  it('hatadan sonra yeniden denenebilir', async () => {
    const atama = konumuSahtele()
    const cikis = vi.spyOn(api, 'cikis')
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(undefined)
    ciz()

    fireEvent.click(screen.getByRole('button', { name: 'Çıkış yap' }))
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'Çıkış yap' }))
    await waitFor(() => expect(atama).toHaveBeenCalledWith('/giris'))
    expect(cikis).toHaveBeenCalledTimes(2)
  })
})
