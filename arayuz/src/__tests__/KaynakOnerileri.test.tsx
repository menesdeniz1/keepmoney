/**
 * F1 — adı hiç okunamamış üründe toplayıcı araması. Sunucu ne arayacağını
 * bilemeyince 409 döner; arayüz elle arama kutusunu açar ve sorguyu `q`
 * ile gönderir. Aynı sorgu yinelenince yeni istek atılmaz (sorgu anahtarın
 * parçası).
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiHatasi, api } from '../api/istemci'
import KaynakOnerileri from '../bilesenler/KaynakOnerileri'

const MESAJ_409 = 'Ürün adı henüz okunmadı ve linkten arama metni çıkarılamadı — ne arayacağını yaz.'

function ciz() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <KaynakOnerileri izlemeId={7} />
    </QueryClientProvider>,
  )
}

function kutu() {
  return screen.getByLabelText('Toplayıcıda aranacak metin') as HTMLInputElement
}

function araDugmesi() {
  return screen.getByRole('button', { name: 'Ara' }) as HTMLButtonElement
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('KaynakOnerileri — elle arama (F1)', () => {
  it('sayfa açılışında istek gitmez, kutu kapalı', () => {
    const casus = vi.spyOn(api, 'kaynakOnerileri').mockResolvedValue([])
    ciz()
    expect(casus).not.toHaveBeenCalled()
    expect(screen.queryByLabelText('Toplayıcıda aranacak metin')).toBeNull()
  })

  it('ad biliniyorken tek tıkla, sorgusuz arar (bugünkü görünüm)', async () => {
    const casus = vi.spyOn(api, 'kaynakOnerileri').mockResolvedValue([
      { ad: 'Asus RTX 5070 Ti', url: 'https://www.akakce.com/x-fiyati,1.html' },
    ])
    ciz()
    fireEvent.click(screen.getByRole('button', { name: 'Başka mağazalarda ara' }))
    await screen.findByText('Asus RTX 5070 Ti')
    expect(casus).toHaveBeenCalledWith(7, null)
  })

  it('409 dönünce elle arama kutusu ve sunucunun açıklaması görünür', async () => {
    vi.spyOn(api, 'kaynakOnerileri').mockRejectedValue(new ApiHatasi(MESAJ_409, 409))
    ciz()
    fireEvent.click(screen.getByRole('button', { name: 'Başka mağazalarda ara' }))
    expect((await screen.findByRole('alert')).textContent).toContain('ne arayacağını yaz')
    expect(kutu()).toBeTruthy()
  })

  it('yazılan sorgu kırpılıp q olarak gider; aynı sorgu yinelenince istek atılmaz', async () => {
    const casus = vi.spyOn(api, 'kaynakOnerileri').mockImplementation(async (_id, sorgu) => {
      if (sorgu === null) throw new ApiHatasi(MESAJ_409, 409)
      return [{ ad: 'Logitech MX Master 3S', url: 'https://www.akakce.com/m-fiyati,2.html' }]
    })
    ciz()
    fireEvent.click(screen.getByRole('button', { name: 'Başka mağazalarda ara' }))
    await screen.findByRole('alert')

    fireEvent.change(kutu(), { target: { value: '  Logitech MX Master 3S ' } })
    fireEvent.click(araDugmesi())
    await screen.findByText('Logitech MX Master 3S')
    expect(casus).toHaveBeenLastCalledWith(7, 'Logitech MX Master 3S')
    // Elle sorgu etkinken kutu açık kalır (409 artık güncel sorgunun değil).
    expect(kutu().value).toBe('  Logitech MX Master 3S ')

    const sayi = casus.mock.calls.length
    fireEvent.click(araDugmesi())
    await waitFor(() => expect(screen.getByText('Logitech MX Master 3S')).toBeTruthy())
    expect(casus.mock.calls.length).toBe(sayi)
  })

  it('kısa ya da yalnızca boşluk sorguda düğme pasif', async () => {
    vi.spyOn(api, 'kaynakOnerileri').mockRejectedValue(new ApiHatasi(MESAJ_409, 409))
    ciz()
    fireEvent.click(screen.getByRole('button', { name: 'Başka mağazalarda ara' }))
    await screen.findByRole('alert')

    expect(araDugmesi().disabled).toBe(true)
    fireEvent.change(kutu(), { target: { value: 'a' } })
    expect(araDugmesi().disabled).toBe(true)
    fireEvent.change(kutu(), { target: { value: '    ' } })
    expect(araDugmesi().disabled).toBe(true)
    fireEvent.change(kutu(), { target: { value: ' ab ' } })
    expect(araDugmesi().disabled).toBe(false)
  })

  it('"Kendi aramanı yaz" ile kutu 409 beklemeden açılır', async () => {
    const casus = vi.spyOn(api, 'kaynakOnerileri').mockResolvedValue([])
    ciz()
    fireEvent.click(screen.getByRole('button', { name: 'Kendi aramanı yaz' }))
    fireEvent.change(kutu(), { target: { value: 'RTX 5070 Ti OC' } })
    fireEvent.click(araDugmesi())
    await screen.findByText('Bu ürün için eşleşme bulunamadı.')
    expect(casus).toHaveBeenCalledWith(7, 'RTX 5070 Ti OC')
  })
})
