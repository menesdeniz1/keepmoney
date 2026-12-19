import { describe, expect, it } from 'vitest'

import {
  baskaKaynakOnerilirMi,
  DURUM_METNI,
  enUcuzKaynak,
  kaynakOkumaDurumu,
  okumaAciklamasi,
  okumaBekleniyor,
  okumaKisaEtiket,
  okumaTonu,
  urunOkumaDurumu,
} from '../yardimcilar/kaynakDurumu'

describe('DURUM_METNI', () => {
  it('her durum kodu için bir sebep cümlesi var', () => {
    const kodlar: Array<keyof typeof DURUM_METNI> = [
      'OK', 'ENGELLI', 'OLU', 'HATA', 'BEKLEMEDE', 'STOKTA_YOK',
    ]
    for (const kod of kodlar) {
      expect(DURUM_METNI[kod]).toBeTruthy()
    }
  })
})

describe('enUcuzKaynak', () => {
  it('en düşük fiyatlı OK kaynağı seçer', () => {
    const kaynaklar = [
      { id: 1, durum: 'OK' as const, son_fiyat: 1200 },
      { id: 2, durum: 'OK' as const, son_fiyat: 999 },
      { id: 3, durum: 'OK' as const, son_fiyat: 1500 },
    ]
    expect(enUcuzKaynak(kaynaklar)).toBe(2)
  })

  it('ENGELLİ ya da STOKTA_YOK kaynağın eski fiyatını asla en ucuz saymaz', () => {
    const kaynaklar = [
      { id: 1, durum: 'ENGELLI' as const, son_fiyat: 500 },
      { id: 2, durum: 'STOKTA_YOK' as const, son_fiyat: 600 },
      { id: 3, durum: 'OK' as const, son_fiyat: 1200 },
    ]
    expect(enUcuzKaynak(kaynaklar)).toBe(3)
  })

  it('okunabilen fiyat yoksa null döner', () => {
    const kaynaklar = [
      { id: 1, durum: 'ENGELLI' as const, son_fiyat: 500 },
      { id: 2, durum: 'OK' as const, son_fiyat: null },
    ]
    expect(enUcuzKaynak(kaynaklar)).toBeNull()
    expect(enUcuzKaynak([])).toBeNull()
  })
})

describe('okumaAciklamasi — tek cümle kaynağı', () => {
  it('her bilinen durum için insan cümlesi', () => {
    expect(okumaAciklamasi('ILK_OKUMA')).toBe('İlk fiyat okunuyor… (≈1 dk)')
    expect(okumaAciklamasi('DOGRULANIYOR')).toBe('Fiyat değişti, ikinci okumayla doğrulanıyor')
    expect(okumaAciklamasi('ENGELLI')).toContain('bot korumasıyla engelledi')
    expect(okumaAciklamasi('ENGELLI')).toContain('akakçe')
    expect(okumaAciklamasi('OLU')).toBe('Sayfa kaldırılmış; linki değiştir ya da başka mağaza ekle')
    expect(okumaAciklamasi('STOKTA_YOK')).toBe('Stokta yok')
  })

  it('HATA: seri ≥2 ise sayı yazılır', () => {
    expect(okumaAciklamasi('HATA', 4)).toBe('Sayfada fiyat bulunamadı (4 kez üst üste)')
    expect(okumaAciklamasi('HATA', 1)).toBe('Sayfada fiyat bulunamadı')
    expect(okumaAciklamasi('HATA')).toBe('Sayfada fiyat bulunamadı')
  })

  it('OK, null ve bilinmeyen kod → null; kısa etiket bilinmeyeni olduğu gibi gösterir', () => {
    expect(okumaAciklamasi('OK')).toBeNull()
    expect(okumaAciklamasi(null)).toBeNull()
    expect(okumaAciklamasi('YENI_KOD')).toBeNull()
    expect(okumaKisaEtiket('YENI_KOD')).toBe('YENI_KOD')
    expect(okumaKisaEtiket('ENGELLI')).toBe('bot duvarı')
  })

  it('ton ve "başka kaynak" önerisi', () => {
    expect(okumaTonu('ILK_OKUMA')).toBe('bekliyor')
    expect(okumaTonu('ENGELLI')).toBe('hata')
    expect(okumaTonu('HATA')).toBe('uyari')
    expect(okumaTonu('BILINMEYEN')).toBe('notr')
    expect(['ENGELLI', 'OLU', 'HATA'].every(baskaKaynakOnerilirMi)).toBe(true)
    expect(['OK', 'ILK_OKUMA', 'STOKTA_YOK', null].some(baskaKaynakOnerilirMi)).toBe(false)
  })
})

describe('geriye uyumluluk — alanlar yoksa', () => {
  it('kaynak: yeni alan varsa o, yoksa BEKLEMEDE son_kontrol\'e göre bölünür', () => {
    expect(kaynakOkumaDurumu({ durum: 'BEKLEMEDE', son_kontrol: null, okuma_durumu: 'ENGELLI' }))
      .toBe('ENGELLI')
    expect(kaynakOkumaDurumu({ durum: 'BEKLEMEDE', son_kontrol: null })).toBe('ILK_OKUMA')
    expect(kaynakOkumaDurumu({ durum: 'BEKLEMEDE', son_kontrol: '2026-12-01T10:00:00' }))
      .toBe('DOGRULANIYOR')
    expect(kaynakOkumaDurumu({ durum: 'OLU', son_kontrol: '2026-12-01T10:00:00' })).toBe('OLU')
  })

  it('ürün: alan yoksa yalnızca "fiyatsız ve hiç okunmamış" → ILK_OKUMA, gerisi null', () => {
    expect(urunOkumaDurumu({ guncel_fiyat: null, son_kontrol: null })).toBe('ILK_OKUMA')
    expect(urunOkumaDurumu({ guncel_fiyat: null, son_kontrol: '2026-12-01T10:00:00' })).toBeNull()
    expect(urunOkumaDurumu({ guncel_fiyat: 10, son_kontrol: null })).toBeNull()
    expect(urunOkumaDurumu({ okuma_durumu: null, guncel_fiyat: null, son_kontrol: null })).toBeNull()
    expect(urunOkumaDurumu({ okuma_durumu: 'HATA', guncel_fiyat: 10, son_kontrol: null })).toBe('HATA')
  })

  it('okumaBekleniyor yalnızca ILK_OKUMA / DOGRULANIYOR', () => {
    expect(okumaBekleniyor({ okuma_durumu: 'DOGRULANIYOR', guncel_fiyat: 10, son_kontrol: 'x' })).toBe(true)
    expect(okumaBekleniyor({ okuma_durumu: 'ENGELLI', guncel_fiyat: null, son_kontrol: null })).toBe(false)
  })
})
