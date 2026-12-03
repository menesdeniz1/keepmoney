/**
 * B3 — `KarsilastirmaTablosu`nun veri-çekme kabuğu (`SetGecmisBolumu` ile
 * aynı düzen). Yalnızca "Karşılaştır" açılınca monte edilir (bkz.
 * `Setler.tsx`): kapalı set kartları istek atmaz.
 */
import { useSetKarsilastirma } from '../api/kancalar'
import { bulunamadiMi } from '../yardimcilar/hataDurumu'
import KarsilastirmaTablosu from './KarsilastirmaTablosu'
import SorguHatasi from './SorguHatasi'

export default function SetKarsilastirmaBolumu({ setId }: { setId: number }) {
  const { data, isLoading, isError, error, refetch, isFetching } = useSetKarsilastirma(setId)

  if (isLoading) {
    return <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">Yükleniyor…</p>
  }
  if (isError && bulunamadiMi(error)) {
    return (
      <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
        Bu set artık yok — sayfayı yenile.
      </p>
    )
  }
  if (isError && !data) {
    return (
      <SorguHatasi
        kucuk
        hata={error}
        onTekrar={() => void refetch()}
        bekliyor={isFetching}
        baslik="Karşılaştırma yüklenemedi."
      />
    )
  }
  return <KarsilastirmaTablosu satirlar={data?.uyeler ?? []} />
}
