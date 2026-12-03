/**
 * TanStack Query kancaları — sunucu durumu.
 *
 * Neden Redux/Zustand yok: bu uygulamada durumun neredeyse tamamı SUNUCU
 * durumu (izlemeler, fiyatlar, uyarılar). Sunucu durumunu global store'a
 * kopyalamak, önbellek geçersizleştirme ve bayatlık problemini elle çözmek
 * demektir — TanStack Query bunun için var. Gerçek istemci durumu (form
 * alanları, açık modal) bileşen içinde `useState` ile kalır.
 */
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type UseQueryResult,
} from '@tanstack/react-query'

import {
  izlemeEkleAnahtarlari,
  izlemeGuncelleAnahtarlari,
  izlemeSilAnahtarlari,
  kaynakEkleAnahtarlari,
  kaynakSaglikOnaylaAnahtarlari,
} from '../yardimcilar/gecersizKilma'
import { benYenidenDenensinMi } from '../yardimcilar/hataDurumu'
import { anahtar, type SorguAnahtari } from './anahtarlar'
import { api } from './istemci'
import type {
  AldimGirdi,
  Izleme,
  IzlemeDetay,
  IzlemeEkleGirdi,
  IzlemeGuncelleGirdi,
  KmSet,
  Kullanici,
  SetGecmisNoktasi,
  SetGuncelleGirdi,
  SetKarsilastirma,
  SistemOzeti,
  SistemYapilandirmasi,
  UyariTuru,
} from './tipler'

// Sorgu anahtarları `anahtarlar.ts`'e taşındı (gerekçe orada); mevcut
// `import { anahtar } from '../api/kancalar'` çağrıları bozulmasın diye
// buradan yeniden dışa aktarılıyor.
export { anahtar }

/** Bir mutasyonun etkilediği sorguları geçersiz kılar — liste saf eşlemeden
 *  (`yardimcilar/gecersizKilma.ts`) gelir. */
function gecersizKil(qc: QueryClient, anahtarlar: SorguAnahtari[]) {
  for (const queryKey of anahtarlar) void qc.invalidateQueries({ queryKey })
}

export function useBen(): UseQueryResult<Kullanici> {
  return useQuery({
    queryKey: anahtar.ben,
    queryFn: api.ben,
    // 401 tekrar denenmez — oturum yok demektir. AMA geçici hatalar (502,
    // ağ kopması) 2 kez daha denenir: eskiden `retry: false` + App'teki
    // `isError` dalı, yenileme anında tek bir 502'de geçerli çereze rağmen
    // kullanıcıyı giriş ekranına atıyordu.
    retry: benYenidenDenensinMi,
    staleTime: 5 * 60_000,
  })
}

/**
 * Kurulum bilgisi (ör. e-posta gönderimi açık mı). Süreç ömrü boyunca
 * değişmeyen bir yapılandırma: bir kez çekilir, yeniden çekilmez. Hata ya
 * da yükleme sırasında `data` yok → çağıranlar bugünkü metni gösterir;
 * not yalnızca sunucu "kapalı" dediğinde çıkar.
 */
export function useYapilandirma(): UseQueryResult<SistemYapilandirmasi> {
  return useQuery({
    queryKey: anahtar.yapilandirma,
    queryFn: api.yapilandirma,
    staleTime: Infinity,
  })
}

/**
 * B1 — panelin üstündeki tazelik satırı. Hata yeniden DENENMEZ: satır
 * yardımcı bilgi, uç okunamazsa hiç görünmez (panel bozulmaz).
 */
export function useSistemOzeti(): UseQueryResult<SistemOzeti> {
  return useQuery({
    queryKey: anahtar.sistemOzeti,
    queryFn: api.sistemOzeti,
    retry: false,
    staleTime: 60_000,
  })
}

export function useIzlemeler(): UseQueryResult<Izleme[]> {
  return useQuery({ queryKey: anahtar.izlemeler, queryFn: api.izlemeler })
}

/**
 * Kart başına minik grafik verisi (BACKLOG A5/A8) — AYRI ve GECİKMELİ
 * yüklenir: `IzlemeKarti` bu kancayı KENDİ İÇİNDE çağırır, `useIzlemeler()`
 * ile YARIŞMAZ, kart onsuz da tam görünür (bkz. Kivilcim.tsx'in yer
 * ayıran boş durumu).
 *
 * 35 kartın HER BİRİ bu kancayı çağırsa bile TEK bir HTTP isteği gider —
 * TanStack Query aynı `queryKey` için istekleri TEKİLLEŞTİRİR ve sonucu
 * tüm çağıranlara dağıtır. Bu, backend'in kendi garantisiyle (A5: tek SQL
 * sorgusu) aynı ilkenin istemci tarafındaki karşılığı.
 */
export function useKivilcimlar(): UseQueryResult<Record<string, number[]>> {
  return useQuery({
    queryKey: anahtar.kivilcimlar,
    queryFn: () => api.kivilcimlar(),
    // Fiyat geçmişi dakikalar içinde değişmez; panel her odaklanmada bu
    // isteği tekrarlamasın.
    staleTime: 5 * 60_000,
  })
}

/**
 * BACKLOG C4 — "Son 30 günde en büyük düşüş" kutucuğu. `useKivilcimlar()`in
 * (varsayılan 90 gün) AYNI DEĞİL: farklı `queryKey`, dolayısıyla TanStack
 * Query bunu 35 kartın paylaştığı istekle TEKİLLEŞTİRMEZ, kendi tek başına
 * gider — kutucuk sayfa başına bir kez göründüğü için bu kabul edilebilir.
 */
export function useKivilcimlar30Gun(): UseQueryResult<Record<string, number[]>> {
  return useQuery({
    queryKey: anahtar.kivilcimlarGunle(30),
    queryFn: () => api.kivilcimlar(30),
    staleTime: 5 * 60_000,
  })
}

/** BACKLOG D2 — Fırsatlar sayfası. */
export function useFirsatlar(): UseQueryResult<Izleme[]> {
  return useQuery({ queryKey: anahtar.firsatlar, queryFn: api.firsatlar })
}

export function useIzleme(id: number): UseQueryResult<IzlemeDetay> {
  return useQuery({
    queryKey: anahtar.izleme(id),
    queryFn: () => api.izleme(id),
    enabled: Number.isFinite(id),
  })
}

export function useSetler(): UseQueryResult<KmSet[]> {
  return useQuery({ queryKey: anahtar.setler, queryFn: api.setler })
}

export function useSetGecmis(id: number): UseQueryResult<SetGecmisNoktasi[]> {
  return useQuery({
    queryKey: anahtar.setGecmis(id),
    queryFn: () => api.setGecmis(id),
    enabled: Number.isFinite(id),
  })
}

/** B3 — karşılaştırma tablosu. Yalnızca bölüm açılınca monte edilen
 *  `SetKarsilastirmaBolumu` çağırır: kapalı kartlar istek atmaz. */
export function useSetKarsilastirma(id: number): UseQueryResult<SetKarsilastirma> {
  return useQuery({
    queryKey: anahtar.setKarsilastirma(id),
    queryFn: () => api.setKarsilastir(id),
    enabled: Number.isFinite(id),
  })
}

/** Sayfa boyutu — sunucudaki üst sınırla (100) uyumlu kalmalı. */
export const UYARI_SAYFA = 50

/**
 * Bildirimler SAYFALI çekilir.
 *
 * Eskiden tek istekle ilk 50 kayıt geliyordu ve daha eskisine ulaşmanın
 * hiçbir yolu yoktu — liste sessizce kesiliyordu.
 */
export function useUyarilar({
  sadeceOkunmamis = false, tur = null, watchId = null,
}: {
  sadeceOkunmamis?: boolean
  tur?: UyariTuru[] | null
  watchId?: number | null
} = {}) {
  return useInfiniteQuery({
    queryKey: anahtar.uyarilar(sadeceOkunmamis, tur, watchId),
    queryFn: ({ pageParam }) =>
      api.uyarilar({ sadeceOkunmamis, tur, watchId, offset: pageParam as number, limit: UYARI_SAYFA }),
    initialPageParam: 0,
    // Dolu sayfa geldiyse devamı olabilir; eksik sayfa son sayfadır.
    getNextPageParam: (sonSayfa, tumSayfalar) =>
      sonSayfa.length < UYARI_SAYFA ? undefined : tumSayfalar.length * UYARI_SAYFA,
  })
}

export function useOkunmamisSayisi() {
  return useQuery({
    queryKey: anahtar.uyariSayisi,
    queryFn: api.okunmamisSayisi,
    // Zil rozeti arka planda tazelensin; 60 sn yeterli, sunucuyu yormaz.
    refetchInterval: 60_000,
  })
}

// ── Mutasyonlar ────────────────────────────────────────────────

export function useIzlemeEkle() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (girdi: IzlemeEkleGirdi) => api.izlemeEkle(girdi),
    onSuccess: () => gecersizKil(qc, izlemeEkleAnahtarlari()),
  })
}

export function useIzlemeGuncelle(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (girdi: IzlemeGuncelleGirdi) => api.izlemeGuncelle(id, girdi),
    onSuccess: (_veri, girdi) => gecersizKil(qc, izlemeGuncelleAnahtarlari(id, girdi)),
  })
}

/** E1 — kilit izlemenin kendisini, listedeki rozeti ve set toplamını
 *  (ödenen fiyatla girer; geçmiş grafiği de) değiştirir. Karşılaştırma
 *  tablosu `setler` önekinin altında, onunla birlikte tazelenir. */
function alimAnahtarlari(id: number): SorguAnahtari[] {
  return [anahtar.izleme(id), anahtar.izlemeler, anahtar.setler, anahtar.setGecmisHepsi]
}

/**
 * `gecersizKil`in BEKLEYEN hâli — yalnızca Aldım/Vazgeç için. `onSuccess`
 * bu sözü döndürünce mutasyon yeniden çekme bitene kadar `isPending` kalır:
 * aksi hâlde detay yeniden gelene kadar `izleme.kilitli` eski değerde
 * kalıyor, "Aldım" düğmesi bir an geri görünüyor ve basılırsa yeni kilidin
 * ödenen fiyatı sessizce değişiyordu. Ortak `gecersizKil` değişmez: öbür
 * kancalar beklemez.
 */
function gecersizKilVeBekle(qc: QueryClient, anahtarlar: SorguAnahtari[]) {
  return Promise.all(anahtarlar.map((queryKey) => qc.invalidateQueries({ queryKey })))
}

export function useAldim(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (girdi: AldimGirdi) => api.aldim(id, girdi),
    onSuccess: () => gecersizKilVeBekle(qc, alimAnahtarlari(id)),
  })
}

export function useVazgec(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.vazgec(id),
    onSuccess: () => gecersizKilVeBekle(qc, alimAnahtarlari(id)),
  })
}

export function useIzlemeSil() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.izlemeSil(id),
    // Bildirim listesinin de tazelenme gerekçesi (BACKLOG G3) eşlemede.
    onSuccess: () => gecersizKil(qc, izlemeSilAnahtarlari()),
  })
}

/**
 * Toplayıcıda aynı ürünü satan başka mağazaları arar.
 *
 * Kapalı başlar (`etkin: false`) — arama YAVAŞ (~1-8 sn, gerekirse gerçek
 * tarayıcı açılıyor) ve dış siteye yük bindiriyor. Sayfa her açıldığında
 * kendiliğinden çalışması kabul edilemez; kullanıcı açıkça istemeli.
 * Varsayılan (`sorgu: null`) anahtar `KaynakTablosu`nun `refetch()`iyle
 * paylaşılır; F1'in elle sorgusu ayrı anahtardır (`anahtar.kaynakOnerileri`).
 */
export function useKaynakOnerileri(
  id: number,
  { sorgu = null, etkin = false }: { sorgu?: string | null; etkin?: boolean } = {},
) {
  return useQuery({
    queryKey: anahtar.kaynakOnerileri(id, sorgu),
    queryFn: () => api.kaynakOnerileri(id, sorgu),
    // F1 — `etkin` yalnızca kullanıcı bir aramayı tetikleyince doğru olur
    // (bkz. KaynakOnerileri.tsx); sayfa açılışında istek gitmez.
    enabled: etkin,
    // Aday listesi kısa ömürlü olmalı: fiyatlar ve listeler değişiyor.
    staleTime: 5 * 60 * 1000,
    retry: false,
  })
}

/** Kullanıcının SEÇTİĞİ adayı ürüne kaynak olarak bağlar. */
export function useKaynakEkle(id: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (url: string) => api.kaynakEkle(id, url),
    onSuccess: () => gecersizKil(qc, kaynakEkleAnahtarlari(id)),
  })
}

/** F7 — kaynağın sağlık işaretini kaldırır ("Kontrol ettim"). */
export function useKaynakSaglikOnayla(izlemeId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (kaynakId: number) => api.kaynakSaglikOnayla(izlemeId, kaynakId),
    onSuccess: () => gecersizKil(qc, kaynakSaglikOnaylaAnahtarlari(izlemeId)),
  })
}

export function useSetOlustur() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ ad, butce, sablon }: { ad: string; butce?: number | null; sablon?: string | null }) =>
      api.setOlustur(ad, butce, sablon),
    onSuccess: () => void qc.invalidateQueries({ queryKey: anahtar.setler }),
  })
}

export function useSetGuncelle() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, girdi }: { id: number; girdi: SetGuncelleGirdi }) =>
      api.setGuncelle(id, girdi),
    onSuccess: () => void qc.invalidateQueries({ queryKey: anahtar.setler }),
  })
}

export function useSetSil() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.setSil(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: anahtar.setler })
      void qc.invalidateQueries({ queryKey: anahtar.izlemeler })
    },
  })
}

export function useSetUyeEkle() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ setId, idler }: { setId: number; idler: number[] }) =>
      api.setUyeEkle(setId, idler),
    onSuccess: (_veri, { setId }) => {
      void qc.invalidateQueries({ queryKey: anahtar.setler })
      // İzleme listesi de tazelenir: kartlarda üyelik rozeti gösteriliyor.
      void qc.invalidateQueries({ queryKey: anahtar.izlemeler })
      // BACKLOG F2: üye eklenince geçmiş grafiği de yeniden hesaplanmalı.
      void qc.invalidateQueries({ queryKey: anahtar.setGecmis(setId) })
    },
  })
}

export function useSetUyeCikar() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ setId, izlemeId }: { setId: number; izlemeId: number }) =>
      api.setUyeCikar(setId, izlemeId),
    onSuccess: (_veri, { setId }) => {
      void qc.invalidateQueries({ queryKey: anahtar.setler })
      void qc.invalidateQueries({ queryKey: anahtar.izlemeler })
      void qc.invalidateQueries({ queryKey: anahtar.setGecmis(setId) })
    },
  })
}

export function useUyariOkundu() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.uyariOkundu(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: anahtar.uyarilarHepsi })
      void qc.invalidateQueries({ queryKey: anahtar.uyariSayisi })
    },
  })
}

export function useHepsiOkundu() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: api.hepsiOkundu,
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: anahtar.uyarilarHepsi })
      void qc.invalidateQueries({ queryKey: anahtar.uyariSayisi })
    },
  })
}
