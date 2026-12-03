/**
 * Sorgu anahtarları tek yerde — yazım hatası kaynaklı "neden tazelenmiyor"
 * hatalarının en yaygın sebebi dağınık anahtar dizileridir.
 *
 * `kancalar.ts`'ten AYRI dosya: mutasyon → geçersiz kılınacak anahtarlar
 * eşlemesi (`yardimcilar/gecersizKilma.ts`) saf mantık olarak test
 * edilebilsin diye. O dosya `kancalar.ts`'i import etseydi döngüsel
 * bağımlılık kurulurdu (kancalar → yardımcı → kancalar). `kancalar.ts`
 * bunu yeniden dışa aktarıyor; mevcut importlar değişmedi.
 */
import type { UyariTuru } from './tipler'

export const anahtar = {
  ben: ['ben'] as const,
  yapilandirma: ['yapilandirma'] as const,
  sistemOzeti: ['sistem-ozeti'] as const,
  izlemeler: ['izlemeler'] as const,
  izleme: (id: number) => ['izleme', id] as const,
  /** Önek: TÜM ürün detay sorguları. `izlemeler` (liste) ile KARIŞMAZ:
   *  TanStack önek eşleşmesi dizi ELEMANI bazlıdır, dizge öneki değil. */
  izlemeHepsi: ['izleme'] as const,
  /** F1 — elle sorgu ANAHTARIN PARÇASI: aynı sorgu yinelenince önbellekten
   *  gelir, yeni istek atılmaz. `null` = sunucunun seçtiği sorgu. */
  kaynakOnerileri: (id: number, sorgu: string | null) =>
    ['kaynak-onerileri', id, sorgu] as const,
  kivilcimlar: ['kivilcimlar'] as const,
  kivilcimlarGunle: (gun: number) => ['kivilcimlar', gun] as const,
  firsatlar: ['firsatlar'] as const,
  setler: ['setler'] as const,
  setGecmis: (id: number) => ['set-gecmis', id] as const,
  /** Önek: TÜM setlerin geçmiş sorguları (TanStack Query önek eşleşmesi). */
  setGecmisHepsi: ['set-gecmis'] as const,
  /**
   * B3 — `setler` ÖNEKİNİN ALTINDA, bilinçli: tablo üyelik, hedef ve fiyat
   * değişince bayatlar; bunların hepsi zaten `anahtar.setler`i geçersiz
   * kılıyor (bkz. `gecersizKilma.ts`, set mutasyonları). Önek eşleşmesi
   * sayesinde ayrı bir geçersiz kılma listesi tutmak gerekmez.
   */
  setKarsilastirma: (id: number) => ['setler', 'karsilastir', id] as const,
  // BACKLOG G2 — `tur`/`watchId` de anahtara girer: aksi hâlde süzgeç
  // değişince önbellek eskisini gösterir (bu dosyanın kendi kuralı, üstteki
  // yorum).
  uyarilar: (sadeceOkunmamis: boolean, tur: UyariTuru[] | null, watchId: number | null) =>
    ['uyarilar', sadeceOkunmamis, tur, watchId] as const,
  /** Önek: süzgecinden bağımsız TÜM bildirim listeleri. */
  uyarilarHepsi: ['uyarilar'] as const,
  uyariSayisi: ['uyari-sayisi'] as const,
}

export type SorguAnahtari = readonly unknown[]
