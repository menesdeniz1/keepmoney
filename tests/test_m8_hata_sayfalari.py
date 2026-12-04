"""M8 — okunamayan sayfaların HTML'i saklanır ve ağsız incelenir.

- Sahte çekiciyle başarısız okuma `<kök>/<host>/<sha1>.html` bırakır ve
  tavanı aşmaz; tavan aşılınca en eski silinir.
- Aynı içerik ikinci kez yazılmaz; yol kaçışı mümkün değil.
- Saklama hatası taramayı düşürmez.
- Klasörlü `incele` ayıklama hattından geçirir, ağ çağırmaz.

Bütün dosyalar `tmp_path` altına yazılır.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import ayikla, cli, hata_sayfalari, worker
from keepmoney.cekici import Cekim
from keepmoney.hata_sayfalari import SayfaDeposu, guvenli_host, klasoru_incele
from keepmoney.models import OkumaDenemesi, Product, Source, User, Watch
from keepmoney.throttle import HostThrottle
from keepmoney.worker import SAKLANAN_SEBEPLER, Tarayici
from tests.test_worker import urun_sayfasi

FIYATSIZ = ("<html><head><title>Ürün sayfası</title></head>"
            "<body><h1>Ürün sayfası</h1><p>Açıklama</p></body></html>")
CAPTCHA = ("<html><head><title>Robot musunuz?</title></head><body>"
           "<h1>Güvenlik doğrulaması</h1><p>captcha</p></body></html>")


def _fiyatsiz(n: int) -> str:
    """İçeriği farklı (sha1'i farklı) fiyatsız sayfa."""
    return FIYATSIZ.replace("Açıklama", f"Açıklama {n}")


class Cekici:
    """URL → `Cekim`; gerçek ağa çıkmaz."""

    def __init__(self, yanitlar: dict[str, Cekim]):
        self.yanitlar = yanitlar
        self.cagrilar: list[str] = []

    def cek(self, url, kural=None):
        self.cagrilar.append(url)
        return self.yanitlar[url]

    def kapat(self):
        pass


def _ok(html: str, http_kodu: int = 200) -> Cekim:
    return Cekim(html=html, http_kodu=http_kodu, yontem="requests")


@pytest.fixture
def db_uretim(motor):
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


def _urun(db, ad: str, *kaynaklar: dict) -> tuple[Product, list[Source]]:
    p = Product(ad=ad, izleyen_sayisi=1)
    db.add(p)
    db.commit()
    ks = [Source(product_id=p.id, **k) for k in kaynaklar]
    db.add_all(ks)
    db.add(Watch(user_id=_kullanici(db).id, product_id=p.id))
    db.commit()
    return p, ks


def _k(host: str, yol: str = "urun", **alanlar) -> dict:
    return {"url": f"https://{host}/{yol}", "host": host, **alanlar}


def _sha1(html: str) -> str:
    return hashlib.sha1(html.encode("utf-8")).hexdigest()


def _kok_icinde(yol: Path, kok: Path) -> bool:
    return yol.resolve().is_relative_to(kok.resolve())


def _tum_dosyalar(kok: Path) -> list[Path]:
    return sorted(d for d in kok.rglob("*") if d.is_file())


# ─────────────── bitti: başarısız okuma dosya bırakır, sınırı aşmaz ───────────────

def test_sahte_cekiciyle_basarisiz_okuma_dosya_birakir(db_uretim, tmp_path):
    db = db_uretim
    kok = tmp_path / "hata_html"
    _urun(db, "Fiyatsız", _k("fiyatsiz.com"), _k("iyi.com"))
    c = Cekici({"https://fiyatsiz.com/urun": _ok(FIYATSIZ),
                "https://iyi.com/urun": _ok(urun_sayfasi("100"))})
    t = Tarayici(db, c, HostThrottle(min_gap=0), sayfa_deposu=SayfaDeposu(kok))

    sonuc = t.tur_calistir()

    assert sonuc.basarisiz_kaynak == 1
    beklenen = kok / "fiyatsiz.com" / f"{_sha1(FIYATSIZ)}.html"
    assert _tum_dosyalar(kok) == [beklenen]      # okunan sayfa saklanmaz
    assert beklenen.read_text(encoding="utf-8") == FIYATSIZ
    assert {d.sebep for d in db.query(OkumaDenemesi)} == {"fiyat-yok", "ok"}


def test_sahte_cekiciyle_basarisiz_okumalar_host_tavanini_asmaz(db_uretim, tmp_path):
    db = db_uretim
    kok = tmp_path / "hata_html"
    kaynaklar = [_k("kirik.com", yol=f"u{i}") for i in range(6)]
    _urun(db, "Kırık", *kaynaklar)
    c = Cekici({f"https://kirik.com/u{i}": _ok(_fiyatsiz(i)) for i in range(6)})
    depo = SayfaDeposu(kok, host_basina_azami_dosya=4, toplam_azami_dosya=10)

    Tarayici(db, c, HostThrottle(min_gap=0), sayfa_deposu=depo).tur_calistir()

    assert len(c.cagrilar) == 6
    dosyalar = _tum_dosyalar(kok)
    assert len(dosyalar) == 4
    assert all(d.parent == kok / "kirik.com" for d in dosyalar)


def test_saklanan_sebepler_ve_engel_sayfasi_saklanmaz(db_uretim, tmp_path):
    """Bot duvarı (403 gövdesi de, 200 dönen captcha da), sunucu hatası ve
    ağ hatası dosya bırakmaz: yol haritası engel sayfasını söylemiyor,
    varsayılan saklamamak."""
    db = db_uretim
    kok = tmp_path / "hata_html"
    _urun(db, "Engeller", _k("yasak.com"), _k("captcha.com"), _k("bes.com"),
          _k("ag.com"))
    c = Cekici({
        "https://yasak.com/urun": _ok("<html>Forbidden</html>", http_kodu=403),
        "https://captcha.com/urun": _ok(CAPTCHA),
        "https://bes.com/urun": _ok("<h1>Hata</h1>", http_kodu=503),
        "https://ag.com/urun": Cekim(hata="ConnectionError", yontem="requests"),
    })
    Tarayici(db, c, HostThrottle(min_gap=0),
             sayfa_deposu=SayfaDeposu(kok)).tur_calistir()

    sebepler = {d.sebep for d in db.query(OkumaDenemesi)}
    assert sebepler == {"engelli", "sunucu-hatasi", "hata"}
    assert _tum_dosyalar(kok) == []
    assert {"engelli", "olu", "stok_yok", "sunucu-hatasi", "hata",
            "robots"}.isdisjoint(SAKLANAN_SEBEPLER)


def test_cokme_engel_sayfasinda_saklanmaz(db_uretim, tmp_path, monkeypatch):
    """`coktu` dalı da worker'ın engel ölçütüne uyar: 403/429 çekimi ya da
    engel imzalı gövde (`ayikla.engel_mi`) saklanmaz."""
    db = db_uretim
    kok = tmp_path / "hata_html"
    _urun(db, "Çöken engel", _k("captcha.com"), _k("yasak.com"))
    c = Cekici({"https://captcha.com/urun": _ok(CAPTCHA),
                "https://yasak.com/urun": _ok(FIYATSIZ, http_kodu=429)})
    t = Tarayici(db, c, HostThrottle(min_gap=0), sayfa_deposu=SayfaDeposu(kok))

    def cokert(kaynak):
        t._son_cekim = c.cek(kaynak.url)      # çekim oldu, ayıklama çöktü
        raise ValueError("x")
    monkeypatch.setattr(t, "kaynak_oku", cokert)
    sonuc = t.tur_calistir()
    assert sorted(sonuc.hatalar) == ["captcha.com: ValueError",
                                     "yasak.com: ValueError"]
    assert _tum_dosyalar(kok) == []


def test_cokme_sayfasi_saklanir(db_uretim, tmp_path, monkeypatch):
    db = db_uretim
    kok = tmp_path / "hata_html"
    _urun(db, "Çöken", _k("coken.com"))
    monkeypatch.setattr(ayikla, "cikar",
                        lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
    sonuc = Tarayici(db, Cekici({"https://coken.com/urun": _ok(FIYATSIZ)}),
                     HostThrottle(min_gap=0),
                     sayfa_deposu=SayfaDeposu(kok)).tur_calistir()
    assert sonuc.hatalar == ["coken.com: ValueError"]
    assert [d.name for d in _tum_dosyalar(kok)] == [f"{_sha1(FIYATSIZ)}.html"]


def test_isaretli_okuma_sayfasi_saklanir(db_uretim, tmp_path):
    """F7 "ürün değişmiş olabilir": başlık referanstan ikinci kez farklı."""
    db = db_uretim
    kok = tmp_path / "hata_html"
    sayfa = ('<html><head><title>Apple iPhone 15 Pro 256 GB Mavi</title>'
             '<meta property="og:title" content="Apple iPhone 15 Pro 256 GB Mavi">'
             '<script type="application/ld+json">{"@type":"Product","offers":'
             '{"price":"100","priceCurrency":"TRY"}}</script></head>'
             '<body>ürün</body></html>')
    _urun(db, "Değişen", _k("degisen.com", durum="OK", son_fiyat=100.0,
                            baslik_referans="Samsung Galaxy S24 Ultra 512 GB Siyah",
                            baslik_farkli_seri=1))
    Tarayici(db, Cekici({"https://degisen.com/urun": _ok(sayfa)}),
             HostThrottle(min_gap=0), sayfa_deposu=SayfaDeposu(kok)).tur_calistir()
    k = db.query(Source).one()
    assert k.baslik_farkli_seri == 2
    assert [d.name for d in _tum_dosyalar(kok)] == [f"{_sha1(sayfa)}.html"]


def test_depo_verilmezse_hicbir_sey_yazilmaz(db_uretim, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    db = db_uretim
    _urun(db, "Fiyatsız", _k("fiyatsiz.com"))
    Tarayici(db, Cekici({"https://fiyatsiz.com/urun": _ok(FIYATSIZ)}),
             HostThrottle(min_gap=0)).tur_calistir()
    assert _tum_dosyalar(tmp_path) == []


# ─────────────── tavan, budama, tekilleştirme ───────────────

def _yaz_eskit(depo: SayfaDeposu, host: str, html: str, yas_sn: float) -> Path:
    """Yazar ve tarihini `yas_sn` saniye öncesine çeker (budama sırası)."""
    yol = depo.sakla(host, html)
    assert yol is not None
    t = time.time() - yas_sn
    os.utime(yol, (t, t))
    return yol


def test_host_tavani_asilinca_en_eski_silinir(tmp_path):
    depo = SayfaDeposu(tmp_path, host_basina_azami_dosya=3)
    yollar = [_yaz_eskit(depo, "a.com", _fiyatsiz(i), 1000 - i) for i in range(3)]
    yeni = depo.sakla("a.com", _fiyatsiz(99))
    kalan = set(_tum_dosyalar(tmp_path))
    assert kalan == {yollar[1], yollar[2], yeni}
    assert not yollar[0].exists()


def test_toplam_adet_tavani_hostlar_arasi_en_eskiyi_siler(tmp_path):
    depo = SayfaDeposu(tmp_path, toplam_azami_dosya=3)
    eski = _yaz_eskit(depo, "a.com", _fiyatsiz(1), 500)
    orta = _yaz_eskit(depo, "b.com", _fiyatsiz(2), 400)
    son = _yaz_eskit(depo, "c.com", _fiyatsiz(3), 300)
    yeni = depo.sakla("d.com", _fiyatsiz(4))
    assert set(_tum_dosyalar(tmp_path)) == {orta, son, yeni}
    assert not eski.exists()
    assert not (tmp_path / "a.com").exists()     # boşalan host klasörü kalkar


def test_toplam_boyut_tavani_en_eskiyi_siler(tmp_path):
    depo = SayfaDeposu(tmp_path, toplam_azami_bayt=2500, tek_sayfa_azami_bayt=1000)
    sayfalar = [f"<html>{i}{'x' * 800}</html>" for i in range(4)]
    yollar = [_yaz_eskit(depo, "a.com", s, 1000 - i)
              for i, s in enumerate(sayfalar[:3])]
    yeni = depo.sakla("b.com", sayfalar[3])
    assert set(_tum_dosyalar(tmp_path)) == {yollar[1], yollar[2], yeni}
    assert sum(d.stat().st_size for d in _tum_dosyalar(tmp_path)) <= 2500


def test_tek_sayfa_tavanini_asan_sayfa_yazilmaz(tmp_path):
    depo = SayfaDeposu(tmp_path, tek_sayfa_azami_bayt=100)
    assert depo.sakla("a.com", "x" * 101) is None
    assert depo.sakla("a.com", "x" * 100) is not None
    assert len(_tum_dosyalar(tmp_path)) == 1


def test_ayni_icerik_ikinci_kez_yazilmaz(tmp_path):
    depo = SayfaDeposu(tmp_path)
    ilk = _yaz_eskit(depo, "a.com", FIYATSIZ, 1000)
    tarih = ilk.stat().st_mtime_ns
    ikinci = depo.sakla("a.com", FIYATSIZ)
    assert ikinci == ilk
    assert ilk.stat().st_mtime_ns == tarih        # yeniden yazılmadı
    assert _tum_dosyalar(tmp_path) == [ilk]


def test_ayni_icerik_iki_turda_tek_dosya(db_uretim, tmp_path):
    db = db_uretim
    kok = tmp_path / "hata_html"
    p, _ = _urun(db, "Fiyatsız", _k("fiyatsiz.com"))
    c = Cekici({"https://fiyatsiz.com/urun": _ok(FIYATSIZ)})
    t = Tarayici(db, c, HostThrottle(min_gap=0), sayfa_deposu=SayfaDeposu(kok))
    t.urun_tara(p)
    t.urun_tara(p)
    assert len(c.cagrilar) == 2
    assert len(_tum_dosyalar(kok)) == 1


def test_budama_yabanci_dosyalara_dokunmaz(tmp_path):
    """`kaynak_dene --html-kaydet` dosyaları ve elle konan dosyalar
    sayılmaz, silinmez."""
    eski = tmp_path / "amazon.com.tr-0123456789.html"
    eski.write_text("eski", encoding="utf-8")
    not_dosyasi = tmp_path / "a.com" / "notlar.txt"
    not_dosyasi.parent.mkdir()
    not_dosyasi.write_text("not", encoding="utf-8")
    depo = SayfaDeposu(tmp_path, host_basina_azami_dosya=1, toplam_azami_dosya=1)
    _yaz_eskit(depo, "a.com", _fiyatsiz(1), 100)
    depo.sakla("a.com", _fiyatsiz(2))
    assert eski.exists() and not_dosyasi.exists()
    assert len(depo.dosyalar()) == 1


def test_gecersiz_tavan_reddedilir(tmp_path):
    with pytest.raises(ValueError):
        SayfaDeposu(tmp_path, host_basina_azami_dosya=0)
    with pytest.raises(ValueError):
        SayfaDeposu(tmp_path, tek_sayfa_azami_bayt=10, toplam_azami_bayt=5)


# ─────────────── yol kaçışı ───────────────

KOTU_HOSTLAR = [
    "..", "../..", "../../dis", "..\\..\\dis", "a/../../dis", "/etc/passwd",
    "C:\\Windows", "c:", "\\\\sunucu\\pay", "host:8080", "a\x00b", "con",
    "CON", "nul.example.com", "com1", "lpt9.x", "aux", "örnek.com.", "a.com.",
    " .com ", "x" * 500, "", None, "...", "a*b?c<d>e|f\"g", "-", ".hidden",
]


@pytest.mark.parametrize("host", KOTU_HOSTLAR)
def test_guvenli_host_tek_parca_ve_tasinabilir(host):
    ad = guvenli_host(host)
    assert ad and len(ad) <= hata_sayfalari.HOST_AZAMI_UZUNLUK + 1
    assert set(ad) <= set("abcdefghijklmnopqrstuvwxyz0123456789.-_")
    assert ".." not in ad
    assert not ad.startswith(".") and not ad.endswith(".")
    assert ad.split(".")[0] not in hata_sayfalari._WINDOWS_AYRILMIS


@pytest.mark.parametrize("host", KOTU_HOSTLAR)
def test_kotu_host_kok_disina_yazamaz(tmp_path, host):
    kok = tmp_path / "kok" / "hata_html"
    depo = SayfaDeposu(kok)
    yol = depo.sakla(host, f"<html>{host!r}</html>")
    assert yol is not None
    assert _kok_icinde(yol, kok)
    assert yol.parent.parent == kok.resolve()
    # Kökün dışında hiçbir şey oluşmadı.
    assert [d for d in tmp_path.rglob("*") if not _kok_icinde(d, kok)] == [
        tmp_path / "kok"]


def test_normal_host_oldugu_gibi_kalir():
    assert guvenli_host("www.Amazon.com.tr") == "www.amazon.com.tr"
    assert guvenli_host("hepsiburada.com") == "hepsiburada.com"


def test_ikinci_kilit_kok_disi_klasoru_reddeder(tmp_path, monkeypatch):
    kok = tmp_path / "kok"
    monkeypatch.setattr(hata_sayfalari, "guvenli_host", lambda h: "../dis")
    assert SayfaDeposu(kok).sakla("x", FIYATSIZ) is None
    assert not (tmp_path / "dis").exists()


# ─────────────── saklama hatası taramayı düşürmez ───────────────

class _Kayit:
    """Modülün `log`unun yerine: Alembic göç testleri `fileConfig` ile var
    olan logger'ları kapattığı için `caplog` tam koşuda kayıt görmüyor."""

    def __init__(self):
        self.satirlar: list[str] = []

    def _yaz(self, mesaj, *args, **_):
        self.satirlar.append(mesaj % args)

    info = warning = error = exception = debug = _yaz

    @property
    def metin(self) -> str:
        return "\n".join(self.satirlar)


def test_disk_hatasi_none_doner_ve_loglanir(tmp_path, monkeypatch):
    def dolu(self, veri):
        raise OSError(28, "No space left on device")
    kayit = _Kayit()
    monkeypatch.setattr(hata_sayfalari, "log", kayit)
    monkeypatch.setattr(Path, "write_bytes", dolu)
    assert SayfaDeposu(tmp_path).sakla("a.com", FIYATSIZ) is None
    assert "saklanamadı" in kayit.metin
    assert [d for d in tmp_path.rglob("*") if d.is_file()] == []   # .tmp kalmadı


def test_kok_yazilamazsa_tarama_surer(db_uretim, tmp_path):
    """Kök bir DOSYA: klasör açılamaz (izin yok/geçersiz yol ile aynı sınıf)."""
    db = db_uretim
    kok = tmp_path / "dosya"
    kok.write_text("klasör değil", encoding="utf-8")
    p, _ = _urun(db, "Karışık", _k("fiyatsiz.com"), _k("iyi.com"))
    c = Cekici({"https://fiyatsiz.com/urun": _ok(FIYATSIZ),
                "https://iyi.com/urun": _ok(urun_sayfasi("100"))})
    sonuc = Tarayici(db, c, HostThrottle(min_gap=0),
                     sayfa_deposu=SayfaDeposu(kok)).tur_calistir()
    assert sonuc.hatalar == []
    assert (sonuc.taranan_urun, sonuc.okunan_kaynak, sonuc.basarisiz_kaynak) == (1, 2, 1)
    db.refresh(p)
    assert p.guncel_fiyat == 100.0
    assert {d.sebep for d in db.query(OkumaDenemesi)} == {"fiyat-yok", "ok"}


def test_depo_istisna_firlatsa_bile_tarama_surer(db_uretim, monkeypatch):
    kayit = _Kayit()
    monkeypatch.setattr(worker, "log", kayit)

    class BozukDepo:
        def sakla(self, host, html):
            raise RuntimeError("beklenmedik")
    db = db_uretim
    p, _ = _urun(db, "Karışık", _k("fiyatsiz.com"), _k("iyi.com"))
    c = Cekici({"https://fiyatsiz.com/urun": _ok(FIYATSIZ),
                "https://iyi.com/urun": _ok(urun_sayfasi("100"))})
    sonuc = Tarayici(db, c, HostThrottle(min_gap=0),
                     sayfa_deposu=BozukDepo()).tur_calistir()
    assert sonuc.hatalar == []
    db.refresh(p)
    assert p.guncel_fiyat == 100.0
    assert "Hata sayfası saklanamadı" in kayit.metin


# ─────────────── ayarlar ───────────────

def test_varsayilan_depo_koku_ve_testte_kapali():
    assert hata_sayfalari.varsayilan_depo() is None       # conftest: ortam=test
    assert hata_sayfalari.varsayilan_depo("test") is None
    depo = hata_sayfalari.varsayilan_depo("gelistirme")   # yalnızca nesne; yazmaz
    assert depo.kok == Path(hata_sayfalari.__file__).resolve().parents[1] / "hata_html"


def test_saklama_koku_gitignore_da():
    kok = Path(__file__).resolve().parents[1]
    satirlar = (kok / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "hata_html/" in satirlar


# ─────────────── CLI: tara saklar ───────────────

def _cli(fabrika, capsys, *argv, cekici=None) -> tuple[int, str]:
    def ag_yok():
        raise AssertionError("bu komut çekici kurmamalı")
    kod = cli.main(list(argv), oturum_fabrikasi=fabrika,
                   cekici_fabrikasi=(lambda: cekici) if cekici else ag_yok)
    return kod, capsys.readouterr().out


def test_cli_tara_ayarlardaki_koke_saklar(motor, tmp_path, capsys, monkeypatch):
    fabrika = sessionmaker(bind=motor)
    kok = tmp_path / "hata_html"
    monkeypatch.setattr(hata_sayfalari, "varsayilan_depo", lambda: SayfaDeposu(kok))
    with fabrika() as db:
        _urun(db, "Fiyatsız", _k("fiyatsiz.com"))
    c = Cekici({"https://fiyatsiz.com/urun": _ok(FIYATSIZ)})
    kod, _ = _cli(fabrika, capsys, "tara", "--izleme", "1", "--json", cekici=c)
    assert kod == 0
    assert [d.relative_to(kok).as_posix() for d in _tum_dosyalar(kok)] == [
        f"fiyatsiz.com/{_sha1(FIYATSIZ)}.html"]


def _korpus(kok: Path) -> None:
    depo = SayfaDeposu(kok)
    depo.sakla("iyi.com", urun_sayfasi("1.234"))
    depo.sakla("fiyatsiz.com", FIYATSIZ)
    depo.sakla("captcha.com", CAPTCHA)
    depo.sakla("amazon.com.tr", urun_sayfasi("75"))          # kural dosyası var
    # `kaynak_dene --html-kaydet` biçimi de okunur; alt klasörde de.
    (kok / "eski").mkdir()
    (kok / "eski" / "eski.com-0123456789.html").write_text(
        urun_sayfasi("50"), encoding="utf-8")


def test_klasoru_incele_ayiklama_hattindan_gecirir(tmp_path):
    _korpus(tmp_path)
    sonuclar = {s.host: s for s in klasoru_incele(tmp_path)}
    assert set(sonuclar) == {"iyi.com", "fiyatsiz.com", "captcha.com",
                             "amazon.com.tr", "eski.com"}
    assert (sonuclar["iyi.com"].sonuc, sonuclar["iyi.com"].fiyat) == ("fiyat", 1234.0)
    assert sonuclar["fiyatsiz.com"].sonuc == "fiyat-yok"
    assert sonuclar["captcha.com"].sonuc == "engelli"
    assert sonuclar["eski.com"].fiyat == 50.0
    assert sonuclar["iyi.com"].dosya == f"iyi.com/{_sha1(urun_sayfasi('1.234'))}.html"
    assert sonuclar["amazon.com.tr"].kural_var
    assert not sonuclar["iyi.com"].kural_var


# ─────────────── kaynak_dene --incele <klasör>: ağsız ───────────────

def _betik(monkeypatch, capsys, *argv) -> tuple[int, str]:
    from tests.test_kaynak_dene import kd
    monkeypatch.setattr(sys, "argv", ["kaynak_dene.py", *argv])
    kod = kd.main()
    return kod, capsys.readouterr().out


def _ag_yasak(monkeypatch) -> None:
    import requests

    from keepmoney import cekici as cekici_mod
    from tests.test_kaynak_dene import kd

    def ag(*a, **k):
        raise AssertionError("--incele ağa ÇIKMAMALI")
    monkeypatch.setattr(requests.Session, "request", ag)
    monkeypatch.setattr(cekici_mod.HttpCekici, "cek", ag)
    monkeypatch.setattr(kd.HttpCekici, "cek", ag)
    monkeypatch.setattr(kd.RobotsKapisi, "izin_var_mi", ag)


def test_betik_incele_klasorlu_aga_cikmaz(tmp_path, monkeypatch, capsys):
    _ag_yasak(monkeypatch)
    _korpus(tmp_path)
    kod, cikti = _betik(monkeypatch, capsys, "--incele", str(tmp_path))
    assert kod == 1                                 # okunamayan sayfa var
    assert "5 sayfa" in cikti
    assert "OKUMA: 3/5" in cikti
    assert "engelli=1" in cikti and "fiyat-yok=1" in cikti
    for host in ("iyi.com", "fiyatsiz.com", "captcha.com", "amazon.com.tr",
                 "eski.com"):
        assert host in cikti
    assert "eski/eski.com-0123456789.html" in cikti


def test_betik_incele_kurali_bulunamayan_sayfayi_atlamaz_raporlar(
        tmp_path, monkeypatch, capsys):
    _ag_yasak(monkeypatch)
    (tmp_path / "adsiz.html").write_text(urun_sayfasi("10"), encoding="utf-8")
    SayfaDeposu(tmp_path).sakla("amazon.com.tr", urun_sayfasi("75"))
    kod, cikti = _betik(monkeypatch, capsys, "--incele", str(tmp_path))
    assert kod == 0
    satirlar = cikti.splitlines()
    adsiz = next(s for s in satirlar if s.lstrip().startswith("+ adsiz.html"))
    assert "10,00" in adsiz and "kural bulunamadı" in adsiz
    amazon = next(s for s in satirlar if s.lstrip().startswith("+ amazon.com.tr"))
    assert "kural bulunamadı" not in amazon


def test_betik_incele_klasor_dosyalara_yazmaz(tmp_path, monkeypatch, capsys):
    _korpus(tmp_path)
    once = {d: d.stat().st_mtime_ns for d in _tum_dosyalar(tmp_path)}
    _betik(monkeypatch, capsys, "--incele", str(tmp_path))
    assert {d: d.stat().st_mtime_ns for d in _tum_dosyalar(tmp_path)} == once


def test_betik_incele_bos_klasor(tmp_path, monkeypatch, capsys):
    kod, cikti = _betik(monkeypatch, capsys, "--incele", str(tmp_path))
    assert kod == 0 and "0 sayfa" in cikti


def test_betik_incele_tek_dosya_davranisi_degismez(tmp_path, monkeypatch, capsys):
    from tests.test_kaynak_dene import kd
    _ag_yasak(monkeypatch)
    dosya = tmp_path / "iyi.com-0123456789.html"
    dosya.write_text(urun_sayfasi("1.234"), encoding="utf-8")
    beklenen_kod = kd.incele(dosya)
    beklenen = capsys.readouterr().out
    kod, cikti = _betik(monkeypatch, capsys, "--incele", str(dosya))
    assert (kod, cikti) == (beklenen_kod, beklenen)
    assert "Güven zinciri" in cikti                  # ayrıntılı tek dosya çıktısı


# ─────────────── bağlar: budama kök dışına çıkmaz ───────────────

def _bag_kur(bag: Path, hedef: Path) -> None:
    """Windows'ta junction (yönetici istemez), diğerlerinde symlink."""
    try:
        if os.name == "nt":
            r = subprocess.run(["cmd", "/c", "mklink", "/J", str(bag), str(hedef)],
                               check=False, capture_output=True)
            if r.returncode != 0 or not bag.exists():
                pytest.skip(f"junction kurulamadı: {r.stderr!r}")
        else:
            bag.symlink_to(hedef, target_is_directory=True)
    except OSError as e:
        pytest.skip(f"bağ kurulamadı: {e}")


def test_budama_bagli_host_klasorundeki_kok_disi_dosyayi_silmez(tmp_path):
    kok = tmp_path / "kok"
    dis = tmp_path / "dis"
    kok.mkdir()
    dis.mkdir()
    dis_dosya = dis / f"{'a' * 40}.html"
    dis_dosya.write_text("dış", encoding="utf-8")
    t = time.time() - 10_000                  # en eski: budamanın ilk adayı
    os.utime(dis_dosya, (t, t))
    _bag_kur(kok / "bagli.com", dis)

    depo = SayfaDeposu(kok, toplam_azami_dosya=1)
    assert depo.dosyalar() == []              # bağın içi sayılmaz
    _yaz_eskit(depo, "b.com", _fiyatsiz(1), 5000)
    yeni = depo.sakla("c.com", _fiyatsiz(2))

    assert dis_dosya.exists()
    assert (kok / "bagli.com").exists()       # bağın kendisi de kalır
    assert depo.dosyalar() == [yeni]          # tavan gerçek dosyalarla tutuldu


def test_bagli_host_klasorune_yazilmaz(tmp_path):
    kok = tmp_path / "kok"
    dis = tmp_path / "dis"
    kok.mkdir()
    dis.mkdir()
    _bag_kur(kok / "bagli.com", dis)
    assert SayfaDeposu(kok).sakla("bagli.com", FIYATSIZ) is None
    assert list(dis.iterdir()) == []


def test_klasoru_incele_nokta_ile_host_klasorunden(tmp_path, monkeypatch):
    """`--incele .` host klasörünün içinden: host klasör adından bulunur."""
    yol = SayfaDeposu(tmp_path).sakla("amazon.com.tr", urun_sayfasi("75"))
    monkeypatch.chdir(yol.parent)
    (s,) = klasoru_incele(".")
    assert (s.host, s.kural_var, s.fiyat) == ("amazon.com.tr", True, 75.0)
    assert s.dosya == yol.name
