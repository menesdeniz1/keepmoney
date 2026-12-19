"""robots.txt kapısı testleri — gerçek ağ YOK.

SAHTELEME HTTP SEVİYESİNDE. Bu bilinçli bir değişiklik: eskiden `_oku`
yamalanıyordu, yani "indirme başarısız olursa ne olur" sorusunun cevabı hiç
sınanmıyordu. Sonuç, gerçek bir denemede görüldü — Hepsiburada ve n11
robots.txt'nin KENDİSİNE 403 döndüğünde `urllib.robotparser` sessizce
`disallow_all = True` yapıyor ve Türkiye'nin en büyük iki pazaryeri
"robots.txt yasaklıyor" diye eleniyordu. Oysa o siteler hiçbir şey
yasaklamamıştı.

Ders: sahtelemeyi ne kadar yukarıda yaparsan, altında kalan davranışı o
kadar sınamamış olursun.
"""
from __future__ import annotations

import io
from urllib.parse import urljoin

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from keepmoney import aglar
from keepmoney.robots import BOT_ADI, ROBOTS_MAKS_BAYT, RobotsKapisi


def _yanit(metin: str | bytes = "", kod: int = 200,
           basliklar: dict | None = None) -> requests.Response:
    """GERÇEK bir `requests.Response`; gövde akıştan (raw) okunur.

    SimpleNamespace yetmiyor: üretim kodu artık `is_redirect`, `iter_content`
    ve `close` kullanıyor. Gerçek nesne, sahtenin üretimden sapmasını önler.
    """
    y = requests.Response()
    y.status_code = kod
    y.headers = CaseInsensitiveDict(basliklar or {})
    y.raw = io.BytesIO(metin.encode() if isinstance(metin, str) else metin)
    return y


def _sahte_get(harita, istekler: list[dict]):
    """`requests.get` sahtesi: URL → yanıt üreticisi.

    `allow_redirects` açıksa yönlendirmeyi GERÇEK requests gibi kendisi
    izler (30 adıma kadar) — aksi hâlde eski kodun SSRF açığı bu sahtede
    görünmez olurdu.
    """
    def sahte_get(url, **kwargs):
        for _ in range(30):
            istekler.append({"url": url, **kwargs})
            y = harita(url)
            if not (kwargs.get("allow_redirects", True) and y.is_redirect):
                return y
            url = urljoin(url, y.headers["location"])
        raise requests.TooManyRedirects("30")
    return sahte_get


def kapi(metin: str | None = "", kod: int = 200, patlasin: bool = False,
         **kw) -> tuple[RobotsKapisi, list[dict]]:
    """robots.txt'yi sahte bir HTTP yanıtıyla veren kapı + istek kaydı."""
    import keepmoney.robots as modul

    k = RobotsKapisi(**kw)
    istekler: list[dict] = []

    def harita(url):
        if patlasin:
            raise OSError("ağ yok")
        return _yanit(metin or "", kod)

    modul.requests.get = _sahte_get(harita, istekler)   # fikstür geri alır
    return k, istekler


def yonlendiren_kapi(yanitlar: dict) -> tuple[RobotsKapisi, list[dict]]:
    """URL'e göre farklı yanıt veren kapı. Haritada olmayan URL = 404."""
    import keepmoney.robots as modul

    istekler: list[dict] = []

    def harita(url):
        uretec = yanitlar.get(url)
        return uretec() if uretec else _yanit(kod=404)

    modul.requests.get = _sahte_get(harita, istekler)
    return RobotsKapisi(), istekler


def _yonlendir(hedef: str, kod: int = 302):
    return lambda: _yanit(kod=kod, basliklar={"Location": hedef})


@pytest.fixture(autouse=True)
def _requests_geri_al():
    """Modül düzeyinde yamalanan `requests.get` her testten sonra geri alınır."""
    import keepmoney.robots as modul
    gercek = modul.requests.get
    yield
    modul.requests.get = gercek


# ── temel davranış ───────────────────────────────────────────────

def test_yasaklanan_yol_engellenir():
    k, _ = kapi("User-agent: *\nDisallow: /sepet\n")
    assert k.izin_var_mi("https://magaza.com/sepet/ekle") is False


def test_serbest_yol_gecer():
    k, _ = kapi("User-agent: *\nDisallow: /sepet\n")
    assert k.izin_var_mi("https://magaza.com/urun/ekran-karti") is True


def test_her_sey_yasaksa_engellenir():
    k, _ = kapi("User-agent: *\nDisallow: /\n")
    assert k.izin_var_mi("https://magaza.com/urun/x") is False


def test_bize_ozel_kural_uygulanir():
    """Site sahibi yalnızca bizi engelleyebilmeli — bu yüzden ayrı bir
    bot adı taşıyoruz."""
    k, _ = kapi(f"User-agent: {BOT_ADI}\nDisallow: /\n\n"
                "User-agent: *\nAllow: /\n")
    assert k.izin_var_mi("https://magaza.com/urun/x") is False


def test_baskasina_yazilan_yasak_bizi_baglamaz():
    k, _ = kapi("User-agent: KotuBot\nDisallow: /\n")
    assert k.izin_var_mi("https://magaza.com/urun/x") is True


# ── durum kodu politikası (RFC 9309) ─────────────────────────────
# Bu blok gerçek bir hatadan doğdu. `RobotFileParser.read()` 401/403'te
# `disallow_all = True` yapıyor (1996 taslağı). RFC 9309 §2.3.1.3 ise 4xx'i
# "kısıtlama BEYAN EDİLMEMİŞ" sayar. Fark, ürünün yarısını sebepsiz kapatmak
# ile açık tutmak arasındaydı.

@pytest.mark.parametrize("kod", [401, 403, 404, 410, 451])
def test_dosya_alinamiyorsa_kisitlama_yok(kod):
    """4xx = beyan yok. 403 çoğu zaman WAF'ın bilinmeyen istemciyi elemesidir,
    sitenin taramaya dair bir kararı değil."""
    k, _ = kapi(kod=kod)
    assert k.izin_var_mi("https://hepsiburada.com/urun-p-HBCV0001") is True


@pytest.mark.parametrize("kod", [429, 500, 502, 503])
def test_gecici_hatada_izin_verilir_ama_kisa_onbelleklenir(kod, monkeypatch):
    """Beş dakikalık bir sunucu arızası bir günlük veri kaybına dönüşmemeli."""
    import keepmoney.robots as modul

    # Ömür, `_oku` döndüğü AN önbelleğe yazılır. Bu yüzden sıfırlama İLK
    # çağrıdan ÖNCE yapılmalı; sonra yapılsaydı ilk girdi 15 dk ömürle
    # kalır, ikinci çağrı önbellekten döner ve test hiçbir şey sınamazdı
    # (eski `>= 1` iddiası tam olarak bunu gizliyordu).
    monkeypatch.setattr(modul, "HATA_ONBELLEK_SN", 0)
    k, istekler = kapi(kod=kod)
    assert k.izin_var_mi("https://magaza.com/urun/x") is True
    # Kısa önbellek: ömür dolduğunda yeniden denenmeli.
    k.izin_var_mi("https://magaza.com/urun/y")
    assert len(istekler) == 2


def test_ag_hatasinda_izin_verilir():
    k, _ = kapi(patlasin=True)
    assert k.izin_var_mi("https://magaza.com/urun/x") is True


def test_200_gelen_kurallar_AYNEN_uygulanir():
    """Politikanın sınırı: dosya OKUNABİLİYORSA yasak yasaktır.

    Bu test, 4xx esnekliğinin 'robots.txt'yi umursama'ya kaymadığını korur.
    """
    k, _ = kapi("User-agent: *\nDisallow: /urun\n", kod=200)
    assert k.izin_var_mi("https://magaza.com/urun/x") is False


# ── kimlik ───────────────────────────────────────────────────────

def test_kendimizi_durustce_tanitiyoruz():
    """Tarayıcı taklidi burada YANLIŞ olurdu: robots.txt okumanın bütün
    anlamı açık kimlikle davranmaktır. Ayrıca `Python-urllib/3.x` kimliği
    WAF'lı sitelerde 403 yiyor ve kuralları hiç okuyamıyorduk."""
    k, istekler = kapi("User-agent: *\nAllow: /\n")
    k.izin_var_mi("https://magaza.com/urun/x")
    ua = istekler[0]["headers"]["User-Agent"]
    assert BOT_ADI in ua
    assert "http" in ua              # iletişim adresi taşımalı
    assert "Mozilla" not in ua       # tarayıcı taklidi YOK


def test_robots_adresi_dogru_kuruluyor():
    k, istekler = kapi("User-agent: *\nAllow: /\n")
    k.izin_var_mi("https://magaza.com/derin/yol/urun?x=1")
    assert istekler[0]["url"] == "https://magaza.com/robots.txt"


# ── kararsızlıkta izin ver ───────────────────────────────────────

def test_bos_robots_izin_verir():
    k, _ = kapi("")
    assert k.izin_var_mi("https://magaza.com/urun/x") is True


def test_bozuk_robots_izin_verir():
    k, _ = kapi("bu geçerli bir robots.txt değil {{{ ]]]")
    assert k.izin_var_mi("https://magaza.com/urun/x") is True


@pytest.mark.parametrize("url", ["", "bu-url-değil", "/yalnizca/yol"])
def test_ayristirilamayan_url_izin_verir(url):
    k, _ = kapi("User-agent: *\nDisallow: /\n")
    assert k.izin_var_mi(url) is True


def test_ic_ag_adresi_robots_indirmeye_calismaz():
    """robots.txt de bir dış istektir; SSRF kapısından geçmeli. Asıl
    engelleme zaten çekim anında yapılıyor."""
    k, istekler = kapi("User-agent: *\nDisallow: /\n")
    assert k.izin_var_mi("http://169.254.169.254/latest/") is True
    assert istekler == []               # istek HİÇ yapılmamalı


# ── önbellek ─────────────────────────────────────────────────────

def test_ayni_host_bir_kez_indirilir():
    """Her fiyat okumasında robots.txt indirmek, azaltmaya çalıştığımız
    yükü ikiye katlardı."""
    k, istekler = kapi("User-agent: *\nAllow: /\n")
    for n in range(5):
        k.izin_var_mi(f"https://magaza.com/urun/{n}")
    assert len(istekler) == 1


def test_farkli_hostlar_ayri_indirilir():
    k, istekler = kapi("User-agent: *\nAllow: /\n")
    k.izin_var_mi("https://a.com/x")
    k.izin_var_mi("https://b.com/x")
    assert len(istekler) == 2


def test_onbellek_suresi_dolunca_yeniden_okunur():
    k, istekler = kapi("User-agent: *\nAllow: /\n", onbellek_omru=0)
    k.izin_var_mi("https://magaza.com/x")
    k.izin_var_mi("https://magaza.com/y")
    assert len(istekler) == 2


# ── yönlendirme ve gövde sınırı (SSRF) ───────────────────────────
# `allow_redirects=True` ile yalnızca İLK adres doğrulanıyordu: halka açık
# bir host robots.txt'yi 302 ile 169.254.169.254'e yönlendirip SSRF
# kapısını atlatabiliyordu. Yönlendirmeler artık elle izleniyor.

@pytest.mark.parametrize("ic_hedef", [
    "http://127.0.0.1:8000/robots.txt",
    "http://169.254.169.254/latest/meta-data/",
    "http://[::1]/robots.txt",
])
def test_ic_aga_yonlendirme_izlenmez(ic_hedef):
    k, istekler = yonlendiren_kapi({
        "https://magaza.com/robots.txt": _yonlendir(ic_hedef),
        ic_hedef: lambda: _yanit("User-agent: *\nDisallow: /\n"),
    })
    # İç ağın içeriği (Disallow: /) karara KARIŞMAMALI: okunamadı = izin.
    assert k.izin_var_mi("https://magaza.com/urun/x") is True
    assert [i["url"] for i in istekler] == ["https://magaza.com/robots.txt"]
    assert all(i.get("allow_redirects") is False for i in istekler)


def test_ic_aga_yonlendirme_kisa_onbelleklenir(monkeypatch):
    """Güvensiz hedef 'okunamadı' gibi davranır: kısa (HATA_ONBELLEK_SN)
    önbellek. Yönlendirme geçici bir yanlış yapılandırma olabilir."""
    import keepmoney.robots as modul

    monkeypatch.setattr(modul, "HATA_ONBELLEK_SN", 0)
    k, istekler = yonlendiren_kapi({
        "https://magaza.com/robots.txt": _yonlendir("http://10.0.0.5/r.txt"),
    })
    k.izin_var_mi("https://magaza.com/a")
    k.izin_var_mi("https://magaza.com/b")
    assert len(istekler) == 2


def test_mesru_yonlendirme_izlenir():
    """https → başka halka açık host: kurallar oradan okunup uygulanır."""
    k, istekler = yonlendiren_kapi({
        "https://magaza.com/robots.txt":
            _yonlendir("https://cdn.magaza-statik.com/robots.txt", 301),
        "https://cdn.magaza-statik.com/robots.txt":
            lambda: _yanit("User-agent: *\nDisallow: /sepet\n"),
    })
    assert k.izin_var_mi("https://magaza.com/sepet/1") is False
    assert k.izin_var_mi("https://magaza.com/urun/1") is True
    assert [i["url"] for i in istekler] == [
        "https://magaza.com/robots.txt",
        "https://cdn.magaza-statik.com/robots.txt",
    ]


def test_goreli_yonlendirme_cozulur():
    k, istekler = yonlendiren_kapi({
        "https://magaza.com/robots.txt": _yonlendir("/tr/robots.txt"),
        "https://magaza.com/tr/robots.txt":
            lambda: _yanit("User-agent: *\nDisallow: /\n"),
    })
    assert k.izin_var_mi("https://magaza.com/urun/1") is False
    assert istekler[-1]["url"] == "https://magaza.com/tr/robots.txt"


def test_yonlendirme_siniri_asilinca_birakilir():
    """Sonsuz döngü (a → b → a ...) sınırda kesilir; okunamadı = izin."""
    k, istekler = yonlendiren_kapi({
        "https://magaza.com/robots.txt": _yonlendir("https://magaza.com/b"),
        "https://magaza.com/b": _yonlendir("https://magaza.com/robots.txt"),
    })
    assert k.izin_var_mi("https://magaza.com/urun/1") is True
    assert len(istekler) == aglar.MAKS_YONLENDIRME + 1


class _SayanAkis(io.BytesIO):
    """Kaç bayt OKUNDUĞUNU sayan akış — kapandıktan sonra da sorulabilir."""

    okunan = 0

    def read(self, n=-1):
        parca = super().read(n)
        self.okunan += len(parca)
        return parca


def test_buyuk_govde_kesilir():
    """Dev robots.txt (ya da sıkıştırma bombası) belleği bitirmemeli.
    Sınırdan önceki kurallar yine de uygulanır (Google da böyle yapar)."""
    dev = b"User-agent: *\nDisallow: /gizli\n" + b"#" * (ROBOTS_MAKS_BAYT * 4)
    akislar: list[_SayanAkis] = []

    def uret():
        y = _yanit()
        y.raw = _SayanAkis(dev)
        akislar.append(y.raw)
        return y

    k, istekler = yonlendiren_kapi({"https://magaza.com/robots.txt": uret})
    assert k.izin_var_mi("https://magaza.com/gizli/x") is False
    assert akislar[0].okunan <= ROBOTS_MAKS_BAYT + 64 * 1024
    assert istekler[0].get("stream") is True
