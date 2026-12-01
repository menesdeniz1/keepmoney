import { hataMesaji } from '../yardimcilar/hataDurumu'

/**
 * Ortak sorgu hatası kutusu: kısa açıklama + "Tekrar dene".
 *
 * Eskiden sayfalar sorgu hatasını hiç göstermiyordu — liste sessizce boş
 * kalıyor ya da "Henüz … yok" gibi YANLIŞ bir boş durum cümlesi çıkıyordu.
 * Kullanıcı verisinin silindiğini sanabiliyordu.
 */
export default function SorguHatasi({
  hata,
  onTekrar,
  bekliyor = false,
  baslik = 'Veriler yüklenemedi.',
  kucuk = false,
}: {
  hata: unknown
  onTekrar: () => void
  bekliyor?: boolean
  baslik?: string
  /** Kart içi kullanım (ör. set geçmişi) için daha sıkı görünüm. */
  kucuk?: boolean
}) {
  return (
    <div
      role="alert"
      className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md bg-red-50
                  text-red-700 dark:bg-red-950/50 dark:text-red-300 ${
                    kucuk ? 'mt-3 px-2.5 py-1.5 text-xs' : 'px-3 py-2 text-sm'
                  }`}
    >
      <span>
        {baslik} {hataMesaji(hata)}
      </span>
      <button
        type="button"
        onClick={onTekrar}
        disabled={bekliyor}
        className="font-medium underline disabled:opacity-50"
      >
        {bekliyor ? 'Deneniyor…' : 'Tekrar dene'}
      </button>
    </div>
  )
}
