"""Kapanış denetiminde TESTSİZ bulunan üç ucun testleri.

NASIL BULUNDU: OpenAPI şemasındaki 37 uç, test dosyalarının tamamına karşı
tarandı. Üçü hiçbir testte geçmiyordu:

    POST   /api/uyarilar/hepsi-okundu
    POST   /api/auth/telegram/baglanti
    DELETE /api/auth/telegram

Üçü de arayüzde KULLANILIYOR (Bildirimler sayfasındaki "hepsini okundu"
düğmesi, Ayarlar sayfasındaki Telegram bağlama/kaldırma) — yani "kullanılmayan
kod" değil, sınanmayan kod. BACKLOG §1'in kuralı ("yeni davranışın testi
yoksa task kapanmaz") bu üçünden önce yazılmıştı; boşluk kapanıyor.

Üçünün de ASIL riski aynı: hepsi kullanıcıya ÖZEL veri üzerinde toplu iş
yapıyor. `hepsi-okundu` bir `UPDATE ... WHERE` — süzgeci eksik olsa BAŞKA
kullanıcıların uyarılarını da okundu işaretlerdi ve kimse fark etmezdi.
"""
from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from keepmoney.api.app import uygulama_olustur
from keepmoney.ayarlar import ayarlar
from keepmoney.db import Base, get_db
from keepmoney.models import Alert, Product, Source, User, Watch, WatchSet
from keepmoney.servisler import izleme as izleme_svc


@pytest.fixture
def oturum_fabrikasi(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def istemci(oturum_fabrikasi):
    app = uygulama_olustur()

    def test_db():
        db = oturum_fabrikasi()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(oturum_fabrikasi):
    s = oturum_fabrikasi()
    yield s
    s.close()


def kayit_ol(istemci, eposta="a@ornek.com") -> dict:
    istemci.post("/api/auth/kayit",
                 json={"eposta": eposta, "parola": "parola1234"})
    y = istemci.post("/api/auth/giris",
                     json={"eposta": eposta, "parola": "parola1234"})
    return {"Authorization": f"Bearer {y.json()['erisim_tokeni']}"}


def uyari_ekle(db, eposta: str, adet: int) -> None:
    k = db.query(User).filter(User.email == eposta).one()
    for i in range(adet):
        db.add(Alert(user_id=k.id, tur="DIP", baslik=f"b{i}",
                     mesaj="m", okundu=False))
    db.commit()


# ═════════════ POST /api/uyarilar/hepsi-okundu ═════════════

def test_hepsi_okundu_kendi_uyarilarini_isaretliyor(istemci, db):
    b = kayit_ol(istemci, "a@ornek.com")
    uyari_ekle(db, "a@ornek.com", 3)

    y = istemci.post("/api/uyarilar/hepsi-okundu", headers=b)
    assert y.status_code == 200
    assert y.json()["isaretlenen"] == 3
    assert istemci.get("/api/uyarilar/sayi", headers=b).json()["okunmamis"] == 0


def test_hepsi_okundu_BASKASININ_uyarilarina_dokunmuyor(istemci, db):
    """ASIL RİSK. Toplu `UPDATE ... WHERE` süzgeci eksik olsa bütün
    kullanıcıların uyarıları okundu olurdu ve hiçbir hata çıkmazdı —
    kullanıcılar yalnızca bildirimlerinin "kendiliğinden okunduğunu"
    görürdü. Sessiz veri bozulmasının ders kitabı hâli."""
    a = kayit_ol(istemci, "a@ornek.com")
    b = kayit_ol(istemci, "b@ornek.com")
    uyari_ekle(db, "a@ornek.com", 2)
    uyari_ekle(db, "b@ornek.com", 4)

    y = istemci.post("/api/uyarilar/hepsi-okundu", headers=a)
    assert y.json()["isaretlenen"] == 2, "yalnızca A'nınkiler işaretlenmeli"
    assert istemci.get("/api/uyarilar/sayi", headers=b).json()["okunmamis"] == 4


def test_hepsi_okundu_okunmamis_yokken_sifir_donuyor(istemci, db):
    """Hata değil: işaretlenecek bir şey olmaması normal bir durum."""
    b = kayit_ol(istemci)
    y = istemci.post("/api/uyarilar/hepsi-okundu", headers=b)
    assert y.status_code == 200
    assert y.json()["isaretlenen"] == 0


def test_hepsi_okundu_zaten_okunmuslari_tekrar_saymiyor(istemci, db):
    b = kayit_ol(istemci)
    uyari_ekle(db, "a@ornek.com", 2)
    istemci.post("/api/uyarilar/hepsi-okundu", headers=b)
    assert istemci.post("/api/uyarilar/hepsi-okundu",
                        headers=b).json()["isaretlenen"] == 0


def test_hepsi_okundu_kimliksiz_401(istemci):
    assert istemci.post("/api/uyarilar/hepsi-okundu").status_code == 401


# ═════════════ Telegram bağlama / kaldırma ═════════════

def test_telegram_baglanti_bot_yapilandirilmamissa_503(istemci, monkeypatch):
    """Sessizce boş bir link dönmek yerine AÇIK hata. Bot token'ı yokken
    üretilen link zaten hiçbir yere gitmezdi."""
    monkeypatch.setenv("KEEPMONEY_TELEGRAM_BOT_TOKEN", "")
    ayarlar.cache_clear()
    b = kayit_ol(istemci)
    try:
        y = istemci.post("/api/auth/telegram/baglanti", headers=b)
        assert y.status_code == 503
    finally:
        ayarlar.cache_clear()


def test_telegram_baglanti_deep_link_uretiyor(istemci, db, monkeypatch):
    """Bağlantı BOT ADINDAN kuruluyor, token'dan değil — sabit yazılıyken
    başka adla kayıtlı botlarda deep-link yanlış hesaba gidiyordu."""
    monkeypatch.setenv("KEEPMONEY_TELEGRAM_BOT_TOKEN", "123:sahte-token")
    monkeypatch.setenv("KEEPMONEY_TELEGRAM_BOT_ADI", "BaskaBotAdi")
    ayarlar.cache_clear()
    b = kayit_ol(istemci)
    try:
        y = istemci.post("/api/auth/telegram/baglanti", headers=b)
        assert y.status_code == 200
        baglanti = y.json()["baglanti"]
        assert baglanti.startswith("https://t.me/BaskaBotAdi?start=")
        assert y.json()["gecerlilik_dk"] == ayarlar().telegram_baglama_omru_dk

        # Token DB'ye yazılmış ve linktekiyle aynı olmalı; yoksa bot
        # doğrulayamaz ve bağlama sessizce çalışmaz.
        k = db.query(User).filter(User.email == "a@ornek.com").one()
        assert k.telegram_token == baglanti.split("start=")[1]
        assert k.telegram_token_biter is not None
    finally:
        ayarlar.cache_clear()


def test_telegram_baglanti_her_cagrida_YENI_token(istemci, db, monkeypatch):
    """Eski link üretildikten sonra yenisi istenirse eskisi ölmeli."""
    monkeypatch.setenv("KEEPMONEY_TELEGRAM_BOT_TOKEN", "123:sahte-token")
    ayarlar.cache_clear()
    b = kayit_ol(istemci)
    try:
        bir = istemci.post("/api/auth/telegram/baglanti", headers=b).json()
        iki = istemci.post("/api/auth/telegram/baglanti", headers=b).json()
        assert bir["baglanti"] != iki["baglanti"]
        k = db.query(User).filter(User.email == "a@ornek.com").one()
        assert k.telegram_token == iki["baglanti"].split("start=")[1]
    finally:
        ayarlar.cache_clear()


def test_telegram_kaldirinca_chat_id_ve_token_siliniyor(istemci, db):
    """Yarım silme, botun yazmaya devam etmesi demektir: `chat_id` kalırsa
    kullanıcı "bağlantıyı kaldırdım" der ama bildirim gelmeye devam eder."""
    b = kayit_ol(istemci)
    k = db.query(User).filter(User.email == "a@ornek.com").one()
    k.telegram_chat_id = "999"
    k.telegram_token = "eski-token"
    db.commit()

    assert istemci.delete("/api/auth/telegram", headers=b).status_code == 204

    db.expire_all()
    k = db.query(User).filter(User.email == "a@ornek.com").one()
    assert k.telegram_chat_id is None
    assert k.telegram_token is None
    assert k.telegram_token_biter is None


def test_telegram_kaldirma_bagli_degilken_de_204(istemci):
    """Idempotent: iki kez kaldırmak hata vermemeli."""
    b = kayit_ol(istemci)
    assert istemci.delete("/api/auth/telegram", headers=b).status_code == 204
    assert istemci.delete("/api/auth/telegram", headers=b).status_code == 204


@pytest.mark.parametrize("yontem,yol", [
    ("POST", "/api/auth/telegram/baglanti"),
    ("DELETE", "/api/auth/telegram"),
])
def test_telegram_uclari_kimliksiz_401(istemci, yontem, yol):
    assert istemci.request(yontem, yol).status_code == 401


# ═══════════ KVKK: veri dışa aktarma (GET /api/auth/verilerim) ═══════════
#
# Silme hakkı (`DELETE /hesap`) zaten vardı; ERİŞME ve TAŞINABİLİRLİK
# haklarının teknik karşılığı yoktu — kullanıcı sistemin kendisi hakkında
# ne tuttuğunu göremiyordu.

def _veri_kur(istemci, basliklar):
    istemci.post("/api/izlemeler", headers=basliklar,
                 json={"url": "https://magaza.com/urun", "hedef_fiyat": 900})
    istemci.post("/api/setler", headers=basliklar,
                 json={"ad": "PC Toplama", "hedef_butce": 50000})


def test_verilerim_kisisel_verinin_tamamini_donuyor(istemci, db):
    b = kayit_ol(istemci)
    _veri_kur(istemci, b)

    y = istemci.get("/api/auth/verilerim", headers=b)
    assert y.status_code == 200
    d = y.json()
    assert d["hesap"]["eposta"] == "a@ornek.com"
    assert len(d["izlemeler"]) == 1
    assert d["izlemeler"][0]["hedef_fiyat"] == 900
    assert d["izlemeler"][0]["urun_linkleri"] == ["https://magaza.com/urun"]
    assert [s["ad"] for s in d["setler"]] == ["PC Toplama"]


def test_verilerim_KIMLIK_SIRLARINI_sizdirmiyor(istemci, db):
    """Dosya indirilip paylaşılabilir. Parola karması ya da sıfırlama
    token'ı içerseydi, kullanıcının kendi verisini indirmesi hesabını
    devretme aracına dönerdi."""
    b = kayit_ol(istemci)
    _veri_kur(istemci, b)
    k = db.query(User).filter(User.email == "a@ornek.com").one()
    k.parola_sifirlama_hash = "GIZLI-SIFIRLAMA-HASH"
    k.telegram_token = "GIZLI-TELEGRAM-TOKEN"
    db.commit()

    ham = istemci.get("/api/auth/verilerim", headers=b).text
    assert "GIZLI-SIFIRLAMA-HASH" not in ham
    assert "GIZLI-TELEGRAM-TOKEN" not in ham
    assert "password_hash" not in ham
    assert k.password_hash not in ham


def test_verilerim_BASKASININ_verisini_icermiyor(istemci, db):
    a = kayit_ol(istemci, "a@ornek.com")
    _veri_kur(istemci, a)
    b = kayit_ol(istemci, "b@ornek.com")
    istemci.post("/api/izlemeler", headers=b,
                 json={"url": "https://baskasi.com/gizli-urun"})

    d = istemci.get("/api/auth/verilerim", headers=a).json()
    ham = istemci.get("/api/auth/verilerim", headers=a).text
    assert len(d["izlemeler"]) == 1
    assert "baskasi.com" not in ham


def test_verilerim_dosya_olarak_iniyor(istemci):
    """Sekmede JSON göstermek yerine indirilmeli; kişisel verinin tamamı
    tek yanıtta olduğu için ara belleklerde de kalmamalı."""
    b = kayit_ol(istemci)
    y = istemci.get("/api/auth/verilerim", headers=b)
    assert y.headers["content-disposition"].startswith("attachment;")
    assert "keepmoney-verilerim-" in y.headers["content-disposition"]
    assert y.headers["cache-control"] == "no-store"


def test_verilerim_kimliksiz_401(istemci):
    assert istemci.get("/api/auth/verilerim").status_code == 401


def test_hesap_silinince_disa_aktarilacak_veri_de_gidiyor(istemci, db):
    """İki ucun SINIRI AYNI olmalı: silinen bir şey dışa aktarımda
    görünmeye devam ederse "sildim ama duruyor" gibi açıklanamaz bir
    tutarsızlık olur."""
    b = kayit_ol(istemci)
    _veri_kur(istemci, b)
    assert istemci.request("DELETE", "/api/auth/hesap", headers=b,
                           json={"parola": "parola1234"}).status_code == 204
    assert istemci.get("/api/auth/verilerim", headers=b).status_code == 401
    assert db.query(User).filter(User.email == "a@ornek.com").count() == 0


# ═══════════ İzleme servisi: değer sınırları, ACİL eşiği, kilit, yarış ═══════════
#
# Denetim 3. tur. Telegram botu şemayı (semalar.py) ATLAYIP servisi doğrudan
# çağırıyor (bot/uygulama.py: `hs:`, `ss:`, `yz:`); yani şemadaki `Field`
# sınırları botta HİÇ uygulanmıyordu. Sınırlar artık servis katmanında —
# rota da bot da aynı kapıdan geçer (MIMARI K13).


def _servis_kullanicisi(db, eposta="s@ornek.com") -> User:
    k = User(email=eposta, password_hash="x")
    db.add(k)
    db.commit()
    return k


@pytest.mark.parametrize("alan,deger", [
    ("hedef_fiyat", math.inf),
    ("hedef_fiyat", math.nan),
    ("hedef_fiyat", -5.0),
    ("hedef_fiyat", 0),
    ("acil_fiyat", math.inf),
    ("acil_fiyat", -1.0),
    ("kilitli_fiyat", math.inf),
    ("kilitli_fiyat", -1.0),
    ("dusus_yuzdesi", 0),
    ("dusus_yuzdesi", 91),
    ("dusus_yuzdesi", -3),
    ("sustur_gun", 10**9),           # timedelta taşması → eskiden 500
    ("sustur_gun", 366),
    ("sustur_gun", -1),
    ("yeniden_kur_gun", 10**9),
])
def test_servis_guncelle_sinir_disi_degeri_reddediyor(db, alan, deger):
    """Şemayı atlayan çağıran (bot) da aynı sınırlara takılmalı; ihlal
    servisin iş kuralı hatasıdır (API'de 4xx), OverflowError/500 değil."""
    k = _servis_kullanicisi(db)
    w = izleme_svc.ekle(db, k, "https://magaza.com/sinir", hedef_fiyat=1000)

    with pytest.raises(izleme_svc.IzlemeHatasi):
        izleme_svc.guncelle(db, k, w.id, **{alan: deger})

    db.rollback()
    db.refresh(w)
    assert w.hedef_fiyat == 1000, "reddedilen istek kaydı değiştirmemeli"
    assert w.sustur_bitis is None


@pytest.mark.parametrize("hedef,acil", [
    (math.inf, None), (math.nan, None), (-10.0, None), (None, math.inf),
])
def test_servis_ekle_sinir_disi_fiyati_reddediyor(db, hedef, acil):
    k = _servis_kullanicisi(db)
    with pytest.raises(izleme_svc.IzlemeHatasi):
        izleme_svc.ekle(db, k, "https://magaza.com/sinir", hedef_fiyat=hedef,
                        acil_fiyat=acil)
    db.rollback()
    assert db.query(Watch).count() == 0


def test_api_json_infinity_hedef_fiyat_4xx(istemci, db):
    """Python'un `json` modülü `Infinity`yi kabul ediyor ve pydantic'in
    `gt=0` sınırı sonsuzu geçiriyor. Şema (`allow_inf_nan=False`, 422) ya da
    servis (`IzlemeHatasi`, 400/404) — hangisi önce yakalarsa; 2xx/500 asla."""
    b = kayit_ol(istemci)
    y = istemci.post("/api/izlemeler", headers={**b, "content-type": "application/json"},
                     content='{"url": "https://magaza.com/sonsuz", "hedef_fiyat": Infinity}')
    assert 400 <= y.status_code < 500
    assert db.query(Watch).count() == 0

    i = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/sonlu", "hedef_fiyat": 900}).json()["id"]
    y = istemci.patch(f"/api/izlemeler/{i}",
                      headers={**b, "content-type": "application/json"},
                      content='{"hedef_fiyat": Infinity}')
    assert 400 <= y.status_code < 500
    assert db.get(Watch, i).hedef_fiyat == 900


# ── ACİL eşiği: acil varsa hedef de olmalı ve acil ≤ hedef ──
# worker.py ACİL için ayrı dal açmıyor ("acil her zaman hedefin altında")
# — bu varsayım artık servis katmanında zorlanıyor.

def test_servis_ekle_hedefsiz_acil_reddediliyor(db):
    k = _servis_kullanicisi(db)
    with pytest.raises(izleme_svc.IzlemeHatasi):
        izleme_svc.ekle(db, k, "https://magaza.com/acil", acil_fiyat=100)


def test_servis_ekle_hedefin_ustunde_acil_reddediliyor(db):
    k = _servis_kullanicisi(db)
    with pytest.raises(izleme_svc.IzlemeHatasi):
        izleme_svc.ekle(db, k, "https://magaza.com/acil", hedef_fiyat=100,
                        acil_fiyat=200)


def test_servis_acil_hedefe_esit_olabilir(db):
    k = _servis_kullanicisi(db)
    w = izleme_svc.ekle(db, k, "https://magaza.com/acil", hedef_fiyat=100,
                        acil_fiyat=100)
    assert (w.hedef_fiyat, w.acil_fiyat) == (100, 100)


def test_servis_guncelle_acil_hedefin_ustune_cikamaz(db):
    k = _servis_kullanicisi(db)
    w = izleme_svc.ekle(db, k, "https://magaza.com/acil", hedef_fiyat=100,
                        acil_fiyat=90)
    with pytest.raises(izleme_svc.IzlemeHatasi):
        izleme_svc.guncelle(db, k, w.id, acil_fiyat=150)
    with pytest.raises(izleme_svc.IzlemeHatasi):
        izleme_svc.guncelle(db, k, w.id, hedef_fiyat=80)   # hedef acilin altına


def test_servis_guncelle_hedefsiz_izlemeye_acil_reddediliyor(db):
    k = _servis_kullanicisi(db)
    w = izleme_svc.ekle(db, k, "https://magaza.com/acil")
    with pytest.raises(izleme_svc.IzlemeHatasi):
        izleme_svc.guncelle(db, k, w.id, acil_fiyat=50)


def test_servis_hedef_temizlenince_acil_de_temizleniyor(db):
    """Kullanıcının niyeti açık: hedefi kaldıran, ona bağlı acil eşiği de
    kaldırmış olur. Reddetmek yerine ikisi birlikte temizlenir."""
    k = _servis_kullanicisi(db)
    w = izleme_svc.ekle(db, k, "https://magaza.com/acil", hedef_fiyat=100,
                        acil_fiyat=90)
    w = izleme_svc.guncelle(db, k, w.id, hedef_fiyat=None)
    assert w.hedef_fiyat is None
    assert w.acil_fiyat is None


# ── Kilit: açılınca kilit fiyatı silinir, yeniden kilitte güncel fiyat ──

def test_servis_kilit_acilinca_fiyat_silinir_yeniden_kilitte_guncel_alinir(db):
    k = _servis_kullanicisi(db)
    w = izleme_svc.ekle(db, k, "https://magaza.com/kilit")
    urun = db.get(Product, w.product_id)
    urun.guncel_fiyat = 100.0
    db.commit()

    w = izleme_svc.guncelle(db, k, w.id, kilitli=True)
    assert w.kilitli_fiyat == 100.0

    urun.guncel_fiyat = 80.0
    db.commit()
    w = izleme_svc.guncelle(db, k, w.id, kilitli=False)
    assert w.kilitli_fiyat is None, "kilit açılınca eski kilit fiyatı kalmamalı"

    w = izleme_svc.guncelle(db, k, w.id, kilitli=True)
    assert w.kilitli_fiyat == 80.0, "yeniden kilitte o anki fiyat alınmalı"


def test_servis_kilitliyken_tekrar_kilitlemek_fiyati_degistirmez(db):
    k = _servis_kullanicisi(db)
    w = izleme_svc.ekle(db, k, "https://magaza.com/kilit")
    urun = db.get(Product, w.product_id)
    urun.guncel_fiyat = 100.0
    db.commit()
    izleme_svc.guncelle(db, k, w.id, kilitli=True)
    urun.guncel_fiyat = 70.0
    db.commit()
    w = izleme_svc.guncelle(db, k, w.id, kilitli=True)
    assert w.kilitli_fiyat == 100.0


# ── Eşzamanlı ekleme: kısıt ihlali 500 değil, normal akış ──
#
# Yarış, İKİ AYRI OTURUMLA gerçek bir dosya veritabanında benzetiliyor:
# servisin "var mı?" sorgusundan SONRA, INSERT'ten ÖNCE başka bir oturum
# aynı satırı yazıp commit ediyor — tam olarak iki eşzamanlı isteğin
# ürettiği sıra.

@pytest.fixture
def dosya_oturumlari(tmp_path):
    m = create_engine(f"sqlite:///{tmp_path / 'yaris.sqlite'}", future=True)
    Base.metadata.create_all(m)
    fabrika = sessionmaker(bind=m)
    yield fabrika
    m.dispose()


def test_ayni_yeni_url_esZamanli_eklenince_var_olan_kaynak_kullaniliyor(
        dosya_oturumlari, monkeypatch):
    from keepmoney import siteler

    url = "https://magaza.com/yaris"
    asil_host_cikar = siteler.host_cikar
    rakip = {}

    def araya_gir(adres):
        if not rakip:
            with dosya_oturumlari() as b:
                p = Product(ad="rakip", izleyen_sayisi=0)
                b.add(p)
                b.flush()
                s = Source(product_id=p.id, url=adres, host=asil_host_cikar(adres))
                b.add(s)
                b.commit()
                rakip.update(urun=p.id, kaynak=s.id)
        return asil_host_cikar(adres)

    monkeypatch.setattr(siteler, "host_cikar", araya_gir)

    with dosya_oturumlari() as a:
        k = _servis_kullanicisi(a)
        w = izleme_svc.ekle(a, k, url, hedef_fiyat=500)

        assert rakip, "yarış benzetimi tetiklenmedi"
        assert w.product_id == rakip["urun"]
        assert a.query(Source).count() == 1
        assert a.query(Product).count() == 1, "yarışı kaybedenin ürünü kalmamalı"


def test_ayni_urun_esZamanli_iki_kez_eklenince_zaten_izliyorsun(
        dosya_oturumlari, monkeypatch):
    with dosya_oturumlari() as a:
        k = _servis_kullanicisi(a)
        p = Product(ad="ürün", izleyen_sayisi=0)
        a.add(p)
        a.flush()
        a.add(Source(product_id=p.id, url="https://magaza.com/ikiz",
                     host="magaza.com"))
        s = WatchSet(user_id=k.id, ad="Set")
        a.add(s)
        a.commit()
        k_id, p_id, s_id = k.id, p.id, s.id

    asil_set_dogrula = izleme_svc._set_dogrula
    araya_girdi = []

    def araya_gir(db, kullanici, set_id):
        if not araya_girdi:
            with dosya_oturumlari() as b:
                b.add(Watch(user_id=k_id, product_id=p_id))
                b.commit()
            araya_girdi.append(True)
        return asil_set_dogrula(db, kullanici, set_id)

    monkeypatch.setattr(izleme_svc, "_set_dogrula", araya_gir)

    with dosya_oturumlari() as a:
        k = a.get(User, k_id)
        with pytest.raises(izleme_svc.IzlemeHatasi, match="zaten izliyorsun"):
            izleme_svc.ekle(a, k, "https://magaza.com/ikiz", set_idler=[s_id])
        a.rollback()
        assert araya_girdi
        assert a.query(Watch).count() == 1

def test_yeni_link_gecersiz_setle_eklenemeyince_yetim_urun_kalmiyor(
        dosya_oturumlari):
    """SAVEPOINT'in SQLite tuzağı — ölçüldü: pysqlite istekteki ilk yazma
    bir SAVEPOINT ise dış işlemi açmıyor ve `RELEASE` COMMIT gibi davranıyor.
    `ekle` "Set bulunamadı" ile düştüğü hâlde yeni linkin ürün/kaynak
    satırları kalıcı oluyordu (rota commit etmeden kapattığı hâlde)."""
    with dosya_oturumlari() as a:
        k = _servis_kullanicisi(a)
        with pytest.raises(izleme_svc.IzlemeHatasi, match="Set bulunamadı"):
            izleme_svc.ekle(a, k, "https://magaza.com/yetim", set_idler=[999])

    with dosya_oturumlari() as b:
        assert b.query(Source).count() == 0
        assert b.query(Product).count() == 0