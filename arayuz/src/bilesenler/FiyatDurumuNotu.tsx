import type { UrunOzet } from '../api/tipler'

/**
 * T2 — fiyat yok ya da kullanılamıyorsa NEDENİ (bekliyor, stokta yok, bot
 * duvarı, fiyat eski…). Metin sunucuda (`servisler/urun.py::FIYAT_DURUMU_METNI`);
 * CLI ve bot aynı sözü yazar, burada yalnızca gösterilir.
 *
 * `eskiSoylendi`: hedef rozeti zaten "fiyat eski" diyorsa (izlemenin
 * `eski_fiyatla_hedef_alti`) aynı söz tekrarlanmaz — CLI ve bot da öyle.
 */
export default function FiyatDurumuNotu({
  urun,
  eskiSoylendi = false,
  className = '',
}: {
  urun: Pick<UrunOzet, 'fiyat_durumu' | 'fiyat_durumu_metni'>
  eskiSoylendi?: boolean
  className?: string
}) {
  if (!urun.fiyat_durumu_metni) return null
  if (eskiSoylendi && urun.fiyat_durumu === 'eski') return null
  return (
    <span
      data-testid="fiyat-durumu"
      className={`whitespace-nowrap text-[11px] font-medium text-amber-700
                  dark:text-amber-400 ${className}`}
    >
      {urun.fiyat_durumu_metni}
    </span>
  )
}
