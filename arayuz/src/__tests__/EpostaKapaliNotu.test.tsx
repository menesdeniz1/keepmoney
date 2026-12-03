import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/istemci'
import { anahtar } from '../api/kancalar'
import Ayarlar from '../sayfalar/Ayarlar'
import Giris from '../sayfalar/Giris'
import { kullanici } from './fabrika'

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

describe('Doğrulanmamış e-posta uyarısı — e-posta gönderimi durumu', () => {
  const UYARI = /E-posta adresin doğrulanmadı/
  const DUGME = { name: 'Doğrulama bağlantısını yeniden gönder' }

  // `sar`'dan farkı: QueryClient dışarı verilir; "uyarı YOK" testi
  // yapılandırma yanıtı önbelleğe düştükten SONRA bakabilsin (yoksa
  // yanıt beklenirken de uyarı gizli olduğundan test boşa geçerdi).
  function ayarlariAc(
    yapilandirma: () => Promise<{ eposta_gonderimi: boolean }>,
    epostaDogrulandi = false,
  ) {
    vi.spyOn(api, 'ben').mockResolvedValue(kullanici({
      eposta: 'a@ornek.com',
      eposta_dogrulandi: epostaDogrulandi,
      created_at: '2026-01-01T00:00:00Z',
    }))
    vi.spyOn(api, 'yapilandirma').mockImplementation(yapilandirma)
    vi.spyOn(api, 'dogrulamaYenidenGonder').mockResolvedValue({
      durum: 'Doğrulama bağlantısı gönderildi',
    })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter><Ayarlar /></MemoryRouter>
      </QueryClientProvider>,
    )
    return qc
  }

  it('gönderim KAPALIYSA uyarı ve düğme hiç yok; e-posta adresi görünür', async () => {
    const qc = ayarlariAc(() => Promise.resolve({ eposta_gonderimi: false }))

    expect(await screen.findByText('a@ornek.com')).toBeTruthy()
    await waitFor(() =>
      expect(qc.getQueryData(anahtar.yapilandirma)).toEqual({ eposta_gonderimi: false }),
    )
    expect(screen.queryByText(UYARI)).toBeNull()
    expect(screen.queryByRole('button', DUGME)).toBeNull()
    expect(screen.queryByText(KAPALI)).toBeNull()
  })

  it('yapılandırma yanıtı gelene kadar uyarı gösterilmez', async () => {
    ayarlariAc(() => new Promise(() => {}))

    expect(await screen.findByText('a@ornek.com')).toBeTruthy()
    expect(screen.queryByText(UYARI)).toBeNull()
    expect(screen.queryByRole('button', DUGME)).toBeNull()
  })

  it('gönderim AÇIKSA uyarı + düğme var, basınca sunucu metni görünür', async () => {
    ayarlariAc(() => Promise.resolve({ eposta_gonderimi: true }))

    expect(await screen.findByText(UYARI)).toBeTruthy()
    fireEvent.click(await screen.findByRole('button', DUGME))
    expect(await screen.findByText('Doğrulama bağlantısı gönderildi')).toBeTruthy()
    expect(screen.queryByText(KAPALI)).toBeNull()
  })

  it('yapılandırma okunamazsa bugünkü görünüm kalır (uyarı + düğme)', async () => {
    ayarlariAc(() => Promise.reject(new Error('ağ yok')))

    expect(await screen.findByText(UYARI)).toBeTruthy()
    expect(await screen.findByRole('button', DUGME)).toBeTruthy()
  })

  it('e-postası doğrulanmışsa kapalı kurulumda da "doğrulandı" satırı görünür', async () => {
    ayarlariAc(() => Promise.resolve({ eposta_gonderimi: false }), true)

    expect(await screen.findByText('✓ E-posta adresin doğrulandı')).toBeTruthy()
    expect(screen.queryByText(UYARI)).toBeNull()
  })
})
