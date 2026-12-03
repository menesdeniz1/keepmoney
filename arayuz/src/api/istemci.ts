/**
 * Tipli API istemcisi.
 *
 * TOKEN YÖNETİMİ YOK — bilerek. Oturum httpOnly çerezde duruyor (bkz.
 * docs/MIMARI.md K22); JavaScript çerezi ne okuyabilir ne yazabilir. Arayüz
 * token'ı hiçbir yerde SAKLAMAZ: ne localStorage, ne bellek, ne durum.
 * Tek yapmamız gereken `credentials: 'include'`.
 *
 * NOT: `/auth/giris` yanıt gövdesinde de `erisim_tokeni` döner (API
 * istemcileri için), yani yanıtı okuyan kod token'ı bir an görebilir;
 * arayüz bu alanı kullanmaz ve atar. Korunan şey çerezin kendisidir.
 *
 * localStorage'da token tutmak yaygın ama zayıf bir kalıptır: sayfaya sızan
 * herhangi bir üçüncü parti script token'ı okuyup dışarı gönderebilir.
 */
import type {
  AldimGirdi,
  Izleme,
  Kaynak,
  KaynakOnerisi,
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
  Uyari,
  UyariTuru,
  UyelikSonucu,
} from './tipler'

const TABAN = '/api'

/**
 * Oturum düştüğünde yayılan olay.
 *
 * Token 7 gün ömürlü ve uygulama AÇIKKEN de dolabilir. Bu olay olmadan
 * kullanıcı, süresi dolmuş bir oturumla ekranda kırık hata kutuları
 * görüyordu: her sorgu 401 dönüyor ama kimse "oturumun bitti, yeniden gir"
 * demiyordu. Tek yerde yakalanıp uygulamaya haber veriliyor — her çağrı
 * yerine 401 kontrolü serpiştirmek yerine.
 */
export const OTURUM_BITTI = 'km:oturum-bitti'

// Bu uçlarda 401 NORMALDİR, oturum düşmesi anlamına gelmez: `/auth/giris`
// yanlış parolada, `/auth/ben` ise henüz hiç giriş yapılmamışken 401 döner.
const OTURUM_OLAYI_HARIC = ['/auth/giris', '/auth/kayit', '/auth/ben']

export class ApiHatasi extends Error {
  constructor(
    mesaj: string,
    readonly durum: number,
  ) {
    super(mesaj)
    this.name = 'ApiHatasi'
  }
}

/** 422 `detail` dizisinden kullanıcıya gösterilebilir mesaj. Yalnızca
 *  projenin KENDİ (Türkçe) doğrulayıcılarının mesajı gösterilir: pydantic
 *  bunlara "Value error, " öneki koyar, önek atılır. Pydantic'in kendi alan
 *  kısıtı ve EmailStr mesajları İngilizcedir ("Input should be less than…",
 *  "value is not a valid email address…") ve Türkçe arayüze sızmamalı;
 *  onlar için `null` döner (çağıran genel "Girdi geçersiz"e düşer). */
const DEGER_HATASI_ONEKI = 'Value error, '
function ilkDogrulamaMesaji(dizi: unknown[]): string | null {
  for (const oge of dizi) {
    const msg = (oge as { msg?: unknown } | null)?.msg
    if (typeof msg !== 'string' || !msg.startsWith(DEGER_HATASI_ONEKI)) continue
    const temiz = msg.slice(DEGER_HATASI_ONEKI.length).trim()
    if (temiz) return temiz
  }
  return null
}

/** Sunucu parolayı BAYT olarak sınırlıyor (bcrypt 72 baytta keser); tarayıcının
 *  `maxLength`i ise KARAKTER sayar — 40 "ş" = 80 bayt. Gönderimden önce
 *  kontrol edilir; sorun yoksa `null`. Mesaj sunucununkiyle aynıdır. */
export const PAROLA_MAKS_BAYT = 72
export function parolaBaytSorunu(parola: string): string | null {
  if (new TextEncoder().encode(parola).length <= PAROLA_MAKS_BAYT) return null
  return (
    `Parola en fazla ${PAROLA_MAKS_BAYT} bayt olabilir; Türkçe karakterler ` +
    '(ç, ğ, ı, ö, ş, ü) 2 bayt sayılır. Daha kısa bir parola seç.'
  )
}

async function istek<T>(
  yol: string,
  ayar: RequestInit & { gövde?: unknown } = {},
): Promise<T> {
  const { gövde, ...kalan } = ayar
  const yanit = await fetch(`${TABAN}${yol}`, {
    ...kalan,
    credentials: 'include',
    headers: {
      ...(gövde !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...kalan.headers,
    },
    ...(gövde !== undefined ? { body: JSON.stringify(gövde) } : {}),
  })

  if (!yanit.ok) {
    if (yanit.status === 401 && !OTURUM_OLAYI_HARIC.includes(yol)) {
      window.dispatchEvent(new CustomEvent(OTURUM_BITTI))
    }
    // FastAPI hataları {detail: "..."} ya da doğrulama için {detail: [...]}
    const veri = await yanit.json().catch(() => ({}))
    const ayrinti = (veri as { detail?: unknown }).detail
    const mesaj =
      typeof ayrinti === 'string'
        ? ayrinti
        : Array.isArray(ayrinti)
          ? (ilkDogrulamaMesaji(ayrinti) ?? 'Girdi geçersiz')
          : `İstek başarısız (${yanit.status})`
    throw new ApiHatasi(mesaj, yanit.status)
  }

  if (yanit.status === 204) return undefined as T
  return (await yanit.json()) as T
}

// ── Kimlik ──────────────────────────────────────────────────────
export const api = {
  kayit: (eposta: string, parola: string) =>
    istek<Kullanici>('/auth/kayit', { method: 'POST', gövde: { eposta, parola } }),

  giris: (eposta: string, parola: string) =>
    istek<{ erisim_tokeni: string }>('/auth/giris', {
      method: 'POST',
      gövde: { eposta, parola },
    }),

  cikis: () => istek<void>('/auth/cikis', { method: 'POST' }),

  ben: () => istek<Kullanici>('/auth/ben'),

  telegramBaglanti: () =>
    istek<{ baglanti: string; gecerlilik_dk: number }>(
      '/auth/telegram/baglanti',
      { method: 'POST' },
    ),

  telegramKaldir: () => istek<void>('/auth/telegram', { method: 'DELETE' }),

  // ── Hesap yaşam döngüsü ───────────────────────────────────────
  // Sıfırlama isteği HER ZAMAN başarılı döner (hesap sayımı sızmasın diye);
  // arayüz de bu yüzden "gönderildiyse" dilini kullanır.
  parolaSifirlamaIste: (eposta: string) =>
    istek<{ durum: string }>('/auth/parola/sifirlama-iste', {
      method: 'POST',
      gövde: { eposta },
    }),

  parolaSifirla: (token: string, parola: string) =>
    istek<Kullanici>('/auth/parola/sifirla', {
      method: 'POST',
      gövde: { token, parola },
    }),

  epostaDogrula: (token: string) =>
    istek<Kullanici>('/auth/eposta/dogrula', { method: 'POST', gövde: { token } }),

  dogrulamaYenidenGonder: () =>
    istek<{ durum: string }>('/auth/eposta/dogrulama-gonder', { method: 'POST' }),

  hesabiSil: (parola: string) =>
    istek<void>('/auth/hesap', { method: 'DELETE', gövde: { parola } }),

  // Kimliksiz: giriş ekranındaki "parolamı unuttum" akışı da okuyor.
  yapilandirma: () => istek<SistemYapilandirmasi>('/sistem/yapilandirma'),

  /** B1 — panelin üstündeki tazelik satırı. Oturum ister. */
  sistemOzeti: () => istek<SistemOzeti>('/sistem/ozet'),

  // ── İzleme ────────────────────────────────────────────────────
  izlemeler: () => istek<Izleme[]>('/izlemeler'),

  /**
   * BACKLOG A5/A8 — kart başına minik grafik. Dönüş anahtarı İZLEME id'si
   * ama JSON'da (ve JS objesinde) HER ZAMAN DİZGE: `Record<string, ...>`,
   * `Record<number, ...>` DEĞİL — sayısal anahtarlı `Record` TypeScript'te
   * geçerli görünse de çalışma zamanında obje anahtarları zaten dizgeye
   * çevrilir; yanlış tip erişim noktasında yanıltıcı olurdu.
   *
   * `gun` isteğe bağlı: varsayılan (parametresiz) çağrı TÜM kartların ve
   * C1 sıralamasının kullandığı 90 günlük veriyle AYNI queryKey'i paylaşır
   * (kancalar.ts::useKivilcimlar). BACKLOG C4'ün "Son 30 günde en büyük
   * düşüş" kutucuğu bu paylaşılan veriyi KULLANAMAZ — kıvılcım dizisi
   * tarih taşımıyor, 90 günlük diziden "son 30 gün" doğru kesilemez —
   * bu yüzden AYRI bir istekle (kendi queryKey'iyle) `gun=30` istiyor.
   */
  kivilcimlar: (gun?: number) =>
    istek<Record<string, number[]>>(
      `/izlemeler/kivilcimlar${gun !== undefined ? `?gun=${gun}` : ''}`,
    ),

  izleme: (id: number) => istek<IzlemeDetay>(`/izlemeler/${id}`),

  /**
   * BACKLOG D1/D2 — "şu an iyi fiyatta olanlar". Sunucu tarafında
   * varsayılan (`dip,ucuz`) süzgeç zaten uygulanıyor; arayüz henüz bu
   * varsayılanı DEĞİŞTİREN bir kontrol sunmuyor (D2 kapsamında yok) —
   * parametresiz çağrı bilerek yeterli.
   */
  firsatlar: () => istek<Izleme[]>('/firsatlar'),

  izlemeEkle: (girdi: IzlemeEkleGirdi) =>
    istek<Izleme>('/izlemeler', { method: 'POST', gövde: girdi }),

  izlemeGuncelle: (id: number, girdi: IzlemeGuncelleGirdi) =>
    istek<Izleme>(`/izlemeler/${id}`, { method: 'PATCH', gövde: girdi }),

  /** E1 — "Aldım". `fiyat` yoksa sunucu güncel fiyatı kullanır; ikisi de
   *  yoksa 409 ve "ödediğin fiyatı yaz" iletisi. */
  aldim: (id: number, girdi: AldimGirdi = {}) =>
    istek<Izleme>(`/izlemeler/${id}/aldim`, { method: 'POST', gövde: girdi }),

  /** E1 — "Aldım"ı geri alır. */
  vazgec: (id: number) =>
    istek<Izleme>(`/izlemeler/${id}/vazgec`, { method: 'POST' }),

  izlemeSil: (id: number) =>
    istek<void>(`/izlemeler/${id}`, { method: 'DELETE' }),

  // ── Çoklu kaynak ──────────────────────────────────────────────
  // Arama YAVAŞTIR (~1-8 sn): dış siteye çıkıyor, gerekirse gerçek tarayıcı
  // açılıyor. Arayüz bekleme durumu göstermeli.
  /** F1 — `sorgu` verilirse sunucu ürün adı yerine onunla arar (elle
   *  arama); `null` = sunucu seçsin (okunmuş ad ya da linkten türetme). */
  kaynakOnerileri: (id: number, sorgu: string | null = null) =>
    istek<KaynakOnerisi[]>(
      `/izlemeler/${id}/kaynak-onerileri` +
        (sorgu !== null ? `?${new URLSearchParams({ q: sorgu })}` : ''),
    ),

  // Öneri TEK BAŞINA hiçbir şey değiştirmez; kaynak ancak kullanıcı bir
  // adayı seçince eklenir.
  kaynakEkle: (id: number, url: string) =>
    istek<Kaynak>(`/izlemeler/${id}/kaynaklar`, {
      method: 'POST',
      gövde: { url },
    }),

  // F7 — "ürün değişmiş olabilir" / "okuma yöntemi zayıfladı" işaretini
  // kaldırır: şimdiki başlık ve okuma yöntemi referans olur.
  kaynakSaglikOnayla: (izlemeId: number, kaynakId: number) =>
    istek<Kaynak>(`/izlemeler/${izlemeId}/kaynaklar/${kaynakId}/saglik-onayla`, {
      method: 'POST',
    }),

  // ── Set ───────────────────────────────────────────────────────
  setler: () => istek<KmSet[]>('/setler'),

  setOlustur: (ad: string, hedef_butce?: number | null, sablon?: string | null) =>
    istek<KmSet>('/setler', { method: 'POST', gövde: { ad, hedef_butce, sablon } }),

  setGuncelle: (id: number, girdi: SetGuncelleGirdi) =>
    istek<KmSet>(`/setler/${id}`, { method: 'PATCH', gövde: girdi }),

  setSil: (id: number) => istek<void>(`/setler/${id}`, { method: 'DELETE' }),

  /** Sete toplu ürün ekler. Sunucu KISMİ BAŞARI döndürür: eklenenler ve
   *  sebepleriyle atlananlar. */
  setUyeEkle: (setId: number, izleme_idler: number[]) =>
    istek<UyelikSonucu>(`/setler/${setId}/uyeler`,
      { method: 'POST', gövde: { izleme_idler } }),

  setUyeCikar: (setId: number, izlemeId: number) =>
    istek<void>(`/setler/${setId}/uyeler/${izlemeId}`, { method: 'DELETE' }),

  setGecmis: (setId: number) =>
    istek<SetGecmisNoktasi[]>(`/setler/${setId}/gecmis`),

  /** B3 — adaylar yan yana, fiyata göre sıralı (salt-okur). */
  setKarsilastir: (setId: number) =>
    istek<SetKarsilastirma>(`/setler/${setId}/karsilastir`),

  // ── Uyarı ─────────────────────────────────────────────────────
  // BACKLOG G2 — `tur` tekrarlanan parametre olarak gönderilir
  // (`?tur=YUZDE&tur=DIP`): "düşüş" süzgeci iki türü BİRLİKTE ister.
  uyarilar: ({
    sadeceOkunmamis = false, tur = null, watchId = null, offset = 0, limit = 50,
  }: {
    sadeceOkunmamis?: boolean
    tur?: UyariTuru[] | null
    watchId?: number | null
    offset?: number
    limit?: number
  } = {}) => {
    const params = new URLSearchParams()
    params.set('sadece_okunmamis', String(sadeceOkunmamis))
    params.set('offset', String(offset))
    params.set('limit', String(limit))
    for (const t of tur ?? []) params.append('tur', t)
    if (watchId != null) params.set('watch_id', String(watchId))
    return istek<Uyari[]>(`/uyarilar?${params.toString()}`)
  },

  okunmamisSayisi: () => istek<{ okunmamis: number }>('/uyarilar/sayi'),

  uyariOkundu: (id: number) =>
    istek<void>(`/uyarilar/${id}/okundu`, { method: 'POST' }),

  hepsiOkundu: () =>
    istek<{ isaretlenen: number }>('/uyarilar/hepsi-okundu', { method: 'POST' }),
}

/**
 * CSV dışa aktarma adresleri (BACKLOG H1).
 *
 * `api` nesnesinin İÇİNDE DEĞİL: oradaki her şey `fetch` yapıp JSON
 * çözüyor, bunlar ise tarayıcının kendi indirmesine verilen ADRESLER —
 * hiç `fetch` edilmiyorlar (bkz. `bilesenler/CsvIndir.tsx`, düz `<a>`
 * tercihinin gerekçesi orada). Yine de `TABAN` buradan geliyor ki API
 * kökü değişirse tek yerden değişsin.
 */
/**
 * KVKK veri dışa aktarma adresi. `csvAdresleri` ile aynı gerekçe: bu bir
 * `fetch` hedefi değil, tarayıcının kendi indirmesine verilen adres.
 */
export const verilerimAdresi = () => `${TABAN}/auth/verilerim`

export const csvAdresleri = {
  liste: () => `${TABAN}/izlemeler.csv`,
  gecmis: (izlemeId: number) => `${TABAN}/izlemeler/${izlemeId}/gecmis.csv`,
}
