/**
 * E1 — "Aldım" / "Vazgeç" bölümü. Kural sunucuda; burada yalnızca doğru
 * ucun doğru gövdeyle çağrıldığı, kilit durumunun ve sunucu iletisinin
 * gösterildiği sınanır.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiHatasi, api } from '../api/istemci'
import type { Izleme } from '../api/tipler'
import AlimBolumu from '../bilesenler/AlimBolumu'
import { EK_MALIYET_ACIKLAMASI } from '../yardimcilar/bicim'
import { alimAnahtarlari } from '../yardimcilar/gecersizKilma'

type Girdi = Parameters<typeof AlimBolumu>[0]['izleme']

function izleme(ek: Partial<Girdi> = {}): Girdi {
  return {
    id: 5,
    kilitli: false,
    kilitli_fiyat: null,
    kilit_ts: null,
    alim_sonrasi_bitis: null,
    etkin_fiyat: 1000,
    ek_maliyet: null,
    ...ek,
  }
}

function ciz(i: Girdi) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const gecersiz = vi.spyOn(qc, 'invalidateQueries')
  render(
    <QueryClientProvider client={qc}>
      <AlimBolumu izleme={i} />
    </QueryClientProvider>,
  )
  return gecersiz
}

const YANIT = {} as Izleme

afterEach(() => {
  vi.restoreAllMocks()
})

describe('AlimBolumu', () => {
  it('kilitsizken "Aldım" → form güncel fiyatla dolu → onayla çağrısı', async () => {
    const casus = vi.spyOn(api, 'aldim').mockResolvedValue(YANIT)
    const gecersiz = ciz(izleme())

    fireEvent.click(screen.getByRole('button', { name: 'Aldım' }))
    const alan = screen.getByLabelText('Ödenen fiyat') as HTMLInputElement
    expect(alan.value).toBe('1000')

    fireEvent.change(alan, { target: { value: '950' } })
    fireEvent.click(screen.getByRole('button', { name: 'Onayla' }))
    await waitFor(() => expect(casus).toHaveBeenCalledWith(5, { fiyat: 950 }))
    // Başarıdan sonra izleme, liste ve setler tazelenir.
    await waitFor(() => expect(gecersiz).toHaveBeenCalledWith({ queryKey: ['izleme', 5] }))
    expect(gecersiz).toHaveBeenCalledWith({ queryKey: ['izlemeler'] })
    expect(gecersiz).toHaveBeenCalledWith({ queryKey: ['setler'] })
    await waitFor(() => expect(screen.queryByLabelText('Ödenen fiyat')).toBeNull())
  })

  it('F5: ek maliyet varsa öneri etkin fiyat, yanında "ek maliyet dahil" notu', () => {
    ciz(izleme({ etkin_fiyat: 1250, ek_maliyet: 250 }))
    fireEvent.click(screen.getByRole('button', { name: 'Aldım' }))
    expect((screen.getByLabelText('Ödenen fiyat') as HTMLInputElement).value).toBe('1250')
    expect(screen.getByText('ek maliyet dahil').getAttribute('title'))
      .toBe(EK_MALIYET_ACIKLAMASI)
  })

  it('F5: ek maliyet yoksa öneri ham fiyat, not yok', () => {
    ciz(izleme())
    fireEvent.click(screen.getByRole('button', { name: 'Aldım' }))
    expect((screen.getByLabelText('Ödenen fiyat') as HTMLInputElement).value).toBe('1000')
    expect(screen.queryByText('ek maliyet dahil')).toBeNull()
  })

  it('F5: kilitliyken ek maliyet olsa da öneri ödenen fiyat, not yok', () => {
    ciz(izleme({
      kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T10:00:00',
      etkin_fiyat: 1250, ek_maliyet: 250,
    }))
    fireEvent.click(screen.getByRole('button', { name: 'Ödenen fiyatı düzelt' }))
    expect((screen.getByLabelText('Ödenen fiyat') as HTMLInputElement).value).toBe('950')
    expect(screen.queryByText('ek maliyet dahil')).toBeNull()
  })

  it('alan boşsa fiyatsız çağrılır (sunucu güncel fiyatı kullanır)', async () => {
    const casus = vi.spyOn(api, 'aldim').mockResolvedValue(YANIT)
    ciz(izleme({ etkin_fiyat: null }))
    fireEvent.click(screen.getByRole('button', { name: 'Aldım' }))
    expect((screen.getByLabelText('Ödenen fiyat') as HTMLInputElement).value).toBe('')
    fireEvent.click(screen.getByRole('button', { name: 'Onayla' }))
    await waitFor(() => expect(casus).toHaveBeenCalledWith(5, {}))
  })

  it('sunucu hata iletisini gösterir', async () => {
    vi.spyOn(api, 'aldim').mockRejectedValue(
      new ApiHatasi('Ürünün güncel fiyatı bilinmiyor; ödediğin fiyatı yaz', 409))
    ciz(izleme({ etkin_fiyat: null }))
    fireEvent.click(screen.getByRole('button', { name: 'Aldım' }))
    fireEvent.click(screen.getByRole('button', { name: 'Onayla' }))
    expect((await screen.findByRole('alert')).textContent)
      .toBe('Ürünün güncel fiyatı bilinmiyor; ödediğin fiyatı yaz')
    // Form açık kalır: kullanıcı fiyatı yazıp yeniden deneyebilir.
    expect(screen.getByLabelText('Ödenen fiyat')).toBeTruthy()
  })

  it('kilitliyken "Alındı: X TL · tarih" ve pencere sonuyla not; Aldım yok', () => {
    ciz(izleme({
      kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T22:30:00',
      alim_sonrasi_bitis: '2026-12-16T22:30:00',
    }))
    const metin = screen.getByText(/Alındı:/).textContent ?? ''
    expect(metin.replace(/\s/g, ' ')).toContain('950,00')
    // 22:30 UTC = Türkiye'de ertesi gün 01:30 → 03 Ara.
    expect(metin).toContain('03 Ara 2026')
    expect(screen.getByText(/haber verilir/).textContent).toBe(
      '17 Ara 2026 tarihine kadar fiyat ödediğinin altına inerse bir kez haber '
      + 'verilir; başka fiyat uyarısı gelmez.')
    expect(screen.queryByText('Bu izlemeye fiyat uyarısı gelmez.')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Aldım' })).toBeNull()
  })

  it('pencere yoksa (duraklatılmış, susturulmuş, süre dolmuş) "haber verilir" denmez', () => {
    ciz(izleme({
      kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T22:30:00',
      alim_sonrasi_bitis: null,
    }))
    expect(screen.getByText('Bu izlemeye fiyat uyarısı gelmez.')).toBeTruthy()
    expect(screen.queryByText(/haber verilir/)).toBeNull()
  })

  it('eski hata yeni eyleme taşınmaz: Vazgeç hatası → düzelt formu temiz açılır', async () => {
    vi.spyOn(api, 'vazgec').mockRejectedValue(new ApiHatasi('Sunucu hatası', 500))
    const aldimCasus = vi.spyOn(api, 'aldim').mockResolvedValue(YANIT)
    ciz(izleme({ kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T10:00:00' }))

    fireEvent.click(screen.getByRole('button', { name: 'Vazgeç' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Sunucu şu an yanıt veremiyor.')

    fireEvent.click(screen.getByRole('button', { name: 'Ödenen fiyatı düzelt' }))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
    await waitFor(() => expect(aldimCasus).toHaveBeenCalled())
    await waitFor(() => expect(screen.queryByLabelText('Ödenen fiyat')).toBeNull())
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('eski hata yeni eyleme taşınmaz: 409 → İptal iletiyi kaldırır', async () => {
    vi.spyOn(api, 'aldim').mockRejectedValue(new ApiHatasi('Fiyat bilinmiyor', 409))
    ciz(izleme({ etkin_fiyat: null }))
    fireEvent.click(screen.getByRole('button', { name: 'Aldım' }))
    fireEvent.click(screen.getByRole('button', { name: 'Onayla' }))
    await screen.findByRole('alert')

    fireEvent.click(screen.getByRole('button', { name: 'İptal' }))
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
    expect(screen.getByRole('button', { name: 'Aldım' })).toBeTruthy()
  })

  it('düzelt hatası → İptal → Vazgeç başarılı: ileti kalmaz', async () => {
    vi.spyOn(api, 'aldim').mockRejectedValue(new ApiHatasi('Geçersiz fiyat', 422))
    const vazgecCasus = vi.spyOn(api, 'vazgec').mockResolvedValue(YANIT)
    ciz(izleme({ kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T10:00:00' }))
    fireEvent.click(screen.getByRole('button', { name: 'Ödenen fiyatı düzelt' }))
    fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
    await screen.findByRole('alert')
    fireEvent.click(screen.getByRole('button', { name: 'İptal' }))
    fireEvent.click(screen.getByRole('button', { name: 'Vazgeç' }))
    await waitFor(() => expect(vazgecCasus).toHaveBeenCalledWith(5))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('yeniden çekme bitene kadar mutasyon bekler: form açık, düğme kapalı kalır', async () => {
    vi.spyOn(api, 'aldim').mockResolvedValue(YANIT)
    const gecersiz = ciz(izleme())
    let bitir!: () => void
    const bekleyen = new Promise<void>((coz) => { bitir = coz })
    gecersiz.mockImplementation(() => bekleyen)

    fireEvent.click(screen.getByRole('button', { name: 'Aldım' }))
    fireEvent.click(screen.getByRole('button', { name: 'Onayla' }))
    // Aldım'ın geçersiz kıldığı her anahtar için bir çağrı (T1: sistem özeti dahil).
    await waitFor(() => expect(gecersiz).toHaveBeenCalledTimes(alimAnahtarlari(5).length))
    // API yanıt verdi ama tazeleme sürüyor: eski kilit durumuyla yeni bir
    // "Onayla" basılamaz.
    expect((screen.getByRole('button', { name: 'Onayla' }) as HTMLButtonElement).disabled)
      .toBe(true)

    bitir()
    await waitFor(() => expect(screen.queryByLabelText('Ödenen fiyat')).toBeNull())
  })

  it('kilitliyken tarih yoksa yalnızca fiyat', () => {
    ciz(izleme({ kilitli: true, kilitli_fiyat: 950, kilit_ts: null }))
    expect(screen.getByText(/Alındı:/).textContent).not.toContain('·')
  })

  it('"Vazgeç" vazgec ucunu çağırır', async () => {
    const casus = vi.spyOn(api, 'vazgec').mockResolvedValue(YANIT)
    const gecersiz = ciz(izleme({ kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T10:00:00' }))
    fireEvent.click(screen.getByRole('button', { name: 'Vazgeç' }))
    await waitFor(() => expect(casus).toHaveBeenCalledWith(5))
    await waitFor(() => expect(gecersiz).toHaveBeenCalledWith({ queryKey: ['setler'] }))
  })

  it('kilitliyken ödenen fiyat düzeltilir (form ödenen fiyatla dolu)', async () => {
    const casus = vi.spyOn(api, 'aldim').mockResolvedValue(YANIT)
    ciz(izleme({ kilitli: true, kilitli_fiyat: 950, kilit_ts: '2026-12-02T10:00:00' }))
    fireEvent.click(screen.getByRole('button', { name: 'Ödenen fiyatı düzelt' }))
    const alan = screen.getByLabelText('Ödenen fiyat') as HTMLInputElement
    expect(alan.value).toBe('950')
    fireEvent.change(alan, { target: { value: '900' } })
    fireEvent.click(screen.getByRole('button', { name: 'Kaydet' }))
    await waitFor(() => expect(casus).toHaveBeenCalledWith(5, { fiyat: 900 }))
  })
})
