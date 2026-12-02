/**
 * "Bağlantı gönderildi" mesajının SMTP'siz kurulumdaki karşılığı.
 *
 * Sunucu SMTP tanımsızken sıfırlama/doğrulama bağlantısını e-postayla
 * GÖNDERMEZ (bkz. `keepmoney/eposta.py`, `GunlukPostaci`). Not "günlüğe
 * yazıldı" DEMEZ: üretimde bağlantı bilerek günlüğe de yazılmıyor. Arayüz bunu bilmeden "gönderildi" diyordu ve kendi
 * sunucusunu kuran kişi gelmeyecek bir e-postayı bekliyordu.
 *
 * Sıfırlama metni de "kayıtlıysa" diliyle konuşur: sunucunun tekdüze
 * yanıtı gibi bu not da hesabın var olup olmadığını SÖYLEMEMELİ.
 */
type Tur = 'sifirlama' | 'dogrulama'

const BAGLANTI: Record<Tur, string> = {
  sifirlama: 'Bu adres kayıtlıysa sıfırlama bağlantısı oluşturuldu ama',
  dogrulama: 'Doğrulama bağlantısı oluşturuldu ama',
}

export default function EpostaKapaliNotu({ tur }: { tur: Tur }) {
  return (
    <p
      role="status"
      className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800
                 dark:bg-amber-950/50 dark:text-amber-300"
    >
      <strong>Bu kurulumda e-posta gönderimi kapalı.</strong>{' '}
      {BAGLANTI[tur]} e-postayla gönderilemedi. Sunucu yöneticisinin
      e-posta (SMTP) ayarını yapması gerekiyor.
    </p>
  )
}
