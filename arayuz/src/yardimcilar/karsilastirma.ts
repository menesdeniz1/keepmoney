/**
 * B3 — karşılaştırma tablosunun metin biçimleri. Hesap YOK: fark ve
 * uzaklık sunucudan gelir (`servisler/setler.py::karsilastir`); burada
 * yalnızca CLI'daki (`cli.py::_karsilastirma_satiri`) metinlerle aynı
 * cümleye çevrilir.
 */
import type { KarsilastirmaSatiri } from '../api/tipler'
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

/** CLI'daki eski-fiyat cümlesi (`cli.py::_karsilastirma_satiri`). */
export const ESKI_FIYAT_HEDEF_METNI = 'fiyat eski (hedefte sayılmadı)'

/** "hedefte", "fiyat eski (hedefte sayılmadı)" ya da "X TL (%Y) var"; hiçbiri
 *  değilse (fiyat ya da hedef yok) null.
 *
 *  F3 — "hedefte" kararı SUNUCUNUN (`hedefte` / `eski_fiyatla_hedef_alti`):
 *  fiyatı eski (`FIYAT_ESKI_GUN`) kilitsiz üye hedefin altında olsa da hedefte
 *  değildir. Uzaklık yalnızca hedefin üstündeki mesafe için okunur — CLI ile
 *  aynı sıra ve aynı cümleler. */
export function hedefeUzaklikMetni(
  r: Pick<KarsilastirmaSatiri,
    'hedefte' | 'eski_fiyatla_hedef_alti' | 'hedefe_uzaklik_tl' | 'hedefe_uzaklik_yuzde'>,
): string | null {
  if (r.hedefte) return 'hedefte'
  if (r.eski_fiyatla_hedef_alti) return ESKI_FIYAT_HEDEF_METNI
  const uzaklikTl = r.hedefe_uzaklik_tl
  if (uzaklikTl === null || uzaklikTl <= 0) return null
  const yuzde = r.hedefe_uzaklik_yuzde
  return `${tl(uzaklikTl)}${yuzde !== null ? ` (%${ondalik(yuzde)})` : ''} var`
}
