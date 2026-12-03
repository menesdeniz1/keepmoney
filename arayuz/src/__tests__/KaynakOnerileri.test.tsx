/**
 * F1 — adı hiç okunamamış üründe toplayıcı araması. Sunucu ne arayacağını
 * bilemeyince 409 döner; arayüz elle arama kutusunu açar ve sorguyu `q`
 * ile gönderir. Aynı sorgu yinelenince yeni istek atılmaz (sorgu anahtarın
 * parçası).
 */
import { useState } from 'react'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiHatasi, api } from '../api/istemci'
import type { Kaynak } from '../api/tipler'
import KaynakOnerileri, { type KaynakAramasi } from '../bilesenler/KaynakOnerileri'
import KaynakTablosu from '../bilesenler/KaynakTablosu'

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

  it('sorgusuz arama boş dönünce kutu kendiliğinden açılır', async () => {
    vi.spyOn(api, 'kaynakOnerileri').mockResolvedValue([])
    ciz()
    fireEvent.click(screen.getByRole('button', { name: 'Başka mağazalarda ara' }))
    await screen.findByText('Bu ürün için eşleşme bulunamadı.')
    expect(kutu()).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Kendi aramanı yaz' })).toBeNull()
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

/** `IzlemeDetay`deki bağlantının aynısı: arama durumu üstte, tablo düğmesi
 *  "sorgusuz aramaya dön" der. */
function DetayKaynaklari() {
  const [arama, setArama] = useState<KaynakAramasi>(null)
  return (
    <>
      <KaynakTablosu
        kaynaklar={[ENGELLI_KAYNAK]}
        izlemeId={7}
        onSorgusuzAra={() => setArama({ sorgu: null })}
      />
      <KaynakOnerileri izlemeId={7} arama={arama} onArama={setArama} />
    </>
  )
}

const ENGELLI_KAYNAK: Kaynak = {
  id: 1,
  url: 'https://www.hepsiburada.com/x-p-HBCV00000ABC',
  host: 'hepsiburada.com',
  satici: null,
  son_fiyat: null,
  durum: 'ENGELLI',
  son_kontrol: null,
  cikis_url: 'https://www.hepsiburada.com/x-p-HBCV00000ABC',
  ortaklik: false,
  satici_sayisi: null,
  ikinci_fiyat: null,
  ikinci_fark_yuzde: null,
  tek_satici_notu: false,
  guven: null,
  guven_metni: null,
  guven_zayif: false,
  guven_dustu: false,
  guven_referans: null,
  urun_degismis_olabilir: false,
  baslik_referans: null,
  son_baslik: null,
  onaylanabilir: false,
  saglik_notu: null,
}

describe('KaynakTablosu + KaynakOnerileri birlikte (F1)', () => {
  function cizBirlikte() {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(
      <QueryClientProvider client={qc}>
        <DetayKaynaklari />
      </QueryClientProvider>,
    )
  }

  it('elle aramadan sonra tablodaki düğme sorgusuz aramanın sonucunu gösterir', async () => {
    let sorgusuzYanit: 'hata' | 'aday' = 'hata'
    const casus = vi.spyOn(api, 'kaynakOnerileri').mockImplementation(async (_id, sorgu) => {
      if (sorgu !== null) {
        return [{ ad: 'Elle bulunan', url: 'https://www.akakce.com/e-fiyati,1.html' }]
      }
      if (sorgusuzYanit === 'hata') throw new ApiHatasi(MESAJ_409, 409)
      return [{ ad: 'Sorgusuz bulunan', url: 'https://www.akakce.com/s-fiyati,2.html' }]
    })
    cizBirlikte()

    // 409 → kutuya yaz → Ara → elle sonucu gelir.
    fireEvent.click(screen.getByRole('button', { name: 'Başka mağazalarda ara' }))
    await screen.findByRole('alert')
    fireEvent.change(kutu(), { target: { value: 'Logitech MX' } })
    fireEvent.click(araDugmesi())
    await screen.findByText('Elle bulunan')

    // Tablodaki düğme: sorgusuz istek gider ve SONUCU aşağıda görünür.
    sorgusuzYanit = 'aday'
    fireEvent.click(screen.getByRole('button', { name: 'akakçe kaynağı ara' }))
    await screen.findByText('Sorgusuz bulunan')
    expect(screen.queryByText('Elle bulunan')).toBeNull()
    expect(casus).toHaveBeenLastCalledWith(7, null)
    // Kutu ve yazılan metin yerinde.
    expect(kutu().value).toBe('Logitech MX')
  })

  it('sorgusuz arama 409 dönerse ileti aşağıda görünür', async () => {
    vi.spyOn(api, 'kaynakOnerileri').mockImplementation(async (_id, sorgu) => {
      if (sorgu !== null) {
        return [{ ad: 'Elle bulunan', url: 'https://www.akakce.com/e-fiyati,1.html' }]
      }
      throw new ApiHatasi(MESAJ_409, 409)
    })
    cizBirlikte()
    fireEvent.click(screen.getByRole('button', { name: 'Kendi aramanı yaz' }))
    fireEvent.change(kutu(), { target: { value: 'Logitech MX' } })
    fireEvent.click(araDugmesi())
    await screen.findByText('Elle bulunan')

    fireEvent.click(screen.getByRole('button', { name: 'akakçe kaynağı ara' }))
    expect((await screen.findByRole('alert')).textContent).toContain('ne arayacağını yaz')
    expect(screen.queryByText('Elle bulunan')).toBeNull()
  })

  it('elle arama yapılmamışken tablo düğmesi bugünkü gibi sonucu aşağıda gösterir', async () => {
    const casus = vi.spyOn(api, 'kaynakOnerileri').mockResolvedValue([
      { ad: 'Sorgusuz bulunan', url: 'https://www.akakce.com/s-fiyati,2.html' },
    ])
    cizBirlikte()
    fireEvent.click(screen.getByRole('button', { name: 'akakçe kaynağı ara' }))
    await screen.findByText('Sorgusuz bulunan')
    expect(casus).toHaveBeenCalledTimes(1)
    expect(casus).toHaveBeenCalledWith(7, null)
  })
})
