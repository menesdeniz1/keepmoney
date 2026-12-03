/**
 * BACKLOG B3 — mağaza başına çizgi. Saf mantık: renk/desen ataması,
 * çoklu-seri grafiği için birleşik veri tablosu, en ucuz kaynağın tespiti.
 * `FiyatGrafigi.tsx` bunları çizmek için kullanır — recharts bileşenleri
 * bu depoda birim testli değil (bkz. FiyatGrafigi.tsx'in kendisi de test
 * edilmiyor), o yüzden burada test edilebilir kısmı ayırıyoruz.
 */
import type { KaynakSerisi } from '../api/tipler'
import { enUcuzAdayiSec } from './kaynakDurumu'

// Tailwind "600" tonları — FiyatGrafigi.tsx'teki SINYAL_RENGI ile aynı
// doygunluk düzeyi: hem açık hem karanlık temada çizgi olarak okunur.
const RENK_PALETI = [
  '#0ea5e9', // mavi
  '#16a34a', // yeşil
  '#dc2626', // kırmızı
  '#9333ea', // mor
  '#ea580c', // turuncu
  '#0d9488', // teal
  '#db2777', // pembe
  '#65a30d', // olive
]

// Yalnızca 2'den FAZLA kaynakta devreye girer (BACKLOG: "ikiden fazla
// kaynakta renk körlüğü için çizgi deseni de değişir") — 1-2 kaynakta
// renk tek başına yeterince ayırt edici, gereksiz karmaşıklık katmıyoruz.
const DESEN_PALETI = ['4 3', '2 2', '8 3 2 3', '1 3', '6 2 2 2']

export interface KaynakStili {
  renk: string
  desen?: string
}

/**
 * Her kaynağa renk (ve 2'den fazla kaynakta çizgi deseni) atar. Atama
 * kaynakların KARARLI sırasına (id sırası) göre yapılır: i'inci kaynak
 * paletin i'inci rengini alır — eskiden `hash(host) % 8` iki kaynağı aynı
 * renge düşürebiliyordu.
 *
 * `kaynakIdleri` HER ZAMAN ürünün TÜM kaynaklarını içermelidir (gizlenmiş
 * olanlar dahil): gizleme bir çizgiyi ve rozetini kaldırır ama listeyi
 * daraltmaz, böylece kalan kaynakların rengi ve deseni DEĞİŞMEZ. Desen
 * varlığı da toplam kaynak sayısına bağlıdır, görünür sayıya değil.
 */
export function kaynakStilleri(kaynakIdleri: number[]): Map<number, KaynakStili> {
  const sirali = [...new Set(kaynakIdleri)].sort((a, b) => a - b)
  const desenli = sirali.length > 2
  const stiller = new Map<number, KaynakStili>()
  sirali.forEach((id, i) => {
    const renk = RENK_PALETI[i % RENK_PALETI.length]!
    stiller.set(id, desenli ? { renk, desen: DESEN_PALETI[i % DESEN_PALETI.length]! } : { renk })
  })
  return stiller
}

/** Her kaynağın kendi günlerini tek bir geniş tabloya birleştirir —
 *  recharts'ın çoklu-çizgi deseni: `{ gun, k12: 1000, k7: 950 }`. Bir
 *  kaynağın o gün noktası yoksa alan hiç yazılmaz (undefined) — recharts
 *  bunu `connectNulls=false` ile zaten kesik çizer. BACKLOG B4 — nokta VAR
 *  ama stokta yoksa `fiyat: null` gelir, AYNI şekilde kesik çizilir. */
export function birlesikVeri(
  seriler: KaynakSerisi[],
): Record<string, number | string | null>[] {
  const gunler = new Set<string>()
  for (const s of seriler) for (const n of s.noktalar) gunler.add(n.gun)

  return Array.from(gunler).sort().map((gun) => {
    const satir: Record<string, number | string | null> = { gun }
    for (const s of seriler) {
      const nokta = s.noktalar.find((n) => n.gun === gun)
      if (nokta) satir[anahtar(s.kaynak_id)] = nokta.fiyat
    }
    return satir
  })
}

export function anahtar(kaynakId: number): string {
  return `k${kaynakId}`
}

/**
 * BACKLOG B3 kabul ölçütü: "kaynak gizlenince y ekseni kalanlara göre
 * ölçekleniyor". Gizli kaynağın hiçbir noktası aralığa katılmaz — ölçek
 * yalnızca GÖRÜNÜR çizgilere göre daralır/genişler. Hiç görünür kaynak
 * kalmazsa null (grafik bileşeni bunu 0-0'a düşürür).
 */
export function gorunurFiyatAraligi(
  seriler: KaynakSerisi[],
  gizliKaynaklar: ReadonlySet<number>,
): { enDusuk: number; enYuksek: number } | null {
  // BACKLOG B4 — stok-yok noktalarının `fiyat: null`i buraya karışırsa
  // `Math.min(...[10, null])` `null`ı 0'a çevirip aralığı bozar; süzülür.
  const fiyatlar = seriler
    .filter((s) => !gizliKaynaklar.has(s.kaynak_id))
    .flatMap((s) => s.noktalar.map((n) => n.fiyat))
    .filter((f): f is number => f != null)
  if (fiyatlar.length === 0) return null
  return { enDusuk: Math.min(...fiyatlar), enYuksek: Math.max(...fiyatlar) }
}

/**
 * Grafikteki "en ucuz" (kalın çizgi) kaynağı: her serinin SON noktasına
 * bakılır — son nokta stokta değilse ya da fiyatı yoksa o kaynak aday
 * DEĞİLDİR (eski fiyatı geçerli sayılmaz). Tanım `kaynakDurumu.ts`teki tek
 * tanımdır (tablo rozetiyle aynı): yalnızca stokta olan ve fiyatı olan
 * kaynaklar arasında en ucuz; tek kaynakta yok.
 */
export function enUcuzKaynakId(seriler: KaynakSerisi[]): number | null {
  return enUcuzAdayiSec(
    seriler.map((s) => {
      const son = s.noktalar[s.noktalar.length - 1]
      return { id: s.kaynak_id, fiyat: son?.fiyat ?? null, stokta: son?.stokta ?? false }
    }),
  )
}

