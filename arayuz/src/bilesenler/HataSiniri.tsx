import { Component, type ErrorInfo, type ReactNode } from 'react'

import {
  PARCA_YENILEME_ANAHTARI,
  parcaIcinYenilensinMi,
  parcaYuklemeHatasiMi,
} from '../yardimcilar/hataDurumu'

/**
 * Kök hata sınırı. React'te render hatasını yakalamanın TEK yolu sınıf
 * bileşeni (`getDerivedStateFromError`) — kancası yok.
 *
 * Sınır yokken yakalanmamış tek bir render hatası (ör. sunucudan gelen
 * beklenmedik bir değer) tüm ağacı söküp BEMBEYAZ bir sayfa bırakıyordu.
 *
 * Lazy parça hatası ayrı ele alınır: yeni sürüm yayınlandıktan sonra eski
 * sekme artık var olmayan bir parçayı istiyor; çözüm sayfayı yenilemek.
 * Bu, sessionStorage'daki zaman damgasıyla BİR KEZ otomatik yapılır —
 * yenilemeden sonra da yüklenemiyorsa döngüye girmek yerine hata ekranı.
 */
interface Durum {
  // Ayrı bayrak: `throw null` gibi değersiz bir fırlatma da yakalanmış sayılsın.
  hataVar: boolean
  yenileniyor: boolean
}

export default class HataSiniri extends Component<{ children: ReactNode }, Durum> {
  state: Durum = { hataVar: false, yenileniyor: false }

  static getDerivedStateFromError(): Partial<Durum> {
    return { hataVar: true }
  }

  componentDidCatch(hata: unknown, bilgi: ErrorInfo) {
    console.error('Yakalanmamış arayüz hatası', hata, bilgi.componentStack)
    if (!parcaYuklemeHatasiMi(hata)) return

    let kayitli: string | null = null
    try {
      kayitli = sessionStorage.getItem(PARCA_YENILEME_ANAHTARI)
    } catch {
      // Depolama kapalı: bayrak tutulamıyorsa otomatik yenileme de yok —
      // döngü riskini almaktansa hata ekranında kal.
      return
    }
    if (!parcaIcinYenilensinMi(kayitli, Date.now())) return
    try {
      sessionStorage.setItem(PARCA_YENILEME_ANAHTARI, String(Date.now()))
    } catch {
      return
    }
    this.setState({ yenileniyor: true })
    window.location.reload()
  }

  render() {
    if (!this.state.hataVar) return this.props.children

    if (this.state.yenileniyor) {
      return (
        <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
          Yeni sürüm yükleniyor…
        </div>
      )
    }

    return (
      <div role="alert" className="flex min-h-screen items-center justify-center px-4">
        <div className="max-w-sm text-center">
          <h1 className="text-lg font-semibold">Bir şeyler ters gitti</h1>
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
            Sayfa beklenmedik bir hatayla karşılaştı. Yenilemek çoğu zaman
            sorunu çözer.
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="mt-4 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white
                       dark:bg-white dark:text-slate-900"
          >
            Sayfayı yenile
          </button>
        </div>
      </div>
    )
  }
}
