/**
 * Kök hata sınırı: yakalanmamış render hatasında beyaz sayfa yerine
 * "Bir şeyler ters gitti" ekranı; parça yükleme hatasında sayfa BİR KEZ
 * otomatik yenilenir, ikinci hatada döngüye girmez.
 */
import { render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import HataSiniri from '../bilesenler/HataSiniri'
import { PARCA_YENILEME_ANAHTARI } from '../yardimcilar/hataDurumu'

function Patlayan({ hata }: { hata: Error }): never {
  throw hata
}

const yenile = vi.fn()

beforeEach(() => {
  // React yakalanan hatayı ve sınır kendi kaydını konsola yazar — test
  // çıktısını kirletmesin.
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.stubGlobal('location', { ...window.location, reload: yenile })
  sessionStorage.clear()
  yenile.mockClear()
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('HataSiniri', () => {
  it('hata yokken çocukları olduğu gibi çizer', () => {
    render(<HataSiniri><p>içerik</p></HataSiniri>)
    expect(screen.getByText('içerik')).toBeTruthy()
  })

  it('render hatasında yenileme ekranı gösterir, otomatik yenilemez', () => {
    render(
      <HataSiniri>
        <Patlayan hata={new TypeError("Cannot read properties of undefined (reading 'x')")} />
      </HataSiniri>,
    )
    expect(screen.getByText('Bir şeyler ters gitti')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Sayfayı yenile' })).toBeTruthy()
    expect(yenile).not.toHaveBeenCalled()
  })

  it('parça yükleme hatasında sayfayı BİR KEZ otomatik yeniler', () => {
    render(
      <HataSiniri>
        <Patlayan hata={new TypeError('Failed to fetch dynamically imported module: /x.js')} />
      </HataSiniri>,
    )
    expect(yenile).toHaveBeenCalledTimes(1)
    expect(sessionStorage.getItem(PARCA_YENILEME_ANAHTARI)).not.toBeNull()
  })

  it('az önce otomatik yenilendiyse tekrar yenilemez, hata ekranında kalır', () => {
    sessionStorage.setItem(PARCA_YENILEME_ANAHTARI, String(Date.now()))
    render(
      <HataSiniri>
        <Patlayan hata={new TypeError('Failed to fetch dynamically imported module: /x.js')} />
      </HataSiniri>,
    )
    expect(yenile).not.toHaveBeenCalled()
    expect(screen.getByText('Bir şeyler ters gitti')).toBeTruthy()
  })
})
