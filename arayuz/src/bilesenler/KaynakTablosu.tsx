import { ExternalLink, Search } from 'lucide-react'

import { useKaynakOnerileri } from '../api/kancalar'
import type { Kaynak } from '../api/tipler'
import { goreliZaman, tl } from '../yardimcilar/bicim'
import {
  enUcuzKaynak,
  kaynakOkumaDurumu,
  okumaAciklamasi,
  okumaKisaEtiket,
  okumaTonu,
  TON_ROZET,
} from '../yardimcilar/kaynakDurumu'

/** Rozetin yanında/altında gösterilecek açıklama — rozetle AYNI şeyi
 *  söylüyorsa (STOKTA_YOK: "stokta yok" / "Stokta yok") tekrar yazılmaz. */
function kaynakAciklamasi(k: Kaynak): string | null {
  const d = kaynakOkumaDurumu(k)
  if (d === 'OK') return null
  const cumle = okumaAciklamasi(d, k.hata_serisi ?? 0)
  if (!cumle || cumle.toLocaleLowerCase('tr') === okumaKisaEtiket(d).toLocaleLowerCase('tr')) {
    return null
  }
  return cumle
}

/**
 * BACKLOG F3 — "Detayda kaynaklar sadece host adı olarak listeleniyor. Üç
 * mağazada izlenen ürünün kararı burada verilir." Kolonlar: mağaza · güncel
 * fiyat · son okuma · durum · en ucuz işareti · git.
 *
 * `izlemeId` yalnızca ENGELLİ satırdaki "akakçe kaynağı ara" düğmesi için
 * gerekiyor: `useKaynakOnerileri` aynı `['kaynak-onerileri', izlemeId]`
 * sorgu anahtarını `KaynakOnerileri.tsx`in kendi örneğiyle PAYLAŞIR (React
 * Query anahtar bazlı önbellekliyor) — burada `refetch()` çağırmak, aşağıdaki
 * "Başka mağazalarda ara" sonucunu da tetikler, ikinci bir arama akışı
 * kurmaya gerek kalmaz.
 *
 * DAR EKRAN (< sm): 5 sütunlu tablo 520px'e zorlanıp yatay kaydırılıyordu;
 * telefonda durum açıklaması (asıl bilgi) sağda, görünmeyen yerde
 * kalıyordu. `sm` altında her kaynak bir kart: mağaza · fiyat · rozet +
 * açıklama · git.
 */
export default function KaynakTablosu({
  kaynaklar, izlemeId,
}: {
  kaynaklar: Kaynak[]
  izlemeId: number
}) {
  const oneriler = useKaynakOnerileri(izlemeId)
  const enUcuzId = enUcuzKaynak(kaynaklar)

  function ortaklikRozeti(k: Kaynak) {
    if (!k.ortaklik) return null
    return (
      <span
        title="Bu bağlantıdan alışveriş yaparsan küçük bir komisyon alırız. Fiyatın değişmez ve hangi mağazanın en ucuz seçildiğini etkilemez."
        className="ml-1 rounded bg-slate-100 px-1.5 text-[10px]
                   font-medium text-slate-600 dark:bg-slate-800
                   dark:text-slate-400"
      >
        ortaklık
      </span>
    )
  }

  function enUcuzRozeti(k: Kaynak) {
    if (k.id !== enUcuzId) return null
    return (
      <span className="ml-1.5 rounded bg-green-100 px-1.5 py-0.5 text-[10px]
                       font-medium text-green-800 dark:bg-green-950
                       dark:text-green-300">
        en ucuz
      </span>
    )
  }

  function durumHucresi(k: Kaynak) {
    const d = kaynakOkumaDurumu(k)
    const aciklama = kaynakAciklamasi(k)
    return (
      <>
        <span
          className={`inline-flex items-center rounded px-1.5 py-0.5
                     text-xs font-medium ${TON_ROZET[okumaTonu(d)]}`}
        >
          {okumaKisaEtiket(d)}
        </span>
        {d === 'ENGELLI' && (
          <button
            onClick={() => void oneriler.refetch()}
            disabled={oneriler.isFetching}
            className="ml-1.5 inline-flex items-center gap-1 text-xs
                       text-slate-500 hover:underline disabled:opacity-50
                       dark:text-slate-400"
          >
            <Search size={11} />
            {oneriler.isFetching ? 'aranıyor…' : 'akakçe kaynağı ara'}
          </button>
        )}
        {aciklama && (
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{aciklama}</p>
        )}
      </>
    )
  }

  function gitBaglantisi(k: Kaynak) {
    return (
      <a
        href={k.cikis_url || k.url}
        target="_blank"
        rel="noopener noreferrer nofollow sponsored"
        aria-label={`${k.satici ?? k.host} sayfasına git`}
        className="inline-flex items-center text-slate-400 hover:text-slate-700
                   dark:hover:text-slate-200"
      >
        <ExternalLink size={14} />
      </a>
    )
  }

  return (
    <>
      <ul className="space-y-2 sm:hidden" data-testid="kaynak-kartlari">
        {kaynaklar.map((k) => (
          <li
            key={k.id}
            className="rounded-md border border-slate-200 p-3 dark:border-slate-800"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 text-sm">
                <span className="break-words">{k.satici ?? k.host}</span>
                {ortaklikRozeti(k)}
              </div>
              {gitBaglantisi(k)}
            </div>
            <div className="mt-1 font-mono text-sm">
              {tl(k.son_fiyat)}
              {enUcuzRozeti(k)}
              <span className="ml-2 font-sans text-xs text-slate-500 dark:text-slate-400">
                {goreliZaman(k.son_kontrol)}
              </span>
            </div>
            <div className="mt-1.5">{durumHucresi(k)}</div>
          </li>
        ))}
      </ul>

      <div className="hidden overflow-x-auto sm:block">
        <table className="w-full min-w-[520px] text-left text-sm">
          <thead>
            <tr className="text-xs text-slate-500 dark:text-slate-400">
              <th className="pb-2 pr-2 font-medium">Mağaza</th>
              <th className="pb-2 pr-2 font-medium">Fiyat</th>
              <th className="pb-2 pr-2 font-medium">Son okuma</th>
              <th className="pb-2 pr-2 font-medium">Durum</th>
              <th className="pb-2 pr-2 font-medium" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {kaynaklar.map((k) => (
              <tr key={k.id}>
                <td className="max-w-[160px] truncate py-2 pr-2">
                  {k.satici ?? k.host}
                  {ortaklikRozeti(k)}
                </td>
                <td className="py-2 pr-2 font-mono">
                  {tl(k.son_fiyat)}
                  {enUcuzRozeti(k)}
                </td>
                <td className="py-2 pr-2 text-xs text-slate-500 dark:text-slate-400">
                  {goreliZaman(k.son_kontrol)}
                </td>
                <td className="max-w-[260px] py-2 pr-2">{durumHucresi(k)}</td>
                <td className="py-2 text-right">{gitBaglantisi(k)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
