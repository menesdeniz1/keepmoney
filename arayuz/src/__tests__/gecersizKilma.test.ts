/**
 * Mutasyon → geçersiz kılınan sorgu anahtarları. Asıl kontrol: Fırsatlar
 * listesi izleme/kaynak mutasyonlarında tazeleniyor, set üyeliği değişince
 * set geçmişi de tazeleniyor.
 */
import { describe, expect, it } from 'vitest'

import { anahtar } from '../api/anahtarlar'
import {
  izlemeEkleAnahtarlari,
  izlemeGuncelleAnahtarlari,
  izlemeSilAnahtarlari,
  kaynakEkleAnahtarlari,
  kaynakSaglikOnaylaAnahtarlari,
  setSilAnahtarlari,
  setUyeCikarAnahtarlari,
  setUyeEkleAnahtarlari,
} from '../yardimcilar/gecersizKilma'

describe('izlemeEkleAnahtarlari', () => {
  it('liste, setler ve fırsatlar tazelenir', () => {
    expect(izlemeEkleAnahtarlari()).toEqual([
      anahtar.izlemeler,
      anahtar.setler,
      anahtar.firsatlar,
    ])
  })
})

describe('izlemeGuncelleAnahtarlari', () => {
  it('detay, liste, setler ve FIRSATLAR tazelenir', () => {
    const k = izlemeGuncelleAnahtarlari(5, { hedef_fiyat: 100 })
    expect(k).toContainEqual(anahtar.izleme(5))
    expect(k).toContainEqual(anahtar.izlemeler)
    expect(k).toContainEqual(anahtar.setler)
    expect(k).toContainEqual(anahtar.firsatlar)
  })

  it('set üyeliği değişmiyorsa set geçmişine dokunmaz', () => {
    expect(izlemeGuncelleAnahtarlari(5, { sustur_gun: 7 })).not.toContainEqual(
      anahtar.setGecmisHepsi,
    )
  })

  it('set üyeliği değişince TÜM set geçmişleri (önek) tazelenir', () => {
    expect(izlemeGuncelleAnahtarlari(5, { set_idler: [1, 2] })).toContainEqual(
      anahtar.setGecmisHepsi,
    )
    // Setlerin hepsinden çıkmak da üyelik değişikliğidir.
    expect(izlemeGuncelleAnahtarlari(5, { set_idler: [] })).toContainEqual(
      anahtar.setGecmisHepsi,
    )
  })

  it('set geçmişi öneki, tekil set anahtarının ÖNEKİ (TanStack önek eşleşmesi)', () => {
    expect(anahtar.setGecmis(3).slice(0, anahtar.setGecmisHepsi.length)).toEqual([
      ...anahtar.setGecmisHepsi,
    ])
  })
})

describe('izlemeSilAnahtarlari', () => {
  it('silinen ürün Fırsatlar, setler ve bildirimlerden de düşer', () => {
    const k = izlemeSilAnahtarlari()
    expect(k).toContainEqual(anahtar.firsatlar)
    expect(k).toContainEqual(anahtar.izlemeler)
    expect(k).toContainEqual(anahtar.setler)
    expect(k).toContainEqual(anahtar.uyarilarHepsi)
    expect(k).toContainEqual(anahtar.setGecmisHepsi)
  })

  it('bildirim öneki, süzgeçli bildirim anahtarlarının ÖNEKİ', () => {
    expect(anahtar.uyarilar(true, ['HEDEF'], 4)[0]).toBe(anahtar.uyarilarHepsi[0])
  })
})

describe('kaynakEkleAnahtarlari', () => {
  it('detay, liste ve fırsatlar tazelenir', () => {
    expect(kaynakEkleAnahtarlari(9)).toEqual([
      anahtar.izleme(9),
      anahtar.izlemeler,
      anahtar.firsatlar,
    ])
  })
})

describe('kaynakSaglikOnaylaAnahtarlari (F7)', () => {
  it('yalnızca detay tazelenir — fiyat ve liste değişmez', () => {
    expect(kaynakSaglikOnaylaAnahtarlari(3)).toEqual([anahtar.izleme(3)])
  })
})

// Set üyeliği değişince ürün DETAY sayfasının `set_idler` alanı da eskir;
// tazelenmezse çıkarılan üyelik detaydaki onay kutusundan geri eklenebiliyordu.
describe('set mutasyonları — ürün detayı dahil', () => {
  it('izleme öneki, tekil detay anahtarının ÖNEKİ ve listeyle karışmaz', () => {
    expect(anahtar.izleme(7).slice(0, anahtar.izlemeHepsi.length)).toEqual([
      ...anahtar.izlemeHepsi,
    ])
    expect(anahtar.izlemeler[0]).not.toBe(anahtar.izlemeHepsi[0])
  })

  it('setSilAnahtarlari: setler, liste, TÜM detaylar ve geçmişler', () => {
    const k = setSilAnahtarlari()
    expect(k).toContainEqual(anahtar.setler)
    expect(k).toContainEqual(anahtar.izlemeler)
    expect(k).toContainEqual(anahtar.izlemeHepsi)
    expect(k).toContainEqual(anahtar.setGecmisHepsi)
  })

  it('setUyeEkleAnahtarlari: setler, liste, TÜM detaylar ve o setin geçmişi', () => {
    const k = setUyeEkleAnahtarlari(4)
    expect(k).toContainEqual(anahtar.setler)
    expect(k).toContainEqual(anahtar.izlemeler)
    expect(k).toContainEqual(anahtar.izlemeHepsi)
    expect(k).toContainEqual(anahtar.setGecmis(4))
  })

  it('setUyeCikarAnahtarlari: setler, liste, TÜM detaylar ve o setin geçmişi', () => {
    const k = setUyeCikarAnahtarlari(4)
    expect(k).toContainEqual(anahtar.setler)
    expect(k).toContainEqual(anahtar.izlemeler)
    expect(k).toContainEqual(anahtar.izlemeHepsi)
    expect(k).toContainEqual(anahtar.setGecmis(4))
  })
})
