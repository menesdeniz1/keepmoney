/**
 * Türkçe ek yardımcıları — saf mantık.
 *
 * Sayıya gelen ek, sayının YAZIYLA OKUNUŞUNUN son sesli harfine göre seçilir,
 * rakamın kendisine göre değil: 2026 "yirmi altı" okunur → "2026'ya"; 2025
 * "yirmi beş" → "2025'e"; 2030 "otuz" → "2030'a". Sabit "'e" yazmak her sayıda
 * doğru olmaz.
 */

// Son sözcüğün son sesli harfi arkadaysa (a, ı, o, u) → "a"; önteyse
// (e, i, ö, ü) → "e". Sözcük sesliyle bitiyorsa araya "y" girer.
type Ek = 'a' | 'e' | 'ya' | 'ye'

/** Birler basamağı: bir, iki, üç, dört, beş, altı, yedi, sekiz, dokuz. */
const BIRLER: Record<string, Ek> = {
  '1': 'e', '2': 'ye', '3': 'e', '4': 'e', '5': 'e',
  '6': 'ya', '7': 'ye', '8': 'e', '9': 'a',
}

/** Onlar basamağı: on, yirmi, otuz, kırk, elli, altmış, yetmiş, seksen, doksan. */
const ONLAR: Record<string, Ek> = {
  '1': 'a', '2': 'ye', '3': 'a', '4': 'a', '5': 'ye',
  '6': 'a', '7': 'e', '8': 'e', '9': 'a',
}

/**
 * Sayının okunuşunun SON sözcüğüne göre yönelme (-e hâli) eki: "a", "e",
 * "ya" ya da "ye". Okunuşun son sözcüğü, sıfır olmayan en sağdaki basamaktır
 * (2026 → altı, 2030 → otuz, 2100 → yüz, 2000 → bin, 1.000.000 → milyon).
 * Ondalık/negatif sayıda tam kısmın mutlak değeri okunur.
 */
export function yonelmeEki(sayi: number): Ek {
  const rakamlar = String(Math.trunc(Math.abs(sayi)))
  if (!/^\d+$/.test(rakamlar)) return 'e'
  const sonSifirOlmayan = rakamlar.search(/[1-9]0*$/)
  if (sonSifirOlmayan === -1) return 'a' // sıfır
  const basamak = rakamlar.length - 1 - sonSifirOlmayan // 0 = birler
  const rakam = rakamlar[sonSifirOlmayan]!
  if (basamak === 0) return BIRLER[rakam]!
  if (basamak === 1) return ONLAR[rakam]!
  if (basamak === 2) return 'e' // yüz
  // Binler grubu hep "bin" ile biter; sonrası milyon, milyar, trilyon (ünlü: o/a).
  if (basamak <= 5) return 'e'
  return 'a'
}

/**
 * Sonu sayıyla biten bir metne (ör. biçimlenmiş tarih "12 Ara 2026") yönelme
 * eki ekler: `"12 Ara 2026"` → `"12 Ara 2026'ya"`. Sonu rakamla bitmiyorsa
 * metin olduğu gibi döner (ek tahmin edilmez).
 */
export function yonelmeEkiEkle(metin: string): string {
  const eslesme = /(\d+)$/.exec(metin)
  if (!eslesme) return metin
  return `${metin}'${yonelmeEki(Number(eslesme[1]))}`
}
