"""Kimlik use-case'leri: kayıt, giriş, Telegram bağlama."""
from __future__ import annotations

import secrets
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from ..ayarlar import ayarlar
from ..guvenlik import (
    baglama_tokeni,
    jwt_uret,
    parola_dogrula,
    parola_hashle,
    tek_kullanimlik_token,
    token_eslesir_mi,
    token_hashle,
)
from ..models import User
from ..zaman import utc_simdi


class KimlikHatasi(Exception):
    pass


# Kullanıcı YOKKEN de bcrypt çalışsın diye karşılaştırılan sahte hash.
# Modül yüklenirken BİR KEZ, rastgele bir parolayla üretilir (hiçbir girdi
# onunla eşleşmez) ve gerçek hash'lerle aynı maliyet parametresini taşır.
_SAHTE_HASH = parola_hashle(secrets.token_urlsafe(32))


def _normalize(eposta: str) -> str:
    return eposta.strip().lower()


def eposta_ile(db: Session, eposta: str) -> User | None:
    # Normalleştirme TEK YERDE. Kayıt `.strip().lower()` uygularken arama
    # yalnızca `.lower()` uygulasaydı, boşluklu girilen bir e-postayla açılan
    # hesaba bir daha giriş yapılamazdı.
    return db.query(User).filter(User.email == _normalize(eposta)).one_or_none()


def kayit(db: Session, eposta: str, parola: str) -> User:
    eposta = _normalize(eposta)
    if eposta_ile(db, eposta) is not None:
        raise KimlikHatasi("Bu e-posta zaten kayıtlı")

    k = User(email=eposta, password_hash=parola_hashle(parola))
    db.add(k)
    try:
        db.commit()
    except IntegrityError as e:
        # Kontrol ile INSERT arasında aynı e-posta ile ikinci bir kayıt
        # gelebilir. Tekillik kısıtı veriyi korur; burada kullanıcıya 500
        # yerine anlamlı hata dönmesini sağlıyoruz.
        db.rollback()
        raise KimlikHatasi("Bu e-posta zaten kayıtlı") from e
    db.refresh(k)
    return k


def giris(db: Session, eposta: str, parola: str) -> str:
    """Başarılıysa JWT döner.

    Kullanıcı yoksa da parola yanlışsa da AYNI mesaj verilir — farklı mesaj,
    hangi e-postaların kayıtlı olduğunu sızdırır (kullanıcı numaralandırma).

    SÜRE de aynı olmalı: kullanıcı yokken bcrypt hiç çalışmıyordu; var olan
    hesaba yanlış parola ≈187 ms, olmayan hesaba ≈4 ms sürüyordu (ÖLÇÜLDÜ) —
    aynı mesaja rağmen süre hesabı ele veriyordu. Kullanıcı yoksa parola
    sabit sahte hash'e karşı doğrulanır ve sonuç yine "geçersiz"dir.
    """
    k = eposta_ile(db, eposta)
    if k is None:
        parola_dogrula(parola, _SAHTE_HASH)
        raise KimlikHatasi("E-posta veya parola hatalı")
    if not parola_dogrula(parola, k.password_hash):
        raise KimlikHatasi("E-posta veya parola hatalı")
    return jwt_uret(k.id, k.oturum_surumu or 0)


def telegram_baglantisi(db: Session, kullanici: User, bot_adi: str) -> tuple[str, int]:
    """Tek kullanımlık deep-link üretir: (baglanti, gecerlilik_dk).

    Kullanıcı hiçbir şey kopyalamaz; linke tıklar, bot `/start <token>` alır
    ve chat_id'yi sunucu tarafında doğrulayıp yazar (bkz. MIMARI K7).
    """
    a = ayarlar()
    token = baglama_tokeni()
    kullanici.telegram_token = token
    kullanici.telegram_token_biter = utc_simdi() + timedelta(
        minutes=a.telegram_baglama_omru_dk)
    db.commit()
    return f"https://t.me/{bot_adi}?start={token}", a.telegram_baglama_omru_dk


def telegram_dogrula(db: Session, token: str, chat_id: str) -> User | None:
    """Bot tarafı: token'ı harcayıp chat_id'yi hesaba yazar.

    None döner = token geçersiz/süresi dolmuş. Token TEK KULLANIMLIKTIR;
    doğrulandığı anda silinir.
    """
    if not token:
        # `telegram_token == None` token'sız TÜM kullanıcılarla eşleşirdi
        # (MultipleResultsFound); boş token zaten hiçbir hesaba ait değil.
        return None
    k = db.query(User).filter(User.telegram_token == token).one_or_none()
    if k is None or not k.telegram_token_biter:
        return None
    if k.telegram_token_biter < utc_simdi():
        return None

    # Bu chat başka bir hesaba bağlıysa devral: kullanıcı hesap değiştirmiş
    # olabilir ve chat_id tekil olmak zorunda (bot gelen mesajı tek kullanıcıya
    # çözebilmeli).
    onceki = db.query(User).filter(
        User.telegram_chat_id == str(chat_id), User.id != k.id).all()
    for o in onceki:
        o.telegram_chat_id = None
    # ÖNCE eski sahibin bağı veritabanına yazılır: SQLAlchemy UPDATE'leri
    # birincil anahtar sırasıyla gönderir, eski sahibin id'si yenisininkinden
    # büyükse yeni bağ önce yazılıp `telegram_chat_id` tekilliğine
    # takılıyordu (IntegrityError).
    if onceki:
        db.flush()

    k.telegram_chat_id = str(chat_id)
    k.telegram_token = None
    k.telegram_token_biter = None
    db.commit()
    db.refresh(k)
    return k


def telegram_kaldir(db: Session, kullanici: User) -> None:
    kullanici.telegram_chat_id = None
    kullanici.telegram_token = None
    kullanici.telegram_token_biter = None
    db.commit()


def chat_id_ile(db: Session, chat_id: str) -> User | None:
    """Bot gelen mesajı hangi hesaba ait çözecek."""
    return db.query(User).filter(
        User.telegram_chat_id == str(chat_id)).one_or_none()


# ─────────────────── Parola sıfırlama ───────────────────
#
# GÜVENLİK İLKESİ — HESAP SAYIMI SIZMASIN: "bu e-posta kayıtlı değil" demek,
# saldırgana hangi adreslerin sistemde olduğunu söyler. Bu yüzden istek ucu
# HER ZAMAN aynı nötr cevabı döner; kullanıcı yoksa hiçbir şey yapılmaz.


def parola_sifirlama_iste(db: Session, eposta: str) -> tuple[User, str] | None:
    """Sıfırlama token'ı üretir. Kullanıcı yoksa None — çağıran YİNE de
    aynı nötr mesajı döndürür.

    Token ham hâliyle DÖNER (e-postaya konacak) ama veritabanına HASH'İ
    yazılır (bkz. guvenlik.token_hashle).
    """
    k = eposta_ile(db, eposta)
    if k is None:
        return None

    ham = tek_kullanimlik_token()
    k.parola_sifirlama_hash = token_hashle(ham)
    k.parola_sifirlama_biter = utc_simdi() + timedelta(
        minutes=ayarlar().parola_sifirlama_omru_dk)
    db.commit()
    return k, ham


def parola_sifirla(db: Session, token: str, yeni_parola: str) -> User:
    """Token'ı harcar ve parolayı değiştirir.

    Token TEK KULLANIMLIKTIR. Ayrıca parola değişince e-posta adresi de
    doğrulanmış sayılır: kullanıcı o kutuya erişebildiğini kanıtladı.
    """
    hash_ = token_hashle(token)
    k = (db.query(User)
         .filter(User.parola_sifirlama_hash == hash_)
         .one_or_none())
    if k is None or not k.parola_sifirlama_biter:
        raise KimlikHatasi("Bağlantı geçersiz ya da süresi dolmuş")
    if k.parola_sifirlama_biter < utc_simdi():
        raise KimlikHatasi("Bağlantı geçersiz ya da süresi dolmuş")
    if not token_eslesir_mi(token, k.parola_sifirlama_hash):
        raise KimlikHatasi("Bağlantı geçersiz ya da süresi dolmuş")

    k.password_hash = parola_hashle(yeni_parola)
    k.parola_sifirlama_hash = None
    k.parola_sifirlama_biter = None
    k.eposta_dogrulandi = True          # kutuya erişimi kanıtlandı
    # ESKİ OTURUMLARI DÜŞÜR. Bu satır olmadan parola değişse bile daha
    # önce verilmiş token'lar 7 gün boyunca çalışmaya devam ediyordu —
    # yani hesabı ele geçirilmiş kullanıcının parolasını değiştirmesi
    # saldırganı dışarı ATMIYORDU (ölçüldü). Sayacı artırmak, o kullanıcının
    # o ana kadarki BÜTÜN token'larını tek hamlede geçersiz kılar.
    k.oturum_surumu = (k.oturum_surumu or 0) + 1
    db.commit()
    db.refresh(k)
    return k


# ─────────────────── E-posta doğrulama ───────────────────


def dogrulama_tokeni_uret(db: Session, kullanici: User) -> str:
    ham = tek_kullanimlik_token()
    kullanici.eposta_dogrulama_hash = token_hashle(ham)
    kullanici.eposta_dogrulama_biter = utc_simdi() + timedelta(
        hours=ayarlar().eposta_dogrulama_omru_saat)
    db.commit()
    return ham


def epostayi_dogrula(db: Session, token: str) -> User:
    hash_ = token_hashle(token)
    k = (db.query(User)
         .filter(User.eposta_dogrulama_hash == hash_)
         .one_or_none())
    if (k is None or not k.eposta_dogrulama_biter
            or k.eposta_dogrulama_biter < utc_simdi()
            or not token_eslesir_mi(token, k.eposta_dogrulama_hash)):
        raise KimlikHatasi("Bağlantı geçersiz ya da süresi dolmuş")

    k.eposta_dogrulandi = True
    k.eposta_dogrulama_hash = None
    k.eposta_dogrulama_biter = None
    db.commit()
    db.refresh(k)
    return k


# ─────────────────── Veri dışa aktarma (KVKK) ───────────────────


def kisisel_verileri_disa_aktar(db: Session, kullanici: User) -> dict:
    """Kullanıcının KİŞİYE BAĞLANABİLEN tüm verisi — tek JSON.

    KVKK m.11 "veri taşınabilirliği"nin teknik karşılığı. Silme hakkı
    (`hesabi_sil`) zaten vardı ama ERİŞME/TAŞIMA hakkının karşılığı yoktu:
    kullanıcı sistemin kendisi hakkında ne tuttuğunu göremiyordu.

    NE VAR: hesap alanları, izlemeler (hedefler dahil), setler, üyelikler,
    bildirim geçmişi. Yani kişiye bağlanabilen her şey.

    NE YOK: küresel ürün kataloğu ve fiyat geçmişi. Bunlar kişisel veri
    DEĞİL (bir ekran kartının dünkü fiyatı kimseye ait değildir) ve
    `hesabi_sil`de de aynı gerekçeyle silinmiyor — iki uç aynı sınırı
    çizmeli, yoksa "sildim ama dışa aktarımda hâlâ görünüyor" gibi
    açıklanamaz bir tutarsızlık olur. Kullanıcının İZLEDİĞİ ürünlerin
    fiyat geçmişi CSV uçlarından ayrıca indirilebiliyor (BACKLOG H1).

    PAROLA HASH'İ VE TOKEN'LAR YOK: bunlar kullanıcının verisi değil,
    kimlik doğrulama sırrıdır. Dışa aktarıma koymak, indirilen dosyayı
    hesap devralma aracına çevirirdi.
    """
    from ..models import Alert, Product, Watch

    izlemeler = (db.query(Watch)
                 # Ürünün kaynakları da (`urun_linkleri`) toplu yüklenir: aksi
                 # hâlde her izleme için ayrı bir SELECT (N+1).
                 .options(selectinload(Watch.product).selectinload(Product.sources),
                          selectinload(Watch.setler))
                 .filter(Watch.user_id == kullanici.id)
                 .order_by(Watch.id)
                 .all())
    uyarilar = (db.query(Alert)
                .filter(Alert.user_id == kullanici.id)
                .order_by(Alert.created_at)
                .all())

    def zaman(d):
        return d.isoformat() if d else None

    return {
        "hesap": {
            "eposta": kullanici.email,
            "eposta_dogrulandi": bool(kullanici.eposta_dogrulandi),
            "telegram_bagli": bool(kullanici.telegram_chat_id),
            "olusturulma": zaman(kullanici.created_at),
        },
        "izlemeler": [
            {
                "urun_adi": w.product.ad if w.product else None,
                "urun_linkleri": [k.url for k in (w.product.sources if w.product else [])],
                "hedef_fiyat": w.hedef_fiyat,
                "acil_fiyat": w.acil_fiyat,
                "dusus_yuzdesi": w.dusus_yuzdesi,
                "yeniden_kur_gun": w.yeniden_kur_gun,
                "aktif": bool(w.aktif),
                "kilitli": bool(w.kilitli),
                "kilitli_fiyat": w.kilitli_fiyat,
                "kilit_ts": zaman(w.kilit_ts),
                "ek_maliyet": w.ek_maliyet,
                "sustur_bitis": zaman(w.sustur_bitis),
                "setler": [s.ad for s in w.setler],
                "eklenme": zaman(w.created_at),
            }
            for w in izlemeler
        ],
        "setler": [
            {"ad": s.ad, "hedef_butce": s.hedef_butce, "sablon": s.sablon,
             "olusturulma": zaman(s.created_at)}
            for s in sorted(kullanici.sets, key=lambda x: x.id)
        ],
        "bildirimler": [
            {"tur": a.tur, "baslik": a.baslik, "mesaj": a.mesaj,
             "okundu": bool(a.okundu), "zaman": zaman(a.created_at)}
            for a in uyarilar
        ],
        "aciklama": (
            "Bu dosya KeepMoney'nin hesabınıza bağlı olarak sakladığı tüm "
            "kişisel veriyi içerir. Ürün kataloğu ve fiyat geçmişi kişiye "
            "bağlı olmadığı için burada yer almaz; izlediğiniz ürünlerin "
            "fiyat geçmişini CSV olarak ayrıca indirebilirsiniz."
        ),
    }


# ─────────────────── Hesap silme (KVKK) ───────────────────


def hesabi_sil(db: Session, kullanici: User, parola: str) -> None:
    """Hesabı ve KİŞİSEL verilerini siler.

    KVKK/GDPR gereği kullanıcı verisinin silinmesi bir HAKTIR; bu ucun
    olmaması ürünü yayına alınamaz yapıyordu.

    NE SİLİNİR: kullanıcı kaydı, izlemeleri, setleri, uyarıları — yani
    kişiye bağlanabilen her şey. Cascade `models.py`de tanımlı.

    NE SİLİNMEZ: küresel ürün ve fiyat geçmişi. Bunlar kişisel veri DEĞİL
    (bir ekran kartının dünkü fiyatı kimseye ait değildir) ve diğer
    kullanıcıların hafızasıdır. Silinmesi hem gereksiz hem zararlı olurdu.
    İzleyen sayacı düşürülür ki tarama önceliği doğru kalsın.

    Parola YENİDEN SORULUR: oturumu çalınmış birinin hesabı silmesini
    zorlaştırır ve yıkıcı işlemlerde niyeti teyit eder.
    """
    if not parola_dogrula(parola, kullanici.password_hash):
        raise KimlikHatasi("Parola hatalı")

    from ..models import Watch
    from .izleme import _izleyen_sayaci

    urun_idleri = [w.product_id for w in
                   db.query(Watch).filter(Watch.user_id == kullanici.id).all()]

    db.delete(kullanici)                # cascade: watches, sets
    db.flush()
    for urun_id in urun_idleri:
        _izleyen_sayaci(db, urun_id, -1)
    db.commit()
