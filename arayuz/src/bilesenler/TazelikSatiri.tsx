import { useSistemOzeti } from '../api/kancalar'
import { tazelikSatiri } from '../yardimcilar/tazelik'

/**
 * B1 — panelin en üstünde "sistem çalışıyor mu" satırı. Uç okunamazsa
 * (ya da henüz yükleniyorsa) HİÇ çizilmez: yardımcı bilgi, panelin geri
 * kalanını bekletmemeli ya da bozmamalı.
 */
export default function TazelikSatiri() {
  const { data, isError } = useSistemOzeti()
  if (isError || !data) return null
  const { metin, uyari } = tazelikSatiri(data)
  return (
    <p
      data-testid="tazelik-satiri"
      className={`text-xs ${
        uyari
          ? 'font-medium text-amber-700 dark:text-amber-400'
          : 'text-slate-400 dark:text-slate-500'
      }`}
    >
      {metin}
    </p>
  )
}
