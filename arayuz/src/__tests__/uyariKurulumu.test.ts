/**
 * BACKLOG E3 kabul ölçütleri: önizleme doğru hesaplanıyor, geçmiş
 * yeterlilik kontrolü doğru, özet cümlesi seçili kuralları doğru anlatıyor.
 */
import { describe, expect, it } from 'vitest'

import { tl } from '../yardimcilar/bicim'

import {
  formBaslangici,
  EK_MALIYET_GECERSIZ_MESAJI,
  formdanTaslak,
  HEDEF_GECERSIZ_MESAJI,
  ozetCumlesi,
  taslakBaslangici,
  taslaktanPatchGovdesi,
  yuzdeKullanilabilirMi,
  yuzdeOnizlemesi,
  YUZDE_ESIGI_GUN,
  type UyariTaslagi,
} from '../yardimcilar/uyariKurulumu'

describe('yuzdeOnizlemesi', () => {
  it('medyan * (1 - yüzde/100) hesaplar', () => {
    expect(yuzdeOnizlemesi(1000, 15)).toBeCloseTo(850)
  })

  it('BACKLOG örneği: medyan 2857 civarı, %15 → yaklaşık 2428', () => {
    expect(yuzdeOnizlemesi(2857, 15)).toBeCloseTo(2428.45, 1)
  })

  it('medyan yoksa null döner', () => {
    expect(yuzdeOnizlemesi(null, 15)).toBeNull()
  })

  it('yüzde yoksa/sıfırsa/negatifse null döner', () => {
    expect(yuzdeOnizlemesi(1000, null)).toBeNull()
    expect(yuzdeOnizlemesi(1000, 0)).toBeNull()
    expect(yuzdeOnizlemesi(1000, -5)).toBeNull()
  })

  it('NaN girdi null döner — hata fırlatmaz', () => {
    expect(yuzdeOnizlemesi(1000, NaN)).toBeNull()
  })
})

describe('yuzdeKullanilabilirMi', () => {
  it(`gecmis_gun >= ${YUZDE_ESIGI_GUN} ise kullanılabilir`, () => {
    expect(yuzdeKullanilabilirMi(YUZDE_ESIGI_GUN)).toBe(true)
    expect(yuzdeKullanilabilirMi(YUZDE_ESIGI_GUN + 10)).toBe(true)
  })

  it(`gecmis_gun < ${YUZDE_ESIGI_GUN} ise KULLANILAMAZ`, () => {
    expect(yuzdeKullanilabilirMi(YUZDE_ESIGI_GUN - 1)).toBe(false)
    expect(yuzdeKullanilabilirMi(0)).toBe(false)
  })

  it('gecmis_gun null ise kullanılamaz', () => {
    expect(yuzdeKullanilabilirMi(null)).toBe(false)
  })
})

describe('taslakBaslangici', () => {
  it('mevcut izlemenin gerçek değerlerinden başlar', () => {
    const taslak = taslakBaslangici({
      hedef_fiyat: 5000,
      dusus_yuzdesi: 15,
      yeniden_kur_gun: 30,
      ek_maliyet: null,
    })
    expect(taslak).toEqual({ hedefFiyat: 5000, yuzde: 15, yenidenKurGun: 30, ekMaliyet: null })
  })

  it('yeniden_kur_gun null ise varsayılana (7) düşer', () => {
    const taslak = taslakBaslangici({
      hedef_fiyat: null,
      dusus_yuzdesi: null,
      yeniden_kur_gun: null,
      ek_maliyet: null,
    })
    expect(taslak.yenidenKurGun).toBe(7)
  })
})

describe('ozetCumlesi', () => {
  it('yalnızca hedef fiyat kuruluysa yalnızca onu anlatır', () => {
    const taslak: UyariTaslagi = { hedefFiyat: 5500, yuzde: null, yenidenKurGun: 7, ekMaliyet: null }
    expect(ozetCumlesi(taslak, null)).toBe(
      '₺5.500,00 altına inince haber verilir; uyarıdan sonra 7 gün susar.',
    )
  })

  it('yalnızca yüzde kuruluysa önizleme fiyatını da cümleye katar', () => {
    const taslak: UyariTaslagi = { hedefFiyat: null, yuzde: 15, yenidenKurGun: 3, ekMaliyet: null }
    const cumle = ozetCumlesi(taslak, 1000)
    expect(cumle).toBe(
      '90 günlük medyanın %15 altına düşünce (yaklaşık ₺850,00 ve altı) ' +
        'haber verilir; uyarıdan sonra 3 gün susar.',
    )
  })

  it("BACKLOG'un kendi örneği: HEM hedef HEM yüzde kuruluysa 'ya da' ile birleşir", () => {
    const taslak: UyariTaslagi = { hedefFiyat: 5500, yuzde: 15, yenidenKurGun: 7, ekMaliyet: null }
    const cumle = ozetCumlesi(taslak, 2857)
    expect(cumle).toContain('₺5.500,00 altına inince ya da')
    expect(cumle).toContain('90 günlük medyanın %15 altına düşünce')
    expect(cumle.indexOf('₺5.500,00')).toBeLessThan(cumle.indexOf('90 günlük'))
  })

  it("hiçbiri kurulu değilse yalnızca dip cümlesi — rearm EKLENMEZ (DIP cooldown kullanmıyor)", () => {
    const taslak: UyariTaslagi = { hedefFiyat: null, yuzde: null, yenidenKurGun: 7, ekMaliyet: null }
    expect(ozetCumlesi(taslak, null)).toBe(
      'Ürün 90 günün ya da tüm zamanların dibini kırınca haber verilir.',
    )
  })

  it("yeniden_kur_gun=0 ('hiç') seçiliyse 'bir daha haber verilmez' der", () => {
    const taslak: UyariTaslagi = { hedefFiyat: 5000, yuzde: null, yenidenKurGun: 0, ekMaliyet: null }
    expect(ozetCumlesi(taslak, null)).toBe(
      '₺5.000,00 altına inince haber verilir; bir daha haber verilmez.',
    )
  })

  it('yüzde kuruluyken medyan henüz yoksa (önizleme hesaplanamaz) parantezli tahmini atlar', () => {
    const taslak: UyariTaslagi = { hedefFiyat: null, yuzde: 15, yenidenKurGun: 7, ekMaliyet: null }
    const cumle = ozetCumlesi(taslak, null)
    expect(cumle).not.toContain('yaklaşık')
    expect(cumle).toContain('90 günlük medyanın %15 altına düşünce haber verilir')
  })
})

describe('formBaslangici', () => {
  it('taslakBaslangici üzerine kurulu: kayıtlı değerler kutuları işaretler', () => {
    expect(
      formBaslangici({
        hedef_fiyat: 1299.9, dusus_yuzdesi: 15, yeniden_kur_gun: null, ek_maliyet: null,
      }),
    ).toEqual({
      hedefAcik: true,
      hedefMetin: '1299.9',
      yuzdeAcik: true,
      yuzdeMetin: '15',
      yenidenKurGun: 7,
      ekMaliyetMetin: '',
    })
  })

  it('kayıtlı değer yoksa kutular kapalı, metinler boş', () => {
    expect(
      formBaslangici({
        hedef_fiyat: null, dusus_yuzdesi: null, yeniden_kur_gun: 30, ek_maliyet: null,
      }),
    ).toEqual({
      hedefAcik: false,
      hedefMetin: '',
      yuzdeAcik: false,
      yuzdeMetin: '',
      yenidenKurGun: 30,
      ekMaliyetMetin: '',
    })
  })
})

describe('formdanTaslak', () => {
  const temel = {
    hedefAcik: false,
    hedefMetin: '',
    yuzdeAcik: false,
    yuzdeMetin: '',
    yenidenKurGun: 7,
    ekMaliyetMetin: '',
  }

  it('kutu işaretliyken BOŞ hedef hata verir — kayıtlı hedef sessizce silinmez', () => {
    const { hata } = formdanTaslak({ ...temel, hedefAcik: true, hedefMetin: '' }, true)
    expect(hata).toBe(HEDEF_GECERSIZ_MESAJI)
  })

  it('kutu işaretliyken geçersiz/sıfır/negatif hedef hata verir', () => {
    for (const metin of ['abc', '0', '-5', '   ']) {
      expect(formdanTaslak({ ...temel, hedefAcik: true, hedefMetin: metin }, true).hata).toBe(
        HEDEF_GECERSIZ_MESAJI,
      )
    }
  })

  it('kuruşlu hedef kabul edilir', () => {
    const { taslak, hata } = formdanTaslak(
      { ...temel, hedefAcik: true, hedefMetin: '1299.90' },
      true,
    )
    expect(hata).toBeNull()
    expect(taslak.hedefFiyat).toBe(1299.9)
  })

  it('kutu işaretli DEĞİLSE hedef bilerek null gider (kaldırma yolu bu)', () => {
    const { taslak, hata } = formdanTaslak({ ...temel, hedefMetin: '500' }, true)
    expect(hata).toBeNull()
    expect(taslak.hedefFiyat).toBeNull()
  })

  it('yüzde davranışı değişmedi: geçmiş yetersizse ya da boşsa null', () => {
    expect(formdanTaslak({ ...temel, yuzdeAcik: true, yuzdeMetin: '15' }, true).taslak.yuzde).toBe(15)
    expect(formdanTaslak({ ...temel, yuzdeAcik: true, yuzdeMetin: '15' }, false).taslak.yuzde).toBeNull()
    expect(formdanTaslak({ ...temel, yuzdeAcik: true, yuzdeMetin: '' }, true).taslak.yuzde).toBeNull()
  })

  it('yeniden kurma süresi taslağa aynen geçer', () => {
    expect(formdanTaslak({ ...temel, yenidenKurGun: 0 }, true).taslak.yenidenKurGun).toBe(0)
  })
})

describe('taslaktanPatchGovdesi', () => {
  it('taslağı PATCH alanlarına birebir çevirir — boş alanlar açık null olarak gider (TEMİZLE)', () => {
    const taslak: UyariTaslagi = { hedefFiyat: null, yuzde: 15, yenidenKurGun: 30, ekMaliyet: null }
    expect(taslaktanPatchGovdesi(taslak)).toEqual({
      hedef_fiyat: null,
      dusus_yuzdesi: 15,
      yeniden_kur_gun: 30,
      ek_maliyet: null,
    })
  })
})

describe('ek maliyet (F5)', () => {
  const temel = {
    hedefAcik: false,
    hedefMetin: '',
    yuzdeAcik: false,
    yuzdeMetin: '',
    yenidenKurGun: 7,
    ekMaliyetMetin: '',
  }

  it('özet cümlesi ek maliyet varken "ek maliyet dahil" der, yokken değişmez', () => {
    const eksiz: UyariTaslagi = { hedefFiyat: 18000, yuzde: null, yenidenKurGun: 7, ekMaliyet: null }
    expect(ozetCumlesi(eksiz, null)).toBe(
      `${tl(18000)} altına inince haber verilir; uyarıdan sonra 7 gün susar.`,
    )
    expect(ozetCumlesi({ ...eksiz, ekMaliyet: 500 }, null)).toBe(
      `ek maliyet dahil ${tl(18000)} altına inince haber verilir; uyarıdan sonra 7 gün susar.`,
    )
  })

  it('taslak ve form mevcut ek maliyetle başlar', () => {
    const izleme = { hedef_fiyat: null, dusus_yuzdesi: null, yeniden_kur_gun: null, ek_maliyet: 249.9 }
    expect(taslakBaslangici(izleme).ekMaliyet).toBe(249.9)
    expect(formBaslangici(izleme).ekMaliyetMetin).toBe('249.9')
  })

  it('boş alan null (kaldırır), kuruşlu tutar kabul edilir', () => {
    expect(formdanTaslak(temel, true)).toMatchObject({ ekHata: null, taslak: { ekMaliyet: null } })
    expect(formdanTaslak({ ...temel, ekMaliyetMetin: ' 249.90 ' }, true)).toMatchObject({
      ekHata: null, taslak: { ekMaliyet: 249.9 },
    })
  })

  it('0, negatif ve sayı olmayan tutar reddedilir', () => {
    for (const metin of ['0', '-5', 'abc']) {
      const { ekHata, taslak } = formdanTaslak({ ...temel, ekMaliyetMetin: metin }, true)
      expect(ekHata).toBe(EK_MALIYET_GECERSIZ_MESAJI)
      expect(taslak.ekMaliyet).toBeNull()
    }
  })

  it('PATCH gövdesi ek maliyeti gönderir; boşsa açık null', () => {
    const taslak: UyariTaslagi = { hedefFiyat: null, yuzde: null, yenidenKurGun: 7, ekMaliyet: 300 }
    expect(taslaktanPatchGovdesi(taslak).ek_maliyet).toBe(300)
    const govde = taslaktanPatchGovdesi({ ...taslak, ekMaliyet: null })
    expect('ek_maliyet' in govde && govde.ek_maliyet === null).toBe(true)
  })
})
