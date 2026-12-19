/** Madde 4 (yoklama kararı) ve madde 7 (24 sa bayat uyarısı) — saf yardımcılar. */
import { describe, expect, it } from 'vitest'

import type { UrunOzet } from '../api/tipler'
import {
  bayatIzlemeler,
  tekYoklamaAraligi,
  YOKLAMA_ARALIGI_MS,
  yoklamaAraligi,
} from '../yardimcilar/okumaYoklama'

type U = Pick<UrunOzet, 'okuma_durumu' | 'guncel_fiyat' | 'son_kontrol'>
const okunmus: U = { okuma_durumu: 'OK', guncel_fiyat: 100, son_kontrol: '2026-12-01T10:00:00' }

describe('yoklamaAraligi', () => {
  it('ILK_OKUMA ya da DOGRULANIYOR bir ürün varken yoklar', () => {
    expect(yoklamaAraligi([{ urun: okunmus }, { urun: { ...okunmus, okuma_durumu: 'ILK_OKUMA' } }]))
      .toBe(YOKLAMA_ARALIGI_MS)
    expect(yoklamaAraligi([{ urun: { ...okunmus, okuma_durumu: 'DOGRULANIYOR' } }]))
      .toBe(YOKLAMA_ARALIGI_MS)
  })

  it('hepsi okunmuş / kalıcı hatada ise yoklamaz', () => {
    expect(yoklamaAraligi([{ urun: okunmus }])).toBe(false)
    expect(yoklamaAraligi([{ urun: { ...okunmus, okuma_durumu: 'ENGELLI', guncel_fiyat: null } }]))
      .toBe(false)
    expect(yoklamaAraligi([])).toBe(false)
    expect(yoklamaAraligi(undefined)).toBe(false)
  })

  it('eski API (alan yok): fiyat yok VE hiç kontrol edilmemişse yoklar', () => {
    expect(yoklamaAraligi([{ urun: { guncel_fiyat: null, son_kontrol: null } }]))
      .toBe(YOKLAMA_ARALIGI_MS)
    // Kontrol edilmiş ama fiyatsız: sebebi bilinmiyor, sonsuza dek yoklama.
    expect(yoklamaAraligi([{ urun: { guncel_fiyat: null, son_kontrol: '2026-12-01T10:00:00' } }]))
      .toBe(false)
  })

  it('okuma_durumu null (kaynak yok) → yoklamaz', () => {
    expect(yoklamaAraligi([{ urun: { okuma_durumu: null, guncel_fiyat: null, son_kontrol: null } }]))
      .toBe(false)
  })

  it('tek ürün (detay) için de aynı kural', () => {
    expect(tekYoklamaAraligi({ urun: { ...okunmus, okuma_durumu: 'ILK_OKUMA' } })).toBe(YOKLAMA_ARALIGI_MS)
    expect(tekYoklamaAraligi({ urun: okunmus })).toBe(false)
    expect(tekYoklamaAraligi(undefined)).toBe(false)
  })
})

describe('bayatIzlemeler', () => {
  const simdi = Date.parse('2026-12-02T12:00:00Z')
  const izl = (id: number, son_kontrol: string | null, aktif = true) =>
    ({ id, aktif, urun: { son_kontrol } })

  it('24 saatten eski okumaları döner (naive UTC)', () => {
    const sonuc = bayatIzlemeler(
      [izl(1, '2026-12-01T11:59:00'), izl(2, '2026-12-01T12:01:00'), izl(3, '2026-11-20T00:00:00Z')],
      simdi,
    )
    expect(sonuc.map((i) => i.id)).toEqual([1, 3])
  })

  it('hiç okunmamış ürün bayat değil ("ilk okuma")', () => {
    expect(bayatIzlemeler([izl(1, null)], simdi)).toEqual([])
  })

  it('duraklatılmış izleme sayılmaz', () => {
    expect(bayatIzlemeler([izl(1, '2026-11-01T00:00:00', false)], simdi)).toEqual([])
  })

  it('liste yoksa boş', () => {
    expect(bayatIzlemeler(undefined, simdi)).toEqual([])
  })
})
