/**
 * Madde 3/4/6 — okunamama sebebi kartta ve kaynak tablosunda görünüyor;
 * eski API'de (alanlar yok) eski görünüme dönülüyor.
 */
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Izleme, Kaynak } from '../api/tipler'

vi.mock('../api/istemci', async (asil) => {
  const gercek = await asil<typeof import('../api/istemci')>()
  return { ...gercek, api: { ...gercek.api, kivilcimlar: () => Promise.resolve({}) } }
})

const { default: IzlemeKarti } = await import('../bilesenler/IzlemeKarti')
const { default: KaynakTablosu } = await import('../bilesenler/KaynakTablosu')

function sar(cocuk: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{cocuk}</MemoryRouter>
    </QueryClientProvider>,
  )
}

function izleme(urun: Partial<Izleme['urun']>): Izleme {
  return {
    id: 1, hedef_fiyat: null, acil_fiyat: null, aktif: true, kilitli: false,
    kilitli_fiyat: null, sustur_bitis: null, set_idler: [], dusus_yuzdesi: null,
    yeniden_kur_gun: null, son_bildirim_ts: null,
    urun: {
      id: 1, ad: 'Ürün', kategori: null, guncel_fiyat: null, guncel_satici: null,
      puan: null, yorum_sayisi: null, son_kontrol: null, sinyal: null, dip90: null,
      medyan90: null, yuzdelik: null, gecmis_gun: null, ...urun,
    },
  }
}

afterEach(cleanup)

describe('IzlemeKarti — okuma durumu', () => {
  it('ILK_OKUMA: "—" yerine "İlk fiyat okunuyor…" ve geçici ad işareti', () => {
    sar(<IzlemeKarti izleme={izleme({ okuma_durumu: 'ILK_OKUMA', ad_gecici: true })} />)
    expect(screen.getByText('İlk fiyat okunuyor…')).toBeTruthy()
    expect(screen.getByText('(geçici ad)')).toBeTruthy()
    expect(screen.queryByText('—')).toBeNull()
  })

  it('DOGRULANIYOR: "ilk fiyat" DEMEZ — fiyat okundu, ikinci okuma bekleniyor', () => {
    const { container } = sar(<IzlemeKarti izleme={izleme({
      okuma_durumu: 'DOGRULANIYOR', son_kontrol: '2026-12-01T10:00:00',
    })} />)
    expect(screen.getByText('Doğrulanıyor…')).toBeTruthy()
    expect(container.textContent).not.toContain('İlk fiyat okunuyor')
  })

  it('ENGELLI: renkli sebep satırı', () => {
    sar(<IzlemeKarti izleme={izleme({
      okuma_durumu: 'ENGELLI', son_kontrol: '2026-12-01T10:00:00',
    })} />)
    expect(screen.getByText(/bot korumasıyla engelledi/)).toBeTruthy()
  })

  it('HATA: seri sayısı yazılır', () => {
    sar(<IzlemeKarti izleme={izleme({
      okuma_durumu: 'HATA', okuma_hata_serisi: 3, son_kontrol: '2026-12-01T10:00:00',
    })} />)
    expect(screen.getByText('Sayfada fiyat bulunamadı (3 kez üst üste)')).toBeTruthy()
  })

  it('eski API, okunmuş ama fiyatsız: eski görünüm ("—"), sebep uydurulmaz', () => {
    const { container } = sar(<IzlemeKarti izleme={izleme({ son_kontrol: '2026-12-01T10:00:00' })} />)
    expect(screen.getByText('—')).toBeTruthy()
    expect(container.textContent).not.toContain('okunuyor…')
  })

  it('vurgulu kart işaretlenir', () => {
    const { container } = sar(<IzlemeKarti izleme={izleme({ guncel_fiyat: 10 })} vurgulu />)
    expect(container.querySelector('[data-vurgulu]')).not.toBeNull()
  })
})

describe('KaynakTablosu — açıklama ve dar ekran kartları', () => {
  const kaynak: Kaynak = {
    id: 5, url: 'https://m.example/u', host: 'm.example', satici: null, son_fiyat: null,
    durum: 'OLU', son_kontrol: '2026-12-01T10:00:00', cikis_url: '', ortaklik: false,
    satici_sayisi: null, ikinci_fiyat: null,
  }

  it('her kaynak için hem kart (sm altı) hem tablo satırı açıklamayla çizilir', () => {
    sar(<KaynakTablosu kaynaklar={[kaynak]} izlemeId={1} />)
    expect(screen.getByTestId('kaynak-kartlari').querySelectorAll('li')).toHaveLength(1)
    expect(screen.getAllByText('Sayfa kaldırılmış; linki değiştir ya da başka mağaza ekle'))
      .toHaveLength(2)
  })

  it('eski API: BEKLEMEDE + hiç kontrol yok → "ilk okuma"', () => {
    sar(<KaynakTablosu kaynaklar={[{ ...kaynak, durum: 'BEKLEMEDE', son_kontrol: null }]} izlemeId={1} />)
    expect(screen.getAllByText('ilk okuma').length).toBeGreaterThan(0)
  })
})
