import type { Kaynak } from '../api/tipler'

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

/** Tipte olmayan (bilinmeyen) bir durum kodu için gösterilecek metin. */
export const BILINMEYEN_DURUM_METNI = 'bilinmeyen durum'

/** Durum kodunun insan cümlesi — sunucu yeni/bilinmeyen bir kod gönderirse
 *  eskiden rozet metinsiz kalıyordu; varsayılan metne düşer. */
export function kaynakDurumMetni(durum: string): string {
  // `hasOwnProperty`: `toString` gibi prototip adları "bilinen" sayılmasın.
  return Object.prototype.hasOwnProperty.call(DURUM_METNI, durum)
    ? DURUM_METNI[durum as Kaynak['durum']]
    : BILINMEYEN_DURUM_METNI
}

/** Fiyatsız sonuç için metin (B3 karşılaştırma tablosu). CLI'daki
 *  `cli.py::_durum_metni` ile hizalı: "OK" bir fiyatsızlık SEBEBİ değildir
 *  (kaynak okunuyor ama gösterilecek fiyat yok, ör. fiyatsızken kilitlenmiş
 *  izleme) — ham "okunuyor" fiyatın yerine yazılırsa satır yanlış okunur. */
export function fiyatYokMetni(kod: string | null): string {
  if (kod === null || kod === 'OK') return 'fiyat bilinmiyor'
  return kaynakDurumMetni(kod)
}

/** "En ucuz" adayı: bir kaynağın ŞU ANKİ durumu (tablo ve grafik aynı biçime
 *  çevirir). */
export interface EnUcuzAdayi {
  id: number
  fiyat: number | null
  /** Şu an alınabilir mi (okunuyor ve stokta). */
  stokta: boolean
}

/**
 * TEK "en ucuz" tanımı (kaynak tablosu rozeti ve grafikteki kalın çizgi bunu
 * paylaşır): yalnızca STOKTA olan ve fiyatı bilinen kaynaklar arasında en
 * düşük fiyatlı olanın id'si. Stokta olmayan / okunamayan bir kaynağın ESKİ
 * fiyatı "en ucuz" işaretlenirse kullanıcı satın alamayacağı bir mağazaya
 * yönlenir — `setler.py::ozet()`teki "eksik fiyatla hedefte deme" ilkesiyle
 * aynı gerekçe. Tek kaynak varsa karşılaştıracak bir şey yoktur: rozet yok
 * (null).
 */
export function enUcuzAdayiSec(adaylar: EnUcuzAdayi[]): number | null {
  if (adaylar.length < 2) return null
  let en: { id: number; fiyat: number } | null = null
  for (const a of adaylar) {
    if (!a.stokta || a.fiyat == null) continue
    if (en === null || a.fiyat < en.fiyat) en = { id: a.id, fiyat: a.fiyat }
  }
  return en?.id ?? null
}

/** Tablo için: kaynak "stokta" sayılması durumun `OK` olmasıdır (STOKTA_YOK,
 *  ENGELLİ, ölü, hata → alınamaz). */
export function enUcuzKaynak(
  kaynaklar: Pick<Kaynak, 'id' | 'durum' | 'son_fiyat'>[],
): number | null {
  return enUcuzAdayiSec(
    kaynaklar.map((k) => ({ id: k.id, fiyat: k.son_fiyat, stokta: k.durum === 'OK' })),
  )
}
