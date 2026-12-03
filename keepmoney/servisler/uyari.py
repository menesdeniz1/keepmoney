"""Uyarı (bildirim) use-case'leri."""
from __future__ import annotations

from sqlalchemy.orm import Session, selectinload

from ..models import Alert, Product, User, Watch
from . import urun as urun_svc

VARSAYILAN_LIMIT = 50
AZAMI_LIMIT = 100


def listele(db: Session, kullanici: User, sadece_okunmamis: bool = False,
            limit: int = VARSAYILAN_LIMIT, offset: int = 0,
            tur: list[str] | None = None, watch_id: int | None = None) -> list[dict]:
    """Bildirimler, en yeniden eskiye, SAYFALI.

    Sayfalama yalnızca hız için değil ERİŞİLEBİLİRLİK için: liste sabit 50'de
    kesiliyordu ve daha eski bildirimlere ulaşmanın hiçbir yolu yoktu.
    Üst sınır (`AZAMI_LIMIT`) korunur — istemcinin `limit=100000` diyerek
    tabloyu belleğe çekmesi engellenmeli.

    Sıralamada `id` ikinci anahtar: aynı saniyede üretilen iki bildirim
    (bir tarama turu bunu rahatlıkla yapar) `created_at` ile kararlı biçimde
    sıralanmaz ve sayfalar arasında kayıt tekrarlanabilir ya da atlanabilir.

    BACKLOG G2 — `tur`/`watch_id` süzgeçleri `LIMIT/OFFSET`TEN ÖNCE
    uygulanır (SQL WHERE her zaman böyle çalışır): sayfalama SÜZÜLMÜŞ
    kümeye göredir, yoksa "sayfa 2"de süzgeçle hiç eşleşmeyen kayıtlar
    sayılmış olur ve sayfa eksik dönerdi.

    BACKLOG G3 — `watch`→`product`→`sources` EAGER yüklenir: `_uyari()` her
    satır için "en ucuz kaynak" hesaplıyor, eager olmasaydı sayfa başına N
    ayrı sorgu açılırdı (N+1).
    """
    q = (db.query(Alert)
         .options(selectinload(Alert.watch).selectinload(Watch.product)
                  .selectinload(Product.sources))
         .filter(Alert.user_id == kullanici.id))
    if sadece_okunmamis:
        q = q.filter(Alert.okundu.is_(False))
    if tur:
        q = q.filter(Alert.tur.in_(tur))
    if watch_id is not None:
        q = q.filter(Alert.watch_id == watch_id)
    kayitlar = (q.order_by(Alert.created_at.desc(), Alert.id.desc())
                .offset(max(0, offset))
                .limit(min(max(1, limit), AZAMI_LIMIT))
                .all())
    return [_uyari(a) for a in kayitlar]


def _uyari(a: Alert) -> dict:
    """BACKLOG G3 — "Mağazaya git" için o an en ucuz kaynağın çıkış linki
    burada, sunucuda hesaplanır (bkz. `urun_svc.en_ucuz_magaza_url`).
    İstemciye ham `kaynaklar` listesi gönderip sıralamayı orada tekrarlamak,
    F3'teki `enUcuzKaynak` kuralının ikinci bir kopyasını açardı.
    """
    return {
        "id": a.id, "tur": a.tur, "baslik": a.baslik, "mesaj": a.mesaj,
        "okundu": a.okundu, "created_at": a.created_at, "watch_id": a.watch_id,
        "magaza_url": magaza_url(a),
    }


def magaza_url(a: Alert) -> str | None:
    """Uyarının "Mağazaya git" adresi: izlenen ürünün o an en ucuz
    kaynağının çıkış linki. İzleme silinmişse ya da uyarı bir izlemeye bağlı
    değilse (set uyarısı) None.

    Web/CLI yanıtı (`_uyari`) ve Telegram uyarı düğmesi (D3) AYNI yerden
    okur: iki yüz farklı mağazaya göndermesin.
    """
    return urun_svc.en_ucuz_magaza_url(a.watch.product) if a.watch else None


def okunmamis_sayisi(db: Session, kullanici: User) -> int:
    return (db.query(Alert)
            .filter(Alert.user_id == kullanici.id, Alert.okundu.is_(False))
            .count())


def okundu_isaretle(db: Session, kullanici: User, uyari_id: int) -> bool:
    a = (db.query(Alert)
         .filter(Alert.id == uyari_id, Alert.user_id == kullanici.id)
         .one_or_none())
    if a is None:
        return False
    a.okundu = True
    db.commit()
    return True


def hepsini_okundu_isaretle(db: Session, kullanici: User) -> int:
    n = (db.query(Alert)
         .filter(Alert.user_id == kullanici.id, Alert.okundu.is_(False))
         .update({"okundu": True}))
    db.commit()
    return n
