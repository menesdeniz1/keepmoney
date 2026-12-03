"""F6 — tek satıcı notu ve eski pazar bilgisinin boşaltılması.

Toplayıcıda en ucuz ile ikinci fiyat arasındaki fark %10'u AŞINCA görünen
fiyat tek bir satıcıya bağlıdır. Kural `karar.py`'de, kaynak seçimi ve cümle
`servisler/urun.py`'de (tek yer); bot kartı, CLI, set karşılaştırması, API ve
worker'ın uyarı gövdesi onu çağırır. Worker, sayfası ayrıştırılıp pazar
tablosu çıkarılamayan kaynağın eski pazar bilgisini boşaltır.
"""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, karar
from keepmoney.api.app import uygulama_olustur
from keepmoney.bot import kartlar
from keepmoney.db import get_db
from keepmoney.models import Alert, PriceReading, Product, Source, User, Watch, WatchSet
from keepmoney.servisler import setler
from keepmoney.servisler import urun as urun_svc
from keepmoney.throttle import HostThrottle
from keepmoney.worker import Tarayici
from keepmoney.zaman import utc_simdi
from tests.test_worker import (  # noqa: F401 — `_gunduz` autouse fikstürü
    STOK_YOK_SAYFASI,
    SahteCekici,
    _gunduz,
    urun_sayfasi,
)

CUMLE_12 = ("Bu fiyat tek satıcıya bağlı: 2. en ucuz satıcı 11.200,00 TL "
            "(%12 daha pahalı).")


@pytest.fixture
def db_uretim(motor):
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


# ─────────────────────────── saf kural ───────────────────────────

@pytest.mark.parametrize(("en_ucuz", "ikinci", "fark", "notlu"), [
    (10000.0, 11000.0, 10.0, False),         # tam %10: not yok
    (10000.0, 11010.0, 10.1, True),          # %10,1: not var
    (10000.0, 10500.0, 5.0, False),
    (10000.0, None, None, False),            # ikinci fiyat yok
    (0.0, 11000.0, None, False),             # en ucuz 0
    (None, 11000.0, None, False),
])
def test_kural_fark_ve_tek_satici_karari(en_ucuz, ikinci, fark, notlu):
    hesap = karar.ikinci_fark_yuzde(en_ucuz, ikinci)
    if fark is None:
        assert hesap is None
    else:
        assert hesap == pytest.approx(fark)
    assert karar.tek_saticiya_bagli(hesap) is notlu


def test_kural_esik_sabiti():
    assert karar.TEK_SATICI_FARK_YUZDE == 10.0


# ─────────────────────────── pazar özeti ───────────────────────────

def _kullanici(db, eposta="a@x.com") -> User:
    u = User(email=eposta, password_hash="x")
    db.add(u)
    db.commit()
    return u


def _urun(db, *, fiyat=10000.0, pazarlar=((5, 11200.0),), ad="Monitör") -> Product:
    """Ürün + her `(satıcı sayısı, 2. fiyat)` için bir toplayıcı kaynağı
    (en ucuzu `fiyat`)."""
    p = Product(ad=ad, guncel_fiyat=fiyat, guncel_satici="Mağaza",
                izleyen_sayisi=1)
    db.add(p)
    db.flush()
    for i, (sayi, ikinci) in enumerate(pazarlar):
        db.add(Source(product_id=p.id, url=f"https://akakce.com/u-{p.id}-{i}",
                      host="akakce.com", durum="OK", son_fiyat=fiyat,
                      satici_sayisi=sayi, ikinci_fiyat=ikinci))
    db.commit()
    return p


def test_ozet_satici_sayisi_buyuk_kaynagi_secer(db_uretim):
    db = db_uretim
    p = _urun(db, pazarlar=((3, 10300.0), (8, 11200.0)))

    o = urun_svc.pazar_ozeti(p)

    assert o == {"satici_sayisi": 8, "ikinci_fiyat": 11200.0,
                 "ikinci_fark_yuzde": 12.0, "tek_satici_notu": True}


def test_ozet_pazar_kaynagi_yoksa_bos():
    p = SimpleNamespace(sources=[SimpleNamespace(satici_sayisi=None)])
    assert urun_svc.pazar_ozeti(p) == {
        "satici_sayisi": None, "ikinci_fiyat": None,
        "ikinci_fark_yuzde": None, "tek_satici_notu": False}
    assert urun_svc.tek_satici_cumlesi(urun_svc.pazar_ozeti(p)) is None


def test_cumle_tek_metin():
    o = {"ikinci_fiyat": 11200.0, "ikinci_fark_yuzde": 12.0, "tek_satici_notu": True}
    assert urun_svc.tek_satici_cumlesi(o) == CUMLE_12
    o = {"ikinci_fiyat": 11010.0, "ikinci_fark_yuzde": 10.1, "tek_satici_notu": True}
    assert "(%10,1 daha pahalı)" in urun_svc.tek_satici_cumlesi(o)


def test_karsilastirma_ve_urun_detayi_ayni_degerleri_doner(db_uretim):
    db = db_uretim
    u = _kullanici(db)
    p = _urun(db, pazarlar=((3, 10300.0), (8, 11200.0)))
    w = Watch(user_id=u.id, product_id=p.id)
    s = WatchSet(user_id=u.id, ad="Aday")
    db.add_all([w, s])
    db.commit()
    s.watches.append(w)
    db.commit()

    ozet = urun_svc.pazar_ozeti(p)
    satir = setler.karsilastir(db, s)["uyeler"][0]
    assert {k: satir[k] for k in ozet} == ozet

    kaynaklar = urun_svc.detay(db, p)["kaynaklar"]
    secilen = next(k for k in kaynaklar if k["satici_sayisi"] == 8)
    assert {k: secilen[k] for k in ozet} == ozet
    obur = next(k for k in kaynaklar if k["satici_sayisi"] == 3)
    assert (obur["ikinci_fark_yuzde"], obur["tek_satici_notu"]) == (3.0, False)


# ─────────────────────────── bot kartı ───────────────────────────

def _kart_urunu(ikinci: float):
    return SimpleNamespace(sources=[SimpleNamespace(
        satici_sayisi=5, ikinci_fiyat=ikinci, son_fiyat=10000.0)])


def test_bot_kart_yuzde_on_iki_yeni_not_guclu_uyari_yok():
    metin = kartlar._pazar_satiri(_kart_urunu(11200.0))
    assert metin == ("🏪 5 satıcı  ·  2.si 11.200,00 TL\nℹ️ " + CUMLE_12)
    assert "belirgin ucuz" not in metin


def test_bot_kart_yuzde_altmis_yalnizca_guclu_uyari():
    metin = kartlar._pazar_satiri(_kart_urunu(16000.0))
    assert "⚠️ Tek satıcı belirgin ucuz — mağazayı teyit et." in metin
    assert "tek satıcıya bağlı" not in metin


def test_bot_kart_yuzde_bes_ikisi_de_yok():
    metin = kartlar._pazar_satiri(_kart_urunu(10500.0))
    assert metin == "🏪 5 satıcı  ·  2.si 10.500,00 TL"


@pytest.mark.parametrize(("son", "ikinci", "guclu"), [
    (1000.0, 1500.40, True),        # %50,04 → yuvarlanınca 50,0; yine güçlü
    (12999.0, 19499.0, True),       # oran 1,50004
    (1000.0, 1500.0, False),        # tam 1,5 kat: güçlü değil, %10 notu
])
def test_bot_kart_guclu_uyari_sinirda_ham_fiyatla(son, ikinci, guclu):
    """İnceleme bulgusu: güçlü uyarı yuvarlanmış yüzdeyle sorulunca 1,5
    katın hemen üstünde kayboluyor, yerine %10 notu çıkıyordu. Kural
    `karar.pazar_aykiri` ile aynı: ham fiyatlarla `ikinci > en_ucuz * 1,5`."""
    urun = SimpleNamespace(sources=[SimpleNamespace(
        satici_sayisi=5, ikinci_fiyat=ikinci, son_fiyat=son)])
    metin = kartlar._pazar_satiri(urun)
    assert ("belirgin ucuz" in metin) is guclu
    assert ("tek satıcıya bağlı" in metin) is (not guclu)


def test_ham_orantisizlik_pazar_aykiri_ile_ayni_kural():
    okuma = karar.KaynakOkumasi(url="u", host="h", fiyat=1000.0,
                                ikinci_fiyat=1500.40)
    assert karar.pazar_aykiri(okuma) is True
    assert karar.ikinci_orantisiz_mi(1000.0, 1500.40) is True
    assert karar.ikinci_orantisiz_mi(1000.0, 1500.0) is False
    assert karar.ikinci_orantisiz_mi(0.0, 1500.0) is False
    assert karar.ikinci_orantisiz_mi(None, 1500.0) is False


# ─────────────────────────── CLI ───────────────────────────

def _cli(motor, capsys, *argv):
    kod = cli.main(list(argv), oturum_fabrikasi=sessionmaker(bind=motor))
    c = capsys.readouterr()
    return kod, c.out


def _cli_kurulum(db):
    u = _kullanici(db)
    p = _urun(db)
    w = Watch(user_id=u.id, product_id=p.id)
    s = WatchSet(user_id=u.id, ad="Aday")
    db.add_all([w, s])
    db.commit()
    s.watches.append(w)
    db.commit()
    return w.id, s.id


def test_cli_detay_metin_ve_json(motor, db_uretim, capsys):
    wid, _ = _cli_kurulum(db_uretim)

    kod, out = _cli(motor, capsys, "detay", str(wid))
    assert kod == 0 and f"Pazar: {CUMLE_12}" in out

    kod, out = _cli(motor, capsys, "detay", str(wid), "--json")
    kaynak = json.loads(out)["urun"]["kaynaklar"][0]
    assert kod == 0
    assert (kaynak["tek_satici_notu"], kaynak["ikinci_fark_yuzde"]) == (True, 12.0)


def test_cli_karsilastir_metin_ve_json(motor, db_uretim, capsys):
    _, sid = _cli_kurulum(db_uretim)

    kod, out = _cli(motor, capsys, "karsilastir", str(sid))
    assert kod == 0 and f"    {CUMLE_12}" in out

    kod, out = _cli(motor, capsys, "karsilastir", str(sid), "--json")
    uye = json.loads(out)["uyeler"][0]
    assert (uye["tek_satici_notu"], uye["ikinci_fark_yuzde"]) == (True, 12.0)


def test_cli_not_gecerli_degilken_metinde_yok(motor, db_uretim, capsys):
    db = db_uretim
    u = _kullanici(db)
    p = _urun(db, pazarlar=((5, 10500.0),))
    w = Watch(user_id=u.id, product_id=p.id)
    db.add(w)
    db.commit()
    kod, out = _cli(motor, capsys, "detay", str(w.id))
    assert kod == 0 and "tek satıcıya bağlı" not in out


# ─────────────────────────── API ───────────────────────────

@pytest.fixture
def istemci(motor):
    fabrika = sessionmaker(bind=motor)
    app = uygulama_olustur()

    def test_db():
        s = fabrika()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as c:
        yield c


def test_api_izleme_detayi_ve_set_karsilastirma_alanlari(istemci, db_uretim):
    db = db_uretim
    eposta, parola = "api@ornek.com", "parola1234"
    istemci.post("/api/auth/kayit", json={"eposta": eposta, "parola": parola})
    tok = istemci.post("/api/auth/giris", json={"eposta": eposta, "parola": parola}
                       ).json()["erisim_tokeni"]
    b = {"Authorization": f"Bearer {tok}"}
    u = db.query(User).filter(User.email == eposta).one()
    p = _urun(db)
    w = Watch(user_id=u.id, product_id=p.id)
    s = WatchSet(user_id=u.id, ad="Aday")
    db.add_all([w, s])
    db.commit()
    s.watches.append(w)
    db.commit()

    y = istemci.get(f"/api/izlemeler/{w.id}", headers=b)
    assert y.status_code == 200
    kaynak = y.json()["urun"]["kaynaklar"][0]
    assert (kaynak["ikinci_fark_yuzde"], kaynak["tek_satici_notu"]) == (12.0, True)

    y = istemci.get(f"/api/setler/{s.id}/karsilastir", headers=b)
    assert y.status_code == 200
    uye = y.json()["uyeler"][0]
    assert (uye["ikinci_fark_yuzde"], uye["tek_satici_notu"]) == (12.0, True)


# ─────────────────────────── uyarı gövdesi ───────────────────────────

def _uyari_kurulumu(db, tur: str, notlu: bool):
    """`tur` uyarısını üretecek kurulum; pazar kaynağının 2. fiyatı en
    ucuzdan %12 (notlu) ya da %5 pahalı. Dönen: (ürün, izleme, tarayıcı)."""
    fiyat = {"HEDEF": 1000.0, "YUZDE": 849.0, "DIP": 900.0,
             "ALIM_SONRASI": 900.0}[tur]
    u = _kullanici(db)
    p = _urun(db, fiyat=fiyat,
              pazarlar=((5, round(fiyat * (1.12 if notlu else 1.05), 2)),))
    w = Watch(user_id=u.id, product_id=p.id)
    if tur == "HEDEF":
        w.hedef_fiyat = 1100.0
    elif tur == "YUZDE":
        w.dusus_yuzdesi = 15
    elif tur == "ALIM_SONRASI":
        w.kilitli, w.kilitli_fiyat = True, 1000.0
        w.kilit_ts = utc_simdi() - timedelta(days=3)
    db.add(w)
    db.commit()
    if tur in ("YUZDE", "DIP"):
        # 6 gün sabit 1.000 + bugünkü okuma: medyan 1.000, dip kırıldı.
        kaynak = p.sources[0]
        simdi = utc_simdi()
        for gun in range(6, 0, -1):
            db.add(PriceReading(source_id=kaynak.id, product_id=p.id,
                                fiyat=1000.0, ts=simdi - timedelta(days=gun)))
        db.add(PriceReading(source_id=kaynak.id, product_id=p.id,
                            fiyat=fiyat, ts=simdi))
        db.commit()
    return p, w, Tarayici(db, SahteCekici({}), HostThrottle(min_gap=0))


@pytest.mark.parametrize("tur", ["HEDEF", "YUZDE", "DIP", "ALIM_SONRASI"])
@pytest.mark.parametrize("notlu", [True, False])
def test_uyari_govdesinde_not_yalnizca_gecerliyken(db_uretim, tur, notlu):
    db = db_uretim
    p, _, t = _uyari_kurulumu(db, tur, notlu)

    uretilen = t.uyari_uret(p, eski_fiyat=None)
    db.commit()

    assert uretilen == 1                       # not uyarı sayısını değiştirmez
    uyari = db.query(Alert).one()
    assert uyari.tur == tur
    satirlar = uyari.mesaj.split("\n")
    if notlu:
        beklenen = urun_svc.tek_satici_cumlesi(urun_svc.pazar_ozeti(p))
        assert beklenen and satirlar[-1] == beklenen     # ayrı, son satır
    else:
        assert "tek satıcıya bağlı" not in uyari.mesaj


def test_set_uyarisi_govdesinde_not_yok(db_uretim):
    db = db_uretim
    p, w, t = _uyari_kurulumu(db, "HEDEF", notlu=True)
    s = WatchSet(user_id=w.user_id, ad="Masa", hedef_butce=2000)
    db.add(s)
    db.commit()
    s.watches.append(w)
    db.commit()

    assert t.uyari_uret(p, eski_fiyat=None) == 2
    db.commit()

    hedef = db.query(Alert).filter(Alert.tur == "HEDEF").one()
    set_uyari = db.query(Alert).filter(Alert.tur == "SET_HEDEF").one()
    assert "tek satıcıya bağlı" in hedef.mesaj
    assert "tek satıcıya bağlı" not in set_uyari.mesaj


def test_sahte_indirim_govdesinde_not_yok(db_uretim):
    db = db_uretim
    u = _kullanici(db)
    p = _urun(db, fiyat=1200.0, pazarlar=((5, 1400.0),))   # %16,7: notlu
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()
    kaynak, simdi = p.sources[0], utc_simdi()
    for gun in range(10, 2, -1):
        db.add(PriceReading(source_id=kaynak.id, product_id=p.id, fiyat=1000.0,
                            ts=simdi - timedelta(days=gun)))
    for gun in (2, 1):
        db.add(PriceReading(source_id=kaynak.id, product_id=p.id, fiyat=1500.0,
                            ts=simdi - timedelta(days=gun)))
    db.commit()
    t = Tarayici(db, SahteCekici({}), HostThrottle(min_gap=0))

    t.uyari_uret(p, eski_fiyat=1500.0)
    db.commit()

    uyari = db.query(Alert).filter(Alert.tur == "SAHTE_INDIRIM").one()
    assert "tek satıcıya bağlı" not in uyari.mesaj


# ─────────────────────────── eski pazar bilgisinin boşaltılması ──────────

URL = "https://akakce.com/monitor"


def _pazarli_kaynak(db, sayfa: str | None):
    """Pazar bilgisi saklı ("5 satıcı · 2.si 11.200") bir kaynak + bu tur
    `sayfa`yı döndüren sahte çekici (None: sayfa yok → HATA)."""
    u = _kullanici(db)
    p = Product(ad="Monitör", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    k = Source(product_id=p.id, url=URL, host="akakce.com", durum="OK",
               son_fiyat=10000.0, satici_sayisi=5, ikinci_fiyat=11200.0)
    db.add_all([k, Watch(user_id=u.id, product_id=p.id)])
    db.commit()
    sayfalar = {URL: sayfa} if sayfa is not None else {}
    return p, k, Tarayici(db, SahteCekici(sayfalar), HostThrottle(min_gap=0))


def test_fiyat_okunup_pazar_cikarilamayinca_bosaltilir(db_uretim):
    db = db_uretim
    p, k, t = _pazarli_kaynak(db, urun_sayfasi("10100"))
    t.urun_tara(p)
    db.refresh(k)
    assert k.son_fiyat == 10100.0                       # fiyat gerçekten okundu
    assert (k.satici_sayisi, k.ikinci_fiyat) == (None, None)


def test_stokta_yok_turunda_bosaltilir(db_uretim):
    db = db_uretim
    p, k, t = _pazarli_kaynak(db, STOK_YOK_SAYFASI)
    t.urun_tara(p)
    db.refresh(k)
    assert k.durum == "STOKTA_YOK"
    assert (k.satici_sayisi, k.ikinci_fiyat) == (None, None)


@pytest.mark.parametrize(("sayfa", "durum"), [
    ("__403__", "ENGELLI"),       # engel
    (None, "HATA"),               # ağ hatası / sayfa yok
    ("__404__", "OLU"),           # ölü sayfa
])
def test_sayfa_alinamayan_turda_eski_pazar_bilgisi_durur(db_uretim, sayfa, durum):
    db = db_uretim
    p, k, t = _pazarli_kaynak(db, sayfa)
    t.urun_tara(p)
    db.refresh(k)
    assert k.durum == durum
    assert (k.satici_sayisi, k.ikinci_fiyat) == (5, 11200.0)


def test_toplayici_olmayan_kaynakta_davranis_ayni(db_uretim):
    db = db_uretim
    u = _kullanici(db)
    p = Product(ad="Kulaklık", izleyen_sayisi=1)
    db.add(p)
    db.commit()
    k = Source(product_id=p.id, url="https://magaza.com/k", host="magaza.com")
    db.add_all([k, Watch(user_id=u.id, product_id=p.id)])
    db.commit()
    t = Tarayici(db, SahteCekici({"https://magaza.com/k": urun_sayfasi("1500")}),
                 HostThrottle(min_gap=0))
    t.urun_tara(p)
    db.refresh(k)
    assert k.son_fiyat == 1500.0
    assert (k.satici_sayisi, k.ikinci_fiyat) == (None, None)
