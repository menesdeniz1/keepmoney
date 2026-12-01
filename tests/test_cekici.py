"""Çekici testleri — SSRF'in yönlendirmeyle atlatılamadığını ve gövde
sınırının/karakter kodlamasının doğru çalıştığını doğrular.

Gerçek ağ YOK: `requests.get` yerine sahte bir çağrılabilir veriliyor.
"""
from __future__ import annotations

import pytest

from keepmoney import aglar
from keepmoney.cekici import HttpCekici


class SahteYanit:
    """`requests.Response`un testte kullanılan yüzeyi."""

    def __init__(self, kod=200, govde=b"<html>selam</html>", basliklar=None,
                 konum=None):
        self.status_code = kod
        self._govde = govde
        # Gerçek yanıttaki gibi büyük/küçük harf duyarsız: düz `dict` ile
        # `get_encoding_from_headers` başlığı hiç göremiyordu.
        from requests.structures import CaseInsensitiveDict
        self.headers = CaseInsensitiveDict(basliklar or {})
        if konum:
            self.headers["location"] = konum
        self.kapandi = False

    @property
    def is_redirect(self) -> bool:
        return self.status_code in (301, 302, 303, 307, 308) \
            and "location" in self.headers

    is_permanent_redirect = False

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self._govde), chunk_size):
            yield self._govde[i:i + chunk_size]

    def close(self):
        self.kapandi = True


class SahteOturum:
    """İstenen URL'lere göre yanıt döndürür ve gidilen adresleri kaydeder."""

    def __init__(self, yanitlar: dict):
        self.yanitlar = yanitlar
        self.gidilen: list[str] = []

    def get(self, url, **kw):
        self.gidilen.append(url)
        return self.yanitlar.get(url, SahteYanit(404, b"yok"))


@pytest.fixture(autouse=True)
def _halka_acik_dns(monkeypatch):
    """Alan adları halka açık IP'ye çözülsün; iç ağ testleri yazılı IP kullanır."""
    monkeypatch.setattr(aglar, "_cozumle", lambda h: ["93.184.216.34"])


# ── SSRF: yönlendirme zinciri ────────────────────────────────────

def test_yonlendirme_ic_aga_saparsa_engellenir(monkeypatch):
    """ASIL AÇIK: ilk adres halka açık olduğu için kontrolü geçiyor, sonra
    302 ile bulut metadata ucuna sapıyor. Tek seferlik doğrulama yetmez.

    Uçtan uca `_requests` üzerinden sınanıyor: istisna orada `Cekim`e
    çevrilmeli, worker çökmemeli ve metadata ucuna İSTEK ATILMAMALI.
    """
    import requests

    c = HttpCekici()
    oturum = SahteOturum({
        "https://masum.com/urun": SahteYanit(
            302, konum="http://169.254.169.254/latest/meta-data/"),
    })
    monkeypatch.setattr(requests, "get", oturum.get)

    sonuc = c._requests("https://masum.com/urun")

    assert sonuc.html is None
    assert "guvensiz_hedef" in (sonuc.hata or "")
    assert not any("169.254" in u for u in oturum.gidilen)


def test_guvensiz_yonlendirme_istisna_firlatir():
    c = HttpCekici()
    oturum = SahteOturum({
        "https://masum.com/x": SahteYanit(302, konum="http://127.0.0.1:8000/"),
    })
    with pytest.raises(aglar.GuvensizHedef):
        c._yonlendirmeli_cek(oturum.get, "https://masum.com/x", "test")


def test_gecerli_yonlendirme_takip_edilir():
    c = HttpCekici()
    oturum = SahteOturum({
        "https://magaza.com/eski": SahteYanit(301, konum="/yeni"),
        "https://magaza.com/yeni": SahteYanit(200, b"<html>urun</html>"),
    })
    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/eski", "test")
    assert sonuc.http_kodu == 200
    assert "urun" in sonuc.html
    assert oturum.gidilen == ["https://magaza.com/eski", "https://magaza.com/yeni"]


def test_yonlendirme_dongusu_kirilir():
    """Sonsuz döngü worker'ı kilitler."""
    c = HttpCekici()
    oturum = SahteOturum({
        "https://magaza.com/a": SahteYanit(302, konum="https://magaza.com/b"),
        "https://magaza.com/b": SahteYanit(302, konum="https://magaza.com/a"),
    })
    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/a", "test")
    assert "yönlendirme" in (sonuc.hata or "")
    assert len(oturum.gidilen) <= aglar.MAKS_YONLENDIRME + 1


def test_cloudscraper_ayni_korumayi_kullanir():
    """Koruma iki yerde kopyalanmasın: cloudscraper de aynı döngüden geçmeli.
    Eskiden orada tek bir `dogrula(url)` vardı, yönlendirme kütüphaneye
    bırakılıyordu — yani atlatılabilir bir ikinci kapı."""
    import inspect
    kaynak = inspect.getsource(HttpCekici._cloudscraper_cek)
    assert "_yonlendirmeli_cek" in kaynak


# ── gövde sınırı ─────────────────────────────────────────────────

def test_dev_govde_kesilir():
    """Sıkıştırma bombası ya da dev sayfa worker'ın belleğini bitirmesin."""
    c = HttpCekici()
    dev = b"x" * (aglar.MAKS_GOVDE_BAYT + 500_000)
    oturum = SahteOturum({"https://magaza.com/dev": SahteYanit(200, dev)})
    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/dev", "test")
    assert len(sonuc.html) <= aglar.MAKS_GOVDE_BAYT + 64 * 1024


# ── karakter kodlaması ───────────────────────────────────────────

def test_meta_charset_ile_turkce_bozulmaz():
    """requests, charset'siz text/html yanıtta ISO-8859-1 varsayar (RFC 2616).
    Bu varsayıma uyulursa "Ekran Kartı" mojibake olur ve BOZUK AD kullanıcıya
    ürün adı diye gösterilir."""
    c = HttpCekici()
    govde = ('<html><head><meta charset="utf-8"></head>'
             '<body>Ekran Kartı — Şahin Güç</body></html>').encode()
    oturum = SahteOturum({"https://magaza.com/tr": SahteYanit(
        200, govde, basliklar={"Content-Type": "text/html"})})

    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/tr", "test")
    assert "Ekran Kartı" in sonuc.html
    assert "Şahin Güç" in sonuc.html


def test_basliktaki_charset_onceliklidir():
    c = HttpCekici()
    govde = "fiyat: 1.299 ₺".encode()
    oturum = SahteOturum({"https://magaza.com/x": SahteYanit(
        200, govde, basliklar={"Content-Type": "text/html; charset=utf-8"})})
    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/x", "test")
    assert "1.299 ₺" in sonuc.html


def test_kodlama_bilinmiyorsa_utf8_varsayilir():
    c = HttpCekici()
    govde = "Türkçe".encode()
    oturum = SahteOturum({"https://magaza.com/y": SahteYanit(200, govde)})
    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/y", "test")
    assert "Türkçe" in sonuc.html


@pytest.mark.parametrize("meta", ["utf8mb4", "zlib", "base64"])
def test_tanimsiz_meta_charset_sayfayi_dusurmez(meta):
    """`<meta charset="utf8mb4">` (MySQL'den sızan ad) `LookupError`
    fırlatıyordu ve sayfa TAMAMEN kayboluyordu. `zlib`/`base64` gibi metin
    olmayan kodekler de `decode`da patlar. Geçersiz ad → UTF-8."""
    c = HttpCekici()
    govde = (f'<html><head><meta charset="{meta}"></head>'
             '<body>Ekran Kartı</body></html>').encode()
    oturum = SahteOturum({"https://magaza.com/m": SahteYanit(
        200, govde, basliklar={"Content-Type": "text/html"})})
    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/m", "test")
    assert "Ekran Kartı" in sonuc.html


def test_bozuk_baslik_charseti_sayfayi_dusurmez():
    c = HttpCekici()
    govde = "fiyat: 1.299 ₺".encode()
    oturum = SahteOturum({"https://magaza.com/b": SahteYanit(
        200, govde, basliklar={"Content-Type": "text/html; charset=yok-boyle"})})
    sonuc = c._yonlendirmeli_cek(oturum.get, "https://magaza.com/b", "test")
    assert "1.299 ₺" in sonuc.html


# ── yanıt kapatma ────────────────────────────────────────────────

def test_yanit_kapatilir():
    """Akış (stream=True) kapatılmazsa bağlantı havuzu sızar."""
    c = HttpCekici()
    yanit = SahteYanit(200, b"<html>x</html>")
    oturum = SahteOturum({"https://magaza.com/z": yanit})
    c._yonlendirmeli_cek(oturum.get, "https://magaza.com/z", "test")
    assert yanit.kapandi is True


class _PatlayanYanit(SahteYanit):
    """İlk parçadan sonra bağlantısı kopan yanıt."""

    def iter_content(self, chunk_size=1):
        yield b"<html>"
        raise OSError("bağlantı koptu")


def test_govde_okunurken_hata_olsa_da_yanit_kapatilir(monkeypatch):
    """Okuma yarıda patlarsa `close()` atlanıyordu — havuz bağlantısı sızar."""
    import requests

    c = HttpCekici()
    yanit = _PatlayanYanit(200)
    monkeypatch.setattr(requests, "get",
                        SahteOturum({"https://magaza.com/p": yanit}).get)
    sonuc = c._requests("https://magaza.com/p")
    assert sonuc.html is None and sonuc.hata
    assert yanit.kapandi is True


class _DamlaYanit(SahteYanit):
    """Her parçayı sahte saati ilerleterek veren yanıt: `timeout` okuma
    BAŞINA beklemedir, damla damla gönderen sunucu onu hiç tetiklemez."""

    def __init__(self, saat, adim_sn):
        super().__init__(200, b"x" * 1000)
        self._saat, self._adim = saat, adim_sn

    def iter_content(self, chunk_size=1):
        for i in range(len(self._govde)):
            self._saat[0] += self._adim
            yield self._govde[i:i + 1]


def test_govde_okumada_toplam_sure_butcesi_var(monkeypatch):
    """Bütçe aşılınca çekim BAŞARISIZ sayılır (yarım gövde fiyat diye
    okunmaz), yanıt kapatılır."""
    import types

    import requests

    from keepmoney import cekici as modul

    saat = [1000.0]
    monkeypatch.setattr(modul, "time",
                        types.SimpleNamespace(monotonic=lambda: saat[0]))
    c = HttpCekici(zaman_asimi=5)
    yanit = _DamlaYanit(saat, adim_sn=1.0)        # 1000 parça × 1 sn
    monkeypatch.setattr(requests, "get",
                        SahteOturum({"https://magaza.com/d": yanit}).get)

    sonuc = c._requests("https://magaza.com/d")

    assert sonuc.html is None
    assert sonuc.hata
    assert yanit.kapandi is True
    assert saat[0] - 1000.0 <= 5 + 1           # bütçe + tek parça


def test_butce_icinde_kalan_yavas_govde_okunur(monkeypatch):
    import types

    from keepmoney import cekici as modul

    saat = [0.0]
    monkeypatch.setattr(modul, "time",
                        types.SimpleNamespace(monotonic=lambda: saat[0]))
    c = HttpCekici(zaman_asimi=25)
    yanit = _DamlaYanit(saat, adim_sn=0.001)      # toplam 1 sn
    sonuc = c._yonlendirmeli_cek(
        SahteOturum({"https://magaza.com/y": yanit}).get,
        "https://magaza.com/y", "test")
    assert sonuc.html == "x" * 1000


def test_govde_tek_okumalik_parcalarla_okunur():
    """`iter_content(64 KiB)` urllib3'te parça DOLANA kadar bloklar; damla
    damla gönderen sunucuda tek parça saatler sürebilir ve bütçe denetimi
    hiç çalışmaz. Gerçek yanıtlarda `raw.read1` (tek okuma) kullanılmalı."""
    c = HttpCekici()

    class _Ham:
        def __init__(self):
            self.parcalar = [b"<html>", b"urun", b"</html>"]
            self.cagrilar = 0

        def read1(self, amt=None, decode_content=None):
            self.cagrilar += 1
            return self.parcalar.pop(0) if self.parcalar else b""

    yanit = SahteYanit(200, b"YANLIS-YOL")
    yanit.raw = _Ham()
    sonuc = c._yonlendirmeli_cek(
        SahteOturum({"https://magaza.com/r": yanit}).get,
        "https://magaza.com/r", "test")
    assert sonuc.html == "<html>urun</html>"
    assert yanit.raw.cagrilar >= 3


# ── Playwright başlatma (sahte sürücü — gerçek tarayıcı AÇILMAZ) ──

class _SahteSayfa:
    def __init__(self):
        self.rotalar = []

    def add_init_script(self, betik):
        pass

    def route(self, desen, isleyici):
        self.rotalar.append((desen, isleyici))


class _SahteBaglam:
    def __init__(self, secenekler):
        self.secenekler = secenekler
        self.rotalar = []
        self.sayfa = _SahteSayfa()

    def route(self, desen, isleyici):
        self.rotalar.append((desen, isleyici))

    def route_web_socket(self, desen, isleyici):
        self.rotalar.append(("ws", desen, isleyici))

    def new_page(self):
        return self.sayfa


class _SahteTarayici:
    def __init__(self):
        self.baglamlar = []

    def new_context(self, **kw):
        b = _SahteBaglam(kw)
        self.baglamlar.append(b)
        return b


class _SahteSurucu:
    """`sync_playwright()` yerine geçer; başlatma/durdurma sayılır."""

    def __init__(self, launch_patlasin=False):
        self.baslatma = self.durdurma = 0
        self.tarayici = _SahteTarayici()
        self._patlasin = launch_patlasin
        surucu = self

        class _Chromium:
            def launch(self, **kw):
                if surucu._patlasin:
                    raise RuntimeError("Executable doesn't exist")
                return surucu.tarayici

        self.chromium = _Chromium()

    def __call__(self):
        return self

    def start(self):
        self.baslatma += 1
        return self

    def stop(self):
        self.durdurma += 1


def test_tarayici_acilamazsa_surucu_temizlenir(monkeypatch):
    """`start()` başarılı, `launch` başarısız: `_pw` dolu, `_sayfa` None
    kalıyordu. `_cokmusse_at` `_sayfa is None` görüp çıkıyor, her yeni çekim
    bir sürücü süreci daha açıyordu — süreç sızıntısı."""
    import sys
    import types

    # Sahte modül: Playwright'ın KURULU OLMADIĞI ortamlarda da (CI'ın çoğu
    # işi) koşar. Sınanan bizim temizlik mantığımız, kütüphane değil.
    surucu = _SahteSurucu(launch_patlasin=True)
    sahte = types.ModuleType("playwright.sync_api")
    sahte.sync_playwright = surucu
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", sahte)
    c = HttpCekici()

    for _ in range(3):
        sonuc = c._playwright("https://magaza.com/urun", {})
        assert sonuc.hata and sonuc.yontem == "playwright"
        assert c._pw is None and c._sayfa is None

    assert surucu.baslatma == 3
    assert surucu.durdurma == 3              # açılan her sürücü kapandı


def test_ssrf_suzgeci_baglam_duzeyinde_ve_service_worker_kapali():
    """Sayfa düzeyindeki `page.route` popup'ları ve service worker
    isteklerini GÖRMEZ. Süzgeç bağlamda kurulmalı, SW'ler kapalı olmalı."""
    surucu = _SahteSurucu()
    c = HttpCekici()
    c._playwright_baslat(surucu)

    baglam = surucu.tarayici.baglamlar[0]
    assert baglam.secenekler.get("service_workers") == "block"
    assert ("**/*", c._suzgec) in baglam.rotalar
    assert ("ws", "**/*", c._ws_suzgec) in baglam.rotalar
    assert c._sayfa is baglam.sayfa


# ── WebSocket süzgeci (sahte nesne, tarayıcısız) ─────────────────

class _SahteWs:
    def __init__(self, url):
        self.url = url
        self.baglandi = self.kapandi = False
        self._mesaj = None

    def connect_to_server(self):
        self.baglandi = True

    def on_message(self, isleyici):
        self._mesaj = isleyici

    def close(self, **kw):
        self.kapandi = True


@pytest.mark.parametrize("url", ["ws://magaza.com/canli",
                                 "wss://magaza.com:8443/canli?x=1"])
def test_ws_suzgeci_guvenli_hedefe_baglanir(url):
    from keepmoney.cekici import _WebSocketSuzgeci

    ws = _SahteWs(url)
    _WebSocketSuzgeci()(ws)
    assert ws.baglandi and not ws.kapandi


@pytest.mark.parametrize("url", ["ws://169.254.169.254/latest/",
                                 "wss://127.0.0.1:6379/",
                                 "ws://[::1]/", "ftp://magaza.com/"])
def test_ws_suzgeci_ic_aga_hic_baglanmaz_ve_kapatir(url):
    """Kapatma işleyicinin İÇİNDE yapılmaz (gerçek Chromium'da kilitleniyor);
    ilk mesajda ya da `bekleyenleri_kapat` ile yapılır."""
    from keepmoney.cekici import _WebSocketSuzgeci

    s = _WebSocketSuzgeci()
    ws = _SahteWs(url)
    s(ws)
    assert not ws.baglandi
    assert not ws.kapandi                     # işleyici içinde DEĞİL
    s.bekleyenleri_kapat()
    assert ws.kapandi


def test_ws_suzgeci_engellenen_baglanti_ilk_mesajda_kapanir():
    from keepmoney.cekici import _WebSocketSuzgeci

    ws = _SahteWs("ws://10.0.0.5/")
    _WebSocketSuzgeci()(ws)
    ws._mesaj("merhaba")
    assert ws.kapandi and not ws.baglandi


def test_ws_denetim_adresi_yalnizca_semayi_esler():
    from keepmoney.cekici import _ws_denetim_adresi

    assert _ws_denetim_adresi("wss://a.com:8443/y?q=1") == "https://a.com:8443/y?q=1"
    assert _ws_denetim_adresi("WS://a.com/") == "http://a.com/"
    assert _ws_denetim_adresi("http://a.com/") is None


# ── İstek süzgeci: yönlendirme adımları (sahte route, tarayıcısız) ──
# Gerçek Chromium davranışı tests/test_playwright.py'de ölçülüyor; burada
# süzgecin KARAR mantığı hızlıca sınanıyor.

class _SahteIstek:
    def __init__(self, url, ana_belge=False, method="GET", tur="image"):
        self.url, self.method, self._ana = url, method, ana_belge
        self.resource_type = "document" if ana_belge else tur
        self.frame = type("F", (), {"parent_frame": None if ana_belge
                                    else object()})()

    def is_navigation_request(self):
        return self._ana


class _SahteRota:
    """`route.fetch` adres → (kod, Location) eşlemesiyle yanıt verir."""

    def __init__(self, istek, yanitlar):
        self.request, self._yanitlar = istek, yanitlar
        self.getirilen: list[str] = []
        self.sonuc = None

    def fetch(self, url=None, max_redirects=None, **kw):
        assert max_redirects == 0            # tarayıcı/istemci İZLEMEMELİ
        self.getirilen.append(url)
        kod, konum = self._yanitlar.get(url, (200, None))
        return type("Y", (), {"status": kod,
                              "headers": {"location": konum} if konum else {}})()

    def fulfill(self, response=None):
        self.sonuc = ("fulfill", response)

    def abort(self, *a):
        self.sonuc = ("abort", None)


def test_suzgec_ic_aga_dogrudan_istegi_hic_getirmez():
    from keepmoney.cekici import _IstekSuzgeci

    r = _SahteRota(_SahteIstek("http://169.254.169.254/x"), {})
    _IstekSuzgeci(1000)(r)
    assert r.sonuc[0] == "abort" and r.getirilen == []


def test_suzgec_medyayi_hic_getirmez():
    """`route.fetch` gövdeyi tamamen tamponluyor; video belleğe inmesin."""
    from keepmoney.cekici import _IstekSuzgeci

    r = _SahteRota(_SahteIstek("https://magaza.com/v.mp4", tur="media"), {})
    _IstekSuzgeci(1000)(r)
    assert r.sonuc[0] == "abort" and r.getirilen == []


def test_suzgec_alt_kaynak_zincirinde_guvensiz_adima_gitmez():
    from keepmoney.cekici import _IstekSuzgeci

    r = _SahteRota(_SahteIstek("https://magaza.com/img"), {
        "https://magaza.com/img": (302, "/ara"),
        "https://magaza.com/ara": (302, "http://169.254.169.254/latest/"),
    })
    _IstekSuzgeci(1000)(r)
    assert r.sonuc[0] == "abort"
    assert not any("169.254" in u for u in r.getirilen)


def test_suzgec_guvenli_alt_kaynak_zincirinin_sonunu_verir():
    from keepmoney.cekici import _IstekSuzgeci

    r = _SahteRota(_SahteIstek("https://magaza.com/img"), {
        "https://magaza.com/img": (301, "https://cdn.magaza.com/a.png"),
    })
    _IstekSuzgeci(1000)(r)
    assert r.sonuc[0] == "fulfill" and r.sonuc[1].status == 200
    assert r.getirilen == ["https://magaza.com/img", "https://cdn.magaza.com/a.png"]


def test_suzgec_ana_belge_yonlendirmesini_yeni_gezinmeye_birakir():
    """Ana belgenin 3xx'i tarayıcıya verilmez (Chromium sonraki adımı
    süzgece uğratmadan izler); hedef doğrulanıp `_gez`e bırakılır."""
    from keepmoney.cekici import _IstekSuzgeci

    s = _IstekSuzgeci(1000)
    r = _SahteRota(_SahteIstek("https://magaza.com/k", ana_belge=True),
                   {"https://magaza.com/k": (302, "/urun")})
    s(r)
    assert r.sonuc[0] == "abort"
    assert s.bekleyen_yonlendirme == "https://magaza.com/urun"
    assert r.getirilen == ["https://magaza.com/k"]   # hedef BURADA çekilmez


def test_suzgec_zincir_siniri_asilinca_iptal():
    from keepmoney.cekici import _IstekSuzgeci

    r = _SahteRota(_SahteIstek("https://magaza.com/a"), {
        "https://magaza.com/a": (302, "/b"), "https://magaza.com/b": (302, "/a")})
    _IstekSuzgeci(1000)(r)
    assert r.sonuc[0] == "abort"
    assert len(r.getirilen) <= aglar.MAKS_YONLENDIRME + 1


# ── Sessiz üretim açığı: tarayıcı motoru yokluğu ─────────────────

def test_playwright_yoklugu_tespit_edilebiliyor(monkeypatch):
    """`render: true` kurallar Playwright yokken SESSİZCE requests'e düşüyor
    ve o kaynaktan hiç fiyat gelmiyordu. Açılışta bunu bilmek şart."""
    import builtins

    from keepmoney.cekici import playwright_var_mi

    gercek = builtins.__import__

    def yok(ad, *a, **kw):
        if ad.startswith("playwright"):
            raise ImportError("yok")
        return gercek(ad, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", yok)
    assert playwright_var_mi() is False


def _kayitci():
    """structlog benzeri, kwargs kabul eden basit kaydedici."""
    kayitlar = []

    class _K:
        def warning(self, olay, **kw):
            kayitlar.append((olay, kw))

        def info(self, *a, **kw):
            pass

    return _K(), kayitlar


def test_motor_yoksa_zamanlayici_uyarir(monkeypatch):
    """Uyarı ETKİLENEN SİTELERİ saymalı — 'bir şeyler eksik' demek yetmez;
    hangi kaynakların sessizce boş döneceği görünmeli."""
    from keepmoney import zamanlayici

    sahte, kayitlar = _kayitci()
    monkeypatch.setattr(zamanlayici, "logger", sahte)
    monkeypatch.setattr("keepmoney.cekici.playwright_var_mi", lambda: False)

    zamanlayici.tarayici_motorunu_denetle()

    assert [o for o, _ in kayitlar] == ["tarayici_motoru_yok"]
    etkilenen = kayitlar[0][1]["etkilenen"]
    assert "akakce.com" in etkilenen and "amazon.com.tr" in etkilenen


def test_motor_varsa_uyarmaz(monkeypatch):
    from keepmoney import zamanlayici

    sahte, kayitlar = _kayitci()
    monkeypatch.setattr(zamanlayici, "logger", sahte)
    monkeypatch.setattr("keepmoney.cekici.playwright_var_mi", lambda: True)

    zamanlayici.tarayici_motorunu_denetle()
    assert kayitlar == []


# ── Bot duvarında yükselme (gerçek ölçümden) ─────────────────────
# İki Shopify mağazası 0,7 saniyede "bot koruması" sonucu verdi. O süre tek
# bir `requests` çağrısıdır — yani cloudscraper ve Playwright HİÇ denenmemiş.
# Sebebi: bot duvarı HTTP 200 ve dolu gövdeyle geliyor, `Cekim.basarili` onu
# geçerli sayıyor ve zincir ilk basamakta duruyordu. Yükselme merdiveninin
# varlık sebebi tam da bu sayfaları aşmaktı.

DUVAR = ('<html><head><title>Mağaza</title></head><body>'
         '<script src="https://ct.captcha-delivery.com/c.js"></script>'
         '</body></html>')
URUN = ('<html><head><title>Ürün</title></head>'
        '<body><span class="product-price">1.234,00 TL</span></body></html>')


def _zincirli(monkeypatch, requests_html, pw_html=None, cs_html=None):
    """Her katmanın ne döndüğü sabitlenmiş bir çekici + çağrı kaydı."""
    from keepmoney.cekici import Cekim

    c = HttpCekici()
    cagrilar: list[str] = []

    def kat(ad, html):
        def _f(*a, **kw):
            cagrilar.append(ad)
            return Cekim(html=html, http_kodu=200 if html else None,
                         hata=None if html else "yok", yontem=ad)
        return _f

    monkeypatch.setattr(c, "_requests", kat("requests", requests_html))
    monkeypatch.setattr(c, "_cloudscraper_cek", kat("cloudscraper", cs_html))
    monkeypatch.setattr(c, "_playwright", kat("playwright", pw_html))
    return c, cagrilar


def test_bot_duvari_gorulunce_yukselinir(monkeypatch):
    """200 dönen bir bot duvarı 'başarı' sayılmamalı."""
    c, cagrilar = _zincirli(monkeypatch, requests_html=DUVAR, pw_html=URUN)
    sonuc = c.cek("https://magaza.com/urun")
    assert sonuc.yontem == "playwright"
    assert "1.234,00" in sonuc.html
    assert cagrilar == ["requests", "cloudscraper", "playwright"]


def test_temiz_sayfada_yukselme_yapilmaz(monkeypatch):
    """Maliyet kontrolü: Playwright ~8 sn ve ~250 MB. Gereksiz çağrılmamalı."""
    c, cagrilar = _zincirli(monkeypatch, requests_html=URUN)
    sonuc = c.cek("https://magaza.com/urun")
    assert sonuc.yontem == "requests"
    assert cagrilar == ["requests"]


def test_render_kuralinda_playwright_duvara_toslarsa_devam_eder(monkeypatch):
    c, cagrilar = _zincirli(monkeypatch, requests_html=URUN, pw_html=DUVAR)
    sonuc = c.cek("https://magaza.com/urun", {"render": True})
    assert sonuc.yontem == "requests"
    assert cagrilar[0] == "playwright"


def test_hicbir_katman_gecemezse_govdeli_yanit_doner(monkeypatch):
    """Boş `Cekim` döndürmek, 'engellendik' ile 'ağ koptu' farkını silerdi;
    ikisi çok farklı tepkiler gerektiriyor (biri geri çekilme, biri yeniden
    deneme)."""
    c, _ = _zincirli(monkeypatch, requests_html=DUVAR, pw_html=DUVAR,
                     cs_html=DUVAR)
    sonuc = c.cek("https://magaza.com/urun")
    assert sonuc.html == DUVAR             # üst katman 'engelli' diyebilsin


def test_olu_sayfada_bosuna_yukselinmez(monkeypatch):
    """404 gövdesi bot duvarı DEĞİLDİR: pahalı katmanlar denenmemeli."""
    from keepmoney.cekici import Cekim

    c = HttpCekici()
    cagrilar: list[str] = []
    monkeypatch.setattr(c, "_requests", lambda u: (
        cagrilar.append("requests"),
        Cekim(html="<html><title>Sayfa bulunamadı</title></html>",
              http_kodu=404, yontem="requests"))[1])
    monkeypatch.setattr(c, "_cloudscraper_cek", lambda u: pytest.fail(
        "ölü sayfada yükselme YAPILMAMALI"))
    c.cek("https://magaza.com/yok")
    assert cagrilar == ["requests"]


# ── Denenen katmanlar taşınmalı ─────────────────────────────────
# Hiçbiri temiz değilken gövdesi olan İLK deneme dönüyor, yani `yontem`
# çoğu zaman "requests" oluyor. Tanı çıktısında bu, "tarayıcı hiç denenmedi"
# izlenimi veriyordu: gerçek bir koşuda iki Shopify mağazası için tam olarak
# bu yanlış sonuca varıldı ve yükselme merdiveni bozuk sanıldı.

def test_hicbiri_temiz_degilse_denenen_katmanlar_bildirilir(monkeypatch):
    from keepmoney import cekici as c

    duvar = "<html><head><title>Just a moment...</title></head><body></body></html>"
    ck = c.HttpCekici()
    monkeypatch.setattr(ck, "_requests",
                        lambda u: c.Cekim(html=duvar, http_kodu=200,
                                          yontem="requests"))
    monkeypatch.setattr(ck, "_cloudscraper_cek",
                        lambda u: c.Cekim(html=duvar, http_kodu=200,
                                          yontem="cloudscraper"))
    monkeypatch.setattr(ck, "_playwright",
                        lambda u, k: c.Cekim(html=duvar, http_kodu=200,
                                             yontem="playwright"))

    sonuc = ck.cek("https://magaza.com/urun", {})
    assert sonuc.yontem == "requests"                       # dönen yanıt
    assert sonuc.denenenler == ("requests", "cloudscraper", "playwright")


def test_temiz_yanitta_zincir_erken_biter(monkeypatch):
    """Karşı test: ilk katman işe yaradıysa diğerleri DENENMEMELİ."""
    from keepmoney import cekici as c

    ck = c.HttpCekici()
    monkeypatch.setattr(ck, "_requests",
                        lambda u: c.Cekim(html="<html><body>ok</body></html>",
                                          http_kodu=200, yontem="requests"))
    monkeypatch.setattr(ck, "_cloudscraper_cek",
                        lambda u: pytest.fail("temiz yanıt varken denenmemeli"))
    monkeypatch.setattr(ck, "_playwright",
                        lambda u, k: pytest.fail("temiz yanıt varken denenmemeli"))

    sonuc = ck.cek("https://magaza.com/urun", {})
    assert sonuc.yontem == "requests"
    assert sonuc.denenenler == ()          # erken dönüşte liste doldurulmuyor


def test_recaptchali_sayfa_site_secicisiyle_fiyat_veriyorsa_kullanilabilir():
    """Gömülü reCAPTCHA (bülten/yorum formu) ZAYIF bir engel izidir. Fiyat
    yalnızca site kuralındaki seçiciyle okunabiliyorsa kuralsız denetim onu
    engel sayıp zinciri boş yere Playwright'a tırmandırıyordu."""
    from keepmoney.cekici import Cekim, _kullanilabilir

    html = ("<html><head><title>Ürün</title></head><body>"
            "<div class='ozel-fiyat'>1.234,00 TL</div>"
            "<form><div class='g-recaptcha' data-sitekey='x'></div></form>"
            + "<p>açıklama</p>" * 50 + "</body></html>")
    c = Cekim(html=html, http_kodu=200)
    kural = {"fiyat_secici": ".ozel-fiyat"}

    assert _kullanilabilir(c, kural) is True
    assert _kullanilabilir(c) is False, "kuralsız denetimde zayıf iz hâlâ engel"
