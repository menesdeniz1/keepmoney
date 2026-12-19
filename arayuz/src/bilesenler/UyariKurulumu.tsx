import { useEffect, useState } from 'react'

import { useIzlemeGuncelle } from '../api/kancalar'
import type { Izleme, UrunOzet } from '../api/tipler'
import { hedefCokDusukMu, tl, trFiyatCoz } from '../yardimcilar/bicim'
import Onay from './Onay'
import {
  ozetCumlesi,
  taslaktanPatchGovdesi,
  YENIDEN_KUR_SECENEKLERI,
  YENIDEN_KUR_VARSAYILAN,
  YUZDE_ESIGI_GUN,
  yuzdeKullanilabilirMi,
  yuzdeCoz,
  yuzdeOnizlemesi,
  type UyariTaslagi,
} from '../yardimcilar/uyariKurulumu'

/**
 * BACKLOG E3 — "Hedef fiyat" tek kutusunun yerine geçen kurulum paneli.
 *
 * Hedef fiyat ve yüzde düşüş BAĞIMSIZ onay kutuları — İKİSİ BİRDEN
 * açılabilir (bkz. `uyariKurulumu.ts`'in üst yorumu: worker.py'nin
 * öncelik sırası tam da bunun için var). "Dip kırılınca" KAPATILAMAZ
 * bir bilgi satırı — `Watch`te bunu temsil eden sütun yok, worker her
 * zaman uyguluyor.
 */
export default function UyariKurulumu({
  izleme,
  urun,
}: {
  izleme: Izleme
  urun: UrunOzet
}) {
  const guncelle = useIzlemeGuncelle(izleme.id)

  const [hedefAcik, setHedefAcik] = useState(izleme.hedef_fiyat != null)
  const [hedefMetin, setHedefMetin] = useState(
    // Kayıtlı değer de tr-TR yazımıyla açılır: `String(1.234)` = "1.234"
    // kutuya dönünce bin iki yüz otuz dört okunurdu — virgüllü ondalık
    // gidiş-dönüşü bozmaz.
    izleme.hedef_fiyat != null ? String(izleme.hedef_fiyat).replace('.', ',') : '',
  )
  const [yuzdeAcik, setYuzdeAcik] = useState(izleme.dusus_yuzdesi != null)
  const [yuzdeMetin, setYuzdeMetin] = useState(
    izleme.dusus_yuzdesi != null ? String(izleme.dusus_yuzdesi) : '',
  )
  const [yenidenKurGun, setYenidenKurGun] = useState(
    izleme.yeniden_kur_gun ?? YENIDEN_KUR_VARSAYILAN,
  )

  const yuzdeMumkunMu = yuzdeKullanilabilirMi(urun.gecmis_gun)

  // tr-TR: "45.000" = kırk beş bin. Eskiden `Number(metin)` 45 veriyordu
  // (bkz. bicim.ts::trFiyatCoz). Boş kutu = hedefi temizle (eski davranış).
  const hedefCozulen = trFiyatCoz(hedefMetin)
  const hedefHatali = hedefAcik && hedefMetin.trim() !== '' && hedefCozulen == null
  const hedefSayi = hedefAcik ? hedefCozulen : null
  const yuzdeCozulen = yuzdeCoz(yuzdeMetin)
  const yuzdeEtkin = yuzdeAcik && yuzdeMumkunMu
  const yuzdeHatali = yuzdeEtkin && yuzdeCozulen === 'gecersiz'
  const yuzdeSayi = yuzdeEtkin && yuzdeCozulen !== 'gecersiz' ? yuzdeCozulen : null

  // Hedef güncel fiyatın yarısının altındaysa büyük olasılıkla bir sıfır
  // eksik — sormadan kaydetmek, hiç gelmeyecek bir uyarı kurmak demek.
  const [dusukOnay, setDusukOnay] = useState(false)
  // "✓ Kaydedildi" 2 sn görünür: düğme tıklandıktan sonra hiçbir şey
  // değişmiyor gibi görünüyordu, kullanıcı tekrar tekrar basıyordu.
  const [kaydedildi, setKaydedildi] = useState(false)
  useEffect(() => {
    if (!kaydedildi) return
    const t = setTimeout(() => setKaydedildi(false), 2000)
    return () => clearTimeout(t)
  }, [kaydedildi])

  const taslak: UyariTaslagi = {
    hedefFiyat: hedefSayi,
    yuzde: yuzdeSayi,
    yenidenKurGun,
  }
  const onizleme = yuzdeOnizlemesi(urun.medyan90, yuzdeSayi)
  const ozet = ozetCumlesi(taslak, urun.medyan90)

  function gonder() {
    setDusukOnay(false)
    guncelle.mutate(taslaktanPatchGovdesi(taslak), {
      onSuccess: () => setKaydedildi(true),
    })
  }

  function kaydet(e: React.FormEvent) {
    e.preventDefault()
    if (hedefHatali || yuzdeHatali) return
    if (hedefCokDusukMu(hedefSayi, urun.guncel_fiyat)) {
      setDusukOnay(true)
      return
    }
    gonder()
  }

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4
                    dark:border-slate-800 dark:bg-slate-900">
      <h2 className="mb-3 text-sm font-medium">Uyarı kur</h2>

      <form onSubmit={kaydet} className="space-y-3">
        <label className="flex items-start gap-2 text-sm">
          <input
            id="hedef-fiyat-onay"
            type="checkbox"
            checked={hedefAcik}
            onChange={(e) => setHedefAcik(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 dark:border-slate-700"
          />
          <span className="flex-1">
            <span className="font-medium">Hedef fiyat</span>
            {hedefAcik && (
              <>
                {/* `type="text"` + `inputMode="decimal"`: number kutusu
                    "45.000,50"yi geçersiz sayıp değeri SESSİZCE boşaltıyordu;
                    mobilde yine sayısal klavye açılır. */}
                <input
                  id="hedef-fiyat"
                  type="text"
                  inputMode="decimal"
                  autoComplete="off"
                  value={hedefMetin}
                  onChange={(e) => setHedefMetin(e.target.value)}
                  placeholder="örn. 45.000"
                  aria-invalid={hedefHatali || undefined}
                  aria-describedby={hedefHatali ? 'hedef-fiyat-hata' : undefined}
                  className={`mt-1 block w-full rounded-md border px-3 py-1.5 text-sm
                             dark:bg-slate-950 ${
                               hedefHatali
                                 ? 'border-red-400 dark:border-red-700'
                                 : 'border-slate-300 dark:border-slate-700'
                             }`}
                />
                {hedefHatali && (
                  <p id="hedef-fiyat-hata" role="alert" className="mt-1 text-xs text-red-600 dark:text-red-400">
                    Fiyatı anlayamadım — örn. 45.000 ya da 45.000,50 yaz.
                  </p>
                )}
                {hedefSayi != null && hedefMetin.trim() !== String(hedefSayi) && (
                  <p className="mt-1 text-xs text-slate-500">= {tl(hedefSayi)}</p>
                )}
                {/* Sunucu tarafı davranış (servisler/izleme.py::guncelle):
                    hedef GERÇEKTEN değişince susturma kalkar — kullanıcı
                    yeni eşikten bildirim bekliyor, eski eşiğin dedup kaydı
                    yeni eşiği susturmamalı. */}
                <p className="mt-1 text-xs text-slate-500">
                  Hedefi değiştirmek susturmayı kaldırır.
                </p>
              </>
            )}
          </span>
        </label>

        <label
          className={`flex items-start gap-2 text-sm ${!yuzdeMumkunMu ? 'opacity-60' : ''}`}
        >
          <input
            id="yuzde-dususu-onay"
            type="checkbox"
            checked={yuzdeAcik}
            disabled={!yuzdeMumkunMu}
            onChange={(e) => setYuzdeAcik(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-slate-300 dark:border-slate-700"
          />
          <span className="flex-1">
            <span className="font-medium">Yüzde düşüş</span>
            {!yuzdeMumkunMu && (
              <p className="mt-0.5 text-xs text-slate-500">
                {urun.gecmis_gun != null
                  ? `Yeterli geçmiş birikince kullanılabilir (~${
                      YUZDE_ESIGI_GUN - urun.gecmis_gun
                    } gün kaldı).`
                  : 'Yeterli geçmiş birikince kullanılabilir.'}
              </p>
            )}
            {yuzdeMumkunMu && yuzdeAcik && (
              <>
                <div className="mt-1 flex items-center gap-1.5">
                  <input
                    id="yuzde-dususu"
                    type="number"
                    inputMode="numeric"
                    min="1"
                    max="90"
                    step="1"
                    value={yuzdeMetin}
                    aria-invalid={yuzdeHatali || undefined}
                    onChange={(e) => setYuzdeMetin(e.target.value)}
                    placeholder="örn. 15"
                    className="w-24 rounded-md border border-slate-300 px-3 py-1.5 text-sm
                               dark:border-slate-700 dark:bg-slate-950"
                  />
                  <span className="text-slate-500">%</span>
                </div>
                {yuzdeHatali && (
                  <p role="alert" className="mt-1 text-xs text-red-600 dark:text-red-400">
                    1 ile 90 arasında tam sayı gir.
                  </p>
                )}
                {/* Kabul ölçütü: "Önizleme yazarken anlık güncelleniyor" —
                    kaydetmeyi BEKLEMEZ, saf hesap her render'da çalışır. */}
                {onizleme != null && (
                  <p id="yuzde-onizleme" className="mt-1 text-xs text-slate-500">
                    → yaklaşık {tl(onizleme)} ve altı
                  </p>
                )}
              </>
            )}
          </span>
        </label>

        <p className="flex items-start gap-2 text-sm text-slate-500 dark:text-slate-400">
          <span aria-hidden="true">✓</span>
          <span>
            <span className="font-medium text-slate-700 dark:text-slate-300">
              Dip kırılınca
            </span>{' '}
            (her zaman açık) — ürün 90 günün ya da tüm zamanların dibini
            kırınca, yukarıdaki seçimlerden bağımsız haber verilir.
          </span>
        </p>

        <div>
          <label htmlFor="yeniden-kur" className="mb-1 block text-xs text-slate-500">
            Yeniden kurma süresi
          </label>
          <select
            id="yeniden-kur"
            value={yenidenKurGun}
            onChange={(e) => setYenidenKurGun(Number(e.target.value))}
            className="rounded-md border border-slate-300 px-2 py-1.5 text-sm
                       dark:border-slate-700 dark:bg-slate-950"
          >
            {YENIDEN_KUR_SECENEKLERI.map((s) => (
              <option key={s.deger} value={s.deger}>
                {s.etiket}
              </option>
            ))}
          </select>
        </div>

        <p id="uyari-ozet" className="rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600
                      dark:bg-slate-950 dark:text-slate-400">
          {ozet}
        </p>

        <div className="flex items-center gap-2">
          <button
            disabled={guncelle.isPending || hedefHatali || yuzdeHatali}
            className="rounded-md bg-slate-900 px-3 py-2 text-sm text-white
                       disabled:opacity-50 dark:bg-white dark:text-slate-900"
          >
            {guncelle.isPending ? '…' : 'Kaydet'}
          </button>
          {kaydedildi && (
            <span role="status" className="text-sm text-green-600 dark:text-green-400">
              ✓ Kaydedildi
            </span>
          )}
        </div>
      </form>

      <Onay
        acik={dusukOnay}
        baslik="Hedef çok düşük görünüyor"
        aciklama={`Hedef ${tl(hedefSayi)}, güncel fiyatın (${tl(
          urun.guncel_fiyat,
        )}) yarısından az. Bir sıfır eksik olmasın? Yine de kaydedilsin mi?`}
        onayMetni="Yine de kaydet"
        bekliyor={guncelle.isPending}
        onIptal={() => setDusukOnay(false)}
        onOnay={gonder}
      />
    </div>
  )
}
