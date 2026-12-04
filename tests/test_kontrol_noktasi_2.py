"""Kontrol noktası 2 — yüzde görünen sayının tek kaynağı (Yol Haritası 2, §6).

Arayüzün kendi taşıdığı iki sunucu kuralı kopyası sunucu alanına bağlandı:

- "N günden eski" eşiği: `/api/sistem/ozet.fiyat_eski_gun` (panel tazelik
  satırı) ve izleme yanıtındaki hazır metin `eski_fiyat_aciklamasi` (kart,
  tablo ve detayda "fiyat eski" rozetinin title'ı). Sayı
  `urun.FIYAT_ESKI_GUN`dan.
- Grafiğin "ilk taramalar sürüyor" iddiası: `/api/sistem/ozet.
  tarayici_calisiyor` (`tarama.tarayici_durumu`, nabız). Okunamazsa None,
  uç düşmez.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import event

from keepmoney.servisler import tarama as tarama_svc
from keepmoney.servisler import urun as urun_svc
from keepmoney.zaman import utc_simdi
from tests.test_api import _fiyat_yasi_kur, db, istemci, kayit_ol, oturum_fabrikasi  # noqa: F401


def _select_sayisi(db, istemci, yol: str, basliklar: dict) -> int:  # noqa: F811
    sorgular: list[str] = []
    motor = db.get_bind()

    def yakala(conn, cursor, ifade, *a, **kw):
        if ifade.lstrip().upper().startswith("SELECT"):
            sorgular.append(ifade)

    event.listen(motor, "before_cursor_execute", yakala)
    try:
        assert istemci.get(yol, headers=basliklar).status_code == 200
    finally:
        event.remove(motor, "before_cursor_execute", yakala)
    return len(sorgular)


# ── "N günden eski" eşiği ─────────────────────────────────────────

def test_sistem_ozeti_fiyat_eski_gun_sunucu_sabitinden(istemci, monkeypatch):  # noqa: F811
    b = kayit_ol(istemci)
    assert istemci.get("/api/sistem/ozet", headers=b).json()["fiyat_eski_gun"] == 7
    monkeypatch.setattr(urun_svc, "FIYAT_ESKI_GUN", 9)
    assert istemci.get("/api/sistem/ozet", headers=b).json()["fiyat_eski_gun"] == 9


def test_eski_fiyat_aciklamasi_liste_ve_detayda(istemci, db):  # noqa: F811
    """Fiyatı eski, hedefin altında → açıklama dolu (eşik sayısıyla), liste
    ve detay aynı metin; taze ve hedefte → None."""
    b = kayit_ol(istemci)
    simdi = utc_simdi()
    eski = _fiyat_yasi_kur(istemci, db, b, "eski",
                           okumalar=[(1000.0, simdi - timedelta(days=10))],
                           son_kontrol=simdi)
    taze = _fiyat_yasi_kur(istemci, db, b, "taze",
                           okumalar=[(1000.0, simdi - timedelta(hours=1))],
                           son_kontrol=simdi)
    for i in (eski, taze):
        assert istemci.patch(f"/api/izlemeler/{i}", headers=b,
                             json={"hedef_fiyat": 1200}).status_code == 200

    beklenen = "Fiyat 7 günden eski: hedefin altında görünse de hedefte sayılmadı"
    liste = {r["id"]: r for r in istemci.get("/api/izlemeler", headers=b).json()}
    assert liste[eski]["eski_fiyatla_hedef_alti"] is True
    assert liste[eski]["eski_fiyat_aciklamasi"] == beklenen
    assert liste[taze]["hedefte"] is True
    assert liste[taze]["eski_fiyat_aciklamasi"] is None

    detay = istemci.get(f"/api/izlemeler/{eski}", headers=b).json()
    assert detay["eski_fiyat_aciklamasi"] == beklenen
    assert istemci.get(f"/api/izlemeler/{taze}",
                       headers=b).json()["eski_fiyat_aciklamasi"] is None


def test_eski_fiyat_aciklamasi_esigi_sunucu_sabitinden(istemci, db, monkeypatch):  # noqa: F811
    """Sabit değişirse metin de değişir: sayı tek yerde."""
    b = kayit_ol(istemci)
    simdi = utc_simdi()
    i = _fiyat_yasi_kur(istemci, db, b, "eski",
                        okumalar=[(1000.0, simdi - timedelta(days=10))],
                        son_kontrol=simdi)
    istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"hedef_fiyat": 1200})
    monkeypatch.setattr(urun_svc, "FIYAT_ESKI_GUN", 9)
    detay = istemci.get(f"/api/izlemeler/{i}", headers=b).json()
    assert detay["eski_fiyat_aciklamasi"].startswith("Fiyat 9 günden eski")


def test_eski_fiyat_aciklamasi_liste_sorgu_sayisini_artirmaz(istemci, db):  # noqa: F811
    """Alan bellekte üretilir: liste ucunun SELECT sayısı mevcut üst sınırda
    (`test_fiyat_yasi_liste_sorgu_sayisi_urun_sayisindan_bagimsiz`: ≤ 5)."""
    b = kayit_ol(istemci)
    simdi = utc_simdi()
    for n in range(3):
        i = _fiyat_yasi_kur(istemci, db, b, f"e-{n}",
                            okumalar=[(1000.0, simdi - timedelta(days=10))],
                            son_kontrol=simdi)
        istemci.patch(f"/api/izlemeler/{i}", headers=b, json={"hedef_fiyat": 1200})
    assert _select_sayisi(db, istemci, "/api/izlemeler", b) <= 5


# ── Tarayıcı çalışıyor mu ─────────────────────────────────────────

def test_sistem_ozeti_tarayici_calisiyor_nabizla(istemci, db):  # noqa: F811
    b = kayit_ol(istemci)
    # Hiç nabız yok → çalışmıyor.
    assert istemci.get("/api/sistem/ozet", headers=b).json()["tarayici_calisiyor"] is False
    # Eski nabız → çalışmıyor.
    tarama_svc.nabiz_birak(db, simdi=utc_simdi() - timedelta(hours=2))
    assert istemci.get("/api/sistem/ozet", headers=b).json()["tarayici_calisiyor"] is False
    # Taze nabız → çalışıyor.
    tarama_svc.nabiz_birak(db, simdi=utc_simdi())
    assert istemci.get("/api/sistem/ozet", headers=b).json()["tarayici_calisiyor"] is True


def test_sistem_ozeti_tarayici_durumu_okunamazsa_dusmez(istemci, monkeypatch):  # noqa: F811
    """`tarayici_durumu` patlarsa uç 200 döner, alan None ("bilinmiyor"),
    diğer alanlar yerinde; hata loglanır."""
    b = kayit_ol(istemci)

    def patla(*_a, **_k):
        raise RuntimeError("no such table: tarama_turlari")

    from keepmoney.servisler import ozet as ozet_svc
    loglar: list[str] = []
    # caplog değil: başka testlerin kaydedici yapılandırması yakalamayı
    # kapatabiliyor; servisin kaydedicisi doğrudan izlenir.
    monkeypatch.setattr(ozet_svc.log, "exception",
                        lambda mesaj, *a, **k: loglar.append(mesaj))
    monkeypatch.setattr(tarama_svc, "tarayici_durumu", patla)
    y = istemci.get("/api/sistem/ozet", headers=b)
    assert y.status_code == 200
    veri = y.json()
    assert veri["tarayici_calisiyor"] is None
    assert veri["fiyat_eski_gun"] == 7
    assert veri["hesap"]["izlenen"] == 0
    assert any("Tarayıcı durumu okunamadı" in m for m in loglar)


def test_sistem_ozeti_sorgu_sayisi(istemci, db, monkeypatch):  # noqa: F811
    """Tarayıcı durumu özet ucuna tam iki SELECT ekler (son nabız + son tur);
    `fiyat_eski_gun` sorgusuz. Sayı izleme sayısından bağımsız."""
    b = kayit_ol(istemci)
    simdi = utc_simdi()
    _fiyat_yasi_kur(istemci, db, b, "bir",
                    okumalar=[(1000.0, simdi - timedelta(days=1))], son_kontrol=simdi)
    bir = _select_sayisi(db, istemci, "/api/sistem/ozet", b)
    for n in range(4):
        _fiyat_yasi_kur(istemci, db, b, f"cok-{n}",
                        okumalar=[(1000.0, simdi - timedelta(days=1))], son_kontrol=simdi)
    bes = _select_sayisi(db, istemci, "/api/sistem/ozet", b)
    assert bir == bes

    from keepmoney.servisler import ozet as ozet_svc
    monkeypatch.setattr(ozet_svc, "tarayici_calisiyor_mu", lambda _db: None)
    onsuz = _select_sayisi(db, istemci, "/api/sistem/ozet", b)
    assert bes - onsuz == 2


# ── Denetimde çıkan küçük kopyalar (madde 4) ──────────────────────

def _tara_yardimi() -> str:
    from keepmoney import cli

    p = cli.ayristirici()
    alt = next(a for a in p._actions if a.__class__.__name__ == "_SubParsersAction")
    return alt.choices["tara"].format_help()


def test_cli_tara_yardimi_teyit_araligini_servisten_alir(monkeypatch):
    """`tara --gunluk` yardımındaki "en az N dk" = `tarama.TEYIT_ARASI`."""
    assert "en az 30 dk" in " ".join(_tara_yardimi().split())
    monkeypatch.setattr(tarama_svc, "TEYIT_ARASI", timedelta(minutes=45))
    assert "en az 45 dk" in " ".join(_tara_yardimi().split())


def test_bot_baglama_basarisiz_omru_ayardan_alir(monkeypatch):
    """Bot "bağlantılar N dakika geçerlidir" = bağlantıyı üreten servisin
    kullandığı ayar (`telegram_baglama_omru_dk`)."""
    from types import SimpleNamespace

    from keepmoney.bot import kartlar

    monkeypatch.setattr(kartlar, "ayarlar",
                        lambda: SimpleNamespace(telegram_baglama_omru_dk=9))
    assert "bağlantılar 9 dakika geçerlidir" in kartlar.baglama_basarisiz()


# ── Yeniden kurma varsayılanı (madde 1) ───────────────────────────

def test_yeniden_kur_etkin_gun_saf_kural():
    from keepmoney import analiz, uyari_uretimi

    assert analiz.yeniden_kur_etkin_gun(None) == analiz.YENIDEN_KUR_VARSAYILAN_GUN == 7
    assert analiz.yeniden_kur_etkin_gun(30) == 30
    assert analiz.yeniden_kur_etkin_gun(0) == 0          # "hiç" aynen
    # Eski ad içe aktarılabilir kalır, değer tek kaynaktan.
    assert uyari_uretimi.YENIDEN_KUR_VARSAYILAN_GUN == analiz.YENIDEN_KUR_VARSAYILAN_GUN


def test_yeniden_kur_etkin_gun_liste_detay_ve_cli(istemci, db, oturum_fabrikasi, capsys):  # noqa: F811
    """Ayar yoksa varsayılan, varsa kendi değeri; liste, detay ve CLI
    `detay --json` aynı."""
    import json

    from keepmoney import cli

    b = kayit_ol(istemci)
    simdi = utc_simdi()
    ayarsiz = _fiyat_yasi_kur(istemci, db, b, "ayarsiz",
                              okumalar=[(1000.0, simdi)], son_kontrol=simdi)
    ayarli = _fiyat_yasi_kur(istemci, db, b, "ayarli",
                             okumalar=[(1000.0, simdi)], son_kontrol=simdi)
    hic = _fiyat_yasi_kur(istemci, db, b, "hic",
                          okumalar=[(1000.0, simdi)], son_kontrol=simdi)
    istemci.patch(f"/api/izlemeler/{ayarli}", headers=b, json={"yeniden_kur_gun": 30})
    istemci.patch(f"/api/izlemeler/{hic}", headers=b, json={"yeniden_kur_gun": 0})

    beklenen = {ayarsiz: 7, ayarli: 30, hic: 0}
    liste = {r["id"]: r for r in istemci.get("/api/izlemeler", headers=b).json()}
    for i, gun in beklenen.items():
        assert liste[i]["yeniden_kur_etkin_gun"] == gun
        assert istemci.get(f"/api/izlemeler/{i}",
                           headers=b).json()["yeniden_kur_etkin_gun"] == gun
        capsys.readouterr()
        assert cli.main(["detay", str(i), "--json"], oturum_fabrikasi=oturum_fabrikasi) == 0
        assert json.loads(capsys.readouterr().out)["yeniden_kur_etkin_gun"] == gun
    # Kayıtlı ayar alanı değişmedi (yalnızca eklendi).
    assert liste[ayarsiz]["yeniden_kur_gun"] is None


def test_yeniden_kur_etkin_gun_varsayilani_analizden(istemci, db, monkeypatch):  # noqa: F811
    from keepmoney import analiz

    b = kayit_ol(istemci)
    simdi = utc_simdi()
    i = _fiyat_yasi_kur(istemci, db, b, "v", okumalar=[(1000.0, simdi)], son_kontrol=simdi)
    monkeypatch.setattr(analiz, "YENIDEN_KUR_VARSAYILAN_GUN", 9)
    assert istemci.get(f"/api/izlemeler/{i}", headers=b).json()["yeniden_kur_etkin_gun"] == 9
