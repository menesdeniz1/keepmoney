"""API testleri — gerçek HTTP çağrılarıyla, bellek içi veritabanında."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney.api.app import uygulama_olustur
from keepmoney.db import get_db
from keepmoney.models import Alert, PriceReading, Product, Source, Watch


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


def kayit_ol(istemci, eposta="a@ornek.com", parola="parola1234") -> dict:
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": parola})
    y = istemci.post("/api/auth/giris",
                     json={"eposta": eposta, "parola": parola})
    token = y.json()["erisim_tokeni"]
    return {"Authorization": f"Bearer {token}"}


# ─────────────────────────── sistem ───────────────────────────

def test_saglik(istemci):
    y = istemci.get("/saglik")
    assert y.status_code == 200
    assert y.json()["durum"] == "ayakta"


def test_openapi_uretiliyor(istemci):
    y = istemci.get("/openapi.json")
    assert y.status_code == 200
    yollar = y.json()["paths"]
    assert "/api/izlemeler" in yollar
    assert "/api/auth/giris" in yollar


# ─────────────────────────── kimlik ───────────────────────────

def test_kayit_ve_giris(istemci):
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "yeni@ornek.com", "parola": "parola1234"})
    assert y.status_code == 201
    assert y.json()["eposta"] == "yeni@ornek.com"

    y = istemci.post("/api/auth/giris",
                     json={"eposta": "yeni@ornek.com", "parola": "parola1234"})
    assert y.status_code == 200
    assert y.json()["erisim_tokeni"]


def test_ayni_eposta_iki_kez_kayit_olamaz(istemci):
    istemci.post("/api/auth/kayit",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "a@ornek.com", "parola": "baska1234"})
    assert y.status_code == 409


def test_yanlis_parola_401(istemci):
    istemci.post("/api/auth/kayit",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    y = istemci.post("/api/auth/giris",
                     json={"eposta": "a@ornek.com", "parola": "yanlis1234"})
    assert y.status_code == 401


def test_olmayan_kullanici_ayni_hatayi_verir(istemci):
    """Kullanıcı numaralandırmayı önler: 'yok' ile 'parola yanlış' ayrımı
    hangi e-postaların kayıtlı olduğunu sızdırır."""
    y = istemci.post("/api/auth/giris",
                     json={"eposta": "yok@ornek.com", "parola": "parola1234"})
    assert y.status_code == 401
    assert "hatalı" in y.json()["detail"].lower()


def test_kisa_parola_reddedilir(istemci):
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "a@ornek.com", "parola": "kisa"})
    assert y.status_code == 422


def test_gecersiz_eposta_reddedilir(istemci):
    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "eposta-degil", "parola": "parola1234"})
    assert y.status_code == 422


def test_token_olmadan_401(istemci):
    assert istemci.get("/api/izlemeler").status_code == 401


def test_bozuk_token_401(istemci):
    y = istemci.get("/api/izlemeler",
                    headers={"Authorization": "Bearer sacmasapan"})
    assert y.status_code == 401


def test_ben_kendi_bilgisini_doner(istemci):
    b = kayit_ol(istemci)
    y = istemci.get("/api/auth/ben", headers=b)
    assert y.status_code == 200
    assert y.json()["eposta"] == "a@ornek.com"
    assert y.json()["telegram_bagli"] is False


# ─────────────────────────── izleme ───────────────────────────

def test_link_yapistirinca_izlemeye_alinir(istemci):
    b = kayit_ol(istemci)
    y = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://www.magaza.com/urun/rtx-5070-ti", "hedef_fiyat": 50000})
    assert y.status_code == 201
    veri = y.json()
    assert veri["hedef_fiyat"] == 50000
    assert veri["urun"]["ad"]           # URL'den geçici ad üretildi
    assert veri["aktif"] is True


def test_izleme_listelenir(istemci):
    b = kayit_ol(istemci)
    istemci.post("/api/izlemeler", headers=b,
                 json={"url": "https://magaza.com/a"})
    istemci.post("/api/izlemeler", headers=b,
                 json={"url": "https://magaza.com/b"})
    y = istemci.get("/api/izlemeler", headers=b)
    assert len(y.json()) == 2


def test_liste_ucu_sinyali_donduruyor(istemci, db):
    """BACKLOG A4: sinyal artık ürüne tıklamadan panelde görünüyor.

    `worker.py` bu sütunları A2'de yazıyor; burada doğrudan `Product`
    üzerinde kurup liste ucunun bunu OKUDUĞUNU doğruluyoruz."""
    b = kayit_ol(istemci)
    istemci.post("/api/izlemeler", headers=b, json={"url": "https://magaza.com/a"})

    urun = db.query(Product).one()
    urun.sinyal = "dip"
    urun.dip90 = 850.0
    urun.medyan90 = 1000.0
    urun.yuzdelik = 92
    urun.gecmis_gun = 14
    db.commit()

    y = istemci.get("/api/izlemeler", headers=b)
    veri = y.json()[0]["urun"]
    assert veri["sinyal"] == "dip"
    assert veri["dip90"] == 850.0
    assert veri["medyan90"] == 1000.0
    assert veri["yuzdelik"] == 92
    assert veri["gecmis_gun"] == 14


def test_liste_ucu_gecmisi_olmayan_urunde_null_doner(istemci):
    """Kabul ölçütü: geçmişi olmayan üründe beş alan da null, istek hata
    vermiyor — yeni eklenen bir ürün henüz hiç taranmamış olabilir."""
    b = kayit_ol(istemci)
    istemci.post("/api/izlemeler", headers=b, json={"url": "https://magaza.com/a"})

    y = istemci.get("/api/izlemeler", headers=b)
    assert y.status_code == 200
    veri = y.json()[0]["urun"]
    for alan in ("sinyal", "dip90", "medyan90", "yuzdelik", "gecmis_gun"):
        assert veri[alan] is None, f"{alan} null olmalıydı: {veri[alan]}"


def test_ayni_urun_iki_kez_eklenemez(istemci):
    b = kayit_ol(istemci)
    istemci.post("/api/izlemeler", headers=b,
                 json={"url": "https://magaza.com/a"})
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"})
    assert y.status_code == 400


def test_takip_parametreleri_ayni_urune_duser(istemci, db):
    """KRİTİK: kampanya etiketli link aynı kaynağa düşmeli, yoksa aynı sayfa
    iki kez taranır ve fiyat geçmişi ikiye bölünür."""
    b = kayit_ol(istemci)
    istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://www.magaza.com/urun/x?utm_source=google&gclid=abc"})
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/urun/x"})
    assert y.status_code == 400          # zaten izliyorsun
    assert db.query(Source).count() == 1


def test_iki_kullanici_ayni_urunu_paylasir(istemci, db):
    """Küresel ürün modelinin varlık sebebi."""
    a = kayit_ol(istemci, "a@ornek.com")
    c = kayit_ol(istemci, "c@ornek.com")
    url = "https://magaza.com/paylasilan"
    assert istemci.post("/api/izlemeler", headers=a,
                        json={"url": url}).status_code == 201
    assert istemci.post("/api/izlemeler", headers=c,
                        json={"url": url}).status_code == 201

    assert db.query(Product).count() == 1
    assert db.query(Source).count() == 1
    assert db.query(Watch).count() == 2
    assert db.query(Product).one().izleyen_sayisi == 2


def test_baskasinin_izlemesi_gorunmez(istemci):
    a = kayit_ol(istemci, "a@ornek.com")
    c = kayit_ol(istemci, "c@ornek.com")
    y = istemci.post("/api/izlemeler", headers=a,
                     json={"url": "https://magaza.com/gizli"})
    izleme_id = y.json()["id"]

    assert istemci.get(f"/api/izlemeler/{izleme_id}", headers=c).status_code == 404
    assert istemci.get("/api/izlemeler", headers=c).json() == []


def test_hedef_guncellenir(istemci):
    b = kayit_ol(istemci)
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"})
    i = y.json()["id"]
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"hedef_fiyat": 42000})
    assert y.json()["hedef_fiyat"] == 42000


def test_susturma_gun_olarak_verilir(istemci):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"sustur_gun": 7})
    assert y.json()["sustur_bitis"] is not None


def test_izleme_silinince_sayac_duser(istemci, db):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    assert istemci.delete(f"/api/izlemeler/{i}", headers=b).status_code == 204
    assert db.query(Product).one().izleyen_sayisi == 0


def test_izleme_silinince_kuresel_gecmis_kalir(istemci, db):
    """Birinin vazgeçmesi diğerlerinin fiyat hafızasını silmemeli."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    urun = db.query(Product).one()
    kaynak = db.query(Source).one()
    db.add(PriceReading(product_id=urun.id, source_id=kaynak.id, fiyat=1000))
    db.commit()

    istemci.delete(f"/api/izlemeler/{i}", headers=b)
    assert db.query(PriceReading).count() == 1
    assert db.query(Product).count() == 1


def test_kota_asilinca_402(istemci, monkeypatch):
    from keepmoney import ayarlar as ayar_modul
    ayar_modul.ayarlar.cache_clear()
    monkeypatch.setenv("KEEPMONEY_KULLANICI_BASINA_IZLEME_LIMITI", "2")
    monkeypatch.setenv("KEEPMONEY_JWT_GIZLI_ANAHTAR", "test" * 8)

    b = kayit_ol(istemci)
    for n in range(2):
        assert istemci.post("/api/izlemeler", headers=b, json={
            "url": f"https://magaza.com/{n}"}).status_code == 201
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/fazla"})
    assert y.status_code == 402
    ayar_modul.ayarlar.cache_clear()


def test_detay_grafik_ve_yorum_dondurur(istemci, db):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    urun = db.query(Product).one()
    kaynak = db.query(Source).one()
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi
    for gun, fiyat in enumerate([1000, 1000, 1000, 1000, 1000, 850]):
        db.add(PriceReading(product_id=urun.id, source_id=kaynak.id,
                            fiyat=fiyat,
                            ts=utc_simdi() - timedelta(days=5 - gun)))
    urun.guncel_fiyat = 850
    db.commit()

    y = istemci.get(f"/api/izlemeler/{i}", headers=b)
    assert y.status_code == 200
    urun_veri = y.json()["urun"]
    assert len(urun_veri["gecmis"]) == 6          # gün başına tek nokta
    baglam = urun_veri["baglam"]
    assert baglam["sinyal"] == "dip"
    assert "en düşüğü" in baglam["yorum"] or "dip" in baglam["yorum"].lower()


def test_iki_kaynakli_urunde_iki_seri_doner(istemci, db):
    """BACKLOG B2: `PriceReading.source_id` zaten yazılıyordu ("grafikte
    mağaza başına ayrı çizgi çizilebilsin diye", models.py yorumu) ama bu
    niyet hiç ürüne çıkmamıştı — API tek seriye eziyordu."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    urun = db.query(Product).one()
    kaynak_a = db.query(Source).one()
    kaynak_b = Source(product_id=urun.id, url="https://baska-magaza.com/a",
                      host="baska-magaza.com")
    db.add(kaynak_b)
    db.commit()

    simdi = utc_simdi()
    for gun, fiyat in enumerate([1000, 950]):
        db.add(PriceReading(product_id=urun.id, source_id=kaynak_a.id,
                            fiyat=fiyat, ts=simdi - timedelta(days=1 - gun)))
    for gun, fiyat in enumerate([1200, 1100, 1050]):
        db.add(PriceReading(product_id=urun.id, source_id=kaynak_b.id,
                            fiyat=fiyat, ts=simdi - timedelta(days=2 - gun)))
    db.commit()

    y = istemci.get(f"/api/izlemeler/{i}", headers=b)
    urun_veri = y.json()["urun"]
    seriler = {s["host"]: s for s in urun_veri["seriler"]}
    assert len(seriler) == 2
    assert kaynak_a.host in seriler
    assert "baska-magaza.com" in seriler
    assert len(seriler[kaynak_a.host]["noktalar"]) == 2
    assert len(seriler["baska-magaza.com"]["noktalar"]) == 3
    # Birleşik `gecmis` KALIYOR — kıvılcım ve varsayılan görünüm onu kullanır.
    assert len(urun_veri["gecmis"]) > 0


def test_tek_kaynakli_urunde_seriler_bos_doner(istemci, db):
    """Kabul ölçütü: tek kaynaklı üründe `seriler` boş — istemci gereksiz
    bir "mağazalara ayır" düğmesi göstermemeli (B3)."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    urun = db.query(Product).one()
    kaynak = db.query(Source).one()
    for gun, fiyat in enumerate([1000, 950]):
        db.add(PriceReading(product_id=urun.id, source_id=kaynak.id,
                            fiyat=fiyat, ts=utc_simdi() - timedelta(days=1 - gun)))
    db.commit()

    y = istemci.get(f"/api/izlemeler/{i}", headers=b)
    assert y.json()["urun"]["seriler"] == []


def test_kaynak_serileri_sorgu_sayisini_artirmaz(istemci, db):
    """Kabul ölçütü: sorgu sayısı artmamış. `okumalar()` `source_id`yi
    AYNI sorguya ek bir kolon olarak ekliyor, `kaynak_serileri` ikinci bir
    sorgu açmadan bunu ve zaten yüklü `urun.sources`u kullanıyor — bkz.
    `test_urun_detayi_gecmisi_tek_kez_okur` (aynı ilke, çağrı sayısı).

    BACKLOG B4 — bütçe 6'dan 7'ye ÇIKTI, bilinçli: `stok_yok_gunleri()`
    "hiç taranmadı" ile "tarandı, stokta yoktu"yu ayırmak için AYRI bir
    sorgu açıyor (farklı bir WHERE — `okumalar()`in `if f` süzgeciyle aynı
    satırlara piggyback edilemez, o satırları BİLEREK dışlıyor). N+1 değil:
    ürün/kaynak sayısından BAĞIMSIZ, sabit tek ek sorgu.
    """
    from datetime import timedelta

    from sqlalchemy import event

    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    urun = db.query(Product).one()
    kaynak_a = db.query(Source).one()
    kaynak_b = Source(product_id=urun.id, url="https://baska-magaza.com/a",
                      host="baska-magaza.com")
    db.add(kaynak_b)
    db.commit()
    for kaynak in (kaynak_a, kaynak_b):
        db.add(PriceReading(product_id=urun.id, source_id=kaynak.id,
                            fiyat=1000, ts=utc_simdi() - timedelta(days=1)))
    db.commit()

    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        if ifade.lstrip().upper().startswith("SELECT"):
            sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        y = istemci.get(f"/api/izlemeler/{i}", headers=b)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)

    assert y.status_code == 200
    assert len(y.json()["urun"]["seriler"]) == 2
    # kullanıcı + izleme + ürün + kaynaklar + okumalar + stok-yok günleri
    # ≈ 6; B4 bu listeye TEK sabit sorgu ekledi (yukarıdaki docstring).
    assert len(sorgular) <= 7, f"{len(sorgular)} SELECT: {sorgular}"


# ─────────────────── B4: grafikte stok boşlukları ───────────────────

def test_tek_kaynakli_urunde_stok_yok_boslugu_gecmiste_gorunur(istemci, db):
    """Kabul ölçütü: stoksuz dönem gözle ayırt ediliyor. Tek kaynaklı
    üründe o kaynak stokta yoksa ürün GERÇEKTEN alınamaz — birleşik
    `gecmis`te o gün `fiyat: None, stokta: False` olmalı."""
    from datetime import timedelta

    from keepmoney.zaman import tr_gun, utc_simdi

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    urun = db.query(Product).one()
    kaynak = db.query(Source).one()
    simdi = utc_simdi()
    db.add(PriceReading(product_id=urun.id, source_id=kaynak.id, fiyat=1000,
                        ts=simdi - timedelta(days=2)))
    db.add(PriceReading(product_id=urun.id, source_id=kaynak.id, fiyat=None,
                        stokta_var=False, ts=simdi - timedelta(days=1)))
    db.commit()

    gecmis = {n["gun"]: n for n in
             istemci.get(f"/api/izlemeler/{i}", headers=b).json()["urun"]["gecmis"]}
    dunku_gun = tr_gun(simdi - timedelta(days=1)).isoformat()
    onceki_gun = tr_gun(simdi - timedelta(days=2)).isoformat()
    assert gecmis[onceki_gun]["fiyat"] == 1000
    assert gecmis[onceki_gun]["stokta"] is True
    assert gecmis[dunku_gun]["fiyat"] is None
    assert gecmis[dunku_gun]["stokta"] is False


def test_bir_kaynak_stokta_yokken_digeri_fiyat_verirse_boslukta_gozukmez(istemci, db):
    """Çok kaynaklı üründe bir mağaza tükenmiş olabilir ama ürün BAŞKA bir
    mağazadan hâlâ alınabiliyorsa birleşik grafik bunu boşluk SAYMAMALI —
    kullanıcı o gün ürünü gerçekten alabiliyordu."""
    from datetime import timedelta

    from keepmoney.zaman import tr_gun, utc_simdi

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    urun = db.query(Product).one()
    kaynak_a = db.query(Source).one()
    kaynak_b = Source(product_id=urun.id, url="https://baska-magaza.com/a",
                      host="baska-magaza.com")
    db.add(kaynak_b)
    db.commit()

    simdi = utc_simdi()
    onceki_gun_ts = simdi - timedelta(days=2)
    dun = simdi - timedelta(days=1)
    # kaynak_a: 2 gün önce fiyatlıydı, dün stokta yoktu.
    db.add(PriceReading(product_id=urun.id, source_id=kaynak_a.id,
                        fiyat=1000, ts=onceki_gun_ts))
    db.add(PriceReading(product_id=urun.id, source_id=kaynak_a.id,
                        fiyat=None, stokta_var=False, ts=dun))
    # kaynak_b: dün de fiyatlıydı — ürün o gün GERÇEKTEN alınabiliyordu.
    db.add(PriceReading(product_id=urun.id, source_id=kaynak_b.id,
                        fiyat=1500, ts=dun))
    db.commit()

    y = istemci.get(f"/api/izlemeler/{i}", headers=b).json()["urun"]
    dunku_gun = tr_gun(dun).isoformat()
    gecmis = {n["gun"]: n for n in y["gecmis"]}
    assert gecmis[dunku_gun]["fiyat"] == 1500
    assert gecmis[dunku_gun]["stokta"] is True

    # AMA kaynak_a'nın KENDİ serisinde o gün kendi boşluğu görünmeli —
    # "her çizgi kendi mağazasının durumunu gösterir" (B4 tasarımı).
    seriler = {s["host"]: s for s in y["seriler"]}
    a_noktalari = {n["gun"]: n for n in seriler[kaynak_a.host]["noktalar"]}
    assert a_noktalari[dunku_gun]["fiyat"] is None
    assert a_noktalari[dunku_gun]["stokta"] is False
    b_noktalari = {n["gun"]: n for n in seriler["baska-magaza.com"]["noktalar"]}
    assert b_noktalari[dunku_gun]["fiyat"] == 1500
    assert b_noktalari[dunku_gun]["stokta"] is True


def test_stok_bilgisi_olmayan_eski_okumalar_stokta_sayilir(istemci, db):
    """Kabul ölçütü: stok bilgisi olmayan eski okumalar `stokta: true`
    sayılıyor — geçmiş bozulmuyor. Fiyatlı her satır zaten `stokta_var`
    varsayılanıyla (True) gelir; hiç stok-yok satırı yoksa boşluk kümesi
    boş kalmalı."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    urun = db.query(Product).one()
    kaynak = db.query(Source).one()
    simdi = utc_simdi()
    for gun, fiyat in enumerate([1000, 950]):
        db.add(PriceReading(product_id=urun.id, source_id=kaynak.id,
                            fiyat=fiyat, ts=simdi - timedelta(days=1 - gun)))
    db.commit()

    y = istemci.get(f"/api/izlemeler/{i}", headers=b).json()["urun"]
    assert all(n["stokta"] is True for n in y["gecmis"])


def test_detay_ucu_kaydedilmis_baglam_sutunlarini_da_dondurur(istemci, db):
    """BACKLOG A7'de GERÇEK TARAYICIDA yakalandı: `urun_svc.detay()` bir
    sözlük döndürüyordu ve bu sözlükte A4'ün beş alanı (sinyal, dip90,
    medyan90, yuzdelik, gecmis_gun) hiç yoktu — Pydantic eksik anahtarı
    şemanın varsayılanıyla (None) dolduruyordu. Sonuç: detay sayfasında
    grafik veri gösterirken analiz kutusu "hiç fiyat okunmadı" diyordu,
    DB'de gecmis_gun=4 yazılı olsa bile.

    Liste ucu (`test_liste_ucu_sinyali_donduruyor`, A4) aynı sütunları
    zaten doğru döndürüyordu — hata yalnızca DETAY ucundaydı, ikisi aynı
    Product sütununu farklı kod yollarından okuyor."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    urun = db.query(Product).one()
    urun.sinyal = "ucuz"
    urun.dip90 = 850.0
    urun.medyan90 = 1000.0
    urun.yuzdelik = 60
    urun.gecmis_gun = 4
    db.commit()

    y = istemci.get(f"/api/izlemeler/{i}", headers=b)
    urun_veri = y.json()["urun"]
    assert urun_veri["sinyal"] == "ucuz"
    assert urun_veri["dip90"] == 850.0
    assert urun_veri["medyan90"] == 1000.0
    assert urun_veri["yuzdelik"] == 60
    assert urun_veri["gecmis_gun"] == 4


def test_izleme_detay_ucu_kaydedilmis_uyari_alanlarini_da_dondurur(istemci, db):
    """BACKLOG E4'te GERÇEK TARAYICIDA yakalandı — A7'nin (bir satır
    yukarıdaki test) AYNI HATA SINIFI, farklı sözlük: `api/rotalar/
    izlemeler.py::detay()` ELLE kurduğu yanıt sözlüğünde `dusus_yuzdesi`,
    `yeniden_kur_gun`, `son_bildirim_ts`i hiç DÖNDÜRMÜYORDU — Pydantic
    eksik anahtarı `None` varsayılanıyla dolduruyordu. Sonuç: DB'de
    `son_bildirim_ts` yazılı olsa bile "Şimdi yeniden kur" düğmesi ve
    "N gün sonra yeniden uyarır" metni detay sayfasında HİÇ görünmüyordu.

    Liste ucu (`GET /api/izlemeler`, ham `Watch` ORM nesnesi + `from_
    attributes`) aynı sütunları zaten doğru döndürüyordu — hata yalnızca
    DETAY ucundaydı, ikisi aynı `Watch` sütununu farklı kod yollarından
    okuyor (A7'deki `Product` için de birebir aynı ayrım geçerliydi)."""
    from datetime import datetime

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    w = db.query(Watch).filter(Watch.id == i).one()
    w.dusus_yuzdesi = 15
    w.yeniden_kur_gun = 3
    w.son_bildirim_ts = datetime(2026, 1, 1)
    db.commit()

    y = istemci.get(f"/api/izlemeler/{i}", headers=b)
    assert y.json()["dusus_yuzdesi"] == 15
    assert y.json()["yeniden_kur_gun"] == 3
    assert y.json()["son_bildirim_ts"] is not None


# ─────────────────────────── set ───────────────────────────

def test_set_olustur_ve_toplam(istemci, db):
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b,
                     json={"ad": "PC Toplama", "hedef_butce": 100000}).json()
    assert s["toplam"] == 0

    for n, fiyat in enumerate([30000, 60000]):
        i = istemci.post("/api/izlemeler", headers=b, json={
            "url": f"https://magaza.com/{n}", "set_idler": [s["id"]]}).json()["id"]
        w = db.query(Watch).filter(Watch.id == i).one()
        w.product.guncel_fiyat = fiyat
    db.commit()

    y = istemci.get(f"/api/setler/{s['id']}", headers=b).json()
    assert y["toplam"] == 90000
    assert y["uye_sayisi"] == 2
    assert y["hedefte"] is True


def test_set_uyesi_sinyal_alanlarini_dondurur(istemci, db):
    """BACKLOG F1: üye satırına sinyal rozeti (A6). `setler.py::ozet()`
    üyeler listesini ELLE kuruyor — A7'de tam bu şekilde bir alan
    unutulmuştu (bkz. `izlemeler.py::detay()`teki aynı desen, E4).
    Burada da aynı sınıf hata mümkün: alan eklenip sözlükten unutulabilir."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    i = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/sinyalli", "set_idler": [s["id"]]}).json()["id"]
    _urun_kur(db, i, sinyal="dip", yuzdelik=95, gecmis_gun=30)

    y = istemci.get(f"/api/setler/{s['id']}", headers=b).json()
    uye = y["uyeler"][0]
    assert uye["sinyal"] == "dip"
    assert uye["yuzdelik"] == 95
    assert uye["gecmis_gun"] == 30


def test_set_sablonu_geri_dondurur(istemci, db):
    """BACKLOG F4: `WatchSet.sablon` sütunu `SetIstegi.sablon` ile
    YAZILIYORDU ama hiçbir yanıt şeması geri DÖNDÜRMÜYORDU — yukarıdaki
    sinyal testiyle aynı A7/E4 sınıfı hata: kaydedilen değer sessizce
    None'a düşüyordu, arayüz seçileni bir daha hiç göremiyordu."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b,
                     json={"ad": "Set", "sablon": "pc_toplama"}).json()
    assert s["sablon"] == "pc_toplama"

    y = istemci.get(f"/api/setler/{s['id']}", headers=b).json()
    assert y["sablon"] == "pc_toplama"

    liste = istemci.get("/api/setler", headers=b).json()
    assert liste[0]["sablon"] == "pc_toplama"


def test_set_uyesi_kategori_alanini_dondurur(istemci, db):
    """BACKLOG F4: şablon kontrol listesi üyenin `kategori`sine bakarak
    hangi parçanın eklendiğini bulur — bu alan da API'den dönmeli."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    i = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/kategorili", "set_idler": [s["id"]]}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    w.product.kategori = "Ekran Kartları"
    db.commit()

    y = istemci.get(f"/api/setler/{s['id']}", headers=b).json()
    assert y["uyeler"][0]["kategori"] == "Ekran Kartları"


def test_bos_set_hedefte_demez(istemci, db):
    """Üyesi olmayan set "🎯 bütçe altında" DEMEZ.

    Eskiden derdi: üye yokken `eksik == 0` ve `toplam (0) <= bütçe` sağlanıyor,
    kullanıcı seti kurar kurmaz yeşil rozeti görüyordu. Hiçbir şey almadan
    bütçenin altında olmak bir başarı değil, boş bir listedir — bu, eksik
    üyeli sette zaten uygulanan ilkenin (aşağıdaki test) uç hâli.
    """
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b,
                     json={"ad": "Boş set", "hedef_butce": 100000}).json()

    y = istemci.get(f"/api/setler/{s['id']}", headers=b).json()
    assert y["uye_sayisi"] == 0
    assert y["toplam"] == 0
    assert y["hedefte"] is False


def test_eksik_uyeli_set_hedefte_demez(istemci, db):
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b,
                     json={"ad": "Set", "hedef_butce": 100000}).json()
    i = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/a", "set_idler": [s["id"]]}).json()["id"]
    istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/b", "set_idler": [s["id"]]})

    w = db.query(Watch).filter(Watch.id == i).one()
    w.product.guncel_fiyat = 1000
    db.commit()

    y = istemci.get(f"/api/setler/{s['id']}", headers=b).json()
    assert y["eksik_uye"] == 1
    assert y["hedefte"] is False


# ─────────────────── set fiyat geçmişi (BACKLOG F2) ───────────────────

def _kaynak_id(db, urun_id):
    return db.query(Source).filter(Source.product_id == urun_id).one().id


def test_set_gecmisi_gun_basina_toplami_dondurur(istemci, db):
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    a = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/a", "set_idler": [s["id"]]}).json()["id"]
    c = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/c", "set_idler": [s["id"]]}).json()["id"]

    w_a = db.query(Watch).filter(Watch.id == a).one()
    w_c = db.query(Watch).filter(Watch.id == c).one()
    _gecmis_ekle(db, w_a.product_id, _kaynak_id(db, w_a.product_id),
                [(1000, 1), (900, 0)])
    _gecmis_ekle(db, w_c.product_id, _kaynak_id(db, w_c.product_id),
                [(2000, 1), (2100, 0)])

    y = istemci.get(f"/api/setler/{s['id']}/gecmis", headers=b).json()
    assert len(y) == 2
    assert sorted(n["toplam"] for n in y) == [3000.0, 3000.0]
    assert all(n["eksik"] is False for n in y)


def test_set_gecmisi_eksik_gunu_isaretler(istemci, db):
    """Kabul ölçütü: eksik günler grafikte KESİK — sıfır ya da kısmi toplam
    değil, `toplam=None` + `eksik=True`."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    a = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/a", "set_idler": [s["id"]]}).json()["id"]
    c = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/c", "set_idler": [s["id"]]}).json()["id"]

    w_a = db.query(Watch).filter(Watch.id == a).one()
    w_c = db.query(Watch).filter(Watch.id == c).one()
    # a: 2 gün önce ve dün var. c: yalnızca dün var — 2 gün önce EKSİK.
    _gecmis_ekle(db, w_a.product_id, _kaynak_id(db, w_a.product_id),
                [(1000, 2), (900, 1)])
    _gecmis_ekle(db, w_c.product_id, _kaynak_id(db, w_c.product_id),
                [(2000, 1)])

    y = istemci.get(f"/api/setler/{s['id']}/gecmis", headers=b).json()
    by_gun = {n["gun"]: n for n in y}
    iki_gun_once = min(by_gun)
    dun = max(by_gun)
    assert by_gun[iki_gun_once]["eksik"] is True
    assert by_gun[iki_gun_once]["toplam"] is None
    assert by_gun[dun]["eksik"] is False
    assert by_gun[dun]["toplam"] == 2900.0


def test_set_gecmisi_uye_cikarilinca_yeniden_hesaplanir(istemci, db):
    """Kabul ölçütü: üye eklenip çıkarılınca geçmiş yeniden hesaplanıyor.
    Saklanmıyor — bir sonraki çağrı GÜNCEL üyelikten hesaplar."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    a = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/a", "set_idler": [s["id"]]}).json()["id"]
    c = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/c", "set_idler": [s["id"]]}).json()["id"]

    w_a = db.query(Watch).filter(Watch.id == a).one()
    w_c = db.query(Watch).filter(Watch.id == c).one()
    _gecmis_ekle(db, w_a.product_id, _kaynak_id(db, w_a.product_id), [(1000, 0)])
    _gecmis_ekle(db, w_c.product_id, _kaynak_id(db, w_c.product_id), [(2000, 0)])

    once = istemci.get(f"/api/setler/{s['id']}/gecmis", headers=b).json()
    assert once[0]["toplam"] == 3000.0

    assert istemci.delete(f"/api/setler/{s['id']}/uyeler/{c}",
                          headers=b).status_code == 204

    sonra = istemci.get(f"/api/setler/{s['id']}/gecmis", headers=b).json()
    assert sonra[0]["toplam"] == 1000.0


def test_set_gecmisi_kilitli_uye_sabit_fiyat_katar(istemci, db):
    """Kilitli üye — "bunu şu fiyata aldım/ayırdım" — geçmişte de SABİT
    katkı yapar, kendi fiyat geçmişi (varsa) yok sayılır. `ozet()`teki
    aynı kural (kilitli_fiyat, canlı fiyat değil)."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    a = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/a", "set_idler": [s["id"]]}).json()["id"]
    kilitli = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/kilitli", "set_idler": [s["id"]]}).json()["id"]

    w_a = db.query(Watch).filter(Watch.id == a).one()
    w_kilitli = db.query(Watch).filter(Watch.id == kilitli).one()
    w_kilitli.kilitli = True
    w_kilitli.kilitli_fiyat = 500.0
    db.commit()
    _gecmis_ekle(db, w_a.product_id, _kaynak_id(db, w_a.product_id),
                [(1000, 1), (900, 0)])

    y = istemci.get(f"/api/setler/{s['id']}/gecmis", headers=b).json()
    assert len(y) == 2
    for nokta in y:
        assert nokta["eksik"] is False
    assert sorted(n["toplam"] for n in y) == [1400.0, 1500.0]


def test_bos_set_gecmisi_bos_liste_doner(istemci, db):
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    y = istemci.get(f"/api/setler/{s['id']}/gecmis", headers=b)
    assert y.status_code == 200
    assert y.json() == []


def test_set_gecmisi_baskasinin_seti_404(istemci, db):
    b1 = kayit_ol(istemci, eposta="a@ornek.com")
    b2 = kayit_ol(istemci, eposta="c@ornek.com")
    s = istemci.post("/api/setler", headers=b1, json={"ad": "Set"}).json()
    assert istemci.get(f"/api/setler/{s['id']}/gecmis",
                       headers=b2).status_code == 404


# ─────────────────── set karşılaştırma tablosu (B3) ───────────────────

def _karsilastirma_seti(istemci, db, b) -> int:
    """Üç üyeli set: 2000 TL, 1000 TL ve fiyatı olmayan (sona düşmeli).
    Eklenme sırası fiyat sırasından farklı: sıralamayı uç değil servis yapar."""
    s = istemci.post("/api/setler", headers=b, json={"ad": "Adaylar"}).json()
    for yol, fiyat in (("pahali", 2000), ("fiyatsiz", None), ("ucuz", 1000)):
        i = istemci.post("/api/izlemeler", headers=b, json={
            "url": f"https://magaza.com/{yol}", "set_idler": [s["id"]]}).json()["id"]
        w = db.query(Watch).filter(Watch.id == i).one()
        w.product.guncel_fiyat = fiyat
        if fiyat == 1000:
            w.hedef_fiyat = 1200
            k = w.product.sources[0]
            k.satici_sayisi, k.son_fiyat, k.ikinci_fiyat = 3, 1000, 1180
    db.commit()
    return s["id"]


def test_set_karsilastir_servis_ciktisini_sirali_dondurur(istemci, db):
    from fastapi.encoders import jsonable_encoder

    from keepmoney.models import User
    from keepmoney.servisler import setler as set_svc

    b = kayit_ol(istemci)
    set_id = _karsilastirma_seti(istemci, db, b)

    y = istemci.get(f"/api/setler/{set_id}/karsilastir", headers=b)
    assert y.status_code == 200
    veri = y.json()

    # Uç yeni kural yazmaz: yanıt servis çıktısının ta kendisi. Şema bir
    # alanı düşürse ya da yeniden hesaplasa bu eşitlik bozulur.
    db.expire_all()
    k = db.query(User).one()
    servis = set_svc.karsilastir(db, set_svc.getir(db, k, set_id))
    assert veri == jsonable_encoder(servis)

    fiyatlar = [r["fiyat"] for r in veri["uyeler"]]
    assert fiyatlar == [1000, 2000, None]
    assert veri["uye_sayisi"] == 3
    fiyatsiz = veri["uyeler"][-1]
    assert fiyatsiz["fiyat_yok_sebebi"] == "BEKLEMEDE"
    ucuz = veri["uyeler"][0]
    assert ucuz["satici_sayisi"] == 3
    assert ucuz["ikinci_fark_yuzde"] == 18.0
    assert ucuz["hedefe_uzaklik_tl"] == -200


def test_set_karsilastir_baskasinin_seti_ve_olmayan_set_404(istemci, db):
    """Öbür set uçlarıyla (`getir`, `gecmis`) aynı cevap: başkasının seti
    ile olmayan set ayırt edilemez."""
    b1 = kayit_ol(istemci, eposta="a@ornek.com")
    b2 = kayit_ol(istemci, eposta="c@ornek.com")
    set_id = _karsilastirma_seti(istemci, db, b1)

    baskasi = istemci.get(f"/api/setler/{set_id}/karsilastir", headers=b2)
    olmayan = istemci.get("/api/setler/99999/karsilastir", headers=b1)
    getir_baskasi = istemci.get(f"/api/setler/{set_id}", headers=b2)
    assert baskasi.status_code == olmayan.status_code == \
        getir_baskasi.status_code == 404
    assert baskasi.json() == olmayan.json()


def test_set_karsilastir_oturumsuz_401(istemci, db):
    b = kayit_ol(istemci)
    set_id = _karsilastirma_seti(istemci, db, b)
    istemci.cookies.clear()
    assert istemci.get(f"/api/setler/{set_id}/karsilastir").status_code == 401


def test_set_silinince_uyeler_silinmez(istemci, db):
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()
    istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/a", "set_idler": [s["id"]]})

    assert istemci.delete(f"/api/setler/{s['id']}", headers=b).status_code == 204
    assert db.query(Watch).count() == 1
    # Üyelik satırı gider (ON DELETE CASCADE), izlemenin kendisi kalır.
    assert db.query(Watch).one().setler == []


def test_baskasinin_setine_urun_eklenemez(istemci):
    a = kayit_ol(istemci, "a@ornek.com")
    c = kayit_ol(istemci, "c@ornek.com")
    s = istemci.post("/api/setler", headers=a, json={"ad": "Gizli"}).json()
    y = istemci.post("/api/izlemeler", headers=c, json={
        "url": "https://magaza.com/a", "set_idler": [s["id"]]})
    assert y.status_code == 400


# ─────────────────────────── uyarı ───────────────────────────

def test_uyari_listesi_ve_okundu(istemci, db):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    db.add(Alert(user_id=w.user_id, watch_id=w.id, tur="HEDEF",
                 baslik="Fiyat düştü", mesaj="Hedefin altına indi"))
    db.commit()

    assert istemci.get("/api/uyarilar/sayi", headers=b).json()["okunmamis"] == 1

    uyarilar = istemci.get("/api/uyarilar", headers=b).json()
    assert len(uyarilar) == 1

    assert istemci.post(f"/api/uyarilar/{uyarilar[0]['id']}/okundu",
                        headers=b).status_code == 204
    assert istemci.get("/api/uyarilar/sayi", headers=b).json()["okunmamis"] == 0


def test_baskasinin_uyarisi_gorunmez(istemci, db):
    a = kayit_ol(istemci, "a@ornek.com")
    c = kayit_ol(istemci, "c@ornek.com")
    i = istemci.post("/api/izlemeler", headers=a,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    db.add(Alert(user_id=w.user_id, watch_id=w.id, tur="HEDEF",
                 baslik="Gizli", mesaj="x"))
    db.commit()

    assert istemci.get("/api/uyarilar", headers=c).json() == []


# ─────────────────────── çerez tabanlı oturum ───────────────────────

def test_giris_httponly_cerez_kurar(istemci):
    """Tarayıcı istemcisi token'a hiç dokunmaz — XSS ile çalınamaz."""
    istemci.post("/api/auth/kayit",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    y = istemci.post("/api/auth/giris",
                     json={"eposta": "a@ornek.com", "parola": "parola1234"})
    cerez = y.headers["set-cookie"]
    assert "km_oturum=" in cerez
    assert "HttpOnly" in cerez
    assert "SameSite=lax" in cerez.replace("samesite", "SameSite")


def test_cerezle_kimlik_dogrulanir(istemci):
    """Authorization başlığı OLMADAN, sadece çerezle."""
    istemci.post("/api/auth/kayit",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    istemci.post("/api/auth/giris",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    y = istemci.get("/api/auth/ben")          # TestClient çerezi taşır
    assert y.status_code == 200
    assert y.json()["eposta"] == "a@ornek.com"


def test_cikis_cerezi_siler(istemci):
    istemci.post("/api/auth/kayit",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    istemci.post("/api/auth/giris",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    assert istemci.post("/api/auth/cikis").status_code == 204
    istemci.cookies.clear()
    assert istemci.get("/api/auth/ben").status_code == 401


def test_bearer_hala_calisir(istemci):
    """Programatik istemciler için standart yol korunuyor."""
    b = kayit_ol(istemci)
    istemci.cookies.clear()
    assert istemci.get("/api/auth/ben", headers=b).status_code == 200


# ─────────────────────── sistem uçları ───────────────────────

def test_saglik_veritabanina_dokunur(istemci):
    """Sadece 'ayakta' dönen uç, DB düşmüşken de sağlıklı görünür."""
    y = istemci.get("/saglik")
    assert y.status_code == 200
    assert y.json()["veritabani"] == "ayakta"


def test_metrics_prometheus_bicimi(istemci):
    y = istemci.get("/metrics")
    assert y.status_code == 200
    assert "keepmoney_" in y.text


def test_domain_sagligi_oran_hesaplar(istemci, db):
    from keepmoney.models import DomainHealth
    b = kayit_ol(istemci)
    db.add(DomainHealth(domain="magaza.com", basarili=8, basarisiz=2,
                        son_durum="OK"))
    db.commit()

    y = istemci.get("/api/sistem/domainler", headers=b)
    assert y.status_code == 200
    kayit = y.json()[0]
    assert kayit["domain"] == "magaza.com"
    assert kayit["basari_orani"] == 80.0


def test_sistem_ozeti_bayat_urunu_sayar(istemci, db):
    from datetime import timedelta

    from keepmoney.models import PriceReading, Product, Source, User
    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    k = db.query(User).one()
    # "Bayat" = son 24 saatte BAŞARILI okuması yok. `son_kontrol` taze olsa
    # bile (okuma denenmiş ama başarısız) ürün bayattır. Hepsinin aktif
    # izlemesi var (izlemesiz ürün sayılmaz: bkz. aşağıdaki test).
    taze = Product(ad="Taze", son_kontrol=utc_simdi())
    bayat = Product(ad="Bayat", son_kontrol=utc_simdi() - timedelta(days=3))
    denendi = Product(ad="Denendi ama okunamadı", son_kontrol=utc_simdi())
    db.add_all([taze, bayat, denendi])
    db.flush()
    for urun in (taze, bayat, denendi):
        db.add(Watch(user_id=k.id, product_id=urun.id))
    for urun, ne_zaman in ((taze, utc_simdi()),
                           (bayat, utc_simdi() - timedelta(days=3))):
        kaynak = Source(product_id=urun.id, host="magaza.com",
                        url=f"https://magaza.com/{urun.id}")
        db.add(kaynak)
        db.flush()
        db.add(PriceReading(source_id=kaynak.id, product_id=urun.id,
                            fiyat=100.0, ts=ne_zaman))
    db.commit()

    y = istemci.get("/api/sistem/ozet", headers=b).json()
    assert y["toplam_urun"] == 3
    assert y["bayat_urun"] == 2


def test_bayat_urun_yalnizca_aktif_izlemeli_urunu_sayar(istemci, db):
    """A2'den beri worker yalnızca aktif izlemesi olan ürünü tarar. Hem
    zamanlayıcı ölçümü hem `/api/sistem/ozet` AYNI servis fonksiyonundan:
    aktif izlemeli + okumasız ürün sayılır; yalnızca duraklatılmış izlemesi
    olan ve hiç izlemesi olmayan ürün SAYILMAZ. `toplam_urun` değişmez."""
    from keepmoney import zamanlayici as zm
    from keepmoney.models import Product, User
    from keepmoney.olcumler import bayat_urun, izlenen_urun

    b = kayit_ol(istemci)
    c = kayit_ol(istemci, eposta="c@ornek.com")
    k, k2 = db.query(User).order_by(User.id).all()
    aktif = Product(ad="Aktif izlemeli, okumasız")
    karisik = Product(ad="Biri duraklatmış, biri aktif")
    duraklatilmis = Product(ad="Yalnızca duraklatılmış izleme")
    izleyensiz = Product(ad="Hiç izleyeni yok")
    db.add_all([aktif, karisik, duraklatilmis, izleyensiz])
    db.flush()
    db.add_all([
        Watch(user_id=k.id, product_id=aktif.id),
        Watch(user_id=k.id, product_id=karisik.id, aktif=False),
        Watch(user_id=k2.id, product_id=karisik.id),
        Watch(user_id=k.id, product_id=duraklatilmis.id, aktif=False),
    ])
    db.commit()

    zm.Zamanlayici._olcumleri_guncelle(None, db)
    assert bayat_urun._value.get() == 2
    assert izlenen_urun._value.get() == 4

    for basliklar in (b, c):
        y = istemci.get("/api/sistem/ozet", headers=basliklar).json()
        assert y["bayat_urun"] == 2
        assert y["toplam_urun"] == 4


def test_sistem_uclari_kimlik_ister(istemci):
    assert istemci.get("/api/sistem/domainler").status_code == 401


@pytest.mark.parametrize(("sunucu", "beklenen"), [("smtp.gizli-saglayici.com", True), ("", False)])
def test_yapilandirma_eposta_gonderimini_kimliksiz_soyler(istemci, monkeypatch,
                                                          sunucu, beklenen):
    """Parolamı unuttum ekranında oturum yok; bilgi kimliksiz okunabilmeli.

    Yanıt YALNIZCA boolean taşır: SMTP sunucu adı/kullanıcısı sızmamalı.
    `setenv("")` da bilerek: yereldeki `.env` SMTP tanımlıysa test ona
    bağlı kalmasın.
    """
    from keepmoney.ayarlar import ayarlar

    monkeypatch.setenv("KEEPMONEY_SMTP_SUNUCU", sunucu)
    monkeypatch.setenv("KEEPMONEY_SMTP_KULLANICI", "gizli-kullanici")
    ayarlar.cache_clear()
    try:
        istemci.cookies.clear()
        y = istemci.get("/api/sistem/yapilandirma")
        assert y.status_code == 200
        assert y.json() == {"eposta_gonderimi": beklenen}
        assert "gizli" not in y.text
    finally:
        ayarlar.cache_clear()


def test_sifirlama_yaniti_smtp_yokken_de_tekduze(istemci, monkeypatch):
    """Gönderim kapalıyken de sıfırlama ucu hesabın varlığını SIZDIRMAZ."""
    from keepmoney.ayarlar import ayarlar

    monkeypatch.setenv("KEEPMONEY_SMTP_SUNUCU", "")
    ayarlar.cache_clear()
    try:
        kayit_ol(istemci, "var@ornek.com")
        istemci.cookies.clear()
        yanitlar = [istemci.post("/api/auth/parola/sifirlama-iste",
                                 json={"eposta": e})
                    for e in ("var@ornek.com", "yok@ornek.com")]
        assert [y.status_code for y in yanitlar] == [202, 202]
        assert yanitlar[0].json() == yanitlar[1].json()
    finally:
        ayarlar.cache_clear()


def test_kaynak_cikis_linki_dondurur(istemci, db):
    """Ortaklık kuralı olmayan mağazada çıkış linki = kanonik URL."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/urun/x"}).json()["id"]
    y = istemci.get(f"/api/izlemeler/{i}", headers=b).json()
    kaynak = y["urun"]["kaynaklar"][0]
    assert kaynak["cikis_url"] == kaynak["url"]
    assert kaynak["ortaklik"] is False


# ─────────────────────── güvenlik: hız sınırı ───────────────────────

def test_giris_brute_force_frenleniyor(istemci):
    """OWASP A07 — sözlük saldırısını ekonomik olmaktan çıkarır."""
    from keepmoney.ayarlar import ayarlar as _a

    GIRIS_LIMIT = _a().giris_limiti

    istemci.post("/api/auth/kayit",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})

    for _ in range(GIRIS_LIMIT):
        y = istemci.post("/api/auth/giris",
                         json={"eposta": "a@ornek.com", "parola": "yanlis1234"})
        assert y.status_code == 401

    y = istemci.post("/api/auth/giris",
                     json={"eposta": "a@ornek.com", "parola": "yanlis1234"})
    assert y.status_code == 429
    assert "Retry-After" in y.headers


def test_dogru_parola_sayaci_sifirlar(istemci):
    """Meşru kullanıcı, birkaç yanlış denemeden sonra kilitlenmemeli."""
    from keepmoney.ayarlar import ayarlar as _a

    GIRIS_LIMIT = _a().giris_limiti

    istemci.post("/api/auth/kayit",
                 json={"eposta": "a@ornek.com", "parola": "parola1234"})
    for _ in range(GIRIS_LIMIT - 1):
        istemci.post("/api/auth/giris",
                     json={"eposta": "a@ornek.com", "parola": "yanlis"})

    assert istemci.post("/api/auth/giris",
                        json={"eposta": "a@ornek.com",
                              "parola": "parola1234"}).status_code == 200
    # Sayaç sıfırlandı: yeniden limit kadar hakkı var
    for _ in range(GIRIS_LIMIT):
        assert istemci.post("/api/auth/giris",
                            json={"eposta": "a@ornek.com",
                                  "parola": "yanlis"}).status_code == 401


def test_kayit_spam_frenleniyor(istemci):
    from keepmoney.ayarlar import ayarlar as _a

    KAYIT_LIMIT = _a().kayit_limiti

    for n in range(KAYIT_LIMIT):
        assert istemci.post("/api/auth/kayit", json={
            "eposta": f"k{n}@ornek.com", "parola": "parola1234"}).status_code == 201

    y = istemci.post("/api/auth/kayit",
                     json={"eposta": "fazla@ornek.com", "parola": "parola1234"})
    assert y.status_code == 429


# ─────────────────────── güvenlik: başlıklar ───────────────────────

def test_guvenlik_basliklari_gonderiliyor(istemci):
    """OWASP A05 — clickjacking, MIME sniffing, referrer sızıntısı."""
    b = istemci.get("/saglik").headers
    assert b["X-Content-Type-Options"] == "nosniff"
    assert b["X-Frame-Options"] == "DENY"
    assert "strict-origin" in b["Referrer-Policy"]
    csp = b["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp


def test_hsts_yalnizca_uretimde(istemci):
    """Yerelde HSTS tarayıcıda kalıcı kaydolup geliştirmeyi bozar."""
    assert "Strict-Transport-Security" not in istemci.get("/saglik").headers


# ─────────────────────── güvenlik: SSRF ───────────────────────

def test_ic_ag_adresi_izlemeye_alinamaz(istemci):
    """OWASP A10 — bulut metadata ucu IAM anahtarı döndürür."""
    b = kayit_ol(istemci)
    for kotu in ("https://169.254.169.254/latest/meta-data/",
                 "https://127.0.0.1:5432/",
                 "https://10.0.0.5/admin"):
        y = istemci.post("/api/izlemeler", headers=b, json={"url": kotu})
        assert y.status_code == 400, kotu
        assert "izlenemez" in y.json()["detail"]


def test_http_disi_sema_reddedilir(istemci):
    b = kayit_ol(istemci)
    y = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "file:///etc/passwd"})
    assert y.status_code == 422        # pydantic HttpUrl zaten eler


# ─────────────────── kısmi güncelleme (PATCH) semantiği ───────────────────

def test_hedef_fiyat_temizlenebilir(istemci):
    """PATCH'te açık `null` "değeri sil" demektir.

    Eskiden döngü `if deger is not None` ile ilerliyordu; bu yüzden hedef
    fiyat bir kez konduktan sonra API'den ASLA kaldırılamıyordu — kullanıcı
    hedefi silmek isteyince tek çare izlemeyi silip yeniden eklemekti.
    """
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"hedef_fiyat": 42000})

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"hedef_fiyat": None})
    assert y.status_code == 200
    assert y.json()["hedef_fiyat"] is None


def test_acil_fiyat_ve_set_de_temizlenebilir(istemci):
    b = kayit_ol(istemci)
    set_id = istemci.post("/api/setler", headers=b,
                          json={"ad": "PC"}).json()["id"]
    i = istemci.post("/api/izlemeler", headers=b, json={
        "url": "https://magaza.com/a", "hedef_fiyat": 120,
        "acil_fiyat": 100, "set_idler": [set_id]}).json()["id"]

    # Boş liste = "hiçbir sette olmasın" (silme değil, tanım).
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"acil_fiyat": None, "set_idler": []})
    assert y.json()["acil_fiyat"] is None
    assert y.json()["set_idler"] == []


def test_dusus_yuzdesi_ve_yeniden_kur_gun_guncellenir_ve_okunur(istemci):
    """BACKLOG E1/E3 — yeni sütunlar PATCH ile yazılabiliyor VE yanıtta
    (GET/PATCH) geri okunabiliyor. E1 yalnızca şemayı ekledi; bu, o
    sütunların GERÇEKTEN uçtan erişilebilir olduğunu doğruluyor."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"dusus_yuzdesi": 15, "yeniden_kur_gun": 30})
    assert y.status_code == 200
    assert y.json()["dusus_yuzdesi"] == 15
    assert y.json()["yeniden_kur_gun"] == 30

    y = istemci.get("/api/izlemeler", headers=b)
    assert y.json()[0]["dusus_yuzdesi"] == 15
    assert y.json()[0]["yeniden_kur_gun"] == 30


def test_dusus_yuzdesi_ve_yeniden_kur_gun_temizlenebilir(istemci):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    istemci.patch(f"/api/izlemeler/{i}", headers=b,
                 json={"dusus_yuzdesi": 15, "yeniden_kur_gun": 30})

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"dusus_yuzdesi": None, "yeniden_kur_gun": None})
    assert y.json()["dusus_yuzdesi"] is None
    assert y.json()["yeniden_kur_gun"] is None


def test_yeniden_kur_gun_hic_sentinel_sifir_kabul_edilir(istemci):
    """`0` = "hiç" (bir daha yeniden kurma) — `sustur_gun`daki "0 = kaldır"
    ile AYNI sentinel deseni, `null`dan (dokunulmadı/varsayılan) AYRI."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"yeniden_kur_gun": 0})
    assert y.status_code == 200
    assert y.json()["yeniden_kur_gun"] == 0


def test_dusus_yuzdesi_araligin_disinda_422(istemci):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                         json={"dusus_yuzdesi": 0}).status_code == 422
    assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                         json={"dusus_yuzdesi": 91}).status_code == 422
    assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                         json={"dusus_yuzdesi": 1}).status_code == 200
    assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                         json={"dusus_yuzdesi": 90}).status_code == 200


def test_yeniden_kur_gun_araligin_disinda_422(istemci):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                         json={"yeniden_kur_gun": -1}).status_code == 422
    assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                         json={"yeniden_kur_gun": 366}).status_code == 422


def test_yeniden_kur_komutu_bildirim_gecmisini_sifirlar(istemci, db):
    """BACKLOG E4 — "tek tıkla şimdi yeniden kur". `yeniden_kur` bir sütun
    değil bir KOMUT: `son_bildirim_ts`/`son_bildirim_fiyat`i sıfırlar ki
    worker'ın `_hatirlatma_zamani`si beklemeden yeniden uyarabilsin."""
    from datetime import datetime

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    # Worker'ın normalde bir alarm sonrası yazacağı durumu elle kuruyoruz.
    w = db.query(Watch).filter(Watch.id == i).one()
    w.son_bildirim_ts = datetime(2026, 1, 1)
    w.son_bildirim_fiyat = 40000
    db.commit()

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"yeniden_kur": True})
    assert y.status_code == 200
    assert y.json()["son_bildirim_ts"] is None

    db.expire_all()
    w = db.query(Watch).filter(Watch.id == i).one()
    assert w.son_bildirim_ts is None
    assert w.son_bildirim_fiyat is None


def test_yeniden_kur_gonderilmeyince_bildirim_gecmisi_korunur(istemci, db):
    """`yeniden_kur` alanı hiç GÖNDERİLMEDİYSE dokunulmamalı — `sustur_gun`
    ve diğer komutlarla aynı `exclude_unset` ilkesi."""
    from datetime import datetime

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    w.son_bildirim_ts = datetime(2026, 1, 1)
    db.commit()

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"aktif": False})
    assert y.status_code == 200
    assert y.json()["son_bildirim_ts"] is not None


def test_dokunulmayan_alan_korunur(istemci):
    """`exclude_unset` sayesinde GÖNDERİLMEYEN alan sıfırlanmamalı —
    "null = temizle" kuralının bedeli bu olmamalı."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a",
                           "hedef_fiyat": 500}).json()["id"]

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"aktif": False})
    assert y.json()["hedef_fiyat"] == 500      # dokunulmadı
    assert y.json()["aktif"] is False


def test_bilinmeyen_alan_sessizce_yutulmaz(istemci, db):
    """Toplu atama (mass assignment) savunması.

    Şema bilinmeyen anahtarı zaten düşürüyor; asıl korumayı servis katmanı
    yapıyor — bot da aynı fonksiyonu çağırıyor ve orada Pydantic yok.
    """
    from keepmoney.models import User
    from keepmoney.servisler import izleme as svc

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    k = db.query(User).one()
    with pytest.raises(svc.IzlemeHatasi):
        svc.guncelle(db, k, i, user_id=999)
    with pytest.raises(svc.IzlemeHatasi):
        svc.guncelle(db, k, i, son_bildirim_ts=None)

    assert db.query(Watch).one().user_id == k.id


def test_hedef_degisince_bildirim_gecmisi_sifirlanir(istemci, db):
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    w = db.query(Watch).one()
    w.son_bildirim_fiyat = 999
    w.sustur_bitis = None
    db.commit()

    istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"hedef_fiyat": 100})
    db.expire_all()
    assert db.query(Watch).one().son_bildirim_fiyat is None


def test_ayni_hedef_yeniden_gonderilince_susturma_bozulmaz(istemci, db):
    """Arayüz aynı değeri geri gönderebiliyor; bu bir DEĞİŞİKLİK değildir ve
    kullanıcının kurduğu susturmayı kaldırmamalı."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a",
                           "hedef_fiyat": 100}).json()["id"]
    istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"sustur_gun": 7})

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"hedef_fiyat": 100})
    assert y.json()["sustur_bitis"] is not None


def test_ayni_istekte_hedef_ve_susturma_birlikte_calisir(istemci):
    """Eskiden hedef değişikliği susturmayı SESSİZCE eziyordu: kullanıcı
    "hedefi 100 yap ve 7 gün sustur" dediğinde susturma kayboluyordu."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"hedef_fiyat": 100, "sustur_gun": 7})
    assert y.json()["hedef_fiyat"] == 100
    assert y.json()["sustur_bitis"] is not None


# ─────────────────── sorgu sayısı (N+1) ───────────────────

def test_izleme_listesi_n_arti_bir_sorgu_yapmaz(istemci, db):
    """Liste hem web ana ekranında hem /liste komutunda her açılışta çekilir.

    `selectinload` olmadan her satırın ürünü ayrı SELECT açar; 20 izleme
    21 sorgu eder. Sabit sayı sınırı, gelecekte biri `.options()` satırını
    silerse testin bunu yakalamasını sağlar.
    """
    from sqlalchemy import event

    b = kayit_ol(istemci)
    for n in range(12):
        istemci.post("/api/izlemeler", headers=b,
                     json={"url": f"https://magaza.com/urun-{n}"})

    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        y = istemci.get("/api/izlemeler", headers=b)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)

    assert len(y.json()) == 12
    secmeler = [s for s in sorgular if s.lstrip().upper().startswith("SELECT")]
    # kullanıcı + izlemeler + ürünler + setler = 4, B1'in fiyat yaşı
    # (tek gruplu sorgu) ile 5; N+1 olsaydı 14+ olurdu
    assert len(secmeler) <= 5, f"{len(secmeler)} SELECT: {secmeler}"


# ─────────────────── kıvılcım ucu (BACKLOG A5) ───────────────────

def _gecmis_ekle(db, urun_id, kaynak_id, fiyat_gun_listesi):
    """`[(fiyat, kac_gun_once), ...]` biçiminde okuma ekler."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    simdi = utc_simdi()
    for fiyat, gun_once in fiyat_gun_listesi:
        db.add(PriceReading(product_id=urun_id, source_id=kaynak_id,
                            fiyat=fiyat, ts=simdi - timedelta(days=gun_once)))
    db.commit()


def test_kivilcimlar_tek_sorgu_aciyor(istemci, db):
    """Kabul ölçütü: uç TEK SQL sorgusu açıyor. Toplam beklenen 2: biri
    kimlik doğrulama (`db.get(User, ...)`, her uçta ödenen sabit maliyet),
    biri kıvılcım JOIN'i — ürün/izleme SAYISINDAN BAĞIMSIZ olmalı."""
    from sqlalchemy import event

    b = kayit_ol(istemci)
    for n in range(8):
        istemci.post("/api/izlemeler", headers=b,
                     json={"url": f"https://magaza.com/urun-{n}"})

    urunler = db.query(Product).all()
    kaynaklar = {k.product_id: k for k in db.query(Source).all()}
    for urun in urunler:
        _gecmis_ekle(db, urun.id, kaynaklar[urun.id].id,
                    [(1000 + g, g) for g in range(5)])

    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        y = istemci.get("/api/izlemeler/kivilcimlar", headers=b)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)

    assert y.status_code == 200
    assert len(y.json()) == 8                # 8 izlemenin hepsinde geçmiş var
    secmeler = [s for s in sorgular if s.lstrip().upper().startswith("SELECT")]
    assert len(secmeler) <= 2, f"{len(secmeler)} SELECT: {secmeler}"


def test_kivilcimlar_gecmisi_olmayan_izleme_sozlukte_yok(istemci, db):
    """Kabul ölçütü: geçmişi olmayan izleme BOŞ DİZİ değil, sözlükte hiç
    görünmüyor — "veri yok" ile "sıfır günlük geçmiş" ayrımı."""
    b = kayit_ol(istemci)
    gecmisli = istemci.post("/api/izlemeler", headers=b,
                           json={"url": "https://magaza.com/a"}).json()["id"]
    gecmissiz = istemci.post("/api/izlemeler", headers=b,
                            json={"url": "https://magaza.com/b"}).json()["id"]

    w = db.query(Watch).filter(Watch.id == gecmisli).one()
    kaynak = db.query(Source).filter(Source.product_id == w.product_id).one()
    _gecmis_ekle(db, w.product_id, kaynak.id, [(1000, 0)])

    y = istemci.get("/api/izlemeler/kivilcimlar", headers=b)
    veri = y.json()
    assert str(gecmisli) in veri
    assert str(gecmissiz) not in veri


def test_kivilcimlar_baskasinin_izlemesi_donmuyor(istemci, db):
    """Kabul ölçütü: başkasının izlemesi asla dönmüyor."""
    a = kayit_ol(istemci, eposta="a@ornek.com")
    c = kayit_ol(istemci, eposta="c@ornek.com")

    izleme_a = istemci.post("/api/izlemeler", headers=a,
                           json={"url": "https://magaza.com/a"}).json()["id"]
    izleme_c = istemci.post("/api/izlemeler", headers=c,
                           json={"url": "https://magaza.com/c"}).json()["id"]

    for izleme_id in (izleme_a, izleme_c):
        w = db.query(Watch).filter(Watch.id == izleme_id).one()
        kaynak = db.query(Source).filter(Source.product_id == w.product_id).one()
        _gecmis_ekle(db, w.product_id, kaynak.id, [(1000, 0)])

    y = istemci.get("/api/izlemeler/kivilcimlar", headers=c)
    veri = y.json()
    assert str(izleme_c) in veri
    assert str(izleme_a) not in veri


def test_kivilcimlar_gun_araligi_disinda_422(istemci):
    """Kabul ölçütü: `gun` 7-365 dışında 422."""
    b = kayit_ol(istemci)
    assert istemci.get("/api/izlemeler/kivilcimlar?gun=6",
                       headers=b).status_code == 422
    assert istemci.get("/api/izlemeler/kivilcimlar?gun=366",
                       headers=b).status_code == 422
    assert istemci.get("/api/izlemeler/kivilcimlar?gun=7",
                       headers=b).status_code == 200
    assert istemci.get("/api/izlemeler/kivilcimlar?gun=365",
                       headers=b).status_code == 200


def test_kivilcimlar_gun_basina_en_dusuk_fiyati_verir(istemci, db):
    """Değerler gün başına EN DÜŞÜK okuma, eskiden yeniye sıralı."""
    b = kayit_ol(istemci)
    izleme_id = istemci.post("/api/izlemeler", headers=b,
                            json={"url": "https://magaza.com/a"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == izleme_id).one()
    kaynak = db.query(Source).filter(Source.product_id == w.product_id).one()
    # Aynı güne (2 gün önce) iki okuma: düşük olan kazanmalı.
    _gecmis_ekle(db, w.product_id, kaynak.id,
                [(1200, 2), (1000, 2), (900, 1), (800, 0)])

    y = istemci.get("/api/izlemeler/kivilcimlar", headers=b)
    assert y.json()[str(izleme_id)] == [1000.0, 900.0, 800.0]


# ─────────────────── fırsatlar ucu (BACKLOG D1) ───────────────────

def _urun_kur(db, izleme_id, *, sinyal, yuzdelik, gecmis_gun):
    """Worker'ın her taramada yazacağı A1 sütunlarını elle kuruyoruz — D1
    "ek sorgu yok" diyor, yani `analiz.fiyat_baglami()` burada ÇALIŞMAZ,
    zaten yazılmış sütunlardan okur (bkz. `_gecmis_ekle`, aynı ilke)."""
    w = db.query(Watch).filter(Watch.id == izleme_id).one()
    urun = w.product
    urun.sinyal = sinyal
    urun.yuzdelik = yuzdelik
    urun.gecmis_gun = gecmis_gun
    db.commit()


def test_firsatlar_yuzdelige_gore_azalan_siralar(istemci, db):
    """Kabul ölçütü: sıralama yüzdeliğe göre azalan."""
    b = kayit_ol(istemci)
    az = istemci.post("/api/izlemeler", headers=b,
                      json={"url": "https://magaza.com/az"}).json()["id"]
    cok = istemci.post("/api/izlemeler", headers=b,
                       json={"url": "https://magaza.com/cok"}).json()["id"]
    orta = istemci.post("/api/izlemeler", headers=b,
                        json={"url": "https://magaza.com/orta"}).json()["id"]
    _urun_kur(db, az, sinyal="ucuz", yuzdelik=40, gecmis_gun=10)
    _urun_kur(db, cok, sinyal="dip", yuzdelik=95, gecmis_gun=10)
    _urun_kur(db, orta, sinyal="ucuz", yuzdelik=70, gecmis_gun=10)

    y = istemci.get("/api/firsatlar", headers=b)
    assert y.status_code == 200
    assert [i["id"] for i in y.json()] == [cok, orta, az]


def test_firsatlar_gecmisi_yetersiz_urun_listede_yok(istemci, db):
    """Kabul ölçütü: geçmişi yetersiz ürün listede yok. 3 günlük veriden
    "fırsat" demek yalan olur — `en_az_gun` (varsayılan 7) altındaki
    SESSİZCE elenir, hata değil, boş sayılır."""
    b = kayit_ol(istemci)
    yeterli = istemci.post("/api/izlemeler", headers=b,
                          json={"url": "https://magaza.com/yeterli"}).json()["id"]
    yetersiz = istemci.post("/api/izlemeler", headers=b,
                           json={"url": "https://magaza.com/yetersiz"}).json()["id"]
    hic_taranmamis = istemci.post(
        "/api/izlemeler", headers=b,
        json={"url": "https://magaza.com/hic"}).json()["id"]
    _urun_kur(db, yeterli, sinyal="dip", yuzdelik=90, gecmis_gun=7)
    _urun_kur(db, yetersiz, sinyal="dip", yuzdelik=99, gecmis_gun=6)
    # `hic_taranmamis`: sinyal/yuzdelik/gecmis_gun hepsi NULL — hiç kurulmadı.

    y = istemci.get("/api/firsatlar", headers=b)
    donenler = [i["id"] for i in y.json()]
    assert donenler == [yeterli]
    assert yetersiz not in donenler
    assert hic_taranmamis not in donenler


def test_firsatlar_en_az_gun_parametresi_esigi_yukseltir(istemci, db):
    """`en_az_gun` çağıran tarafından SIKILAŞTIRILABİLİR — varsayılanı
    (7) geçen bir ürün, çağıran 30 isteyince yine elenebilmeli."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    _urun_kur(db, i, sinyal="dip", yuzdelik=90, gecmis_gun=10)

    assert len(istemci.get("/api/firsatlar?en_az_gun=7", headers=b).json()) == 1
    assert len(istemci.get("/api/firsatlar?en_az_gun=30", headers=b).json()) == 0


def test_firsatlar_varsayilanda_pahali_gorunmez(istemci, db):
    """"Fırsatlar" sayfası tanım gereği yalnızca iyi fiyatları gösterir —
    `sinyal` parametresi verilmezse "pahalı" işaretli ürün ASLA dönmez."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    _urun_kur(db, i, sinyal="pahali", yuzdelik=5, gecmis_gun=10)

    y = istemci.get("/api/firsatlar", headers=b)
    assert y.json() == []


def test_firsatlar_sinyal_parametresiyle_pahali_de_istenebilir(istemci, db):
    """Ama açıkça istenirse (`sinyal=pahali`) döner — süzgeç kısıtlayıcı,
    gizleyici değil."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    _urun_kur(db, i, sinyal="pahali", yuzdelik=5, gecmis_gun=10)

    y = istemci.get("/api/firsatlar?sinyal=pahali", headers=b)
    assert [x["id"] for x in y.json()] == [i]


def test_firsatlar_gecersiz_sinyal_422(istemci):
    b = kayit_ol(istemci)
    y = istemci.get("/api/firsatlar?sinyal=dip,cokucuz", headers=b)
    assert y.status_code == 422


def test_firsatlar_baskasinin_izlemesi_donmuyor(istemci, db):
    """Kabul ölçütü: başkasının izlemesi asla dönmüyor."""
    a = kayit_ol(istemci, eposta="a@ornek.com")
    c = kayit_ol(istemci, eposta="c@ornek.com")

    izleme_a = istemci.post("/api/izlemeler", headers=a,
                           json={"url": "https://magaza.com/a"}).json()["id"]
    izleme_c = istemci.post("/api/izlemeler", headers=c,
                           json={"url": "https://magaza.com/c"}).json()["id"]
    _urun_kur(db, izleme_a, sinyal="dip", yuzdelik=90, gecmis_gun=10)
    _urun_kur(db, izleme_c, sinyal="dip", yuzdelik=90, gecmis_gun=10)

    y = istemci.get("/api/firsatlar", headers=c)
    donenler = [i["id"] for i in y.json()]
    assert donenler == [izleme_c]
    assert izleme_a not in donenler


def test_firsatlar_ek_sorgu_acmaz(istemci, db):
    """Kabul ölçütü: ek sorgu yok — A1 sütunlarından okunuyor.
    `izlemeler()`in kendi N+1 testiyle AYNI ilke: `analiz.fiyat_baglami()`
    ürün başına çağrılsaydı SELECT sayısı ürün sayısıyla birlikte artardı.
    """
    from sqlalchemy import event

    b = kayit_ol(istemci)
    for n in range(10):
        i = istemci.post("/api/izlemeler", headers=b,
                         json={"url": f"https://magaza.com/urun-{n}"}).json()["id"]
        _urun_kur(db, i, sinyal="dip", yuzdelik=50 + n, gecmis_gun=10)

    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        y = istemci.get("/api/firsatlar", headers=b)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)

    assert len(y.json()) == 10
    secmeler = [s for s in sorgular if s.lstrip().upper().startswith("SELECT")]
    # kullanıcı + izlemeler+ürün JOIN'i + ürünler + setler = 4, B1'in fiyat
    # yaşı (tek gruplu sorgu) ile 5; ürün sayısıyla artan bir sorgu olsaydı
    # (N+1) 13+ olurdu.
    assert len(secmeler) <= 5, f"{len(secmeler)} SELECT: {secmeler}"


# ─────────────────── izleyen sayacı ───────────────────

def test_sayac_negatife_dusmez(istemci, db):
    """Sayaç DB'de tek UPDATE ile değişiyor; taban kontrolü de SQL'de olmalı."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    urun = db.query(Product).one()
    urun.izleyen_sayisi = 0            # tutarsız veri: elle bozuyoruz
    db.commit()

    istemci.delete(f"/api/izlemeler/{i}", headers=b)
    db.expire_all()
    assert db.query(Product).one().izleyen_sayisi == 0


def test_sayac_null_iken_de_artar(istemci, db):
    """Eski satırlarda `izleyen_sayisi` NULL olabilir (sütun nullable).
    SQL'de NULL + 1 = NULL — CASE olmazsa sayaç sessizce kaybolur."""
    b = kayit_ol(istemci)
    istemci.post("/api/izlemeler", headers=b, json={"url": "https://magaza.com/a"})
    urun = db.query(Product).one()
    urun.izleyen_sayisi = None
    db.commit()

    c = kayit_ol(istemci, "c@ornek.com")
    istemci.post("/api/izlemeler", headers=c, json={"url": "https://magaza.com/a"})
    db.expire_all()
    assert db.query(Product).one().izleyen_sayisi == 1


# ─────────────────── ölçümler gerçekten yayınlanıyor mu ───────────────────

def test_api_metrics_kendi_trafigini_bildirir(istemci):
    """`/metrics` ucunun ÇALIŞMASI yetmez, İÇİ DOLU olmalı.

    Bu test bir mimari hatayı kilitliyor: tarama sayaçları AYRI süreçte
    (`tarayici`) artıyor ve API'nin kayıt defterinde asla görünmüyor.
    Bir dönem `/metrics` yalnızca `python_*` varsayılanlarını döndürüyordu —
    uç ayakta, pano boş. API kendi ölçebildiği şeyi ölçmeli.
    """
    b = kayit_ol(istemci)
    istemci.get("/api/izlemeler", headers=b)

    y = istemci.get("/metrics")
    assert "keepmoney_http_istek_toplam" in y.text
    assert 'rota="/api/izlemeler"' in y.text


def test_olcum_etiketi_ham_yol_degil_rota_sablonu(istemci):
    """Kardinalite patlaması koruması: ham yol etiketlenirse her izleme
    kimliği yeni bir zaman serisi doğurur ve Prometheus şişer."""
    b = kayit_ol(istemci)
    for n in range(3):
        i = istemci.post("/api/izlemeler", headers=b,
                         json={"url": f"https://magaza.com/u{n}"}).json()["id"]
        istemci.get(f"/api/izlemeler/{i}", headers=b)

    y = istemci.get("/metrics")
    assert 'rota="/api/izlemeler/{izleme_id}"' in y.text
    for i in (1, 2, 3):
        assert f'rota="/api/izlemeler/{i}"' not in y.text


def test_eslesmeyen_yol_olculmez(istemci):
    """404 üreten rastgele URL'ler etiket üretmemeli — yoksa bir tarayıcı
    tek başına ölçüm deposunu doldurabilir."""
    istemci.get("/boyle-bir-yol-yok-12345")
    y = istemci.get("/metrics")
    assert "boyle-bir-yol-yok" not in y.text


def test_metrics_ucu_kendini_saymaz(istemci):
    istemci.get("/metrics")
    y = istemci.get("/metrics")
    assert 'rota="/metrics"' not in y.text


# ─────────────────── yapılandırma tuzakları ───────────────────

def test_ozel_cerez_adiyla_oturum_calisir(oturum_fabrikasi, monkeypatch):
    """`KEEPMONEY_OTURUM_CEREZI` değiştirilince oturum BOZULUYORDU: çerezi
    kuran taraf ayarı okuyor, okuyan taraf adı sabit yazıyordu. Giriş 200
    dönüyor, çerez kuruluyor, sonraki her istek 401 oluyordu."""
    from keepmoney.ayarlar import ayarlar

    monkeypatch.setenv("KEEPMONEY_OTURUM_CEREZI", "km_ozel")
    ayarlar.cache_clear()
    try:
        app = uygulama_olustur()

        def test_db():
            d = oturum_fabrikasi()
            try:
                yield d
            finally:
                d.close()

        app.dependency_overrides[get_db] = test_db
        with TestClient(app) as c:
            c.post("/api/auth/kayit",
                   json={"eposta": "a@ornek.com", "parola": "parola1234"})
            g = c.post("/api/auth/giris",
                       json={"eposta": "a@ornek.com", "parola": "parola1234"})
            assert g.status_code == 200
            assert "km_ozel" in c.cookies
            assert c.get("/api/auth/ben").status_code == 200
    finally:
        ayarlar.cache_clear()


def test_jwt_algoritmasi_none_olamaz(monkeypatch):
    """`alg=none` JWT'nin klasik açığı: imza doğrulaması tümden kapanır ve
    herkes istediği kullanıcı adına token üretir. Ayar açılışta reddetmeli."""
    import pydantic

    from keepmoney.ayarlar import Ayarlar

    monkeypatch.setenv("KEEPMONEY_JWT_ALGORITMA", "none")
    with pytest.raises(pydantic.ValidationError):
        Ayarlar()


def test_gecerli_hmac_algoritmalari_kabul_edilir(monkeypatch):
    from keepmoney.ayarlar import Ayarlar
    monkeypatch.setenv("KEEPMONEY_JWT_ALGORITMA", "HS512")
    assert Ayarlar().jwt_algoritma == "HS512"


# ─────────────────── set kısmi güncelleme ───────────────────

def test_set_sadece_butce_guncellenebilir(istemci):
    """PATCH ucu oluşturma şemasını yeniden kullanıyordu; `ad` zorunlu
    olduğu için "sadece bütçeyi değiştir" isteği 422 dönüyordu."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/setler", headers=b,
                     json={"ad": "PC Toplama", "hedef_butce": 50000}).json()["id"]

    y = istemci.patch(f"/api/setler/{i}", headers=b, json={"hedef_butce": 42000})
    assert y.status_code == 200
    assert y.json()["hedef_butce"] == 42000
    assert y.json()["ad"] == "PC Toplama"      # dokunulmadı


def test_set_butcesi_temizlenebilir(istemci):
    b = kayit_ol(istemci)
    i = istemci.post("/api/setler", headers=b,
                     json={"ad": "Kombin", "hedef_butce": 5000}).json()["id"]
    y = istemci.patch(f"/api/setler/{i}", headers=b, json={"hedef_butce": None})
    assert y.json()["hedef_butce"] is None
    assert y.json()["hedefte"] is False


def test_set_bilinmeyen_alan_reddedilir(istemci, db):
    """İzleme servisindeki toplu atama düzeltmesinin ikizi — kural iki
    serviste kopyalanmıştı, biri düzeltilip diğeri geride kalmıştı."""
    from keepmoney.models import User
    from keepmoney.servisler import setler as svc

    b = kayit_ol(istemci)
    i = istemci.post("/api/setler", headers=b, json={"ad": "S"}).json()["id"]
    k = db.query(User).one()

    with pytest.raises(svc.SetHatasi):
        svc.guncelle(db, k, i, user_id=999)


def test_set_listesi_n_arti_bir_yapmaz(istemci, db):
    from sqlalchemy import event

    b = kayit_ol(istemci)
    for n in range(4):
        s = istemci.post("/api/setler", headers=b,
                         json={"ad": f"S{n}"}).json()["id"]
        for m in range(3):
            istemci.post("/api/izlemeler", headers=b, json={
                "url": f"https://magaza.com/s{n}-u{m}", "set_idler": [s]})

    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        if ifade.lstrip().upper().startswith("SELECT"):
            sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        y = istemci.get("/api/setler", headers=b)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)

    assert len(y.json()) == 4
    # kullanıcı + setler + üyeler + ürünler ≈ 4; N+1 olsaydı 17+ olurdu
    assert len(sorgular) <= 6, f"{len(sorgular)} SELECT"


def test_urun_detayi_gecmisi_tek_kez_okur(istemci, db):
    """`gunluk_seri` ve `baglam` ayrı ayrı tüm fiyat geçmişini çekiyordu."""
    from datetime import timedelta

    from keepmoney.servisler import urun as urun_svc
    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    p = db.query(Product).one()
    kaynak = db.query(Source).one()
    p.guncel_fiyat = 1000
    for gun in range(10):
        db.add(PriceReading(product_id=p.id, source_id=kaynak.id, fiyat=1000,
                            ts=utc_simdi() - timedelta(days=gun)))
    db.commit()

    cagrilar = []
    gercek = urun_svc.okumalar

    def sayan(dbo, urun_id):
        cagrilar.append(urun_id)
        return gercek(dbo, urun_id)

    urun_svc.okumalar = sayan
    try:
        y = istemci.get(f"/api/izlemeler/{i}", headers=b)
    finally:
        urun_svc.okumalar = gercek

    assert y.status_code == 200
    assert len(cagrilar) == 1, f"{len(cagrilar)} kez okundu"


# ─────────────────── yabancı anahtar silme kuralları ───────────────────

def test_uyarisi_olan_izleme_silinebilir(istemci, db):
    """GERÇEK HATA: kural yokken Postgres'te "takipten çıkar" düğmesi, o
    üründen bir kez bile uyarı almış her kullanıcı için yabancı anahtar
    ihlaliyle 500 dönüyordu. SQLite yabancı anahtarları zorlamadığı için
    testler görmüyordu (artık zorluyor — bkz. db.py)."""
    from keepmoney.models import User

    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    k = db.query(User).one()
    db.add(Alert(user_id=k.id, watch_id=i, tur="HEDEF", baslik="b", mesaj="m"))
    db.commit()

    assert istemci.delete(f"/api/izlemeler/{i}", headers=b).status_code == 204

    # Uyarı SİLİNMEZ — olmuş bir olayın kaydıdır; yalnızca bağı kopar.
    db.expire_all()
    uyari = db.query(Alert).one()
    assert uyari.watch_id is None
    assert uyari.baslik == "b"


def test_hesap_silinince_uyarilari_da_gider(istemci, db):
    from keepmoney.models import User
    from keepmoney.servisler import kullanici as k_svc

    b = kayit_ol(istemci)
    istemci.post("/api/izlemeler", headers=b, json={"url": "https://magaza.com/a"})
    k = db.query(User).one()
    db.add(Alert(user_id=k.id, tur="DIP", baslik="b", mesaj="m"))
    db.commit()

    k_svc.hesabi_sil(db, k, "parola1234")
    db.expire_all()
    assert db.query(User).count() == 0
    assert db.query(Alert).count() == 0
    assert db.query(Watch).count() == 0
    # Küresel geçmiş KİŞİSEL VERİ DEĞİL — kalır.
    assert db.query(Product).count() == 1


# ─────────────────── parola sıfırlama ───────────────────

@pytest.fixture
def sahte_posta(monkeypatch):
    """Gönderilen e-postaları yakalar — gerçek SMTP yok."""
    from keepmoney import eposta

    kutu: list[tuple[str, str, str]] = []

    class Sahte:
        def gonder(self, alici, konu, govde):
            kutu.append((alici, konu, govde))
            return True

    monkeypatch.setattr(eposta, "postaci", lambda: Sahte())
    # Rota modülü `postaci`yi kendi ad alanına almış
    from keepmoney.api.rotalar import auth as auth_rota
    monkeypatch.setattr(auth_rota, "postaci", lambda: Sahte())
    return kutu


def _tokeni_al(kutu, yol: str) -> str:
    """Kutudaki SON e-postadan token çıkarır.

    Yol adıyla arıyoruz: kayıt sırasında doğrulama e-postası da gidiyor ve
    ikisi de `?token=` içeriyor — ilk eşleşmeyi almak yanlış token verir.
    """
    for _, _, govde in reversed(kutu):
        if f"/{yol}?token=" in govde:
            return govde.split(f"/{yol}?token=")[1].split()[0]
    raise AssertionError(f"kutuda /{yol} bağlantısı yok: {kutu}")


def test_parola_sifirlama_uctan_uca(istemci, sahte_posta):
    """Bu akış HİÇ YOKTU: parolasını unutan kullanıcı hesabını tamamen
    kaybediyordu. Gerçek bir üründe pazarlık konusu değil."""
    kayit_ol(istemci, "a@ornek.com", "eskiparola123")

    y = istemci.post("/api/auth/parola/sifirlama-iste",
                     json={"eposta": "a@ornek.com"})
    assert y.status_code == 202

    token = _tokeni_al(sahte_posta, "parola-sifirla")
    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": token, "parola": "yeniparola456"})
    assert y.status_code == 200

    # Yeni parola çalışır, eskisi çalışmaz
    assert istemci.post("/api/auth/giris", json={
        "eposta": "a@ornek.com", "parola": "yeniparola456"}).status_code == 200
    assert istemci.post("/api/auth/giris", json={
        "eposta": "a@ornek.com", "parola": "eskiparola123"}).status_code == 401


def test_sifirlama_tokeni_tek_kullanimlik(istemci, sahte_posta):
    kayit_ol(istemci, "a@ornek.com")
    istemci.post("/api/auth/parola/sifirlama-iste", json={"eposta": "a@ornek.com"})
    token = _tokeni_al(sahte_posta, "parola-sifirla")

    assert istemci.post("/api/auth/parola/sifirla",
                        json={"token": token, "parola": "yeni12345"}).status_code == 200
    # İkinci kullanım reddedilmeli
    assert istemci.post("/api/auth/parola/sifirla",
                        json={"token": token, "parola": "baska12345"}).status_code == 400


def test_suresi_dolmus_sifirlama_tokeni_reddedilir(istemci, sahte_posta, db):
    from datetime import timedelta

    from keepmoney.models import User
    from keepmoney.zaman import utc_simdi

    kayit_ol(istemci, "a@ornek.com")
    istemci.post("/api/auth/parola/sifirlama-iste", json={"eposta": "a@ornek.com"})
    token = _tokeni_al(sahte_posta, "parola-sifirla")

    k = db.query(User).one()
    k.parola_sifirlama_biter = utc_simdi() - timedelta(minutes=1)
    db.commit()

    assert istemci.post("/api/auth/parola/sifirla",
                        json={"token": token, "parola": "yeni12345"}).status_code == 400


def test_olmayan_eposta_ayni_cevabi_verir(istemci, sahte_posta):
    """HESAP SAYIMI SIZMASIN: farklı cevap, hangi adreslerin kayıtlı
    olduğunu söyler ve o liste doğrudan kimlik avı için kullanılır."""
    kayit_ol(istemci, "var@ornek.com")
    sahte_posta.clear()

    a = istemci.post("/api/auth/parola/sifirlama-iste",
                     json={"eposta": "var@ornek.com"})
    b = istemci.post("/api/auth/parola/sifirlama-iste",
                     json={"eposta": "yok@ornek.com"})

    assert a.status_code == b.status_code == 202
    assert a.json() == b.json()
    assert len(sahte_posta) == 1        # yalnızca gerçek adrese gitti


def test_token_veritabaninda_ham_saklanmaz(istemci, sahte_posta, db):
    """Sıfırlama token'ı paroladan farksız yetki taşır. Ham saklanırsa bir
    veritabanı sızıntısı doğrudan hesap devralmadır."""
    from keepmoney.models import User

    kayit_ol(istemci, "a@ornek.com")
    istemci.post("/api/auth/parola/sifirlama-iste", json={"eposta": "a@ornek.com"})
    token = _tokeni_al(sahte_posta, "parola-sifirla")

    db.expire_all()
    k = db.query(User).one()
    assert k.parola_sifirlama_hash != token
    assert len(k.parola_sifirlama_hash) == 64      # sha256 hex


def test_sifirlama_hiz_siniri(istemci, sahte_posta):
    """Sınırsız bırakılırsa birinin posta kutusuna bombardıman yapılabilir."""
    from keepmoney.ayarlar import ayarlar as _ayarlar

    SIFIRLAMA_LIMIT = _ayarlar().sifirlama_limiti

    kayit_ol(istemci, "a@ornek.com")
    for _ in range(SIFIRLAMA_LIMIT):
        istemci.post("/api/auth/parola/sifirlama-iste", json={"eposta": "a@ornek.com"})
    y = istemci.post("/api/auth/parola/sifirlama-iste", json={"eposta": "a@ornek.com"})
    assert y.status_code == 429


def test_sifirlama_sonrasi_oturum_acilir(istemci, sahte_posta):
    kayit_ol(istemci, "a@ornek.com")
    istemci.cookies.clear()
    istemci.post("/api/auth/parola/sifirlama-iste", json={"eposta": "a@ornek.com"})
    token = _tokeni_al(sahte_posta, "parola-sifirla")
    istemci.post("/api/auth/parola/sifirla",
                 json={"token": token, "parola": "yeni12345"})
    assert istemci.get("/api/auth/ben").status_code == 200


# ─────────────────── e-posta doğrulama ───────────────────

def test_kayitta_dogrulama_baglantisi_gider(istemci, sahte_posta):
    kayit_ol(istemci, "a@ornek.com")
    assert any("doğrula" in konu for _, konu, _ in sahte_posta)


def test_eposta_dogrulanir(istemci, sahte_posta):
    b = kayit_ol(istemci, "a@ornek.com")
    assert istemci.get("/api/auth/ben", headers=b).json()["eposta_dogrulandi"] is False

    token = _tokeni_al(sahte_posta, "eposta-dogrula")
    y = istemci.post("/api/auth/eposta/dogrula", json={"token": token})
    assert y.status_code == 200
    assert y.json()["eposta_dogrulandi"] is True


def test_gecersiz_dogrulama_tokeni_reddedilir(istemci):
    y = istemci.post("/api/auth/eposta/dogrula", json={"token": "x" * 40})
    assert y.status_code == 400


def test_dogrulama_yeniden_gonderilebilir(istemci, sahte_posta):
    b = kayit_ol(istemci, "a@ornek.com")
    sahte_posta.clear()
    y = istemci.post("/api/auth/eposta/dogrulama-gonder", headers=b)
    assert y.status_code == 202
    assert len(sahte_posta) == 1


def test_parola_sifirlama_epostayi_da_dogrular(istemci, sahte_posta):
    """Kullanıcı o kutuya erişebildiğini kanıtladı — ayrıca doğrulatmak
    gereksiz sürtünme olurdu."""
    b = kayit_ol(istemci, "a@ornek.com")
    istemci.post("/api/auth/parola/sifirlama-iste", json={"eposta": "a@ornek.com"})
    token = _tokeni_al(sahte_posta, "parola-sifirla")
    y = istemci.post("/api/auth/parola/sifirla",
                     json={"token": token, "parola": "yeni12345"})
    assert y.json()["eposta_dogrulandi"] is True
    _ = b


# ─────────────────── hesap silme (KVKK) ───────────────────

def test_hesap_silinir(istemci, db):
    from keepmoney.models import User

    b = kayit_ol(istemci, "a@ornek.com", "parola1234")
    istemci.post("/api/izlemeler", headers=b, json={"url": "https://magaza.com/a"})

    y = istemci.request("DELETE", "/api/auth/hesap", headers=b,
                        json={"parola": "parola1234"})
    assert y.status_code == 204
    assert db.query(User).count() == 0
    assert db.query(Watch).count() == 0


def test_hesap_silmede_parola_dogrulanir(istemci, db):
    """Oturumu çalınmış birinin hesabı silmesini zorlaştırır."""
    from keepmoney.models import User

    b = kayit_ol(istemci, "a@ornek.com", "parola1234")
    y = istemci.request("DELETE", "/api/auth/hesap", headers=b,
                        json={"parola": "yanlisparola"})
    assert y.status_code == 403
    assert db.query(User).count() == 1


def test_hesap_silinince_kuresel_gecmis_kalir(istemci, db):
    """Fiyat geçmişi KİŞİSEL VERİ DEĞİL — bir ekran kartının dünkü fiyatı
    kimseye ait değildir ve diğer kullanıcıların hafızasıdır."""
    b = kayit_ol(istemci, "a@ornek.com", "parola1234")
    istemci.post("/api/izlemeler", headers=b, json={"url": "https://magaza.com/a"})
    urun = db.query(Product).one()
    kaynak = db.query(Source).one()
    db.add(PriceReading(product_id=urun.id, source_id=kaynak.id, fiyat=1000))
    db.commit()

    istemci.request("DELETE", "/api/auth/hesap", headers=b,
                    json={"parola": "parola1234"})
    db.expire_all()
    assert db.query(PriceReading).count() == 1
    assert db.query(Product).one().izleyen_sayisi == 0


def test_hesap_silmek_kimlik_ister(istemci):
    y = istemci.request("DELETE", "/api/auth/hesap", json={"parola": "x"})
    assert y.status_code == 401


# ─────────────────── bildirim sayfalama ───────────────────

def test_uyarilar_sayfalanir(istemci, db):
    """Liste sabit 50'de kesiliyordu ve daha eskisine ulaşmanın yolu yoktu."""
    from keepmoney.models import User

    b = kayit_ol(istemci)
    k = db.query(User).one()
    for n in range(120):
        db.add(Alert(user_id=k.id, tur="HEDEF", baslik=f"u{n:03d}", mesaj="m"))
    db.commit()

    ilk = istemci.get("/api/uyarilar?limit=50&offset=0", headers=b).json()
    ikinci = istemci.get("/api/uyarilar?limit=50&offset=50", headers=b).json()
    ucuncu = istemci.get("/api/uyarilar?limit=50&offset=100", headers=b).json()

    assert len(ilk) == 50
    assert len(ikinci) == 50
    assert len(ucuncu) == 20            # kalan
    # Sayfalar ÇAKIŞMAMALI
    kimlikler = [u["id"] for u in ilk + ikinci + ucuncu]
    assert len(set(kimlikler)) == 120


def test_uyari_limiti_ust_sinirla_kisitli(istemci):
    """İstemci `limit=100000` diyerek tabloyu belleğe çekememeli."""
    b = kayit_ol(istemci)
    assert istemci.get("/api/uyarilar?limit=100000", headers=b).status_code == 422
    assert istemci.get("/api/uyarilar?limit=0", headers=b).status_code == 422
    assert istemci.get("/api/uyarilar?offset=-5", headers=b).status_code == 422


def test_uyari_sirasi_kararli(istemci, db):
    """Aynı saniyede üretilen bildirimlerde `created_at` tek başına kararlı
    sıralama vermez; sayfalar arasında kayıt tekrarlanır ya da atlanır."""
    from keepmoney.models import User
    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    k = db.query(User).one()
    ayni_an = utc_simdi()
    for n in range(10):
        db.add(Alert(user_id=k.id, tur="DIP", baslik=f"a{n}", mesaj="m",
                     created_at=ayni_an))
    db.commit()

    a = [u["id"] for u in istemci.get("/api/uyarilar?limit=5&offset=0",
                                      headers=b).json()]
    c = [u["id"] for u in istemci.get("/api/uyarilar?limit=5&offset=5",
                                      headers=b).json()]
    assert not set(a) & set(c), "sayfalar çakışıyor — sıralama kararsız"


# ─────────────────── G2: türe/ürüne göre süzme ───────────────────

def test_uyarilar_tur_sungeci_calisir(istemci, db):
    from keepmoney.models import User

    b = kayit_ol(istemci)
    k = db.query(User).one()
    db.add(Alert(user_id=k.id, tur="HEDEF", baslik="h1", mesaj="m"))
    db.add(Alert(user_id=k.id, tur="DIP", baslik="d1", mesaj="m"))
    db.add(Alert(user_id=k.id, tur="SET_HEDEF", baslik="s1", mesaj="m"))
    db.commit()

    y = istemci.get("/api/uyarilar?tur=HEDEF", headers=b).json()
    assert len(y) == 1
    assert y[0]["baslik"] == "h1"


def test_uyarilar_coklu_tur_sungeci_or_ile_calisir(istemci, db):
    """BACKLOG G2: arayüzdeki "düşüş" filtresi YUZDE ve DIP'i BİRLİKTE
    gösterir — `?tur=` tekrarlanan parametre, OR mantığıyla eşleşir."""
    from keepmoney.models import User

    b = kayit_ol(istemci)
    k = db.query(User).one()
    db.add(Alert(user_id=k.id, tur="YUZDE", baslik="y1", mesaj="m"))
    db.add(Alert(user_id=k.id, tur="DIP", baslik="d1", mesaj="m"))
    db.add(Alert(user_id=k.id, tur="HEDEF", baslik="h1", mesaj="m"))
    db.commit()

    y = istemci.get("/api/uyarilar?tur=YUZDE&tur=DIP", headers=b).json()
    basliklar = {u["baslik"] for u in y}
    assert basliklar == {"y1", "d1"}


def test_uyarilar_gecersiz_tur_422(istemci):
    """Kabul ölçütü: geçersiz `tur` değerinde 422."""
    b = kayit_ol(istemci)
    assert istemci.get("/api/uyarilar?tur=YANLIS", headers=b).status_code == 422


def test_uyarilar_watch_id_daraltmasi(istemci, db):
    """BACKLOG G2: "yalnızca bu ürünün uyarıları" — ürüne göre daraltma."""
    b = kayit_ol(istemci)
    i1 = istemci.post("/api/izlemeler", headers=b,
                      json={"url": "https://magaza.com/a"}).json()["id"]
    i2 = istemci.post("/api/izlemeler", headers=b,
                      json={"url": "https://magaza.com/b"}).json()["id"]
    kullanici_id = db.query(Watch).filter(Watch.id == i1).one().user_id
    db.add(Alert(user_id=kullanici_id, watch_id=i1, tur="HEDEF", baslik="urun1", mesaj="m"))
    db.add(Alert(user_id=kullanici_id, watch_id=i2, tur="HEDEF", baslik="urun2", mesaj="m"))
    db.commit()

    y = istemci.get(f"/api/uyarilar?watch_id={i1}", headers=b).json()
    assert len(y) == 1
    assert y[0]["baslik"] == "urun1"


def test_uyarilar_suzgecle_sayfalama_dogru_calisir(istemci, db):
    """Kabul ölçütü: süzgeçle sayfalama birlikte doğru çalışıyor — sayfalama
    SÜZÜLMÜŞ kümeye göre olmalı, tüm tabloya göre değil."""
    from keepmoney.models import User

    b = kayit_ol(istemci)
    k = db.query(User).one()
    for n in range(5):
        db.add(Alert(user_id=k.id, tur="HEDEF", baslik=f"h{n}", mesaj="m"))
    for n in range(5):
        db.add(Alert(user_id=k.id, tur="DIP", baslik=f"d{n}", mesaj="m"))
    db.commit()

    ilk = istemci.get("/api/uyarilar?tur=HEDEF&limit=3&offset=0", headers=b).json()
    ikinci = istemci.get("/api/uyarilar?tur=HEDEF&limit=3&offset=3", headers=b).json()
    assert len(ilk) == 3
    assert len(ikinci) == 2
    assert all(u["tur"] == "HEDEF" for u in ilk + ikinci)
    kimlikler = [u["id"] for u in ilk + ikinci]
    assert len(set(kimlikler)) == 5   # çakışma yok, DIP hiç sızmadı


# ─────────────────── G3: uyarıdan tek tıkla eylem ───────────────────

def test_uyarida_magaza_url_en_ucuz_kaynagi_verir(istemci, db):
    """Kabul ölçütü: "Mağazaya git" o an EN UCUZ kaynağa gitmeli, ilk
    eklenen kaynağa değil — ikinci eklenen kaynak burada ucuz olan."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/pahali"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    ilk_kaynak = db.query(Source).filter(Source.product_id == w.product_id).one()
    ilk_kaynak.durum = "OK"
    ilk_kaynak.son_fiyat = 1000
    db.add(Source(product_id=w.product_id, url="https://magaza.com/ucuz",
                  host="magaza.com", durum="OK", son_fiyat=700))
    db.add(Alert(user_id=w.user_id, watch_id=i, tur="HEDEF", baslik="h", mesaj="m"))
    db.commit()

    y = istemci.get("/api/uyarilar", headers=b).json()
    assert y[0]["magaza_url"] == "https://magaza.com/ucuz"


def test_uyarida_okunamayan_kaynak_en_ucuz_sayilmaz(istemci, db):
    """STOKTA_YOK/ENGELLİ bir kaynağın eski fiyatı daha düşük olsa bile
    kullanıcı o mağazadan ŞU AN satın alamaz — `magaza_url` okunabilir
    (durum OK) olan kaynağa gitmeli."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/stokta-var"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    okunabilir = db.query(Source).filter(Source.product_id == w.product_id).one()
    okunabilir.durum = "OK"
    okunabilir.son_fiyat = 1500
    db.add(Source(product_id=w.product_id, url="https://magaza.com/stokta-yok",
                  host="magaza.com", durum="STOKTA_YOK", son_fiyat=500))
    db.add(Alert(user_id=w.user_id, watch_id=i, tur="HEDEF", baslik="h", mesaj="m"))
    db.commit()

    y = istemci.get("/api/uyarilar", headers=b).json()
    assert y[0]["magaza_url"] == "https://magaza.com/stokta-var"


def test_uyarida_izleme_yoksa_magaza_url_bos(istemci, db):
    """İzleme takipten çıkarılınca `Alert.watch_id` `SET NULL` olur (bkz.
    models.py) — geçmiş bildirim kalır ama artık gidilecek bir mağaza yok."""
    from keepmoney.models import User

    b = kayit_ol(istemci)
    k = db.query(User).one()
    db.add(Alert(user_id=k.id, watch_id=None, tur="HEDEF", baslik="h", mesaj="m"))
    db.commit()

    y = istemci.get("/api/uyarilar", headers=b).json()
    assert y[0]["magaza_url"] is None


# ─────────────────── istek kimliği ve hata yakalama ───────────────────

def test_istek_kimligi_yanitta_doner(istemci):
    y = istemci.get("/saglik")
    assert y.headers.get("X-Request-ID")


def test_gelen_istek_kimligi_korunur(istemci):
    """Ters vekil ya da çağıran servis kimlik ürettiyse zincir kopmamalı."""
    y = istemci.get("/saglik", headers={"X-Request-ID": "yukaridan-gelen"})
    assert y.headers["X-Request-ID"] == "yukaridan-gelen"


def test_beklenmeyen_hata_iz_kaydi_sizdirmaz():
    """Veritabanı erişilemezken kullanıcı YIĞIN İZİ değil, istek kimliği görür.

    Gerçek bir üretim arızasını taklit ediyor: bağlantı kurulamıyor. Eskiden
    böyle bir hata Starlette'in varsayılan işleyicisine düşüyor, gövdesi düz
    metin oluyor ve iz kaydı yapılandırılmamış biçimde stderr'e gidiyordu.
    """
    app = uygulama_olustur()

    def patlayan_db():
        raise RuntimeError("gizli iç ayrıntı: parola=hunter2 ile bağlanılamadı")

    app.dependency_overrides[get_db] = patlayan_db
    with TestClient(app, raise_server_exceptions=False) as c:
        y = c.get("/api/izlemeler", headers={"Authorization": "Bearer x"})

    assert y.status_code == 500
    assert "hunter2" not in y.text          # sır sızmıyor
    assert "Traceback" not in y.text        # iz kaydı sızmıyor
    govde = y.json()
    assert govde["istek_kimligi"]
    assert y.headers.get("X-Request-ID") == govde["istek_kimligi"]


def test_spa_yakalayicisi_api_uclarini_golgelemiyor(istemci):
    """SPA geri düşüşü EN SONDA bağlanır; ondan sonra eklenen her rota ölü
    kalır. Bu testin varlığı, sıranın kazara bozulmasını yakalar."""
    b = kayit_ol(istemci)
    assert istemci.get("/api/izlemeler", headers=b).status_code == 200
    assert istemci.get("/api/uyarilar", headers=b).status_code == 200
    y = istemci.get("/api/olmayan-uc")
    assert y.status_code == 404
    assert "application/json" in y.headers.get("content-type", "")


# ── Çoklu kaynak: öneri + kullanıcı onaylı ekleme ────────────────
# Bu blokta test edilen asıl şey, sistemin YAPMADIĞI şey: arama sonucu
# hiçbir bağ kurmaz. Otomatik eşleştirme, benzer adlı iki ürünün fiyatını
# karıştırıp grafiğe işleyen ve geri alınamayan bir hata üretirdi.

def _izleme_kur(istemci, url="https://magaza.com/urun-a") -> tuple[dict, int]:
    basliklar = kayit_ol(istemci)
    y = istemci.post("/api/izlemeler", json={"url": url}, headers=basliklar)
    return basliklar, y.json()["id"]


def _ad_okundu(db) -> None:
    """İlk taramanın ürün adını okumuş olduğunu taklit eder.

    Link eklendiği anda `Product.ad` link kimliğidir ("B0BSLHZKB6") ve
    `ad_gecici` doğrudur. Arama bu adla yapılamaz — testlerde `toplayici.ara`
    taklit edildiği için bu koşul GÖRÜNMÜYORDU: 595 test yeşilken gerçek
    kurulumda arama her zaman boş dönüyordu.
    """
    from keepmoney.models import Product

    db.query(Product).update({Product.ad_gecici: False})
    db.commit()


def test_kaynak_onerileri_hicbir_sey_baglamaz(istemci, db, monkeypatch):
    """Arama SONUCU bir öneridir; veritabanına dokunmaz."""
    from keepmoney import toplayici
    monkeypatch.setattr(
        toplayici, "ara",
        lambda cekici, sorgu, limit=3: [
            toplayici.Oneri(ad="Asus RTX 5070 Ti", url="https://akakce.com/x-fiyati,1.html")])

    basliklar, izleme_id = _izleme_kur(istemci)
    _ad_okundu(db)
    once = db.query(Source).count()

    y = istemci.get(f"/api/izlemeler/{izleme_id}/kaynak-onerileri",
                    headers=basliklar)
    assert y.status_code == 200
    assert y.json() == [{"ad": "Asus RTX 5070 Ti",
                         "url": "https://akakce.com/x-fiyati,1.html"}]
    assert db.query(Source).count() == once      # HİÇBİR ŞEY eklenmedi


def test_kaynak_onerileri_baskasinin_izlemesine_kapali(istemci, monkeypatch):
    from keepmoney import toplayici
    monkeypatch.setattr(toplayici, "ara", lambda *a, **k: [])

    _, izleme_id = _izleme_kur(istemci)
    baskasi = kayit_ol(istemci, "b@ornek.com")
    y = istemci.get(f"/api/izlemeler/{izleme_id}/kaynak-onerileri",
                    headers=baskasi)
    assert y.status_code == 404


def test_kullanici_onayiyla_kaynak_eklenir(istemci, db):
    basliklar, izleme_id = _izleme_kur(istemci)
    y = istemci.post(f"/api/izlemeler/{izleme_id}/kaynaklar",
                     json={"url": "https://www.akakce.com/x-fiyati,1.html"},
                     headers=basliklar)
    assert y.status_code == 201

    detay = istemci.get(f"/api/izlemeler/{izleme_id}", headers=basliklar).json()
    hostlar = {k["host"] for k in detay["urun"]["kaynaklar"]}
    assert hostlar == {"magaza.com", "akakce.com"}


def test_eklenen_toplayici_kaynak_isaretlenir(istemci, db):
    basliklar, izleme_id = _izleme_kur(istemci)
    istemci.post(f"/api/izlemeler/{izleme_id}/kaynaklar",
                 json={"url": "https://www.akakce.com/x-fiyati,1.html"},
                 headers=basliklar)
    kaynak = db.query(Source).filter(Source.host == "akakce.com").one()
    assert bool(kaynak.toplayici) is True


def test_ayni_kaynak_iki_kez_eklenince_cogalmaz(istemci, db):
    basliklar, izleme_id = _izleme_kur(istemci)
    url = "https://www.akakce.com/x-fiyati,1.html"
    for _ in range(2):
        istemci.post(f"/api/izlemeler/{izleme_id}/kaynaklar",
                     json={"url": url}, headers=basliklar)
    assert db.query(Source).filter(Source.host == "akakce.com").count() == 1


def test_baskasinin_izlemesine_kaynak_eklenemez(istemci):
    _, izleme_id = _izleme_kur(istemci)
    baskasi = kayit_ol(istemci, "c@ornek.com")
    y = istemci.post(f"/api/izlemeler/{izleme_id}/kaynaklar",
                     json={"url": "https://www.akakce.com/x-fiyati,1.html"},
                     headers=baskasi)
    assert y.status_code == 400


def test_baskasinin_izledigi_urune_ait_adres_reddedilir(istemci):
    """İki ürünü birleştirmek fiyat geçmişlerini karıştırır ve geri alınamaz.
    Başkasının izlediği bir ürünün adresi sessizce taşınmamalı."""
    basliklar_a = kayit_ol(istemci, "d@ornek.com")
    paylasilan = "https://magaza.com/paylasilan"
    istemci.post("/api/izlemeler", json={"url": paylasilan}, headers=basliklar_a)

    basliklar_b = kayit_ol(istemci, "e@ornek.com")
    y = istemci.post("/api/izlemeler", json={"url": "https://magaza.com/baska"},
                     headers=basliklar_b)
    izleme_b = y.json()["id"]

    y = istemci.post(f"/api/izlemeler/{izleme_b}/kaynaklar",
                     json={"url": paylasilan}, headers=basliklar_b)
    assert y.status_code == 400
    assert "başka bir ürüne bağlı" in y.json()["detail"]


def test_kaynak_ekleme_ssrf_kapisindan_gecer(istemci):
    basliklar, izleme_id = _izleme_kur(istemci)
    y = istemci.post(f"/api/izlemeler/{izleme_id}/kaynaklar",
                     json={"url": "http://169.254.169.254/latest/meta-data/"},
                     headers=basliklar)
    assert y.status_code == 400


def test_arama_mesgulse_503_ve_retry_after(istemci, db, monkeypatch):
    """Geçici doluluk KALICI hata gibi görünmemeli: 503 + Retry-After.

    Kuyruğa almak yerine hızlı reddediyoruz — bekleyen istek FastAPI'nin iş
    parçacığı havuzunu tutar ve yeterince birikirse TÜM API durur.
    """
    from keepmoney import toplayici

    def mesgul(*a, **k):
        raise toplayici.MesgulHata("Şu an çok fazla arama yapılıyor.")

    monkeypatch.setattr(toplayici, "ara", mesgul)

    basliklar, izleme_id = _izleme_kur(istemci)
    _ad_okundu(db)
    y = istemci.get(f"/api/izlemeler/{izleme_id}/kaynak-onerileri",
                    headers=basliklar)
    assert y.status_code == 503
    assert y.headers["Retry-After"] == "5"


def test_ad_okunmadan_arama_sebebiyle_reddedilir(istemci, db, monkeypatch):
    """Boş liste yerine SEBEP.

    Gerçek kurulumda yakalandı: link eklenir eklenmez "başka mağazalarda ara"
    denince akakçe'de "B0BSLHZKB6" aranıyordu — ürün adı henüz okunmamıştı ve
    sonuç HER ZAMAN boştu. Arayüz bunu "eşleşme bulunamadı" diye gösteriyordu,
    yani kullanıcı özelliğin bozuk olduğunu sanıyordu. Testlerde
    `toplayici.ara` taklit edildiği için koşul hiç görünmemişti.
    """
    from keepmoney import toplayici

    def cagrilmamali(*a, **k):
        pytest.fail("ad okunmadan toplayıcıya istek GİTMEMELİ")

    monkeypatch.setattr(toplayici, "ara", cagrilmamali)

    # F1'den sonra: linkte anlamlı ad varsa ondan aranır; burada link
    # yalnızca kimlik, türetilecek bir şey yok.
    basliklar, izleme_id = _izleme_kur(
        istemci, url="https://magaza.com/dp/B0BSLHZKB6")  # ad_gecici = True
    y = istemci.get(f"/api/izlemeler/{izleme_id}/kaynak-onerileri",
                    headers=basliklar)
    assert y.status_code == 409
    assert "henüz okunmadı" in y.json()["detail"]
    assert "ne arayacağını yaz" in y.json()["detail"]


# ─────────────── F1: adı okunamamış üründe arama ───────────────

@pytest.fixture
def ara_kaydi(monkeypatch):
    """`toplayici.ara`yı sahteler ve hangi sorguyla çağrıldığını kaydeder
    (gerçek toplayıcıya istek gitmez)."""
    from keepmoney import toplayici
    cagrilar: list[str] = []

    def sahte(cekici, sorgu, limit=3):
        cagrilar.append(sorgu)
        return [toplayici.Oneri(ad="Aday", url="https://www.akakce.com/a-fiyati,1.html")]

    monkeypatch.setattr(toplayici, "ara", sahte)
    return cagrilar


def _oneriler(istemci, basliklar, izleme_id, **params):
    return istemci.get(f"/api/izlemeler/{izleme_id}/kaynak-onerileri",
                       headers=basliklar, params=params)


def test_ad_geciciyken_elle_sorguyla_aranir(istemci, ara_kaydi):
    basliklar, izleme_id = _izleme_kur(istemci, url="https://magaza.com/dp/B0BSLHZKB6")
    y = _oneriler(istemci, basliklar, izleme_id, q="  Logitech MX Master 3S  ")
    assert y.status_code == 200
    assert ara_kaydi == ["Logitech MX Master 3S"]


def test_ad_geciciyken_linkteki_slugdan_aranir(istemci, ara_kaydi):
    basliklar, izleme_id = _izleme_kur(
        istemci, url="https://magaza.com/urun/logitech-mx_master-3s.html")
    y = _oneriler(istemci, basliklar, izleme_id)
    assert y.status_code == 200
    assert ara_kaydi == ["logitech mx master 3s"]


@pytest.mark.parametrize("url", [
    "https://magaza.com/urun/p-123456",
    "https://magaza.com/urun/p-HBCV00000ABC",
    "https://magaza.com/urun/SKU-12345-TR",
    "https://magaza.com/urun/a1b2c3d4-e5f6-7a8b-9c0d-e1f2a3b4c5d6",
])
def test_ad_geciciyken_link_yalnizca_kimlikse_409_ve_toplayici_cagrilmaz(
        istemci, ara_kaydi, url):
    basliklar, izleme_id = _izleme_kur(istemci, url=url)
    y = _oneriler(istemci, basliklar, izleme_id)
    assert y.status_code == 409
    assert ara_kaydi == []


def test_adi_bilinen_urunde_ad_ile_q_verilince_q_ile_aranir(istemci, db, ara_kaydi):
    basliklar, izleme_id = _izleme_kur(istemci)
    w = db.query(Watch).filter(Watch.id == izleme_id).one()
    w.product.ad = "Asus RTX 5070 Ti Prime"
    w.product.ad_gecici = False
    db.commit()

    assert _oneriler(istemci, basliklar, izleme_id).status_code == 200
    assert _oneriler(istemci, basliklar, izleme_id, q="RTX 5070 Ti OC").status_code == 200
    assert ara_kaydi == ["Asus RTX 5070 Ti Prime", "RTX 5070 Ti OC"]


@pytest.mark.parametrize("q", ["a", "  a  ", "     ", "", "x" * 121])
def test_gecersiz_elle_sorgu_422(istemci, ara_kaydi, q):
    basliklar, izleme_id = _izleme_kur(istemci)
    y = _oneriler(istemci, basliklar, izleme_id, q=q)
    assert y.status_code == 422
    assert ara_kaydi == []


def test_elle_sorgu_sinirda_kabul_edilir(istemci, ara_kaydi):
    basliklar, izleme_id = _izleme_kur(istemci)
    assert _oneriler(istemci, basliklar, izleme_id, q="ab").status_code == 200
    assert _oneriler(istemci, basliklar, izleme_id, q="x" * 120).status_code == 200
    assert ara_kaydi == ["ab", "x" * 120]


@pytest.mark.parametrize("url, beklenen", [
    ("https://m.com/kategori/logitech-mx-master-3s", "logitech mx master 3s"),
    ("https://m.com/logitech_mx_master.html?renk=siyah#yorum", "logitech mx master"),
    ("https://m.com/Urun-Adi.PHP", "Urun Adi"),
    ("https://m.com/logitech-mx-master/", "logitech mx master"),
    ("https://m.com/kablosuz-kulakl%C4%B1k-g%C3%BCr%C3%BClt%C3%BC",
     "kablosuz kulaklık gürültü"),
    ("https://m.com/çay-makinesi-ışıklı", "çay makinesi ışıklı"),
    ("https://m.com/dp/B0BSLHZKB6", None),
    ("https://m.com/urun/p-123456", None),
    ("https://m.com/123-456789.html", None),
    ("https://m.com/", None),
    ("https://m.com", None),
    # Yalnızca son parçaya bakılır: üstteki kategori adıyla aranmaz.
    ("https://m.com/bilgisayar-bilesenleri/HBC00004", None),
    # F1 incelemesi: kimlik gibi parçalar sorguya taşınmaz.
    ("https://m.com/urun/p-HBCV00000ABC", None),
    ("https://m.com/urun/SKU-12345-TR", None),
    ("https://m.com/urun/sku_AB12-CD34", None),
    ("https://m.com/urun/a1b2c3d4-e5f6-7a8b-9c0d-e1f2a3b4c5d6", None),
    ("https://m.com/dp/B0BSLHZKB6/ref=nav_logo_x", None),
    ("https://m.com/product_detail.php", None),
    ("https://m.com/logitech-mx-master-3s-p-123456", "logitech mx master 3s"),
    ("https://m.com/logitech-mx-master-3s-p-HBCV00000ABC", "logitech mx master 3s"),
    ("https://m.com/logitech-mx-master-3s-123456789", "logitech mx master 3s"),
    ("https://m.com/en-ucuz-logitech-mx-master-3s-fiyati,1234567.html",
     "en ucuz logitech mx master 3s fiyati"),
    ("https://m.com/iphone-15-128gb", "iphone 15 128gb"),
    # 4 haneli model numarası kimlik sayılmaz.
    ("https://m.com/asus-rtx-5070-ti-prime-oc", "asus rtx 5070 ti prime oc"),
    # Bitişik model kodu mağaza kimliği sayılmaz; sondan en çok BİR kimlik
    # atılır, bağlaç ancak ardından kimlik gelirse gider.
    ("https://m.com/asus-tuf-gaming-vg27aq1a", "asus tuf gaming vg27aq1a"),
    ("https://m.com/msi-geforce-rtx5070ti", "msi geforce rtx5070ti"),
    ("https://m.com/sony-wh1000xm5", "sony wh1000xm5"),
    ("https://m.com/asus-tuf-gaming-vg27aq1a-p-HBCV00000ABC", "asus tuf gaming vg27aq1a"),
    ("https://m.com/asus-tuf-gaming-vg27aq1a-p-123456", "asus tuf gaming vg27aq1a"),
    ("https://m.com/samsung-odyssey-g5-ls27dg502euxuf-123456789",
     "samsung odyssey g5 ls27dg502euxuf"),
    ("https://m.com/hdmi-kablo-dp", "hdmi kablo dp"),
])
def test_linkten_arama_sorgusu(url, beklenen):
    from keepmoney.servisler.izleme import linkten_arama_sorgusu
    assert linkten_arama_sorgusu(url) == beklenen


def test_linkten_arama_sorgusu_uzun_slug_kelime_sinirinda_kesilir():
    from keepmoney.servisler.izleme import ARAMA_SORGU_EN_COK, linkten_arama_sorgusu
    s = linkten_arama_sorgusu("https://m.com/" + "-".join(["kelime"] * 40))
    assert s is not None and len(s) <= ARAMA_SORGU_EN_COK
    assert s.split() == ["kelime"] * len(s.split())


def test_arama_sorgusu_secim_sirasi():
    from keepmoney.servisler.izleme import GecersizDeger, arama_sorgusu
    slug = "https://m.com/logitech-mx-master"
    kimlik = "https://m.com/dp/B0BSLHZKB6"
    # q her şeyden önce gelir (ad bilinse bile)
    assert arama_sorgusu(" MX 3S ", ad="Ad", ad_gecici=False, kaynak_url=slug) == "MX 3S"
    # q yoksa okunmuş ad; link bakılmaz
    assert arama_sorgusu(None, ad="Ad", ad_gecici=False, kaynak_url=slug) == "Ad"
    # ad geçiciyse linkten
    assert arama_sorgusu(None, ad="x", ad_gecici=True, kaynak_url=slug) == "logitech mx master"
    # türetilemiyorsa / kaynak yoksa None
    assert arama_sorgusu(None, ad="B0BSLHZKB6", ad_gecici=True, kaynak_url=kimlik) is None
    assert arama_sorgusu(None, ad="x", ad_gecici=True, kaynak_url=None) is None
    with pytest.raises(GecersizDeger):
        arama_sorgusu(" a ", ad="Ad", ad_gecici=False, kaynak_url=slug)


def test_elle_sorguyla_baskasinin_izlemesi_404_toplayici_cagrilmaz(istemci, ara_kaydi):
    _, izleme_id = _izleme_kur(istemci)
    baskasi = kayit_ol(istemci, "b@ornek.com")
    y = _oneriler(istemci, baskasi, izleme_id, q="Logitech MX")
    assert y.status_code == 404
    assert ara_kaydi == []


def test_toplayiciya_ulasilamazsa_503_doner(istemci, db, monkeypatch):
    """"Ulaşılamadı" ile "sonuç yok" ayrı cevaplar olmalı.

    Boş liste döndüğünde arayüz "bu ürün için eşleşme bulunamadı" diyordu;
    yani bir ağ hatası, ürünün hiçbir yerde satılmadığı gibi görünüyordu ve
    kullanıcı mağaza linkini elle eklemeyi denemiyordu. Gerçek bir denemede
    çekim katmanı 403 aldı, uç 200 + `[]` döndürdü.
    """
    from keepmoney import toplayici

    def erisilemedi(*a, **k):
        raise toplayici.ErisimHatasi("Toplayıcıya şu an ulaşılamıyor.")

    monkeypatch.setattr(toplayici, "ara", erisilemedi)

    basliklar, izleme_id = _izleme_kur(istemci)
    _ad_okundu(db)
    y = istemci.get(f"/api/izlemeler/{izleme_id}/kaynak-onerileri",
                    headers=basliklar)
    assert y.status_code == 503
    assert y.headers["Retry-After"] == "30"


def test_sonuc_yoksa_200_ve_bos_liste(istemci, db, monkeypatch):
    """Karşı test: gerçekten eşleşme yoksa 200 + [] doğru cevaptır."""
    from keepmoney import toplayici
    monkeypatch.setattr(toplayici, "ara", lambda *a, **k: [])

    basliklar, izleme_id = _izleme_kur(istemci)
    _ad_okundu(db)
    y = istemci.get(f"/api/izlemeler/{izleme_id}/kaynak-onerileri",
                    headers=basliklar)
    assert y.status_code == 200
    assert y.json() == []


# ─────────────── sete toplu ürün ekleme (kısmi başarı) ───────────────


def test_sete_toplu_urun_eklenir(istemci):
    """Setin İÇİNDEN çoklu seçimle ekleme — asıl kullanım biçimi.

    Eskiden ürün eklemek için her ürünün detay sayfasına tek tek gidip
    açılır listeden set seçmek gerekiyordu: 8 parçalık bir PC için 8 ayrı
    sayfa. Kullanıcı seti düşünürken "bu sete hangi ürünler girer" diye
    sorar, "bu ürün hangi sete gider" diye değil.
    """
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    idler = [
        istemci.post("/api/izlemeler", headers=b,
                     json={"url": f"https://magaza.com/u{n}"}).json()["id"]
        for n in range(3)
    ]

    y = istemci.post(f"/api/setler/{s['id']}/uyeler", headers=b,
                     json={"izleme_idler": idler})

    assert y.status_code == 200
    assert sorted(y.json()["eklendi"]) == sorted(idler)
    assert y.json()["atlandi"] == []
    assert istemci.get(f"/api/setler/{s['id']}",
                       headers=b).json()["uye_sayisi"] == 3


def test_toplu_ekleme_kismi_basariya_izin_verir(istemci):
    """YA HEP YA HİÇ DEĞİL: geçerli olanlar eklenir, atlananlar SEBEBİYLE
    bildirilir. Aksi hâlde sekiz seçimden biri bayat diye sekizi birden
    kaybolurdu."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    gecerli = istemci.post("/api/izlemeler", headers=b,
                           json={"url": "https://magaza.com/a"}).json()["id"]

    y = istemci.post(f"/api/setler/{s['id']}/uyeler", headers=b,
                     json={"izleme_idler": [gecerli, 999999]})

    assert y.status_code == 200
    assert y.json()["eklendi"] == [gecerli]
    assert y.json()["atlandi"] == [{"id": 999999, "sebep": "bulunamadi"}]


def test_zaten_uye_olan_hata_degil(istemci):
    """Sonuç aynı olduğu için sessizce atlanır ama SEBEBİ bildirilir."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    istemci.post(f"/api/setler/{s['id']}/uyeler", headers=b,
                 json={"izleme_idler": [i]})

    y = istemci.post(f"/api/setler/{s['id']}/uyeler", headers=b,
                     json={"izleme_idler": [i]})

    assert y.json()["eklendi"] == []
    assert y.json()["atlandi"] == [{"id": i, "sebep": "zaten_uye"}]
    assert istemci.get(f"/api/setler/{s['id']}",
                       headers=b).json()["uye_sayisi"] == 1


def test_baskasinin_izlemesi_sete_eklenemez(istemci):
    """Var olup olmadığını sızdırmamalı: başkasının kaydı da 'bulunamadi'."""
    a = kayit_ol(istemci, "a@ornek.com")
    c = kayit_ol(istemci, "c@ornek.com")
    s = istemci.post("/api/setler", headers=a, json={"ad": "PC"}).json()
    baskasinin = istemci.post("/api/izlemeler", headers=c,
                              json={"url": "https://magaza.com/x"}).json()["id"]

    y = istemci.post(f"/api/setler/{s['id']}/uyeler", headers=a,
                     json={"izleme_idler": [baskasinin]})

    assert y.json()["eklendi"] == []
    assert y.json()["atlandi"] == [{"id": baskasinin, "sebep": "bulunamadi"}]


def test_baskasinin_setine_toplu_ekleme_kapali(istemci):
    a = kayit_ol(istemci, "a@ornek.com")
    c = kayit_ol(istemci, "c@ornek.com")
    s = istemci.post("/api/setler", headers=a, json={"ad": "Gizli"}).json()
    i = istemci.post("/api/izlemeler", headers=c,
                     json={"url": "https://magaza.com/x"}).json()["id"]

    y = istemci.post(f"/api/setler/{s['id']}/uyeler", headers=c,
                     json={"izleme_idler": [i]})
    assert y.status_code == 404


def test_setten_cikarma_izlemeyi_silmez(istemci, db):
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    istemci.post(f"/api/setler/{s['id']}/uyeler", headers=b,
                 json={"izleme_idler": [i]})

    y = istemci.delete(f"/api/setler/{s['id']}/uyeler/{i}", headers=b)

    assert y.status_code == 204
    assert db.query(Watch).count() == 1          # izleme DURUYOR
    assert istemci.get(f"/api/setler/{s['id']}",
                       headers=b).json()["uye_sayisi"] == 0


def test_sette_olmayan_urunu_cikarmak_404(istemci):
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    assert istemci.delete(f"/api/setler/{s['id']}/uyeler/{i}",
                          headers=b).status_code == 404


def test_ayni_urun_iki_sette_olabilir(istemci):
    """Asıl kazanım: tek `set_id` sütunu bunu imkânsız kılıyordu."""
    b = kayit_ol(istemci)
    s1 = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    s2 = istemci.post("/api/setler", headers=b, json={"ad": "Kara Cuma"}).json()
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    istemci.post(f"/api/setler/{s1['id']}/uyeler", headers=b,
                 json={"izleme_idler": [i]})
    istemci.post(f"/api/setler/{s2['id']}/uyeler", headers=b,
                 json={"izleme_idler": [i]})

    detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()
    assert sorted(detay["set_idler"]) == sorted([s1["id"], s2["id"]])


def test_bos_uyelik_listesi_reddedilir(istemci):
    """Anlamsız istek şemada durur — sunucuya iş yaptırmadan."""
    b = kayit_ol(istemci)
    s = istemci.post("/api/setler", headers=b, json={"ad": "PC"}).json()
    y = istemci.post(f"/api/setler/{s['id']}/uyeler", headers=b,
                     json={"izleme_idler": []})
    assert y.status_code == 422


def test_gecersiz_deger_patch_404_degil_400(istemci):
    """Kayıt VAR, değer kurala uymuyor: "bulunamadı" (404) değil hatalı
    istek (400). Eskiden PATCH her `IzlemeHatasi`nı 404'e çeviriyordu;
    arayüz de "böyle bir izleme yok" diyordu."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]

    y = istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"acil_fiyat": 100})
    assert y.status_code == 400
    assert "hedef" in y.json()["detail"].lower()

    # Var olmayan kayıt hâlâ 404.
    y = istemci.patch("/api/izlemeler/999999", headers=b, json={"hedef_fiyat": 100})
    assert y.status_code == 404


def test_kilitli_fiyat_sifir_olabilir(istemci):
    """Şema `ge=0` diyor: bedelsiz edinilmiş parça 0 ile kilitlenebilir."""
    b = kayit_ol(istemci)
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": "https://magaza.com/a"}).json()["id"]
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"kilitli": True, "kilitli_fiyat": 0})
    assert y.status_code == 200
    assert y.json()["kilitli_fiyat"] == 0


# ─────────── para üst sınırı: NUMERIC(12,2)'ye sığmayan değer 422 ───────────
#
# Para sütunları PostgreSQL'de NUMERIC(12,2) (models.Para). Sınırsız
# `hedef_fiyat` orada "numeric field overflow" → 500 veriyordu; SQLite
# dinamik tipli olduğu için testler göremezdi. Sınır şemada (422) ve
# serviste (bot yolu şemadan geçmiyor) aynı.

TASAN = 10_000_000_000


def test_izleme_eklerken_tasan_hedef_422(istemci):
    b = kayit_ol(istemci)
    for alan in ("hedef_fiyat", "acil_fiyat"):
        y = istemci.post("/api/izlemeler", headers=b,
                         json={"url": "https://magaza.com/urun-a", alan: TASAN})
        assert y.status_code == 422, (alan, y.text)


@pytest.mark.parametrize("alan", ["hedef_fiyat", "acil_fiyat", "kilitli_fiyat"])
def test_izleme_guncellerken_tasan_fiyat_422(istemci, alan):
    b, i = _izleme_kur(istemci)
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b, json={alan: TASAN})
    assert y.status_code == 422, y.text


def test_tasan_set_butcesi_422(istemci):
    b = kayit_ol(istemci)
    assert istemci.post("/api/setler", headers=b,
                        json={"ad": "Set", "hedef_butce": TASAN}).status_code == 422
    i = istemci.post("/api/setler", headers=b, json={"ad": "Set"}).json()["id"]
    assert istemci.patch(f"/api/setler/{i}", headers=b,
                         json={"hedef_butce": TASAN}).status_code == 422


def test_ust_sinirdaki_fiyat_kabul_edilir(istemci):
    from keepmoney.models import PARA_UST_SINIR

    b, i = _izleme_kur(istemci)
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"hedef_fiyat": PARA_UST_SINIR})
    assert y.status_code == 200 and y.json()["hedef_fiyat"] == PARA_UST_SINIR


def test_servis_tasan_fiyati_reddeder_bot_yolu(istemci, db):
    """Bot servisi doğrudan çağırıyor, şemadan geçmiyor: sınır serviste de
    olmalı. Yuvarlamada taşan değer (…,996 → 10 milyar) da reddedilir."""
    from keepmoney.models import User
    from keepmoney.servisler import izleme as svc

    _, i = _izleme_kur(istemci)
    k = db.query(User).one()
    for alan in ("hedef_fiyat", "acil_fiyat", "kilitli_fiyat"):
        for deger in (TASAN, 9_999_999_999.996):
            with pytest.raises(svc.GecersizDeger, match="en fazla"):
                svc.guncelle(db, k, i, **{alan: deger})
    with pytest.raises(svc.GecersizDeger, match="en fazla"):
        svc.ekle(db, k, "https://magaza.com/urun-b", hedef_fiyat=TASAN)


# ─────────────────── fiyatın yaşı (B1) ───────────────────

def _fiyat_yasi_kur(istemci, db, b, yol, *, okumalar, son_kontrol,
                    guncel_fiyat=1000.0):
    """İzleme ekler; ürüne `son_kontrol`/`guncel_fiyat` ve
    `[(fiyat | None, ts), ...]` okumalarını elle yazar. İzleme id'si döner."""
    i = istemci.post("/api/izlemeler", headers=b,
                     json={"url": f"https://magaza.com/{yol}"}).json()["id"]
    w = db.query(Watch).filter(Watch.id == i).one()
    kaynak = db.query(Source).filter(Source.product_id == w.product_id).one()
    for fiyat, ts in okumalar:
        db.add(PriceReading(product_id=w.product_id, source_id=kaynak.id,
                            fiyat=fiyat, ts=ts,
                            stokta_var=fiyat is not None))
    w.product.son_kontrol = son_kontrol
    w.product.guncel_fiyat = guncel_fiyat
    db.commit()
    return i


def test_fiyat_bayat_gun_kurali_turkiye_gunune_gore():
    """Saf kural: Türkiye günü belirleyici, UTC günü değil; N bugüne göre."""
    from datetime import date, datetime

    from keepmoney.servisler.urun import fiyat_bayat_gun

    bugun = date(2026, 12, 3)
    # 20:59 UTC = 23:59 TR (1 Aralık); 21:01 UTC = 00:01 TR (2 Aralık).
    # UTC'de aynı gün, Türkiye'de farklı gün → dolu.
    assert fiyat_bayat_gun(datetime(2026, 12, 1, 20, 59),
                           datetime(2026, 12, 1, 21, 1), bugun) == 2
    # UTC'de farklı gün, Türkiye'de aynı gün (2 Aralık) → None.
    assert fiyat_bayat_gun(datetime(2026, 12, 1, 21, 1),
                           datetime(2026, 12, 2, 20, 0), bugun) is None
    # Fiyat dün, kontrol bugün → en az 1.
    assert fiyat_bayat_gun(datetime(2026, 12, 2, 9, 0),
                           datetime(2026, 12, 3, 9, 0), bugun) == 1
    assert fiyat_bayat_gun(None, datetime(2026, 12, 3, 9, 0), bugun) is None
    assert fiyat_bayat_gun(datetime(2026, 12, 2, 9, 0), None, bugun) is None


def test_fiyat_yasi_liste_detay_ve_firsatlarda(istemci, db):
    """Dört durum, üç uçta aynı sonuç:
    • fiyat eski günden, `son_kontrol` yeni (stokta-yok yanıtı) → dolu ve doğru,
    • bugün okunan → None,
    • `fiyat_ts` ile `son_kontrol` aynı (eski) günde → None,
    • hiç fiyatlı okuma yok → ikisi de None."""
    from datetime import timedelta

    from keepmoney.zaman import tr_bugun, tr_gun, utc_simdi

    b = kayit_ol(istemci)
    simdi = utc_simdi()
    eski = simdi - timedelta(days=10)
    bes_gun = simdi - timedelta(days=5)

    bayat = _fiyat_yasi_kur(istemci, db, b, "bayat",
                            okumalar=[(900.0, eski - timedelta(days=1)),
                                      (1000.0, eski), (None, simdi)],
                            son_kontrol=simdi)
    taze = _fiyat_yasi_kur(istemci, db, b, "taze",
                           okumalar=[(1000.0, simdi)], son_kontrol=simdi)
    ayni_gun = _fiyat_yasi_kur(istemci, db, b, "ayni-gun",
                               okumalar=[(1000.0, bes_gun)],
                               son_kontrol=bes_gun)
    fiyatsiz = _fiyat_yasi_kur(istemci, db, b, "fiyatsiz",
                               okumalar=[(None, simdi)], son_kontrol=simdi,
                               guncel_fiyat=None)
    for i in (bayat, taze, ayni_gun, fiyatsiz):
        _urun_kur(db, i, sinyal="dip", yuzdelik=50, gecmis_gun=10)

    beklenen_n = (tr_bugun() - tr_gun(eski)).days
    beklenen = {
        bayat: (eski, beklenen_n),
        taze: (simdi, None),
        ayni_gun: (bes_gun, None),
        fiyatsiz: (None, None),
    }

    def dogrula(urun, izleme_id):
        ts, n = beklenen[izleme_id]
        assert urun["fiyat_bayat_gun"] == n, (izleme_id, urun)
        if ts is None:
            assert urun["fiyat_ts"] is None
        else:
            assert urun["fiyat_ts"] == ts.isoformat()

    liste = istemci.get("/api/izlemeler", headers=b).json()
    assert len(liste) == 4
    for kayit in liste:
        dogrula(kayit["urun"], kayit["id"])
    firsatlar = istemci.get("/api/firsatlar", headers=b).json()
    # F3 — fiyatı 7 günden eski ürün ("bayat", 10 gün) fırsat listesine girmez.
    assert {k["id"] for k in firsatlar} == {taze, ayni_gun, fiyatsiz}
    for kayit in firsatlar:
        dogrula(kayit["urun"], kayit["id"])
    for i in beklenen:
        dogrula(istemci.get(f"/api/izlemeler/{i}", headers=b).json()["urun"], i)
    assert beklenen_n >= 10


def test_fiyat_yasi_patch_yanitinda_da_dolu(istemci, db):
    """PATCH de `IzlemeYaniti` döner: alan orada da tutarlı dolmalı."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    simdi = utc_simdi()
    i = _fiyat_yasi_kur(istemci, db, b, "patch",
                        okumalar=[(1000.0, simdi - timedelta(days=4))],
                        son_kontrol=simdi)
    y = istemci.patch(f"/api/izlemeler/{i}", headers=b,
                      json={"hedef_fiyat": 500}).json()
    assert y["urun"]["fiyat_bayat_gun"] is not None
    assert y["urun"]["fiyat_ts"] is not None


def test_fiyat_sifir_okumasi_liste_ve_detayda_ayni_fiyat_ts(istemci, db):
    """"Fiyatlı okuma"nın tek tanımı `fiyat > 0` (worker'ınki): `fiyat=0`
    satırı liste yolunda (gruplu sorgu, tazelik özeti) da detay yolunda
    (`okumalar()`) da yok sayılır, iki yol aynı `fiyat_ts`'i verir."""
    from datetime import timedelta

    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    simdi = utc_simdi()
    gercek = simdi - timedelta(days=5)
    i = _fiyat_yasi_kur(istemci, db, b, "sifir",
                        okumalar=[(1000.0, gercek),
                                  (0.0, simdi - timedelta(days=1))],
                        son_kontrol=simdi)

    liste = istemci.get("/api/izlemeler", headers=b).json()[0]["urun"]
    detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()["urun"]
    assert liste["fiyat_ts"] == detay["fiyat_ts"] == gercek.isoformat()
    assert liste["fiyat_bayat_gun"] == detay["fiyat_bayat_gun"] is not None

    ozet = istemci.get("/api/sistem/ozet", headers=b).json()
    assert ozet["son_basarili_okuma"] == gercek.isoformat()


def test_fiyat_yasi_liste_sorgu_sayisi_urun_sayisindan_bagimsiz(istemci, db):
    """Fiyat yaşı TEK gruplu sorguyla gelir: ürün sayısı 2'den 8'e çıkınca
    liste ucunun SELECT sayısı değişmez; B1 öncesine göre en çok +1."""
    from datetime import timedelta

    from sqlalchemy import event

    from keepmoney.zaman import utc_simdi

    b = kayit_ol(istemci)
    simdi = utc_simdi()

    def say() -> int:
        sorgular: list[str] = []
        motor = db.get_bind()

        def yakala(conn, cursor, ifade, *a, **kw):
            if ifade.lstrip().upper().startswith("SELECT"):
                sorgular.append(ifade)

        event.listen(motor, "before_cursor_execute", yakala)
        try:
            assert istemci.get("/api/izlemeler", headers=b).status_code == 200
        finally:
            event.remove(motor, "before_cursor_execute", yakala)
        return len(sorgular)

    for n in range(2):
        _fiyat_yasi_kur(istemci, db, b, f"az-{n}",
                        okumalar=[(1000.0, simdi - timedelta(days=3))],
                        son_kontrol=simdi)
    iki = say()
    for n in range(6):
        _fiyat_yasi_kur(istemci, db, b, f"cok-{n}",
                        okumalar=[(1000.0, simdi - timedelta(days=3))],
                        son_kontrol=simdi)
    sekiz = say()
    assert iki == sekiz
    # kullanıcı + izlemeler + ürünler + setler = 4 (B1 öncesi), + fiyat yaşı
    assert sekiz <= 5


def test_sistem_ozeti_tazelik_worker_iki_gundur_kapali(istemci, db):
    """Worker iki gündür kapalı: son başarılı okuma 2 gün önce. Fiyatı 7
    günden eski ürün sayısı YALNIZCA istekte bulunanın izlediği, fiyatı olan
    ürünleri sayar; fiyatsız okuma "başarılı okuma" sayılmaz."""
    from datetime import datetime, timedelta

    from keepmoney.zaman import utc_simdi

    a = kayit_ol(istemci, eposta="a@ornek.com")
    c = kayit_ol(istemci, eposta="c@ornek.com")
    simdi = utc_simdi()
    iki_gun = simdi - timedelta(days=2)

    # A: eski (10 gün) → sayılır; yeni (2 gün) → sayılmaz; guncel_fiyat
    # yok ama 9 günlük okuma → sayılmaz; hiç fiyatlı okuma yok → sayılmaz.
    _fiyat_yasi_kur(istemci, db, a, "a-eski",
                    okumalar=[(1000.0, simdi - timedelta(days=10))],
                    son_kontrol=iki_gun)
    _fiyat_yasi_kur(istemci, db, a, "a-yeni",
                    okumalar=[(1000.0, iki_gun)], son_kontrol=iki_gun)
    _fiyat_yasi_kur(istemci, db, a, "a-fiyatsiz-guncel",
                    okumalar=[(1000.0, simdi - timedelta(days=9))],
                    son_kontrol=iki_gun, guncel_fiyat=None)
    # Fiyatsız okuma (stokta yok) en yeni satır ama "başarılı" değil.
    _fiyat_yasi_kur(istemci, db, a, "a-hic",
                    okumalar=[(None, simdi - timedelta(days=1))],
                    son_kontrol=simdi - timedelta(days=1), guncel_fiyat=None)
    # C: iki eski ürün — A'nın sayımına GİRMEMELİ.
    for n in range(2):
        _fiyat_yasi_kur(istemci, db, c, f"c-eski-{n}",
                        okumalar=[(1000.0, simdi - timedelta(days=30))],
                        son_kontrol=iki_gun)

    y = istemci.get("/api/sistem/ozet", headers=a)
    assert y.status_code == 200
    veri = y.json()
    assert datetime.fromisoformat(veri["son_basarili_okuma"]) == iki_gun
    assert veri["fiyati_eski_urun"] == 1
    # Mevcut alanlar korunuyor.
    assert {"toplam_urun", "bayat_urun"} <= set(veri)

    assert istemci.get("/api/sistem/ozet", headers=c).json()["fiyati_eski_urun"] == 2


def test_sistem_ozeti_hic_okuma_yokken(istemci):
    b = kayit_ol(istemci)
    veri = istemci.get("/api/sistem/ozet", headers=b).json()
    assert veri["son_basarili_okuma"] is None
    assert veri["fiyati_eski_urun"] == 0


def test_sistem_ozeti_kimlik_ister(istemci):
    assert istemci.get("/api/sistem/ozet").status_code == 401
