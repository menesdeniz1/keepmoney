/**
 * Hata sınıflandırması: yalnızca 401 "oturum yok", 404 "bulunamadı";
 * parça yükleme hatası tanıma, otomatik yenilemenin BİR KEZ olması ve
 * girişten sonra dönülecek adresin güvenli süzülmesi.
 */
import { describe, expect, it } from 'vitest'

import { ApiHatasi } from '../api/istemci'
import {
  benYenidenDenensinMi,
  bulunamadiMi,
  girisSonrasiAdres,
  hataMesaji,
  oturumYokMu,
  PARCA_YENILEME_ARALIGI_MS,
  parcaIcinYenilensinMi,
  parcaYuklemeHatasiMi,
} from '../yardimcilar/hataDurumu'

describe('oturumYokMu', () => {
  it('yalnızca 401 ApiHatasi oturum yok demektir', () => {
    expect(oturumYokMu(new ApiHatasi('x', 401))).toBe(true)
  })

  it('502, 500, 403 ve ağ hatası oturum hakkında bir şey söylemez', () => {
    expect(oturumYokMu(new ApiHatasi('x', 502))).toBe(false)
    expect(oturumYokMu(new ApiHatasi('x', 500))).toBe(false)
    expect(oturumYokMu(new ApiHatasi('x', 403))).toBe(false)
    expect(oturumYokMu(new TypeError('Failed to fetch'))).toBe(false)
    expect(oturumYokMu(null)).toBe(false)
  })
})

describe('benYenidenDenensinMi', () => {
  it('401 hiç denenmez', () => {
    expect(benYenidenDenensinMi(0, new ApiHatasi('x', 401))).toBe(false)
  })

  it('geçici hata en fazla 2 kez daha denenir', () => {
    const hata = new ApiHatasi('x', 502)
    expect(benYenidenDenensinMi(0, hata)).toBe(true)
    expect(benYenidenDenensinMi(1, hata)).toBe(true)
    expect(benYenidenDenensinMi(2, hata)).toBe(false)
    expect(benYenidenDenensinMi(0, new TypeError('Failed to fetch'))).toBe(true)
  })
})

describe('bulunamadiMi', () => {
  it('404 bulunamadı, 500 değil', () => {
    expect(bulunamadiMi(new ApiHatasi('x', 404))).toBe(true)
    expect(bulunamadiMi(new ApiHatasi('x', 500))).toBe(false)
    expect(bulunamadiMi(new TypeError('x'))).toBe(false)
  })
})

describe('hataMesaji', () => {
  it('4xx sunucu mesajını taşır', () => {
    expect(hataMesaji(new ApiHatasi('Bu ürünü zaten izliyorsun', 409))).toBe(
      'Bu ürünü zaten izliyorsun',
    )
  })

  it('5xx ve ağ hatası için anlaşılır genel cümle', () => {
    expect(hataMesaji(new ApiHatasi('İstek başarısız (502)', 502))).toBe(
      'Sunucu şu an yanıt veremiyor.',
    )
    expect(hataMesaji(new TypeError('Failed to fetch'))).toBe('Sunucuya ulaşılamadı.')
    expect(hataMesaji('garip')).toBe('Beklenmeyen bir hata oldu.')
  })
})

describe('parcaYuklemeHatasiMi', () => {
  it('tarayıcıların parça hatası mesajlarını tanır', () => {
    expect(
      parcaYuklemeHatasiMi(
        new TypeError(
          'Failed to fetch dynamically imported module: https://x/assets/FiyatGrafigi-abc.js',
        ),
      ),
    ).toBe(true)
    expect(
      parcaYuklemeHatasiMi(new TypeError('error loading dynamically imported module')),
    ).toBe(true)
    expect(parcaYuklemeHatasiMi(new TypeError('Importing a module script failed.'))).toBe(true)
    const e = new Error('x')
    e.name = 'ChunkLoadError'
    expect(parcaYuklemeHatasiMi(e)).toBe(true)
  })

  it('sıradan render hatasını parça hatası saymaz', () => {
    expect(
      parcaYuklemeHatasiMi(new TypeError("Cannot read properties of undefined (reading 'x')")),
    ).toBe(false)
    expect(parcaYuklemeHatasiMi('Failed to fetch dynamically imported module')).toBe(false)
  })
})

describe('parcaIcinYenilensinMi', () => {
  const simdi = 1_000_000_000

  it('daha önce otomatik yenileme yoksa yenilenir', () => {
    expect(parcaIcinYenilensinMi(null, simdi)).toBe(true)
  })

  it('az önce yenilendiyse İKİNCİ KEZ yenilenmez (döngü yok)', () => {
    expect(parcaIcinYenilensinMi(String(simdi - 5_000), simdi)).toBe(false)
  })

  it('aralık geçtiyse (sonraki bir sürüm) yeniden yenilenebilir', () => {
    expect(
      parcaIcinYenilensinMi(String(simdi - PARCA_YENILEME_ARALIGI_MS - 1), simdi),
    ).toBe(true)
  })

  it('bozuk kayıt yenilemeyi engellemez', () => {
    expect(parcaIcinYenilensinMi('abc', simdi)).toBe(true)
  })
})

describe('girisSonrasiAdres', () => {
  it('uygulama içi korumalı adrese döner (arama dahil)', () => {
    expect(girisSonrasiAdres({ geri: '/izleme/5' })).toBe('/izleme/5')
    expect(girisSonrasiAdres({ geri: '/uyarilar?watch_id=3' })).toBe('/uyarilar?watch_id=3')
  })

  it('durum yoksa ya da geçersizse köke düşer', () => {
    expect(girisSonrasiAdres(null)).toBe('/')
    expect(girisSonrasiAdres(undefined)).toBe('/')
    expect(girisSonrasiAdres({})).toBe('/')
    expect(girisSonrasiAdres({ geri: 42 })).toBe('/')
  })

  it('dış adresleri reddeder (açık yönlendirme yok)', () => {
    expect(girisSonrasiAdres({ geri: 'https://kotu.site' })).toBe('/')
    expect(girisSonrasiAdres({ geri: '//kotu.site/x' })).toBe('/')
    expect(girisSonrasiAdres({ geri: '/\\kotu.site' })).toBe('/')
  })

  it("/giris'in kendisine dönmez (döngü yok)", () => {
    expect(girisSonrasiAdres({ geri: '/giris' })).toBe('/')
    expect(girisSonrasiAdres({ geri: '/giris?x=1' })).toBe('/')
  })
})
