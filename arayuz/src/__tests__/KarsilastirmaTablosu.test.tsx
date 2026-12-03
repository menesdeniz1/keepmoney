/**
 * B3 — set karşılaştırma tablosu. Metinler CLI'daki
 * (`cli.py::_karsilastirma_satiri`) ile aynı bilgiyi taşımalı; bileşen
 * hiçbir alanı yeniden hesaplamaz, yalnızca biçimler.
 */
import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import type { KarsilastirmaSatiri } from '../api/tipler'
import KarsilastirmaTablosu from '../bilesenler/KarsilastirmaTablosu'
import { tl } from '../yardimcilar/bicim'
import { hedefeUzaklikMetni, ikinciSaticiNotu } from '../yardimcilar/karsilastirma'
import { fiyatYokMetni } from '../yardimcilar/kaynakDurumu'

function satir(ek: Partial<KarsilastirmaSatiri>): KarsilastirmaSatiri {
  return {
    izleme_id: 1,
    urun_id: 1,
    ad: 'Monitör A',
    kategori: null,
    kilitli: false,
    aktif: true,
    fiyat: 10000,
    toplama_girer: true,
    satici: 'magaza.com',
    kaynak_durumu: 'OK',
    fiyat_yok_sebebi: null,
    satici_sayisi: null,
    ikinci_fiyat: null,
    ikinci_fark_yuzde: null,
    tek_satici_notu: false,
    hedef_fiyat: null,
    hedefe_uzaklik_tl: null,
    hedefe_uzaklik_yuzde: null,
    hedefte: false,
    eski_fiyatla_hedef_alti: false,
    etkin_fiyat: null,
    ek_maliyet: null,
    fiyat_ts: null,
    fiyat_bayat_gun: null,
    son_kontrol: null,
    puan: null,
    yorum_sayisi: null,
    sinyal: null,
    yuzdelik: null,
    gecmis_gun: null,
    ...ek,
  }
}

function ciz(satirlar: KarsilastirmaSatiri[]) {
  return render(
    <MemoryRouter>
      <KarsilastirmaTablosu satirlar={satirlar} />
    </MemoryRouter>,
  )
}

function satirOgesi(id: number) {
  return within(screen.getByTestId(`karsilastirma-satiri-${id}`))
}

describe('KarsilastirmaTablosu', () => {
  it('fiyatlı satır: fiyat, fiyat yaşı, satıcı sayısı, puan ve sinyal', () => {
    ciz([satir({
      fiyat: 10000, fiyat_bayat_gun: 3, fiyat_ts: '2026-11-30T09:00:00',
      satici_sayisi: 4, ikinci_fiyat: 11800, ikinci_fark_yuzde: 18,
      puan: 4.6, yorum_sayisi: 120, sinyal: 'dip', yuzdelik: 92, gecmis_gun: 40,
    })])
    const s = satirOgesi(1)
    expect(s.getByText('Monitör A')).toBeTruthy()
    expect(s.getByText((m) => m.replace(/\s/g, ' ').includes('10.000,00'))).toBeTruthy()
    expect(s.getByText('3 gün önceki fiyat')).toBeTruthy()
    expect(s.getByText('4 satıcı')).toBeTruthy()
    expect(s.getByText('2. satıcı %18 pahalı')).toBeTruthy()
    expect(s.getByText(/4,6/)).toBeTruthy()
    expect(s.getByText(/120 yorum/)).toBeTruthy()
    expect(s.getByText('90 günün dibi')).toBeTruthy()
    expect(s.queryByText('bot duvarı')).toBeNull()
  })

  it('fiyatsız satır: fiyat yerine sebep metni, satır yine tabloda', () => {
    ciz([
      satir({ izleme_id: 1 }),
      satir({
        izleme_id: 2, ad: 'Monitör B', fiyat: null, toplama_girer: false,
        kaynak_durumu: 'ENGELLI', fiyat_yok_sebebi: 'ENGELLI',
      }),
    ])
    const s = satirOgesi(2)
    expect(s.getByText('Monitör B')).toBeTruthy()
    expect(s.getByText('bot duvarı')).toBeTruthy()
    // Sıra sunucunun: bileşen yeniden sıralamaz, fiyatsız sonda kalır.
    const satirlar = screen.getAllByTestId(/karsilastirma-satiri-/)
    expect(satirlar.map((t) => t.dataset.testid)).toEqual([
      'karsilastirma-satiri-1', 'karsilastirma-satiri-2',
    ])
  })

  it('fiyatlı ama kaynağı okunamayan satırda "kaynak:" notu', () => {
    ciz([satir({ kaynak_durumu: 'HATA' })])
    expect(satirOgesi(1).getByText('kaynak: okuma hatası')).toBeTruthy()
  })

  it('hedefteki satırda "hedefte" yazar', () => {
    ciz([satir({
      fiyat: 900, hedef_fiyat: 1000, hedefe_uzaklik_tl: -100, hedefe_uzaklik_yuzde: -10,
      hedefte: true,
    })])
    expect(satirOgesi(1).getByText('hedefte')).toBeTruthy()
  })

  it('F3: bayat fiyatlı üye hedefin altında olsa da "hedefte" yazmaz, CLI cümlesi çıkar', () => {
    // Sunucu: fiyat ≤ hedef ama 7 günden eski → hedefte=false,
    // eski_fiyatla_hedef_alti=true. Uzaklık negatif olsa da karar sunucunun.
    ciz([satir({
      fiyat: 900, hedef_fiyat: 1000, hedefe_uzaklik_tl: -100, hedefe_uzaklik_yuzde: -10,
      fiyat_ts: '2026-11-20T10:00:00Z', fiyat_bayat_gun: 13,
      hedefte: false, eski_fiyatla_hedef_alti: true,
    })])
    const s = satirOgesi(1)
    expect(s.getByText('fiyat eski (hedefte sayılmadı)')).toBeTruthy()
    expect(s.queryByText('hedefte')).toBeNull()
  })

  it('F3: uzaklık negatif ama sunucu "hedefte" demediyse hedef satırı boş kalır', () => {
    ciz([satir({
      fiyat: 900, hedef_fiyat: 1000, hedefe_uzaklik_tl: -100, hedefe_uzaklik_yuzde: -10,
    })])
    const s = satirOgesi(1)
    expect(s.queryByText('hedefte')).toBeNull()
    expect(s.queryByText(/var$/)).toBeNull()
  })

  it('hedefe uzak satırda "X TL (%Y) var" yazar', () => {
    ciz([satir({
      fiyat: 1100, hedef_fiyat: 1000, hedefe_uzaklik_tl: 100, hedefe_uzaklik_yuzde: 10,
    })])
    const s = satirOgesi(1)
    expect(s.getByText((m) => /^₺?\s?100,00\s?₺? \(%10,0\) var$/.test(m.replace(/\s/g, ' '))))
      .toBeTruthy()
    expect(s.queryByText('hedefte')).toBeNull()
  })

  it('%0 farkta 2. satıcı notu çıkmaz', () => {
    ciz([satir({ satici_sayisi: 3, ikinci_fiyat: 10040, ikinci_fark_yuzde: 0.4 })])
    const s = satirOgesi(1)
    expect(s.getByText('3 satıcı')).toBeTruthy()
    expect(s.queryByText(/2\. satıcı/)).toBeNull()
  })

  it('kilitli ve duraklatılmış işaretleri', () => {
    ciz([satir({ kilitli: true, aktif: false })])
    const s = satirOgesi(1)
    expect(s.getByText('kilitli')).toBeTruthy()
    expect(s.getByText('duraklatıldı')).toBeTruthy()
  })

  it('üye yoksa tablo yerine "Üye yok."', () => {
    ciz([])
    expect(screen.getByText('Üye yok.')).toBeTruthy()
    expect(screen.queryByRole('table')).toBeNull()
  })
})

describe('karşılaştırma metinleri', () => {
  it('2. satıcı notu CLI ile aynı yuvarlar (yarımda çifte)', () => {
    expect(ikinciSaticiNotu(null)).toBeNull()
    expect(ikinciSaticiNotu(0)).toBeNull()
    expect(ikinciSaticiNotu(0.5)).toBeNull()
    expect(ikinciSaticiNotu(1.5)).toBe('2. satıcı %2 pahalı')
    expect(ikinciSaticiNotu(2.5)).toBe('2. satıcı %2 pahalı')
    expect(ikinciSaticiNotu(17.6)).toBe('2. satıcı %18 pahalı')
  })

  it('hedefe uzaklık: karar sunucunun alanlarından, cümleler CLI ile aynı', () => {
    const bos = {
      hedefte: false, eski_fiyatla_hedef_alti: false,
      hedefe_uzaklik_tl: null, hedefe_uzaklik_yuzde: null,
    }
    expect(hedefeUzaklikMetni({ ...bos, hedefte: true, hedefe_uzaklik_tl: 0 })).toBe('hedefte')
    expect(hedefeUzaklikMetni({ ...bos, eski_fiyatla_hedef_alti: true, hedefe_uzaklik_tl: -5 }))
      .toBe('fiyat eski (hedefte sayılmadı)')
    expect(hedefeUzaklikMetni({ ...bos, hedefe_uzaklik_tl: 0 })).toBeNull()
    expect(hedefeUzaklikMetni(bos)).toBeNull()
  })

  it('fiyatsızlık metni: "OK" ve null sebep değildir', () => {
    expect(fiyatYokMetni('OK')).toBe('fiyat bilinmiyor')
    expect(fiyatYokMetni(null)).toBe('fiyat bilinmiyor')
    expect(fiyatYokMetni('BEKLEMEDE')).toBe('bekliyor')
    expect(fiyatYokMetni('OLU')).toBe('ölü link')
  })
})

describe('KarsilastirmaTablosu — ek maliyet (F5)', () => {
  it('kilitsiz ek maliyetli satırda "ek maliyet dahil X", kilitli satırda yok', () => {
    ciz([
      satir({ izleme_id: 1, fiyat: 18000, etkin_fiyat: 19000, ek_maliyet: 1000 }),
      satir({ izleme_id: 2, kilitli: true, fiyat: 18700, etkin_fiyat: 18700, ek_maliyet: null }),
      satir({ izleme_id: 3, fiyat: 18500, etkin_fiyat: 18500 }),
    ])
    expect(satirOgesi(1).getByText(`ek maliyet dahil ${tl(19000)}`)).toBeTruthy()
    expect(satirOgesi(2).queryByText(/ek maliyet dahil/)).toBeNull()
    expect(satirOgesi(3).queryByText(/ek maliyet dahil/)).toBeNull()
  })
})
