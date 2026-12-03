/**
 * Set mutasyonları ürün detay önbelleğini (`['izleme', id]`) de geçersiz
 * kılmalı: aksi hâlde setten çıkarılan üyelik, detay sayfasındaki onay
 * kutusundan (eski `set_idler` ile) geri eklenebiliyordu.
 */
import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { anahtar, useSetSil, useSetUyeCikar, useSetUyeEkle } from '../api/kancalar'

afterEach(() => vi.unstubAllGlobals())

async function kurulum() {
  vi.stubGlobal('fetch', vi.fn(() =>
    Promise.resolve(new Response(JSON.stringify({ eklenen: [], atlanan: [] }), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    }))))
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 60_000 } },
  })
  await qc.fetchQuery({ queryKey: anahtar.izleme(5), queryFn: async () => ({ id: 5, set_idler: [1] }) })
  await qc.fetchQuery({ queryKey: anahtar.izleme(6), queryFn: async () => ({ id: 6, set_idler: [1] }) })
  const sarmal = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  )
  const bayatMi = (id: number) =>
    qc.getQueryCache().find({ queryKey: anahtar.izleme(id) })!.state.isInvalidated
  return { qc, sarmal, bayatMi }
}

describe('set mutasyonları ürün detayını tazeler', () => {
  it('üye çıkarma', async () => {
    const { sarmal, bayatMi } = await kurulum()
    const { result } = renderHook(() => useSetUyeCikar(), { wrapper: sarmal })
    result.current.mutate({ setId: 1, izlemeId: 5 })
    await waitFor(() => expect(bayatMi(5)).toBe(true))
    expect(bayatMi(6)).toBe(true)
  })

  it('üye ekleme', async () => {
    const { sarmal, bayatMi } = await kurulum()
    const { result } = renderHook(() => useSetUyeEkle(), { wrapper: sarmal })
    result.current.mutate({ setId: 1, idler: [5] })
    await waitFor(() => expect(bayatMi(5)).toBe(true))
  })

  it('set silme', async () => {
    const { sarmal, bayatMi } = await kurulum()
    const { result } = renderHook(() => useSetSil(), { wrapper: sarmal })
    result.current.mutate(1)
    await waitFor(() => expect(bayatMi(5)).toBe(true))
  })
})
