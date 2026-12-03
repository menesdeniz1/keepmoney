"""Parola hash'leme, JWT ve Telegram bağlama token'ları.

Kripto ile ilgili HER ŞEY burada. Dağıtılmış kripto kodu, güvenlik açığının
en yaygın kaynağıdır — tek dosyada tutulunca denetlenebilir kalır.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from typing import Any

import bcrypt
import jwt

from .ayarlar import ayarlar
from .zaman import utc_simdi

# bcrypt 72 BAYT'tan sonrasını sessizce yok sayar — 73. karakterden itibaren
# farklı parolalar aynı hash'i üretir. Şema katmanı da sınırlıyor ama burada
# da açıkça reddediyoruz: sessiz kesme, güvenlik açığıdır.
MAKS_PAROLA_BAYT = 72

# Kimlik sütunları PostgreSQL'de int4 (bkz. models.py): `sub` bu aralığın
# dışındaysa sorgu sürücüde taşıyıp 500 verirdi; token baştan geçersizdir.
INT4_UST = 2_147_483_647


class ParolaCokUzun(ValueError):
    pass


def parola_hashle(parola: str) -> str:
    ham = parola.encode("utf-8")
    if len(ham) > MAKS_PAROLA_BAYT:
        raise ParolaCokUzun(f"Parola en fazla {MAKS_PAROLA_BAYT} bayt olabilir")
    return bcrypt.hashpw(ham, bcrypt.gensalt()).decode("utf-8")


def parola_dogrula(parola: str, hash_: str) -> bool:
    ham = parola.encode("utf-8")
    if len(ham) > MAKS_PAROLA_BAYT:
        return False
    try:
        return bcrypt.checkpw(ham, hash_.encode("utf-8"))
    except ValueError:
        return False          # bozuk/eski biçimli hash — giriş reddedilir


def jwt_uret(kullanici_id: int, oturum_surumu: int = 0,
             omur: timedelta | None = None) -> str:
    """Konu (`sub`) olarak e-posta değil KULLANICI ID kullanılır: kullanıcı
    e-postasını değiştirdiğinde mevcut oturumları düşmesin.

    `ver` = kullanıcının o anki oturum sürümü. Parola değişince sunucudaki
    sayaç artar ve bu token eşleşmediği için reddedilir (bkz.
    `models.User.oturum_surumu`).
    """
    a = ayarlar()
    simdi = utc_simdi()
    yuk = {
        "sub": str(kullanici_id),
        "ver": int(oturum_surumu),
        "iat": simdi,
        "exp": simdi + (omur or timedelta(minutes=a.jwt_omur_dk)),
    }
    return jwt.encode(yuk, a.jwt_gizli_anahtar, algorithm=a.jwt_algoritma)


def jwt_coz(token: str) -> dict[str, Any] | None:
    """Geçersiz/süresi dolmuş token'da None döner — çağıran 401 üretir.

    `exp` ve `sub` ZORUNLU: PyJWT `exp`'i yalnızca varsa denetler; `exp`'siz
    (ömrü sınırsız) bir token imza doğru olduğu sürece sonsuza dek geçerli
    kalırdı.
    """
    a = ayarlar()
    try:
        return jwt.decode(token, a.jwt_gizli_anahtar,
                          algorithms=[a.jwt_algoritma],
                          options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        return None


def jwt_kimlik(token: str) -> tuple[int, int] | None:
    """(kullanıcı id, oturum sürümü) — geçersizse None.

    Sürüm AYRICA lazım: parola değişince sunucudaki sayaç artıyor ve eski
    token'lar eşleşmediği için düşüyor. Sadece `sub` dönen eski imza bu
    kontrolü imkânsız kılıyordu.

    `ver` YOKSA 0 sayılır — bu değişiklik dağıtıldığı gün herkesin oturumu
    düşmesin diye. Doğruluk bozulmuyor: sayaç ilk sıfırlamada 1 olur ve
    `ver` taşımayan token tam o anda geçersizleşir.

    Biçim katıdır: `sub` yalnızca ondalık rakamlardan oluşan metin ve 1..int4
    aralığında; `ver` yalnızca `int` (`bool` ve `0.9` gibi `float` değil —
    eskiden `int()` bunları sessizce çeviriyordu).
    """
    yuk = jwt_coz(token)
    if not yuk:
        return None
    sub = yuk.get("sub")
    ver = yuk.get("ver", 0)
    if not (isinstance(sub, str) and sub.isascii() and sub.isdigit()):
        return None
    if type(ver) is not int:
        return None
    kullanici_id = int(sub)
    if not 1 <= kullanici_id <= INT4_UST:
        return None
    return kullanici_id, ver


def tek_kullanimlik_token() -> str:
    """Parola sıfırlama / e-posta doğrulama için URL güvenli token.

    `token_urlsafe(32)` = 256 bit entropi; kaba kuvvetle bulunması pratikte
    imkânsız. Ayrıca kısa ömürlü ve tek kullanımlıktır.
    """
    return secrets.token_urlsafe(32)


def token_hashle(token: str) -> str:
    """Token'ı SAKLAMAK için hash'ler.

    Bu sütunlar paroladan farksız yetki taşır: geçerli sıfırlama token'ı
    olan kişi hesabı devralır. Ham saklanırsa bir veritabanı yedeği sızdığında
    ya da bir okuma açığında doğrudan hesap devralma olur; hash'i işe yaramaz.

    Neden bcrypt değil SHA-256: bcrypt'in yavaşlığı DÜŞÜK ENTROPİLİ girdiler
    (insan parolaları) içindir. Bu token 256 bit CSPRNG çıktısı — sözlük
    saldırısı diye bir şey yok, hızlı hash hem yeterli hem doğrulamayı ucuz
    tutuyor. Kritik olan veritabanında ham token bulunmaması.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_eslesir_mi(token: str, saklanan_hash: str | None) -> bool:
    """Sabit zamanlı karşılaştırma."""
    if not saklanan_hash:
        return False
    return secrets.compare_digest(token_hashle(token), saklanan_hash)


def baglama_tokeni() -> str:
    """Telegram deep-link için tek kullanımlık token.

    Kullanıcı chat ID'sini ELLE GİRMEZ (bkz. docs/MIMARI.md K7): web bu
    token'ı üretir, kullanıcı `t.me/bot?start=<token>` linkine tıklar, bot
    token'ı doğrulayıp chat_id'yi sunucu tarafında yazar. Elle giriş, botun
    yazma yetkisi olduğu bir sistemde hesap ele geçirme yoludur.

    `token_urlsafe(24)` = 192 bit entropi; 10 dakikalık ömürde brute-force
    pratikte imkânsız.
    """
    return secrets.token_urlsafe(24)
