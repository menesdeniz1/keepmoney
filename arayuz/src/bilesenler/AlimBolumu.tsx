import { useState, type FormEvent } from 'react'
import { ReceiptText, Undo2 } from 'lucide-react'

import { useAldim, useVazgec } from '../api/kancalar'
import type { IzlemeDetay } from '../api/tipler'
import { EK_MALIYET_ACIKLAMASI, tarih, tl } from '../yardimcilar/bicim'
import { hataMesaji } from '../yardimcilar/hataDurumu'

/**
 * E1 — "Aldım" / "Vazgeç". Kural sunucuda (`servisler/izleme.py::aldim`):
 * kilitli izleme set toplamına ödenen fiyatla girer, fiyat uyarısı üretmez;
 * alımdan sonraki birkaç günde fiyat ödenenin altına inerse bir kez haber
 * verilir. Pencerenin sonu da sunucudan gelir (`alim_sonrasi_bitis`); burada
 * yalnızca durum gösterilir ve iki uç çağrılır.
 */

type AlimIzlemesi = Pick<
  IzlemeDetay,
  'id' | 'kilitli' | 'kilitli_fiyat' | 'kilit_ts' | 'alim_sonrasi_bitis'
  | 'etkin_fiyat' | 'ek_maliyet'
>

export default function AlimBolumu({ izleme }: { izleme: AlimIzlemesi }) {
  const aldim = useAldim(izleme.id)
  const vazgec = useVazgec(izleme.id)
  const [formAcik, setFormAcik] = useState(false)
  const [fiyat, setFiyat] = useState('')

  // Bir önceki denemenin hatası yeni eyleme taşınmasın: iki mutasyon tek
  // bir ileti alanını paylaşıyor.
  function hatalariSifirla() {
    aldim.reset()
    vazgec.reset()
  }

  function formuAc() {
    // Kilitsizken etkin fiyat (güncel fiyat + ek maliyet; F5: kilitli_fiyat
    // ödenen toplamdır), kilitliyken ödenen fiyat önerilir; kullanıcı
    // değiştirebilir.
    const oneri = izleme.kilitli ? izleme.kilitli_fiyat : izleme.etkin_fiyat
    setFiyat(oneri != null ? String(oneri) : '')
    hatalariSifirla()
    setFormAcik(true)
  }

  function iptal() {
    hatalariSifirla()
    setFormAcik(false)
  }

  function geriAl() {
    hatalariSifirla()
    vazgec.mutate()
  }

  function onayla(e: FormEvent) {
    e.preventDefault()
    const sayi = fiyat.trim() === '' ? undefined : Number(fiyat)
    aldim.mutate(sayi === undefined ? {} : { fiyat: sayi }, {
      onSuccess: () => setFormAcik(false),
    })
  }

  const hata = aldim.error ?? vazgec.error
  const bekliyor = aldim.isPending || vazgec.isPending

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4
                        dark:border-slate-800 dark:bg-slate-900">
      <h2 className="mb-2 text-sm font-medium">Alım</h2>

      {izleme.kilitli ? (
        <>
          <p className="text-sm">
            Alındı: <span className="font-mono font-medium">{tl(izleme.kilitli_fiyat)}</span>
            {izleme.kilit_ts && <> · {tarih(izleme.kilit_ts)}</>}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {izleme.alim_sonrasi_bitis
              ? `${tarih(izleme.alim_sonrasi_bitis)} tarihine kadar fiyat ödediğinin `
                + 'altına inerse bir kez haber verilir; başka fiyat uyarısı gelmez.'
              : 'Bu izlemeye fiyat uyarısı gelmez.'}
          </p>
          {!formAcik && (
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                onClick={formuAc}
                disabled={bekliyor}
                className="rounded-md border border-slate-300 px-3 py-1.5 text-sm
                           disabled:opacity-50 dark:border-slate-700"
              >
                Ödenen fiyatı düzelt
              </button>
              <button
                onClick={geriAl}
                disabled={bekliyor}
                className="inline-flex items-center gap-1 rounded-md border
                           border-slate-300 px-3 py-1.5 text-sm disabled:opacity-50
                           dark:border-slate-700"
              >
                <Undo2 size={14} /> Vazgeç
              </button>
            </div>
          )}
        </>
      ) : (
        !formAcik && (
          <button
            onClick={formuAc}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-300
                       px-3 py-1.5 text-sm dark:border-slate-700"
          >
            <ReceiptText size={14} /> Aldım
          </button>
        )
      )}

      {formAcik && (
        <form onSubmit={onayla} className="mt-3 flex flex-wrap items-center gap-2">
          <label htmlFor={`odenen-${izleme.id}`} className="text-sm">
            Ödenen fiyat
          </label>
          <input
            id={`odenen-${izleme.id}`}
            type="number" min="0" step="0.01" inputMode="decimal"
            value={fiyat} autoFocus
            onChange={(e) => setFiyat(e.target.value)}
            placeholder="₺"
            className="w-36 rounded-md border border-slate-300 px-3 py-1.5 text-sm
                       dark:border-slate-700 dark:bg-slate-950"
          />
          {!izleme.kilitli && izleme.ek_maliyet != null && (
            <span
              className="text-xs text-slate-500 dark:text-slate-400"
              title={EK_MALIYET_ACIKLAMASI}
            >
              ek maliyet dahil
            </span>
          )}
          <button
            disabled={aldim.isPending}
            className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white
                       disabled:opacity-50 dark:bg-white dark:text-slate-900"
          >
            {izleme.kilitli ? 'Kaydet' : 'Onayla'}
          </button>
          <button
            type="button"
            onClick={iptal}
            className="rounded-md border border-slate-300 px-3 py-1.5 text-sm
                       dark:border-slate-700"
          >
            {/* "Vazgeç" DEĞİL: o ad alımı geri alan düğmenin. */}
            İptal
          </button>
        </form>
      )}

      {hata && (
        <p role="alert" className="mt-2 text-xs text-red-600 dark:text-red-400">
          {hataMesaji(hata)}
        </p>
      )}
    </section>
  )
}
