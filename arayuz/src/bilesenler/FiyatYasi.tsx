import type { UrunOzet } from '../api/tipler'
import { tarihSaat } from '../yardimcilar/bicim'

/**
 * B1 — "N gün önceki fiyat". `son_kontrol` fiyat okunmasa da yenilendiği
 * için kart "dün kontrol edildi" derken aylar önceki fiyatı gösterebiliyordu.
 *
 * KURAL SUNUCUDA (`servisler/urun.py::fiyat_bayat_gun`): burada yeniden
 * hesaplanmaz; alan doluysa metin çıkar, değilse hiçbir şey çizilmez. Kart,
 * tablo ve detay sayfası AYNI bileşeni kullanır.
 */
export default function FiyatYasi({
  urun,
  className = '',
}: {
  urun: Pick<UrunOzet, 'fiyat_bayat_gun' | 'fiyat_ts'>
  className?: string
}) {
  if (urun.fiyat_bayat_gun == null) return null
  return (
    <span
      title={`Fiyat ${tarihSaat(urun.fiyat_ts)} tarihinde okundu`}
      className={`whitespace-nowrap text-[11px] font-medium text-amber-700
                  dark:text-amber-400 ${className}`}
    >
      {urun.fiyat_bayat_gun} gün önceki fiyat
    </span>
  )
}
