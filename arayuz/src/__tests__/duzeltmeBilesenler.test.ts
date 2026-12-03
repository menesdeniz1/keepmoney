/**
 * H5 — bileşen ve yardımcı dosyalardaki doğrulanmış hataların düzeltmeleri.
 * Her test önce kırmızıydı (düzeltme öncesi), sonra yeşile döndü.
 */
import { describe, expect, it } from 'vitest'

import type { Izleme, KaynakSerisi, UrunOzet } from '../api/tipler'
import { kisaTl, tarih, tarihSaat, tl } from '../yardimcilar/bicim'
import { enUcuzKaynak } from '../yardimcilar/kaynakDurumu'
import { enUcuzKaynakId, kaynakStilleri } from '../yardimcilar/kaynakRenkleri'
import { yonelmeEki, yonelmeEkiEkle } from '../yardimcilar/turkceEk'
import { bugunDegisenSayisi } from '../yardimcilar/ustKutucuklar'
import {
  formBaslangici, formdanTaslak, taslaktanPatchGovdesi,
} from '../yardimcilar/uyariKurulumu'
import { yenidenKurmaDurumu, yenidenKurmaMetni } from '../yardimcilar/yenidenKurma'

// ── Madde 1: "bugün değişen" fiyatın GERÇEK zamanına bakar ─────────────

function urun(ek: Partial<UrunOzet> & { id: number }): UrunOzet {
  return {
    ad: 'A', kategori: null, guncel_fiyat: null, guncel_satici: null, puan: null,
    yorum_sayisi: null, son_kontrol: null, sinyal: null, dip90: null, medyan90: null,
    yuzdelik: null, gecmis_gun: null, fiyat_ts: null, fiyat_bayat_gun: null,
    ...ek,
  } as UrunOzet
}

function izleme(u: UrunOzet): Izleme {
  return { id: u.id, urun: u } as Izleme
}

describe('bugunDegisenSayisi — fiyat_ts', () => {
  const simdi = new Date('2026-08-28T12:00:00Z')

  it('bugün TARANMIŞ ama fiyatı dün okunmuş ürünü saymaz', () => {
    const liste = [izleme(urun({
      id: 1,
      son_kontrol: '2026-08-28T09:00:00',
      fiyat_ts: '2026-08-27T09:00:00',
    }))]
    expect(bugunDegisenSayisi(liste, { '1': [1000, 900] }, simdi)).toBe(0)
  })

  it('fiyatı bugün okunmuş ve değişmiş ürünü sayar', () => {
    const liste = [izleme(urun({
      id: 1,
      son_kontrol: '2026-08-28T09:00:00',
      fiyat_ts: '2026-08-28T09:00:00',
    }))]
    expect(bugunDegisenSayisi(liste, { '1': [1000, 900] }, simdi)).toBe(1)
  })

  it('Türkiye günü: UTC 22:30 ertesi güne (TR 01:30) düşer', () => {
    const liste = [izleme(urun({ id: 1, fiyat_ts: '2026-08-28T22:30:00' }))]
    const trYarin = new Date('2026-08-28T23:00:00Z')
    expect(bugunDegisenSayisi(liste, { '1': [1000, 900] }, trYarin)).toBe(1)
    expect(bugunDegisenSayisi(liste, { '1': [1000, 900] }, simdi)).toBe(0)
  })
})

// ── Madde 5: biçimleme ─────────────────────────────────────────────────

describe('tl / kisaTl', () => {
  it('tl(NaN) ve tl(undefined) "—" verir', () => {
    expect(tl(NaN)).toBe('—')
    expect(tl(undefined)).toBe('—')
    expect(tl(Infinity)).toBe('—')
  })

  it('kisaTl(NaN) "—" verir', () => {
    expect(kisaTl(NaN)).toBe('—')
  })

  it('1 TL altı tutarlarda kuruş görünür', () => {
    expect(kisaTl(0.4)).toBe('₺0,40')
    expect(kisaTl(-0.4)).toContain('0,40')
  })

  it('1 TL ve üstü tutar tam lira kalır', () => {
    expect(kisaTl(1234.5)).toBe('₺1.235')
    expect(kisaTl(1)).toBe('₺1')
  })
})

describe('tarih — ofsetli ISO', () => {
  it('"+00:00" ofsetli dizeyi doğru ayrıştırır', () => {
    expect(tarih('2026-12-03T10:00:00+00:00')).not.toBe('Invalid Date')
    expect(tarih('2026-12-03T10:00:00+00:00')).toBe(tarih('2026-12-03T10:00:00'))
  })

  it('"+03:00" ofseti gerçek anı korur (TR 00:30 → UTC 21:30, önceki gün)', () => {
    expect(tarih('2026-12-03T00:30:00+03:00')).toBe(tarih('2026-12-02T21:30:00'))
    expect(tarihSaat('2026-12-03T00:30:00+03:00')).toBe(tarihSaat('2026-12-02T21:30:00'))
  })

  it('naive ve Z’li dize eskisi gibi çalışır', () => {
    expect(tarih('2026-12-03T10:00:00Z')).toBe(tarih('2026-12-03T10:00:00'))
  })
})

describe('yonelmeEki — Türkçe ses uyumu', () => {
  it.each([
    [2026, 'ya'], // yirmi altı
    [2025, 'e'], // yirmi beş
    [2030, 'a'], // otuz
    [2020, 'ye'], // yirmi
    [2021, 'e'], // bir
    [2022, 'ye'], // iki
    [2023, 'e'], // üç
    [2024, 'e'], // dört
    [2027, 'ye'], // yedi
    [2028, 'e'], // sekiz
    [2029, 'a'], // dokuz
    [2040, 'a'], // kırk
    [2050, 'ye'], // elli
    [2060, 'a'], // altmış
    [2070, 'e'], // yetmiş
    [2080, 'e'], // seksen
    [2090, 'a'], // doksan
    [2010, 'a'], // on
    [2100, 'e'], // yüz
    [2000, 'e'], // bin
    [1000000, 'a'], // milyon
    [0, 'a'], // sıfır
  ])('%i → %s', (sayi, ek) => {
    expect(yonelmeEki(sayi)).toBe(ek)
  })

  it('yonelmeEkiEkle metnin sonundaki sayıya göre ek koyar', () => {
    expect(yonelmeEkiEkle('12 Ara 2026')).toBe("12 Ara 2026'ya")
    expect(yonelmeEkiEkle('12 Ara 2025')).toBe("12 Ara 2025'e")
    expect(yonelmeEkiEkle('3 Oca 2030')).toBe("3 Oca 2030'a")
  })

  it('yenidenKurmaMetni "2026\'ya kadar" üretir', () => {
    const durum = yenidenKurmaDurumu(
      { sustur_bitis: '2026-12-12T10:00:00', son_bildirim_ts: null, yeniden_kur_gun: 7 },
      new Date('2026-01-01T00:00:00Z'),
    )
    expect(yenidenKurmaMetni(durum)).toMatch(/2026'ya kadar$/)
  })
})

// ── Madde 6: tek "en ucuz" tanımı ──────────────────────────────────────

function seri(id: number, noktalar: [number | null, boolean][]): KaynakSerisi {
  return {
    kaynak_id: id, host: `m${id}.com`,
    noktalar: noktalar.map(([fiyat, stokta], i) => ({ gun: `2026-01-0${i + 1}`, fiyat, stokta })),
  }
}

describe('en ucuz — tek tanım', () => {
  it('grafik: stokta olmayan kaynağın ESKİ fiyatı en ucuz sayılmaz', () => {
    const seriler = [
      seri(1, [[500, true], [null, false]]), // şu an stokta yok, eski fiyat ucuz
      seri(2, [[900, true]]),
      seri(3, [[950, true]]),
    ]
    expect(enUcuzKaynakId(seriler)).toBe(2)
  })

  it('grafik: SON noktadaki fiyat belirleyici (eski ucuz fiyat değil)', () => {
    const seriler = [
      seri(1, [[500, true], [1500, true]]),
      seri(2, [[900, true]]),
    ]
    expect(enUcuzKaynakId(seriler)).toBe(2)
  })

  it('grafik: noktası olmayan kaynak aday değil; boş listede null', () => {
    expect(enUcuzKaynakId([seri(1, []), seri(2, [[900, true]])])).toBe(2)
    expect(enUcuzKaynakId([])).toBeNull()
  })

  it('grafik: tek kaynakta en ucuz yok', () => {
    expect(enUcuzKaynakId([seri(1, [[500, true]])])).toBeNull()
  })

  it('grafik: stokta olan ve fiyatı olan kaynak yoksa null', () => {
    expect(enUcuzKaynakId([seri(1, [[null, false]]), seri(2, [[null, false]])])).toBeNull()
  })

  it('tablo: tek kaynakta rozet yok', () => {
    expect(enUcuzKaynak([{ id: 1, durum: 'OK', son_fiyat: 500 }])).toBeNull()
  })

  it('tablo: iki kaynakta yalnızca stokta olan (OK) seçilir', () => {
    expect(enUcuzKaynak([
      { id: 1, durum: 'STOKTA_YOK', son_fiyat: 500 },
      { id: 2, durum: 'OK', son_fiyat: 900 },
    ])).toBe(2)
  })

  it('grafik ve tablo aynı veride aynı kaynağı seçer', () => {
    const tablo = enUcuzKaynak([
      { id: 1, durum: 'OK', son_fiyat: 700 },
      { id: 2, durum: 'OK', son_fiyat: 600 },
      { id: 3, durum: 'STOKTA_YOK', son_fiyat: 100 },
    ])
    const grafik = enUcuzKaynakId([
      seri(1, [[700, true]]), seri(2, [[600, true]]), seri(3, [[100, true], [null, false]]),
    ])
    expect(tablo).toBe(2)
    expect(grafik).toBe(tablo)
  })
})

// ── Madde 7: kaynak renkleri id sırasına göre ──────────────────────────

describe('kaynakStilleri — kararlı atama', () => {
  it('her kaynağa id sırasıyla ayrı renk verir (çakışma yok)', () => {
    const stiller = kaynakStilleri([7, 3, 5, 9])
    const renkler = [3, 5, 7, 9].map((id) => stiller.get(id)!.renk)
    expect(new Set(renkler).size).toBe(4)
  })

  it('girdi sırası sonucu değiştirmez', () => {
    expect(kaynakStilleri([1, 2, 3]).get(2)).toEqual(kaynakStilleri([3, 1, 2]).get(2))
  })

  it('8 kaynağa kadar hiçbir renk tekrarlanmaz', () => {
    const idler = [11, 4, 90, 2, 33, 18, 5, 61]
    const renkler = new Set([...kaynakStilleri(idler).values()].map((s) => s.renk))
    expect(renkler.size).toBe(8)
  })

  it('2den fazla kaynakta desen var, en çok 2 kaynakta yok', () => {
    expect(kaynakStilleri([1, 2]).get(1)!.desen).toBeUndefined()
    expect(kaynakStilleri([1, 2, 3]).get(1)!.desen).toBeTruthy()
  })

  it('3 kaynakta her kaynağın renk+desen çifti benzersiz', () => {
    const tum = kaynakStilleri([1, 2, 3])
    const cift = new Set([1, 2, 3].map((id) => `${tum.get(id)!.renk}|${tum.get(id)!.desen}`))
    expect(cift.size).toBe(3)
  })
})

// ── Madde 3: yüzde değeri geçmiş kısayken silinmez ─────────────────────

describe('uyarı kurulumu — kayıtlı yüzde korunur', () => {
  const kayitli = {
    hedef_fiyat: 1000, dusus_yuzdesi: 15, yeniden_kur_gun: 7, ek_maliyet: null,
  }

  function gonderilenYuzde(form: ReturnType<typeof formBaslangici>, mumkun: boolean) {
    const { kaydedilecek } = formdanTaslak(form, mumkun)
    return taslaktanPatchGovdesi(kaydedilecek).dusus_yuzdesi
  }

  it('geçmiş 7 günden kısayken Kaydet kayıtlı dusus_yuzdesi değerini null yapmaz', () => {
    expect(gonderilenYuzde(formBaslangici(kayitli), false)).toBe(15)
  })

  it('geçmiş kısayken kural etkin değil: özet/önizleme taslağı yüzdeyi içermez', () => {
    const { taslak } = formdanTaslak(formBaslangici(kayitli), false)
    expect(taslak.yuzde).toBeNull()
  })

  it('geçmiş yeterliyken kullanıcı kutuyu kaldırırsa null gider (açık temizleme)', () => {
    const form = { ...formBaslangici(kayitli), yuzdeAcik: false }
    expect(gonderilenYuzde(form, true)).toBeNull()
  })

  it('geçmiş yeterliyken kayıtlı değer değişmeden gider', () => {
    expect(gonderilenYuzde(formBaslangici(kayitli), true)).toBe(15)
  })

  it('yüzdesi hiç kurulmamış izleme null kalır', () => {
    expect(gonderilenYuzde(formBaslangici({ ...kayitli, dusus_yuzdesi: null }), false)).toBeNull()
  })
})
