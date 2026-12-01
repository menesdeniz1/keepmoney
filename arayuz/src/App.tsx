import { useEffect } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'

import { OTURUM_BITTI } from './api/istemci'
import { anahtar, useBen } from './api/kancalar'
import Duzen from './bilesenler/Duzen'
import Ayarlar from './sayfalar/Ayarlar'
import EpostaDogrula from './sayfalar/EpostaDogrula'
import Firsatlar from './sayfalar/Firsatlar'
import Gizlilik from './sayfalar/Gizlilik'
import Giris from './sayfalar/Giris'
import Kosullar from './sayfalar/Kosullar'
import ParolaSifirla from './sayfalar/ParolaSifirla'
import IzlemeDetay from './sayfalar/IzlemeDetay'
import Panel from './sayfalar/Panel'
import Setler from './sayfalar/Setler'
import Uyarilar from './sayfalar/Uyarilar'
import { girisSonrasiAdres, oturumYokMu } from './yardimcilar/hataDurumu'

export default function App() {
  const { data: ben, isLoading, isError, error, refetch, isFetching } = useBen()
  const qc = useQueryClient()
  const location = useLocation()

  // Oturum uygulama AÇIKKEN de dolabilir (token 7 gün ömürlü).
  //
  // DİKKAT — burada yalnızca `qc.clear()` çağırmak SONSUZ DÖNGÜ kuruyordu:
  // önbellek temizlenince bağlı bileşenlerin sorguları hemen yeniden
  // çalışıyor, 401 alıyor, olayı yeniden tetikliyor… Ekran "giriş yapılmış"
  // düzeninde kilitlenip arka planda 401 yağdırıyordu.
  //
  // Çözüm: `ben`i AÇIKÇA null yap. Aşağıdaki dal anında giriş ekranına
  // geçer, korumalı sayfalar ve sorguları unmount olur — yeniden çekecek
  // kimse kalmaz, döngü kapanır.
  useEffect(() => {
    const isle = () => {
      qc.clear()
      qc.setQueryData(anahtar.ben, null)
    }
    window.addEventListener(OTURUM_BITTI, isle)
    return () => window.removeEventListener(OTURUM_BITTI, isle)
  }, [qc])

  // Oturum kontrolü tamamlanmadan yönlendirme yapma: aksi halde sayfa
  // yenilendiğinde kullanıcı bir an giriş ekranını görür (flash).
  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Yükleniyor…
      </div>
    )
  }

  // YALNIZCA 401 "oturum yok" demektir. Geçici hata (502, ağ kopması)
  // kullanıcıyı giriş ekranına ATMAZ — eskiden yenileme anındaki tek bir
  // 502, geçerli çereze rağmen `/giris`'e yönlendiriyor ve açılan adres
  // kayboluyordu. Önbellekte `ben` varken arka plan yenilemesinin geçici
  // hatası da oturumu düşürmez.
  const oturumYok = isError && oturumYokMu(error)
  if (isError && !oturumYok && !ben) {
    return (
      <div role="alert" className="flex min-h-screen items-center justify-center px-4">
        <div className="max-w-sm text-center">
          <h1 className="text-lg font-semibold">Sunucuya ulaşılamadı</h1>
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
            Bağlantında ya da sunucuda geçici bir sorun var. Oturumun açık
            kalıyor; birazdan tekrar dene.
          </p>
          <button
            type="button"
            onClick={() => void refetch()}
            disabled={isFetching}
            className="mt-4 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white
                       disabled:opacity-50 dark:bg-white dark:text-slate-900"
          >
            {isFetching ? 'Deneniyor…' : 'Tekrar dene'}
          </button>
        </div>
      </div>
    )
  }

  if (oturumYok || !ben) {
    return (
      <Routes>
        <Route path="/giris" element={<Giris />} />
        {/* Bu iki yol OTURUM İSTEMEZ: kullanıcı zaten giriş yapamadığı için
            buraya geliyor. Giriş duvarının arkasına koymak, parola sıfırlama
            bağlantısını kullanılamaz hâle getirirdi. */}
        <Route path="/parola-sifirla" element={<ParolaSifirla />} />
        <Route path="/eposta-dogrula" element={<EpostaDogrula />} />
        {/* Gizlilik metni GİRİŞ DUVARININ ARKASINDA OLAMAZ: kişi hesap
            açmadan ÖNCE neyin toplandığını okuyabilmeli ve kayıt
            ekranındaki onay bağlantısı buraya gidiyor. */}
        <Route path="/gizlilik" element={<Gizlilik />} />
        <Route path="/kosullar" element={<Kosullar />} />
        {/* Açılmak istenen korumalı adres `state.geri`de taşınır; giriş
            sonrası oraya dönülür (bkz. `girisSonrasiAdres`). */}
        <Route
          path="*"
          element={
            <Navigate
              to="/giris"
              replace
              state={{ geri: `${location.pathname}${location.search}${location.hash}` }}
            />
          }
        />
      </Routes>
    )
  }

  return (
    <Routes>
      <Route element={<Duzen />}>
        <Route index element={<Panel />} />
        <Route path="/firsatlar" element={<Firsatlar />} />
        <Route path="/izleme/:id" element={<IzlemeDetay />} />
        <Route path="/setler" element={<Setler />} />
        <Route path="/uyarilar" element={<Uyarilar />} />
        <Route path="/ayarlar" element={<Ayarlar />} />
      </Route>
      <Route path="/eposta-dogrula" element={<EpostaDogrula />} />
      <Route path="/parola-sifirla" element={<ParolaSifirla />} />
      <Route path="/gizlilik" element={<Gizlilik />} />
      <Route path="/kosullar" element={<Kosullar />} />
      {/* Giriş tamamlanınca bu dal ile Giris'in kendi `navigate`'i yarışır;
          ikisi de AYNI adrese gider, hangisi önce çalışırsa çalışsın. */}
      <Route
        path="/giris"
        element={<Navigate to={girisSonrasiAdres(location.state)} replace />}
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
