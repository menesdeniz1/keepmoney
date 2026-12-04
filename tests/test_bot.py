"""Bot testleri — mesaj kurucular ve uyarı gönderici, gerçek ağ olmadan."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney.bot import kartlar
from keepmoney.bot.gonderici import bekleyenleri_gonder
from keepmoney.models import Alert, Product, User, Watch
from keepmoney.servisler import izleme as izleme_svc
from keepmoney.servisler import ozet as ozet_svc


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


class SahtePostaci:
    """Gerçek Telegram yerine — tüm akış ağa çıkmadan doğrulanır."""

    def __init__(self, basarili: bool = True):
        self.basarili = basarili
        self.gonderilenler: list[tuple[str, str]] = []
        # Gönderilen her mesajın klavyesi (yoksa None), `gonderilenler` ile
        # aynı sırada.
        self.klavyeler: list[list[list[dict]] | None] = []

    async def gonder(self, chat_id: str, metin: str,
                     klavye: list[list[dict]] | None = None) -> bool:
        self.gonderilenler.append((chat_id, metin))
        self.klavyeler.append(klavye)
        return self.basarili


def urun(db, ad="Ürün", fiyat=None, puan=None):
    p = Product(ad=ad, guncel_fiyat=fiyat, guncel_satici="Mağaza", puan=puan)
    db.add(p)
    db.commit()
    return p


def izleme(db, urun_, hedef=None, aktif=True):
    u = db.query(User).first()
    if u is None:
        u = User(email="a@x.com", password_hash="x", telegram_chat_id="99")
        db.add(u)
        db.commit()
    w = Watch(user_id=u.id, product_id=urun_.id, hedef_fiyat=hedef, aktif=aktif)
    db.add(w)
    db.commit()
    return w


# ─────────────────────── mesaj kurucular ───────────────────────

def test_karsilama_bagli_degilse_yonlendirir():
    metin = kartlar.karsilama(False)
    assert "Ayarlar" in metin
    assert "Chat ID kopyalaman gerekmiyor" in metin


def test_karsilama_bagliysa_epostayi_gosterir():
    assert "a@x.com" in kartlar.karsilama(True, "a@x.com")


def test_baglama_basarisiz_yeni_baglanti_soyler():
    assert "10 dakika" in kartlar.baglama_basarisiz()


def test_liste_bos():
    assert "Henüz takip ettiğin ürün yok" in kartlar.liste_metni([])


def test_liste_hedeftekileri_basa_alir(db):
    """Kullanıcı önce fırsatı görsün."""
    uzak = izleme(db, urun(db, "Uzak", fiyat=1000), hedef=500)
    yakin = izleme(db, urun(db, "Hedefte", fiyat=400), hedef=500)
    izleme_svc.izlemeleri_isle(db, [uzak, yakin])     # F3: yaş servisten
    metin = kartlar.liste_metni([uzak, yakin])
    assert metin.index("Hedefte") < metin.index("Uzak")
    assert "🎯" in metin


def test_liste_hedefe_kalani_gosterir(db):
    w = izleme(db, urun(db, "Ürün", fiyat=1000), hedef=800)
    assert "→" in kartlar.liste_metni([w])


def test_durum_metni_sayar(db):
    a = izleme(db, urun(db, "A", fiyat=400), hedef=500)     # hedefte
    b = izleme(db, urun(db, "B", fiyat=1000), hedef=500)
    c = izleme(db, urun(db, "C", fiyat=None))               # okunamayan
    izleme_svc.izlemeleri_isle(db, [a, b, c])               # F3: yaş servisten
    metin = kartlar.durum_metni(ozet_svc.izlemelerden_ozet([a, b, c]))  # T1
    assert "İzlenen ürün: 3" in metin
    assert "Hedefte: 1" in metin
    assert "Henüz okunamayan: 1" in metin


def test_urun_karti_yorumu_tasir(db):
    w = izleme(db, urun(db, "Ekran Kartı", fiyat=45000, puan=4.5), hedef=50000)
    izleme_svc.izlemeleri_isle(db, [w])                     # F3: yaş servisten
    metin = kartlar.urun_karti(w, None, "🟢 Son 90 günün en düşüğü.")
    assert "Ekran Kartı" in metin
    assert "HEDEFTE" in metin
    assert "🟢 Son 90 günün en düşüğü." in metin
    assert "⭐ 4.5" in metin


def test_urun_karti_uzun_adi_kirpar(db):
    w = izleme(db, urun(db, "A" * 200, fiyat=100))
    assert "…" in kartlar.urun_karti(w, None, "x")


def _fiyat_yasli_kart(db, ad, satici, fiyat_gun_once):
    """Ürüne `fiyat_gun_once` gün önceki fiyatlı okuma + bugünkü `son_kontrol`
    yazar; kartı botun kullandığı yoldan (`izleme_svc.izlemeler`, yaşı
    servis doldurur) kurar."""
    from keepmoney.models import PriceReading, Source
    from keepmoney.servisler import izleme as izleme_svc
    from keepmoney.zaman import utc_simdi

    simdi = utc_simdi()
    p = urun(db, ad, fiyat=1000)
    p.guncel_satici = satici
    p.son_kontrol = simdi
    k = Source(product_id=p.id, url=f"https://m.com/{p.id}", host="m.com")
    db.add(k)
    db.commit()
    db.add(PriceReading(product_id=p.id, source_id=k.id, fiyat=1000.0,
                        ts=simdi - timedelta(days=fiyat_gun_once)))
    db.commit()
    izleme(db, p)
    w = izleme_svc.izlemeler(db, db.query(User).first())[0]
    return kartlar.urun_karti(w, None, "yorum")


def test_urun_karti_bayat_fiyatta_yasi_soyler(db):
    from keepmoney.zaman import tr_bugun, tr_gun, utc_simdi

    metin = _fiyat_yasli_kart(db, "Kulaklık", "Mağaza", 12)
    n = (tr_bugun() - tr_gun(utc_simdi() - timedelta(days=12))).days
    assert f"🕰 {n} gün önceki fiyat" in metin


def test_urun_karti_taze_fiyatta_yas_satiri_yok(db):
    assert "gün önceki fiyat" not in _fiyat_yasli_kart(db, "Kulaklık", "Mağaza", 0)


def test_urun_karti_yas_satiri_markdown_kacisini_bozmaz(db):
    """Ad ve satıcıdaki v1 özel karakterleri yaş satırıyla birlikte de
    biçim/köprü üretmez; başlık metni özgün kalır."""
    ad, satici = "Kingston_Fury *[x]*", "Satıcı_[Mağaza] *ucuz*"
    duz, _ = _v1_temiz(_fiyat_yasli_kart(db, ad, satici, 9))
    assert duz.split("\n", 1)[0] == ad
    assert f"  ·  {satici}" in duz
    assert "gün önceki fiyat" in duz


# ─────────────────────── klavyeler ───────────────────────

def test_callback_verisi_64_bayti_asmaz():
    """Aşan düğme Telegram'da SESSİZCE çalışmaz — sınır testle korunuyor."""
    # E1 — kilitli/kilitsiz iki hâl ayrı düğme üretir (Aldım / Vazgeç).
    for kilitli in (False, True):
        for satir in kartlar.urun_klavyesi(999999, True, kilitli=kilitli):
            for dugme in satir:
                assert kartlar.callback_gecerli_mi(dugme["callback_data"])

    for satir in kartlar.hedef_secim_klavyesi(999999, 1234567.89):
        for dugme in satir:
            assert kartlar.callback_gecerli_mi(dugme["callback_data"])

    # D3 — uyarı klavyesi. Bağlantı düğmesinin geri çağrısı yok (sınır ona
    # uygulanmaz); geri kalan her düğme sınırın içinde olmalı.
    uzun_url = "https://magaza.com/" + "x" * 500
    for satir in kartlar.uyari_klavyesi(999999999, uzun_url):
        for dugme in satir:
            if "url" in dugme:
                assert "callback_data" not in dugme
                continue
            assert kartlar.callback_gecerli_mi(dugme["callback_data"])


def test_hedef_klavyesi_yuzdelik_kisayollar():
    satirlar = kartlar.hedef_secim_klavyesi(1, 10000)
    metinler = [d["text"] for s in satirlar for d in s]
    assert any("%3" in m for m in metinler)
    assert any("%10" in m for m in metinler)
    assert any("Elle" in m for m in metinler)


def test_hedef_klavyesi_fiyat_yoksa_sadece_elle():
    satirlar = kartlar.hedef_secim_klavyesi(1, None)
    assert len(satirlar) == 1
    assert "Elle" in satirlar[0][0]["text"]


def test_duraklat_dugmesi_duruma_gore_degisir():
    # [2]: BACKLOG E5'in %15 düğmesi araya bir satır eklediği için
    # duraklat/sil satırı [1]'den [2]'ye kaydı.
    aktif = kartlar.urun_klavyesi(1, True)[2][0]["text"]
    pasif = kartlar.urun_klavyesi(1, False)[2][0]["text"]
    assert "Duraklat" in aktif
    assert "Devam" in pasif


def test_uyari_klavyesi_magaza_hedef_ve_sustur_dugmelerini_uretir():
    klavye = kartlar.uyari_klavyesi(7, "https://magaza.com/u")
    dugmeler = [d for satir in klavye for d in satir]
    assert {"text": "🛒 Mağazaya git", "url": "https://magaza.com/u"} in dugmeler
    kodlar = [d["callback_data"] for d in dugmeler if "callback_data" in d]
    assert kodlar == ["hd:7", "ss:7:7"]


def test_uyari_klavyesi_magaza_adresi_yoksa_baglanti_dugmesi_yok():
    klavye = kartlar.uyari_klavyesi(7, None)
    dugmeler = [d for satir in klavye for d in satir]
    assert not any("url" in d for d in dugmeler)
    assert [d["callback_data"] for d in dugmeler] == ["hd:7", "ss:7:7"]


def test_uyari_klavyesi_urun_kartiyla_ayni_kodlari_kullanir():
    """Yeni geri çağrı kodu açılmaz: uyarıdaki hedef/sustur düğmeleri ürün
    kartındakilerin AYNISI, aynı işleyiciye düşer."""
    kart = {d["callback_data"] for s in kartlar.urun_klavyesi(7, True) for d in s}
    uyari = {d["callback_data"] for s in kartlar.uyari_klavyesi(7, "https://m.com")
             for d in s if "callback_data" in d}
    assert uyari <= kart


def test_aiogram_klavyesi_baglanti_dugmesini_tasir():
    """`_klavye` bağlantı düğmesini `url` ile, geri çağrıyı `callback_data`
    ile kurar — birini öbürüne çevirmez."""
    from keepmoney.bot.uygulama import _klavye

    nesne = _klavye(kartlar.uyari_klavyesi(7, "https://magaza.com/u"))
    baglanti = nesne.inline_keyboard[0][0]
    assert baglanti.url == "https://magaza.com/u"
    assert baglanti.callback_data is None
    hedef = nesne.inline_keyboard[1][0]
    assert hedef.callback_data == "hd:7"
    assert hedef.url is None


def test_callback_coz():
    assert kartlar.callback_coz("hs:12:45000") == ("hs", ["12", "45000"])


# ─────────────────────── uyarı gönderici ───────────────────────

@pytest.mark.asyncio
async def test_bekleyen_uyari_gonderilir(db):
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="12345")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="HEDEF", baslik="🎯 Ürün",
                 mesaj="45.000 TL — hedefin altında"))
    db.commit()

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert postaci.gonderilenler[0][0] == "12345"
    assert "🎯 Ürün" in postaci.gonderilenler[0][1]
    assert db.query(Alert).one().telegram_gonderildi is True


# ── D3: uyarının altında mağaza / hedef / sustur düğmeleri ──────────

def _kaynak(db, urun_, url, fiyat, durum="OK"):
    from keepmoney.models import Source

    db.add(Source(product_id=urun_.id, url=url, host="magaza.com",
                  son_fiyat=fiyat, durum=durum))
    db.commit()


def _izlemeli_uyari(db, tur="HEDEF"):
    w = izleme(db, urun(db, ad="Telefon"), hedef=40000)
    a = Alert(user_id=w.user_id, watch_id=w.id, tur=tur, baslik="🎯 Telefon",
              mesaj="39.000 TL — hedefin altında")
    db.add(a)
    db.commit()
    return w, a


@pytest.mark.asyncio
async def test_izlemeli_hedef_uyarisi_klavyeyle_gider(db):
    w, _ = _izlemeli_uyari(db)
    _kaynak(db, w.product, "https://magaza.com/pahali", 41000)
    _kaynak(db, w.product, "https://magaza.com/ucuz", 39000)
    izleme_id = w.id

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1

    klavye = postaci.klavyeler[0]
    assert klavye is not None
    dugmeler = [d for satir in klavye for d in satir]
    # Adres, web/CLI'daki "Mağazaya git" ile aynı kaynaktan: en ucuz kaynak.
    assert [d["url"] for d in dugmeler if "url" in d] == ["https://magaza.com/ucuz"]
    kodlar = [d["callback_data"] for d in dugmeler if "callback_data" in d]
    assert kodlar == [f"hd:{izleme_id}", f"ss:{izleme_id}:7"]
    # Metin klavyeden etkilenmez.
    assert "Telefon" in postaci.gonderilenler[0][1]


@pytest.mark.asyncio
async def test_magaza_adresi_yoksa_baglanti_dugmesi_cikmaz(db):
    """Alınabilir kaynak yok → `url` düğmesi yok, hedef/sustur yine var."""
    w, _ = _izlemeli_uyari(db)
    _kaynak(db, w.product, "https://magaza.com/tukendi", 30000, durum="STOKTA_YOK")
    izleme_id = w.id

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1

    dugmeler = [d for satir in postaci.klavyeler[0] for d in satir]
    assert not any("url" in d for d in dugmeler)
    assert [d["callback_data"] for d in dugmeler] == [f"hd:{izleme_id}",
                                                      f"ss:{izleme_id}:7"]


@pytest.mark.asyncio
async def test_izlemesi_silinmis_uyari_dugmesiz_gider(db):
    w, a = _izlemeli_uyari(db)
    uyari_id = a.id
    db.delete(w)
    db.commit()
    db.expire_all()
    assert db.get(Alert, uyari_id).watch is None

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert postaci.klavyeler == [None]
    assert "Telefon" in postaci.gonderilenler[0][1]


@pytest.mark.asyncio
async def test_izlemesiz_set_uyarisi_dugmesiz_gider(db):
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, watch_id=None, tur="SET_HEDEF",
                 baslik="Set", mesaj="Bütçenin altında"))
    db.commit()

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert postaci.klavyeler == [None]


@pytest.mark.asyncio
async def test_aiogram_postacisi_klavyeyi_yalnizca_verilince_ekler():
    from keepmoney.bot.uygulama import AiogramPostaci

    class KaydedenBot:
        def __init__(self):
            self.cagrilar = []

        async def send_message(self, chat_id, metin, **kw):
            self.cagrilar.append(kw)

    bot = KaydedenBot()
    postaci = AiogramPostaci(bot)
    assert await postaci.gonder("1", "metin") is True
    assert await postaci.gonder("1", "metin",
                                klavye=kartlar.uyari_klavyesi(7, "https://m.com/u"))

    assert bot.cagrilar[0] == {"parse_mode": "Markdown"}
    markup = bot.cagrilar[1]["reply_markup"]
    assert markup.inline_keyboard[0][0].url == "https://m.com/u"
    assert markup.inline_keyboard[1][1].callback_data == "ss:7:7"


class _HataliBot:
    """Sıradaki her `send_message` çağrısında listedeki sonucu verir:
    None = başarılı, "400" = TelegramBadRequest, "429" = TelegramRetryAfter."""

    def __init__(self, *sonuclar):
        self.sonuclar = list(sonuclar)
        self.cagrilar = []

    async def send_message(self, chat_id, metin, **kw):
        from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
        from aiogram.methods import SendMessage

        self.cagrilar.append(kw)
        sonuc = self.sonuclar.pop(0)
        yontem = SendMessage(chat_id=chat_id, text=metin)
        if sonuc == "400":
            raise TelegramBadRequest(method=yontem, message="Bad Request: wrong url")
        if sonuc == "429":
            raise TelegramRetryAfter(method=yontem, message="Too Many Requests",
                                     retry_after=7)


_UYARI_KLAVYESI = kartlar.uyari_klavyesi(7, "https://m.com/u")


@pytest.mark.asyncio
async def test_klavye_reddedilirse_ayni_metin_klavyesiz_gider():
    """Telegram klavyeyi reddederse (400) uyarı yine gitsin:
    aynı metin bir kez klavyesiz denenir."""
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _HataliBot("400", None)
    assert await AiogramPostaci(bot).gonder("1", "metin", klavye=_UYARI_KLAVYESI) is True
    assert len(bot.cagrilar) == 2
    assert "reply_markup" in bot.cagrilar[0]
    assert bot.cagrilar[1] == {"parse_mode": "Markdown"}


@pytest.mark.asyncio
async def test_klavyeli_ve_klavyesiz_gonderim_basarisizsa_false():
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _HataliBot("400", "400")
    assert await AiogramPostaci(bot).gonder("1", "metin", klavye=_UYARI_KLAVYESI) is False
    assert len(bot.cagrilar) == 2


@pytest.mark.asyncio
async def test_klavyeli_gonderimde_429_ikinci_deneme_yapmaz():
    from keepmoney.bot.gonderici import SonraDene
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _HataliBot("429", None)
    with pytest.raises(SonraDene) as hata:
        await AiogramPostaci(bot).gonder("1", "metin", klavye=_UYARI_KLAVYESI)
    assert hata.value.bekle_sn == 7
    assert len(bot.cagrilar) == 1


@pytest.mark.asyncio
async def test_klavyesiz_ikinci_denemede_429_sonra_dene_yukseltir():
    from keepmoney.bot.gonderici import SonraDene
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _HataliBot("400", "429")
    with pytest.raises(SonraDene):
        await AiogramPostaci(bot).gonder("1", "metin", klavye=_UYARI_KLAVYESI)
    assert len(bot.cagrilar) == 2


@pytest.mark.asyncio
async def test_klavyesiz_gonderim_hatasinda_ikinci_deneme_yok():
    from keepmoney.bot.uygulama import AiogramPostaci

    bot = _HataliBot("400", None)
    assert await AiogramPostaci(bot).gonder("1", "metin") is False
    assert len(bot.cagrilar) == 1


@pytest.mark.asyncio
async def test_klavyesiz_uyari_eski_postaciyla_calisir(db):
    """Klavye parametresi bilmeyen postacı: düğmesiz uyarı ona
    `gonder(chat_id, metin)` olarak gider, kırılmaz."""
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="DIP", baslik="b", mesaj="m"))
    db.commit()

    class EskiPostaci:
        def __init__(self):
            self.gonderilenler = []

        async def gonder(self, chat_id, metin):
            self.gonderilenler.append((chat_id, metin))
            return True

    postaci = EskiPostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert len(postaci.gonderilenler) == 1


@pytest.mark.asyncio
async def test_klavye_kurulamazsa_uyari_duz_metin_gider(db, monkeypatch):
    """Düğmeler süs: mağaza adresi çözülürken hata çıkarsa uyarı yine gider,
    deneme sayacı yanmaz."""
    from keepmoney.servisler import uyari as uyari_svc

    _izlemeli_uyari(db)

    def patla(_):
        raise RuntimeError("bozuk ortaklık kuralı")

    monkeypatch.setattr(uyari_svc, "magaza_url", patla)
    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert postaci.klavyeler == [None]
    assert db.query(Alert).one().telegram_deneme == 0


@pytest.mark.asyncio
async def test_ayni_uyari_iki_kez_gonderilmez(db):
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="DIP", baslik="b", mesaj="m"))
    db.commit()

    postaci = SahtePostaci()
    await bekleyenleri_gonder(db, postaci)
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert len(postaci.gonderilenler) == 1


@pytest.mark.asyncio
async def test_gonderim_basarisizsa_bayrak_cevrilmez(db):
    """Sonraki turda yeniden denensin — uyarı kaybolmamalı."""
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="HEDEF", baslik="b", mesaj="m"))
    db.commit()

    assert await bekleyenleri_gonder(db, SahtePostaci(basarili=False)) == 0
    assert db.query(Alert).one().telegram_gonderildi is False

    # Telegram düzelince gönderilir
    assert await bekleyenleri_gonder(db, SahtePostaci()) == 1


@pytest.mark.asyncio
async def test_telegram_baglamamis_kullanici_atlanir(db):
    """Uyarı web'de duruyor; her turda yeniden denenmesin diye bayrak çevrilir."""
    u = User(email="a@x.com", password_hash="x", telegram_chat_id=None)
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="HEDEF", baslik="b", mesaj="m"))
    db.commit()

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert postaci.gonderilenler == []
    assert db.query(Alert).one().telegram_gonderildi is True


@pytest.mark.asyncio
async def test_tur_basina_limit(db):
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    for i in range(10):
        db.add(Alert(user_id=u.id, tur="HEDEF", baslik=f"b{i}", mesaj="m"))
    db.commit()

    assert await bekleyenleri_gonder(db, SahtePostaci(), limit=4) == 4
    assert db.query(Alert).filter(
        Alert.telegram_gonderildi.is_(False)).count() == 6


# ─────────────────── Markdown enjeksiyonu ───────────────────

def test_urun_adindaki_markdown_kacirilir(db):
    """Ürün adı KAZINMIŞ HTML'den gelir — saldırganın kontrolünde.
    Kaçırılmazsa mağaza sayfası bot mesajına kimlik avı köprüsü sokabilir.

    Ad kartta KALIN yazılıyor: v1 kalının içinde kaçış işlemez, bu yüzden
    metinde ters bölü aramak yetmez — Telegram'ın göreceği sonuca bakılır."""
    ad = "[BEDAVA](https://kotu.site) *ürün*"
    w = izleme(db, urun(db, ad, fiyat=100))
    metin = kartlar.urun_karti(w, None, "yorum")
    duz, varliklar = _telegram_md1_coz(metin)       # hata = gönderilemez
    assert not [v for v in varliklar if v[0] == "baglanti"]
    assert duz.split("\n", 1)[0] == ad, "ad ekranda değişmiş görünüyor"


def test_liste_metninde_de_kacirilir(db):
    ad = "Ürün `kod` _italik_ [x] *y*"
    w = izleme(db, urun(db, ad, fiyat=100))
    metin = kartlar.liste_metni([w])
    duz, varliklar = _telegram_md1_coz(metin)
    assert not [v for v in varliklar if v[0] in ("italik", "kod", "baglanti")]
    assert f"• #{w.id} {ad} — " in duz, "ad ekranda değişmiş görünüyor"


def test_md_kacir_tum_ozel_karakterleri_kapsar():
    assert kartlar.md_kacir("_*`[]") == "\\_\\*\\`\\[\\]"


def test_normal_metin_bozulmaz():
    assert kartlar.md_kacir("Kingston Beast 32GB DDR5") == "Kingston Beast 32GB DDR5"


# ── Uyarı mesajı: Telegram'ın ESKİ Markdown ayrıştırıcısı ─────────
# Uyarılar `parse_mode="Markdown"` (v1) ile gidiyor. Başlık ve gövde kazınmış
# ürün adı, satıcı adı ve kullanıcının set adını HAM taşıyor. Ölçüldü:
# "Kingston_Fury" gibi bir ad ayrıştırma hatası verip uyarıyı 5 denemeden
# sonra düşürüyordu; `[tıkla](https://...)` ise tıklanabilir köprü üretiyordu.
#
# Metinde ters bölü aramak YETMEZ: v1 varlık İÇİNDE kaçış işlemez (kalın
# başlığın içindeki `\_` ekranda ters bölüyle görünür, `\*` kalını erken
# kapatır). Bu yüzden testler Telegram'ın (tdlib `parse_markdown`) v1
# kurallarını taklit eden küçük bir ayrıştırıcıdan geçirip SONUCA bakıyor.

def _telegram_md1_coz(metin: str) -> tuple[str, list[tuple]]:
    """tdlib v1 Markdown ayrıştırıcısının sadeleştirilmiş kopyası.

    Kurallar: varlık DIŞINDA `\\` yalnızca `_ * \\` [` önünde kaçıştır;
    `_ * \\`` varlığı aynı karakterle kapanır ve İÇİNDE kaçış işlenmez;
    `[metin](url)` köprüdür. Kapanmayan varlık = Telegram'ın 400 hatası.
    (``` blokları burada gerekmediği için taklit edilmedi.)
    """
    duz: list[str] = []
    varliklar: list[tuple] = []
    i, n = 0, len(metin)
    adlar = {"*": "kalin", "_": "italik", "`": "kod"}
    while i < n:
        c = metin[i]
        if c == "\\" and i + 1 < n and metin[i + 1] in "_*`[":
            duz.append(metin[i + 1])
            i += 2
            continue
        if c not in "_*`[":
            duz.append(c)
            i += 1
            continue
        son = "]" if c == "[" else c
        i += 1
        bas = len(duz)
        while i < n and metin[i] != son:
            duz.append(metin[i])
            i += 1
        if i == n:
            raise ValueError(f"Can't find end of the entity ({c!r}, {bas})")
        i += 1
        icerik = "".join(duz[bas:])
        if c == "[":
            if i < n and metin[i] == "(":
                kapanis = metin.find(")", i)
                if kapanis == -1:
                    raise ValueError("köprü adresi kapanmıyor")
                varliklar.append(("baglanti", icerik, metin[i + 1:kapanis]))
                i = kapanis + 1
        elif icerik:
            varliklar.append((adlar[c], icerik))
    return "".join(duz), varliklar


class _SahteUyari:
    def __init__(self, baslik: str, mesaj: str):
        self.baslik = baslik
        self.mesaj = mesaj


_KOTU_BASLIK = "🎯 Kingston_Fury *Beast* [tıkla](https://kotu.example) `x`"
_KOTU_MESAJ = ("45.000 TL · Satıcı_[Mağaza] *ucuz*\n"
               "[tıkla](https://kotu.example) set: `benim_setim`")


@pytest.mark.parametrize("baslik, mesaj", [
    ("🎯 Kingston_Fury", "45.000 TL · Kingston_Store"),
    (_KOTU_BASLIK, _KOTU_MESAJ),
    ("*", "]"),
    ("**a**", "\\_"),
])
def test_uyari_mesaji_telegram_v1_ile_gecerli_ve_kopru_uretmiyor(baslik, mesaj):
    metin = kartlar.uyari_mesaji(_SahteUyari(baslik, mesaj))

    duz, varliklar = _telegram_md1_coz(metin)   # ayrıştırma hatası = kırmızı

    assert not [v for v in varliklar if v[0] == "baglanti"], (
        "kazınmış metin tıklanabilir köprü üretti")
    assert not [v for v in varliklar if v[0] in ("italik", "kod")], (
        "kazınmış metin biçimlendirme üretti")
    ilk, govde = duz.split("\n", 1)
    assert ilk == baslik, "başlık ekranda değişmiş görünüyor"
    # Gövde ekranda özgün metinle AYNI görünmeli — `]` dahil (v1 `\\]`'yi
    # kaçış saymaz; kaçırılsaydı ters bölü görünürdü).
    assert govde == mesaj, "gövde ekranda değişmiş görünüyor"


def test_uyari_basligi_kalin_kaliyor():
    metin = kartlar.uyari_mesaji(_SahteUyari(_KOTU_BASLIK, _KOTU_MESAJ))
    _, varliklar = _telegram_md1_coz(metin)
    kalin = "".join(v[1] for v in varliklar if v[0] == "kalin")
    # `*` kalın içinde yazılamaz (v1'de kalını kapatır) — yalnızca o
    # karakter kalın dışında, kaçışlı olarak duruyor; geri kalan HER ŞEY kalın.
    assert kalin == _KOTU_BASLIK.replace("*", "")


def test_sade_uyari_basligi_eskisi_gibi_kalin():
    assert kartlar.uyari_mesaji(_SahteUyari("🎯 Ürün", "45.000 TL")) == (
        "*🎯 Ürün*\n45.000 TL")


@pytest.mark.asyncio
async def test_gonderilen_uyari_kacisli_ama_vt_metni_ham(db):
    """Kaçış YALNIZCA Telegram'a çevirirken: web aynı kaydı ham gösteriyor."""
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="7")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="HEDEF", baslik=_KOTU_BASLIK,
                 mesaj=_KOTU_MESAJ))
    db.commit()

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    _, varliklar = _telegram_md1_coz(postaci.gonderilenler[0][1])
    assert not [v for v in varliklar if v[0] == "baglanti"]
    a = db.query(Alert).one()
    assert (a.baslik, a.mesaj) == (_KOTU_BASLIK, _KOTU_MESAJ)


# ── Pazar derinliği: iki yüz AYNI bilgiyi göstermeli ─────────────
# Kullanıcı Telegram'dan "dip bölgesi" mesajı alıp web'de "tek satıcı
# belirgin ucuz" uyarısını görüyorsa, bilgiyi eksik veren yüz güveni bozar.

class _SahteKaynak:
    def __init__(self, satici_sayisi=None, ikinci_fiyat=None, son_fiyat=None):
        self.satici_sayisi = satici_sayisi
        self.ikinci_fiyat = ikinci_fiyat
        self.son_fiyat = son_fiyat


class _SahteUrun:
    def __init__(self, sources, ad="Test Ürün", guncel_fiyat=40000.0):
        self.sources = sources
        self.ad = ad
        self.guncel_fiyat = guncel_fiyat
        self.guncel_satici = None
        self.puan = None
        self.yorum_sayisi = None


class _SahteIzleme:
    def __init__(self, urun):
        self.product = urun
        self.hedef_fiyat = None
        self.ek_maliyet = None        # F5 — kart etkin fiyatı okur


def test_kartta_pazar_derinligi_gorunur():
    urun = _SahteUrun([_SahteKaynak(satici_sayisi=14, ikinci_fiyat=41500.0,
                                    son_fiyat=38999.0)])
    metin = kartlar.urun_karti(_SahteIzleme(urun), None, "yorum")
    assert "14 satıcı" in metin
    assert "41.500" in metin


def test_kartta_aykiri_fiyat_uyarisi_cikar():
    """Web'deki uyarının Telegram karşılığı."""
    urun = _SahteUrun([_SahteKaynak(satici_sayisi=9, ikinci_fiyat=52000.0,
                                    son_fiyat=4000.0)])
    metin = kartlar.urun_karti(_SahteIzleme(urun), None, "yorum")
    assert "Tek satıcı belirgin ucuz" in metin


def test_makul_farkta_uyari_cikmaz():
    urun = _SahteUrun([_SahteKaynak(satici_sayisi=9, ikinci_fiyat=46000.0,
                                    son_fiyat=40000.0)])
    metin = kartlar.urun_karti(_SahteIzleme(urun), None, "yorum")
    assert "belirgin ucuz" not in metin


def test_pazar_verisi_yoksa_satir_hic_cikmaz():
    """Toplayıcı olmayan üründe boş bir '🏪' satırı gürültüdür."""
    urun = _SahteUrun([_SahteKaynak()])
    assert "🏪" not in kartlar.urun_karti(_SahteIzleme(urun), None, "yorum")


# ── Link ile ürün ekleme (telefondan asıl kullanım) ───────────────
#
# Bot ürünü listeliyor, hedefini değiştiriyor, susturuyor ve siliyordu ama
# EKLEYEMİYORDU: telefondayken yeni ürün için bilgisayara gitmek gerekiyordu.


@pytest.mark.parametrize("metin, beklenen_url, beklenen_hedef", [
    ("https://magaza.com/urun", "https://magaza.com/urun", None),
    ("https://magaza.com/urun 45000", "https://magaza.com/urun", 45000.0),
    # Kullanıcı fiyatı SİTEDEKİ GİBİ yazar: binlik nokta, kuruş virgül.
    ("https://magaza.com/urun 45.000", "https://magaza.com/urun", 45000.0),
    ("https://magaza.com/urun 45.000,50", "https://magaza.com/urun", 45000.5),
    ("https://magaza.com/urun 45000,50", "https://magaza.com/urun", 45000.5),
    # Telegram linki cümlenin içine gömüyor.
    ("şuna bak https://magaza.com/urun fiyatı düştü", "https://magaza.com/urun", None),
    # Takip parametreleri korunur: kanonik URL'yi `izleme_svc` üretiyor.
    ("https://magaza.com/u?utm_source=x", "https://magaza.com/u?utm_source=x", None),
])
def test_link_ve_hedef_ayiklanir(metin, beklenen_url, beklenen_hedef):
    url, hedef = kartlar.link_ve_hedef(metin)
    assert url == beklenen_url
    assert hedef == beklenen_hedef


def test_sifir_hedef_yok_sayilir():
    """`gt=0` doğrulaması serviste var; bot da anlamsız değeri hiç göndermesin."""
    _, hedef = kartlar.link_ve_hedef("https://magaza.com/urun 0")
    assert hedef is None


def test_eklendi_metni_fiyatin_sonra_gelecegini_soyler(db):
    """Ürünü ekleyen istek sayfayı ÇEKMEZ (K56); bunu söylemezsek kullanıcı
    fiyat görünmeyince ürünü bozuk sanar."""
    w = izleme(db, urun(db, "Ekran Kartı"), hedef=45000)
    metin = kartlar.eklendi_metni(w, 45000, "İlk fiyat birkaç dakika içinde okunacak")
    assert "Takibe alındı" in metin
    assert "Ekran Kartı" in metin
    assert "45.000,00" in metin
    assert "birkaç dakika" in metin


def test_eklendi_metni_hedefsiz_de_calisir(db):
    w = izleme(db, urun(db, "Kulaklık"))
    metin = kartlar.eklendi_metni(w, None, "İlk fiyat birkaç dakika içinde okunacak")
    assert "Takibe alındı" in metin
    assert "Hedef" not in metin


def test_yardim_link_yapistirmayi_anlatir():
    """Yardım metni "siteye link yapıştır" diyordu — bot ekleyemediği için
    doğruydu. Artık ekleyebiliyor; metin de onu söylemeli."""
    assert "linki buraya yapıştır" in kartlar.YARDIM


@pytest.mark.parametrize("metin, eslesmeli", [
    ("https://magaza.com/u", True),
    ("şuna bak https://magaza.com/u fiyatı düştü", True),   # cümle içinde
    ("bak:\nhttps://magaza.com/u", True),                   # ikinci satırda
    ("ekran kartı", False),                                 # arama olmalı
    ("/liste", False),                                      # komut olmalı
])
def test_link_filtresi_gomulu_baglantiyi_de_yakalar(metin, eslesmeli):
    """Handler filtresi ile ayıklayıcı AYNI deseni kullanmalı.

    Önce `F.text.regexp(...)` kullanılıyordu ve ÖLÇÜLDÜ: aiogram onu
    `re.match` ile uyguluyor, yani deseni metnin başına sabitliyor. Cümle
    içine gömülü link — Telegram'da en yaygın biçim — handler'a hiç
    ulaşmıyor, arama handler'ına düşüp "ürün bulamadım" cevabı alıyordu.
    """
    from types import SimpleNamespace

    from aiogram import F

    filtre = F.text.func(lambda t: bool(kartlar.LINK.search(t or ""))).resolve
    assert bool(filtre(SimpleNamespace(text=metin))) is eslesmeli


# ── Ölü düğme koruması ────────────────────────────────────────────


def test_her_dugmenin_handleri_var():
    """Klavyeler `dr:` (Duraklat) ve `he:` (Elle yaz) üretiyordu ama bu iki
    kodun HANDLER'I YOKTU: kullanıcı basıyor, Telegram dönen çarkı gösterip
    susuyordu. "JSX'te düğme var" ile "düğme çalışıyor" arasındaki farkın bot
    tarafındaki hâli.

    Bu test iki listeyi karşılaştırıyor: klavyelerin ÜRETTİĞİ kodlar ve
    dispatcher'ın KAYITLI olduğu kodlar. Yeni bir düğme eklenip handler'ı
    unutulursa burası kırmızıya döner.
    """
    import pathlib
    import re

    kok = pathlib.Path(__file__).resolve().parents[1] / "keepmoney" / "bot"
    uretilen = set(re.findall(r'callback_data": f"([a-z]+):',
                              (kok / "kartlar.py").read_text(encoding="utf-8")))
    islenen = set(re.findall(r'F\.data\.startswith\("([a-z]+):',
                             (kok / "uygulama.py").read_text(encoding="utf-8")))

    assert uretilen, "klavyelerde hiç callback bulunamadı — desen değişmiş olabilir"
    eksik = uretilen - islenen
    assert not eksik, f"handler'ı olmayan düğme kodları: {sorted(eksik)}"


def test_duraklat_dugmesi_durumu_yansitir():
    """Basınca metin değişmeli: 'Duraklat' ↔ 'Devam ettir'."""
    aktifken = kartlar.urun_klavyesi(1, aktif=True)
    duraklatilmisken = kartlar.urun_klavyesi(1, aktif=False)
    def metinler(klavye):
        return [d["text"] for satir in klavye for d in satir]

    assert any("Duraklat" in t for t in metinler(aktifken))
    assert any("Devam ettir" in t for t in metinler(duraklatilmisken))


# ── Yüzde düşüş kısayolu (BACKLOG E5) ──────────────────────────────


def test_urun_klavyesi_yuzde_dugmesini_uretir():
    klavye = kartlar.urun_klavyesi(7, aktif=True)
    kodlar = [d["callback_data"] for satir in klavye for d in satir]
    assert "yz:7:15" in kodlar


@pytest.mark.asyncio
async def test_yuzde_dugmesi_dusus_yuzdesini_kurar_ve_webde_gorunur(motor, db, monkeypatch):
    """Kabul ölçütü: "bottan kurulan kural webde görünüyor".

    Handler'ın içindeki tek iş `izleme_svc.guncelle(..., dusus_yuzdesi=...)`
    çağrısı — web PATCH'inin (BACKLOG E3, `IzlemeGuncelleIstegi`) kullandığı
    AYNI fonksiyon, aynı `GUNCELLENEBILIR` beyaz listesi (MIMARI K13). Web
    ucunun bu alanı doğru serileştirdiği kendi testleriyle zaten kanıtlı
    (E3/E4 — `izlemeler.py::detay()`); burada asıl doğrulanması gereken BOT
    tarafının doğru alanı doğru değerle DB'ye yazdığı. Bu dosyada başka
    hiçbir test bir `uygulama.py` handler'ını doğrudan çalıştırmıyor (yalnız
    `test_her_dugmenin_handleri_var` statik bir eşleşme kontrolü) — burada
    gerçekten çalıştırıyoruz çünkü ölçüt "DB'ye yazıldı", "kod eşleşiyor" değil.

    Handler kendi `SessionLocal()`ını açıyor (bkz. `db.py` — üretim kodu DI
    almıyor); bu, test fikstürünün `db` oturumundan FARKLI bir bağlantı
    demek. `motor` StaticPool bellek-içi motoru, `uygulama.SessionLocal`ı
    ona yamamak testin ve handler'ın AYNI şemaya yazıp okumasını sağlıyor
    (bkz. test_baglam_doldur.py'deki aynı desen)."""
    from types import SimpleNamespace

    from sqlalchemy.orm import sessionmaker

    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))

    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    cevaplar: list[tuple[str | None, bool]] = []

    async def cevapla(text=None, show_alert=False):
        cevaplar.append((text, show_alert))

    cb = SimpleNamespace(
        data=f"yz:{w.id}:15",
        message=SimpleNamespace(chat=SimpleNamespace(id="99")),
        answer=cevapla,
    )

    await uygulama.yuzde_dususu(cb)

    db.expire_all()
    assert db.query(Watch).filter(Watch.id == w.id).one().dusus_yuzdesi == 15
    assert cevaplar == [("%15 düşünce haber vereceğim", False)]


# ── Elle hedef girişi (ForceReply akışı) ──────────────────────────


def test_hedef_istegi_urun_kimligini_tasir():
    """Durum süreç belleğinde TUTULMUYOR: hangi ürün olduğu, kullanıcının
    yanıtladığı mesajın içinde duruyor. Bot yeniden başlasa da akış bozulmaz."""
    metin = kartlar.hedef_iste_metni(42)
    assert kartlar.hedef_isteginden_id(metin) == 42


def test_baska_mesaja_verilen_yanit_hedef_sayilmaz():
    """Kullanıcı rastgele bir mesajı yanıtlarsa hedef yazılmamalı."""
    assert kartlar.hedef_isteginden_id("merhaba #42") is None
    assert kartlar.hedef_isteginden_id("") is None


@pytest.mark.parametrize("metin, beklenen", [
    ("45000", 45000.0),
    ("45.000", 45000.0),
    ("45.000,50", 45000.5),
    ("45000,5", 45000.5),
    (" 45000 ₺ ", 45000.0),
    ("45000 TL", 45000.0),
    ("bilmiyorum", None),
    ("", None),
    ("0", None),          # anlamsız hedef
    ("-5", None),
])
def test_sayi_cozumu(metin, beklenen):
    assert kartlar.sayi_coz(metin) == beklenen


def test_hedef_kondu_metni_kalan_farki_soyler(db):
    w = izleme(db, urun(db, "Ekran Kartı", fiyat=50000), hedef=45000)
    izleme_svc.izlemeleri_isle(db, [w])
    metin = kartlar.hedef_kondu_metni(w, 45000)
    assert "45.000,00" in metin
    assert "kaldı" in metin


def test_hedef_kondu_metni_hedefteyse_soyler(db):
    w = izleme(db, urun(db, "Kulaklık", fiyat=4000), hedef=5000)
    izleme_svc.izlemeleri_isle(db, [w])
    assert "HEDEFTE" in kartlar.hedef_kondu_metni(w, 5000)


# ── Kuyruk tıkanması: kalıcı başarısızlık herkesi durduruyordu ────
#
# ÖLÇÜLDÜ (düzeltmeden önce): gönderici başarısız uyarıyı sonsuza kadar
# yeniden deniyor, sorgu ise `created_at`e göre sıralı ve `limit`li. Bir
# kullanıcı botu bloklarsa Telegram KALICI hata döner; o uyarılar hiç
# temizlenmez ve zamanla kuyruğun başını doldurur. 30 tıkalı uyarı + 1 yeni
# uyarıyla 5 tur koşuldu: yeni uyarı BİR KEZ BİLE denenmedi.
#
# Yani tek bir kullanıcının davranışı, ürünün ana değer teslimini HERKES
# için durduruyordu — üstelik sessizce: süreç çalışmaya devam ediyor.

class _SecmeliPostaci:
    """Belirli bir chat'e gönderim HER ZAMAN başarısız (bot bloklanmış)."""

    def __init__(self, basarisiz_chat: str):
        self.basarisiz_chat = basarisiz_chat
        self.gonderilenler: list[tuple[str, str]] = []

    async def gonder(self, chat_id: str, metin: str,
                     klavye: list[list[dict]] | None = None) -> bool:
        if chat_id == self.basarisiz_chat:
            return False
        self.gonderilenler.append((chat_id, metin))
        return True


def _tikali_kuyruk(db):
    """Kuyruğun başı, botu bloklamış kullanıcının ESKİ uyarılarıyla dolu."""
    from datetime import timedelta

    from keepmoney.bot.gonderici import TUR_BASINA_LIMIT
    from keepmoney.zaman import utc_simdi

    engelleyen = User(email="engel@o.com", password_hash="x",
                      telegram_chat_id="111")
    normal = User(email="normal@o.com", password_hash="x",
                  telegram_chat_id="222")
    db.add_all([engelleyen, normal])
    db.commit()

    simdi = utc_simdi()
    for i in range(TUR_BASINA_LIMIT):
        db.add(Alert(user_id=engelleyen.id, tur="DIP", baslik=f"eski{i}",
                     mesaj="m", okundu=False, telegram_gonderildi=False,
                     created_at=simdi - timedelta(days=2, minutes=i)))
    db.add(Alert(user_id=normal.id, tur="DIP", baslik="YENI", mesaj="m",
                 okundu=False, telegram_gonderildi=False, created_at=simdi))
    db.commit()
    return normal


async def test_bir_kullanicinin_engellemesi_digerlerini_DURDURMUYOR(db):
    """Asıl regresyon. Deneme sayacı olmadan `gonderilenler` boş kalır."""
    from keepmoney.bot.gonderici import TELEGRAM_AZAMI_DENEME, bekleyenleri_gonder

    _tikali_kuyruk(db)
    p = _SecmeliPostaci("111")

    for _ in range(TELEGRAM_AZAMI_DENEME + 1):
        await bekleyenleri_gonder(db, p)

    assert p.gonderilenler, (
        "tıkalı kuyruk yüzünden diğer kullanıcının uyarısı hiç denenmedi")
    assert p.gonderilenler[0][0] == "222"


async def test_esigi_asan_uyari_GONDERILDI_isaretlenmiyor(db):
    """Veri dürüstlüğü: gönderilmedi. Uyarı web arayüzünde durmalı."""
    from keepmoney.bot.gonderici import TELEGRAM_AZAMI_DENEME, bekleyenleri_gonder

    _tikali_kuyruk(db)
    p = _SecmeliPostaci("111")
    for _ in range(TELEGRAM_AZAMI_DENEME + 2):
        await bekleyenleri_gonder(db, p)

    engelli = (db.query(Alert)
               .filter(Alert.baslik.like("eski%")).all())
    assert all(a.telegram_gonderildi is False for a in engelli)
    assert all(a.telegram_deneme >= TELEGRAM_AZAMI_DENEME for a in engelli)


async def test_gecici_hata_hemen_birakilmiyor(db):
    """Eşiğin diğer yarısı: kısa bir Telegram kesintisi kaybolmamalı.
    İlk denemede bırakılsaydı geçici hata kalıcı kayıp olurdu."""
    from keepmoney.bot.gonderici import bekleyenleri_gonder

    u = User(email="a@o.com", password_hash="x", telegram_chat_id="333")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="DIP", baslik="b", mesaj="m",
                 okundu=False, telegram_gonderildi=False))
    db.commit()

    kesinti = _SecmeliPostaci("333")
    await bekleyenleri_gonder(db, kesinti)          # 1. deneme: başarısız
    uyari = db.query(Alert).one()
    assert uyari.telegram_deneme == 1
    assert uyari.telegram_gonderildi is False

    duzeldi = _SecmeliPostaci("yok")                # kesinti bitti
    await bekleyenleri_gonder(db, duzeldi)
    db.expire_all()
    assert db.query(Alert).one().telegram_gonderildi is True


async def test_basarili_gonderim_sayaci_ARTIRMIYOR(db):
    from keepmoney.bot.gonderici import bekleyenleri_gonder

    u = User(email="b@o.com", password_hash="x", telegram_chat_id="444")
    db.add(u)
    db.commit()
    db.add(Alert(user_id=u.id, tur="DIP", baslik="b", mesaj="m",
                 okundu=False, telegram_gonderildi=False))
    db.commit()

    await bekleyenleri_gonder(db, _SecmeliPostaci("yok"))
    uyari = db.query(Alert).one()
    assert uyari.telegram_gonderildi is True
    assert uyari.telegram_deneme == 0


# ── Kart başlıkları ve dış veri: Telegram v1 ile ekranda AYNI ─────
#
# ÖLÇÜLDÜ (düzeltmeden önce): kart başlıkları `md_kacir` çıktısını kalının
# İÇİNE koyuyordu. Adında `_` olan ürün ekranda ters bölüyle görünüyor,
# adında `*` olan ürünün kartı ise "can't parse entities" ile HİÇ
# gönderilemiyordu. E-posta ve kazınmış satıcı adı da kaçışsızdı:
# `ali_veli@x.com` ile bağlanan kullanıcıya onay mesajı gidemiyordu.

_KOTU_ADLAR = [
    "Kingston_Fury Beast",
    "Ürün *yıldızlı* [16GB] `x`",
    "[BEDAVA](https://kotu.example)",
    "*",
    "a\\_b",
]


def _v1_temiz(metin: str) -> tuple[str, list[tuple]]:
    """v1 ile ayrıştırır; köprü ya da kalın dışı biçim üretmediğini doğrular."""
    duz, varliklar = _telegram_md1_coz(metin)   # ayrıştırma hatası = kırmızı
    assert not [v for v in varliklar if v[0] in ("italik", "kod", "baglanti")], (
        "dış veri biçim/köprü üretti")
    return duz, varliklar


@pytest.mark.parametrize("ad", _KOTU_ADLAR)
def test_urun_karti_basligi_v1_ile_ozgun_ad(ad):
    urun_ = _SahteUrun([], ad=ad)
    duz, _ = _v1_temiz(kartlar.urun_karti(_SahteIzleme(urun_), None, "yorum"))
    assert duz.split("\n", 1)[0] == ad


@pytest.mark.parametrize("ad", _KOTU_ADLAR)
def test_eklendi_metni_basligi_v1_ile_ozgun_ad(ad):
    duz, _ = _v1_temiz(kartlar.eklendi_metni(
        _SahteIzleme(_SahteUrun([], ad=ad)), None,
        "İlk fiyat birkaç dakika içinde okunacak"))
    assert duz.split("\n", 1)[0] == f"✅ Takibe alındı: {ad}"


@pytest.mark.parametrize("ad", _KOTU_ADLAR)
def test_hedef_kondu_metni_basligi_v1_ile_ozgun_ad(ad):
    duz, _ = _v1_temiz(kartlar.hedef_kondu_metni(
        _SahteIzleme(_SahteUrun([], ad=ad)), 100))
    assert duz.split("\n", 1)[0] == f"🎯 {ad}"


def test_kart_basligi_kalin_kaliyor():
    _, varliklar = _v1_temiz(kartlar.urun_karti(
        _SahteIzleme(_SahteUrun([], ad="Kingston_Fury")), None, "yorum"))
    assert ("kalin", "Kingston_Fury") in varliklar


def test_kart_basligi_kirpma_korunur():
    ad = "A_" * 100
    duz, _ = _v1_temiz(kartlar.urun_karti(
        _SahteIzleme(_SahteUrun([], ad=ad)), None, "yorum"))
    baslik = duz.split("\n", 1)[0]
    assert baslik == ad[:59] + "…"


@pytest.mark.parametrize("satici", ["Kingston_Store", "Satıcı_[Mağaza] *ucuz*",
                                    "[tıkla](https://kotu.example)"])
def test_urun_kartinda_satici_v1_ile_ozgun(satici):
    urun_ = _SahteUrun([], ad="Ürün")
    urun_.guncel_satici = satici
    duz, _ = _v1_temiz(kartlar.urun_karti(_SahteIzleme(urun_), None, "yorum"))
    assert f"  ·  {satici}" in duz


@pytest.mark.parametrize("eposta", ["ali_veli@x.com", "a*b@x.com", "[a]@x.com"])
def test_baglama_ve_karsilama_epostasi_v1_ile_ozgun(eposta):
    for metin in (kartlar.baglama_basarili(eposta),
                  kartlar.karsilama(True, eposta)):
        duz, _ = _v1_temiz(metin)
        assert eposta in duz


def test_karsilama_ve_baglama_metinleri_v1_ile_gecerli():
    for metin in (kartlar.karsilama(False), kartlar.baglama_basarisiz(),
                  kartlar.YARDIM):
        _telegram_md1_coz(metin)


@pytest.mark.parametrize("metin", ["inf", "1e400", "nan", "9" * 400])
def test_sonsuz_hedef_kabul_edilmez(metin):
    """`float()` "inf"/"nan" ve taşan sayıyı kabul ediyor — hedef olamaz."""
    assert kartlar.sayi_coz(metin) is None
    assert kartlar.link_ve_hedef(f"https://magaza.com/u {metin}")[1] is None


# ── Grup sohbeti: bot YALNIZCA özel sohbette çalışır ──────────────
#
# ÖLÇÜLDÜ (düzeltmeden önce): `/start <token>` grupta da hesabı bağlıyordu
# (kimlik `chat.id` ile çözülüyor); bağlandıktan sonra gruptaki HERKES
# düğmelerle izleme silebiliyor, `/liste` ile kişisel veriyi görebiliyordu.
# Testler gerçek dispatcher'dan geçer (filtreler dahil); ağa çıkmayan bir
# oturum Telegram'a giden istekleri kaydeder.

def _kayit_oturumu():
    from aiogram.client.session.base import BaseSession

    class _KayitOturumu(BaseSession):
        def __init__(self):
            super().__init__()
            self.istekler: list = []

        async def make_request(self, bot, method, timeout=None):
            self.istekler.append(method)
            return True

        async def close(self):
            pass

        async def stream_content(self, *a, **k):     # pragma: no cover
            yield b""

    return _KayitOturumu()


def _guncelleme(sohbet_turu: str, *, metin: str | None = None,
                veri: str | None = None):
    from datetime import UTC, datetime

    from aiogram.types import CallbackQuery, Chat, Message, Update
    from aiogram.types import User as TgKullanici

    kimse = TgKullanici(id=5, is_bot=False, first_name="x")
    sohbet = Chat(id=99 if sohbet_turu == "private" else -100, type=sohbet_turu)
    mesaj = Message(message_id=1, date=datetime.now(UTC), chat=sohbet,
                    from_user=kimse, text=metin or "kart")
    if veri is None:
        return Update(update_id=1, message=mesaj)
    return Update(update_id=1, callback_query=CallbackQuery(
        id="1", from_user=kimse, chat_instance="c", data=veri, message=mesaj))


@pytest.fixture
def bot_ortami(motor, monkeypatch):
    """Dispatcher + kayıt oturumu; handler'lar test DB'sini kullanır ve hangi
    servis çağrılarının yapıldığı kaydedilir."""
    from aiogram import Bot

    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))
    cagrilar: list[str] = []
    for ad in ("telegram_dogrula", "chat_id_ile"):
        asil = getattr(uygulama.kullanici_svc, ad)

        def sarmal(*a, _asil=asil, _ad=ad, **k):
            cagrilar.append(_ad)
            return _asil(*a, **k)

        monkeypatch.setattr(uygulama.kullanici_svc, ad, sarmal)
    oturum = _kayit_oturumu()
    bot = Bot(token="42:TEST", session=oturum)
    return uygulama.dp, bot, oturum, cagrilar


@pytest.mark.asyncio
@pytest.mark.parametrize("tur", ["group", "supergroup"])
@pytest.mark.parametrize("metin", ["/start abc123", "/start"])
async def test_grupta_baglama_yapilmaz_ozel_sohbet_istenir(bot_ortami, tur, metin):
    dp, bot, oturum, cagrilar = bot_ortami
    await dp.feed_update(bot, _guncelleme(tur, metin=metin))
    assert "telegram_dogrula" not in cagrilar, "grupta bağlama denendi"
    assert len(oturum.istekler) == 1
    assert "özel sohbet" in oturum.istekler[0].text


@pytest.mark.asyncio
@pytest.mark.parametrize("metin", ["/liste", "/durum", "/yardim", "kart",
                                   "https://magaza.com/u"])
async def test_grupta_mesajlar_islenmez(bot_ortami, metin):
    dp, bot, oturum, cagrilar = bot_ortami
    await dp.feed_update(bot, _guncelleme("group", metin=metin))
    assert cagrilar == [], "grupta hesap çözüldü"
    assert oturum.istekler == [], "grupta yanıt verildi"


@pytest.mark.asyncio
@pytest.mark.parametrize("veri", ["sl:1", "hs:1:100", "ss:1:7", "yz:1:15",
                                  "dr:1", "hd:1", "he:1"])
async def test_grupta_dugmeler_islenmez(bot_ortami, veri):
    from aiogram.methods import AnswerCallbackQuery

    dp, bot, oturum, cagrilar = bot_ortami
    await dp.feed_update(bot, _guncelleme("group", veri=veri))
    assert cagrilar == [], "grupta düğme işlendi"
    # Dönen çark kalmasın diye düğmeye kısa bir ret yanıtı verilir.
    assert [type(i) for i in oturum.istekler] == [AnswerCallbackQuery]


@pytest.mark.asyncio
async def test_ozel_sohbette_isleyiciler_calisir(bot_ortami):
    """Kontrol: filtre her şeyi kesmiyor."""
    dp, bot, oturum, cagrilar = bot_ortami
    await dp.feed_update(bot, _guncelleme("private", metin="/liste"))
    assert cagrilar == ["chat_id_ile"]
    assert len(oturum.istekler) == 1


# ── Düğme verisi: sınır değerler handler'ı çökertmesin ───────────
#
# ÖLÇÜLDÜ (düzeltmeden önce): `float("inf")`/"nan"/negatif hedef kabul
# ediliyordu; `ss:<id>:99999999999` `timedelta` taşmasıyla handler'ı
# çökertiyordu. Düğme verisi istemciden gelir — elle üretilebilir.

def _sahte_cb(veri: str):
    from types import SimpleNamespace

    cevaplar: list[tuple[str | None, bool]] = []

    async def cevapla(text=None, show_alert=False):
        cevaplar.append((text, show_alert))

    cb = SimpleNamespace(data=veri, answer=cevapla,
                         message=SimpleNamespace(chat=SimpleNamespace(id="99")))
    return cb, cevaplar


@pytest.mark.asyncio
@pytest.mark.parametrize("on_ek, kuyruk", [
    ("hs", "inf"), ("hs", "nan"), ("hs", "-5"), ("hs", "0"), ("hs", "1e400"),
    ("hs", "abc"), ("ss", "-1"), ("ss", "0"), ("ss", "1.5"), ("ss", "abc"),
    ("yz", "-15"), ("yz", "0"), ("yz", "15.5"), ("yz", "nan"),
])
async def test_gecersiz_dugme_degeri_reddedilir(motor, db, monkeypatch, on_ek, kuyruk):
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))
    w = izleme(db, urun(db, "Ürün", fiyat=1000), hedef=500)
    cb, cevaplar = _sahte_cb(f"{on_ek}:{w.id}:{kuyruk}")
    isleyici = {"hs": uygulama.hedef_secildi, "ss": uygulama.sustur,
                "yz": uygulama.yuzde_dususu}[on_ek]

    await isleyici(cb)

    assert cevaplar == [(uygulama.GECERSIZ_DEGER, True)]
    db.expire_all()
    w2 = db.query(Watch).filter(Watch.id == w.id).one()
    assert (w2.hedef_fiyat, w2.sustur_bitis, w2.dusus_yuzdesi) == (500, None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("veri", ["sl:abc", "dr:-1", "hd:", "he:x", "hs:1"])
async def test_bozuk_dugme_kimligi_reddedilir(motor, monkeypatch, veri):
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))
    cb, cevaplar = _sahte_cb(veri)
    isleyici = {"sl": uygulama.sil, "dr": uygulama.duraklat,
                "hd": uygulama.hedef_menusu, "he": uygulama.hedef_elle,
                "hs": uygulama.hedef_secildi}[veri[:2]]
    await isleyici(cb)
    assert cevaplar == [(uygulama.GECERSIZ_DEGER, True)]


@pytest.mark.asyncio
async def test_tasan_susturma_handleri_cokertmez(motor, db, monkeypatch):
    """Ayrıştırılabilen ama servisin kabul edemeyeceği değer: servis
    istisnası (bugün `timedelta` taşması, servis doğrulaması gelince
    `IzlemeHatasi`) kullanıcıya "geçersiz değer" olarak döner."""
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    cb, cevaplar = _sahte_cb(f"ss:{w.id}:99999999999")
    await uygulama.sustur(cb)
    assert cevaplar == [(uygulama.GECERSIZ_DEGER, True)]


@pytest.mark.asyncio
async def test_servis_dogrulama_hatasi_gecersiz_deger_olarak_doner(
        motor, db, monkeypatch):
    """Servis sınır dışı değeri `IzlemeHatasi` ile reddettiğinde kullanıcı
    "ürün listende yok" gibi YANLIŞ bir sebep görmemeli."""
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "SessionLocal", sessionmaker(bind=motor))

    def reddet(*a, **k):
        raise uygulama.izleme_svc.IzlemeHatasi("dusus_yuzdesi aralık dışı")

    monkeypatch.setattr(uygulama.izleme_svc, "guncelle", reddet)
    w = izleme(db, urun(db, "Ürün", fiyat=1000))
    cb, cevaplar = _sahte_cb(f"yz:{w.id}:150")
    await uygulama.yuzde_dususu(cb)
    assert cevaplar == [(uygulama.GECERSIZ_DEGER, True)]

    # Gerçekten olmayan izleme ise sebep doğru kalır.
    cb, cevaplar = _sahte_cb("yz:987654:15")
    await uygulama.yuzde_dususu(cb)
    assert cevaplar == [("Bu ürün listende yok", True)]


# ── Outbox: gönderilen ikinci kez gitmesin, 429 sayaç yakmasın ────

class _Coktu(BaseException):
    """Süreç ölümü taklidi — `except Exception` yakalayamaz."""


class _IkincideCokenPostaci:
    def __init__(self):
        self.gonderilenler: list[tuple[str, str]] = []

    async def gonder(self, chat_id: str, metin: str,
                     klavye: list[list[dict]] | None = None) -> bool:
        if self.gonderilenler:
            raise _Coktu
        self.gonderilenler.append((chat_id, metin))
        return True


@pytest.mark.asyncio
async def test_tur_ortasinda_cokme_gonderileni_yeniden_gondermez(db, monkeypatch):
    """ÖLÇÜLDÜ (düzeltmeden önce): commit yalnızca turun sonundaydı; süreç
    ortada ölünce gönderilmiş uyarılar sonraki turda YENİDEN gidiyordu."""
    u = User(email="a@x.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    for i in range(3):
        db.add(Alert(user_id=u.id, tur="DIP", baslik=f"b{i}", mesaj="m"))
    db.commit()

    with pytest.raises(_Coktu):
        await bekleyenleri_gonder(db, _IkincideCokenPostaci())
    db.rollback()                                   # commit edilmeyen kaybolur

    gonderilen = db.query(Alert).filter(Alert.telegram_gonderildi.is_(True)).count()
    assert gonderilen == 1, "gönderilmiş uyarı kalıcılaşmadı — yeniden gidecek"

    # Çökme anında gönderilmekte olan uyarının kirası commit edilmişti: süre
    # dolana kadar hiçbir süreç onu almaz (gönderilip gönderilmediği
    # bilinmiyor), dokunulmamış üçüncü uyarı ise hemen gider.
    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1

    from datetime import timedelta

    from keepmoney.bot import gonderici
    from keepmoney.zaman import utc_simdi

    sonra = utc_simdi() + timedelta(minutes=gonderici.GONDERIM_KIRASI_DK + 1)
    monkeypatch.setattr(gonderici, "utc_simdi", lambda: sonra)
    assert await bekleyenleri_gonder(db, postaci) == 1     # kira doldu, devralındı
    assert len(postaci.gonderilenler) == 2


class _SahteBot:
    """`AiogramPostaci`nin gördüğü Telegram: 429 döndürür."""

    def __init__(self, retry_after: int = 30):
        self.retry_after = retry_after
        self.denemeler = 0

    async def send_message(self, chat_id, metin, parse_mode=None):
        from aiogram.exceptions import TelegramRetryAfter
        from aiogram.methods import SendMessage

        self.denemeler += 1
        raise TelegramRetryAfter(
            method=SendMessage(chat_id=chat_id, text=metin),
            message="Too Many Requests", retry_after=self.retry_after)


@pytest.mark.asyncio
async def test_hiz_siniri_deneme_sayacini_artirmaz_ve_turu_durdurur(db):
    """ÖLÇÜLDÜ (düzeltmeden önce): 429 kalıcı hata gibi sayılıyordu; birikmiş
    uyarılar 5 hız sınırı turunda Telegram'a hiç gitmeden bırakılıyordu."""
    from keepmoney.bot.gonderici import TELEGRAM_AZAMI_DENEME
    from keepmoney.bot.uygulama import AiogramPostaci

    u = User(email="a@x.com", password_hash="x", telegram_chat_id="1")
    db.add(u)
    db.commit()
    for i in range(3):
        db.add(Alert(user_id=u.id, tur="DIP", baslik=f"b{i}", mesaj="m"))
    db.commit()

    bot = _SahteBot()
    postaci = AiogramPostaci(bot)
    for _ in range(TELEGRAM_AZAMI_DENEME + 1):
        assert await bekleyenleri_gonder(db, postaci) == 0

    # Tur ilk 429'da durur: kalanlar zorlanmaz.
    assert bot.denemeler == TELEGRAM_AZAMI_DENEME + 1
    db.expire_all()
    uyarilar = db.query(Alert).all()
    assert all(a.telegram_deneme == 0 for a in uyarilar)
    assert all(a.telegram_gonderildi is False for a in uyarilar)

    # Sınır kalkınca hepsi gider.
    assert await bekleyenleri_gonder(db, SahtePostaci()) == 3


@pytest.mark.asyncio
async def test_aiogram_postaci_kalici_hatada_false_doner():
    """Geriye uyumluluk: 429 dışındaki hata eskisi gibi `False` (sayaç artar)."""
    from keepmoney.bot.uygulama import AiogramPostaci

    class _BozukBot:
        async def send_message(self, *a, **k):
            raise RuntimeError("Forbidden: bot was blocked by the user")

    assert await AiogramPostaci(_BozukBot()).gonder("1", "m") is False


@pytest.mark.asyncio
async def test_token_yokken_bot_cikmaz_bosta_bekler(monkeypatch):
    """Token yokken süreç hemen çıkarsa compose onu sonsuza dek yeniden
    başlatır. Çıkmamalı; durdurma işareti gelince temiz dönmeli."""
    import asyncio

    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "bot_olustur", lambda: None)
    gorev = asyncio.create_task(uygulama.calistir())
    await asyncio.sleep(0.2)
    assert not gorev.done()

    gorev.cancel()
    with pytest.raises(asyncio.CancelledError):
        await gorev


# ── Çoklu worker: uyarı gönderim kirası ─────────────────────────
#
# İki zamanlayıcı süreci aynı bekleyen uyarıyı Telegram'a iki kez
# göndermemeli. Her uyarı göndermeden önce koşullu UPDATE ile
# sahipleniliyor (`gonderici._sahiplen`); testler üretim oturumuyla
# (`autoflush=False`) ve İKİ ayrı oturumla koşuyor.

@pytest.fixture
def iki_oturum(motor):
    a = sessionmaker(bind=motor, autoflush=False)()
    b = sessionmaker(bind=motor, autoflush=False)()
    yield a, b
    a.close()
    b.close()


def _bekleyen_uyari(db, kira_bitis=None) -> int:
    u = User(email="kira@o.com", password_hash="x", telegram_chat_id="555")
    db.add(u)
    db.commit()
    a = Alert(user_id=u.id, tur="DIP", baslik="b", mesaj="m",
              gonderim_kira_bitis=kira_bitis)
    db.add(a)
    db.commit()
    return a.id


def _uyari_durumu(motor, uyari_id):
    s = sessionmaker(bind=motor)()
    try:
        a = s.get(Alert, uyari_id)
        return a.telegram_gonderildi, a.telegram_deneme, a.gonderim_kira_bitis
    finally:
        s.close()


async def test_iki_oturum_ayni_uyariyi_yalnizca_bir_kez_gonderir(iki_oturum, motor):
    """Asıl yarış: A gönderirken (Telegram çağrısı sürerken) B'nin turu
    başlıyor. B uyarıyı ne seçmeli ne göndermeli."""
    from keepmoney.bot.gonderici import bekleyenleri_gonder

    db_a, db_b = iki_oturum
    uyari_id = _bekleyen_uyari(db_a)
    postaci_b = SahtePostaci()
    b_sonucu = {}

    class AraydaBTuruKosanPostaci(SahtePostaci):
        async def gonder(self, chat_id, metin, klavye=None):
            b_sonucu["gonderilen"] = await bekleyenleri_gonder(db_b, postaci_b)
            return await super().gonder(chat_id, metin)

    postaci_a = AraydaBTuruKosanPostaci()
    assert await bekleyenleri_gonder(db_a, postaci_a) == 1

    assert b_sonucu["gonderilen"] == 0
    assert postaci_b.gonderilenler == []
    assert len(postaci_a.gonderilenler) == 1
    gonderildi, _, kira = _uyari_durumu(motor, uyari_id)
    assert gonderildi is True and kira is None


async def test_sahiplenme_ikinci_oturumda_sifir_satir(iki_oturum, motor):
    """Seçimi geçmiş eski bir listeyle gelen süreç de gönderemez: kapı
    koşullu UPDATE."""
    from keepmoney.bot.gonderici import _sahiplen

    db_a, db_b = iki_oturum
    uyari_id = _bekleyen_uyari(db_a)

    assert _sahiplen(db_a, uyari_id) is True
    assert _sahiplen(db_b, uyari_id) is False
    assert _uyari_durumu(motor, uyari_id)[2] is not None


async def test_basarisiz_gonderimde_kira_hemen_birakilir_ve_yeniden_denenir(
        iki_oturum, motor):
    from keepmoney.bot.gonderici import bekleyenleri_gonder

    db_a, db_b = iki_oturum
    uyari_id = _bekleyen_uyari(db_a)

    assert await bekleyenleri_gonder(db_a, SahtePostaci(basarili=False)) == 0
    assert _uyari_durumu(motor, uyari_id) == (False, 1, None), \
        "başarısız gönderimde bayrak çevrildi ya da kira kaldı"

    # Sonraki tur — başka bir süreçte bile olsa — hemen yeniden dener.
    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db_b, postaci) == 1
    assert _uyari_durumu(motor, uyari_id)[0] is True


async def test_hiz_sinirinda_kira_birakilir_sayac_artmaz(iki_oturum, motor):
    from keepmoney.bot.gonderici import SonraDene, bekleyenleri_gonder

    db_a, _ = iki_oturum
    uyari_id = _bekleyen_uyari(db_a)

    class SinirliPostaci:
        async def gonder(self, chat_id, metin, klavye=None):
            raise SonraDene(3)

    assert await bekleyenleri_gonder(db_a, SinirliPostaci()) == 0
    assert _uyari_durumu(motor, uyari_id) == (False, 0, None)


async def test_suresi_dolmus_sahiplenme_devralinir(iki_oturum, motor):
    """Gönderirken çöken sürecin kirası süre dolunca başkasına geçer."""
    from datetime import timedelta

    from keepmoney.bot.gonderici import bekleyenleri_gonder
    from keepmoney.zaman import utc_simdi

    db_a, _ = iki_oturum
    uyari_id = _bekleyen_uyari(db_a, kira_bitis=utc_simdi() - timedelta(seconds=1))

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db_a, postaci) == 1
    assert _uyari_durumu(motor, uyari_id)[0] is True


async def test_suresi_dolmamis_sahiplenmedeki_uyari_gonderilmez(iki_oturum, motor):
    from datetime import timedelta

    from keepmoney.bot.gonderici import GONDERIM_KIRASI_DK, bekleyenleri_gonder
    from keepmoney.zaman import utc_simdi

    db_a, _ = iki_oturum
    baskasinin = utc_simdi() + timedelta(minutes=GONDERIM_KIRASI_DK - 1)
    uyari_id = _bekleyen_uyari(db_a, kira_bitis=baskasinin)

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db_a, postaci) == 0
    assert postaci.gonderilenler == []
    assert _uyari_durumu(motor, uyari_id) == (False, 0, baskasinin)


# ─────────────── iletim ertelemesi ve dürüst gecikme (A3) ───────────────
# Sessiz saat uyarının YAZILMASINI değil İLETİMİNİ yönetir: worker uyarıyı
# `iletim_sonrasi` dolu yazar, gönderici o an gelene kadar seçmez. Saat
# `gonderici.utc_simdi` yamalanarak sabitlenir (07:59 / 08:00 sınırı).

# TR 08:00 = UTC 05:00 (Türkiye sabit UTC+3)
_SABAH_TR_0800 = datetime(2026, 12, 3, 5, 0)


def _saati_sabitle(monkeypatch, an: datetime) -> None:
    from keepmoney.bot import gonderici
    monkeypatch.setattr(gonderici, "utc_simdi", lambda: an)


def _ertelenmis_uyari(db, iletim_sonrasi, created_at=None, baslik="b",
                      chat_id="321") -> int:
    u = db.query(User).filter(User.telegram_chat_id == chat_id).first()
    if u is None:
        u = User(email=f"{chat_id}@o.com", password_hash="x",
                 telegram_chat_id=chat_id)
        db.add(u)
        db.commit()
    a = Alert(user_id=u.id, tur="DIP", baslik=baslik, mesaj="m",
              iletim_sonrasi=iletim_sonrasi,
              created_at=created_at or _SABAH_TR_0800 - timedelta(hours=6))
    db.add(a)
    db.commit()
    return a.id


async def test_iletim_zamani_gelmemis_uyari_iletilmez_ve_dokunulmaz(
        db, motor, monkeypatch):
    uyari_id = _ertelenmis_uyari(db, _SABAH_TR_0800)
    _saati_sabitle(monkeypatch, _SABAH_TR_0800 - timedelta(hours=3))

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert postaci.gonderilenler == []
    assert _uyari_durumu(motor, uyari_id) == (False, 0, None), \
        "ertelenmiş uyarının bayrağı, sayacı ya da kirası değişti"


async def test_iletim_sinirin_bir_dakika_oncesinde_hayir_tam_sinirda_evet(
        db, motor, monkeypatch):
    """07:59 hayır / 08:00 evet: karşılaştırma `<= şimdi`."""
    uyari_id = _ertelenmis_uyari(db, _SABAH_TR_0800)

    _saati_sabitle(monkeypatch, _SABAH_TR_0800 - timedelta(minutes=1))
    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert _uyari_durumu(motor, uyari_id) == (False, 0, None)

    _saati_sabitle(monkeypatch, _SABAH_TR_0800)
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert len(postaci.gonderilenler) == 1
    assert _uyari_durumu(motor, uyari_id) == (True, 0, None)


async def test_iletim_sonrasi_null_ise_hemen_iletilir(db, monkeypatch):
    _ertelenmis_uyari(db, None)
    _saati_sabitle(monkeypatch, _SABAH_TR_0800 - timedelta(hours=5))
    assert await bekleyenleri_gonder(db, SahtePostaci()) == 1


async def test_zamani_gelmemis_eski_uyari_yeni_uyarinin_onunu_kesmez(
        db, monkeypatch):
    """Sorgu `created_at` sıralı ve `limit`li: ertelenmiş eski uyarı
    seçilip atlansaydı `limit=1`de yeni uyarı hiç gönderilmezdi."""
    simdi = _SABAH_TR_0800 - timedelta(hours=2)
    _ertelenmis_uyari(db, _SABAH_TR_0800, baslik="eski-ertelenmis",
                      created_at=simdi - timedelta(hours=1))
    _ertelenmis_uyari(db, None, baslik="yeni-hemen",
                      created_at=simdi - timedelta(minutes=1))
    _saati_sabitle(monkeypatch, simdi)

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci, limit=1) == 1
    assert "yeni-hemen" in postaci.gonderilenler[0][1]
    # Ertelenmiş olan hâlâ bekliyor
    assert db.query(Alert).filter(Alert.baslik == "eski-ertelenmis").one(
        ).telegram_gonderildi is False


async def test_ertelenmis_uyarinin_gecikmesi_metne_yansir(db, monkeypatch):
    """Gönderici yaş önekini İLETİM anına göre hesaplar."""
    yazilma = _SABAH_TR_0800 - timedelta(days=3, hours=2)
    _ertelenmis_uyari(db, None, created_at=yazilma, baslik="🎯 Ürün")
    _saati_sabitle(monkeypatch, _SABAH_TR_0800)

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert postaci.gonderilenler[0][1] == "3 gün önce: *🎯 Ürün*\nm"


class _YasliUyari(_SahteUyari):
    def __init__(self, baslik: str, mesaj: str, created_at):
        super().__init__(baslik, mesaj)
        self.created_at = created_at


@pytest.mark.parametrize("yas, onek", [
    (timedelta(hours=12, minutes=1), "12 saat önce: "),
    (timedelta(hours=13, minutes=59), "13 saat önce: "),
    (timedelta(hours=23, minutes=59), "23 saat önce: "),
    (timedelta(hours=24), "1 gün önce: "),
    (timedelta(days=3, hours=23), "3 gün önce: "),
])
def test_on_iki_saatten_eski_uyari_yasla_baslar(yas, onek):
    simdi = datetime(2026, 12, 3, 9, 0)
    metin = kartlar.uyari_mesaji(
        _YasliUyari("🎯 Ürün", "45.000 TL", simdi - yas), simdi=simdi)
    assert metin == f"{onek}*🎯 Ürün*\n45.000 TL"


@pytest.mark.parametrize("yas", [timedelta(0), timedelta(hours=8),
                                 timedelta(hours=12)])
def test_on_iki_saat_ve_alti_metin_aynen(yas):
    simdi = datetime(2026, 12, 3, 9, 0)
    metin = kartlar.uyari_mesaji(
        _YasliUyari("🎯 Ürün", "45.000 TL", simdi - yas), simdi=simdi)
    assert metin == "*🎯 Ürün*\n45.000 TL"


def test_yas_oneki_markdowni_bozmaz():
    simdi = datetime(2026, 12, 3, 9, 0)
    metin = kartlar.uyari_mesaji(
        _YasliUyari(_KOTU_BASLIK, _KOTU_MESAJ, simdi - timedelta(days=2)),
        simdi=simdi)

    duz, varliklar = _telegram_md1_coz(metin)   # ayrıştırma hatası = kırmızı

    assert not [v for v in varliklar if v[0] in ("baglanti", "italik", "kod")]
    ilk, govde = duz.split("\n", 1)
    assert ilk == "2 gün önce: " + _KOTU_BASLIK
    assert govde == _KOTU_MESAJ
    kalin = "".join(v[1] for v in varliklar if v[0] == "kalin")
    assert kalin == _KOTU_BASLIK.replace("*", ""), "önek kalına karışmamalı"

# ─────────── uçtan uca: worker sessiz saatte yazar, gönderici sabah iletir ───────────

async def test_uctan_uca_sessiz_saatte_yazilan_uyari_sabah_iletilir(db, monkeypatch):
    """K69: worker TR 02:00'de uyarıyı YAZAR; gönderici TR 07:59'da iletmez,
    TR 08:00'de iletir. Aynı gece ACİL uyarı hemen iletilir."""
    from keepmoney import uyari_uretimi, worker
    from keepmoney.zaman import sessiz_saat_mi as gercek_sessiz
    from keepmoney.zaman import tr_saat

    tr_0200 = _SABAH_TR_0800 - timedelta(hours=6)
    monkeypatch.setattr(uyari_uretimi, "utc_simdi", lambda: tr_0200)
    monkeypatch.setattr(uyari_uretimi, "sessiz_saat_mi",
                        lambda b, s, dt=None: gercek_sessiz(b, s, dt or tr_0200))
    assert tr_saat(tr_0200).hour == 2                       # önkoşul

    u = User(email="uc@x.com", password_hash="x", telegram_chat_id="808")
    normal = Product(ad="Normal", guncel_fiyat=45000.0, guncel_satici="M")
    acil = Product(ad="Acil", guncel_fiyat=30000.0, guncel_satici="M")
    db.add_all([u, normal, acil])
    db.commit()
    db.add_all([Watch(user_id=u.id, product_id=normal.id, hedef_fiyat=50000),
                Watch(user_id=u.id, product_id=acil.id, hedef_fiyat=50000,
                      acil_fiyat=35000)])
    db.commit()

    t = worker.Tarayici(db, cekici=None)
    assert t.uyari_uret(normal, eski_fiyat=None) == 1
    assert t.uyari_uret(acil, eski_fiyat=None) == 1
    db.commit()

    postaci = SahtePostaci()

    # TR 02:00 — yalnızca acil gider; normal uyarı yazılmış ama bekliyor.
    _saati_sabitle(monkeypatch, tr_0200)
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert "ACİL" in postaci.gonderilenler[0][1]

    # TR 07:59 — hâlâ sessiz saat.
    _saati_sabitle(monkeypatch, _SABAH_TR_0800 - timedelta(minutes=1))
    assert await bekleyenleri_gonder(db, postaci) == 0

    # TR 08:00 — normal uyarı iletilir (yaş öneki yok: 6 saat).
    _saati_sabitle(monkeypatch, _SABAH_TR_0800)
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert len(postaci.gonderilenler) == 2
    assert postaci.gonderilenler[1][1].startswith("*🎯 Normal*")
    assert db.query(Alert).filter(Alert.telegram_gonderildi.is_(False)).count() == 0

async def test_uctan_uca_gece_acil_ertelenmis_hedefi_de_hemen_iletir(db, monkeypatch):
    """K69: 02:00 normal HEDEF (ertelenmiş) + 03:00 ACİL → gönderici 03:00'te
    ikisini de (oluşturulma sırasıyla) iletir; 08:00'de iletilecek bir şey
    kalmaz."""
    from keepmoney import uyari_uretimi, worker
    from keepmoney.zaman import sessiz_saat_mi as gercek_sessiz

    def worker_saati(an):
        monkeypatch.setattr(uyari_uretimi, "utc_simdi", lambda: an)
        monkeypatch.setattr(uyari_uretimi, "sessiz_saat_mi",
                            lambda b, s, dt=None: gercek_sessiz(b, s, dt or an))

    tr_0200 = _SABAH_TR_0800 - timedelta(hours=6)
    tr_0300 = _SABAH_TR_0800 - timedelta(hours=5)

    u = User(email="gece@x.com", password_hash="x", telegram_chat_id="909")
    p = Product(ad="Kart", guncel_fiyat=45000.0, guncel_satici="M")
    db.add_all([u, p])
    db.commit()
    db.add(Watch(user_id=u.id, product_id=p.id, hedef_fiyat=50000,
                 acil_fiyat=40000))
    db.commit()
    t = worker.Tarayici(db, cekici=None)

    worker_saati(tr_0200)
    assert t.uyari_uret(p, eski_fiyat=None) == 1
    db.commit()

    worker_saati(tr_0300)
    p.guncel_fiyat = 39000.0
    db.commit()
    assert t.uyari_uret(p, eski_fiyat=45000.0) == 1
    db.commit()

    postaci = SahtePostaci()
    _saati_sabitle(monkeypatch, tr_0300)
    assert await bekleyenleri_gonder(db, postaci) == 2
    assert postaci.gonderilenler[0][1].startswith("*🎯 Kart*")
    assert "ACİL" in postaci.gonderilenler[1][1]

    _saati_sabitle(monkeypatch, _SABAH_TR_0800)
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert len(postaci.gonderilenler) == 2


# ─────────────── çok eski uyarı iletilmez (F3) ───────────────
# Worker ile bot elle açılıyor: bot günler sonra açılınca eski "hedefte"
# uyarısı Telegram'a gidiyordu. `ILETIM_EN_COK_GUN` günden eski uyarı
# sorguda elenir; ona hiç dokunulmaz.

def _telegramsiz_uyari(db, created_at, baslik="b") -> int:
    u = db.query(User).filter(User.email == "telegramsiz@o.com").first()
    if u is None:
        u = User(email="telegramsiz@o.com", password_hash="x",
                 telegram_chat_id=None)
        db.add(u)
        db.commit()
    a = Alert(user_id=u.id, tur="HEDEF", baslik=baslik, mesaj="m",
              created_at=created_at)
    db.add(a)
    db.commit()
    return a.id


def test_iletim_siniri_fiyat_eskiligiyle_ayni_kaynaktan():
    from keepmoney.bot.gonderici import ILETIM_EN_COK_GUN
    from keepmoney.servisler.urun import FIYAT_ESKI_GUN

    assert ILETIM_EN_COK_GUN == FIYAT_ESKI_GUN == 7


async def test_sekiz_gunluk_uyari_iletilmez_ve_dokunulmaz(db, motor, monkeypatch):
    uyari_id = _ertelenmis_uyari(
        db, None, created_at=_SABAH_TR_0800 - timedelta(days=8))
    _saati_sabitle(monkeypatch, _SABAH_TR_0800)

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert postaci.gonderilenler == []
    assert _uyari_durumu(motor, uyari_id) == (False, 0, None), \
        "eski uyarının bayrağı, sayacı ya da kirası değişti"


@pytest.mark.parametrize("yas", [timedelta(days=7), timedelta(days=6)])
async def test_yedi_gune_kadar_uyari_iletilir(db, motor, monkeypatch, yas):
    """Sınır dahil: tam 7 gün önceki uyarı hâlâ gider."""
    uyari_id = _ertelenmis_uyari(db, None, created_at=_SABAH_TR_0800 - yas)
    _saati_sabitle(monkeypatch, _SABAH_TR_0800)

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert _uyari_durumu(motor, uyari_id) == (True, 0, None)


async def test_eski_uyarilar_kuyrugun_basini_tikamaz(db, monkeypatch):
    """Sorgu `created_at` sıralı ve `limit`li: eski uyarılar seçilip
    atlansaydı `limit` kadar eski uyarı yeniyi turun dışına iterdi."""
    limit = 3
    for i in range(limit):
        _ertelenmis_uyari(db, None, baslik=f"eski{i}",
                          created_at=_SABAH_TR_0800 - timedelta(days=9, minutes=i))
    _ertelenmis_uyari(db, None, baslik="yeni",
                      created_at=_SABAH_TR_0800 - timedelta(minutes=5))
    _saati_sabitle(monkeypatch, _SABAH_TR_0800)

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci, limit=limit) == 1
    assert len(postaci.gonderilenler) == 1
    assert "yeni" in postaci.gonderilenler[0][1]


async def test_telegramsiz_kullanicinin_eski_uyarisinda_bayrak_cevrilmez(
        db, motor, monkeypatch):
    """Eski uyarı seçilmediği için "bağlı değil" dalına da gelmez; yeni
    uyarıda bayrak bugünkü gibi çevrilir."""
    eski = _telegramsiz_uyari(db, _SABAH_TR_0800 - timedelta(days=8), "eski")
    yeni = _telegramsiz_uyari(db, _SABAH_TR_0800 - timedelta(hours=1), "yeni")
    _saati_sabitle(monkeypatch, _SABAH_TR_0800)

    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert postaci.gonderilenler == []
    assert _uyari_durumu(motor, eski) == (False, 0, None)
    assert _uyari_durumu(motor, yeni) == (True, 0, None)


async def test_ertelenmis_ve_sinirin_altindaki_uyari_bugunku_gibi(
        db, motor, monkeypatch):
    """6 gün önce yazılmış, iletimi 08:00'e ertelenmiş: 07:59 hayır, 08:00
    evet — yaş kuralı ertelemeyi değiştirmez."""
    uyari_id = _ertelenmis_uyari(
        db, _SABAH_TR_0800, created_at=_SABAH_TR_0800 - timedelta(days=6))

    _saati_sabitle(monkeypatch, _SABAH_TR_0800 - timedelta(minutes=1))
    postaci = SahtePostaci()
    assert await bekleyenleri_gonder(db, postaci) == 0
    assert _uyari_durumu(motor, uyari_id) == (False, 0, None)

    _saati_sabitle(monkeypatch, _SABAH_TR_0800)
    assert await bekleyenleri_gonder(db, postaci) == 1
    assert _uyari_durumu(motor, uyari_id) == (True, 0, None)


async def test_secimden_sonra_eskiyen_uyari_sahiplenilmez(db, motor, monkeypatch):
    """İkinci kapı: `_sahiplen` da yaş koşulunu söyler."""
    from keepmoney.bot import gonderici

    uyari_id = _ertelenmis_uyari(
        db, None, created_at=_SABAH_TR_0800 - timedelta(days=8))
    _saati_sabitle(monkeypatch, _SABAH_TR_0800)
    assert gonderici._sahiplen(db, uyari_id) is False
    assert _uyari_durumu(motor, uyari_id) == (False, 0, None)

    _saati_sabitle(monkeypatch, _SABAH_TR_0800 - timedelta(days=2))
    assert gonderici._sahiplen(db, uyari_id) is True


# ── Bulgu 3: `/liste` Telegram sınırını aşmasın ──────────────────

def _uzun_liste(db, n: int = 60) -> list:
    """`n` uzun adlı (kırpılan, Markdown özel karakterli) izleme; liste
    satırları `izleme.izlemeler()` ile fiyat yaşı işlenmiş gelir."""
    for i in range(n):
        ad = f"Ürün {i:02d} _özel_ *işaretli* [uzun] " + "çok uzun ad " * 8
        izleme(db, urun(db, ad, fiyat=1000 + i), hedef=900 if i % 2 else 2000)
    return izleme_svc.izlemeler(db, db.query(User).first())


def test_liste_parcalari_60_uzun_adla_sinirin_altinda_ve_satirlar_ayni(db):
    izlemeler = _uzun_liste(db)
    tek = kartlar.liste_metni(izlemeler)
    assert kartlar._u16(tek) > kartlar.TELEGRAM_MESAJ_SINIRI    # gerçekten aşıyor

    parcalar = kartlar.liste_parcalari(izlemeler)
    assert len(parcalar) >= 2
    for p in parcalar:
        assert kartlar._u16(p) <= kartlar.LISTE_PARCA_SINIRI < kartlar.TELEGRAM_MESAJ_SINIRI
        # Her parça kendi başına geçerli Markdown v1 (varlık bölünmemiş) ve
        # adlardan köprü/italik/kod doğmamış.
        _duz, varliklar = _telegram_md1_coz(p)
        assert not [v for v in varliklar if v[0] in ("italik", "kod", "baglanti")]
    # Birleşim tek metinle aynı satırlar; başlık yalnızca ilk parçada.
    assert [s for p in parcalar for s in p.split("\n")] == tek.split("\n")
    assert parcalar[0].startswith("📋 *60 ürün izleniyor*")
    assert all("ürün izleniyor" not in p for p in parcalar[1:])
    assert all(p.startswith("• #") for p in parcalar[1:])


def test_liste_parcalari_kisa_listede_tek_parca_ve_bayt_bayt_ayni(db):
    izlemeler = _uzun_liste(db, n=3)
    assert kartlar.liste_parcalari(izlemeler) == [kartlar.liste_metni(izlemeler)]
    assert kartlar.liste_parcalari([]) == [kartlar.liste_metni([])]


def test_metni_parcala_sinirdan_uzun_tek_satiri_varlik_ortasindan_bolmez():
    """Savunma: liste satırı sınıra yaklaşmaz ama yine de tek satır sınırı
    aşarsa kalın varlık ve kaçış ortadan bölünmez."""
    satir = "a" * 30 + " *123456789* " + "b\\_" * 10
    parcalar = kartlar.metni_parcala(satir, sinir=35)
    assert "".join(parcalar) == satir
    for p in parcalar:
        assert kartlar._u16(p) <= 35
        _telegram_md1_coz(p)                 # hata = Telegram reddederdi
        assert not p.endswith("\\")


@pytest.mark.asyncio
async def test_liste_isleyicisi_her_parcayi_sirayla_gonderir(bot_ortami, db):
    from aiogram.methods import SendMessage

    dp, bot, oturum, _ = bot_ortami
    izlemeler = _uzun_liste(db)
    beklenen = kartlar.liste_parcalari(izlemeler)
    assert len(beklenen) >= 2

    await dp.feed_update(bot, _guncelleme("private", metin="/liste"))
    assert [type(i) for i in oturum.istekler] == [SendMessage] * len(beklenen)
    assert [i.text for i in oturum.istekler] == beklenen
    assert {i.parse_mode for i in oturum.istekler} == {"Markdown"}
