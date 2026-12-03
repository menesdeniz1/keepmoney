"""Set karşılaştırma tablosu (B2) — servis düzeyi.

Aday setinde (ör. dokuz monitör, biri alınacak) toplam işe yaramaz; karar
için her adayın fiyatı, ikinci satıcısı, hedefe uzaklığı, fiyatın yaşı ve
kaynak durumu yan yana gerekir. `setler.karsilastir` bunu döndürür.
"""
from datetime import timedelta

import pytest
from sqlalchemy import event
from sqlalchemy.orm import sessionmaker

from keepmoney.models import PriceReading, Product, Source, User, Watch, WatchSet
from keepmoney.servisler import setler
from keepmoney.zaman import utc_simdi


@pytest.fixture
def db(motor):
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


_sayac = {"n": 0}


def kullanici(db, eposta="a@ornek.com") -> User:
    u = User(email=eposta, password_hash="x")
    db.add(u)
    db.commit()
    return u


def uye_kur(db, u: User, *, ad=None, fiyat=None, hedef=None, kilitli=False,
            kilitli_fiyat=None, aktif=True, durum="OK", son_kontrol=None,
            satici_sayisi=None, son_fiyat=None, ikinci_fiyat=None,
            kaynaksiz=False) -> Watch:
    _sayac["n"] += 1
    n = _sayac["n"]
    p = Product(ad=ad or f"Monitör {n}", guncel_fiyat=fiyat,
                guncel_satici="Satıcı" if fiyat is not None else None,
                son_kontrol=son_kontrol, kategori="monitör")
    db.add(p)
    db.flush()
    if not kaynaksiz:
        db.add(Source(product_id=p.id, url=f"https://magaza.com/urun-{n}",
                      host="magaza.com", durum=durum, son_kontrol=son_kontrol,
                      son_fiyat=son_fiyat if son_fiyat is not None else fiyat,
                      satici_sayisi=satici_sayisi, ikinci_fiyat=ikinci_fiyat))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef,
              kilitli=kilitli, kilitli_fiyat=kilitli_fiyat, aktif=aktif)
    db.add(w)
    db.flush()
    return w


def set_kur(db, u: User, uyeler: list[Watch], ad="Monitör adayları") -> WatchSet:
    s = WatchSet(user_id=u.id, ad=ad, hedef_butce=15000)
    s.watches.extend(uyeler)
    db.add(s)
    db.commit()
    return s


def tablo(db, u: User, s: WatchSet) -> dict:
    return setler.karsilastir(db, setler.getir(db, u, s.id))


def satir(t: dict, izleme_id: int) -> dict:
    return next(r for r in t["uyeler"] if r["izleme_id"] == izleme_id)


# ─────────────────────────── sıra ───────────────────────────

def test_dokuz_uyeli_set_tek_tabloda_artan_fiyatla(db):
    u = kullanici(db)
    fiyatlar = [9100, 7400, 12500, 8800, 6900, 10400, 7400, 11000, 9900]
    uyeler = [uye_kur(db, u, fiyat=f) for f in fiyatlar]
    s = set_kur(db, u, uyeler)

    t = tablo(db, u, s)

    assert t["id"] == s.id
    assert t["ad"] == "Monitör adayları"
    assert t["hedef_butce"] == 15000
    assert t["uye_sayisi"] == 9
    assert [r["fiyat"] for r in t["uyeler"]] == sorted(fiyatlar)
    # eşit fiyatta izleme kimliği belirler
    esitler = [r["izleme_id"] for r in t["uyeler"] if r["fiyat"] == 7400]
    assert esitler == sorted(esitler)
    assert all(r["toplama_girer"] for r in t["uyeler"])
    assert all(r["kaynak_durumu"] == "OK" for r in t["uyeler"])


def test_bos_set_bos_tablo(db):
    u = kullanici(db)
    s = set_kur(db, u, [])
    t = tablo(db, u, s)
    assert t["uyeler"] == []
    assert t["uye_sayisi"] == 0


def test_fiyati_olmayan_uye_tabloda_sonda_ve_sebebiyle(db):
    u = kullanici(db)
    simdi = utc_simdi()
    yok = uye_kur(db, u, fiyat=None, durum="STOKTA_YOK", son_kontrol=simdi)
    ucuz = uye_kur(db, u, fiyat=5000)
    pahali = uye_kur(db, u, fiyat=9000)
    s = set_kur(db, u, [yok, pahali, ucuz])

    t = tablo(db, u, s)

    assert [r["izleme_id"] for r in t["uyeler"]] == [ucuz.id, pahali.id, yok.id]
    r = satir(t, yok.id)
    assert r["fiyat"] is None
    assert r["fiyat_yok_sebebi"] == "STOKTA_YOK"
    assert r["kaynak_durumu"] == "STOKTA_YOK"
    assert r["toplama_girer"] is False
    assert satir(t, ucuz.id)["fiyat_yok_sebebi"] is None


def test_hic_kontrol_edilmemis_uye_beklemede(db):
    u = kullanici(db)
    w = uye_kur(db, u, fiyat=None, durum="BEKLEMEDE")
    s = set_kur(db, u, [w])
    r = tablo(db, u, s)["uyeler"][0]
    assert r["kaynak_durumu"] == "BEKLEMEDE"
    assert r["fiyat_yok_sebebi"] == "BEKLEMEDE"


def test_kaynak_durumu_ok_yoksa_en_yeni_kontrol_kazanir(db):
    u = kullanici(db)
    simdi = utc_simdi()
    w = uye_kur(db, u, fiyat=None, durum="HATA",
                son_kontrol=simdi - timedelta(days=2))
    db.add(Source(product_id=w.product_id, url="https://diger.com/u",
                  host="diger.com", durum="ENGELLI", son_kontrol=simdi))
    s = set_kur(db, u, [w])
    r = tablo(db, u, s)["uyeler"][0]
    assert r["kaynak_durumu"] == "ENGELLI"
    assert r["fiyat_yok_sebebi"] == "ENGELLI"


def test_uruni_olmayan_uye_patlatmaz_sonda(db):
    u = kullanici(db)
    w = uye_kur(db, u, fiyat=5000)
    s = set_kur(db, u, [w])
    s = setler.getir(db, u, s.id)
    # Ürün ilişkisi boş (şemada NOT NULL; savunma yolu bellek içinde sınanır)
    hayalet = Watch(id=9999, user_id=u.id, kilitli=False, aktif=True)
    hayalet.product = None
    db.expunge_all()
    s.watches.append(hayalet)

    t = setler.karsilastir(db, s)

    assert [r["izleme_id"] for r in t["uyeler"]] == [w.id, 9999]
    r = t["uyeler"][-1]
    assert r["ad"] == "?"
    assert r["fiyat"] is None and r["urun_id"] is None
    assert r["toplama_girer"] is False
    assert r["kaynak_durumu"] is None and r["satici_sayisi"] is None


# ─────────────────────────── pazar derinliği ───────────────────────────

def test_ikinci_satici_farki_yuzde(db):
    u = kullanici(db)
    w = uye_kur(db, u, fiyat=10000, son_fiyat=10000, satici_sayisi=4,
                ikinci_fiyat=11800)
    # Daha az satıcılı ikinci toplayıcı kaynak seçilmemeli
    db.add(Source(product_id=w.product_id, url="https://pazar2.com/u",
                  host="pazar2.com", durum="OK", son_fiyat=10000,
                  satici_sayisi=2, ikinci_fiyat=20000))
    s = set_kur(db, u, [w])

    r = tablo(db, u, s)["uyeler"][0]

    assert r["satici_sayisi"] == 4
    assert r["ikinci_fiyat"] == 11800
    assert r["ikinci_fark_yuzde"] == 18.0


def test_pazar_kaynagi_yoksa_uc_alan_none(db):
    u = kullanici(db)
    w = uye_kur(db, u, fiyat=10000)
    k = uye_kur(db, u, fiyat=8000, kaynaksiz=True)
    s = set_kur(db, u, [w, k])

    for r in tablo(db, u, s)["uyeler"]:
        assert r["satici_sayisi"] is None
        assert r["ikinci_fiyat"] is None
        assert r["ikinci_fark_yuzde"] is None


def test_ikinci_fiyat_yoksa_fark_none(db):
    u = kullanici(db)
    w = uye_kur(db, u, fiyat=10000, satici_sayisi=1)
    s = set_kur(db, u, [w])
    r = tablo(db, u, s)["uyeler"][0]
    assert r["satici_sayisi"] == 1
    assert r["ikinci_fiyat"] is None
    assert r["ikinci_fark_yuzde"] is None


# ─────────────────────────── hedef ───────────────────────────

def test_hedefe_uzaklik_isaretleri(db):
    u = kullanici(db)
    ustte = uye_kur(db, u, fiyat=11000, hedef=10000)
    tam = uye_kur(db, u, fiyat=10000, hedef=10000)
    altta = uye_kur(db, u, fiyat=9000, hedef=10000)
    hedefsiz = uye_kur(db, u, fiyat=9500)
    s = set_kur(db, u, [ustte, tam, altta, hedefsiz])

    t = tablo(db, u, s)

    assert satir(t, ustte.id)["hedefe_uzaklik_tl"] == 1000
    assert satir(t, ustte.id)["hedefe_uzaklik_yuzde"] == 10.0
    assert satir(t, tam.id)["hedefe_uzaklik_tl"] == 0
    assert satir(t, tam.id)["hedefe_uzaklik_yuzde"] == 0.0
    assert satir(t, altta.id)["hedefe_uzaklik_tl"] == -1000
    assert satir(t, altta.id)["hedefe_uzaklik_yuzde"] == -10.0
    assert satir(t, altta.id)["hedef_fiyat"] == 10000
    assert satir(t, hedefsiz.id)["hedefe_uzaklik_tl"] is None
    assert satir(t, hedefsiz.id)["hedefe_uzaklik_yuzde"] is None


# ─────────────────────────── kilit, duraklatma ───────────────────────────

def test_kilitli_uye_kilitli_fiyatla_siralanir(db):
    u = kullanici(db)
    kilitli = uye_kur(db, u, fiyat=12000, kilitli=True, kilitli_fiyat=7000)
    orta = uye_kur(db, u, fiyat=8000)
    ucuz = uye_kur(db, u, fiyat=7500)
    s = set_kur(db, u, [orta, kilitli, ucuz])

    t = tablo(db, u, s)

    assert [r["izleme_id"] for r in t["uyeler"]] == [kilitli.id, ucuz.id, orta.id]
    r = satir(t, kilitli.id)
    assert r["kilitli"] is True
    assert r["fiyat"] == 7000
    assert r["toplama_girer"] is True


def test_duraklatilmis_uye_aktif_false_tabloda(db):
    u = kullanici(db)
    durak = uye_kur(db, u, fiyat=8000, aktif=False)
    canli = uye_kur(db, u, fiyat=9000)
    s = set_kur(db, u, [durak, canli])

    t = tablo(db, u, s)

    assert satir(t, durak.id)["aktif"] is False
    assert satir(t, canli.id)["aktif"] is True
    assert t["uye_sayisi"] == 2


# ─────────────────────────── fiyatın yaşı ───────────────────────────

def test_fiyat_yasi_eski_fiyatta_dolu_bugun_okunanda_none(db):
    u = kullanici(db)
    simdi = utc_simdi()
    eski = uye_kur(db, u, fiyat=8000, son_kontrol=simdi)
    taze = uye_kur(db, u, fiyat=9000, son_kontrol=simdi)
    for w, ts in ((eski, simdi - timedelta(days=5)), (taze, simdi)):
        k = db.query(Source).filter(Source.product_id == w.product_id).one()
        db.add(PriceReading(product_id=w.product_id, source_id=k.id,
                            fiyat=w.product.guncel_fiyat, ts=ts))
    # Eski üründe son kontrol bugün ama fiyat okunamadı (stokta-yok yanıtı)
    k = db.query(Source).filter(Source.product_id == eski.product_id).one()
    db.add(PriceReading(product_id=eski.product_id, source_id=k.id,
                        fiyat=None, ts=simdi, stokta_var=False))
    s = set_kur(db, u, [eski, taze])

    t = tablo(db, u, s)

    r = satir(t, eski.id)
    assert r["fiyat_bayat_gun"] is not None and r["fiyat_bayat_gun"] >= 4
    assert r["fiyat_ts"] is not None
    assert r["son_kontrol"] is not None
    r = satir(t, taze.id)
    assert r["fiyat_bayat_gun"] is None
    assert r["fiyat_ts"] is not None


def test_kilitli_uyede_fiyat_yasi_yok(db):
    """Kilitli üyede gösterilen fiyat sabitlenmiş fiyattır, okuma değil:
    ürünün fiyatı bayat olsa da "N gün önceki fiyat" ona iliştirilmez."""
    u = kullanici(db)
    simdi = utc_simdi()
    kilitli = uye_kur(db, u, fiyat=8000, son_kontrol=simdi, kilitli=True,
                      kilitli_fiyat=7000)
    k = db.query(Source).filter(Source.product_id == kilitli.product_id).one()
    db.add(PriceReading(product_id=kilitli.product_id, source_id=k.id,
                        fiyat=8000, ts=simdi - timedelta(days=5)))
    s = set_kur(db, u, [kilitli])

    r = satir(tablo(db, u, s), kilitli.id)

    assert r["fiyat"] == 7000
    assert r["fiyat_bayat_gun"] is None
    assert r["fiyat_ts"] is not None             # ürünün okuma zamanı durur


# ─────────────────────────── sahiplik ───────────────────────────

def test_baskasinin_seti_karsilastirilamaz(db):
    sahip = kullanici(db)
    baska = kullanici(db, "b@ornek.com")
    s = set_kur(db, sahip, [uye_kur(db, sahip, fiyat=5000)])

    with pytest.raises(setler.SetHatasi):
        setler.getir(db, baska, s.id)


# ─────────────────────────── sorgu sayısı ───────────────────────────

def _karsilastirma_sorgu_sayisi(db, u: User, s: WatchSet) -> tuple[int, dict]:
    yuklu = setler.getir(db, u, s.id)
    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        if ifade.lstrip().upper().startswith("SELECT"):
            sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        t = setler.karsilastir(db, yuklu)
    finally:
        event.remove(motor, "before_cursor_execute", yakala)
    return len(sorgular), t


def test_sorgu_sayisi_uye_sayisindan_bagimsiz(db):
    u = kullanici(db)
    simdi = utc_simdi()

    def kur(n: int, ad: str) -> WatchSet:
        uyeler = []
        for i in range(n):
            w = uye_kur(db, u, fiyat=1000 + i, son_kontrol=simdi,
                        satici_sayisi=3, ikinci_fiyat=1500 + i)
            k = db.query(Source).filter(Source.product_id == w.product_id).one()
            db.add(PriceReading(product_id=w.product_id, source_id=k.id,
                                fiyat=1000 + i, ts=simdi - timedelta(days=2)))
            uyeler.append(w)
        return set_kur(db, u, uyeler, ad=ad)

    uc = kur(3, "üç")
    dokuz = kur(9, "dokuz")

    n3, t3 = _karsilastirma_sorgu_sayisi(db, u, uc)
    n9, t9 = _karsilastirma_sorgu_sayisi(db, u, dokuz)

    assert len(t3["uyeler"]) == 3 and len(t9["uyeler"]) == 9
    assert all(r["fiyat_bayat_gun"] is not None for r in t9["uyeler"])
    assert n3 == n9
    assert n9 <= 1, f"{n9} SELECT"
