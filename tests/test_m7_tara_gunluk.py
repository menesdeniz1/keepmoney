"""M7 — `tara --gunluk [--sure DK]`: bugün (Türkiye günü) okunmamış aktif
ürünleri tek komutla okutmak.

Yol haritasının "bitti" maddeleri:
  • bugün okunmuş ürün seçilmez,
  • süre sınırı turu keser,
  • JSON çıktısı ürün listesi verir.
Ek: M4'ün "teyit bekleyen kaynak ≥30 dk arayla" kuralı (sahte saatle), M2'nin
engel beklemesi, `--sure` dolunca kalanların çıktıda söylenmesi.

Ağ yok (sahte çekici), gerçek uyku yok (sahte saat), gerçek Telegram yok.
"""
import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli
from keepmoney.models import Product, Source, TaramaTuru, User, Watch, WatchSet
from keepmoney.servisler import tarama as tarama_svc
from keepmoney.zaman import tr_bugun, tr_gun_baslangici
from tests.test_cli import KapanirSahteCekici, gunduz_gercek_telegram_kapali  # noqa: F401
from tests.test_worker import urun_sayfasi

# Saat gündüze sabit (uyarı gece ertelenmesin), gerçek Telegram kapalı.
pytestmark = pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")

# CLI testlerinin "şimdi"si: bugünün Türkiye saatiyle 12:00'si (naive UTC).
# Gerçek saat TR gece yarısına (21:00 UTC) denk gelirse "bugün okundu" ile
# "dün okundu" test sırasında yer değiştirebilirdi; sabit an gün sınırından
# 12 saat uzak. Hangi gün olduğu önemsiz: bütün karşılaştırmalar bu anla.
SABIT = tr_gun_baslangici(tr_bugun()) + timedelta(hours=12)


@pytest.fixture(autouse=True)
def sabit_saat(monkeypatch):
    """Seçimin (servis) ve taramanın (worker: `son_kontrol`, kira, tur
    kaydı) saati `SABIT`. Servis testleri `simdi`yi zaten açıkça verir."""
    from keepmoney import worker

    monkeypatch.setattr(worker, "utc_simdi", lambda: SABIT)
    monkeypatch.setattr(tarama_svc, "utc_simdi", lambda: SABIT)
    return SABIT


@pytest.fixture
def fabrika(motor):
    # Üretim oturumu gibi `autoflush=False` (db.py).
    return sessionmaker(bind=motor, autoflush=False)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


def kullanici(db, eposta="a@x.com") -> User:
    u = User(email=eposta, password_hash="x")
    db.add(u)
    db.commit()
    return u


def urun(db, u, n: int, *, son_kontrol=None, hedef=None, aktif=True,
         kaynak_durum=None, kaynak_son_kontrol=None, hata_serisi=0,
         sonraki_kontrol=None) -> Product:
    """Her ürün AYRI hostta (throttle aynı hosta beklemesin)."""
    p = Product(ad=f"Ürün {n}", izleyen_sayisi=1, son_kontrol=son_kontrol,
                sonraki_kontrol=sonraki_kontrol)
    db.add(p)
    db.commit()
    # Teyit bekleyen kaynak `karar.dogrula`nın bıraktığı gibi: BEKLEMEDE +
    # bekleyen fiyat. (Hiç okunmamış kaynağın varsayılan durumu da BEKLEMEDE
    # ama bekleyen fiyatı yok — teyit beklemez.)
    db.add(Source(product_id=p.id, url=url(n), host=f"m{n}.com",
                  durum=kaynak_durum, son_kontrol=kaynak_son_kontrol,
                  hata_serisi=hata_serisi,
                  bekleyen_fiyat=900.0 if kaynak_durum == "BEKLEMEDE" else None))
    db.add(Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef, aktif=aktif))
    db.commit()
    return p


def url(n: int) -> str:
    return f"https://m{n}.com/urun"


def sayfalar(*nler: int) -> dict[str, str]:
    return {url(n): urun_sayfasi("1000") for n in nler}


def calistir(fabrika, capsys, *argv, cekici, saat=None):
    kod = cli.main(["tara", *argv], oturum_fabrikasi=fabrika,
                   cekici_fabrikasi=lambda: cekici, saat=saat)
    c = capsys.readouterr()
    return kod, c.out, c.err


def jcalistir(fabrika, capsys, *argv, cekici, saat=None):
    kod, out, _ = calistir(fabrika, capsys, *argv, "--json", cekici=cekici, saat=saat)
    return kod, json.loads(out)


def idler(secim) -> list[int]:
    return [p.id for p in secim.urunler]


# ─────────────────────────── seçim (servis) ───────────────────────────

# 4 Aralık 2026 21:30 UTC = 5 Aralık 00:30 Türkiye saati. UTC günü hâlâ 4
# Aralık; Türkiye günü 5 Aralık — "bugün" Türkiye günüdür.
SIMDI = datetime(2026, 12, 4, 21, 30)
TR_GECE_YARISI = datetime(2026, 12, 4, 21, 0)       # 5 Aralık 00:00 TR, naive UTC


def test_bugun_baslangici_turkiye_gece_yarisi():
    assert tarama_svc.bugun_baslangici(SIMDI) == TR_GECE_YARISI


def test_secim_bugun_okunmus_urunu_secmez_turkiye_gunune_gore(db):
    """BİTTİ 1 — bugün okunmuş ürün seçilmez. Sınır Türkiye gece yarısı:
    UTC'ye göre "bugün" (4 Aralık 20:59) okunmuş ürün TR'de dün okunmuştur."""
    u = kullanici(db)
    dun_tr = urun(db, u, 1, son_kontrol=TR_GECE_YARISI - timedelta(minutes=1))
    bugun_tr = urun(db, u, 2, son_kontrol=TR_GECE_YARISI + timedelta(minutes=10))
    hic = urun(db, u, 3)

    secim = tarama_svc.bugun_okunmamis_urunler(db, simdi=SIMDI)

    assert bugun_tr.id not in idler(secim)
    assert set(idler(secim)) == {dun_tr.id, hic.id}
    assert secim.teyit == []


def test_secim_aktif_izlemesiz_urun_secilmez_sira_tur_ile_ayni(db):
    """Aktif izlemesi olmayan ürün seçilmez (tur süzgeci). Sıra: odak
    (hedefli/sette) önce, sonra hiç okunmamış, sonra en eski okunmuş."""
    u = kullanici(db)
    eski = urun(db, u, 1, son_kontrol=SIMDI - timedelta(days=3))
    hic = urun(db, u, 2)
    hedefli = urun(db, u, 3, son_kontrol=SIMDI - timedelta(days=1), hedef=500.0)
    duraklatilmis = urun(db, u, 4, aktif=False)
    daha_eski = urun(db, u, 5, son_kontrol=SIMDI - timedelta(days=5))
    sette = urun(db, u, 6, son_kontrol=SIMDI - timedelta(days=2))
    s = WatchSet(user_id=u.id, ad="Set")
    s.watches.append(db.query(Watch).filter_by(product_id=sette.id).one())
    db.add(s)
    db.commit()

    secim = tarama_svc.bugun_okunmamis_urunler(db, simdi=SIMDI)

    assert duraklatilmis.id not in idler(secim)
    assert idler(secim) == [sette.id, hedefli.id, hic.id, daha_eski.id, eski.id]
    assert secim.izleme_idleri[hic.id] == [w.id for w in
                                           db.query(Watch).filter_by(product_id=hic.id)]


def test_secim_teyit_bekleyen_kaynak_30_dk_ara_sahte_saatle(db):
    """M4 — teyit bekleyen (`BEKLEMEDE`) kaynağın ürünü, kaynağın son
    denemesinden en az 30 dk sonra yeniden seçilir; bugün okunmuş olsa da.
    30 dk dolmadıysa bugün okunmamış olsa bile SEÇİLMEZ."""
    u = kullanici(db)
    okuma = SIMDI - timedelta(minutes=5)
    # Bugün okunmuş, kaynağı teyit bekliyor.
    p = urun(db, u, 1, son_kontrol=okuma, kaynak_durum="BEKLEMEDE",
             kaynak_son_kontrol=okuma)

    def sec(an):
        return idler(tarama_svc.bugun_okunmamis_urunler(db, simdi=an))

    assert sec(okuma) == [] and sec(okuma + timedelta(minutes=29)) == []
    secim = tarama_svc.bugun_okunmamis_urunler(db, simdi=okuma + timedelta(minutes=30))
    assert idler(secim) == [p.id] and secim.teyit == [p.id]


def test_secim_gece_yarisi_oncesi_teyit_bekleyen_30_dk_dolmadan_secilmez(db):
    """TR 23:50'de teyit beklemesine düşen ürün 00:05'te "bugün okunmamış"
    olduğu hâlde seçilmez (30 dk dolmadı); 00:20'de seçilir."""
    u = kullanici(db)
    okuma = TR_GECE_YARISI - timedelta(minutes=10)
    q = urun(db, u, 1, son_kontrol=okuma, kaynak_durum="BEKLEMEDE",
             kaynak_son_kontrol=okuma)

    def sec(an):
        return tarama_svc.bugun_okunmamis_urunler(db, simdi=an)

    assert idler(sec(TR_GECE_YARISI + timedelta(minutes=5))) == []
    secim = sec(TR_GECE_YARISI + timedelta(minutes=20))
    assert idler(secim) == [q.id] and secim.teyit == []


def test_secim_butun_kaynaklari_engel_beklemesinde_olan_urun_secilmez(db):
    """M2 — engel beklemesindeki kaynağa istek gitmez; bütün kaynakları
    beklemede olan ürün seçilmez, ayrıca bildirilir. Bekleme bitince seçilir."""
    u = kullanici(db)
    engelde = urun(db, u, 1, kaynak_durum="ENGELLI", hata_serisi=3,
                   kaynak_son_kontrol=SIMDI - timedelta(hours=2))   # 1 gün bekleme
    normal = urun(db, u, 2)

    secim = tarama_svc.bugun_okunmamis_urunler(db, simdi=SIMDI)
    assert idler(secim) == [normal.id]
    assert secim.engel_beklemesinde == [engelde.id]

    sonra = tarama_svc.bugun_okunmamis_urunler(db, simdi=SIMDI + timedelta(days=1))
    assert engelde.id in idler(sonra)


# ─────────────────────────── CLI ───────────────────────────

def test_gunluk_json_urun_listesi_ve_bugun_okunmus_okunmaz(
        fabrika, db, capsys):
    """BİTTİ 1 + 3 — bugün okunmuş ürüne istek gitmez; JSON `gunluk`
    alanında taranan ürünlerin listesi var; mevcut alanlar yerinde."""
    u = kullanici(db)
    a = urun(db, u, 1)
    okunmus = urun(db, u, 2, son_kontrol=SABIT)
    b = urun(db, u, 3, son_kontrol=tarama_svc.bugun_baslangici(SABIT) - timedelta(hours=1))
    cekici = KapanirSahteCekici(sayfalar(1, 2, 3))

    kod, veri = jcalistir(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0
    assert url(2) not in cekici.cagrilar
    assert sorted(cekici.cagrilar) == [url(1), url(3)]
    assert cekici.kapandi
    g = veri["gunluk"]
    assert [x["urun_id"] for x in g["taranan"]] == [a.id, b.id]
    assert g["taranan"][0] == {"urun_id": a.id, "ad": "Ürün 1",
                               "izleme_idler": [db.query(Watch).filter_by(
                                   product_id=a.id).one().id]}
    assert g["secilen"] == 2 and g["kalan"] == [] and g["durma_sebebi"] is None
    assert okunmus.id not in [x["urun_id"] for x in g["taranan"]]
    # Mevcut `tara --json` alanları değişmedi.
    assert veri["taranan_urun"] == 2 and veri["okunan_kaynak"] == 2
    assert veri["kirada"] == [] and veri["silinen"] == []
    assert veri["telegram"]["durum"] == "yapilandirilmamis"


def test_gunluk_ikinci_calistirmada_ayni_gun_okunan_yeniden_okunmaz(
        fabrika, db, capsys):
    u = kullanici(db)
    urun(db, u, 1)
    ilk = KapanirSahteCekici(sayfalar(1))
    assert jcalistir(fabrika, capsys, "--gunluk", cekici=ilk)[0] == 0
    assert ilk.cagrilar == [url(1)]

    ikinci = KapanirSahteCekici(sayfalar(1))
    kod, out, _ = calistir(fabrika, capsys, "--gunluk", cekici=ikinci)
    assert kod == 0 and ikinci.cagrilar == []
    assert "Bugün okunmamış ürün yok." in out


def test_gunluk_okunamayan_urun_bugun_okunmus_sayilmaz(
        fabrika, db, capsys):
    """Site yanıt vermediyse (`son_kontrol` yazılmaz) ürün okunmuş değildir;
    sonraki `--gunluk` yeniden dener."""
    u = kullanici(db)
    urun(db, u, 1)
    jcalistir(fabrika, capsys, "--gunluk", cekici=KapanirSahteCekici({}))
    cekici = KapanirSahteCekici(sayfalar(1))
    jcalistir(fabrika, capsys, "--gunluk", cekici=cekici)
    assert cekici.cagrilar == [url(1)]


class SaatIlerletenCekici(KapanirSahteCekici):
    """Her çekim sahte saati `adim_sn` ilerletir (gerçek uyku yok)."""

    def __init__(self, sayfalar, saat: list[float], adim_sn: float):
        super().__init__(sayfalar)
        self.saat, self.adim_sn = saat, adim_sn

    def cek(self, url, kural=None):
        self.saat[0] += self.adim_sn
        return super().cek(url, kural)


def test_gunluk_sure_dolunca_yeni_urune_baslanmaz_kalanlar_json(
        fabrika, db, capsys):
    """BİTTİ 2 — süre sınırı turu keser: her ürün 10 dk sürüyor, --sure 15:
    iki ürün taranır (ikincisine 10. dakikada başlandı), üçüncüsüne 20.
    dakikada başlanmaz. Kalanlar JSON'da, istek gitmez."""
    u = kullanici(db)
    p = [urun(db, u, n) for n in (1, 2, 3, 4)]
    saat = [1000.0]
    cekici = SaatIlerletenCekici(sayfalar(1, 2, 3, 4), saat, adim_sn=600)

    kod, veri = jcalistir(fabrika, capsys, "--gunluk", "--sure", "15",
                          cekici=cekici, saat=lambda: saat[0])

    assert kod == 0
    assert cekici.cagrilar == [url(1), url(2)]
    g = veri["gunluk"]
    assert g["durma_sebebi"] == "sure" and g["sure_dk"] == 15
    assert [x["urun_id"] for x in g["taranan"]] == [p[0].id, p[1].id]
    assert [x["urun_id"] for x in g["kalan"]] == [p[2].id, p[3].id]
    assert veri["taranan_urun"] == 2


def test_gunluk_sure_dolunca_duz_metin_kalanlari_soyler(
        fabrika, db, capsys):
    u = kullanici(db)
    for n in (1, 2):
        urun(db, u, n)
    saat = [0.0]
    cekici = SaatIlerletenCekici(sayfalar(1, 2), saat, adim_sn=120)

    kod, out, _ = calistir(fabrika, capsys, "--gunluk", "--sure", "1",
                           cekici=cekici, saat=lambda: saat[0])

    assert kod == 0 and cekici.cagrilar == [url(1)]
    assert "Süre doldu (1 dk); 1 ürün kaldı" in out
    assert "Ürün 2 (ürün 2)" in out
    # Kalan ürün okunmadı: bir sonraki `--gunluk` onu seçer.
    db.expire_all()
    assert [x.id for x in tarama_svc.bugun_okunmamis_urunler(db, simdi=SABIT).urunler] == [2]


def test_gunluk_sure_dolmadan_hepsi_taranir(fabrika, db, capsys):
    u = kullanici(db)
    for n in (1, 2, 3):
        urun(db, u, n)
    saat = [0.0]
    cekici = SaatIlerletenCekici(sayfalar(1, 2, 3), saat, adim_sn=60)
    kod, veri = jcalistir(fabrika, capsys, "--gunluk", "--sure", "10",
                          cekici=cekici, saat=lambda: saat[0])
    assert kod == 0 and len(cekici.cagrilar) == 3
    assert veri["gunluk"]["kalan"] == [] and veri["gunluk"]["durma_sebebi"] is None


def test_gunluk_limit_dolunca_kalanlar_listelenir(fabrika, db, capsys):
    u = kullanici(db)
    p = [urun(db, u, n) for n in (1, 2, 3)]
    cekici = KapanirSahteCekici(sayfalar(1, 2, 3))
    kod, veri = jcalistir(fabrika, capsys, "--gunluk", "--limit", "1", cekici=cekici)
    assert kod == 0 and cekici.cagrilar == [url(1)]
    assert veri["gunluk"]["durma_sebebi"] == "limit"
    assert [x["urun_id"] for x in veri["gunluk"]["kalan"]] == [p[1].id, p[2].id]


def test_gunluk_teyit_bekleyen_kaynak_30_dk_dolmadan_okunmaz(
        fabrika, db, capsys):
    """M4 CLI üzerinden: 10 dk önce teyit beklemesine düşen kaynağa istek
    gitmez; 40 dk önce düşene gider (teyit okuması)."""
    u = kullanici(db)
    simdi = SABIT
    yeni = urun(db, u, 1, son_kontrol=simdi - timedelta(minutes=10),
                kaynak_durum="BEKLEMEDE", kaynak_son_kontrol=simdi - timedelta(minutes=10))
    eski = urun(db, u, 2, son_kontrol=simdi - timedelta(minutes=40),
                kaynak_durum="BEKLEMEDE", kaynak_son_kontrol=simdi - timedelta(minutes=40))
    cekici = KapanirSahteCekici(sayfalar(1, 2))

    kod, veri = jcalistir(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0 and cekici.cagrilar == [url(2)]
    assert yeni.id not in [x["urun_id"] for x in veri["gunluk"]["taranan"]]
    # SABIT TR öğlen: 40 dk önceki okuma bugünün okuması, yani teyit okuması.
    assert veri["gunluk"]["teyit"] == [eski.id]


def test_gunluk_sure_teyit_urununu_kesince_ozet_teyit_okumasi_saymaz(
        fabrika, db, capsys):
    """Teyit ürünleri sırada en sonda: süre ilk üründe dolarsa teyit ürünü
    kalanlara düşer. Özet onu "teyit okuması" diye saymaz, "bugün okunmamış"
    sayısına da katmaz. JSON `teyit` = SEÇİLEN teyit ürünleri (anlamı aynı)."""
    u = kullanici(db)
    okunmamis = urun(db, u, 1)
    teyit = urun(db, u, 2, son_kontrol=SABIT - timedelta(minutes=40),
                 kaynak_durum="BEKLEMEDE", kaynak_son_kontrol=SABIT - timedelta(minutes=40))
    saat = [0.0]
    cekici = SaatIlerletenCekici(sayfalar(1, 2), saat, adim_sn=600)

    kod, out, _ = calistir(fabrika, capsys, "--gunluk", "--sure", "5",
                           cekici=cekici, saat=lambda: saat[0])

    assert kod == 0 and cekici.cagrilar == [url(1)]
    assert "teyit okuması" not in out
    assert "bugün okunmamış 2" not in out
    assert "2 ürün seçildi (bugün okunmamış 1, teyit bekleyen 1), 1 tarandı" in out
    assert f"Ürün 2 (ürün {teyit.id})" in out

    saat[0] = 0.0
    kod, veri = jcalistir(fabrika, capsys, "--gunluk", "--sure", "5",
                          cekici=SaatIlerletenCekici(sayfalar(2), saat, adim_sn=600),
                          saat=lambda: saat[0])
    # İkinci koşu: okunmamış ürün okundu; yalnızca teyit ürünü seçilir ve taranır.
    assert veri["gunluk"]["teyit"] == [teyit.id]
    assert [x["urun_id"] for x in veri["gunluk"]["taranan"]] == [teyit.id]
    assert okunmamis.id not in [x["urun_id"] for x in veri["gunluk"]["taranan"]]


def test_gunluk_teyit_okumasi_ozette_sayilir(fabrika, db, capsys):
    u = kullanici(db)
    urun(db, u, 1, son_kontrol=SABIT - timedelta(minutes=40),
         kaynak_durum="BEKLEMEDE", kaynak_son_kontrol=SABIT - timedelta(minutes=40))
    kod, out, _ = calistir(fabrika, capsys, "--gunluk",
                           cekici=KapanirSahteCekici(sayfalar(1)))
    assert kod == 0
    assert ("1 ürün seçildi (bugün okunmamış 0, teyit bekleyen 1), 1 tarandı "
            "(1 teyit okuması)") in out


def test_gunluk_engel_beklemesine_uyar_s5_istisnasi_yok(
        fabrika, db, capsys):
    """M2/S5 — `--gunluk` engel beklemesini aşmaz: bekleyen engelli kaynağa
    istek gitmez; ürünün diğer kaynağı okunur. Tek kaynağı bekleyen ürün hiç
    seçilmez ve çıktıda söylenir."""
    u = kullanici(db)
    simdi = SABIT
    karisik = urun(db, u, 1)
    db.add(Source(product_id=karisik.id, url="https://engel.com/x", host="engel.com",
                  durum="ENGELLI", hata_serisi=4, son_kontrol=simdi))
    db.commit()
    tek_engelli = urun(db, u, 2, kaynak_durum="ENGELLI", hata_serisi=3,
                       kaynak_son_kontrol=simdi)
    cekici = KapanirSahteCekici(sayfalar(1, 2) | {"https://engel.com/x": urun_sayfasi("5")})

    kod, out, _ = calistir(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0 and cekici.cagrilar == [url(1)]
    assert "engel beklemesinde, seçilmedi: 1 ürün" in out
    kod, veri = jcalistir(fabrika, capsys, "--gunluk", cekici=KapanirSahteCekici({}))
    assert veri["gunluk"]["engel_beklemesinde"] == [tek_engelli.id]


def test_gunluk_sirasi_gelmemis_urunu_de_okur_tur_kaydi_gunluk(
        fabrika, db, capsys):
    """Olağan aralığı (24 saat) dolmamış ama bugün okunmamış ürün de okunur;
    tur `tarama_turlari`na "gunluk" tetiğiyle yazılır; kira bırakılır."""
    u = kullanici(db)
    p = urun(db, u, 1, son_kontrol=tarama_svc.bugun_baslangici(SABIT) - timedelta(hours=2),
             sonraki_kontrol=SABIT + timedelta(hours=20))
    cekici = KapanirSahteCekici(sayfalar(1))

    kod, _ = jcalistir(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0 and cekici.cagrilar == [url(1)]
    db.expire_all()
    assert [t.tetik for t in db.query(TaramaTuru)] == ["gunluk"]
    assert db.get(Product, p.id).kira_bitis is None


def test_gunluk_kirali_urun_atlanir_kirada_alaninda(
        fabrika, db, capsys):
    u = kullanici(db)
    p = urun(db, u, 1)
    serbest = urun(db, u, 2)
    db.query(Product).filter(Product.id == p.id).update(
        {Product.kira_bitis: SABIT + timedelta(minutes=5)})
    db.commit()
    cekici = KapanirSahteCekici(sayfalar(1, 2))

    kod, veri = jcalistir(fabrika, capsys, "--gunluk", cekici=cekici)

    # Kirası süren ürün seçimde de süzülür (tur gibi); istek gitmez.
    assert kod == 0 and cekici.cagrilar == [url(2)]
    assert [x["urun_id"] for x in veri["gunluk"]["taranan"]] == [serbest.id]


@pytest.mark.parametrize("argv", [
    ("--gunluk", "--izleme", "1"),
    ("--gunluk", "--set", "1"),
    ("--sure", "10"),
    ("--gunluk", "--sure", "0"),
])
def test_gunluk_kullanim_hatalari_cikis_2(fabrika, db, capsys, argv):
    kullanici(db)
    cekici = KapanirSahteCekici({})
    kod, _, _ = calistir(fabrika, capsys, *argv, cekici=cekici)
    assert kod == 2 and cekici.cagrilar == []
