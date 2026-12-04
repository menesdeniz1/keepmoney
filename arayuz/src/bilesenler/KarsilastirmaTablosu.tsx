import { Link } from 'react-router-dom'

import type { KarsilastirmaSatiri } from '../api/tipler'
import { EK_MALIYET_ACIKLAMASI, tl } from '../yardimcilar/bicim'
import { hedefeUzaklikMetni, ikinciSaticiNotu, ondalik } from '../yardimcilar/karsilastirma'
import { kaynakDurumMetni } from '../yardimcilar/kaynakDurumu'
import FiyatYasi from './FiyatYasi'
import SinyalRozeti from './SinyalRozeti'

/**
 * B3 — set adaylarının karşılaştırma tablosu (CLI `karsilastir` ile aynı
 * bilgi). Saf bileşen: veriyi `SetKarsilastirmaBolumu` çeker. HİÇBİR ALAN
 * BURADA HESAPLANMAZ — fark, uzaklık, fiyat yaşı ve sıra sunucudan
 * (`servisler/setler.py::karsilastir`); burada yalnızca biçimlenir.
 *
 * Taşma: tablo kendi kabında yatay kayar (`overflow-x-auto`), sayfa
 * kaymaz — 390 px'te uçtan uca test bunu ölçer (`test_e2e_arayuz.py`).
 */

const TH = 'px-2 py-1.5 text-left font-medium'
const TD = 'px-2 py-2 align-top'

export default function KarsilastirmaTablosu({ satirlar }: { satirlar: KarsilastirmaSatiri[] }) {
  if (satirlar.length === 0) {
    return <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">Üye yok.</p>
  }
  return (
    <div
      className="mt-3 max-w-full overflow-x-auto rounded-md border border-slate-100
                 dark:border-slate-800"
      // Kayan bölge klavyeyle de kaydırılabilsin (Tab ile odaklanıp oklar).
      tabIndex={0}
      role="region"
      aria-label="Karşılaştırma tablosu"
      data-testid="karsilastirma-tablosu"
    >
      <table className="w-full min-w-[640px] text-sm">
        <thead className="bg-slate-50 text-xs text-slate-500 dark:bg-slate-800/50
                          dark:text-slate-400">
          <tr>
            <th scope="col" className={TH}>Ürün</th>
            <th scope="col" className={`${TH} text-right`}>Fiyat</th>
            <th scope="col" className={TH}>Satıcı</th>
            <th scope="col" className={TH}>Hedef</th>
            <th scope="col" className={TH}>Puan</th>
            <th scope="col" className={TH}>Sinyal</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
          {satirlar.map((r) => {
            const not = ikinciSaticiNotu(r.ikinci_fark_yuzde)
            // F3 — hedefte/eski kararı sunucudan; bileşen yalnızca biçimler.
            const uzaklik = hedefeUzaklikMetni(r)
            return (
              <tr key={r.izleme_id} data-testid={`karsilastirma-satiri-${r.izleme_id}`}>
                <td className={`${TD} max-w-[16rem]`}>
                  <Link to={`/izleme/${r.izleme_id}`} className="wrap-break-word hover:underline">
                    {r.ad}
                  </Link>
                  {(!r.aktif || r.kilitli) && (
                    <div className="mt-0.5 flex flex-wrap gap-1 text-[11px] text-slate-400">
                      {!r.aktif && <span>duraklatıldı</span>}
                      {r.kilitli && <span>kilitli</span>}
                    </div>
                  )}
                </td>
                <td className={`${TD} text-right`}>
                  {r.fiyat !== null ? (
                    <>
                      <div className="whitespace-nowrap font-mono">{tl(r.fiyat)}</div>
                      <FiyatYasi urun={r} className="block" />
                      {/* F5 — sıra ve hedef uzaklığı bu tutarla (sunucu). */}
                      {!r.kilitli && r.ek_maliyet !== null && r.etkin_fiyat !== null && (
                        <div
                          className="text-[11px] text-slate-500 dark:text-slate-400"
                          title={EK_MALIYET_ACIKLAMASI}
                        >
                          ek maliyet dahil {tl(r.etkin_fiyat)}
                        </div>
                      )}
                      {r.kaynak_durumu !== null && r.kaynak_durumu !== 'OK' && (
                        <div className="text-[11px] text-amber-700 dark:text-amber-400">
                          kaynak: {kaynakDurumMetni(r.kaynak_durumu)}
                        </div>
                      )}
                    </>
                  ) : (
                    <span className="whitespace-nowrap text-xs text-amber-600">
                      {/* T2 — neden metni sunucudan (CLI ve bot ile aynı). */}
                      {r.fiyat_durumu_metni}
                    </span>
                  )}
                </td>
                <td className={`${TD} text-xs`}>
                  {r.satici_sayisi ? (
                    <>
                      <div className="whitespace-nowrap">{r.satici_sayisi} satıcı</div>
                      {not && <div className="text-slate-500 dark:text-slate-400">{not}</div>}
                      {/* F6 — karar sunucuda (`tek_satici_notu`); burada yalnızca gösterim. */}
                      {r.tek_satici_notu && (
                        <div
                          className="text-amber-700 dark:text-amber-400"
                          data-testid={`tek-satici-${r.izleme_id}`}
                        >
                          fiyat tek satıcıya bağlı
                        </div>
                      )}
                    </>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </td>
                <td className={`${TD} text-xs`}>
                  {r.hedef_fiyat !== null ? (
                    <>
                      <div className="whitespace-nowrap font-mono">{tl(r.hedef_fiyat)}</div>
                      {uzaklik && (
                        <div className={r.hedefte
                          ? 'font-medium text-green-600 dark:text-green-400'
                          : r.eski_fiyatla_hedef_alti
                            ? 'text-amber-700 dark:text-amber-400'
                            : 'text-slate-500 dark:text-slate-400'}>
                          {uzaklik}
                        </div>
                      )}
                    </>
                  ) : !r.disarida_metni && (
                    <span className="text-slate-400">—</span>
                  )}
                  {/* T3 / K79 — toplama girmeyen adayda sebep, "hedefte"nin
                      yanında (metin sunucudan; `hedefte` değişmez). */}
                  {r.disarida_metni && (
                    <div className="text-amber-700 dark:text-amber-400">{r.disarida_metni}</div>
                  )}
                </td>
                <td className={`${TD} whitespace-nowrap text-xs`}>
                  {r.puan !== null ? (
                    <>
                      {ondalik(r.puan)}
                      {r.yorum_sayisi ? (
                        <span className="text-slate-500 dark:text-slate-400">
                          {' '}({r.yorum_sayisi} yorum)
                        </span>
                      ) : null}
                    </>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </td>
                <td className={TD}>
                  <SinyalRozeti
                    sinyal={r.sinyal} yuzdelik={r.yuzdelik} gecmisGun={r.gecmis_gun}
                  />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
