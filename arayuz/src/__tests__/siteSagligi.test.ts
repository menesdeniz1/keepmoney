import { describe, expect, it } from 'vitest'

import { basariSeviyesi, oranBicim, sonDurumEtiketi } from '../api/sistem'

describe('basariSeviyesi', () => {
  const d = (basarili: number, basarisiz: number, basari_orani: number) =>
    ({ basarili, basarisiz, basari_orani })
  it('hiç deneme yoksa bilinmiyor (kırmızı değil)', () => {
    expect(basariSeviyesi(d(0, 0, 0))).toBe('bilinmiyor')
  })
  it('eşikler: >=90 iyi, >=60 orta, altı kötü', () => {
    expect(basariSeviyesi(d(9, 1, 90))).toBe('iyi')
    expect(basariSeviyesi(d(100, 0, 100))).toBe('iyi')
    expect(basariSeviyesi(d(89, 11, 89.9))).toBe('orta')
    expect(basariSeviyesi(d(6, 4, 60))).toBe('orta')
    expect(basariSeviyesi(d(59, 41, 59.9))).toBe('kotu')
    expect(basariSeviyesi(d(0, 5, 0))).toBe('kotu')
  })
})

describe('oranBicim', () => {
  it('Türkçe ondalık virgül', () => {
    expect(oranBicim(97.5)).toBe('%97,5')
    expect(oranBicim(100)).toBe('%100')
    expect(oranBicim(33.333)).toBe('%33,3')
  })
})

describe('sonDurumEtiketi', () => {
  it('bilinen durumlar Türkçe', () => {
    expect(sonDurumEtiketi('OK')).toBe('Okunuyor')
    expect(sonDurumEtiketi('ENGELLI')).toBe('Engelliyor')
  })
  it('bilinmeyen olduğu gibi, boş için tire', () => {
    expect(sonDurumEtiketi('YENI_DURUM')).toBe('YENI_DURUM')
    expect(sonDurumEtiketi(null)).toBe('—')
  })
})
