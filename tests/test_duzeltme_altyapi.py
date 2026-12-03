"""Altyapı ve yardımcı betik düzeltmeleri (H6): kurulum.py, yuk_testi.py,
kaynak_dene.py.

Betikler paket içinde değil; dosya yolundan modül olarak yüklenir (diğer
betik testleriyle aynı yaklaşım). Ayrı modül adları kullanılır ki
`test_kurulum.py` / `test_kaynak_dene.py`nin `sys.modules` kayıtları bozulmasın.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import pathlib
import subprocess
import sys

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
BETIKLER = KOK / "betikler"


def _yukle(dosya: str, ad: str):
    spec = importlib.util.spec_from_file_location(ad, BETIKLER / dosya)
    modul = importlib.util.module_from_spec(spec)
    sys.modules[ad] = modul
    spec.loader.exec_module(modul)                       # type: ignore[union-attr]
    return modul


ku = _yukle("kurulum.py", "kurulum_altyapi")
yt = _yukle("yuk_testi.py", "yuk_testi_altyapi")
kd = _yukle("kaynak_dene.py", "kaynak_dene_altyapi")

TOKEN = "123456789:AAFkTestTokenAbCdEfGhIjKlMnOpQrStUvWx_y-z"


# ── Madde 4: bot-dene token'ı sızdırmamalı ────────────────────────


def _env_yaz(kok: pathlib.Path, token: str = TOKEN) -> None:
    (kok / ".env").write_text(
        f"KEEPMONEY_TELEGRAM_BOT_TOKEN={token}\n", encoding="utf-8")


def test_bot_dene_ag_hatasinda_token_yazdirmaz(tmp_path, monkeypatch, capsys):
    """aiogram/urllib hata metni `.../bot<token>/getMe` URL'sini taşıyabilir."""
    _env_yaz(tmp_path)

    def patlat(*a, **k):
        raise OSError(f"<urlopen error ... https://api.telegram.org/bot{TOKEN}"
                      f"/getMe ... token={TOKEN}>")

    monkeypatch.setattr(ku.urllib.request, "urlopen", patlat)
    assert ku.komut_bot_dene(tmp_path) == 1
    cikti = capsys.readouterr()
    assert TOKEN not in cikti.out + cikti.err
    assert TOKEN.split(":")[1] not in cikti.out + cikti.err      # gizli yarı
    assert "Telegram'a ulaşılamadı" in cikti.out


def test_token_maskele_url_bicimini_ve_ciplak_tokeni_gizler():
    metin = f"hata https://api.telegram.org/bot{TOKEN}/getMe ve {TOKEN}"
    maskeli = ku.token_maskele(metin, TOKEN)
    assert TOKEN not in maskeli
    assert "AAFkTest" not in maskeli
    assert "api.telegram.org/bot***/getMe" in maskeli


def test_token_maskele_token_bilinmese_de_url_bicimini_gizler():
    maskeli = ku.token_maskele(f"x bot{TOKEN}/getMe y", "")
    assert TOKEN not in maskeli


def test_token_maskele_sade_metne_dokunmaz():
    assert ku.token_maskele("robot 12 bağlantı reddedildi", TOKEN) == \
        "robot 12 bağlantı reddedildi"


# ── Madde 9: bozuk kodlamalı .env traceback vermemeli ─────────────


BOZUK = b"KEEPMONEY_JWT_GIZLI_ANAHTAR=\xff\xfe\x80GIZLIDEGER\n"


def test_env_kontrolu_bozuk_kodlamada_cokmez_ve_icerigi_yazmaz(tmp_path):
    (tmp_path / ".env").write_bytes(BOZUK)
    kontrol = ku._k_env(tmp_path)
    assert kontrol.tamam is False
    assert "UTF-8" in kontrol.detay
    assert "GIZLIDEGER" not in kontrol.detay + kontrol.cozum


def test_bot_dene_bozuk_kodlamada_dostca_hata_verir(tmp_path):
    (tmp_path / ".env").write_bytes(BOZUK)
    with pytest.raises(ku.KurulumHatasi) as hata:
        ku.komut_bot_dene(tmp_path)
    assert "UTF-8" in str(hata.value)
    assert "GIZLIDEGER" not in str(hata.value) + hata.value.cozum


def test_dogrula_bozuk_env_ile_cikis_kodu_1_doner(tmp_path, capsys):
    (tmp_path / ".env").write_bytes(BOZUK)
    assert ku.komut_dogrula(tmp_path) == 1
    cikti = capsys.readouterr().out
    assert "UTF-8" in cikti
    assert "GIZLIDEGER" not in cikti


# ── Madde 6: .env izni (POSIX) ────────────────────────────────────


def test_env_izni_posixte_0600_yapar(tmp_path, monkeypatch):
    cagrilar = []
    monkeypatch.setattr(os, "chmod", lambda yol, kip: cagrilar.append((yol, kip)))
    dosya = tmp_path / ".env"
    dosya.write_text("x=1\n", encoding="utf-8")
    ku.env_izni_kisitla(dosya, isletim="posix")
    assert cagrilar == [(dosya, 0o600)]


def test_env_izni_windowsta_atlanir(tmp_path, monkeypatch):
    cagrilar = []
    monkeypatch.setattr(os, "chmod", lambda yol, kip: cagrilar.append((yol, kip)))
    ku.env_izni_kisitla(tmp_path / ".env", isletim="nt")
    assert cagrilar == []


def test_env_hazirla_izni_kisitlar(tmp_path, monkeypatch):
    (tmp_path / ".env.example").write_text(
        f"{ku.ANAHTAR_ADI}=\n", encoding="utf-8")
    cagrilar = []
    monkeypatch.setattr(
        ku, "env_izni_kisitla", lambda yol, isletim=None: cagrilar.append(yol))
    ku.env_hazirla(tmp_path)
    assert cagrilar and cagrilar[-1] == tmp_path / ".env"


@pytest.mark.skipif(os.name == "nt", reason="POSIX dosya izinleri")
def test_env_hazirla_gercek_dosyada_0600(tmp_path):
    (tmp_path / ".env.example").write_text(
        f"{ku.ANAHTAR_ADI}=\n", encoding="utf-8")
    ku.env_hazirla(tmp_path)
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


# ── Madde 7: dış ağa açık dinleme uyarısı ─────────────────────────


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1"])
def test_yerel_dinlemede_uyari_yok(tmp_path, host):
    assert ku.acik_adres_uyarilari(tmp_path, host, ortam={}) == []


def test_herkese_acik_dinlemede_kayit_ve_metrics_uyarisi(tmp_path):
    uyarilar = " ".join(ku.acik_adres_uyarilari(tmp_path, "0.0.0.0", ortam={}))
    assert "kayıt" in uyarilar.lower()
    assert "/metrics" in uyarilar


def test_metrik_tokeni_varsa_metrics_uyarisi_yok(tmp_path):
    (tmp_path / ".env").write_text(
        "KEEPMONEY_METRIK_TOKENI=gizli-token\n", encoding="utf-8")
    uyarilar = " ".join(ku.acik_adres_uyarilari(tmp_path, "0.0.0.0", ortam={}))
    assert "/metrics" not in uyarilar
    assert "kayıt" in uyarilar.lower()          # kayıt yine açık


def test_uretim_ortaminda_tokensiz_metrics_zaten_kapali(tmp_path):
    uyarilar = " ".join(ku.acik_adres_uyarilari(
        tmp_path, "0.0.0.0", ortam={"KEEPMONEY_ORTAM": "uretim"}))
    assert "/metrics" not in uyarilar


# ── Madde 8: ikinci basla öksüz süreç bırakmamalı ─────────────────


def test_basla_kayitli_surec_calisiyorsa_ikinci_kez_baslatmaz(
        tmp_path, monkeypatch, capsys):
    py = ku.venv_python(tmp_path)
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    ku.kayit_yaz([{"ad": "tarayici", "pid": os.getpid(), "imaj": ""}], tmp_path)
    monkeypatch.setattr(ku, "port_bos_mu", lambda *a, **k: True)

    gercek_popen = ku.subprocess.Popen

    def baslatma(argv, *a, **k):
        # `tasklist` (süreç yoklaması) geçer; uygulama süreçleri geçmez.
        if "uvicorn" in argv or "keepmoney.zamanlayici" in argv:
            raise AssertionError("yeni süreç açılmamalıydı")
        return gercek_popen(argv, *a, **k)

    monkeypatch.setattr(ku.subprocess, "Popen", baslatma)
    assert ku.komut_basla(tmp_path) == 1
    cikti = capsys.readouterr().out
    assert "tarayici" in cikti
    assert "dur" in cikti.lower()
    # Kayıt silinmemeli: `dur` hâlâ o süreçleri bulabilmeli.
    assert ku.kayit_oku(tmp_path)["surecler"][0]["pid"] == os.getpid()


def test_basla_olu_kayit_ikinci_baslatmayi_engellemez(tmp_path, monkeypatch):
    """Kayıttaki süreçler ölüyse (ör. çökmüş) normal akış sürer."""
    py = ku.venv_python(tmp_path)
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    ku.kayit_yaz([{"ad": "api", "pid": 0, "imaj": ""}], tmp_path)
    monkeypatch.setattr(ku, "port_bos_mu", lambda *a, **k: True)
    ulasildi = []

    def kontroller_durdur(kok):
        ulasildi.append(True)
        return []

    monkeypatch.setattr(ku, "kontrolleri_calistir", kontroller_durdur)
    monkeypatch.setattr(ku, "raporla", lambda k: False)   # eksik → 1 ile çık
    assert ku.komut_basla(tmp_path) == 1
    assert ulasildi == [True]


# ── Madde 11: `durum`daki ölü 'BOT' durumu ────────────────────────


def test_durum_ozeti_yalniz_gercek_engelli_durumunu_isaretler(capsys):
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from keepmoney.models import Base, Product, Source

    motor = create_engine("sqlite://", poolclass=StaticPool,
                          connect_args={"check_same_thread": False})
    Base.metadata.create_all(motor)
    Oturum = sessionmaker(bind=motor)
    with Oturum() as db:
        urun = Product(ad="Ürün", izleyen_sayisi=1)
        db.add(urun)
        db.flush()
        # 'BOT' modelde tanımlı bir durum DEĞİL (OK|ENGELLI|OLU|HATA|...).
        db.add(Source(product_id=urun.id, host="eski.com",
                      url="https://eski.com/1", durum="BOT"))
        db.add(Source(product_id=urun.id, host="duvarli.com",
                      url="https://duvarli.com/1", durum="ENGELLI"))
        db.commit()

    assert ku._tarama_ozeti(Oturum, text) == 0
    satirlar = {s.split()[0]: s for s in capsys.readouterr().out.splitlines()
                if s.strip().startswith(("eski.com", "duvarli.com"))}
    assert "bot duvarı" in satirlar["duvarli.com"]
    assert "bot duvarı" not in satirlar["eski.com"]
    motor.dispose()


# ── Madde 5: yuk_testi gerçek veritabanına yazmamalı ──────────────


def test_yuk_testi_ortam_degiskenini_yok_sayar(tmp_path, monkeypatch):
    monkeypatch.setenv("KEEPMONEY_VERITABANI_URL",
                       "postgresql+psycopg://u:p@gercek-sunucu/uretim")
    url = yt.veritabani_url_sec(None, str(tmp_path))
    assert url.startswith("sqlite:///")
    assert "gercek-sunucu" not in url
    assert str(tmp_path).replace("\\", "/") in url.replace("\\", "/")


def test_yuk_testi_gecici_dizindeki_dosyaya_izin_verir(tmp_path):
    import tempfile
    hedef = pathlib.Path(tempfile.gettempdir()) / "km_yuk_testi_deneme.sqlite"
    url = yt.veritabani_url_sec(str(hedef), str(tmp_path))
    # Kod yolu `resolve()` eder; Windows runner'da TEMP 8.3 kısa yol
    # (`RUNNER~1`) olabilir. İki taraf da aynı biçime getirilir.
    assert url == f"sqlite:///{hedef.resolve()}"


def test_yuk_testi_gecici_olmayan_dosyada_durur(tmp_path, capsys):
    # tmp_path sistem geçici dizininin altındadır; onun DIŞINDA bir yol seç.
    gercek = KOK / "data" / "keepmoney.sqlite"
    with pytest.raises(SystemExit) as cikis:
        yt.veritabani_url_sec(str(gercek), str(tmp_path))
    assert cikis.value.code not in (0, None)
    assert "geçici" in capsys.readouterr().err.lower()


@pytest.mark.parametrize("url", [
    "sqlite:///data/keepmoney.sqlite",
    "postgresql+psycopg://u:p@sunucu/uretim",
    "sqlite://",
])
def test_yuk_testi_sqlite_olmayan_ya_da_belirsiz_adreste_durur(
        tmp_path, url, capsys):
    with pytest.raises(SystemExit):
        yt.veritabani_url_sec(url, str(tmp_path))
    capsys.readouterr()


def test_yuk_testi_main_ortamdaki_veritabanina_veri_uretmez(
        monkeypatch, tmp_path):
    monkeypatch.setenv("KEEPMONEY_VERITABANI_URL",
                       "postgresql+psycopg://u:p@gercek-sunucu/uretim")
    gorulen = []

    def sahte_veri_uret(url, *a, **k):
        gorulen.append(url)
        raise SystemExit("durduruldu")           # sunucuyu başlatmadan çık

    monkeypatch.setattr(yt, "veri_uret", sahte_veri_uret)
    monkeypatch.setattr(sys, "argv", ["yuk_testi.py"])
    with pytest.raises(SystemExit):
        yt.main()
    assert len(gorulen) == 1
    assert gorulen[0].startswith("sqlite:///")


def test_yuk_testi_gecici_dizin_temizligi_hata_vermez(monkeypatch):
    """Windows'ta SQLite dosyası bir süre daha kilitli kalabilir; temizlik
    hatası betiğin çıkış kodunu 1 yapmamalı."""
    import tempfile
    kullanilan = []
    gercek = tempfile.TemporaryDirectory

    def kaydet(*a, **k):
        kullanilan.append(k)
        return gercek(*a, **k)

    monkeypatch.setattr(yt.tempfile, "TemporaryDirectory", kaydet)
    monkeypatch.setattr(yt, "veri_uret",
                        lambda *a, **k: (_ for _ in ()).throw(SystemExit("dur")))
    monkeypatch.setattr(sys, "argv", ["yuk_testi.py"])
    with pytest.raises(SystemExit):
        yt.main()
    assert kullanilan and kullanilan[0].get("ignore_cleanup_errors") is True


# ── Madde 10: kaynak_dene dosya adı süreçler arası kararlı olmalı ─


def test_dosya_adi_hashlib_sha1_kullanir():
    url = "https://magaza.com/urun/1"
    beklenen = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    assert kd._dosya_adi("magaza.com", url) == f"magaza.com-{beklenen}.html"


def test_dosya_adi_farkli_hash_tohumlarinda_ayni_kalir():
    kod = (
        "import importlib.util, sys;"
        f"s=importlib.util.spec_from_file_location('kd', r'{BETIKLER / 'kaynak_dene.py'}');"
        "m=importlib.util.module_from_spec(s); sys.modules['kd']=m;"
        "s.loader.exec_module(m);"
        "print(m._dosya_adi('magaza.com','https://magaza.com/urun/1'))")
    sonuclar = set()
    for tohum in ("1", "2", "12345"):
        ortam = {**os.environ, "PYTHONHASHSEED": tohum,
                 "PYTHONIOENCODING": "utf-8"}
        cikti = subprocess.run([sys.executable, "-c", kod], env=ortam, cwd=KOK,
                               capture_output=True, text=True, check=True)
        sonuclar.add(cikti.stdout.strip())
    assert len(sonuclar) == 1


# ── Madde 1/12: depo hijyeni dosyaları ────────────────────────────


def test_gitignore_env_turevlerini_kapsar_ornegi_hari_tutar():
    satirlar = (KOK / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env.*" in satirlar
    assert "!.env.example" in satirlar


def test_dockerignore_alt_dizinleri_de_kapsar():
    satirlar = (KOK / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for kalip in ("**/__pycache__/", "**/*.py[cod]", "**/.env",
                  "**/.env.*", "!**/.env.example", "**/*.sqlite"):
        assert kalip in satirlar
    # İmaja GİRMESİ gereken şeyler dışarıda bırakılmamalı (Dockerfile COPY).
    for gerekli in ("keepmoney/", "migrations/", "alembic.ini",
                    "requirements.txt", "arayuz/", "arayuz/src/"):
        assert gerekli not in satirlar


def test_ci_her_iste_zaman_asimi_ve_iptal_kurali_var():
    import yaml
    ci = yaml.safe_load(
        (KOK / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    for ad, is_ in ci["jobs"].items():
        assert isinstance(is_.get("timeout-minutes"), int), ad
    kural = ci["concurrency"]
    assert kural["group"] == "${{ github.workflow }}-${{ github.ref }}"
    assert kural["cancel-in-progress"] == \
        "${{ github.event_name == 'pull_request' }}"
