import { fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import Ayarlar from '../sayfalar/Ayarlar'
import Giris from '../sayfalar/Giris'

const SIFIRLAMA_YANITI = 'Bu adres kayıtlıysa sıfırlama bağlantısı gönderildi'
const KAPALI = 'Bu kurulumda e-posta gönderimi kapalı.'

function sar(ogeler: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ogeler}</MemoryRouter>
    </QueryClientProvider>,
  )
}

async function sifirlamaIste() {
  sar(<Giris />)
  fireEvent.click(screen.getByRole('button', { name: 'Parolamı unuttum' }))
  fireEvent.change(screen.getByPlaceholderText('E-posta'), {
    target: { value: 'a@ornek.com' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Sıfırlama bağlantısı gönder' }))
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('Parola sıfırlama isteği — e-posta gönderimi notu', () => {
  it('gönderim KAPALIYSA "gönderildi" yerine açık not gösterir', async () => {
    vi.spyOn(api, 'yapilandirma').mockResolvedValue({ eposta_gonderimi: false })
    vi.spyOn(api, 'parolaSifirlamaIste').mockResolvedValue({ durum: SIFIRLAMA_YANITI })

    await sifirlamaIste()

    const not = await screen.findByRole('status')
    expect(not.textContent).toContain(KAPALI)
    expect(not.textContent).toContain('SMTP')
    // Not da hesabın varlığını söylememeli: "kayıtlıysa" dili korunur.
    expect(not.textContent).toContain('kayıtlıysa')
    expect(screen.queryByText(SIFIRLAMA_YANITI)).toBeNull()
  })

  it('gönderim AÇIKSA bugünkü metin aynen kalır, not çıkmaz', async () => {
    vi.spyOn(api, 'yapilandirma').mockResolvedValue({ eposta_gonderimi: true })
    vi.spyOn(api, 'parolaSifirlamaIste').mockResolvedValue({ durum: SIFIRLAMA_YANITI })

    await sifirlamaIste()

    expect(await screen.findByText(SIFIRLAMA_YANITI)).toBeTruthy()
    expect(screen.queryByText(KAPALI)).toBeNull()
  })

  it('yapılandırma okunamazsa bugünkü metne düşer (yanlış alarm yok)', async () => {
    vi.spyOn(api, 'yapilandirma').mockRejectedValue(new Error('ağ yok'))
    vi.spyOn(api, 'parolaSifirlamaIste').mockResolvedValue({ durum: SIFIRLAMA_YANITI })

    await sifirlamaIste()

    expect(await screen.findByText(SIFIRLAMA_YANITI)).toBeTruthy()
    expect(screen.queryByText(KAPALI)).toBeNull()
  })
})

describe('Doğrulama bağlantısı isteme — e-posta gönderimi notu', () => {
  function ayarlariAc(epostaGonderimi: boolean) {
    vi.spyOn(api, 'ben').mockResolvedValue({
      id: 1,
      eposta: 'a@ornek.com',
      telegram_bagli: false,
      eposta_dogrulandi: false,
      created_at: '2026-01-01T00:00:00Z',
    })
    vi.spyOn(api, 'yapilandirma').mockResolvedValue({ eposta_gonderimi: epostaGonderimi })
    vi.spyOn(api, 'dogrulamaYenidenGonder').mockResolvedValue({
      durum: 'Doğrulama bağlantısı gönderildi',
    })
    sar(<Ayarlar />)
  }

  it('gönderim KAPALIYSA not gösterir', async () => {
    ayarlariAc(false)
    fireEvent.click(
      await screen.findByRole('button', { name: 'Doğrulama bağlantısını yeniden gönder' }),
    )
    const not = await screen.findByRole('status')
    expect(not.textContent).toContain(KAPALI)
    expect(screen.queryByText('Doğrulama bağlantısı gönderildi')).toBeNull()
  })

  it('gönderim AÇIKSA bugünkü metin kalır', async () => {
    ayarlariAc(true)
    fireEvent.click(
      await screen.findByRole('button', { name: 'Doğrulama bağlantısını yeniden gönder' }),
    )
    expect(await screen.findByText('Doğrulama bağlantısı gönderildi')).toBeTruthy()
    expect(screen.queryByText(KAPALI)).toBeNull()
  })
})
