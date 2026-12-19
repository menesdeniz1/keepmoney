import type { Kaynak, OkumaDurumu, UrunOzet } from '../api/tipler'

/**
 * BACKLOG F3 — kaynaklar sadece host adıyla listeleniyordu, okunamama
 * SEBEBİ hiç görünmüyordu. Worker'ın yazdığı ham durum kodları
 * (`keepmoney/worker.py::kaynak_oku`) burada tek yerden insan cümlesine
 * çevrilir.
 *
 * STOKTA_YOK teknik olarak BAŞARILI bir okumadır (worker.py: "sayfa sağlam,
 * ürünün o an fiyatı yok") ama kullanıcı için sonuç aynı: bu mağazadan şu an
 * alamıyor. Tabloda "okunamayan" sebepleriyle aynı sütunda görünmesi doğru.
 */
export const DURUM_METNI: Record<Kaynak['durum'], string> = {
  OK: 'okunuyor',
  ENGELLI: 'bot duvarı',
  OLU: 'ölü link',
  HATA: 'okuma hatası',
  BEKLEMEDE: 'bekliyor',
  STOKTA_YOK: 'stokta yok',
}

/**
 * En ucuz kaynağın id'si — yalnızca ŞU AN okunabilen (durum OK), fiyatı
 * bilinen kaynaklar arasından. STOKTA_YOK ya da ENGELLİ bir kaynağın eski
 * fiyatı "en ucuz" işaretlenirse kullanıcı satın alamayacağı bir mağazaya
 * yönlenir — bu, `setler.py::ozet()`teki "eksik fiyatla hedefte deme"
 * ilkesiyle aynı gerekçe.
 */
export function enUcuzKaynak(
  kaynaklar: Pick<Kaynak, 'id' | 'durum' | 'son_fiyat'>[],
): number | null {
  const okunabilir = kaynaklar.filter((k) => k.durum === 'OK' && k.son_fiyat != null)
  if (okunabilir.length === 0) return null
  return okunabilir.reduce((en, k) => (k.son_fiyat! < en.son_fiyat! ? k : en)).id
}

// ── Okuma durumu: "NEDEN okunamıyor?" ─────────────────────────────
//
// Kart ve liste eskiden yalnızca "—"/"bilinmiyor" gösteriyordu; sebep
// sayfanın EN ALTINDAKİ kaynak tablosunda tek kelimelik rozetteydi.
// Kullanıcı "bozuk mu, bekliyor mu, ben mi bir şey yapmalıyım?" sorusunu
// cevapsız buluyordu. Aşağıdaki sözlük cümlelerin TEK kaynağı — kart,
// tablo, detay bandı ve kaynak tablosu buradan okur; aynı durum iki yerde
// iki farklı cümleyle anlatılmasın.

/** Rozet / kısa etiket. Bilinmeyen kod olduğu gibi gösterilir. */
const OKUMA_KISA: Record<string, string> = {
  OK: 'okunuyor',
  ILK_OKUMA: 'ilk okuma',
  DOGRULANIYOR: 'doğrulanıyor',
  ENGELLI: 'bot duvarı',
  OLU: 'ölü link',
  HATA: 'okuma hatası',
  STOKTA_YOK: 'stokta yok',
}

export function okumaKisaEtiket(durum: OkumaDurumu): string {
  return OKUMA_KISA[durum] ?? durum
}

/**
 * İnsan cümlesi — "ne oluyor + kullanıcı ne yapabilir". OK için `null`:
 * sorun yoksa açıklama satırı hiç çizilmez. Bilinmeyen kodda da `null`
 * (kısa etiket yeterli; uydurma bir açıklama yanıltır).
 *
 * HATA'da sayı yalnızca ≥2 iken yazılır: "1 kez üst üste" anlamsız, tek
 * başarısızlık zaten geçici olabilir.
 */
export function okumaAciklamasi(durum: OkumaDurumu | null | undefined, hataSerisi = 0): string | null {
  switch (durum) {
    case 'ILK_OKUMA':
      return 'İlk fiyat okunuyor… (≈1 dk)'
    case 'DOGRULANIYOR':
      return 'Fiyat değişti, ikinci okumayla doğrulanıyor'
    case 'ENGELLI':
      return 'Mağaza bot korumasıyla engelledi; yeniden denenecek — akakçe gibi başka bir kaynak eklemek işe yarar'
    case 'OLU':
      return 'Sayfa kaldırılmış; linki değiştir ya da başka mağaza ekle'
    case 'HATA':
      return hataSerisi >= 2
        ? `Sayfada fiyat bulunamadı (${hataSerisi} kez üst üste)`
        : 'Sayfada fiyat bulunamadı'
    case 'STOKTA_YOK':
      return 'Stokta yok'
    default:
      return null
  }
}

/** Renk tonu — stil sınıfları bileşenlerde değil burada, ki kart, tablo ve
 *  bant aynı durumu aynı renkle göstersin. */
export type OkumaTonu = 'iyi' | 'bekliyor' | 'uyari' | 'hata' | 'notr'

export function okumaTonu(durum: OkumaDurumu | null | undefined): OkumaTonu {
  switch (durum) {
    case 'OK':
      return 'iyi'
    case 'ILK_OKUMA':
    case 'DOGRULANIYOR':
      return 'bekliyor'
    case 'HATA':
      return 'uyari'
    case 'ENGELLI':
    case 'OLU':
      return 'hata'
    default:
      return 'notr'
  }
}

/** Rozet (arka planlı küçük etiket). */
export const TON_ROZET: Record<OkumaTonu, string> = {
  iyi: 'bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-300',
  bekliyor: 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300',
  uyari: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300',
  hata: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300',
  notr: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400',
}

/** Düz metin satırı (kart / tablo). */
export const TON_METIN: Record<OkumaTonu, string> = {
  iyi: 'text-green-700 dark:text-green-400',
  bekliyor: 'text-sky-700 dark:text-sky-400',
  uyari: 'text-amber-700 dark:text-amber-400',
  hata: 'text-red-700 dark:text-red-400',
  notr: 'text-slate-500 dark:text-slate-400',
}

/** Detay sayfasının üst bandı. */
export const TON_BANT: Record<OkumaTonu, string> = {
  iyi: 'border-green-200 bg-green-50 text-green-800 dark:border-green-900 dark:bg-green-950/40 dark:text-green-300',
  bekliyor: 'border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-300',
  uyari: 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300',
  hata: 'border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300',
  notr: 'border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300',
}

/** Bu durumlarda "Başka mağazada ara" önerilir: ürünü bu kaynaktan okumak
 *  şu an mümkün değil ve beklemek tek başına çözmeyebilir. */
export function baskaKaynakOnerilirMi(durum: OkumaDurumu | null | undefined): boolean {
  return durum === 'ENGELLI' || durum === 'OLU' || durum === 'HATA'
}

/**
 * Kaynağın okuma durumu. Yeni API `okuma_durumu`nu verir; eski API'de
 * yalnızca ham `durum` var — BEKLEMEDE'yi sözleşmenin kuralıyla böleriz:
 * hiç kontrol edilmediyse ILK_OKUMA, edildiyse DOGRULANIYOR.
 */
export function kaynakOkumaDurumu(
  k: Pick<Kaynak, 'durum' | 'son_kontrol' | 'okuma_durumu'>,
): OkumaDurumu {
  if (k.okuma_durumu) return k.okuma_durumu
  if (k.durum === 'BEKLEMEDE') return k.son_kontrol == null ? 'ILK_OKUMA' : 'DOGRULANIYOR'
  return k.durum
}

/**
 * Ürünün okuma durumu. `okuma_durumu` alanı HİÇ yoksa (eski API) tek
 * güvenilir çıkarım: fiyat yok VE hiç kontrol edilmedi → ILK_OKUMA. Diğer
 * her şeyde `null` → bileşenler eski davranışa ("—") döner; ürün
 * seviyesinde sebep uydurmayız.
 */
export function urunOkumaDurumu(
  urun: Pick<UrunOzet, 'okuma_durumu' | 'guncel_fiyat' | 'son_kontrol'>,
): OkumaDurumu | null {
  if (urun.okuma_durumu !== undefined) return urun.okuma_durumu
  if (urun.guncel_fiyat == null && urun.son_kontrol == null) return 'ILK_OKUMA'
  return null
}

/** Fiyat "birazdan gelecek" mi — kartta "—" yerine yükleniyor göstergesi ve
 *  listede kısa aralıklı yoklama için. */
export function okumaBekleniyor(
  urun: Pick<UrunOzet, 'okuma_durumu' | 'guncel_fiyat' | 'son_kontrol'>,
): boolean {
  const d = urunOkumaDurumu(urun)
  return d === 'ILK_OKUMA' || d === 'DOGRULANIYOR'
}
