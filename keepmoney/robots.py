"""robots.txt saygısı.

NEDEN VAR: bu ürün başkalarının sitelerinden veri okuyor. `robots.txt`
teknik bir zorunluluk değil — kimse zorlamaz — ama site sahibinin açıkça
ifade ettiği iradedir. Yok saymak iki şeye mal olur: IP'nin kalıcı olarak
engellenmesi (ürünün tamamen çalışmaz hâle gelmesi) ve savunulabilir bir
konumun kaybı.

TASARIM:
  • Kuralları `RobotsKurallari` (RFC 9309: joker, `$`, en uzun eşleşme)
    ÇÖZÜMLER; indirmeyi kendimiz yapıyoruz, sebebi aşağıda (bkz. "Neden kendi
    indirmemiz"). `urllib.robotparser` joker/`$` bilmediği için bırakıldı.
  • Sonuç host başına ÖNBELLEKLENİR: her fiyat okumasında robots.txt
    indirmek, korumaya çalıştığımız yükü ikiye katlardı. Başarısız denemeler
    KISA ömürlü önbelleklenir — geçici bir arıza bir günlük yasağa dönüşmesin.
  • İndirme SSRF kapısından geçer (`aglar.guvenli_mi`) — robots.txt de sonuçta
    kullanıcının verdiği bir adrese yapılan istektir.

NEDEN KENDİ İNDİRMEMİZ (gerçek bir hatadan öğrenildi):
  `RobotFileParser.read()` iki şeyi birden yanlış yapıyordu.

  1) İsteği `Python-urllib/3.x` kimliğiyle atıyor. Hepsiburada ve n11 gibi
     WAF'lı siteler bu kimliğe robots.txt için bile 403 dönüyor. Kendimizi
     dürüstçe tanıtmak (bot adı + iletişim adresi) hem nezaket kuralıdır hem
     de kuralları GERÇEKTEN okuyup uyabilmemizin tek yolu.

  2) 401/403 gördüğünde `disallow_all = True` yapıyor — yani "her şey yasak".
     Bu 1996 taslağının davranışı. RFC 9309 §2.3.1.3 bunun tersini söyler:
     robots.txt 4xx ile gelmiyorsa KISITLAMA BEYAN EDİLMEMİŞ demektir ve
     tarayıcı kaynaklara erişebilir.

  Sonuç, ilk gerçek link denemesinde görüldü: Türkiye'nin en büyük iki
  pazaryeri "robots.txt yasaklıyor" diye elendi. Oysa o siteler hiçbir şey
  yasaklamamıştı — WAF'ları robots.txt dosyasının kendisini vermemişti.
  Beyan edilmemiş bir yasağı varsaymak, ürünün yarısını sebepsiz kapatmaktı.

  BU, "robots.txt'yi umursama" DEMEK DEĞİLDİR: 200 ile gelen her kural
  aynen uygulanır. Sitenin gerçek iradesi ayrıca çekim anında da görülür —
  403/429 dönen kaynak `engel_mi` ile yakalanır, throttle cezası yer ve
  ısrar edilmez.
"""
from __future__ import annotations

import re
import threading
import time
from urllib.parse import quote, unquote, urlparse, urlunparse

import requests

from . import siteler
from .aglar import guvenli_mi
from .ayarlar import ayarlar
from .cekici import sinirli_oku, yonlendirmeleri_izle
from .gunluk import log

logger = log("keepmoney.robots")

# Bot kimliğimiz. `robots.txt`te bize özel kural yazılabilsin diye ayrı bir
# ad taşıyoruz; site sahibi istediğinde yalnızca bizi engelleyebilmeli.
BOT_ADI = "KeepMoneyBot"

# Önbellek ömrü: robots.txt nadiren değişir, günde bir kez bakmak fazlasıyla
# yeterli ve site başına ek yükü ihmal edilebilir kılıyor.
ONBELLEK_OMRU_SN = 24 * 3600

# Okunamayan robots.txt KISA süre önbelleklenir. 24 saat beklemek, beş
# dakikalık bir sunucu arızasını bir günlük veri kaybına çevirirdi.
HATA_ONBELLEK_SN = 15 * 60

# Hız sınırı (429) yanıtı için üst sınır: 24 saat değil, en çok bir saat.
# 5xx zaten `HATA_ONBELLEK_SN` (15 dk) ile bunun altında kalıyor.
GECICI_HATA_ONBELLEK_SN = 3600

ZAMAN_ASIMI_SN = 10

# robots.txt'den okunacak azami bayt. RFC 9309 §2.5: tarayıcı EN AZ 500 KiB
# işlemeli; üstü atılabilir. Sınırsız okuma, saldırganın robots.txt'siyle
# worker belleğini doldurmasına izin verirdi.
MAKS_ROBOTS_BAYT = 512 * 1024


def _kimlik() -> str:
    """Dürüst bot kimliği: kim olduğumuz ve nereden ulaşılacağı.

    Site sahibi logunda bizi görüp ya kural yazabilmeli ya da iletişime
    geçebilmeli. Tarayıcı taklidi yapmak burada YANLIŞ olurdu — robots.txt
    okumanın bütün anlamı açık kimlikle davranmaktır.
    """
    return f"{BOT_ADI}/1.0 (+{ayarlar().site_adresi})"


class RobotsKurallari:
    """Ayrıştırılmış robots.txt — RFC 9309 eşleştirmesi.

    `urllib.robotparser` kullanılmıyor: joker `*` ve satır sonu `$` kalıplarını
    bilmiyor (`Disallow: /*?sort=` hiçbir şeyi engellemiyordu — fail-open) ve
    kuralları DOSYA SIRASIYLA ilk eşleşmeye göre değerlendiriyor; RFC'ye göre
    EN UZUN eşleşen kural kazanır, eşitlikte Allow.

    Grup seçimi: adımız (`BOT_ADI`) bir `User-agent` belirteciyle başlıyorsa
    (büyük/küçük harf duyarsız) o gruplar, yoksa `*` grupları geçerlidir. Aynı
    ajana ait birden çok grup birleştirilir (RFC §2.2.1).
    """

    def __init__(self, satirlar: list[str], ajan: str = BOT_ADI):
        ajan = ajan.lower()
        # Her grup: (ajan belirteçleri, [(allow_mi, yol)]). Ardışık
        # `User-agent` satırları tek grubu paylaşır; kural satırı gelince
        # grup "başlamış" olur ve sonraki `User-agent` yeni grup açar.
        gruplar: list[tuple[list[str], list[tuple[bool, str]]]] = []
        mevcut: tuple[list[str], list[tuple[bool, str]]] | None = None
        basladi = False
        for ham in satirlar:
            alan, ayrac, deger = ham.split("#", 1)[0].strip().partition(":")
            if not ayrac:
                continue
            alan, deger = alan.strip().lower(), deger.strip()
            if alan == "user-agent":
                if mevcut is None or basladi:
                    mevcut = ([], [])
                    gruplar.append(mevcut)
                    basladi = False
                mevcut[0].append(deger.lower())
            elif alan in ("allow", "disallow") and mevcut is not None:
                basladi = True
                if deger:                      # boş Disallow: kısıtlama yok
                    # HAM saklanır: kural sözdizimi (`*`, sondaki `$`) ancak
                    # kodlanmamış karakterlerdir; normalleştirme `_derle`'de
                    # sözdizimi ayrıldıktan SONRA yapılır (RFC 9309 §2.2.3).
                    mevcut[1].append((alan == "allow", deger))
            # sitemap, crawl-delay vb. yok sayılır

        # Adımızı içeren bir grup VARSA yalnızca onlar geçerlidir (kuralsız
        # olsa bile: `User-agent: KeepMoneyBot` + boş `Disallow:` her şeye izin
        # verir); yoksa `*` grupları.
        secilen = [g for g in gruplar
                   if any(a and a != "*" and ajan.startswith(a)
                          for a in g[0])]
        if not secilen:
            secilen = [g for g in gruplar if "*" in g[0]]
        self._kurallar = self._derle(
            [k for _, kurallar in secilen for k in kurallar])

    @staticmethod
    def _derle(kurallar: list[tuple[bool, str]]):
        out = []
        for izin, yol in kurallar:
            # Önce HAM metinde sözdizimini ayır (sondaki `$`, `*` ile böl);
            # her parça ANCAK SONRA normalleştirilip kaçışlanır: kodlu `%24`
            # ve `%2A` böylece joker/çapa değil, harfi harfine karakter olur.
            capali = yol.endswith("$")
            govde = yol[:-1] if capali else yol
            parcalar = [_yol_normalle(p) for p in govde.split("*")]
            desen = ".*".join(re.escape(p) for p in parcalar)
            # Uzunluk: normalleşmiş kural metni (`*` ve çapa dahil)
            uzunluk = len("*".join(parcalar)) + (1 if capali else 0)
            out.append((izin, uzunluk, re.compile(
                desen + (r"\Z" if capali else ""), re.DOTALL)))
        return out

    def izinli_mi(self, url: str) -> bool:
        """En uzun eşleşen kural kazanır; eşitlikte Allow; eşleşme yoksa izin."""
        p = urlparse(url)
        hedef = _yol_normalle(urlunparse(("", "", p.path or "/", p.params,
                                          p.query, "")))
        en_uzun, izin = -1, True
        for kural_izni, uzunluk, desen in self._kurallar:
            if not desen.match(hedef):
                continue
            if uzunluk > en_uzun or (uzunluk == en_uzun and kural_izni):
                en_uzun, izin = uzunluk, kural_izni
        return izin


def _yol_normalle(yol: str) -> str:
    """Yüzde kodlamayı iki tarafta AYNI biçime getirir ('/a b' ≡ '/a%20b';
    '%2A' ≡ '*', '%24' ≡ '$'). Kural tarafında `*`/`$` sözdizimi bu
    fonksiyondan ÖNCE ayrılmış olmalıdır (bkz. `_derle`): burada çözülen
    karakterler artık harfi harfinedir."""
    return quote(unquote(yol), safe="/?&=:@+$,;!~*'()-._")


class RobotsKapisi:
    """Host başına robots.txt kuralları. Süreç ömrü boyunca tekil olmalı."""

    def __init__(self, onbellek_omru: int = ONBELLEK_OMRU_SN):
        self.onbellek_omru = onbellek_omru
        self._kilit = threading.Lock()
        # host → (okuyucu | None, ne zaman alındı, ömür). None = kural yok.
        self._onbellek: dict[str, tuple[object | None, float, float]] = {}

    def _oku(self, taban: str) -> tuple[object | None, float]:
        """robots.txt indirir.

        Dönüş: (okuyucu | None, önbellek ömrü). None = uygulanacak kural yok.

        Yönlendirmeler çekicinin döngüsüyle (`yonlendirmeleri_izle`) TEK TEK
        izlenir ve her adım SSRF kapısından geçer: eskiden
        `allow_redirects=True` ile saldırganın robots.txt'si 302 ile
        169.254.169.254'e ya da iç ağa yönlendirebiliyordu (kör SSRF).
        Güvensiz adım, zincir sınırı ve süre bütçesi aşımı "alınamadı"
        yoluna düşer.
        """
        url = f"{taban}/robots.txt"
        kimlik = {"User-Agent": _kimlik()}
        try:
            yanit = yonlendirmeleri_izle(
                requests.get, url, lambda _u: kimlik, ZAMAN_ASIMI_SN)
            if yanit is None:
                raise ValueError("çok fazla yönlendirme")
            if yanit.status_code == 200:
                ham = sinirli_oku(yanit, MAKS_ROBOTS_BAYT, ZAMAN_ASIMI_SN)
            else:
                yanit.close()                # gövdesine bakılmıyor
        except Exception as e:
            logger.debug("robots_okunamadi", taban=taban, hata=str(e))
            return None, HATA_ONBELLEK_SN

        if yanit.status_code == 200:
            # RFC 9309 §2.3: robots.txt UTF-8'dir. `-sig`: baştaki BOM ilk
            # satırı ("User-agent") bozup ilk grubu yok saydırmasın.
            okuyucu = RobotsKurallari(
                ham.decode("utf-8-sig", errors="replace").splitlines())
            return okuyucu, self.onbellek_omru

        if yanit.status_code == 429:
            # 4xx ama "beyan yok" DEĞİL: hız sınırı, geçici bir durum. 24 saat
            # önbellekleyip o süre boyunca dosyayı hiç okumamak, sonradan
            # yayımlanan bir yasağı bir gün boyunca kaçırmak demekti.
            logger.warning("robots_hiz_siniri", taban=taban)
            return None, GECICI_HATA_ONBELLEK_SN

        if 400 <= yanit.status_code < 500:
            # RFC 9309 §2.3.1.3: dosya yoksa/erişilemiyorsa kısıtlama BEYAN
            # EDİLMEMİŞTİR. 403 çoğu zaman WAF'ın bilinmeyen istemciyi
            # elemesidir, sitenin taramaya dair bir kararı değil.
            logger.info("robots_beyan_yok", taban=taban,
                        kod=yanit.status_code)
            return None, self.onbellek_omru

        # 5xx / 429: geçici. Kısa önbellek, yakında yeniden dene.
        logger.warning("robots_gecici_hata", taban=taban,
                       kod=yanit.status_code)
        return None, HATA_ONBELLEK_SN

    def _okuyucu_getir(self, taban: str):
        simdi = time.monotonic()
        with self._kilit:
            girdi = self._onbellek.get(taban)
            if girdi and simdi - girdi[1] < girdi[2]:
                return girdi[0]

        okuyucu, omur = self._oku(taban)    # ağ çağrısı kilit DIŞINDA
        with self._kilit:
            self._onbellek[taban] = (okuyucu, simdi, omur)
        return okuyucu

    def izin_var_mi(self, url: str) -> bool:
        """Bu URL taranabilir mi?

        Kararsız kalınan her durumda True döner — robots.txt bir yasak
        beyanıdır; beyan yoksa yasak da yoktur.
        """
        # Çekimle AYNI adres: robots.txt de yalnızca www'lu adreste olabilir.
        url = siteler.cekim_adresi(url)
        p = urlparse(url)
        if not p.scheme or not p.hostname:
            return True
        taban = f"{p.scheme}://{p.netloc}"

        # robots.txt'nin kendisi de bir dış istektir: SSRF kapısından geçmeli.
        if not guvenli_mi(f"{taban}/robots.txt"):
            return True                     # asıl engelleme çekim anında

        okuyucu = self._okuyucu_getir(taban)
        if okuyucu is None:
            return True

        try:
            return bool(okuyucu.izinli_mi(url))
        except Exception:
            return True

    def temizle(self) -> None:
        with self._kilit:
            self._onbellek.clear()
