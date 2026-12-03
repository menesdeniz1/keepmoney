/**
 * F7 — kural sağlığı. Kurallar ve cümleler sunucuda; arayüz yalnızca
 * alanları gösterir ve "Kontrol ettim" düğmesiyle işareti kaldırtır.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiHatasi, api } from '../api/istemci'
import type { IzlemeDetay as IzlemeDetayTipi, Kaynak } from '../api/tipler'
import KaynakTablosu from '../bilesenler/KaynakTablosu'
import IzlemeDetay from '../sayfalar/IzlemeDetay'

// Yalnızca sayfanın veri kancaları sahte; KaynakTablosu'nun kancaları
// (öneri araması, sağlık onayı) gerçek.
const izlemeVerisi: { deger: IzlemeDetayTipi | null } = { deger: null }

vi.mock('../api/kancalar', async (asil) => ({
  ...(await asil<typeof import('../api/kancalar')>()),
  useIzleme: () => ({
    data: izlemeVerisi.deger, isLoading: false, isError: false, error: null,
    refetch: () => undefined, isFetching: false,
  }),
  useIzlemeGuncelle: () => ({ mutate: () => undefined, isPending: false, isError: false }),
  useIzlemeSil: () => ({ mutate: () => undefined, isPending: false, isError: false }),
  useSetler: () => ({ data: [] }),
}))
vi.mock('../bilesenler/FiyatGrafigi', () => ({ default: () => null }))
vi.mock('../bilesenler/KaynakOnerileri', () => ({ default: () => null }))
vi.mock('../bilesenler/UyariKurulumu', () => ({ default: () => null }))
vi.mock('../bilesenler/YorumKarti', () => ({ default: () => null }))
vi.mock('../bilesenler/CsvIndir', () => ({ default: () => null }))

afterEach(() => {
  vi.restoreAllMocks()
})

const DEGISTI_NOTU =
  'Ürün değişmiş olabilir (magaza.com): sayfadaki ad "Monitör A" iken şimdi ' +
  '"Fare B". Bu fiyat başka bir ürüne ait olabilir; linki kontrol et.'
const REGEX_NOTU =
  'Fiyat magaza.com sayfasının metninden okunuyor (düşük güven); fiyatı mağazada teyit et.'

function kaynak(ek: Partial<Kaynak>): Kaynak {
  return {
    id: 7, url: 'https://magaza.com/u', host: 'magaza.com', satici: 'Mağaza',
    son_fiyat: 10000, durum: 'OK', son_kontrol: null, cikis_url: 'https://magaza.com/u',
    ortaklik: false, satici_sayisi: null, ikinci_fiyat: null, ikinci_fark_yuzde: null,
    tek_satici_notu: false,
    guven: 'json-ld', guven_metni: 'yapısal veri', guven_zayif: false, guven_dustu: false,
    guven_referans: null, urun_degismis_olabilir: false, baslik_referans: 'Monitör A',
    son_baslik: 'Monitör A', onaylanabilir: false, saglik_notu: null,
    ...ek,
  }
}

function tabloCiz(kaynaklar: Kaynak[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <KaynakTablosu kaynaklar={kaynaklar} izlemeId={3} />
    </QueryClientProvider>,
  )
}

describe('KaynakTablosu — okuma yöntemi', () => {
  it('sağlıklı kaynakta yöntem nötr renkte görünür, not yok', () => {
    tabloCiz([kaynak({})])
    const g = screen.getByTestId('guven-7')
    expect(g.textContent).toBe('okuma: yapısal veri')
    expect(g.className).not.toContain('amber')
    expect(screen.queryByTestId('saglik-notu-7')).toBeNull()
  })

  it('düşmüş yöntem amber ve ↓ ile görünür', () => {
    tabloCiz([kaynak({
      guven: 'secici', guven_metni: 'sayfa seçicisi', guven_dustu: true,
      guven_referans: 'json-ld', onaylanabilir: true, saglik_notu: 'zayıfladı',
    })])
    const g = screen.getByTestId('guven-7')
    expect(g.textContent).toBe('okuma: sayfa seçicisi ↓')
    expect(g.className).toContain('amber')
  })

  it('zayıf (regex) yöntem amber; yalnız regex notu varken düğme yok', () => {
    tabloCiz([kaynak({
      guven: 'regex', guven_metni: 'sayfa metni', guven_zayif: true, saglik_notu: REGEX_NOTU,
    })])
    expect(screen.getByTestId('guven-7').className).toContain('amber')
    expect(screen.getByTestId('saglik-notu-7').textContent).toContain(REGEX_NOTU)
    expect(screen.queryByRole('button', { name: 'Kontrol ettim, işareti kaldır' })).toBeNull()
  })

  it('yöntem bilinmiyorsa satır yok', () => {
    tabloCiz([kaynak({ guven: null, guven_metni: null, durum: 'ENGELLI' })])
    expect(screen.queryByTestId('guven-7')).toBeNull()
  })
})

describe('KaynakTablosu — işaret ve onay', () => {
  const isaretli = kaynak({
    urun_degismis_olabilir: true, son_baslik: 'Fare B', onaylanabilir: true,
    saglik_notu: DEGISTI_NOTU,
  })

  it('not ve düğme görünür; düğme (izlemeId, kaynakId) ile onaylatır', async () => {
    const casus = vi.spyOn(api, 'kaynakSaglikOnayla').mockResolvedValue(
      kaynak({ onaylanabilir: false }))
    tabloCiz([isaretli])
    const not = screen.getByTestId('saglik-notu-7')
    expect(not.getAttribute('role')).toBe('note')
    expect(not.textContent).toContain(DEGISTI_NOTU)
    fireEvent.click(screen.getByRole('button', { name: 'Kontrol ettim, işareti kaldır' }))
    await waitFor(() => expect(casus).toHaveBeenCalledWith(3, 7))
  })

  it('beklerken düğme pasif ve "kaldırılıyor…" der', async () => {
    vi.spyOn(api, 'kaynakSaglikOnayla').mockImplementation(() => new Promise(() => undefined))
    tabloCiz([isaretli])
    fireEvent.click(screen.getByRole('button', { name: 'Kontrol ettim, işareti kaldır' }))
    const d = (await screen.findByRole('button', { name: 'kaldırılıyor…' })) as HTMLButtonElement
    expect(d.disabled).toBe(true)
  })

  it('hata mesajı alert olarak görünür', async () => {
    vi.spyOn(api, 'kaynakSaglikOnayla').mockRejectedValue(new ApiHatasi('Kaynak bulunamadı', 404))
    tabloCiz([isaretli])
    fireEvent.click(screen.getByRole('button', { name: 'Kontrol ettim, işareti kaldır' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Kaynak bulunamadı')
  })
})

describe('İzleme detayı — başlık altındaki sağlık notu', () => {
  function detayCiz(saglikNotu: string | null) {
    izlemeVerisi.deger = {
      id: 3, hedef_fiyat: null, acil_fiyat: null, aktif: true, kilitli: false,
      kilitli_fiyat: null, sustur_bitis: null, set_idler: [], dusus_yuzdesi: null,
      yeniden_kur_gun: null, son_bildirim_ts: null,
      urun: {
        ad: 'Monitör A', guncel_fiyat: 10000, guncel_satici: 'Mağaza', son_kontrol: null,
        puan: null, yorum_sayisi: null, kaynaklar: [kaynak({})], gecmis: [], seriler: [],
        baglam: null, gecmis_gun: 0, saglik_notu: saglikNotu,
      },
    } as unknown as IzlemeDetayTipi
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    return render(
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/izleme/3']}>
          <Routes>
            <Route path="/izleme/:id" element={<IzlemeDetay />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
  }

  it('not varsa fiyatın altında görünür', () => {
    detayCiz(DEGISTI_NOTU)
    expect(screen.getByTestId('saglik-notu').textContent).toContain(DEGISTI_NOTU)
  })

  it('not yoksa paragraf yok', () => {
    detayCiz(null)
    expect(screen.queryByTestId('saglik-notu')).toBeNull()
  })
})
