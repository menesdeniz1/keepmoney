/**
 * Telegram bağlama panelinin saf kuralları: geri sayım, yoklamanın ne
 * zaman durduğu ve elle gönderilecek metin.
 */
import { describe, expect, it } from 'vitest'

import {
  baglamaKodu,
  baslangicKalanSn,
  kalanSaniye,
  startMetni,
  sureBicim,
  yoklamaSurmeli,
} from '../api/telegram'

describe('sureBicim', () => {
  it('dakika:saniye, saniye iki haneli', () => {
    expect(sureBicim(581)).toBe('9:41')
    expect(sureBicim(600)).toBe('10:00')
    expect(sureBicim(65)).toBe('1:05')
    expect(sureBicim(9)).toBe('0:09')
  })
  it('sıfır ve negatif 0:00', () => {
    expect(sureBicim(0)).toBe('0:00')
    expect(sureBicim(-5)).toBe('0:00')
  })
})

describe('kalanSaniye', () => {
  it('yerel olarak geçen süreyi düşer', () => {
    expect(kalanSaniye(600, 1_000, 1_000)).toBe(600)
    expect(kalanSaniye(600, 1_000, 20_999)).toBe(581)
  })
  it('sıfırın altına inmez', () => {
    expect(kalanSaniye(10, 0, 60_000)).toBe(0)
  })
  it('saat geri giderse (negatif geçen süre) kalan ARTMAZ', () => {
    expect(kalanSaniye(100, 10_000, 0)).toBe(100)
  })
})

describe('baslangicKalanSn', () => {
  it('sunucunun kalan_sn değerini kullanır', () => {
    expect(baslangicKalanSn({ gecerlilik_dk: 10, kalan_sn: 412 })).toBe(412)
    expect(baslangicKalanSn({ gecerlilik_dk: 10, kalan_sn: 0 })).toBe(0)
  })
  it('eski sunucuda (kalan_sn yok) toplam ömre düşer', () => {
    expect(baslangicKalanSn({ gecerlilik_dk: 10 })).toBe(600)
  })
})

describe('baglamaKodu / startMetni', () => {
  it('sunucu kodu gönderiyorsa onu kullanır', () => {
    expect(baglamaKodu({ baglanti: 'https://t.me/b?start=X', kod: 'abc_-1' })).toBe('abc_-1')
  })
  it('kod yoksa bağlantının start parametresinden çıkarır', () => {
    expect(baglamaKodu({ baglanti: 'https://t.me/km_bot?start=Zz9-_q' })).toBe('Zz9-_q')
  })
  it('start parametresi yoksa boş dizge', () => {
    expect(baglamaKodu({ baglanti: 'https://t.me/km_bot' })).toBe('')
  })
  it('/start KOD metni', () => {
    expect(startMetni('abc')).toBe('/start abc')
  })
})

describe('yoklamaSurmeli', () => {
  const temel = { panelAcik: true, bagli: false, kalanSn: 300 }
  it('panel açık, bağlı değil, süre var → yokla', () => {
    expect(yoklamaSurmeli(temel)).toBe(true)
  })
  it('bağlanınca durur', () => {
    expect(yoklamaSurmeli({ ...temel, bagli: true })).toBe(false)
  })
  it('süre dolunca durur', () => {
    expect(yoklamaSurmeli({ ...temel, kalanSn: 0 })).toBe(false)
  })
  it('panel kapalıyken yoklanmaz', () => {
    expect(yoklamaSurmeli({ ...temel, panelAcik: false })).toBe(false)
  })
})
