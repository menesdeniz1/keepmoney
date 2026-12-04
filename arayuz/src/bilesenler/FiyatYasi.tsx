import type { UrunOzet } from '../api/tipler'
import { tarihSaat } from '../yardimcilar/bicim'

/**
 * B1/T2 — "N gün önceki fiyat". `son_kontrol` fiyat okunmasa da yenilendiği
 * için kart "dün kontrol edildi" derken aylar önceki fiyatı gösterebiliyordu.
 *
 * KURAL VE METİN SUNUCUDA (`servisler/urun.py::fiyat_yasi_metni`; yaş
 * fiyatın okunduğu andan geçen tam 24 saatlik dilimlerle): burada yeniden
 * hesaplanmaz ya da kurulmaz; alan doluysa aynen gösterilir (CLI ve bot aynı cümleyi yazar). Kart,
 * tablo, detay sayfası ve karşılaştırma AYNI bileşeni kullanır.
 */
export default function FiyatYasi({
  urun,
  className = '',
}: {
  urun: Pick<UrunOzet, 'fiyat_yasi_metni' | 'fiyat_ts'>
  className?: string
}) {
  if (!urun.fiyat_yasi_metni) return null
  return (
    <span
      title={`Fiyat ${tarihSaat(urun.fiyat_ts)} tarihinde okundu`}
      className={`whitespace-nowrap text-[11px] font-medium text-amber-700
                  dark:text-amber-400 ${className}`}
    >
      {urun.fiyat_yasi_metni}
    </span>
  )
}
