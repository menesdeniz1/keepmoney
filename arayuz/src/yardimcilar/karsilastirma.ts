/**
 * B3 — karşılaştırma tablosunun metin biçimleri. Hesap YOK: fark ve
 * uzaklık sunucudan gelir (`servisler/setler.py::karsilastir`); burada
 * yalnızca CLI'daki (`cli.py::_karsilastirma_satiri`) metinlerle aynı
 * cümleye çevrilir.
 */
import { tl } from './bicim'

/** Python'un `round()`u (yarımda çifte yuvarlar) — CLI ile aynı tam sayı
 *  çıksın diye: sunucunun bir ondalığa yuvarladığı farkta 2,5 gibi yarımlar
 *  olağan, `Math.round` orada CLI'dan bir fazla yazardı. */
export function pythonYuvarla(x: number): number {
  const alt = Math.floor(x)
  if (x - alt === 0.5) return alt % 2 === 0 ? alt : alt + 1
  return Math.round(x)
}

/** Bir ondalık, Türkçe virgülle ("12,5"). */
export function ondalik(v: number): string {
  return v.toFixed(1).replace('.', ',')
}

/** "2. satıcı %N pahalı" — yuvarlanmış fark en az 1 ise; "%0 pahalı" bilgi
 *  taşımaz (CLI ile aynı eşik). */
export function ikinciSaticiNotu(fark: number | null): string | null {
  if (fark === null) return null
  const n = pythonYuvarla(fark)
  return n >= 1 ? `2. satıcı %${n} pahalı` : null
}

/** "hedefte" ya da "X TL (%Y) var"; fiyat ya da hedef yoksa (uzaklık
 *  null) null. */
export function hedefeUzaklikMetni(
  uzaklikTl: number | null,
  uzaklikYuzde: number | null,
): string | null {
  if (uzaklikTl === null) return null
  if (uzaklikTl <= 0) return 'hedefte'
  return `${tl(uzaklikTl)}${uzaklikYuzde !== null ? ` (%${ondalik(uzaklikYuzde)})` : ''} var`
}
