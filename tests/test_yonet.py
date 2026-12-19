"""Yönetim CLI'ı (keepmoney/yonet.py).

Bellek içi test veritabanında koşar (conftest `motor`); canlı veriye dokunmaz.
Süreç yoklaması (PID kaydı, launchd, /saglik) her testte sahtelenir — testin
sonucu makinede o an ne çalıştığına bağlı olmasın.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from keepmoney import analiz, yonet
from keepmoney.models import Alert, PriceReading, Product, Source, User, Watch
from keepmoney.zaman import utc_simdi

SAHTE_SURECLER = {"calisan": {"api": {"pid": 11, "kaynak": "launchd"}},
                  "eksik": ["tarayici"], "api_cevap_veriyor": True}


@pytest.fixture
def fabrika(motor):
    return sessionmaker(bind=motor, autocommit=False, autoflush=False)


@pytest.fixture
def calistir(fabrika, capsys):
    """CLI'ı çağırır → (çıkış kodu, stdout, stderr)."""
    def _calistir(*argv: str):
        rc = yonet.main(list(argv), oturum_fabrikasi=fabrika,
                        surec_yoklayici=lambda: SAHTE_SURECLER)
        out, err = capsys.readouterr()
        return rc, out, err
    return _calistir


def _json(calistir, *argv: str):
    rc, out, err = calistir(*argv, "--json")
    assert rc == 0, (out, err)
    return json.loads(out)


def _hesap(db, eposta="ben@ornek.com", **alanlar) -> User:
    k = User(email=eposta, password_hash="x", **alanlar)
    db.add(k)
    db.flush()
    return k


def _urun(db, k: User, ad="MSI Monitör", fiyat=37999.0, hedef=35000.0,
          durum="OK", host="akakce.com", son_kontrol=None) -> Watch:
    simdi = utc_simdi()
    u = Product(ad=ad, ad_gecici=False, guncel_fiyat=fiyat, guncel_satici="Akakçe",
                son_kontrol=son_kontrol or simdi, izleyen_sayisi=1,
                sonraki_kontrol=simdi + timedelta(minutes=30))
    db.add(u)
    db.flush()
    db.add(Source(product_id=u.id, url=f"https://{host}/{u.id}", host=host,
                  durum=durum, son_fiyat=fiyat))
    w = Watch(user_id=k.id, product_id=u.id, hedef_fiyat=hedef)
    db.add(w)
    db.flush()
    return w


# ─────────────────────────── hesap seçimi ───────────────────────────


def test_hesap_yoksa_anlamli_hata(calistir):
    rc, _, err = calistir("durum", "--surecsiz")
    assert rc == 2
    assert "kayıt ol" in err


def test_tek_hesap_kendiliginden_bulunur(fabrika, calistir):
    with fabrika() as db:
        _urun(db, _hesap(db))
        db.commit()
    v = _json(calistir, "durum", "--surecsiz")
    assert v["hesap"]["eposta"] == "ben@ornek.com"
    assert len(v["izlemeler"]) == 1


def test_cok_hesapta_eposta_istenir(fabrika, calistir):
    with fabrika() as db:
        _urun(db, _hesap(db, "a@ornek.com"), ad="A ürünü")
        _urun(db, _hesap(db, "b@ornek.com"), ad="B ürünü")
        db.commit()
    rc, out, _ = calistir("durum", "--surecsiz", "--json")
    assert rc == 2
    assert "--eposta" in json.loads(out)["hata"]

    v = _json(calistir, "durum", "--surecsiz", "--eposta", "B@ornek.com ")
    assert [o["ad"] for o in v["izlemeler"]] == ["B ürünü"]


# ─────────────────────────── durum ───────────────────────────


def test_durum_hedefe_uzaklik_ve_sinyal(fabrika, calistir):
    with fabrika() as db:
        w = _urun(db, _hesap(db, telegram_chat_id="123"), fiyat=40000, hedef=36000)
        w.product.sinyal, w.product.yuzdelik = "ucuz", 70
        db.commit()
    o = _json(calistir, "durum", "--surecsiz")["izlemeler"][0]
    assert o["hedefe_kalan"] == 4000
    assert o["hedefe_kalan_yuzde"] == 10.0
    assert o["hedefte"] is False
    assert o["sinyal"] == "ucuz"
    assert o["bayat"] is False


def test_durum_okunamayan_bayat_ve_surecler(fabrika, calistir):
    with fabrika() as db:
        k = _hesap(db)
        _urun(db, k, ad="Engelli ürün", durum="ENGELLI", host="hepsiburada.com",
              son_kontrol=utc_simdi() - timedelta(hours=30))
        _urun(db, k, ad="Sağlam ürün")
        db.commit()
    v = _json(calistir, "durum")
    assert [o["host"] for o in v["okunamayanlar"]] == ["hepsiburada.com"]
    assert v["tarama"]["bayat_izleme"] == 1
    assert v["surecler"]["eksik"] == ["tarayici"]
    assert v["hesap"]["telegram_bagli"] is False

    rc, metin, _ = calistir("durum")
    assert rc == 0
    assert "ÇALIŞMIYOR: tarayici" in metin
    assert "hepsiburada.com: ENGELLI" in metin
    assert "BAYAT" in metin
    assert "BAĞLI DEĞİL" in metin


def test_durum_metni_hedefteyi_gosterir(fabrika, calistir):
    with fabrika() as db:
        _urun(db, _hesap(db), fiyat=34000, hedef=35000)
        db.commit()
    rc, metin, _ = calistir("durum", "--surecsiz")
    assert rc == 0
    assert "HEDEFTE" in metin
    assert "Süreçler" not in metin           # --surecsiz yoklamaz


def test_durum_baskasinin_izlemesini_gostermez(fabrika, calistir):
    with fabrika() as db:
        _urun(db, _hesap(db, "a@ornek.com"), ad="Benim")
        _urun(db, _hesap(db, "b@ornek.com"), ad="Onun")
        db.commit()
    v = _json(calistir, "durum", "--surecsiz", "--eposta", "a@ornek.com")
    assert [o["ad"] for o in v["izlemeler"]] == ["Benim"]


# ─────────────────────────── yazan komutlar ───────────────────────────


def test_ekle_servis_kurallarini_uygular(fabrika, calistir):
    with fabrika() as db:
        _hesap(db)
        db.commit()
    v = _json(calistir, "ekle",
              "https://www.akakce.com/monitor/en-ucuz-x-fiyati,1.html?utm_source=a",
              "--hedef", "30.000")
    assert v["hedef_fiyat"] == 30000
    with fabrika() as db:
        w = db.get(Watch, v["izleme_id"])
        # Kanonikleştirme servis katmanından geldi: www ve utm atıldı.
        assert w.product.sources[0].url == "https://akakce.com/monitor/en-ucuz-x-fiyati,1.html"
        assert w.product.sonraki_kontrol is None          # ilk turda taransın
        assert w.product.izleyen_sayisi == 1

    rc, out, _ = calistir("ekle", "https://akakce.com/monitor/en-ucuz-x-fiyati,1.html",
                          "--json")
    assert rc == 2
    assert "zaten izliyorsun" in json.loads(out)["hata"]


def test_ekle_ic_ag_adresini_reddeder(fabrika, calistir):
    with fabrika() as db:
        _hesap(db)
        db.commit()
    rc, _, err = calistir("ekle", "http://127.0.0.1:8000/x")
    assert rc == 2
    assert "izlenemez" in err


def test_ekle_anlasilmayan_fiyat_argparse_hatasi(calistir):
    with pytest.raises(SystemExit):
        calistir("ekle", "https://akakce.com/x", "--hedef", "otuz")


def test_hedef_degisince_bildirim_durumu_sifirlanir(fabrika, calistir):
    with fabrika() as db:
        w = _urun(db, _hesap(db))
        w.son_bildirim_ts, w.son_bildirim_fiyat = utc_simdi(), 36000
        db.commit()
        wid = w.id
    v = _json(calistir, "hedef", "msi", "33.500")
    assert (v["eski_hedef"], v["hedef_fiyat"]) == (35000, 33500)
    with fabrika() as db:
        w = db.get(Watch, wid)
        assert w.hedef_fiyat == 33500
        assert w.son_bildirim_ts is None                  # servis kuralı

    v = _json(calistir, "hedef", str(wid), "sil")
    assert v["hedef_fiyat"] is None


def test_cikar_izlemeyi_siler_gecmisi_korur(fabrika, calistir):
    with fabrika() as db:
        w = _urun(db, _hesap(db), ad="Karr Office Masa")
        db.add(PriceReading(source_id=w.product.sources[0].id, product_id=w.product_id,
                            fiyat=18499))
        db.commit()
        urun_id = w.product_id
    rc, metin, _ = calistir("cikar", "karr")
    assert rc == 0 and "Çıkarıldı" in metin
    with fabrika() as db:
        assert db.query(Watch).count() == 0
        u = db.get(Product, urun_id)
        assert u is not None and u.izleyen_sayisi == 0
        assert db.query(PriceReading).count() == 1


def test_ad_parcasi_belirsizse_numara_ister(fabrika, calistir):
    with fabrika() as db:
        k = _hesap(db)
        _urun(db, k, ad="MSI Monitör 27")
        _urun(db, k, ad="MSI Monitör 32")
        db.commit()
    rc, _, err = calistir("cikar", "MSI")
    assert rc == 2
    assert "birden çok" in err
    with fabrika() as db:
        assert db.query(Watch).count() == 2


def test_turkce_harf_katlamasi():
    assert "msi" in yonet._tr_kucuk("MSI MPG")
    assert yonet._tr_kucuk("IŞIK İnce") == "işik ince"


def test_baskasinin_izlemesi_numarayla_secilemez(fabrika, calistir):
    with fabrika() as db:
        _hesap(db, "a@ornek.com")
        w = _urun(db, _hesap(db, "b@ornek.com"))
        db.commit()
        wid = w.id
    rc, _, err = calistir("cikar", str(wid), "--eposta", "a@ornek.com")
    assert "yok" in err
    assert rc == 2
    with fabrika() as db:
        assert db.get(Watch, wid) is not None


# ─────────────────────────── geçmiş ───────────────────────────


def _gecmisli_urun(fabrika, gun: int) -> int:
    with fabrika() as db:
        w = _urun(db, _hesap(db), fiyat=30000, hedef=29000)
        kaynak = w.product.sources[0].id
        simdi = utc_simdi()
        for i in range(gun):
            ts = simdi - timedelta(days=gun - 1 - i)
            # Gün içinde iki okuma: günlük seri EN DÜŞÜĞÜ almalı.
            db.add(PriceReading(source_id=kaynak, product_id=w.product_id,
                                fiyat=31000 + i * 100, ts=ts))
            db.add(PriceReading(source_id=kaynak, product_id=w.product_id,
                                fiyat=30000 + i * 100, ts=ts - timedelta(minutes=5)))
        db.add(PriceReading(source_id=kaynak, product_id=w.product_id, fiyat=None,
                            stokta_var=False, ts=simdi - timedelta(days=gun + 3)))
        db.commit()
        return w.id


def test_gecmis_gunluk_seri_ozet_ve_baglam(fabrika, calistir):
    wid = _gecmisli_urun(fabrika, gun=analiz.MIN_GUN + 3)
    v = _json(calistir, "gecmis", str(wid))
    gunluk = [g for g in v["gunluk"] if g["fiyat"] is not None]
    assert len(gunluk) >= analiz.MIN_GUN + 2       # TR gün sınırı bir gün kaydırabilir
    assert gunluk[0]["fiyat"] == 30000
    assert v["ozet"]["en_dusuk"] == 30000
    assert v["ozet"]["degisim_yuzde"] > 0
    assert v["baglam"] is not None and v["baglam"]["yorum"]
    assert "okumalar" not in v


def test_gecmis_pencere_ve_ham_okumalar(fabrika, calistir):
    wid = _gecmisli_urun(fabrika, gun=10)
    v = _json(calistir, "gecmis", str(wid), "--gun", "3", "--ham")
    assert len(v["gunluk"]) <= 4
    assert all(r["stokta"] for r in v["okumalar"])           # stoksuz satır pencere dışı
    assert len(v["okumalar"]) <= 8

    v = _json(calistir, "gecmis", str(wid), "--gun", "30", "--ham")
    assert any(r["stokta"] is False for r in v["okumalar"])
    assert v["okumalar"] == sorted(v["okumalar"], key=lambda r: r["ts"])

    rc, metin, _ = calistir("gecmis", str(wid), "--gun", "30")
    assert rc == 0 and "stokta yok" in metin and "Yorum:" in metin


def test_gecmis_gun_en_az_bir(fabrika, calistir):
    wid = _gecmisli_urun(fabrika, gun=2)
    rc, _, err = calistir("gecmis", str(wid), "--gun", "0")
    assert rc == 2 and "--gun" in err


# ─────────────────────────── uyarılar ───────────────────────────


def test_uyarilar_telegram_durumu_ve_sahiplik(fabrika, calistir):
    with fabrika() as db:
        k = _hesap(db, "a@ornek.com")
        w = _urun(db, k)
        baska = _hesap(db, "b@ornek.com")
        db.add_all([
            Alert(user_id=k.id, watch_id=w.id, tur="HEDEF", baslik="Hedefte",
                  mesaj="35.000", telegram_gonderildi=True),
            Alert(user_id=k.id, watch_id=w.id, tur="DIP", baslik="Dip",
                  mesaj="dip", telegram_gonderildi=False),
            Alert(user_id=baska.id, tur="HEDEF", baslik="Başkasının", mesaj="x"),
        ])
        db.commit()
    v = _json(calistir, "uyarilar", "--eposta", "a@ornek.com")
    assert {a["baslik"]: a["telegram_gonderildi"] for a in v} == {"Hedefte": True, "Dip": False}

    v = _json(calistir, "uyarilar", "--eposta", "a@ornek.com", "--tur", "DIP")
    assert [a["tur"] for a in v] == ["DIP"]

    rc, metin, _ = calistir("uyarilar", "--eposta", "a@ornek.com", "--izleme", "msi")
    assert rc == 0 and "Telegram ✓" in metin and "Telegram ✗" in metin


# ─────────────────────────── güvenlik / ortam ───────────────────────────


def test_veritabani_dosyasi_yoksa_yaratmaz(tmp_path, monkeypatch, capsys):
    yol = tmp_path / "yok.sqlite"

    class SahteAyarlar:
        veritabani_url = f"sqlite:///{yol}"

    monkeypatch.setattr(yonet, "ayarlar", lambda: SahteAyarlar)
    assert yonet.main(["durum", "--surecsiz"]) == 1
    assert "Veritabanı yok" in capsys.readouterr().err
    assert not yol.exists()


def test_okuyan_komutlar_yazmaz(fabrika, calistir, motor):
    """durum/gecmis/uyarilar veritabanında hiçbir satırı değiştirmemeli."""
    wid = _gecmisli_urun(fabrika, gun=6)
    from sqlalchemy import event

    yazilar: list[str] = []

    @event.listens_for(motor, "before_cursor_execute")
    def _izle(conn, cursor, sql, *_):
        if sql.lstrip().split()[0].upper() in ("INSERT", "UPDATE", "DELETE"):
            yazilar.append(sql)

    try:
        for argv in (["durum"], ["gecmis", str(wid), "--ham"], ["uyarilar"]):
            assert calistir(*argv)[0] == 0
    finally:
        event.remove(motor, "before_cursor_execute", _izle)
    assert yazilar == []


def test_launchd_listesi_ayristirilir(monkeypatch):
    cikti = ("PID\tStatus\tLabel\n"
             "412\t0\tcom.keepmoney.api\n"
             "-\t78\tcom.keepmoney.bot\n"
             "99\t0\tcom.apple.Finder\n")

    class Sonuc:
        stdout = cikti

    monkeypatch.setattr(yonet.shutil, "which", lambda _: "/bin/launchctl")
    monkeypatch.setattr(yonet.subprocess, "run", lambda *a, **k: Sonuc)
    assert yonet._launchd_isleri() == {"api": 412, "bot": None}
