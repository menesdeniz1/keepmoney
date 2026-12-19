import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Plus, X } from 'lucide-react'

import {
  useIzlemeEkle,
  useIzlemeler,
  useKivilcimlar,
  useKivilcimlar30Gun,
  useSetler,
} from '../api/kancalar'
import { csvAdresleri } from '../api/istemci'
import CsvIndir from '../bilesenler/CsvIndir'
import IlkAcilisRehberi from '../bilesenler/IlkAcilisRehberi'
import IzlemeKarti from '../bilesenler/IzlemeKarti'
import IzlemeTablosu from '../bilesenler/IzlemeTablosu'
import ListeKontrol from '../bilesenler/ListeKontrol'
import UstKutucuklar from '../bilesenler/UstKutucuklar'
import { trFiyatCoz } from '../yardimcilar/bicim'
import { useGenisEkran } from '../yardimcilar/genisEkran'
import { bayatIzlemeler } from '../yardimcilar/okumaYoklama'
import { efektifGorunum, gorunumBaslangici, GORUNUM_ANAHTARI, type GorunumTercihi } from '../yardimcilar/gorunum'
import {
  baslangicSiralamasi,
  izlemeleriSirala,
  SIRALAMA_ANAHTARI,
  type SiralamaSecenegi,
} from '../yardimcilar/siralama'
import { rehberBaslangici, rehberGorunurMu, rehberiBitir } from '../yardimcilar/rehber'
import { izlemeleriSuz, SUZGEC_BOS, suzgecBosMu, type SuzgecDurumu } from '../yardimcilar/suzme'

// BACKLOG C3 — "768px altında her zaman kart". Tailwind'in `md:` eşiğiyle
// AYNI değer — sayfanın başka yerlerindeki `md:` kesme noktasıyla tutarlı
// kalsın diye JS tarafında da bu sayı kullanılıyor.
const TABLO_ESIGI_PX = 768

export default function Panel() {
  const { data: izlemeler, isLoading } = useIzlemeler()
  // BACKLOG C1: "son değişim" sıralaması kıvılcım verisine bakıyor. Aynı
  // queryKey olduğu için IzlemeKarti'nin kendi çağrısıyla TEKİLLEŞTİRİLİR
  // (kancalar.ts) — burada ikinci bir HTTP isteği AÇILMAZ.
  const { data: kivilcimlar } = useKivilcimlar()
  // BACKLOG C4: "Son 30 günde en büyük düşüş" kutucuğu — AYRI istek, bkz.
  // `kancalar.ts::useKivilcimlar30Gun` NEDEN gerekçesi.
  const { data: kivilcimlar30 } = useKivilcimlar30Gun()
  // BACKLOG C2: sete göre süzgeç seçenekleri set ADI göstermeli, yalnızca
  // id yeterli değil — Setler sayfası zaten bu kancayı çağırıyor, aynı
  // queryKey TanStack Query tarafından tekilleştirilir.
  const { data: setler } = useSetler()
  const ekle = useIzlemeEkle()
  const [url, setUrl] = useState('')
  const [hedef, setHedef] = useState('')
  // Az önce eklenen izleme: başarı notu + kartın vurgusu. Kullanıcı
  // "eklendi mi, nerede, fiyat neden yok?" sorularını bu notla cevaplar.
  const [yeniEklenen, setYeniEklenen] = useState<{ id: number } | null>(null)
  const [siralama, setSiralama] = useState<SiralamaSecenegi>(baslangicSiralamasi)
  const [suzgec, setSuzgec] = useState<SuzgecDurumu>(SUZGEC_BOS)
  const [gorunum, setGorunum] = useState<GorunumTercihi>(gorunumBaslangici)
  // BACKLOG C3 — tercih SAKLI kalır (localStorage), ama dar ekranda EFEKTİF
  // görünüm her zaman kart'a düşer (bkz. yardimcilar/gorunum.ts).
  const genisEkran = useGenisEkran(TABLO_ESIGI_PX)
  const efektifGorunumDegeri = efektifGorunum(gorunum, genisEkran)

  // BACKLOG H2 — rehber "ilk ürün eklenince kaybolur, GERİ GELMEZ".
  // Bayrak, listede ürün GÖRÜLDÜĞÜ anda yazılır; kullanıcı sonradan
  // hepsini silse bile rehber dönmez. `izlemeler` değişmedikçe efekt
  // yeniden koşmuyor, `rehberiBitir()` de idempotent — her render'da
  // localStorage'a yazma riski yok.
  const [rehberBitti, setRehberBitti] = useState(rehberBaslangici)
  const urlKutusu = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (izlemeler && izlemeler.length > 0 && !rehberBitti) {
      rehberiBitir()
      setRehberBitti(true)
    }
  }, [izlemeler, rehberBitti])

  const rehberGorunur = rehberGorunurMu(rehberBitti, izlemeler?.length)

  // Örnek link kutuyu doldurur ama GÖNDERMEZ: kullanıcı ne eklediğini
  // görmeden "Takibe al"a basılmış olmasın. Odak kutuya taşınıyor —
  // mobilde rehber formun ALTINDA kalıyor ve odak olmadan kutunun
  // dolduğu ekranda hiç görünmezdi.
  function ornekLinkiKullan(ornek: string) {
    setUrl(ornek)
    urlKutusu.current?.focus()
  }

  function siralamaDegistir(secenek: SiralamaSecenegi) {
    setSiralama(secenek)
    try {
      localStorage.setItem(SIRALAMA_ANAHTARI, secenek)
    } catch {
      // Depolama kapalıysa seçim yalnızca bu oturumda kalır — sorun değil.
    }
  }

  function gorunumDegistir(secenek: GorunumTercihi) {
    setGorunum(secenek)
    try {
      localStorage.setItem(GORUNUM_ANAHTARI, secenek)
    } catch {
      // Depolama kapalıysa seçim yalnızca bu oturumda kalır — sorun değil.
    }
  }

  // tr-TR: "45.000" kırk beş bin (bkz. bicim.ts::trFiyatCoz). Boş = hedef yok.
  const hedefSayi = trFiyatCoz(hedef)
  const hedefHatali = hedef.trim() !== '' && hedefSayi == null

  function gonder(e: React.FormEvent) {
    e.preventDefault()
    if (!url.trim() || hedefHatali) return
    setYeniEklenen(null)
    ekle.mutate(
      {
        url: url.trim(),
        hedef_fiyat: hedefSayi,
      },
      {
        onSuccess: (izleme) => {
          setUrl('')
          setHedef('')
          setYeniEklenen({ id: izleme.id })
        },
      },
    )
  }

  // 24 saattir okunmayan ürünler (hiç okunmamışlar "ilk okuma"dır, sayılmaz).
  const bayatlar = bayatIzlemeler(izlemeler)

  // BACKLOG A7: kartların her biri kendi "geçmiş biriktiriliyor" rozetini
  // gösteriyor (SinyalRozeti) ama 20 karttan 15'i sinyalsizse bunu tek tek
  // fark etmek zor. Toplu satır, "sistem bozuk mu" sorusunu daha kartlara
  // bakmadan cevaplıyor — gerçek çalıştırmada (DEVIR §4.1) tam bu oldu:
  // worker günlerce açık kalmadan HİÇBİR üründe sinyal çıkmadı.
  const sinyalsizler = izlemeler?.filter((i) => i.urun.sinyal === null) ?? []
  // Sabit bir eşik ("N gün içinde") YAZILMIYOR — SinyalRozeti.tsx'teki
  // gerekçenin aynısı: backend eşiği hiçbir API alanında dışa açılmıyor.
  // Bunun yerine EN İLERİDEKİ ürünün gerçek gün sayısı gösteriliyor —
  // ilerlemenin somut, ölçülmüş kanıtı.
  const enIlerideki = Math.max(
    0, ...sinyalsizler.map((i) => i.urun.gecmis_gun ?? 0))

  // BACKLOG C2: mağaza süzgeci seçenekleri sunucudan AYRI bir uçtan
  // gelmiyor — listedeki ürünlerin kendi `guncel_satici` alanından
  // çıkarılıyor. `useMemo`: her render'da yeniden hesaplamak (35 üründe
  // önemsiz olsa da) `Set` + sıralama kurmayı gerektiriyor, referans
  // stabilitesi `ListeKontrol`'ün gereksiz yeniden render'ını önlüyor.
  const magazalar = useMemo(() => {
    const tekil = new Set(
      (izlemeler ?? [])
        .map((i) => i.urun.guncel_satici)
        .filter((m): m is string => m !== null),
    )
    return [...tekil].sort((a, b) => a.localeCompare(b, 'tr'))
  }, [izlemeler])

  // Süzme ÖNCE, sıralama SONRA — üstteki kutucuklar (izlenen sayısı,
  // hedefte, biriktiriliyor) sıraya VE süzgece duyarsız hesaplar, orijinal
  // `izlemeler` üzerinden kalır.
  const suzulmusIzlemeler = izlemeleriSuz(izlemeler ?? [], suzgec)
  const siraliIzlemeler = izlemeleriSirala(suzulmusIzlemeler, siralama, kivilcimlar)

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Takip listem</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Herhangi bir mağazanın ürün linkini yapıştır — fiyat hafızası
            birikmeye başlasın.
          </p>
        </div>
        {/* BACKLOG H1 — liste BOŞken düğme hiç çizilmiyor: yalnızca başlık
            satırından ibaret bir CSV indirmek kullanıcıya "bir şey ters
            gitti" hissi verir. */}
        {izlemeler && izlemeler.length > 0 && (
          <CsvIndir
            adres={csvAdresleri.liste()}
            baslik="Takip listesinin tamamını CSV olarak indir (Türkçe Excel biçimi)"
          >
            CSV indir
          </CsvIndir>
        )}
      </section>

      <form
        onSubmit={gonder}
        className="flex flex-col gap-2 rounded-lg border border-slate-200 bg-white p-4
                   sm:flex-row dark:border-slate-800 dark:bg-slate-900"
      >
        <input
          ref={urlKutusu}
          type="url"
          required
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://www.magaza.com/urun/..."
          className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm
                     dark:border-slate-700 dark:bg-slate-950"
        />
        {/* `type="text"` + `inputMode="decimal"`: number kutusu "45.000"ı
            45 okuyordu, "45.000,50"yi sessizce boşaltıyordu. */}
        <div className="w-full sm:w-48">
          <input
            type="text"
            inputMode="decimal"
            autoComplete="off"
            aria-label="Hedef fiyat (isteğe bağlı)"
            value={hedef}
            onChange={(e) => setHedef(e.target.value)}
            placeholder="Hedef ₺ (isteğe bağlı)"
            aria-invalid={hedefHatali || undefined}
            className={`w-full rounded-md border px-3 py-2 text-sm dark:bg-slate-950 ${
              hedefHatali
                ? 'border-red-400 dark:border-red-700'
                : 'border-slate-300 dark:border-slate-700'
            }`}
          />
          {hedefHatali && (
            <p role="alert" className="mt-1 text-xs text-red-600 dark:text-red-400">
              Fiyatı anlayamadım — örn. 45.000 ya da 45.000,50
            </p>
          )}
        </div>
        <button
          type="submit"
          disabled={ekle.isPending || hedefHatali}
          className="inline-flex items-center justify-center gap-1.5 rounded-md
                     bg-slate-900 px-4 py-2 text-sm font-medium text-white
                     disabled:opacity-50 dark:bg-white dark:text-slate-900"
        >
          <Plus size={16} />
          {ekle.isPending ? 'Ekleniyor…' : 'Takibe al'}
        </button>
      </form>

      {ekle.isError && (
        <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700
                      dark:bg-red-950/50 dark:text-red-300">
          {ekle.error.message}
        </p>
      )}

      {yeniEklenen && !ekle.isError && (
        <div
          role="status"
          className="flex items-start justify-between gap-2 rounded-md bg-green-50 px-3 py-2
                     text-sm text-green-800 dark:bg-green-950/50 dark:text-green-300"
        >
          <p className="flex min-w-0 items-start gap-1.5">
            <CheckCircle2 size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span>
              Eklendi — ilk fiyat ~1 dk içinde okunacak.{' '}
              <Link to={`/izleme/${yeniEklenen.id}`} className="font-medium underline">
                Ürüne git
              </Link>
            </span>
          </p>
          <button
            type="button"
            onClick={() => setYeniEklenen(null)}
            aria-label="Bildirimi kapat"
            className="shrink-0 opacity-70 hover:opacity-100"
          >
            <X size={16} />
          </button>
        </div>
      )}

      {/* Madde 7 — fiyat 24 saatten eskiyse kullanıcı eski veriyle karar
          vermesin. Hesap listeden (ek uç yok), bkz. okumaYoklama.ts. */}
      {bayatlar.length > 0 && (
        <div
          role="status"
          data-testid="bayat-bandi"
          className="flex items-start gap-1.5 rounded-md border border-amber-200 bg-amber-50
                     px-3 py-2 text-sm text-amber-800 dark:border-amber-900
                     dark:bg-amber-950/40 dark:text-amber-300"
        >
          <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>
            {bayatlar.length} ürün 24 saatten uzun süredir okunamadı
            {bayatlar.length <= 3 && (
              <> ({bayatlar.map((i) => i.urun.ad).join(', ')})</>
            )}
            {' '}— gösterilen fiyatlar eskimiş olabilir. Sebep için ürün
            sayfasındaki kaynaklara bak.
          </span>
        </div>
      )}

      {izlemeler && izlemeler.length > 0 && (
        <UstKutucuklar
          izlemeler={izlemeler}
          kivilcimlar={kivilcimlar}
          kivilcimlar30={kivilcimlar30}
          onSuzgecDegistir={setSuzgec}
          onSiralamaDegistir={siralamaDegistir}
        />
      )}

      {sinyalsizler.length > 0 && (
        <p className="rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-500
                      dark:bg-slate-900 dark:text-slate-400">
          {sinyalsizler.length} ürün için geçmiş biriktiriliyor
          {enIlerideki > 0 && <> (en ileride {enIlerideki} gün)</>} — worker
          çalıştıkça sinyaller kendiliğinden görünür.
        </p>
      )}

      {isLoading && <p className="text-sm text-slate-500">Yükleniyor…</p>}

      {rehberGorunur && <IlkAcilisRehberi onOrnekLink={ornekLinkiKullan} />}

      {/* BACKLOG H2 — rehber GÖRÜNÜYORKEN bu kutu ÇİZDİRİLMEZ: ikisi
          aynı şeyi söylüyor ("bir link yapıştır") ve alt alta iki kez
          okumak, rehberi bir hata mesajı gibi gösterirdi. Rehber bir kez
          bittiğinde (ürün eklenip sonra hepsi silindiğinde) bu kısa
          satır geri gelir — artık kullanıcı akışı biliyor. */}
      {izlemeler?.length === 0 && !rehberGorunur && (
        <div className="rounded-lg border border-dashed border-slate-300 p-8
                        text-center text-sm text-slate-500 dark:border-slate-700">
          Henüz ürün eklemedin. Yukarıya bir link yapıştırarak başla.
        </div>
      )}

      {izlemeler && izlemeler.length > 0 && (
        <ListeKontrol
          secili={siralama}
          onDegistir={siralamaDegistir}
          suzgec={suzgec}
          onSuzgecDegistir={setSuzgec}
          magazalar={magazalar}
          setler={setler ?? []}
          gorunum={gorunum}
          onGorunumDegistir={gorunumDegistir}
          gorunumSecimiGorunurMu={genisEkran}
        />
      )}

      {/* BACKLOG C2: "sonuç boşsa sebebi söylenir" — İKİ AYRI boş durum var
          ve birbirine benzemesin diye AYRI CÜMLE: hiç ürün eklenmemiş
          olması ("Henüz ürün eklemedin", yukarıda) ile ürün var ama
          süzgeçler hiçbirini bırakmamış olması ("Bu süzgeçlere uyan ürün
          yok") KULLANICI İÇİN FARKLI durumlardır — biri "başlamalıyım",
          diğeri "süzgeci gevşetmeliyim" der. */}
      {izlemeler && izlemeler.length > 0 && suzulmusIzlemeler.length === 0 && (
        <div className="rounded-lg border border-dashed border-slate-300 p-8
                        text-center text-sm text-slate-500 dark:border-slate-700">
          Bu süzgeçlere uyan ürün yok.{' '}
          {!suzgecBosMu(suzgec) && (
            <button
              onClick={() => setSuzgec(SUZGEC_BOS)}
              className="text-slate-700 underline dark:text-slate-300"
            >
              Süzgeçleri temizle
            </button>
          )}
        </div>
      )}

      {/* BACKLOG C3 — masaüstünde iki kolon kart yatay alanı boşa
          harcıyor; tablo daha çok bilgi taşır. `efektifGorunum` dar
          ekranda HER ZAMAN 'kart' döner, `gorunum` tercihi ne olursa
          olsun (kabul ölçütü). */}
      {efektifGorunumDegeri === 'tablo' ? (
        <IzlemeTablosu
          izlemeler={siraliIzlemeler}
          kivilcimlar={kivilcimlar}
          siralama={siralama}
          onSiralaDegistir={siralamaDegistir}
          vurguluId={yeniEklenen?.id ?? null}
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {siraliIzlemeler.map((i) => (
            <IzlemeKarti key={i.id} izleme={i} vurgulu={i.id === yeniEklenen?.id} />
          ))}
        </div>
      )}
    </div>
  )
}
