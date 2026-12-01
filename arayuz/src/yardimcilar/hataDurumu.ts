/**
 * Hata sınıflandırma — saf mantık. Arayüz HER hatayı aynı şekilde ele
 * alıyordu: oturum kontrolündeki geçici bir 502 "oturum yok" sayılıyor,
 * detay sayfasındaki 500 "İzleme bulunamadı" diye gösteriliyordu. Buradaki
 * fonksiyonlar "bu hata NE demek" sorusunu tek yerde cevaplar.
 */
import { ApiHatasi } from '../api/istemci'

/** Yalnızca sunucunun AÇIKÇA 401 demesi "oturum yok" demektir. Ağ
 *  kopması, 502/503, zaman aşımı oturum hakkında hiçbir şey söylemez. */
export function oturumYokMu(hata: unknown): boolean {
  return hata instanceof ApiHatasi && hata.durum === 401
}

/** Oturum sorgusu (`/auth/ben`) yeniden denensin mi? 401 hiç denenmez;
 *  geçici hatalar (5xx, ağ) en fazla 2 kez daha denenir. */
export function benYenidenDenensinMi(deneme: number, hata: Error): boolean {
  return !oturumYokMu(hata) && deneme < 2
}

export function bulunamadiMi(hata: unknown): boolean {
  return hata instanceof ApiHatasi && hata.durum === 404
}

/** Kullanıcıya gösterilecek kısa açıklama. `fetch` ağ hatasında `TypeError`
 *  fırlatır (ApiHatasi değil) — ham "Failed to fetch" metni yerine
 *  anlaşılır bir cümle gösterilir. 5xx'te sunucunun ham mesajı yerine
 *  genel bir cümle: kullanıcının yapabileceği tek şey tekrar denemek. */
export function hataMesaji(hata: unknown): string {
  if (hata instanceof ApiHatasi) {
    if (hata.durum >= 500) return 'Sunucu şu an yanıt veremiyor.'
    return hata.message
  }
  if (hata instanceof TypeError) return 'Sunucuya ulaşılamadı.'
  return 'Beklenmeyen bir hata oldu.'
}

// ── Lazy parça (chunk) yükleme hatası ──────────────────────────

/**
 * Yeni bir sürüm yayınlanınca eski sekmedeki uygulama artık var olmayan
 * bir parça dosyasını (`FiyatGrafigi-abc123.js`) istemeye çalışır. Tarayıcı
 * başına mesaj farklı: Chrome "Failed to fetch dynamically imported
 * module", Firefox "error loading dynamically imported module", Safari
 * "Importing a module script failed".
 */
export function parcaYuklemeHatasiMi(hata: unknown): boolean {
  if (!(hata instanceof Error)) return false
  if (hata.name === 'ChunkLoadError') return true
  return /dynamically imported module|Importing a module script failed|Loading (CSS )?chunk .* failed/i.test(
    hata.message,
  )
}

export const PARCA_YENILEME_ANAHTARI = 'km:parca-yenilendi'

/** Son otomatik yenilemeden bu kadar süre geçmeden ikinci kez yenilenmez.
 *  Yenilemeden sonra parça HÂLÂ yüklenemiyorsa sorun bayat önbellek
 *  değildir; sonsuz yenileme döngüsü yerine hata ekranı gösterilir. */
export const PARCA_YENILEME_ARALIGI_MS = 60_000

/**
 * Parça hatasında sayfa otomatik yenilensin mi? `kayitli`, sessionStorage'daki
 * son otomatik yenilemenin zaman damgası (ms, dizge). Yalnızca BİR kez:
 * aralık içinde yeniden hata gelirse `false`.
 */
export function parcaIcinYenilensinMi(kayitli: string | null, simdi: number): boolean {
  if (kayitli == null) return true
  const once = Number(kayitli)
  if (!Number.isFinite(once)) return true
  return simdi - once > PARCA_YENILEME_ARALIGI_MS
}

// ── Girişten sonra dönülecek adres ─────────────────────────────

/**
 * Girişsiz açılan korumalı adres (ör. `/izleme/5`) `/giris`'e yönlendirilirken
 * `location.state.geri` içinde taşınır. Buradan yalnızca UYGULAMA İÇİ bir
 * yol kabul edilir: `//kotu.site` gibi protokolsüz adresler ve `/giris`'in
 * kendisi reddedilir (açık yönlendirme / döngü olmasın).
 */
export function girisSonrasiAdres(durum: unknown): string {
  const geri = (durum as { geri?: unknown } | null)?.geri
  if (typeof geri !== 'string') return '/'
  if (!geri.startsWith('/') || geri.startsWith('//') || geri.startsWith('/\\')) return '/'
  if (geri === '/giris' || geri.startsWith('/giris?') || geri.startsWith('/giris#')) return '/'
  return geri
}
