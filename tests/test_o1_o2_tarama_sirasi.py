"""O1 + O2 (Yol Haritası Aşama 6) — tarama turunun uykusu.

O1: cezalı host beklenmez, ertelenir. Ceza sürerken (kalan süre ne olursa
olsun) host aynı turda hiç denenmez; ceza bitince olağan aralık eskisi gibi
uyunarak beklenir.

Saat sahtedir: `keepmoney.throttle.time` yerine `monotonic`'i elle ilerleyen,
`sleep`'i saati ilerletip kaydeden bir nesne konur (gerçek uyku yok).
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import throttle as throttle_mod
from keepmoney.models import Product, Source, User, Watch
from keepmoney.throttle import CEZA_TABAN, HostThrottle
from keepmoney.worker import Tarayici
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
