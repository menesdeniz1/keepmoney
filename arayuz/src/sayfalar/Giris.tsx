import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'

import { api, parolaBaytSorunu } from '../api/istemci'
import { anahtar, useYapilandirma } from '../api/kancalar'
import EpostaKapaliNotu from '../bilesenler/EpostaKapaliNotu'
import { girisSonrasiAdres, hataMesaji } from '../yardimcilar/hataDurumu'

type Kip = 'giris' | 'kayit' | 'unuttum'

export default function Giris() {
  const [kip, setKip] = useState<Kip>('giris')
  const [eposta, setEposta] = useState('')
  const [parola, setParola] = useState('')
  const [hata, setHata] = useState<string | null>(null)
  const [bilgi, setBilgi] = useState<string | null>(null)
  const [bekliyor, setBekliyor] = useState(false)
  const [onay, setOnay] = useState(false)
  // Sıfırlama isteği başarıyla döndü mü? Notun gösterilip gösterilmeyeceği
  // RENDER anında yapılandırmaya bakılarak karar verilir: istek, yapılandırma
  // sorgusu bitmeden dönebilir.
  const [sifirlamaIstendi, setSifirlamaIstendi] = useState(false)
  const { data: yapilandirma } = useYapilandirma()
  // Yalnızca sunucu açıkça "kapalı" derse: sorgu düşmüşse bugünkü metin kalır.
  const epostaKapali = yapilandirma?.eposta_gonderimi === false
  const sifirlamaNotu = sifirlamaIstendi && epostaKapali
  const navigate = useNavigate()
  const location = useLocation()
  const qc = useQueryClient()

  const kayitMi = kip === 'kayit'
  const unuttumMu = kip === 'unuttum'

  function kipDegistir(yeni: Kip) {
    setKip(yeni)
    setHata(null)
    setBilgi(null)
    setSifirlamaIstendi(false)
    // Onay her kip değişiminde SIFIRLANIR: "giriş"ten "kayıt"a geçen
    // kullanıcı kutuyu bir daha görmeden hesap açmış olmasın.
    setOnay(false)
  }

  async function gonder(e: React.FormEvent) {
    e.preventDefault()
    setHata(null)
    setBilgi(null)
    setSifirlamaIstendi(false)
    // Sunucu parolayı BAYT olarak sınırlar, `maxLength` karakter sayar
    // (40 "ş" = 80 bayt): istek atmadan, sunucunun mesajıyla uyumlu uyar.
    // Yalnızca kayıtta: girişte eski, uzun parola zaten var olamaz.
    if (kayitMi) {
      const sorun = parolaBaytSorunu(parola)
      if (sorun) {
        setHata(sorun)
        return
      }
    }
    setBekliyor(true)
    try {
      if (unuttumMu) {
        const y = await api.parolaSifirlamaIste(eposta)
        // Sunucu hesabın varlığını SIZDIRMAZ; mesaj da bu yüzden koşullu
        // değil — "kayıtlıysa gönderildi" der.
        setBilgi(y.durum)
        setSifirlamaIstendi(true)
        return
      }
      if (kayitMi) {
        await api.kayit(eposta, parola)
        try {
          await api.giris(eposta, parola)
        } catch {
          // Hesap AÇILDI ama otomatik giriş düştü (ağ, geçici sunucu
          // hatası). Kayıt kipinde kalmak, tekrar denemede 409 "zaten
          // kayıtlı" hatası verdiriyordu — giriş kipine geçip durumu
          // açıkça söyle. E-posta ve parola alanları dolu kalır.
          kipDegistir('giris')
          setBilgi('Hesabın oluşturuldu, şimdi giriş yap.')
          return
        }
      } else {
        await api.giris(eposta, parola)
      }
      // Token'a dokunmuyoruz — sunucu httpOnly çerezi kurdu.
      await qc.invalidateQueries({ queryKey: anahtar.ben })
      // Girişsiz açılan korumalı adres (ör. /izleme/5) varsa oraya dön.
      void navigate(girisSonrasiAdres(location.state), { replace: true })
    } catch (e) {
      setHata(hataMesaji(e))
    } finally {
      setBekliyor(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm">
        <h1 className="text-center text-2xl font-semibold tracking-tight">KeepMoney</h1>
        <p className="mt-2 text-center text-sm text-slate-500 dark:text-slate-400">
          Fiyatı değil, <strong>doğru zamanı</strong> takip et.
        </p>

        <form onSubmit={gonder} className="mt-8 space-y-3">
          <label htmlFor="giris-eposta" className="sr-only">E-posta</label>
          <input
            id="giris-eposta"
            type="email" required autoComplete="email" value={eposta}
            onChange={(e) => setEposta(e.target.value)} placeholder="E-posta"
            className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm
                       dark:border-slate-700 dark:bg-slate-950"
          />
          {!unuttumMu && (
            <>
            <label htmlFor="giris-parola" className="sr-only">Parola</label>
            {/* `maxLength={72}`: sunucu şemasındaki üst sınırla aynı
                (semalar.py, bcrypt'in 72 bayt kesmesi yüzünden). */}
            <input
              id="giris-parola"
              type="password" required minLength={8} maxLength={72}
              autoComplete={kayitMi ? 'new-password' : 'current-password'}
              value={parola} onChange={(e) => setParola(e.target.value)}
              placeholder="Parola (en az 8 karakter)"
              className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm
                         dark:border-slate-700 dark:bg-slate-950"
            />
            </>
          )}
          {/* KAYIT ONAYI. Yalnızca hesap AÇARKEN sorulur; giriş yapan
              kullanıcıya her seferinde onay kutusu göstermek anlamsız.
              Kutu ZORUNLU (`required`) ve düğme de ayrıca kilitli: tek
              başına `required`e güvenmek, formu programatik gönderen bir
              yolda onayı atlatılabilir kılardı.
              Bağlantılar yeni sekmede açılıyor — okumaya giden kullanıcı
              doldurduğu formu kaybetmesin. */}
          {kayitMi && (
            <label className="flex items-start gap-2 text-xs text-slate-500
                              dark:text-slate-400">
              <input
                type="checkbox" required checked={onay}
                onChange={(e) => setOnay(e.target.checked)}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300
                           dark:border-slate-700"
              />
              <span>
                <Link to="/kosullar" target="_blank" className="underline">
                  Kullanım Koşulları
                </Link>
                'nı ve{' '}
                <Link to="/gizlilik" target="_blank" className="underline">
                  Gizlilik Metni
                </Link>
                'ni okudum, kabul ediyorum.
              </span>
            </label>
          )}
          {hata && (
            <p role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700
                          dark:bg-red-950/50 dark:text-red-300">{hata}</p>
          )}
          {/* Gönderim kapalıysa "gönderildi" mesajı YANLIŞ olur — yerine not. */}
          {sifirlamaNotu && <EpostaKapaliNotu tur="sifirlama" />}
          {bilgi && !sifirlamaNotu && (
            <p role="status" className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-800
                          dark:bg-emerald-950/50 dark:text-emerald-300">{bilgi}</p>
          )}
          <button
            type="submit" disabled={bekliyor || (kayitMi && !onay)}
            className="w-full rounded-md bg-slate-900 py-2 text-sm font-medium text-white
                       disabled:opacity-50 dark:bg-white dark:text-slate-900"
          >
            {bekliyor
              ? 'Bekleyin…'
              : unuttumMu
                ? 'Sıfırlama bağlantısı gönder'
                : kayitMi
                  ? 'Hesap oluştur'
                  : 'Giriş yap'}
          </button>
        </form>

        <div className="mt-4 space-y-2 text-center text-sm text-slate-500">
          {unuttumMu ? (
            <button onClick={() => kipDegistir('giris')} className="hover:underline">
              Girişe dön
            </button>
          ) : (
            <>
              <button
                onClick={() => kipDegistir(kayitMi ? 'giris' : 'kayit')}
                className="block w-full hover:underline"
              >
                {kayitMi ? 'Zaten hesabım var' : 'Hesabım yok, oluştur'}
              </button>
              {!kayitMi && (
                <button
                  onClick={() => kipDegistir('unuttum')}
                  className="block w-full hover:underline"
                >
                  Parolamı unuttum
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
