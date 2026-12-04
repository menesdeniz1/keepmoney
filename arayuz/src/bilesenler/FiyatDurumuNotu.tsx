/**
 * T2 — fiyat yok ya da kullanılamıyorsa NEDENİ (bekliyor, stokta yok, bot
 * duvarı, fiyat eski…). Bulgu 6 — gösterilecek metin İZLEME düzeyinde
 * sunucudan gelir (`Izleme.fiyat_durumu_gosterim`,
 * `servisler/izleme.py::fiyat_durumu_gosterim`): hedef satırı zaten "fiyat
 * eski" diyorsa sunucu null verir. Burada hiçbir koşul yok; metin aynen
 * gösterilir (CLI ve bot aynı alanı yazar).
 */
export default function FiyatDurumuNotu({
  metin,
  className = '',
}: {
  metin: string | null
  className?: string
}) {
  if (!metin) return null
  return (
    <span
      data-testid="fiyat-durumu"
      className={`whitespace-nowrap text-[11px] font-medium text-amber-700
                  dark:text-amber-400 ${className}`}
    >
      {metin}
    </span>
  )
}
