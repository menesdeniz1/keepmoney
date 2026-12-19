/**
 * Madde 5 — hedef fiyat kutusu tr-TR yazımı anlamalı.
 *
 * Hata: kutu `type="number"` idi ve değer `Number(metin)` ile okunuyordu.
 * Türk kullanıcı fiyatı mağazada gördüğü gibi "45.000" yazar; `Number`
 * noktayı ONDALIK sayar → hedef 45 ₺ kaydedilir (bin kat düşük — uyarı hiç
 * gelmez). "45.000,50" ise number kutusunda geçersizdir, tarayıcı değeri
 * sessizce boşaltır → hedef SİLİNİR. Bu test kaydedilen PATCH gövdesine
 * bakar: kullanıcının yazdığı ile sunucuya giden aynı sayı mı?
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Izleme } from '../api/tipler'

const izlemeGuncelle = vi.fn((_id: number, girdi: unknown) => Promise.resolve(girdi))

vi.mock('../api/istemci', async (asil) => {
  const gercek = await asil<typeof import('../api/istemci')>()
  return {
    ...gercek,
    api: {
      ...gercek.api,
      izlemeGuncelle: (id: number, girdi: unknown) => izlemeGuncelle(id, girdi),
    },
  }
})

const { default: UyariKurulumu } = await import('../bilesenler/UyariKurulumu')

const IZLEME: Izleme = {
  id: 7,
  hedef_fiyat: null,
  acil_fiyat: null,
  aktif: true,
  kilitli: false,
  kilitli_fiyat: null,
  sustur_bitis: null,
  set_idler: [],
  dusus_yuzdesi: null,
  yeniden_kur_gun: null,
  son_bildirim_ts: null,
  urun: {
    id: 3,
    ad: 'Ekran kartı',
    kategori: null,
    guncel_fiyat: 52000,
    guncel_satici: 'magaza',
    puan: null,
    yorum_sayisi: null,
    son_kontrol: null,
    sinyal: null,
    dip90: null,
    medyan90: 50000,
    yuzdelik: null,
    gecmis_gun: 30,
  },
}

function ciz() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <UyariKurulumu izleme={IZLEME} urun={IZLEME.urun} />
    </QueryClientProvider>,
  )
}

async function hedefYazVeKaydet(metin: string) {
  const { container } = ciz()
  fireEvent.click(container.querySelector('#hedef-fiyat-onay')!)
  const kutu = container.querySelector('#hedef-fiyat') as HTMLInputElement
  fireEvent.change(kutu, { target: { value: metin } })
  fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
  // Mutasyon bir mikro-görev sonra başlar.
  await vi.waitFor(() => expect(izlemeGuncelle).toHaveBeenCalled())
  return izlemeGuncelle.mock.calls.at(-1)![1] as { hedef_fiyat: number | null }
}

afterEach(() => {
  cleanup()
  izlemeGuncelle.mockClear()
})

describe('UyariKurulumu — hedef fiyat tr-TR', () => {
  it('"45.000" → 45000 kaydedilir (45 DEĞİL)', async () => {
    const govde = await hedefYazVeKaydet('45.000')
    expect(govde.hedef_fiyat).toBe(45000)
  })

  it('"45.000,50" → 45000.5 kaydedilir (silinmez)', async () => {
    const govde = await hedefYazVeKaydet('45.000,50')
    expect(govde.hedef_fiyat).toBe(45000.5)
  })

  it('kayıttan sonra "✓ Kaydedildi" görünür', async () => {
    await hedefYazVeKaydet('45.000')
    expect(await screen.findByText('✓ Kaydedildi')).toBeTruthy()
  })

  it('anlaşılmayan girdi satır içi hata gösterir ve KAYDETMEZ', () => {
    const { container } = ciz()
    fireEvent.click(container.querySelector('#hedef-fiyat-onay')!)
    fireEvent.change(container.querySelector('#hedef-fiyat')!, { target: { value: '45.00.0' } })
    expect(screen.getByRole('alert').textContent).toContain('anlayamadım')
    fireEvent.submit(container.querySelector('form')!)
    expect(izlemeGuncelle).not.toHaveBeenCalled()
  })

  it('kutu type="text" + inputMode="decimal" (number kutusu değeri boşaltıyordu)', () => {
    const { container } = ciz()
    fireEvent.click(container.querySelector('#hedef-fiyat-onay')!)
    const kutu = container.querySelector('#hedef-fiyat') as HTMLInputElement
    expect(kutu.type).toBe('text')
    expect(kutu.inputMode).toBe('decimal')
  })

  it('yüzde kutusu: 15 kaydedilir, 15.5 satır içi hata', async () => {
    const { container } = ciz()
    fireEvent.click(container.querySelector('#yuzde-dususu-onay')!)
    const kutu = container.querySelector('#yuzde-dususu') as HTMLInputElement
    fireEvent.change(kutu, { target: { value: '15.5' } })
    expect(screen.getByRole('alert').textContent).toContain('tam sayı')
    fireEvent.change(kutu, { target: { value: '15' } })
    fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
    await vi.waitFor(() => expect(izlemeGuncelle).toHaveBeenCalled())
    expect((izlemeGuncelle.mock.calls.at(0)![1] as { dusus_yuzdesi: number }).dusus_yuzdesi).toBe(15)
  })
})
