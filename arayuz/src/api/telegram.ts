/**
 * Telegram bağlama — genişletilmiş yanıt tipi ve SAF yardımcılar.
 *
 * Tip burada, `tipler.ts`'de DEĞİL: o dosya başka bir iş kaleminin sahipliğinde
 * ve bu yanıt yalnızca Ayarlar'daki bağlama panelinde kullanılıyor.
 *
 * Mantık bileşenden ayrıldı ki zamanlayıcı/yoklama kuralları React
 * olmadan test edilebilsin (geri sayım biçimi, yoklamanın ne zaman
 * DURACAĞI, elle gönderilecek metin).
 */
import { api } from './istemci'

/** `POST /api/auth/telegram/baglanti` yanıtı.
 *
 *  `kod` ve `kalan_sn` sonradan eklendi; eski bir sunucu onları
 *  göndermeyebilir — bu yüzden isteğe bağlı ve aşağıdaki yardımcılar
 *  yokluklarında makul bir değere düşer. */
export interface TelegramBaglamaYaniti {
  baglanti: string
  gecerlilik_dk: number
  kod?: string
  kalan_sn?: number
}

export async function telegramBaglantiUret(): Promise<TelegramBaglamaYaniti> {
  // Mevcut istemci çağrısı aynı ucu vuruyor; dönen JSON ek alanları da
  // taşıyor, yalnızca tipi dar. Burada genişletiyoruz.
  return (await api.telegramBaglanti()) as TelegramBaglamaYaniti
}

/** Yoklama aralığı: bot mesajı işler işlemez ekran "bağlandı"ya dönsün,
 *  ama sunucuyu saniyede bir yormayalım. */
export const YOKLAMA_MS = 3000

/** Deep-link yükü. Sunucu `kod` gönderiyorsa o; göndermiyorsa (eski sunucu)
 *  bağlantının `start=` parametresinden çıkarılır. */
export function baglamaKodu(y: Pick<TelegramBaglamaYaniti, 'baglanti' | 'kod'>): string {
  if (y.kod) return y.kod
  try {
    return new URL(y.baglanti).searchParams.get('start') ?? ''
  } catch {
    return y.baglanti.split('start=')[1] ?? ''
  }
}

/** Bot sohbetine elle yapıştırılacak metin.
 *
 *  NEDEN GEREKLİ: Telegram `?start=` yükünü YALNIZCA "Başlat" düğmesine
 *  basıldığında gönderir. Botu daha önce başlatmış kullanıcıda o düğme
 *  çıkmaz; bağlantı sohbeti açar ama hiçbir şey göndermez. Aynı mesajı
 *  elle göndermek her durumda çalışır. */
export function startMetni(kod: string): string {
  return `/start ${kod}`
}

/** Sunucunun bildirdiği toplam kalan ömür (sn). `kalan_sn` yoksa toplam
 *  geçerlilik süresi varsayılır. */
export function baslangicKalanSn(y: Pick<TelegramBaglamaYaniti, 'gecerlilik_dk' | 'kalan_sn'>): number {
  return typeof y.kalan_sn === 'number' ? y.kalan_sn : y.gecerlilik_dk * 60
}

/** Yanıt alındıktan sonra geçen süreye göre kalan saniye (0'ın altına inmez).
 *
 *  Sunucu KALAN süreyi gönderiyor, mutlak bitiş zamanını değil: istemci
 *  saati kaymış olsa bile geri sayım doğru kalır — yalnızca yerel olarak
 *  geçen süreyi (iki `Date.now()` farkı) kullanıyoruz. */
export function kalanSaniye(baslangicSn: number, alindiMs: number, simdiMs: number): number {
  const gecen = Math.floor((simdiMs - alindiMs) / 1000)
  return Math.max(0, baslangicSn - Math.max(0, gecen))
}

/** "9:41" biçimi (dakika:saniye, saniye iki haneli). */
export function sureBicim(sn: number): string {
  const s = Math.max(0, Math.floor(sn))
  const dk = Math.floor(s / 60)
  const kalan = s % 60
  return `${dk}:${String(kalan).padStart(2, '0')}`
}

/** Yoklama yalnızca panel açık, kod hâlâ geçerli ve hesap henüz bağlı
 *  değilken sürer. Bağlanınca, süre dolunca ya da panel kapanınca
 *  (bileşen söküldüğünde sorgu gözlemcisi de gider) durur. */
export function yoklamaSurmeli(durum: {
  panelAcik: boolean
  bagli: boolean
  kalanSn: number
}): boolean {
  return durum.panelAcik && !durum.bagli && durum.kalanSn > 0
}

/** Panoya kopyala. Önce Clipboard API; o yoksa (güvenli olmayan bağlam,
 *  eski tarayıcı) ya da reddedilirse gizli bir textarea ile
 *  `execCommand('copy')` denenir. Başarıyı döndürür — arayüz başarısızlıkta
 *  kullanıcıya "elle seç" der. */
export async function panoyaKopyala(metin: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(metin)
      return true
    }
  } catch {
    // aşağıdaki yedek yola düş
  }
  try {
    const alan = document.createElement('textarea')
    alan.value = metin
    alan.setAttribute('readonly', '')
    alan.style.position = 'fixed'
    alan.style.opacity = '0'
    document.body.appendChild(alan)
    alan.select()
    const ok = typeof document.execCommand === 'function' && document.execCommand('copy')
    document.body.removeChild(alan)
    return ok
  } catch {
    return false
  }
}
