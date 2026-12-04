"""M5 — uyarılar beklemesin.

- Ara iletim: zamanlayıcının turunda uyarı üreten her üründen sonra bekleyen
  uyarılar iletilir; ilk ürünün uyarısı turun sonunu beklemez.
- K77 ara iletimde de aynen: `GeciciHata` taramayı durdurmaz, deneme sayacını
  yakmaz, uyarı sonraki tetikte gider; gece ertelemesi (`iletim_sonrasi`)
  olan uyarı ara iletimde de bekler; iletimin beklenmeyen hatası taramayı
  düşürmez.
- `bekleyen_uyari` ölçümü yalnızca GİDECEK uyarıları sayar
  (`servisler/iletim.gidecek_uyari_sayisi`, göndericinin kuralından).
- S7: CLI `tara` sonunda bekleyen uyarılar iletilir; token yoksa atlanır ve
  çıktı bunu söyler; iletim hatası çıkış kodunu bozmaz.

Gerçek Telegram'a ve gerçek mağazaya istek yok: postacı ve çekici sahte.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli
from keepmoney import zamanlayici as zm
from keepmoney.bot import gonderici
from keepmoney.models import Alert, Product, Source, User, Watch
from keepmoney.throttle import HostThrottle
from keepmoney.zaman import utc_simdi
from tests.test_worker import (  # noqa: F401
    SahteCekici,
    _gunduz,
    _tr_saatine_sabitle,
    urun_sayfasi,
)

URL1 = "https://magaza.com/bir"
URL2 = "https://magaza.com/iki"
CHAT = "777"


@pytest.fixture
def db_uretim(motor):
    """Üretim oturumu: `autoflush=False` (bkz. db.SessionLocal)."""
    s = sessionmaker(bind=motor, autoflush=False)()
    yield s
    s.close()


# ─────────────────────────── yardımcılar ───────────────────────────

class KayitliPostaci:
    """Sahte postacı. Her gönderimde o ana kadar çekilen URL'leri kaydeder:
    "ikinci ürün taranmadan gitti mi" buradan okunur. `yanitlar` sırayla
    tüketilir (istisna örneği → yükseltilir); bitince hep True."""

    def __init__(self, cekici: SahteCekici | None = None, yanitlar=()):
        self.cekici = cekici
        self.yanitlar = list(yanitlar)
        self.denemeler: list[tuple[str, list[str]]] = []
        self.gonderilenler: list[str] = []

    async def gonder(self, chat_id, metin, klavye=None):
        an = list(self.cekici.cagrilar) if self.cekici else []
        self.denemeler.append((metin, an))
        yanit = self.yanitlar.pop(0) if self.yanitlar else True
        if isinstance(yanit, BaseException):
            raise yanit
        if yanit:
            self.gonderilenler.append(metin)
        return yanit


def _postaciyi_bagla(monkeypatch, postaci) -> None:
    """Göndericinin "yapılandırılmış postacı"sını sahtesiyle değiştirir;
    `None` verilirse Telegram yapılandırılmamış gibi davranır."""
    @contextlib.asynccontextmanager
    async def sahte():
        yield postaci

    monkeypatch.setattr(gonderici, "_yapilandirilmis_postaci", sahte)


def _sayfa(ad: str, fiyat: str = "50000") -> str:
    """Ürün sayfası; başlık ürünün adı olur (tarama adı sayfa başlığından
    günceller — mesajlarda hangi ürün olduğu buradan okunur)."""
    return urun_sayfasi(fiyat).replace("<title>Ürün</title>", f"<title>{ad}</title>")


def _kullanici(db, chat=CHAT) -> User:
    u = User(email="m5@x.com", password_hash="x", telegram_chat_id=chat)
    db.add(u)
    db.commit()
    return u


def _urun(db, u, ad, url, hedef=60000.0) -> Watch:
    p = Product(ad=ad, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    db.add(Source(product_id=p.id, url=url, host="magaza.com"))
    w = Watch(user_id=u.id, product_id=p.id, hedef_fiyat=hedef)
    db.add(w)
    db.commit()
    return w


def _zamanlayici(monkeypatch, motor, cekici) -> zm.Zamanlayici:
    monkeypatch.setattr(zm, "SessionLocal", sessionmaker(bind=motor, autoflush=False))
    z = zm.Zamanlayici()
    z.cekici = cekici
    z.throttle = HostThrottle(min_gap=0)
    return z


def _uyarilar(db, ad: str) -> list[Alert]:
    db.expire_all()
    return [a for a in db.query(Alert).all() if ad in a.baslik]


# ─────────────────────────── ara iletim ───────────────────────────

def test_ilk_urunun_uyarisi_ikinci_urun_taranmadan_iletilir(motor, db_uretim, monkeypatch):
    db = db_uretim
    u = _kullanici(db)
    _urun(db, u, "Birinci", URL1)
    _urun(db, u, "İkinci", URL2)
    cekici = SahteCekici({URL1: _sayfa("Birinci"), URL2: _sayfa("İkinci")})
    postaci = KayitliPostaci(cekici)
    _postaciyi_bagla(monkeypatch, postaci)

    asyncio.run(_zamanlayici(monkeypatch, motor, cekici).tur())

    assert cekici.cagrilar == [URL1, URL2]
    ilk = [an for metin, an in postaci.denemeler if "Birinci" in metin]
    assert ilk == [[URL1]], "ilk ürünün uyarısı ikinci ürün taranmadan gitmeli"
    # İkinci ürünün uyarısı da (kendi ara iletiminde) gitti.
    assert any("İkinci" in m for m in postaci.gonderilenler)
    assert all(a.telegram_gonderildi for a in _uyarilar(db, ""))


URL3 = "https://magaza.com/uc"
URL4 = "https://magaza.com/dort"
URL5 = "https://magaza.com/bes"


@pytest.mark.parametrize("kesinti", [
    pytest.param(lambda: gonderici.GeciciHata("ağ yok"), id="gecici_hata"),
    pytest.param(lambda: gonderici.SonraDene(30), id="sonra_dene_429"),
])
def test_ara_iletim_kesilince_tur_kalaninda_susar_tur_sonunda_dener(
        motor, db_uretim, monkeypatch, kesinti):
    """Ara iletim `GeciciHata`/`SonraDene` ile kesilince:
    - tarama sürer, deneme sayacı yanmaz;
    - aynı turdaki sonraki uyarılı üründe postacı ÇAĞRILMAZ;
    - tur sonunda denenir ve uyarı gider (sonraki tetik = tur sonu);
    - sonraki turda ara iletim yeniden çalışır."""
    db = db_uretim
    u = _kullanici(db)
    for ad, url in (("Birinci", URL1), ("İkinci", URL2), ("Üçüncü", URL3)):
        _urun(db, u, ad, url)
    cekici = SahteCekici({URL1: _sayfa("Birinci"), URL2: _sayfa("İkinci"),
                          URL3: _sayfa("Üçüncü")})
    postaci = KayitliPostaci(cekici, yanitlar=[kesinti()])
    _postaciyi_bagla(monkeypatch, postaci)
    z = _zamanlayici(monkeypatch, motor, cekici)

    asyncio.run(z.tur())

    # Tarama sürdü: üç ürün de tarandı.
    assert cekici.cagrilar == [URL1, URL2, URL3]
    # İlk deneme ara iletimde, birinci üründen sonra; kesintiyle bitti.
    assert postaci.denemeler[0][1] == [URL1]
    # Kalan bütün denemeler tur SONUNDA (üçüncü ürün de taranmışken): ikinci
    # ve üçüncü ürünlerden sonra ara iletim postacıyı çağırmadı.
    assert [an for _m, an in postaci.denemeler[1:]] == [[URL1, URL2, URL3]] * 3
    (birinci,) = _uyarilar(db, "Birinci")
    assert birinci.telegram_deneme == 0
    assert birinci.telegram_gonderildi is True
    assert all(a.telegram_gonderildi for a in _uyarilar(db, ""))

    # Sonraki tur: ara iletim yeniden açık.
    _urun(db, u, "Dördüncü", URL4)
    _urun(db, u, "Beşinci", URL5)
    cekici.sayfalar.update({URL4: _sayfa("Dördüncü"), URL5: _sayfa("Beşinci")})
    onceki = len(postaci.denemeler)

    asyncio.run(z.tur())

    assert cekici.cagrilar[3:] == [URL4, URL5]
    dorduncu = [an for m, an in postaci.denemeler[onceki:] if "Dördüncü" in m]
    assert dorduncu == [[URL1, URL2, URL3, URL4]]     # beşinci taranmadan gitti


def test_ara_iletimin_beklenmeyen_hatasi_taramayi_dusurmez(motor, db_uretim, monkeypatch):
    db = db_uretim
    u = _kullanici(db)
    _urun(db, u, "Birinci", URL1)
    _urun(db, u, "İkinci", URL2)
    cekici = SahteCekici({URL1: _sayfa("Birinci"), URL2: _sayfa("İkinci")})
    cagri = {"n": 0}

    async def patlat(db):
        cagri["n"] += 1
        raise RuntimeError("beklenmeyen")

    monkeypatch.setattr(gonderici, "yapilandirilmis_botla_gonder", patlat)
    z = _zamanlayici(monkeypatch, motor, cekici)
    sonuc = {}
    gercek = z.tur

    async def tur():
        try:
            await gercek()
        except RuntimeError as e:                # tur SONU iletimi (eski davranış)
            sonuc["tur_sonu_hatasi"] = str(e)

    asyncio.run(tur())

    assert cekici.cagrilar == [URL1, URL2]       # ara iletim hatası taramayı kesmedi
    assert cagri["n"] == 3                       # iki ara iletim + tur sonu
    db.expire_all()
    assert all(p.guncel_fiyat == 50000.0 for p in db.query(Product).all())


def test_gece_ertelenen_uyari_ara_iletimde_gitmez(motor, db_uretim, monkeypatch):
    an = _tr_saatine_sabitle(monkeypatch, 2)          # 02:00 TR — sessiz saat
    monkeypatch.setattr(gonderici, "utc_simdi", lambda: an)
    db = db_uretim
    u = _kullanici(db)
    # Ara iletimin GERÇEKTEN koştuğunu göstermek için ertelenmemiş eski bir
    # uyarı da kuyrukta.
    db.add(Alert(user_id=u.id, tur="DIP", baslik="Bekleyen eski", mesaj="m",
                 telegram_gonderildi=False, created_at=an - timedelta(hours=1)))
    db.commit()
    _urun(db, u, "Birinci", URL1)
    _urun(db, u, "İkinci", URL2, hedef=None)          # uyarı üretmez
    cekici = SahteCekici({URL1: _sayfa("Birinci"), URL2: _sayfa("İkinci")})
    postaci = KayitliPostaci(cekici)
    _postaciyi_bagla(monkeypatch, postaci)

    asyncio.run(_zamanlayici(monkeypatch, motor, cekici).tur())

    assert cekici.cagrilar == [URL1, URL2]
    # Ara iletim birinci üründen sonra koştu ve ertelenmemiş uyarıyı götürdü…
    assert [a for m, a in postaci.denemeler if "Bekleyen eski" in m] == [[URL1]]
    # …ama gece yazılan (ertelenen) HEDEF uyarısı ne ara iletimde ne tur
    # sonunda gitti; sayacı da yanmadı.
    assert not any("Birinci" in m for m, _ in postaci.denemeler)
    (hedef,) = _uyarilar(db, "Birinci")
    assert hedef.iletim_sonrasi is not None and hedef.iletim_sonrasi > an
    assert hedef.telegram_gonderildi is False and hedef.telegram_deneme == 0


# ─────────────────────────── ölçüm ───────────────────────────

def test_bekleyen_uyari_olcumu_yalnizca_gidecekleri_sayar(db_uretim):
    from keepmoney.olcumler import bekleyen_uyari
    from keepmoney.servisler.iletim import ILETIM_EN_COK_GUN, TELEGRAM_AZAMI_DENEME

    db = db_uretim
    simdi = utc_simdi()
    bagli = _kullanici(db)
    bagsiz = User(email="bagsiz@x.com", password_hash="x")
    db.add(bagsiz)
    db.commit()

    def uyari(kullanici=bagli, **alanlar):
        db.add(Alert(user_id=kullanici.id, tur="DIP", baslik="b", mesaj="m",
                     **{"telegram_gonderildi": False, "created_at": simdi, **alanlar}))

    # GİDECEK (3): hemen gidecek, gece ertelenmiş, şu an başka süreçte kirada.
    uyari()
    uyari(iletim_sonrasi=simdi + timedelta(hours=5))
    uyari(gonderim_kira_bitis=simdi + timedelta(minutes=3))
    # GİTMEYECEK: çok eski, denemesi tükenmiş, zaten gitmiş, sohbeti bağlı değil.
    uyari(created_at=simdi - timedelta(days=ILETIM_EN_COK_GUN + 1))
    uyari(telegram_deneme=TELEGRAM_AZAMI_DENEME)
    uyari(telegram_gonderildi=True)
    uyari(kullanici=bagsiz)
    db.commit()

    zm.Zamanlayici._olcumleri_guncelle(None, db)

    assert bekleyen_uyari._value.get() == 3


async def test_gidecek_tanimi_gondericinin_secimiyle_ayni(db_uretim):
    """Tek kaynak: gönderici bir tur koşunca, ertelenmiş ve kirada olan
    dışında gidecek uyarı kalmaz; gitmeyecek olanlara hiç dokunulmaz."""
    from keepmoney.servisler.iletim import (
        ILETIM_EN_COK_GUN,
        TELEGRAM_AZAMI_DENEME,
        gidecek_uyari_sayisi,
    )

    db = db_uretim
    simdi = utc_simdi()
    u = _kullanici(db)
    for alanlar in ({}, {}, {"iletim_sonrasi": simdi + timedelta(hours=5)},
                    {"created_at": simdi - timedelta(days=ILETIM_EN_COK_GUN + 1)},
                    {"telegram_deneme": TELEGRAM_AZAMI_DENEME}):
        db.add(Alert(user_id=u.id, tur="DIP", baslik="b", mesaj="m",
                     **{"telegram_gonderildi": False, "created_at": simdi, **alanlar}))
    db.commit()
    assert gidecek_uyari_sayisi(db) == 3

    postaci = KayitliPostaci()
    assert await gonderici.bekleyenleri_gonder(db, postaci) == 2
    assert gidecek_uyari_sayisi(db) == 1               # yalnızca ertelenen kaldı


# ─────────────────────────── S7: CLI tara ───────────────────────────

def _cli(motor, capsys, *argv, cekici):
    kod = cli.main([*argv, "--json"], oturum_fabrikasi=sessionmaker(bind=motor),
                   cekici_fabrikasi=lambda: cekici)
    c = capsys.readouterr()
    return kod, json.loads(c.out)


def _cli_metin(motor, capsys, *argv, cekici):
    kod = cli.main(list(argv), oturum_fabrikasi=sessionmaker(bind=motor),
                   cekici_fabrikasi=lambda: cekici)
    return kod, capsys.readouterr().out


ESKI_ALANLAR = {"taranan_urun", "okunan_kaynak", "basarisiz_kaynak",
                "ertelenen_kaynak", "fiyat_degisen", "uretilen_uyari", "hatalar",
                "kirada", "silinen"}


def test_cli_tara_sonrasi_uyari_sahte_postaciya_gider(motor, db_uretim, capsys,
                                                     monkeypatch):
    db = db_uretim
    u = _kullanici(db)
    w = _urun(db, u, "Birinci", URL1)
    postaci = KayitliPostaci()
    _postaciyi_bagla(monkeypatch, postaci)

    kod, veri = _cli(motor, capsys, "tara", "--izleme", str(w.id),
                     cekici=SahteCekici({URL1: _sayfa("Birinci")}))

    assert kod == 0
    assert set(veri) >= ESKI_ALANLAR
    assert veri["taranan_urun"] == 1 and veri["uretilen_uyari"] >= 1
    assert veri["telegram"] == {"durum": "yapildi",
                                "gonderilen": veri["uretilen_uyari"], "bekleyen": 0}
    assert any("Birinci" in m for m in postaci.gonderilenler)
    assert all(a.telegram_gonderildi for a in _uyarilar(db, "Birinci"))


def test_cli_tara_sessiz_saatte_uyariyi_iletmez(motor, db_uretim, capsys, monkeypatch):
    an = _tr_saatine_sabitle(monkeypatch, 2)
    monkeypatch.setattr(gonderici, "utc_simdi", lambda: an)
    db = db_uretim
    u = _kullanici(db)
    w = _urun(db, u, "Birinci", URL1)
    postaci = KayitliPostaci()
    _postaciyi_bagla(monkeypatch, postaci)

    kod, veri = _cli(motor, capsys, "tara", "--izleme", str(w.id),
                     cekici=SahteCekici({URL1: _sayfa("Birinci")}))

    assert kod == 0
    assert postaci.denemeler == []
    assert veri["telegram"]["durum"] == "yapildi"
    assert veri["telegram"]["gonderilen"] == 0
    assert veri["telegram"]["bekleyen"] == veri["uretilen_uyari"] >= 1


def test_cli_tara_token_yokken_iletimi_atlar_ve_soyler(motor, db_uretim, capsys,
                                                      monkeypatch):
    from keepmoney.bot import uygulama

    monkeypatch.setattr(uygulama, "bot_olustur", lambda: None)     # token yok
    db = db_uretim
    u = _kullanici(db)
    w = _urun(db, u, "Birinci", URL1)

    kod, veri = _cli(motor, capsys, "tara", "--izleme", str(w.id),
                     cekici=SahteCekici({URL1: _sayfa("Birinci")}))
    assert kod == 0
    assert set(veri) >= ESKI_ALANLAR
    assert veri["telegram"]["durum"] == "yapilandirilmamis"
    assert veri["telegram"]["gonderilen"] == 0
    assert veri["telegram"]["bekleyen"] >= 1
    assert not any(a.telegram_gonderildi for a in _uyarilar(db, "Birinci"))

    kod, metin = _cli_metin(motor, capsys, "tara", "--izleme", str(w.id),
                            cekici=SahteCekici({URL1: _sayfa("Birinci")}))
    assert kod == 0
    assert "Telegram: yapılandırılmamış" in metin


def test_cli_tara_iletim_hatasi_cikis_kodunu_bozmaz(motor, db_uretim, capsys,
                                                   monkeypatch):
    async def patlat(db):
        raise RuntimeError("telegram çöktü")

    monkeypatch.setattr(gonderici, "yapilandirilmis_botla_gonder", patlat)
    db = db_uretim
    u = _kullanici(db)
    w = _urun(db, u, "Birinci", URL1)

    kod, veri = _cli(motor, capsys, "tara", "--izleme", str(w.id),
                     cekici=SahteCekici({URL1: _sayfa("Birinci")}))

    assert kod == 0
    assert veri["taranan_urun"] == 1 and veri["fiyat_degisen"] == 1
    assert veri["telegram"]["durum"] == "hata"
    assert "telegram çöktü" in veri["telegram"]["hata"]
    db.expire_all()
    assert db.get(Watch, w.id).product.guncel_fiyat == 50000.0

    kod, metin = _cli_metin(motor, capsys, "tara", "--izleme", str(w.id),
                            cekici=SahteCekici({URL1: _sayfa("Birinci")}))
    assert kod == 0
    assert "iletim başarısız" in metin and "Taranan ürün: 1" in metin


def test_cli_tara_gecici_hatada_uyari_bekler_sayac_yanmaz(motor, db_uretim, capsys,
                                                          monkeypatch):
    db = db_uretim
    u = _kullanici(db)
    w = _urun(db, u, "Birinci", URL1)
    _postaciyi_bagla(monkeypatch, KayitliPostaci(yanitlar=[gonderici.GeciciHata("x")]))

    kod, veri = _cli(motor, capsys, "tara", "--izleme", str(w.id),
                     cekici=SahteCekici({URL1: _sayfa("Birinci")}))

    assert kod == 0
    assert veri["telegram"]["gonderilen"] == 0
    assert veri["telegram"]["bekleyen"] >= 1
    assert all(a.telegram_deneme == 0 and not a.telegram_gonderildi
               for a in _uyarilar(db, "Birinci"))
