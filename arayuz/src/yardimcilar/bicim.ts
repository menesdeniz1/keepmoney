/** Biçimleme yardımcıları — hepsi tr-TR. */

const TL = new Intl.NumberFormat('tr-TR', {
  style: 'currency',
  currency: 'TRY',
  maximumFractionDigits: 2,
})

const TL_KISA = new Intl.NumberFormat('tr-TR', {
  style: 'currency',
  currency: 'TRY',
  maximumFractionDigits: 0,
})

export function tl(deger: number | null | undefined): string {
  if (deger === null || deger === undefined) return '—'
  return TL.format(deger)
}

export function kisaTl(deger: number | null | undefined): string {
  if (deger === null || deger === undefined) return '—'
  return TL_KISA.format(deger)
}

/** Sunucu naive UTC gönderir; kullanıcıya Türkiye saatiyle gösterilir. */
export function tarih(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`)
  return d.toLocaleDateString('tr-TR', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'Europe/Istanbul',
  })
}

export function goreliZaman(iso: string | null | undefined): string {
  if (!iso) return 'hiç'
  const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`)
  const dakika = (Date.now() - d.getTime()) / 60000
  if (dakika < 1) return 'az önce'
  if (dakika < 60) return `${Math.round(dakika)} dk önce`
  if (dakika < 60 * 48) return `${Math.round(dakika / 60)} saat önce`
  return `${Math.round(dakika / 1440)} gün önce`
}

export function yuzde(deger: number): string {
  const ok = deger < 0 ? '↓' : '↑'
  return `${ok}%${Math.abs(deger).toFixed(1).replace('.', ',')}`
}

/** Hedefe kalan mesafe — kullanıcı "ne kadar kaldı" diye soruyor. */
export function hedefeKalan(
  guncel: number | null,
  hedef: number | null,
): { hedefte: boolean; fark: number } | null {
  if (guncel === null || hedef === null) return null
  return { hedefte: guncel <= hedef, fark: guncel - hedef }
}

/**
 * Bir zamanın Türkiye takvim GÜNÜ, "YYYY-MM-DD" anahtarı olarak.
 *
 * Sunucu naive UTC gönderir. `Intl.DateTimeFormat` ile 'Europe/Istanbul'
 * dilimine çevirip biçimlemek, tarayıcının kendi yerel saatine güvenmekten
 * (kullanıcı başka bir dilimde olabilir) daha güvenilir — bkz. C4
 * (`ustKutucuklar.ts::bugunDegisenSayisi`) ve G1 (`uyariGruplama.ts`),
 * ikisi de AYNI gün tanımına ihtiyaç duyuyor.
 */
export function turkiyeGunAnahtari(tarih: Date): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Istanbul' }).format(tarih)
}

/**
 * Kullanıcının yazdığı fiyatı tr-TR kuralıyla sayıya çevirir: NOKTA binlik
 * ayracı, VİRGÜL ondalık. Fiyat mağazada "45.000,50 TL" diye yazılıyor ve
 * kullanıcı aynen öyle yazar; `Number("45.000")` ise 45 verir — hedef bin
 * kat düşük kaydedilir ve uyarı hiç gelmez (madde 5'in hatası).
 *
 * Kurallar (Telegram botunun `keepmoney/bot/kartlar.py::sayi_coz`u ile
 * AYNI — kullanıcı iki yerde aynı yazıdan farklı sayı görmemeli):
 *  - "₺", "TL" ve boşluklar atılır.
 *  - Virgül VARSA: noktalar binlik ayracıdır, virgül ondalık
 *    ("45.000,50" → 45000.5, "45,5" → 45.5).
 *  - Virgül YOKSA ve nokta(lar)dan sonra TAM 3 hane geliyorsa binlik
 *    ayracıdır ("45.000" → 45000, "1.234.567" → 1234567). Bot yalnızca
 *    TEK noktayı tanıyor, çok noktalıyı reddediyor; burada çok noktalı
 *    binlik de kabul edilir (bot "1.234.567"de None döndürür — arayüz daha
 *    hoşgörülü, sonucu belirsiz değil).
 *  - BELİRSİZ DURUM "45.5" / "45.50": noktadan sonra 3 hane YOK → ondalık
 *    sayılır (45.5) — botla aynı karar. Gerekçe: binlik ayracından sonra
 *    her zaman tam 3 hane gelir, yani "45.5" binlik OLAMAZ; ondalık okumak
 *    tek tutarlı yorum.
 *  - Boş, sayı olmayan, sıfır ya da negatif → null (hedef fiyat > 0 olmalı;
 *    sunucu da `gt=0` ile reddeder).
 */
export function trFiyatCoz(metin: string): number | null {
  const ham = metin.trim().replace(/\s+/g, '').replace(/₺/g, '').replace(/tl$/i, '')
  if (!ham) return null
  let normal: string
  if (ham.includes(',')) {
    // Virgüllü yazım: tam sayı kısmı ya düz rakam ya da 3'lü gruplar.
    if (!/^(\d+|\d{1,3}(\.\d{3})+),\d+$/.test(ham)) return null
    normal = ham.replace(/\./g, '').replace(',', '.')
  } else if (/^\d{1,3}(\.\d{3})+$/.test(ham)) {
    normal = ham.replace(/\./g, '')
  } else if (/^\d+(\.\d+)?$/.test(ham)) {
    normal = ham
  } else {
    return null
  }
  const deger = Number(normal)
  return Number.isFinite(deger) && deger > 0 ? deger : null
}

/**
 * Hedef, güncel fiyatın yarısının altında mı? Büyük olasılıkla yazım hatası
 * (bir sıfır eksik, ya da "4.500" yerine "450") — kaydetmeden önce sorulur.
 * Güncel fiyat bilinmiyorsa soracak bir dayanak yok → false.
 */
export function hedefCokDusukMu(hedef: number | null, guncel: number | null): boolean {
  if (hedef == null || guncel == null || guncel <= 0) return false
  return hedef < guncel * 0.5
}
