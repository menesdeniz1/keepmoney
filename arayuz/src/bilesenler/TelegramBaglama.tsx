/**
 * Ayarlar → Telegram bağlama paneli.
 *
 * Eski ekranın gerçek kullanımda görülen dört sorunu:
 *  1. Bağlantı başarılı olsa da sayfa fark etmiyordu (`ben` 5 dk taze
 *     sayılıyor, odakta yenilenmiyor) — kullanıcı "olmadı" sanıp tekrar
 *     deniyordu. Şimdi panel açıkken `ben` yoklanıyor.
 *  2. Elle gönderilecek `/start KOD` kapalı bir <details> içindeydi ve
 *     kopyalama düğmesi yoktu — oysa deep-link'in sessizce hiçbir şey
 *     göndermediği durumda TEK çalışan yol bu. Artık hep görünür.
 *  3. "10 dakika" sabit yazılıydı; şimdi sunucunun `kalan_sn`'inden geri
 *     sayılıyor.
 *  4. Düğmeye iki kez basmak ilk bağlantıyı geçersiz kılıyordu (sunucu
 *     artık geçerli token'ı yeniden kullanıyor; panel açıkken düğme de yok).
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { encode } from 'uqr'

import { ApiHatasi, api } from '../api/istemci'
import { anahtar, useBen } from '../api/kancalar'
import {
  YOKLAMA_MS,
  baglamaKodu,
  baslangicKalanSn,
  kalanSaniye,
  panoyaKopyala,
  startMetni,
  sureBicim,
  telegramBaglantiUret,
  yoklamaSurmeli,
  type TelegramBaglamaYaniti,
} from '../api/telegram'

interface Oturum {
  yanit: TelegramBaglamaYaniti
  alindiMs: number
}

export default function TelegramBaglama() {
  const { data: ben } = useBen()
  const qc = useQueryClient()
  const [oturum, setOturum] = useState<Oturum | null>(null)
  const [simdi, setSimdi] = useState(() => Date.now())
  const [hata, setHata] = useState<string | null>(null)
  const [bekliyor, setBekliyor] = useState(false)
  const [yeniBaglandi, setYeniBaglandi] = useState(false)

  const bagli = ben?.telegram_bagli ?? false
  const kalan = oturum
    ? kalanSaniye(baslangicKalanSn(oturum.yanit), oturum.alindiMs, simdi)
    : 0
  const yokla = yoklamaSurmeli({ panelAcik: oturum !== null, bagli, kalanSn: kalan })

  // Geri sayım saati — yalnızca panel açık ve süre bitmemişken tıklar.
  const sayiyor = oturum !== null && !bagli && kalan > 0
  useEffect(() => {
    if (!sayiyor) return
    const t = window.setInterval(() => setSimdi(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [sayiyor])

  // `useBen` ile AYNI anahtar: yoklamanın getirdiği veri sayfanın geri
  // kalanını (ve menüyü) da günceller. `kancalar.ts`'deki kancaya
  // dokunmadan, bu ikinci gözlemci yalnızca `yokla` iken çalışır;
  // bileşen sökülünce gözlemciyle birlikte aralık da biter.
  useQuery({
    queryKey: anahtar.ben,
    queryFn: api.ben,
    retry: false,
    staleTime: 5 * 60_000,
    enabled: yokla,
    refetchInterval: yokla ? YOKLAMA_MS : false,
    // Kullanıcı Telegram'dan sekmeye dönünce 3 sn beklemesin.
    refetchOnWindowFocus: yokla ? 'always' : false,
  })

  // Panel açıkken bağlantı gerçekleşti → kutla, paneli kapat ve bağlı
  // kullanıcıya bağlı diğer verileri tazele.
  const oncekiBagli = useRef(bagli)
  useEffect(() => {
    if (bagli && !oncekiBagli.current && oturum) {
      setYeniBaglandi(true)
      setOturum(null)
      void qc.invalidateQueries({ queryKey: anahtar.ben })
    }
    oncekiBagli.current = bagli
  }, [bagli, oturum, qc])

  async function kodUret() {
    setHata(null)
    setBekliyor(true)
    try {
      const yanit = await telegramBaglantiUret()
      const t = Date.now()
      setSimdi(t)
      setOturum({ yanit, alindiMs: t })
    } catch (e) {
      // Bot token'ı tanımlı değilse sunucunun açıklayıcı mesajı burada çıkar.
      setHata(e instanceof ApiHatasi ? e.message : 'Bağlantı üretilemedi')
    } finally {
      setBekliyor(false)
    }
  }

  async function kaldir() {
    setHata(null)
    try {
      await api.telegramKaldir()
      setYeniBaglandi(false)
      await qc.invalidateQueries({ queryKey: anahtar.ben })
    } catch (e) {
      setHata(e instanceof ApiHatasi ? e.message : 'Bağlantı kaldırılamadı')
    }
  }

  return (
    <section className="rounded-lg border border-slate-200 bg-white p-4
                        dark:border-slate-800 dark:bg-slate-900">
      <h2 className="font-medium">Telegram bildirimleri</h2>
      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
        Bağlarsan fiyat uyarıları Telegram'a da düşer ve hedefleri bottan
        değiştirebilirsin.
      </p>

      {bagli ? (
        <div className="mt-3 space-y-2">
          {yeniBaglandi && (
            <p role="status" className="text-sm font-medium text-emerald-700 dark:text-emerald-400">
              ✓ Telegram bağlandı
            </p>
          )}
          <div className="flex items-center gap-3">
            <span className="rounded bg-green-100 px-2 py-1 text-sm text-green-800
                             dark:bg-green-950 dark:text-green-300">✓ Bağlı</span>
            <button
              onClick={() => void kaldir()}
              className="text-sm text-red-600 hover:underline"
            >
              Bağlantıyı kaldır
            </button>
          </div>
        </div>
      ) : oturum ? (
        <BaglamaPaneli
          yanit={oturum.yanit}
          kalanSn={kalan}
          yeniKod={() => void kodUret()}
          bekliyor={bekliyor}
        />
      ) : (
        <div className="mt-3">
          <button
            onClick={() => void kodUret()}
            disabled={bekliyor}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white
                       disabled:opacity-50 dark:bg-white dark:text-slate-900"
          >
            Telegram'a bağla
          </button>
        </div>
      )}
      {hata && <p className="mt-2 text-sm text-red-600" role="alert">{hata}</p>}
    </section>
  )
}

function BaglamaPaneli({
  yanit, kalanSn, yeniKod, bekliyor,
}: {
  yanit: TelegramBaglamaYaniti
  kalanSn: number
  yeniKod: () => void
  bekliyor: boolean
}) {
  const kod = baglamaKodu(yanit)
  const metin = startMetni(kod)
  const [kopya, setKopya] = useState<'yok' | 'tamam' | 'hata'>('yok')
  const kodRef = useRef<HTMLElement>(null)

  useEffect(() => {
    if (kopya !== 'tamam') return
    const t = window.setTimeout(() => setKopya('yok'), 2000)
    return () => window.clearTimeout(t)
  }, [kopya])

  async function kopyala() {
    const ok = await panoyaKopyala(metin)
    setKopya(ok ? 'tamam' : 'hata')
    if (!ok && kodRef.current) {
      // Kopyalanamadıysa metni seçili bırak: kullanıcı tek dokunuşla
      // sistemin kendi "Kopyala" menüsünü kullanabilsin.
      const secim = window.getSelection()
      const aralik = document.createRange()
      aralik.selectNodeContents(kodRef.current)
      secim?.removeAllRanges()
      secim?.addRange(aralik)
    }
  }

  if (kalanSn <= 0) {
    return (
      <div className="mt-3 space-y-2" role="status">
        <p className="text-sm text-amber-700 dark:text-amber-400">
          Süre doldu — bu kod artık çalışmaz.
        </p>
        <button
          onClick={yeniKod}
          disabled={bekliyor}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white
                     disabled:opacity-50 dark:bg-white dark:text-slate-900"
        >
          Yeni kod üret
        </button>
      </div>
    )
  }

  return (
    <div className="mt-3 rounded-md border border-slate-200 p-3 dark:border-slate-700">
      <div className="flex flex-col gap-4 md:flex-row md:items-start">
        <ol className="min-w-0 flex-1 space-y-4 text-sm">
          <li>
            <p className="font-medium">1. Botu Telegram'da aç</p>
            <a
              href={yanit.baglanti}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-2 flex w-full items-center justify-center rounded-md
                         bg-sky-600 px-4 py-2.5 font-medium text-white hover:bg-sky-700
                         sm:inline-flex sm:w-auto"
            >
              Telegram'da aç
            </a>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Açılan sohbette <b>Başlat</b>'a bas. Chat ID kopyalaman gerekmiyor.
            </p>
          </li>
          <li>
            <p className="font-medium">2. Başlat düğmesi çıkmadıysa bu mesajı gönder</p>
            <div className="mt-2 flex items-stretch gap-2">
              <code
                ref={kodRef}
                data-testid="start-metni"
                className="min-w-0 flex-1 select-all break-all rounded bg-slate-100 px-2 py-2
                           font-mono text-xs dark:bg-slate-800"
              >
                {metin}
              </code>
              <button
                onClick={() => void kopyala()}
                className="shrink-0 rounded-md border border-slate-300 px-3 text-sm
                           dark:border-slate-700"
              >
                {kopya === 'tamam' ? 'Kopyalandı' : 'Kopyala'}
              </button>
            </div>
            {kopya === 'hata' && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                Otomatik kopyalanamadı — metin seçili, elle kopyalayabilirsin.
              </p>
            )}
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Bota yalnızca kodu yapıştırman da yeterli. Botu daha önce
              başlattıysan Telegram bağlantısı bir şey göndermez; bu yol her
              durumda çalışır.
            </p>
          </li>
          <li>
            <p className="font-medium">3. Bu sayfaya dön</p>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400" aria-live="polite">
              Bağlantıyı bekliyoruz… Kod <span className="tabular-nums">{sureBicim(kalanSn)}</span> kaldı.
            </p>
          </li>
        </ol>
        {/* QR yalnızca masaüstünde: telefondaysan zaten "Telegram'da aç"
            yeterli; QR bilgisayardan telefona geçmek içindir. */}
        <div className="hidden shrink-0 text-center md:block">
          <QrKod metin={yanit.baglanti} />
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Telefonla okut
          </p>
        </div>
      </div>
    </div>
  )
}

/** QR TARAYICIDA üretilir: bağlantı tek kullanımlık bir kimlik doğrulama
 *  token'ı taşıyor, üçüncü parti bir QR servisine (görsel URL'si olarak)
 *  gönderilmesi o token'ı sızdırmak olurdu. */
function QrKod({ metin }: { metin: string }) {
  const { yol, boyut } = useMemo(() => {
    const { data, size } = encode(metin, { border: 2, ecc: 'M' })
    let d = ''
    data.forEach((satir, y) => {
      satir.forEach((dolu, x) => {
        if (dolu) d += `M${x} ${y}h1v1h-1z`
      })
    })
    return { yol: d, boyut: size }
  }, [metin])

  return (
    <svg
      data-testid="qr"
      role="img"
      aria-label="Telegram bağlantısının QR kodu"
      viewBox={`0 0 ${boyut} ${boyut}`}
      width={148}
      height={148}
      shapeRendering="crispEdges"
      className="rounded bg-white"
    >
      <rect width={boyut} height={boyut} fill="#fff" />
      <path d={yol} fill="#000" />
    </svg>
  )
}
