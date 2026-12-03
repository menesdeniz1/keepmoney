"""CLI düzeltmeleri (kod analizi 2026-12-03): eksi/sıfır tutar ve aralık dışı
kimlik. Bellek içi veritabanı, ağ yok."""
import json

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import cli
from keepmoney.models import User, Watch, WatchSet

URL = "https://magaza.com/urun-123"
EN_BUYUK = 2_147_483_647


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor)


@pytest.fixture
def db(fabrika):
    s = fabrika()
    yield s
    s.close()


@pytest.fixture
def hesap(db):
    u = User(email="a@x.com", password_hash="x")
    db.add(u)
    db.commit()
    return u


def calistir(fabrika, capsys, *argv):
    kod = cli.main(list(argv), oturum_fabrikasi=fabrika)
    c = capsys.readouterr()
    return kod, c.out, c.err


def izleme_ekle(fabrika, capsys, hedef=None):
    argv = ["ekle", URL, "--json"] + (["--hedef", str(hedef)] if hedef else [])
    kod, out, _ = calistir(fabrika, capsys, *argv)
    assert kod == 0
    return json.loads(out)["id"]


# ───────────── Madde 1: eksi / sıfır tutar ─────────────

# (komut parçaları; {id} izleme kimliği yerine geçer)
TUTAR_KOMUTLARI = [
    ("hedef-eksi", ["hedef", "{id}", "-45000"]),
    ("hedef-eksi-ondalik", ["hedef", "{id}", "-45.000,50"]),
    ("hedef-sifir", ["hedef", "{id}", "0"]),
    ("hedef-sifir-kurus", ["hedef", "{id}", "0,00"]),
    ("aldim-eksi", ["aldim", "{id}", "-500"]),
    ("aldim-sifir", ["aldim", "{id}", "0"]),
    ("ekle-hedef-eksi", ["ekle", URL, "--hedef", "-500"]),
    ("ekle-hedef-sifir", ["ekle", URL, "--hedef", "0"]),
    ("set-butce-eksi", ["set-olustur", "Kurulum", "--butce", "-9000"]),
    ("set-butce-sifir", ["set-olustur", "Kurulum", "--butce", "0"]),
]


def _argv(sablon, wid):
    return [a.replace("{id}", str(wid)) for a in sablon]


@pytest.mark.parametrize("ad, sablon", TUTAR_KOMUTLARI, ids=[t[0] for t in TUTAR_KOMUTLARI])
def test_eksi_ya_da_sifir_tutar_acik_hatayla_reddedilir(
        fabrika, db, hesap, capsys, ad, sablon):
    wid = izleme_ekle(fabrika, capsys, hedef=1000)
    kod, out, err = calistir(fabrika, capsys, *_argv(sablon, wid))

    # argparse kullanım hatasıyla aynı çıkış kodu; stdout boş, mesaj stderr'de.
    assert kod == 2
    assert out == ""
    assert err.startswith("Hata: ")
    assert "sıfırdan büyük" in err

    # Hiçbir şey değişmedi.
    db.expire_all()
    w = db.query(Watch).filter(Watch.id == wid).one()
    assert w.hedef_fiyat == 1000
    assert not w.kilitli
    assert db.query(Watch).count() == 1
    assert db.query(WatchSet).count() == 0


@pytest.mark.parametrize("ad, sablon", TUTAR_KOMUTLARI, ids=[t[0] for t in TUTAR_KOMUTLARI])
def test_eksi_ya_da_sifir_tutar_json_hata_doner(
        fabrika, db, hesap, capsys, ad, sablon):
    wid = izleme_ekle(fabrika, capsys, hedef=1000)
    kod, out, err = calistir(fabrika, capsys, *_argv(sablon, wid), "--json")

    assert kod == 2
    assert err == ""
    veri = json.loads(out)                      # stdout tek geçerli JSON belgesi
    assert list(veri) == ["hata"]
    assert "sıfırdan büyük" in veri["hata"]


def test_eksi_tutar_mesaji_degeri_ve_ornegi_gosterir(fabrika, db, hesap, capsys):
    wid = izleme_ekle(fabrika, capsys)
    _, _, err = calistir(fabrika, capsys, "hedef", str(wid), "-45000")
    assert "'-45000'" in err and "'yok'" in err


@pytest.mark.parametrize("isaret", ["−", "–"])    # Unicode eksi, en tire
def test_unicode_eksi_isareti_de_reddedilir(fabrika, db, hesap, capsys, isaret):
    wid = izleme_ekle(fabrika, capsys)
    kod, _, err = calistir(fabrika, capsys, "hedef", str(wid), f"{isaret}500")
    assert kod == 2 and "sıfırdan büyük" in err


def test_yok_degeri_korunur(fabrika, db, hesap, capsys):
    wid = izleme_ekle(fabrika, capsys, hedef=1000)
    kod, out, _ = calistir(fabrika, capsys, "hedef", str(wid), "yok", "--json")
    assert kod == 0 and json.loads(out)["hedef_fiyat"] is None
    kod, out, _ = calistir(fabrika, capsys, "hedef", str(wid), " YOK ", "--json")
    assert kod == 0 and json.loads(out)["hedef_fiyat"] is None


def test_gecerli_pozitif_tutarlar_calismaya_devam_eder(fabrika, db, hesap, capsys):
    wid = izleme_ekle(fabrika, capsys)
    kod, out, _ = calistir(fabrika, capsys, "hedef", str(wid), "45.000,50", "--json")
    assert kod == 0 and json.loads(out)["hedef_fiyat"] == 45000.5

    kod, out, _ = calistir(fabrika, capsys, "set-olustur", "Kurulum",
                           "--butce", "60.000", "--json")
    assert kod == 0 and json.loads(out)["hedef_butce"] == 60000.0

    kod, out, _ = calistir(fabrika, capsys, "aldim", str(wid), "1.250", "--json")
    assert kod == 0 and json.loads(out)["kilitli_fiyat"] == 1250.0


def test_anlasilmayan_tutar_eski_cikis_kodlariyla(fabrika, db, hesap, capsys):
    """Eksi/sıfır dışındaki anlaşılmayan metin davranışı DEĞİŞMEDİ: konumsal
    argümanda çıkış 1, `--hedef`/`--butce` seçeneğinde (argparse eskiden 2
    veriyordu) çıkış 2."""
    wid = izleme_ekle(fabrika, capsys)
    kod, out, err = calistir(fabrika, capsys, "aldim", str(wid), "bedava")
    assert (kod, out) == (1, "") and "Fiyat anlaşılamadı" in err
    kod, _, err = calistir(fabrika, capsys, "ekle", URL, "--hedef", "bedava")
    assert kod == 2 and "Fiyat anlaşılamadı" in err


# ───────────── Madde 2: kimlik aralığı ─────────────

KIMLIK_KOMUTLARI = [
    ("detay-dev", ["detay", "99999999999999999999"]),
    ("detay-sifir", ["detay", "0"]),
    ("detay-eksi", ["detay", "-5"]),
    ("detay-sinir-ustu", ["detay", str(EN_BUYUK + 1)]),
    ("sil", ["sil", "99999999999999999999", "--evet"]),
    ("hedef", ["hedef", "99999999999999999999", "100"]),
    ("aldim", ["aldim", "99999999999999999999"]),
    ("duraklat", ["duraklat", "1", str(EN_BUYUK + 1)]),
    ("kaynak-onayla", ["kaynak-onayla", "1", "--kaynak", "0"]),
    ("karsilastir", ["karsilastir", "0"]),
    ("set-ekle", ["set-ekle", "1", str(EN_BUYUK + 1)]),
    ("set-cikar", ["set-cikar", str(EN_BUYUK + 1), "1"]),
    ("set-sil", ["set-sil", "99999999999999999999", "--evet"]),
    ("set-olustur-izleme", ["set-olustur", "x", "--izleme", "0"]),
    ("tara-izleme", ["tara", "--izleme", "99999999999999999999"]),
    ("tara-set", ["tara", "--set", str(EN_BUYUK + 1)]),
]


@pytest.mark.parametrize("ad, argv", KIMLIK_KOMUTLARI, ids=[t[0] for t in KIMLIK_KOMUTLARI])
def test_aralik_disi_kimlik_temiz_hata_verir(fabrika, db, hesap, capsys, ad, argv):
    # Eskiden `OverflowError` traceback'i (çıkış kodu yerine istisna) verirdi.
    kod, out, err = calistir(fabrika, capsys, *argv)
    assert kod == 2
    assert out == ""
    assert err.startswith("Hata: Kimlik 1 ile 2147483647 arasında olmalı")


@pytest.mark.parametrize("ad, argv", KIMLIK_KOMUTLARI, ids=[t[0] for t in KIMLIK_KOMUTLARI])
def test_aralik_disi_kimlik_json_hata_doner(fabrika, db, hesap, capsys, ad, argv):
    kod, out, err = calistir(fabrika, capsys, *argv, "--json")
    assert kod == 2 and err == ""
    assert "Kimlik 1 ile 2147483647 arasında olmalı" in json.loads(out)["hata"]


def test_en_buyuk_gecerli_kimlik_cokmez_olmayan_izleme_olarak_doner(
        fabrika, db, hesap, capsys):
    """Sınırın İÇİ: doğrulamadan geçer, sorgu taşmaz; olmayan izleme → çıkış 1."""
    kod, out, _ = calistir(fabrika, capsys, "detay", str(EN_BUYUK), "--json")
    assert kod == 1 and "hata" in json.loads(out)
    kod, _, _ = calistir(fabrika, capsys, "detay", "1", "--json")
    assert kod == 1                                  # alt sınır da geçerli


def test_kimlik_hatasi_veritabanina_dokunmadan_doner(fabrika, db, hesap, capsys,
                                                       monkeypatch):
    """Doğrulama oturum açılmadan ve yedek alınmadan önce yapılır."""
    def patlat():
        raise AssertionError("oturum açılmamalıydı")

    kod = cli.main(["sil", "99999999999999999999", "--evet"],
                   oturum_fabrikasi=patlat)
    capsys.readouterr()
    assert kod == 2


# ───────────── Madde 10: tara sırasında silinen ürün ─────────────

@pytest.mark.parametrize("json_mi", [True, False])
def test_tara_set_silinen_urunu_atlar_kalanlari_tarar(fabrika, db, hesap, capsys,
                                                      monkeypatch, json_mi):
    """`tara --set` ürünleri seçtikten sonra başka bir süreç birini silerse
    `urun.id` okuması `ObjectDeletedError` fırlatırdı (komut çöküyordu)."""
    from sqlalchemy import delete

    from keepmoney import uyari_uretimi, worker
    from keepmoney.models import PriceReading, Product, Source, Watch
    from tests.test_cli import KapanirSahteCekici, _set_kur, _taranabilir
    from tests.test_worker import urun_sayfasi

    diger = "https://diger-magaza.com/urun"
    silinecek = _taranabilir(db, hesap)
    kalan = _taranabilir(db, hesap, url=diger, host="diger-magaza.com")
    s = _set_kur(db, hesap, silinecek, kalan)
    silinecek_urun_id, silinecek_izleme_id = silinecek.product_id, silinecek.id

    asil_tarayici = worker.Tarayici

    class SilenTarayici(asil_tarayici):
        """Seçim bittikten, tarama başlamadan ÖNCE başka süreç ürünü siler."""

        def __init__(self, oturum, *a, **kw):
            super().__init__(oturum, *a, **kw)
            # Yabancı anahtarlar AÇIK, gerçek silme sırası (izleme → okuma →
            # kaynak → ürün). `PRAGMA foreign_keys=OFF` SQLite'a özgüydü;
            # PostgreSQL işinde sözdizimi hatası veriyordu.
            baska = fabrika()
            baska.execute(delete(Watch).where(
                Watch.product_id == silinecek_urun_id))
            baska.execute(delete(PriceReading).where(
                PriceReading.product_id == silinecek_urun_id))
            baska.execute(delete(Source).where(
                Source.product_id == silinecek_urun_id))
            baska.execute(delete(Product).where(Product.id == silinecek_urun_id))
            baska.commit()
            baska.close()
            oturum.expire_all()          # bellekteki nesne artık bayat

    monkeypatch.setattr(worker, "Tarayici", SilenTarayici)
    monkeypatch.setattr(uyari_uretimi, "sessiz_saat_mi", lambda *a, **k: False)
    cekici = KapanirSahteCekici({diger: urun_sayfasi("100")})

    kod = cli.main(["tara", "--set", str(s.id)] + (["--json"] if json_mi else []),
                   oturum_fabrikasi=fabrika, cekici_fabrikasi=lambda: cekici)
    c = capsys.readouterr()

    assert kod == 0                                        # çökmedi
    assert cekici.cagrilar == [diger]                      # kalan ürün tarandı
    assert cekici.kapandi
    if json_mi:
        veri = json.loads(c.out)
        assert veri["taranan_urun"] == 1
        assert veri["silinen"] == [{"urun_id": silinecek_urun_id,
                                    "izleme_idler": [silinecek_izleme_id]}]
    else:
        assert "Silinmiş, atlandı" in c.out
        assert f"ürün {silinecek_urun_id} (izleme {silinecek_izleme_id})" in c.out


def test_tara_silinen_yoksa_json_alani_bos_liste(fabrika, db, hesap, capsys):
    from tests.test_cli import KapanirSahteCekici, _taranabilir
    from tests.test_worker import urun_sayfasi

    w = _taranabilir(db, hesap)
    cekici = KapanirSahteCekici({URL: urun_sayfasi("100")})
    kod = cli.main(["tara", "--izleme", str(w.id), "--json"],
                   oturum_fabrikasi=fabrika, cekici_fabrikasi=lambda: cekici)
    assert kod == 0
    assert json.loads(capsys.readouterr().out)["silinen"] == []
