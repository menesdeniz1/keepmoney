import { useSistemOzeti } from '../api/kancalar'
import type { HesapOzeti } from '../api/tipler'
import { tl } from '../yardimcilar/bicim'

// Döküm sırası sunucudaki öncelik sırası (`ozet.TOPLAM_DISI_NEDENLER`).
const NEDENLER: [keyof HesapOzeti, string][] = [
  ['disarida_duraklatilmis', 'duraklatılmış'],
  ['disarida_alinmis', 'alınmış'],
  ['disarida_fiyatsiz', 'fiyatsız'],
  ['disarida_fiyati_eski', 'fiyatı eski'],
]

/**
 * T1 — "kaç izleme, kaçı hedefte, toplam ne?" kutusu. Sayıların HEPSİ
 * sunucudan (`/api/sistem/ozet` → `hesap`, `servisler/ozet.py::hesap_ozeti`);
 * burada sayım ya da toplama yapılmaz — CLI `durum` ve bot `/durum` aynı
 * sayıları gösterir. Duraklatılmış, alınmış, fiyatsız ve fiyatı eski
 * izlemeler toplamın dışında; kaçının dışarıda kaldığı ayrıca yazılır.
 *
 * Uç okunamazsa ya da hiç izleme yoksa kutu çizilmez (TazelikSatiri gibi:
 * yardımcı bilgi paneli bekletmez).
 */
export default function HesapOzetiKutusu() {
  const { data, isError } = useSistemOzeti()
  const hesap = data?.hesap
  if (isError || !hesap || hesap.izlenen === 0) return null

  const disarida = NEDENLER
    .filter(([alan]) => hesap[alan] > 0)
    .map(([alan, metin]) => `${hesap[alan]} ${metin}`)

  return (
    <div
      data-testid="hesap-ozeti"
      className="rounded-lg border border-slate-200 bg-white p-3 text-sm
                 dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        <span>İzlenen: <strong>{hesap.izlenen}</strong></span>
        <span>Hedefte: <strong>{hesap.hedefte}</strong></span>
        <span>
          Liste toplamı: <strong className="font-mono">{tl(hesap.liste_toplami)}</strong>{' '}
          <span className="text-slate-500 dark:text-slate-400">
            ({hesap.toplama_giren} ürün)
          </span>
        </span>
      </div>
      {disarida.length > 0 && (
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          Toplam dışı: {hesap.disarida_kalan} ({disarida.join(', ')})
        </p>
      )}
    </div>
  )
}
