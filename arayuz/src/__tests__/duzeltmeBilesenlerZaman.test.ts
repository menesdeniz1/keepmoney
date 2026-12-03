/**
 * H5 (ek) — zaman dizesi ayrıştırma TEK yerden (`bicim.ts::isoZamani`):
 * Z'siz naive, "Z" ile biten ve "+00:00" ofsetli dize her yerde AYNI ana
 * çözülmeli. Önce kırmızı, sonra yeşil.
 */
import { describe, expect, it } from 'vitest'

import type { Izleme, SistemOzeti } from '../api/tipler'
import { isoZamani } from '../yardimcilar/bicim'
import { izlemeleriSirala } from '../yardimcilar/siralama'
import { SUZGEC_BOS, izlemeleriSuz } from '../yardimcilar/suzme'
import { tazelikSatiri } from '../yardimcilar/tazelik'
import { uyariGrubu } from '../yardimcilar/uyariGruplama'
import { yenidenKurmaDurumu } from '../yardimcilar/yenidenKurma'

/** Aynı anın üç gösterimi (UTC). `an`: "YYYY-MM-DDTHH:MM:SS". */
function uceBicim(an: string): [string, string][] {
  return [
    ['naive', an],
    ['Z', `${an}Z`],
    ['+00:00', `${an}+00:00`],
  ]
}

describe('isoZamani — üç biçim aynı anı verir', () => {
  it.each(uceBicim('2026-12-03T10:00:00'))('%s', (_ad, iso) => {
    expect(isoZamani(iso).getTime()).toBe(Date.UTC(2026, 11, 3, 10, 0, 0))
  })

  it('+03:00 ofseti gerçek anı korur', () => {
    expect(isoZamani('2026-12-03T13:00:00+03:00').getTime()).toBe(Date.UTC(2026, 11, 3, 10, 0, 0))
  })
})

describe('suzme — susturulmuş süzgeci', () => {
  function izleme(sustur_bitis: string): Izleme {
    return {
      id: 1, sustur_bitis, hedef_fiyat: null, aktif: true,
      urun: { ad: 'a', sinyal: null, guncel_fiyat: 1, guncel_satici: null },
      set_idler: [],
    } as unknown as Izleme
  }
  const suz = (i: Izleme) =>
    izlemeleriSuz([i], { ...SUZGEC_BOS, durumlar: ['susturulmus'] }).length

  const gelecek = new Date(Date.now() + 86_400_000).toISOString().slice(0, 19)
  const gecmis = new Date(Date.now() - 86_400_000).toISOString().slice(0, 19)

  it.each(uceBicim(gelecek))('gelecekteki bitiş (%s) susturulmuş sayılır', (_ad, iso) => {
    expect(suz(izleme(iso))).toBe(1)
  })

  it.each(uceBicim(gecmis))('geçmişteki bitiş (%s) susturulmuş sayılmaz', (_ad, iso) => {
    expect(suz(izleme(iso))).toBe(0)
  })
})

describe('siralama — son_kontrol', () => {
  function izleme(id: number, son_kontrol: string): Izleme {
    return { id, urun: { son_kontrol, guncel_fiyat: null } } as unknown as Izleme
  }
  const idler = (a: Izleme[]) => izlemeleriSirala(a, 'son_kontrol', undefined).map((i) => i.id)

  it.each(uceBicim('2026-01-02T10:30:00'))('daha geç okunan (%s) üstte', (_ad, iso) => {
    expect(idler([izleme(1, '2026-01-02T10:00:00'), izleme(2, iso)])).toEqual([2, 1])
  })

  it('+03:00 ofseti sıralamada gerçek anı korur (12:00+03:00 = 09:00 UTC, daha erken)', () => {
    expect(idler([izleme(1, '2026-01-02T10:00:00'), izleme(2, '2026-01-02T12:00:00+03:00')]))
      .toEqual([1, 2])
  })
})

describe('tazelik — son başarılı okuma', () => {
  const simdi = Date.UTC(2026, 11, 3, 12, 0, 0)
  const ozet = (son: string): SistemOzeti => ({
    toplam_urun: 1, bayat_urun: 0, son_basarili_okuma: son, fiyati_eski_urun: 0,
  })

  it.each(uceBicim('2026-12-02T10:00:00'))('26 saat önce (%s) uyarı', (_ad, iso) => {
    expect(tazelikSatiri(ozet(iso), simdi).uyari).toBe(true)
  })

  it.each(uceBicim('2026-12-03T10:00:00'))('2 saat önce (%s) uyarı değil', (_ad, iso) => {
    expect(tazelikSatiri(ozet(iso), simdi).uyari).toBe(false)
  })
})

describe('uyariGruplama — uyariGrubu', () => {
  const simdi = new Date('2026-12-10T12:00:00Z')

  it.each(uceBicim('2026-12-10T08:00:00'))('bugün (%s)', (_ad, iso) => {
    expect(uyariGrubu(iso, simdi)).toBe('bugun')
  })

  it.each(uceBicim('2026-12-09T08:00:00'))('dün (%s)', (_ad, iso) => {
    expect(uyariGrubu(iso, simdi)).toBe('dun')
  })

  it.each(uceBicim('2026-12-01T08:00:00'))('daha eski (%s)', (_ad, iso) => {
    expect(uyariGrubu(iso, simdi)).toBe('daha_eski')
  })
})

describe('yenidenKurma — durum', () => {
  const simdi = new Date('2026-12-03T12:00:00Z')
  const izleme = (ek: Partial<Izleme>) =>
    ({ sustur_bitis: null, son_bildirim_ts: null, yeniden_kur_gun: 7, ...ek }) as Izleme

  it.each(uceBicim('2026-12-10T12:00:00'))('susturma bitişi (%s)', (_ad, iso) => {
    expect(yenidenKurmaDurumu(izleme({ sustur_bitis: iso }), simdi))
      .toEqual({ tur: 'susturuldu', tarih: iso })
  })

  // 1 gün önce bildirildi, eşik 7 gün → 6 gün kaldı.
  it.each(uceBicim('2026-12-02T12:00:00'))('son bildirim zamanı (%s)', (_ad, iso) => {
    expect(yenidenKurmaDurumu(izleme({ son_bildirim_ts: iso }), simdi))
      .toEqual({ tur: 'bekliyor', kalanGun: 6 })
  })
})
