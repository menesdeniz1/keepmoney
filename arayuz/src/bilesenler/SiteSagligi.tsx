/**
 * Ayarlar → "Site sağlığı": hangi mağazadan fiyat okunabiliyor?
 *
 * Tablo DEĞİL liste: 375 px'te dört sütunlu bir tablo yatay kaydırma
 * isterdi. Her satır dar ekranda iki satıra kırılır (alan adı + oran
 * üstte, durum + zaman altta), genişte tek satır olur.
 */
import {
  basariSeviyesi,
  oranBicim,
  sonDurumEtiketi,
  useDomainSagligi,
  type BasariSeviyesi,
} from '../api/sistem'
import { goreliZaman } from '../yardimcilar/bicim'

const ROZET: Record<BasariSeviyesi, string> = {
  iyi: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300',
  orta: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300',
  kotu: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300',
  bilinmiyor: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
}

export default function SiteSagligi() {
  const { data, isPending, isError, error, refetch } = useDomainSagligi()

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4
                        dark:border-slate-800 dark:bg-slate-900">
      <h2 className="font-medium">Site sağlığı</h2>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Hangi mağazadan fiyat okuyabiliyoruz? Bir ürünün fiyatı
        güncellenmiyorsa sebep çoğu zaman buradadır.
      </p>

      {isPending ? (
        <p className="mt-3 text-sm text-slate-500">Yükleniyor…</p>
      ) : isError ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm" role="alert">
          <span className="text-red-600">
            Site durumu alınamadı{error instanceof Error && error.message ? `: ${error.message}` : ''}
          </span>
          <button
            onClick={() => void refetch()}
            className="rounded-md border border-slate-300 px-2 py-1 text-xs
                       dark:border-slate-700"
          >
            Tekrar dene
          </button>
        </div>
      ) : data.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500 dark:text-slate-400">
          Henüz hiçbir siteden okuma yapılmadı. İlk tarama turundan sonra
          burada görünecek.
        </p>
      ) : (
        <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
          {data.map((d) => {
            const seviye = basariSeviyesi(d)
            return (
              <li key={d.domain}
                  className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
                <span className="min-w-0 flex-1 truncate font-medium" title={d.domain}>
                  {d.domain}
                </span>
                <span
                  className={`rounded px-1.5 py-0.5 text-xs font-medium tabular-nums ${ROZET[seviye]}`}
                  data-seviye={seviye}
                  title={`${d.basarili} başarılı, ${d.basarisiz} başarısız`}
                >
                  {seviye === 'bilinmiyor' ? 'veri yok' : oranBicim(d.basari_orani)}
                </span>
                <span className="flex w-full gap-3 text-xs text-slate-500
                                 dark:text-slate-400 sm:w-auto">
                  <span>{sonDurumEtiketi(d.son_durum)}</span>
                  <span>{d.son_kontrol ? goreliZaman(d.son_kontrol) : 'hiç denenmedi'}</span>
                </span>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
