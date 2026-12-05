"""O1 + O2 (Yol Haritası Aşama 6) — tarama turunun uykusu.

O1: cezalı host beklenmez, ertelenir. Ceza sürerken (kalan süre ne olursa
olsun) host aynı turda hiç denenmez; ceza bitince olağan aralık eskisi gibi
uyunarak beklenir.

O2: öncelik sırasıyla "hostu hazır olanı seç". Saf karar
`karar.siradaki_urun`, tek çağrı noktası `Tarayici.hazir_olan_sirayla`;
`tur_calistir`, CLI `--gunluk` ve CLI `--set/--izleme` ona geçer.

Saat sahtedir: `keepmoney.throttle.time` yerine `monotonic`'i elle ilerleyen,
`sleep`'i saati ilerletip kaydeden bir nesne konur (gerçek uyku yok).
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli, karar
from keepmoney import throttle as throttle_mod
from keepmoney.models import Product, Source, User, Watch, WatchSet
from keepmoney.throttle import CEZA_TABAN, HostThrottle
from keepmoney.worker import Tarayici
from tests.test_cli import KapanirSahteCekici, gunduz_gercek_telegram_kapali  # noqa: F401
from tests.test_worker import SahteCekici, urun_sayfasi


class SahteSaat:
    """`time` modülünün throttle'ın kullandığı iki işlevi: `monotonic`
    elle ilerler, `sleep` uyumaz — saati ilerletir ve süreyi kaydeder."""

    def __init__(self, an: float = 1000.0):
        self.an = an
        self.uykular: list[float] = []

    def monotonic(self) -> float:
        return self.an

    def sleep(self, sure: float) -> None:
        self.uykular.append(sure)
        self.an += sure

    def ilerlet(self, sn: float) -> None:
        self.an += sn


@pytest.fixture
def saat(monkeypatch) -> SahteSaat:
    s = SahteSaat()
    monkeypatch.setattr(throttle_mod, "time",
                        SimpleNamespace(monotonic=s.monotonic, sleep=s.sleep))
    return s


@pytest.fixture
def db_uretim(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


def _kullanici(db) -> User:
    u = db.query(User).one_or_none()
    if u is None:
        u = User(email="a@x.com", password_hash="x")
        db.add(u)
        db.commit()
    return u


def _urun(db, ad: str, *hostlar: str) -> Product:
    """Ürün + her host için bir kaynak + aktif izleme."""
    u = _kullanici(db)
    p = Product(ad=ad, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    for host in hostlar:
        db.add(Source(product_id=p.id, url=_url(host, ad), host=host))
    db.add(Watch(user_id=u.id, product_id=p.id))
    db.commit()
    return p


def _url(host: str, ad: str) -> str:
    return f"https://{host}/{ad.replace(' ', '-')}"


# ─────────────────────────── O1: throttle ───────────────────────────

@pytest.mark.parametrize("gecen", [0, 130, 290, CEZA_TABAN - 1])
def test_o1_ceza_surerken_host_ertelenir_esik_yok(saat, gecen):
    """Kalan ceza 180 sn'nin (MAX_KUYRUK_BEKLEME) altına inse de ceza
    sürdükçe host ertelenir: eskiden 130. sn'den sonra uyunarak bekleniyordu."""
    t = HostThrottle(min_gap=25)
    t.cezalandir("m.com")
    saat.ilerlet(gecen)
    assert t.ertelenmeli_mi("m.com") is True


def test_o1_ceza_bitince_ertelenmez_olagan_aralik_uyunarak_beklenir(saat):
    t = HostThrottle(min_gap=25)
    t.cezalandir("m.com")
    saat.ilerlet(301)
    assert t.ertelenmeli_mi("m.com") is False
    assert t.bekle("m.com") == 0.0               # ilk istek beklemez
    # Ceza bitti: ikinci istek olağan aralığı (25 × 0,8–1,6) bekler,
    # ertelenmez.
    assert t.ertelenmeli_mi("m.com") is False
    assert 20 <= t.bekle("m.com") <= 40
    assert len(saat.uykular) == 1


def test_o1_ceza_yalnizca_kendi_hostunu_erteler(saat):
    t = HostThrottle(min_gap=25)
    t.cezalandir("a.com")
    saat.ilerlet(130)
    assert t.ertelenmeli_mi("b.com") is False


def test_o1_ikinci_ceza_bitisi_uzatir(saat):
    """Ceza bitip yeniden engel gelince ceza katlanır (600 sn) ve bitiş
    yeni cezadan hesaplanır."""
    t = HostThrottle(min_gap=25)
    t.cezalandir("m.com")
    saat.ilerlet(301)
    assert t.cezalandir("m.com") == CEZA_TABAN * 2
    saat.ilerlet(590)
    assert t.ertelenmeli_mi("m.com") is True
    saat.ilerlet(11)
    assert t.ertelenmeli_mi("m.com") is False


def test_o1_odul_ceza_bitisine_dokunmaz(saat):
    """Ceza sürerken gelen başarı (cezadan önce başlamış istek) cezayı
    kaldırmaz; geri çekilme düzeyi yine sıfırlanır."""
    t = HostThrottle(min_gap=25)
    t.cezalandir("m.com")
    saat.ilerlet(130)
    t.odullendir("m.com")
    assert t.ceza_durumu("m.com") == 0.0
    assert t.ertelenmeli_mi("m.com") is True


def test_o1_cezasiz_uzun_kuyruk_yine_ertelenir(saat):
    """Eski kural yerinde: ceza yokken de bekleme tavanı aşarsa ertelenir."""
    t = HostThrottle(min_gap=100)
    for _ in range(3):
        t.sirala("m.com")                         # ≥ 3 × 80 sn kuyruk
    assert t.ertelenmeli_mi("m.com") is True


# ─────────────────────────── O1: worker ───────────────────────────

@pytest.mark.parametrize("gecen", [130, 290])
def test_o1_worker_cezali_hostu_uyumadan_erteler(db_uretim, saat, gecen):
    db = db_uretim
    p = _urun(db, "SSD", "m.com")
    cekici = SahteCekici({_url("m.com", "SSD"): urun_sayfasi("1000")})
    t = Tarayici(db, cekici, HostThrottle(min_gap=25))
    t.throttle.cezalandir("m.com")
    saat.ilerlet(gecen)
    beklenenler: list[str] = []
    gercek_bekle = t.throttle.bekle
    t.throttle.bekle = lambda h: (beklenenler.append(h), gercek_bekle(h))[1]

    kaynak = db.query(Source).one()
    assert t.kaynak_oku(kaynak) is None
    assert t._son_atlama == ("geri-cekilme", None)
    t.urun_tara(p)

    assert beklenenler == [] and saat.uykular == []
    assert cekici.cagrilar == []


def test_o1_worker_ceza_bitince_kaynak_okunur_uyumadan(db_uretim, saat):
    db = db_uretim
    p = _urun(db, "SSD", "m.com")
    cekici = SahteCekici({_url("m.com", "SSD"): urun_sayfasi("1000")})
    t = Tarayici(db, cekici, HostThrottle(min_gap=25))
    t.throttle.cezalandir("m.com")
    saat.ilerlet(301)

    t.urun_tara(p)

    assert cekici.cagrilar == [_url("m.com", "SSD")]
    assert saat.uykular == []


# ─────────────────────────── O2: saf karar ───────────────────────────

def test_o2_bos_liste_none():
    assert karar.siradaki_urun([]) is None


def test_o2_hazir_varken_bekleyen_secilmez():
    assert karar.siradaki_urun([[30.0], [12.0], [0.0], [5.0]]) == 2


def test_o2_birden_cok_hazirda_oncelikteki_ilk():
    assert karar.siradaki_urun([[0.0], [0.0], [0.0]]) == 0
    assert karar.siradaki_urun([[7.0], [0.0], [0.0]]) == 1


def test_o2_hicbiri_hazir_degilse_en_kisa_bekleyen_esitlikte_oncelik():
    assert karar.siradaki_urun([[30.0], [12.0], [20.0]]) == 1
    assert karar.siradaki_urun([[30.0], [12.0], [12.0]]) == 1


def test_o2_cok_kaynakli_urunun_beklemesi_en_buyugu():
    """Bir kaynağı hazır, diğeri 30 sn bekleyen ürün hazır sayılmaz; hazır
    olan sonraki ürün öne geçer. Hiçbiri hazır değilse en büyükler kıyaslanır."""
    assert karar.siradaki_urun([[0.0, 30.0], [0.0]]) == 1
    assert karar.siradaki_urun([[5.0, 30.0], [20.0]]) == 1
    assert karar.siradaki_urun([[5.0, 10.0], [20.0]]) == 0


def test_o2_kaynaksiz_urun_hazir_sayilir():
    assert karar.siradaki_urun([[25.0], []]) == 1


# ─────────────────────────── O2: üreteç ───────────────────────────

def _tarayici(db, *urunler: Product, min_gap: float = 25) -> Tarayici:
    sayfalar = {s.url: urun_sayfasi("1000")
                for s in db.query(Source).filter(
                    Source.product_id.in_([p.id for p in urunler]))}
    return Tarayici(db, SahteCekici(sayfalar), HostThrottle(min_gap=min_gap))


def test_o2_uretec_her_urun_bir_kez_girdi_kumesi_cikti_kumesi(db_uretim, saat):
    db = db_uretim
    urunler = [_urun(db, f"U{n}", host) for n, host in
               enumerate(["a.com", "a.com", "b.com", "a.com", "c.com", "b.com"])]
    t = _tarayici(db, *urunler)
    cikan = []
    for p in t.hazir_olan_sirayla(urunler):
        cikan.append(p.id)
        # Taranmış gibi: hostunda bir sonraki slot rezerve edilir.
        t.throttle.sirala(db.query(Source).filter_by(product_id=p.id).one().host)
    assert sorted(cikan) == sorted(p.id for p in urunler)
    assert len(cikan) == len(set(cikan))
    assert saat.uykular == []                    # üreteç uyumaz


def test_o2_tur_ayni_host_araligini_baska_hostla_doldurur(db_uretim, saat):
    """Öncelik: A1 (a), A2 (a), B1 (b). A1'den sonra a.com 20–40 sn dolu:
    B1 araya girer, A2 en son; uyku yalnızca A2'nin kalan aralığı kadar."""
    db = db_uretim
    a1, a2, b1 = (_urun(db, "A1", "a.com"), _urun(db, "A2", "a.com"),
                  _urun(db, "B1", "b.com"))
    t = _tarayici(db, a1, a2, b1)

    sonuc = t.tur_calistir()

    assert t.cekici.cagrilar == [_url("a.com", "A1"), _url("b.com", "B1"),
                                 _url("a.com", "A2")]
    assert sonuc.taranan_urun == 3
    assert len(saat.uykular) == 1 and 0 < saat.uykular[0] <= 40


def test_o2_hepsi_hazirken_oncelik_sirasi_korunur(db_uretim, saat):
    """Seçim sırası (öncelik) yalnızca bekleme varken bozulur: hepsi hazırken
    sıra aynen korunur."""
    db = db_uretim
    urunler = [_urun(db, f"U{n}", f"h{n}.com") for n in range(4)]
    t = _tarayici(db, *urunler)
    assert [p.id for p in t.hazir_olan_sirayla(urunler)] == [p.id for p in urunler]


def test_o2_cezali_host_uyutmaz_ve_ertelenir(db_uretim, saat):
    """Cezalı hostun ürünleri "hazır" sayılır (uyumadan ertelenecekler);
    sıra onlar yüzünden beklemez, hiç istek gitmez."""
    db = db_uretim
    a1, a2, b1 = (_urun(db, "A1", "a.com"), _urun(db, "A2", "a.com"),
                  _urun(db, "B1", "b.com"))
    t = _tarayici(db, a1, a2, b1)
    t.throttle.cezalandir("a.com")
    saat.ilerlet(150)                            # kalan ceza < 180 sn

    sonuc = t.tur_calistir()

    assert t.cekici.cagrilar == [_url("b.com", "B1")]
    assert saat.uykular == []
    assert sonuc.ertelenen_kaynak == 2


def test_o2_cok_kaynakli_urun_en_yavas_kaynagini_bekler(db_uretim, saat):
    db = db_uretim
    x = _urun(db, "X", "a.com", "b.com")
    y = _urun(db, "Y", "c.com")
    t = _tarayici(db, x, y)
    t.throttle.sirala("b.com")                   # b.com 20–40 sn dolu
    sira = [p.id for p in t.hazir_olan_sirayla([x, y])]
    assert sira == [y.id, x.id]


def test_o2_hicbiri_hazir_degilse_en_kisa_bekleyen_uyumadan_verilir(db_uretim, saat):
    db = db_uretim
    a = _urun(db, "A", "a.com")
    b = _urun(db, "B", "b.com")
    t = _tarayici(db, a, b)
    t.throttle.sirala("a.com")
    t.throttle.sirala("a.com")                   # a.com 40–80 sn, b.com 20–40 sn
    t.throttle.sirala("b.com")
    sira = [p.id for p in t.hazir_olan_sirayla([a, b])]
    assert sira == [b.id, a.id]
    assert saat.uykular == []


def test_o2_uretec_silinen_urunde_patlamaz(db_uretim, motor, saat):
    """Seçimden sonra başka süreç ürünü siler: silinmiş ürünün kimliği kimlik
    eşlemesinden alınır; üreteç onu da verir, `tur_calistir`ın silinen yolu
    eskisi gibi çalışır."""
    from sqlalchemy import delete

    db = db_uretim
    a = _urun(db, "A", "a.com")
    b = _urun(db, "B", "b.com")
    a_id, b_id = a.id, b.id
    t = _tarayici(db, a, b)
    t.urun_sonuclari = True
    secilen = t.taranacak_urunler()
    baska = sessionmaker(bind=motor)()
    baska.execute(delete(Watch).where(Watch.product_id == a_id))
    baska.execute(delete(Source).where(Source.product_id == a_id))
    baska.execute(delete(Product).where(Product.id == a_id))
    baska.commit()
    baska.close()
    db.expire_all()
    t.taranacak_urunler = lambda limit=100: secilen

    sonuc = t.tur_calistir()

    assert t.cekici.cagrilar == [_url("b.com", "B")]
    assert [(u["urun_id"], u["durum"]) for u in sonuc.urunler] == [
        (a_id, "silinen"), (b_id, "okundu")]


# ─────────────────────────── O2: CLI ───────────────────────────

@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor, autoflush=False)


def _cli(fabrika, capsys, *argv, cekici, saat=None):
    kod = cli.main(["tara", *argv, "--json"], oturum_fabrikasi=fabrika,
                   cekici_fabrikasi=lambda: cekici, saat=saat)
    return kod, json.loads(capsys.readouterr().out)


def _uc_urun(fabrika):
    """A1 (a), A2 (a), B1 (b) — hepsi hiç okunmamış, öncelik bu sırada."""
    db = fabrika()
    try:
        urunler = (_urun(db, "A1", "a.com"), _urun(db, "A2", "a.com"),
                   _urun(db, "B1", "b.com"))
        idler = [p.id for p in urunler]
        sayfalar = {s.url: urun_sayfasi("1000") for s in db.query(Source)}
    finally:
        db.close()
    return idler, sayfalar


@pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")
def test_o2_cli_gunluk_sirasi_hostu_hazir_olan(fabrika, capsys, saat):
    (a1, a2, b1), sayfalar = _uc_urun(fabrika)
    cekici = KapanirSahteCekici(sayfalar)

    kod, veri = _cli(fabrika, capsys, "--gunluk", cekici=cekici)

    assert kod == 0
    assert cekici.cagrilar == [_url("a.com", "A1"), _url("b.com", "B1"),
                               _url("a.com", "A2")]
    g = veri["gunluk"]
    assert [x["urun_id"] for x in g["taranan"]] == [a1, b1, a2]
    assert g["kalan"] == [] and g["durma_sebebi"] is None
    assert [u["urun_id"] for u in veri["urunler"]] == [a1, b1, a2]


@pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")
def test_o2_cli_gunluk_limit_kumeyi_degistirmez_yalnizca_sirayi(
        fabrika, capsys, saat):
    """`--limit` öncelik sırasının ilk N ürününü seçer (eskisi gibi A1, A2);
    O2 yalnızca o N ürünün sırasını değiştirir. Kalan dilim dışıdır: B1."""
    (a1, a2, b1), sayfalar = _uc_urun(fabrika)
    cekici = KapanirSahteCekici(sayfalar)

    kod, veri = _cli(fabrika, capsys, "--gunluk", "--limit", "2", cekici=cekici)

    assert kod == 0
    assert cekici.cagrilar == [_url("a.com", "A1"), _url("a.com", "A2")]
    g = veri["gunluk"]
    assert g["durma_sebebi"] == "limit"
    assert {x["urun_id"] for x in g["taranan"]} == {a1, a2}
    assert [x["urun_id"] for x in g["kalan"]] == [b1]


def _otuz_saniyelik(cekici, sure_saati: list[float]) -> None:
    """Her çekim `--sure` saatini 30 sn ilerletir."""
    asil_cek = cekici.cek

    def cek(url, kural=None):
        sure_saati[0] += 30
        return asil_cek(url, kural)
    cekici.cek = cek


@pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")
def test_o2_cli_gunluk_limit_ve_sure_dilim_icinde_sure_keser(fabrika, capsys, saat):
    """Seçim A1 (a), A2 (a), B1 (b), C1 (c), `--limit 3`: dilim A1, A2, B1,
    sıra A1, B1, A2. Süre (1 dk) A2'den önce doluyor: "sure"; kalan dilim
    içinde işlenmeyen A2 ile dilim dışı C1, seçim sırasıyla."""
    db = fabrika()
    try:
        a1, a2, b1, c1 = (_urun(db, ad, host).id for ad, host in
                          [("A1", "a.com"), ("A2", "a.com"), ("B1", "b.com"),
                           ("C1", "c.com")])
        sayfalar = {s.url: urun_sayfasi("1000") for s in db.query(Source)}
    finally:
        db.close()
    cekici = KapanirSahteCekici(sayfalar)
    sure_saati = [0.0]
    _otuz_saniyelik(cekici, sure_saati)

    kod, veri = _cli(fabrika, capsys, "--gunluk", "--limit", "3", "--sure", "1",
                     cekici=cekici, saat=lambda: sure_saati[0])

    assert kod == 0
    assert cekici.cagrilar == [_url("a.com", "A1"), _url("b.com", "B1")]
    g = veri["gunluk"]
    assert g["durma_sebebi"] == "sure"
    assert [x["urun_id"] for x in g["taranan"]] == [a1, b1]
    assert [x["urun_id"] for x in g["kalan"]] == [a2, c1]


@pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")
def test_o2_cli_gunluk_limit_ve_sure_birlikte_dolunca_limit_raporlanir(
        fabrika, capsys, saat):
    """Dilim (A1, A2) bittiğinde süre de dolmuş: eski kodda limit denetimi
    önce geldiği için "limit" raporlanır, kalan dilim dışı (B1)."""
    (a1, a2, b1), sayfalar = _uc_urun(fabrika)
    cekici = KapanirSahteCekici(sayfalar)
    sure_saati = [0.0]
    _otuz_saniyelik(cekici, sure_saati)

    kod, veri = _cli(fabrika, capsys, "--gunluk", "--limit", "2", "--sure", "1",
                     cekici=cekici, saat=lambda: sure_saati[0])

    assert kod == 0
    assert sure_saati[0] >= 60                    # süre de doldu
    g = veri["gunluk"]
    assert g["durma_sebebi"] == "limit"
    assert {x["urun_id"] for x in g["taranan"]} == {a1, a2}
    assert [x["urun_id"] for x in g["kalan"]] == [b1]


@pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")
def test_o2_cli_gunluk_sure_doldu_uyumadan_durur(fabrika, capsys, saat):
    """Süre ürünler arasında denetlenir: sıradaki ürün (A2, hostu dolu)
    üreteçten alındıktan sonra süre doluysa ona başlanmaz, uyku olmaz."""
    (_, a2, _), sayfalar = _uc_urun(fabrika)
    cekici = KapanirSahteCekici(sayfalar)
    sure_saati = [0.0]
    _otuz_saniyelik(cekici, sure_saati)

    kod, veri = _cli(fabrika, capsys, "--gunluk", "--sure", "1", cekici=cekici,
                     saat=lambda: sure_saati[0])

    assert kod == 0
    assert cekici.cagrilar == [_url("a.com", "A1"), _url("b.com", "B1")]
    assert veri["gunluk"]["durma_sebebi"] == "sure"
    assert [x["urun_id"] for x in veri["gunluk"]["kalan"]] == [a2]
    assert saat.uykular == []


@pytest.mark.usefixtures("gunduz_gercek_telegram_kapali")
def test_o2_cli_set_sirasi_hostu_hazir_olan(fabrika, capsys, saat):
    _, sayfalar = _uc_urun(fabrika)
    db = fabrika()
    try:
        s = WatchSet(user_id=_kullanici(db).id, ad="Set")
        s.watches.extend(db.query(Watch).order_by(Watch.id).all())
        db.add(s)
        db.commit()
        set_id = s.id
    finally:
        db.close()
    cekici = KapanirSahteCekici(sayfalar)

    kod, veri = _cli(fabrika, capsys, "--set", str(set_id), cekici=cekici)

    assert kod == 0
    assert cekici.cagrilar == [_url("a.com", "A1"), _url("b.com", "B1"),
                               _url("a.com", "A2")]
    assert veri["taranan_urun"] == 3
    assert len(saat.uykular) == 1
