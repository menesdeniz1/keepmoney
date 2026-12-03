/**
 * F5 — uyarı kurulum formundaki isteğe bağlı "Ek maliyet (kargo vb.)" alanı:
 * mevcut değerle dolu gelir, boş bırakılırsa null gider (kaldırır), 0 ya da
 * negatif değer gönderilmez ve formun hata düzeniyle uyarılır.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import UyariKurulumu from '../bilesenler/UyariKurulumu'
import { EK_MALIYET_GECERSIZ_MESAJI } from '../yardimcilar/uyariKurulumu'
import { izleme as izlemeFabrika, urunOzet } from './fabrika'

const mutate = vi.fn()

vi.mock('../api/kancalar', () => ({
  useIzlemeGuncelle: () => ({
    mutate, isPending: false, isError: false, isSuccess: false, error: null,
  }),
}))

const URUN = urunOzet({ gecmis_gun: 3 })

function ciz(ekMaliyet: number | null) {
  const izleme = izlemeFabrika({ id: 5, hedef_fiyat: 18000, ek_maliyet: ekMaliyet, urun: URUN })
  return render(<UyariKurulumu izleme={izleme} urun={URUN} />)
}

function alan() {
  return screen.getByLabelText('Ek maliyet (kargo vb.)') as HTMLInputElement
}

beforeEach(() => {
  mutate.mockReset()
})

describe('UyariKurulumu — ek maliyet', () => {
  it('mevcut ek maliyetle dolu gelir ve gönderilir', () => {
    ciz(250)
    expect(alan().value).toBe('250')
    fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
    expect(mutate).toHaveBeenCalledTimes(1)
    expect(mutate.mock.calls[0]?.[0]).toMatchObject({ hedef_fiyat: 18000, ek_maliyet: 250 })
  })

  it('boş bırakılırsa açık null gider (kaldırır)', () => {
    ciz(250)
    fireEvent.change(alan(), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
    expect(mutate.mock.calls[0]?.[0]).toHaveProperty('ek_maliyet', null)
  })

  it('0 ya da negatif değer gönderilmez, hata gösterilir', () => {
    ciz(null)
    for (const deger of ['0', '-5']) {
      fireEvent.change(alan(), { target: { value: deger } })
      fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
      expect(screen.getByRole('alert').textContent).toBe(EK_MALIYET_GECERSIZ_MESAJI)
      expect(alan().getAttribute('aria-invalid')).toBe('true')
    }
    expect(mutate).not.toHaveBeenCalled()
  })

  it('özet cümlesi yazılan ek maliyete göre değişir', () => {
    ciz(null)
    expect(screen.getByText(/altına inince/).textContent).not.toContain('ek maliyet dahil')
    fireEvent.change(alan(), { target: { value: '300' } })
    expect(screen.getByText(/altına inince/).textContent).toContain('ek maliyet dahil')
  })
})
