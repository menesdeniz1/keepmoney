import { useState, type FormEvent } from 'react'
import { Plus, Search } from 'lucide-react'

import { ApiHatasi } from '../api/istemci'
import { useKaynakEkle, useKaynakOnerileri } from '../api/kancalar'

/**
 * "Bu ürün başka nerede satılıyor?" — çoklu kaynak kurgusunun giriş kapısı.
 *
 * ÜÇ SEBEPLE DEĞERLİ:
 *  1. Sistem her turda tüm kaynakları okuyup EN UCUZUNU bildirir.
 *  2. Bir mağaza bot duvarına takılsa bile ürün okunmaya devam eder —
 *     ölçümde Hepsiburada ve n11 gerçek tarayıcıyla bile 403 dönüyordu,
 *     aynı ürünün fiyatı toplayıcıda sorunsuz okunuyor.
 *  3. Toplayıcı sayfası "kaç satıcı var, ikincisi kaça" bilgisini de getirir;
 *     bu, fiyat geçmişi henüz oluşmamış üründe tek uyarı işaretidir.
 *
 * ARAMA KENDİLİĞİNDEN ÇALIŞMAZ. Dış siteye çıkıyor ve gerekirse gerçek
 * tarayıcı açılıyor (~1-8 sn). Sayfa her açılışında tetiklenmesi hem
 * kullanıcıyı bekletir hem toplayıcıya gereksiz yük bindirir.
 *
 * SEÇİMİ KULLANICI YAPAR. "RTX 5070 Ti Prime" ile "Prime OC" ayrı ürünler;
 * otomatik eşleştirme yanlış ürünün fiyatını bu ürünün geçmişine yazardı —
 * grafiğe işleyen, geri alınamayan, sessiz bir hata.
 */
// Sunucudaki sınırla aynı (`servisler/izleme.py::ARAMA_SORGU_EN_AZ/EN_COK`).
const ELLE_EN_AZ = 2
const ELLE_EN_COK = 120

export default function KaynakOnerileri({ izlemeId }: { izlemeId: number }) {
  // F1 — `null`: henüz arama tetiklenmedi. `{ sorgu: null }`: sunucunun
  // seçtiği sorguyla (okunmuş ad / linkten türetme). `{ sorgu: '…' }`: elle.
  const [aktif, setAktif] = useState<{ sorgu: string | null } | null>(null)
  const [kutuAcik, setKutuAcik] = useState(false)
  const [elle, setElle] = useState('')
  const oneriler = useKaynakOnerileri(izlemeId, {
    sorgu: aktif?.sorgu ?? null,
    etkin: aktif !== null,
  })
  const ekle = useKaynakEkle(izlemeId)

  const sunucuSebebi = oneriler.error instanceof ApiHatasi
    && (oneriler.error.durum === 409 || oneriler.error.durum === 422)
  const hata409 = oneriler.error instanceof ApiHatasi && oneriler.error.durum === 409
  // 409 = sunucu ne arayacağını bilemedi (ad hiç okunamadı, link yalnızca
  // kimlik): kutu kendiliğinden açılır. Elle sorgu etkinken de açık kalır.
  const kutuGorunur = kutuAcik || hata409 || (aktif?.sorgu ?? null) !== null
  const kirpik = elle.trim()
  const elleGecerli = kirpik.length >= ELLE_EN_AZ && kirpik.length <= ELLE_EN_COK

  function adlaAra() {
    // Varsayılan anahtar zaten gözleniyorsa (ilk tıklama ya da tekrar) her
    // tıklamada yeniden ara — 503 sonrası "tekrar dene" bugünkü gibi çalışır.
    if (aktif === null || aktif.sorgu === null) void oneriler.refetch()
    setAktif({ sorgu: null })
  }

  function elleAra(e: FormEvent) {
    e.preventDefault()
    if (!elleGecerli) return
    // Aynı sorgu: önbellekteki sonuç durur, yeni istek atılmaz (hata
    // sonrası tekrar deneme hariç). Farklı sorgu: yeni anahtar → yeni istek.
    if (aktif?.sorgu === kirpik) {
      if (oneriler.isError) void oneriler.refetch()
      return
    }
    setAktif({ sorgu: kirpik })
  }

  return (
    <div className="mt-4 border-t border-slate-200 pt-3 dark:border-slate-800">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <button
          onClick={adlaAra}
          disabled={oneriler.isFetching}
          className="inline-flex items-center gap-1.5 text-sm text-slate-600
                     hover:underline disabled:opacity-50 dark:text-slate-400"
        >
          <Search size={14} />
          {oneriler.isFetching ? 'Aranıyor…' : 'Başka mağazalarda ara'}
        </button>
        {!kutuGorunur && (
          <button
            onClick={() => setKutuAcik(true)}
            className="text-xs text-slate-500 hover:underline dark:text-slate-400"
          >
            Kendi aramanı yaz
          </button>
        )}
      </div>

      {kutuGorunur && (
        <form onSubmit={elleAra} className="mt-2 flex gap-2">
          <label htmlFor={`elle-arama-${izlemeId}`} className="sr-only">
            Toplayıcıda aranacak metin
          </label>
          <input
            id={`elle-arama-${izlemeId}`}
            type="search"
            value={elle}
            onChange={(e) => setElle(e.target.value)}
            maxLength={ELLE_EN_COK}
            placeholder="Ne aranacak? (ör. marka ve model)"
            className="min-w-0 flex-1 rounded-md border border-slate-300 px-2.5 py-1
                       text-sm dark:border-slate-700 dark:bg-slate-950"
          />
          <button
            type="submit"
            disabled={!elleGecerli || oneriler.isFetching}
            className="shrink-0 rounded-md border border-slate-300 px-3 py-1 text-sm
                       disabled:opacity-50 dark:border-slate-700"
          >
            Ara
          </button>
        </form>
      )}

      {oneriler.isError && (
        <p role="alert" className="mt-2 text-xs text-slate-500">
          {/*
            Sunucunun söylediği sebep varsa ONU göster. Tek bir "arama
            yapılamadı" metni, "ürün adı henüz okunmadı" gibi geçici ve
            KULLANICININ ÇÖZEBİLECEĞİ durumları kalıcı arıza gibi
            gösteriyordu — kullanıcı özelliğin bozuk olduğunu sanır.
          */}
          {sunucuSebebi
            ? oneriler.error?.message
            : 'Arama şu an yapılamadı. Mağaza linkini elle de ekleyebilirsin.'}
        </p>
      )}

      {oneriler.data && oneriler.data.length === 0 && (
        <p className="mt-2 text-xs text-slate-500">
          Bu ürün için eşleşme bulunamadı.
        </p>
      )}

      {oneriler.data && oneriler.data.length > 0 && (
        <>
          <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
            Doğru ürünü sen seç — adları benzeyen farklı modeller olabilir ve
            yanlış seçim fiyat geçmişini bozar.
          </p>
          <ul className="mt-2 space-y-1.5">
            {oneriler.data.map((o) => (
              <li key={o.url} className="flex items-center justify-between gap-3">
                <a
                  href={o.url}
                  target="_blank"
                  rel="noopener noreferrer nofollow"
                  className="min-w-0 truncate text-sm hover:underline"
                >
                  {o.ad}
                </a>
                <button
                  onClick={() => ekle.mutate(o.url)}
                  disabled={ekle.isPending}
                  aria-label={`${o.ad} kaynağını ekle`}
                  className="inline-flex shrink-0 items-center gap-1 rounded-md
                             border border-slate-300 px-2 py-1 text-xs
                             disabled:opacity-50 dark:border-slate-700"
                >
                  <Plus size={12} /> Ekle
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {ekle.isError && (
        <p role="alert" className="mt-2 text-xs text-red-600 dark:text-red-400">
          {ekle.error.message}
        </p>
      )}
    </div>
  )
}
