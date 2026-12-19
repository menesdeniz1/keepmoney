/**
 * Site sağlığı — `GET /api/sistem/domainler`.
 *
 * Kullanıcının "bu ürünün fiyatı neden güncellenmiyor?" sorusunun cevabı
 * çoğu zaman mağazanın kendisinde: site bizi engelliyor ya da sayfa yapısı
 * değişmiş. Bunu göstermek destek sorusunu kendiliğinden cevaplar.
 */
import { useQuery, type UseQueryResult } from '@tanstack/react-query'

import { ApiHatasi, OTURUM_BITTI } from './istemci'

export interface DomainSagligi {
  domain: string
  basarili: number
  basarisiz: number
  son_durum: string | null
  son_kontrol: string | null
  basari_orani: number
}

export const sistemAnahtar = {
  domainler: ['sistem-domainler'] as const,
}

/**
 * `istemci.ts`'deki `istek` dışa aktarılmıyor ve o dosya başka bir iş
 * kaleminin sahipliğinde; bu yüzden AYNI sözleşmeyle (aynı `/api` kökü,
 * httpOnly çerez için `credentials: 'include'`, 401'de oturum olayı,
 * FastAPI `detail` mesajı) küçük bir GET burada tekrarlanıyor.
 * `istek` dışa aktarılırsa bu fonksiyon ona devredilmeli.
 */
async function getir<T>(yol: string): Promise<T> {
  const yanit = await fetch(`/api${yol}`, { credentials: 'include' })
  if (!yanit.ok) {
    if (yanit.status === 401) window.dispatchEvent(new CustomEvent(OTURUM_BITTI))
    const veri = await yanit.json().catch(() => ({}))
    const ayrinti = (veri as { detail?: unknown }).detail
    throw new ApiHatasi(
      typeof ayrinti === 'string' ? ayrinti : `İstek başarısız (${yanit.status})`,
      yanit.status,
    )
  }
  return (await yanit.json()) as T
}

export const domainSagligiGetir = () => getir<DomainSagligi[]>('/sistem/domainler')

export function useDomainSagligi(): UseQueryResult<DomainSagligi[]> {
  return useQuery({
    queryKey: sistemAnahtar.domainler,
    queryFn: domainSagligiGetir,
    // Sayaçlar her tarama turunda (dakikalar) değişir; Ayarlar'a her
    // girişte yeniden çekmeye gerek yok.
    staleTime: 2 * 60_000,
  })
}

export type BasariSeviyesi = 'iyi' | 'orta' | 'kotu' | 'bilinmiyor'

/** Başarı oranı rengi. Hiç deneme yoksa oran 0 gelir ama bu "kötü" değil
 *  "veri yok"tur — kırmızı göstermek yanlış alarm olurdu. */
export function basariSeviyesi(d: Pick<DomainSagligi, 'basarili' | 'basarisiz' | 'basari_orani'>): BasariSeviyesi {
  if ((d.basarili ?? 0) + (d.basarisiz ?? 0) === 0) return 'bilinmiyor'
  if (d.basari_orani >= 90) return 'iyi'
  if (d.basari_orani >= 60) return 'orta'
  return 'kotu'
}

/** Worker `son_durum`a "OK" ya da sonucu BÜYÜK HARFLE yazıyor
 *  (ENGELLI, HATA, OLU, STOKTA_YOK...). Bilinmeyen değer olduğu gibi gösterilir. */
const DURUM_ETIKETI: Record<string, string> = {
  OK: 'Okunuyor',
  ENGELLI: 'Engelliyor',
  HATA: 'Hata',
  OLU: 'Sayfa yok',
  STOKTA_YOK: 'Stokta yok',
}

export function sonDurumEtiketi(durum: string | null | undefined): string {
  if (!durum) return '—'
  return DURUM_ETIKETI[durum] ?? durum
}

/** Oran gösterimi: Türkçe ondalık virgülü, "%97,5". */
export function oranBicim(oran: number): string {
  const yuvarlak = Math.round(oran * 10) / 10
  return `%${String(yuvarlak).replace('.', ',')}`
}
