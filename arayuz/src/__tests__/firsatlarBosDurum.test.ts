/**
 * BACKLOG D3 kabul ölçütü: üç durum üç ayrı metin veriyor.
 */
import { describe, expect, it } from 'vitest'

import { firsatlarBosDurumu } from '../yardimcilar/firsatlarBosDurum'
import { izleme, urunOzet as urun } from './fabrika'

describe('firsatlarBosDurumu', () => {
  it('firsatlar doluysa null döner — gösterilecek boş durum yok', () => {
    const dolu = [izleme({ urun: urun({ id: 1, ad: 'A' }) })]
    expect(firsatlarBosDurumu([], dolu)).toBeNull()
  })

  it('sorgular henüz yüklenmediyse (undefined) null döner', () => {
    expect(firsatlarBosDurumu(undefined, [])).toBeNull()
    expect(firsatlarBosDurumu([], undefined)).toBeNull()
  })

  it("hiç ürün yoksa 'hic_urun_yok'", () => {
    expect(firsatlarBosDurumu([], [])).toEqual({ tur: 'hic_urun_yok' })
  })

  // T4 — eşik sunucuda: ürün başına `firsat_icin_kalan_gun`.
  it("ürün var ama HİÇBİRİNİN sinyali yoksa 'gecmis_yetersiz', en ilerideki ürünün kalanı", () => {
    const izlemeler = [
      izleme({ urun: urun({ id: 1, ad: 'A', sinyal: null, gecmis_gun: 2, firsat_icin_kalan_gun: 5 }) }),
      izleme({ urun: urun({ id: 2, ad: 'B', sinyal: null, gecmis_gun: 4, firsat_icin_kalan_gun: 3 }) }),
    ]
    expect(firsatlarBosDurumu(izlemeler, [])).toEqual({
      tur: 'gecmis_yetersiz',
      urunSayisi: 2,
      kalanGun: 3,
    })
  })

  it('kalan gün gecmis_gun\'dan yeniden hesaplanmaz; alan yoksa (null) kalan yazılmaz', () => {
    const izlemeler = [
      izleme({ urun: urun({ id: 1, ad: 'A', sinyal: null, gecmis_gun: 2, firsat_icin_kalan_gun: null }) }),
    ]
    expect(firsatlarBosDurumu(izlemeler, [])).toEqual({
      tur: 'gecmis_yetersiz',
      urunSayisi: 1,
      kalanGun: 0,
    })
  })

  it("en az bir ürünün sinyali varsa (yeterli geçmiş) ama hiçbiri dip/ucuz değilse 'iyi_fiyat_yok'", () => {
    const izlemeler = [
      izleme({ urun: urun({ id: 1, ad: 'A', sinyal: 'pahali' }) }),
      izleme({ urun: urun({ id: 2, ad: 'B', sinyal: null }) }), // hâlâ biriktiriyor, önemsiz
    ]
    expect(firsatlarBosDurumu(izlemeler, [])).toEqual({ tur: 'iyi_fiyat_yok' })
  })

  it('eşiğe ulaşmış ürün varsa kalanGun 0', () => {
    const izlemeler = [
      izleme({ urun: urun({ id: 1, ad: 'A', sinyal: null, gecmis_gun: 100, firsat_icin_kalan_gun: 0 }) }),
      izleme({ urun: urun({ id: 2, ad: 'B', sinyal: null, gecmis_gun: 1, firsat_icin_kalan_gun: 6 }) }),
    ]
    const durum = firsatlarBosDurumu(izlemeler, [])
    expect(durum).toEqual({ tur: 'gecmis_yetersiz', urunSayisi: 2, kalanGun: 0 })
  })
})
