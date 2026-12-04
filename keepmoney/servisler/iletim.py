"""Telegram iletim kuyruğunun kuralları — "hangi uyarı gidecek" TEK yerde.

Gönderici (`bot/gonderici.py`) seçimi ve sahiplenmeyi, zamanlayıcı
`bekleyen_uyari` ölçümünü, CLI `tara` iletim özetini buradan okur (M5).
Eskiden ölçüm kendi süzgecini yazıyordu (`telegram_gonderildi = False`) ve
artık hiç gitmeyecek uyarıları (denemesi tükenmiş, çok eski) da sayıyordu.

Koşulların hepsi tek bir temelden türer — `bekliyor`:

  bekliyor   = gönderilmemiş ∧ deneme hakkı var ∧ iletilebilir yaşta
  seçilebilir = bekliyor ∧ kirasız ∧ zamanı gelmiş (`iletim_sonrasi`)
              → göndericinin bu turda seçtikleri (`iletilecekleri_sec`)
  sahiplenme  = bekliyor ∧ kirasız (gönderici `_sahiplen`)
  GİDECEK    = bekliyor ∧ sahibinin Telegram sohbeti bağlı
              → ölçüm ve CLI özeti (`gidecek_uyari_sayisi`)

"Gidecek"e gece ertelemesi süren (`iletim_sonrasi` gelecekte) ve şu an başka
süreçte kirada olan uyarı DAHİLDİR: ikisi de gidecek, yalnızca şimdi değil.
Sohbeti bağlı olmayan kullanıcının uyarısı DAHİL DEĞİLDİR: gönderici onu
seçer ama Telegram'a göndermez, yalnızca bayrağını çevirir.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..models import Alert, User
from ..zaman import utc_simdi
from .urun import FIYAT_ESKI_GUN

# Bir uyarı kaç kez denendikten sonra bırakılır.
#
# SINIRSIZ DENEME KUYRUĞUN BAŞINI TIKIYORDU: sorgu `created_at`e göre sıralı
# ve `limit`li. Bir kullanıcı botu bloklarsa Telegram KALICI hata döner, o
# uyarılar hiç temizlenmez ve zamanla kuyruğun başını tamamen doldurur —
# ÖLÇÜLDÜ: 30 tıkalı uyarı + 1 yeni uyarıyla 5 tur koşuldu, yeni uyarı BİR
# KEZ BİLE denenmedi. Yani tek bir kullanıcının botu bloklaması, ürünün
# ana değer teslimini HERKES için durduruyordu.
#
# 5 seçildi: geçici bir Telegram kesintisi (dakikada bir tur → ~5 dakika)
# atlatılabilsin ama kalıcı hata sonsuza kadar denenmesin.
TELEGRAM_AZAMI_DENEME = 5

# Bu kadar günden eski uyarı Telegram'a iletilmez. Sistem özeti fiyatı bu
# kadar günden eski ürünü "eski" sayıyor; o yaştaki bir fiyat iddiasını
# telefona "şimdi" diye göndermek de aynı ölçüyle bayattır.
ILETIM_EN_COK_GUN = FIYAT_ESKI_GUN


def iletilebilir_yasta(simdi: datetime):
    """Uyarı `ILETIM_EN_COK_GUN` günden eski değil (sınır dahil).
    `created_at` NULL ise (yaşı bilinmiyor) eskisi gibi iletilir."""
    return or_(Alert.created_at.is_(None),
               Alert.created_at >= simdi - timedelta(days=ILETIM_EN_COK_GUN))


def bekliyor(simdi: datetime):
    """Bütün kapıların temeli: gönderilmemiş, deneme hakkı tükenmemiş,
    iletilemeyecek kadar eski değil."""
    return and_(Alert.telegram_gonderildi.is_(False),
                Alert.telegram_deneme < TELEGRAM_AZAMI_DENEME,
                iletilebilir_yasta(simdi))


def kirasiz(simdi: datetime):
    """Başka bir süreç şu an göndermiyor (kira yok ya da süresi doldu)."""
    return or_(Alert.gonderim_kira_bitis.is_(None),
               Alert.gonderim_kira_bitis < simdi)


def zamani_geldi(simdi: datetime):
    """Gece ertelemesi yok ya da bitti (`iletim_sonrasi` NULL ya da geçmiş)."""
    return or_(Alert.iletim_sonrasi.is_(None), Alert.iletim_sonrasi <= simdi)


def iletilecekleri_sec(db: Session, simdi: datetime, limit: int) -> list[Alert]:
    """Göndericinin bu turda deneyeceği uyarılar, en eskiden başlayarak.

    Zamanı gelmemiş ve çok eski uyarı SORGUDA elenir, Python'da değil: sorgu
    `created_at` sıralı ve `limit`li; seçilip atlansalardı kuyruğun başını
    tıkayıp yenilerin önünü keserlerdi."""
    return (db.query(Alert)
            .filter(bekliyor(simdi), kirasiz(simdi), zamani_geldi(simdi))
            .order_by(Alert.created_at)
            .limit(limit)
            .all())


def sohbet_kimlikleri(db: Session, kullanici_idleri: set[int]) -> dict[int, str | None]:
    """Kullanıcı → Telegram sohbet kimliği, tek sorguda (uyarı başına sorgu yok)."""
    return {k.id: k.telegram_chat_id
            for k in db.query(User).filter(User.id.in_(kullanici_idleri)).all()}


def gidecek_uyari_sayisi(db: Session, simdi: datetime | None = None) -> int:
    """Telegram'a GİDECEK uyarı sayısı (tanım: modül belgesi).

    Ölçüm (`bekleyen_uyari`) bununla beslenir: sürekli artıyorsa gönderici
    tıkanmıştır. Hiç gitmeyecek uyarılar sayılsaydı sayı yalnızca büyürdü ve
    tıkanmayı göstermezdi."""
    simdi = simdi or utc_simdi()
    bagli = select(User.id).where(User.telegram_chat_id.is_not(None),
                                  User.telegram_chat_id != "")
    return db.scalar(select(func.count(Alert.id))
                     .where(bekliyor(simdi), Alert.user_id.in_(bagli))) or 0
