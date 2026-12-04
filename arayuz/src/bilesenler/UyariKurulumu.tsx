import { useRef, useState } from 'react'

import { useIzlemeGuncelle } from '../api/kancalar'
import type { Izleme, UrunOzet } from '../api/tipler'
import { tl } from '../yardimcilar/bicim'
import { hataMesaji } from '../yardimcilar/hataDurumu'
import {
  formBaslangici,
  formdanTaslak,
  ozetCumlesi,
  taslaktanPatchGovdesi,
  YENIDEN_KUR_SECENEKLERI,
  yuzdeOnizlemesi,
  type UyariFormu,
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

  const [form, setForm] = useState<UyariFormu>(() => formBaslangici(izleme))
  // Kullanıcı formu kayıttan bu yana düzenledi mi? Düzenlemediyse sorgu
  // yeniden çekildiğinde (başka yerden değişiklik, kayıt sonrası tazeleme)
  // form yeni değerlere güncellenir; düzenlediyse yazdığı EZİLMEZ.
  const [kirli, setKirli] = useState(false)
  const [dogrulamaHatasi, setDogrulamaHatasi] = useState<string | null>(null)
  const [ekDogrulamaHatasi, setEkDogrulamaHatasi] = useState<string | null>(null)

  // Sunucu değerleri değişince formu eşitle — "props'tan türetilmiş durum"
  // kalıbı (render sırasında, efekt değil: efektle yapmak bir kare bayat
  // değer gösterip ikinci render tetiklerdi).
  const kaynakAnahtari =
    `${izleme.hedef_fiyat}|${izleme.dusus_yuzdesi}|${izleme.yeniden_kur_gun}|${izleme.ek_maliyet}`
  const [sonKaynak, setSonKaynak] = useState(kaynakAnahtari)
  if (kaynakAnahtari !== sonKaynak) {
    setSonKaynak(kaynakAnahtari)
    if (!kirli) setForm(formBaslangici(izleme))
  }

  // Kayıt UÇUŞTAYKEN yapılan düzenlemeyi ayırt eder. Eskiden `onSuccess`
  // koşulsuz `kirli=false` yapıyordu: kullanıcı Kaydet'e basıp yanıt gelmeden
  // kutuyu kaldırırsa form "temiz" sayılıyor, ardından gelen tazeleme
  // kullanıcının son düzenlemesini eski değerle eziyordu.
  const duzenlemeSayaci = useRef(0)

  function degistir(parca: Partial<UyariFormu>) {
    duzenlemeSayaci.current += 1
    setForm((f) => ({ ...f, ...parca }))
    setKirli(true)
    setDogrulamaHatasi(null)
    setEkDogrulamaHatasi(null)
  }

  const { hedefAcik, hedefMetin, yuzdeAcik, yuzdeMetin, yenidenKurGun, ekMaliyetMetin } = form
  // T4 — "geçmiş yetersizken yüzde seçeneği pasif": eşik sunucuda.
  const yuzdeMumkunMu = urun.yuzde_uyarisi_kullanilabilir
  const { taslak, kaydedilecek, hata, ekHata } = formdanTaslak(form, yuzdeMumkunMu)
  const onizleme = yuzdeOnizlemesi(urun.medyan90, taslak.yuzde)
  const ozet = ozetCumlesi(taslak, urun.medyan90)

  function kaydet(e: React.FormEvent) {
    e.preventDefault()
    if (hata || ekHata) {
      setDogrulamaHatasi(hata)
      setEkDogrulamaHatasi(ekHata)
      return
    }
    const gonderilen = duzenlemeSayaci.current
    // `kaydedilecek`: geçmiş kısayken kilitli yüzde alanı kayıtlı değerini
    // korur (`taslak` yalnızca özet/önizleme için etkin kuralı anlatır).
    guncelle.mutate(taslaktanPatchGovdesi(kaydedilecek), {
      onSuccess: () => {
        if (duzenlemeSayaci.current === gonderilen) setKirli(false)
      },
    })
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
            onChange={(e) => degistir({ hedefAcik: e.target.checked })}
            className="mt-0.5 h-4 w-4 rounded-sm border-slate-300 dark:border-slate-700"
          />
          <span className="flex-1">
            <span className="font-medium">Hedef fiyat</span>
            {hedefAcik && (
              <>
                {/* `step="0.01"`: varsayılan adım 1 kuruşlu değeri (1299.90)
                    geçersiz sayıp formu göndertmiyordu. */}
                <input
                  id="hedef-fiyat"
                  type="number"
                  min="1"
                  step="0.01"
                  inputMode="decimal"
                  aria-label="Hedef fiyat (₺)"
                  aria-invalid={dogrulamaHatasi != null}
                  aria-describedby={dogrulamaHatasi ? 'hedef-fiyat-hata' : undefined}
                  value={hedefMetin}
                  onChange={(e) => degistir({ hedefMetin: e.target.value })}
                  placeholder="örn. 45000"
                  className="mt-1 block w-full rounded-md border border-slate-300 px-3 py-1.5
                             text-sm dark:border-slate-700 dark:bg-slate-950"
                />
                {/* Sunucu tarafı davranış (servisler/izleme.py::guncelle):
                    hedef GERÇEKTEN değişince susturma kalkar — kullanıcı
                    yeni eşikten bildirim bekliyor, eski eşiğin dedup kaydı
                    yeni eşiği susturmamalı. */}
                {dogrulamaHatasi && (
                  <p id="hedef-fiyat-hata" role="alert"
                     className="mt-1 text-xs text-red-600 dark:text-red-400">
                    {dogrulamaHatasi}
                  </p>
                )}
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
            onChange={(e) => degistir({ yuzdeAcik: e.target.checked })}
            className="mt-0.5 h-4 w-4 rounded-sm border-slate-300 dark:border-slate-700"
          />
          <span className="flex-1">
            <span className="font-medium">Yüzde düşüş</span>
            {!yuzdeMumkunMu && (
              <p className="mt-0.5 text-xs text-slate-500">
                {urun.yuzde_uyarisi_kalan_gun != null
                  ? `Yeterli geçmiş birikince kullanılabilir (~${
                      urun.yuzde_uyarisi_kalan_gun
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
                    min="1"
                    max="90"
                    step="1"
                    inputMode="numeric"
                    aria-label="Yüzde düşüş (%)"
                    value={yuzdeMetin}
                    onChange={(e) => degistir({ yuzdeMetin: e.target.value })}
                    placeholder="örn. 15"
                    className="w-24 rounded-md border border-slate-300 px-3 py-1.5 text-sm
                               dark:border-slate-700 dark:bg-slate-950"
                  />
                  <span className="text-slate-500">%</span>
                </div>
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

        {/* F5 — isteğe bağlı ek maliyet. `min` YOK, bilerek: tarayıcının
            kendi doğrulaması 0'ı sessiz bir balonla durdururdu; hedefteki
            gibi kendi mesajımız gösterilir (`formdanTaslak`). */}
        <div className="text-sm">
          <label htmlFor="ek-maliyet" className="font-medium">
            Ek maliyet (kargo vb.)
          </label>{' '}
          <span className="text-xs text-slate-500">isteğe bağlı</span>
          <div className="mt-1 flex items-center gap-1.5">
            <input
              id="ek-maliyet"
              type="number"
              step="0.01"
              inputMode="decimal"
              aria-invalid={ekDogrulamaHatasi != null}
              aria-describedby={ekDogrulamaHatasi ? 'ek-maliyet-hata' : undefined}
              value={ekMaliyetMetin}
              onChange={(e) => degistir({ ekMaliyetMetin: e.target.value })}
              placeholder="örn. 250"
              className="w-32 rounded-md border border-slate-300 px-3 py-1.5 text-sm
                         dark:border-slate-700 dark:bg-slate-950"
            />
            <span className="text-slate-500">₺</span>
          </div>
          {ekDogrulamaHatasi && (
            <p id="ek-maliyet-hata" role="alert"
               className="mt-1 text-xs text-red-600 dark:text-red-400">
              {ekDogrulamaHatasi}
            </p>
          )}
          <p className="mt-1 text-xs text-slate-500">
            Hedef, acil fiyat ve set bütçesi ürün fiyatı + bu tutarla
            karşılaştırılır. Boş bırakırsan kaldırılır.
          </p>
        </div>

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
            onChange={(e) => degistir({ yenidenKurGun: Number(e.target.value) })}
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

        <button
          disabled={guncelle.isPending}
          className="rounded-md bg-slate-900 px-3 py-2 text-sm text-white
                     disabled:opacity-50 dark:bg-white dark:text-slate-900"
        >
          {guncelle.isPending ? '…' : 'Kaydet'}
        </button>

        {/* Bu bileşenin KENDİ mutasyon örneği — sayfadaki hata kutusu
            (IzlemeDetay) başka bir örneğe bakıyor, buradaki hata/başarı
            eskiden hiç görünmüyordu. */}
        {guncelle.isError && (
          <p role="alert" className="text-sm text-red-600 dark:text-red-400">
            Kaydedilemedi: {hataMesaji(guncelle.error)}
          </p>
        )}
        {guncelle.isSuccess && !kirli && (
          <p role="status" className="text-sm text-emerald-700 dark:text-emerald-400">
            ✓ Kaydedildi
          </p>
        )}
      </form>
    </div>
  )
}
