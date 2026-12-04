import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { useHepsiOkundu, useOkunmamisSayisi, useUyarilar } from '../api/kancalar'
import SorguHatasi from '../bilesenler/SorguHatasi'
import UyariKarti from '../bilesenler/UyariKarti'
import { GRUP_BASLIGI, uyarilariGrupla } from '../yardimcilar/uyariGruplama'
import { uyariSayfalariniBirlestir, watchIdCoz } from '../yardimcilar/uyariSayfalari'
import {
  SUZGEC_SECENEKLERI,
  suzgecDaraltiyorMu,
  suzgeciCoz,
  type UyariSuzgeci,
} from '../yardimcilar/uyariSuzgecleri'

export default function Uyarilar() {
  const [suzgec, setSuzgec] = useState<UyariSuzgeci>('tumu')
  const [searchParams, setSearchParams] = useSearchParams()
  // BACKLOG G2 — "Ürüne göre daraltma": İzleme Detayı'ndan `?watch_id=`
  // ile gelinir. URL'de yaşıyor (bileşen state'inde değil) — sayfa
  // yenilense ya da bağlantı paylaşılsa bile daraltma korunur.
  // Geçersiz değer (`?watch_id=abc`) yok sayılır — bkz. `watchIdCoz`.
  const watchId = watchIdCoz(searchParams.get('watch_id'))

  const { tur, sadeceOkunmamis } = suzgeciCoz(suzgec)
  const {
    data,
    isLoading,
    isError,
    error,
    refetch,
    isFetching,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    isFetchNextPageError,
  } = useUyarilar({ sadeceOkunmamis, tur, watchId })
  const hepsi = useHepsiOkundu()
  const { data: sayi } = useOkunmamisSayisi()
  const uyarilar = data ? uyariSayfalariniBirlestir(data.pages) : undefined
  const bolumler = uyarilariGrupla(uyarilar ?? [])
  const suzgecAktif = suzgec !== 'tumu' || watchId != null
  // "Hepsini okundu işaretle" sunucuda süzgeçten BAĞIMSIZ çalışıyor
  // (uç parametre almıyor). Tür/ürün süzgeci açıkken düğme, ekranda
  // görünmeyen bildirimleri de okundu yapardı — o durumda gizlenir.
  const hepsiDugmesiGorunur = !suzgecDaraltiyorMu(tur, watchId)
  // Pasiflik OKUNMAMIŞ SAYISINA bağlı: yalnızca yüklenen sayfalara bakmak,
  // ilk sayfadakiler okunmuşken daha eskilerdeki okunmamışları görmezden
  // geliyordu. Sayı henüz gelmediyse (ya da sorgusu düştüyse) yüklenen
  // sayfalardaki okunmamışlar da düğmeyi açar.
  const okunmamisVar =
    (sayi?.okunmamis ?? 0) > 0 || (uyarilar?.some((u) => !u.okundu) ?? false)

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Bildirimler</h1>
        {hepsiDugmesiGorunur && (
          <button
            onClick={() => hepsi.mutate()}
            disabled={hepsi.isPending || !okunmamisVar}
            className="text-sm text-slate-500 hover:underline
                       disabled:cursor-not-allowed disabled:opacity-40"
          >
            Hepsini okundu işaretle
          </button>
        )}
      </div>


      <div role="group" aria-label="Bildirimleri süz" className="flex flex-wrap gap-1.5">
        {SUZGEC_SECENEKLERI.map((s) => (
          <button
            key={s.deger}
            type="button"
            aria-pressed={suzgec === s.deger}
            onClick={() => setSuzgec(s.deger)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              suzgec === s.deger
                ? 'bg-slate-900 text-white dark:bg-white dark:text-slate-900'
                : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:hover:bg-slate-700'
            }`}
          >
            {s.etiket}
          </button>
        ))}
        {watchId != null && (
          <button
            type="button"
            onClick={() => setSearchParams({})}
            className="inline-flex items-center gap-1 rounded-full bg-indigo-100 px-3 py-1
                       text-xs font-medium text-indigo-700 hover:bg-indigo-200
                       dark:bg-indigo-950 dark:text-indigo-300 dark:hover:bg-indigo-900"
          >
            yalnızca bu ürünün bildirimleri ✕
          </button>
        )}
      </div>

      {isLoading && <p className="text-sm text-slate-500">Yükleniyor…</p>}

      {/* Sonraki sayfa düşerse eldeki liste kalır, "Tekrar dene" yalnızca
          o sayfayı ister; ilk yükleme düştüyse tüm sorgu yeniden çekilir. */}
      {isError && (
        <SorguHatasi
          hata={error}
          onTekrar={() => void (isFetchNextPageError ? fetchNextPage() : refetch())}
          bekliyor={isFetching}
          baslik={isFetchNextPageError ? 'Daha eski bildirimler yüklenemedi.' : 'Bildirimler yüklenemedi.'}
        />
      )}

      <div className="space-y-2">
        {/* BACKLOG G1 — SIRALAMA KORUNUR: `bolumler` yalnızca zaten sıralı
            listeyi bölümlüyor, hiçbir öğeyi taşımıyor (bkz.
            `uyariGruplama.ts`) — sayfalama bu yüzden kırılmaz. */}
        {bolumler.map((bolum) => (
          <div key={bolum.grup}>
            <h2
              className="sticky top-14 z-5 -mx-1 bg-slate-50/95 px-1 py-1.5
                        text-xs font-semibold uppercase tracking-wide text-slate-500
                        backdrop-blur-sm dark:bg-slate-950/95 dark:text-slate-400"
            >
              {GRUP_BASLIGI[bolum.grup]}
            </h2>
            <div className="space-y-2">
              {bolum.ogeler.map((u) => (
                <UyariKarti key={u.id} u={u} />
              ))}
            </div>
          </div>
        ))}
        {hasNextPage && (
          <button
            onClick={() => void fetchNextPage()}
            disabled={isFetchingNextPage}
            className="w-full rounded-lg border border-slate-300 py-2 text-sm
                       text-slate-600 hover:bg-slate-50 disabled:opacity-50
                       dark:border-slate-700 dark:text-slate-400
                       dark:hover:bg-slate-900"
          >
            {isFetchingNextPage ? 'Yükleniyor…' : 'Daha eski bildirimler'}
          </button>
        )}
        {uyarilar?.length === 0 && (
          <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center
                        text-sm text-slate-500 dark:border-slate-700">
            {suzgecAktif
              ? 'Bu süzgeçte bildirim yok.'
              : 'Henüz bildirim yok. Fiyat hedefine indiğinde burada göreceksin.'}
          </p>
        )}
      </div>
    </div>
  )
}
