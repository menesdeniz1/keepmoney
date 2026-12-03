/**
 * Setler sayfasındaki mutasyon hata kutusu:
 *  - Son hata veren (ve sonradan başarıyla aşılmamış) işlemin hatası görünür;
 *    eskiden `olustur.error ?? sil.error ?? guncelle.error` bayat hata
 *    gösterebiliyordu.
 *  - "Setten çıkar" hatası hiç görünmüyordu.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'

import Setler from '../sayfalar/Setler'

const SET = {
  id: 1, ad: 'PC', hedef_butce: null, sablon: null, toplam: 100, eksik_uye: 0,
  hedefte: false, uye_sayisi: 1,
  uyeler: [{
    izleme_id: 10, ad: 'Klavye', fiyat: 100, ek_maliyet: null, kilitli: false,
    sinyal: null, yuzdelik: null, gecmis_gun: null, kategori: null,
  }],
}

function json(durum: number, govde: unknown) {
  return Promise.resolve(new Response(JSON.stringify(govde), {
    status: durum, headers: { 'Content-Type': 'application/json' },
  }))
}

const durum = { cikarBasarili: false }

function kur() {
  durum.cikarBasarili = false
  vi.stubGlobal('fetch', vi.fn((url: string, ayar?: RequestInit) => {
    const yontem = ayar?.method ?? 'GET'
    if (url === '/api/setler' && yontem === 'GET') return json(200, [SET])
    if (url === '/api/setler' && yontem === 'POST') return json(400, { detail: 'Kurma hatası' })
    if (url === '/api/setler/1/uyeler/10') {
      return durum.cikarBasarili
        ? Promise.resolve(new Response(null, { status: 204 }))
        : json(400, { detail: 'Çıkarma hatası' })
    }
    return json(200, [])
  }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><Setler /></MemoryRouter>
    </QueryClientProvider>,
  )
}

async function setiKurmayiDene() {
  fireEvent.change(screen.getByPlaceholderText(/Set adı/), { target: { value: 'Yeni' } })
  fireEvent.click(screen.getByRole('button', { name: 'Set kur' }))
  await screen.findByText('Kurma hatası')
}

async function cikarmayiDene() {
  fireEvent.click(await screen.findByRole('button', { name: /İçindekiler/ }))
  fireEvent.click(await screen.findByRole('button', { name: 'Klavye setten çıkar' }))
}

afterEach(() => vi.unstubAllGlobals())

describe('Setler — mutasyon hata kutusu', () => {
  it('"setten çıkar" hatası görünür', async () => {
    kur()
    await cikarmayiDene()
    const kutu = await screen.findByRole('alert')
    expect(kutu.textContent).toBe('Çıkarma hatası')
  })

  it('en son hata veren işlemin hatası görünür, eskisi değil', async () => {
    kur()
    await screen.findByText('PC')
    await setiKurmayiDene()
    await cikarmayiDene()
    await screen.findByText('Çıkarma hatası')
    expect(screen.queryByText('Kurma hatası')).toBeNull()
  })

  it('sonradan başarılı olan işlem eski hatayı kaldırır', async () => {
    kur()
    await screen.findByText('PC')
    await setiKurmayiDene()
    durum.cikarBasarili = true
    await cikarmayiDene()
    await waitFor(() => expect(screen.queryByText('Kurma hatası')).toBeNull())
  })
})
