/**
 * Hangi mutasyon hangi sorgu anahtarlarını geçersiz kılar — saf eşleme.
 *
 * NEDEN AYRI: eskiden her kanca kendi `invalidateQueries` listesini satır
 * içinde tutuyordu ve iki eksik birikmişti: (1) izleme ekleme/güncelleme/
 * silme ve kaynak ekleme Fırsatlar listesini tazelemiyordu — silinen ürün
 * Fırsatlar'da `staleTime` (60 sn) boyunca görünmeye devam ediyordu;
 * (2) izlemenin set üyeliği detay sayfasından değişince set geçmişi
 * grafiği eski üyelerle kalıyordu. Liste burada tek yerde ve test altında.
 *
 * T1 — `anahtar.sistemOzeti` panelin hesap özeti kutusunu (izlenen, hedefte,
 * liste toplamı) besler; izlemeyi, fiyatını ya da kilidini değiştiren her
 * mutasyon onu da geçersiz kılar. Set ve kaynak sağlığı mutasyonları hesap
 * özetine dokunmaz.
 */
import { anahtar, type SorguAnahtari } from '../api/anahtarlar'
import type { IzlemeGuncelleGirdi } from '../api/tipler'

export function izlemeEkleAnahtarlari(): SorguAnahtari[] {
  return [anahtar.izlemeler, anahtar.setler, anahtar.firsatlar, anahtar.sistemOzeti]
}

export function izlemeGuncelleAnahtarlari(
  id: number,
  girdi: IzlemeGuncelleGirdi,
): SorguAnahtari[] {
  const liste: SorguAnahtari[] = [
    anahtar.izleme(id),
    anahtar.izlemeler,
    anahtar.setler,
    anahtar.firsatlar,
    // T1 — duraklat, hedef, ek maliyet, kilit: hesap özeti değişir.
    anahtar.sistemOzeti,
  ]
  // Hangi setlerden çıkıp hangilerine girdiğini kanca bilmiyor (eski
  // üyelik elinde yok) — bu yüzden TÜM set geçmişleri önekle geçersiz
  // kılınır. Yalnızca AÇIK olan geçmiş sorgusu yeniden çekilir, diğerleri
  // yalnızca bayat işaretlenir; maliyeti düşük.
  if (girdi.set_idler !== undefined) liste.push(anahtar.setGecmisHepsi)
  return liste
}

/** E1 — kilit izlemenin kendisini, listedeki rozeti ve set toplamını
 *  (ödenen fiyatla girer; geçmiş grafiği de) değiştirir. Karşılaştırma
 *  tablosu `setler` önekinin altında, onunla birlikte tazelenir. Aldım/
 *  Vazgeç kancaları bu listeyi BEKLEYEREK geçersiz kılar (`kancalar.ts`). */
export function alimAnahtarlari(id: number): SorguAnahtari[] {
  return [
    anahtar.izleme(id),
    anahtar.izlemeler,
    anahtar.setler,
    anahtar.setGecmisHepsi,
    // T1 — alınmış izleme liste toplamından çıkar (ya da geri girer).
    anahtar.sistemOzeti,
  ]
}

export function izlemeSilAnahtarlari(): SorguAnahtari[] {
  return [
    anahtar.izlemeler,
    anahtar.setler,
    anahtar.firsatlar,
    // Silinen izleme ait olduğu setlerden de düşer — toplam değişir.
    anahtar.setGecmisHepsi,
    // BACKLOG G3 — Bildirimler'den "Takipten çıkar" da bu kancayı
    // kullanır: izleme gidince `Alert.watch_id` `SET NULL` olur (bkz.
    // models.py), bildirim satırındaki eylem düğmeleri (Ürüne git/
    // Mağazaya git/Sustur) tazelenmezse eskiden var olan izlemeye
    // işaret etmeye devam eder.
    anahtar.uyarilarHepsi,
    // T1 — izlenen sayısı ve liste toplamı.
    anahtar.sistemOzeti,
  ]
}

// ── Set mutasyonları ────────────────────────────────────────────
// Üyelik değişince etkilenen her yer: set listesi, kartlardaki üyelik rozeti
// (izleme listesi) ve ürün DETAYI — detaydaki onay kutuları `set_idler`i
// oradan okuyor. Hangi ürünlerin üyeliği değiştiği çoğu zaman bilinmediğinden
// (silmede hiç bilinmez) TÜM detay sorguları önekle bayatlatılır.

export function setOlusturAnahtarlari(): SorguAnahtari[] {
  return [anahtar.setler]
}

export function setGuncelleAnahtarlari(): SorguAnahtari[] {
  return [anahtar.setler]
}

export function setSilAnahtarlari(): SorguAnahtari[] {
  return [
    anahtar.setler,
    anahtar.izlemeler,
    anahtar.izlemeHepsi,
    // Silinen setin geçmişi artık yok; kalan setlerinki de bayatlar.
    anahtar.setGecmisHepsi,
  ]
}

export function setUyeEkleAnahtarlari(setId: number): SorguAnahtari[] {
  return [
    anahtar.setler,
    // İzleme listesi de tazelenir: kartlarda üyelik rozeti gösteriliyor.
    anahtar.izlemeler,
    anahtar.izlemeHepsi,
    // BACKLOG F2: üye eklenince geçmiş grafiği de yeniden hesaplanmalı.
    anahtar.setGecmis(setId),
  ]
}

export function setUyeCikarAnahtarlari(setId: number): SorguAnahtari[] {
  return [
    anahtar.setler,
    anahtar.izlemeler,
    anahtar.izlemeHepsi,
    anahtar.setGecmis(setId),
  ]
}

export function kaynakEkleAnahtarlari(id: number): SorguAnahtari[] {
  return [anahtar.izleme(id), anahtar.izlemeler, anahtar.firsatlar, anahtar.sistemOzeti]
}

// F7 — işaret yalnızca detay sayfasında gösteriliyor; fiyat ve liste
// değişmez.
export function kaynakSaglikOnaylaAnahtarlari(id: number): SorguAnahtari[] {
  return [anahtar.izleme(id)]
}
