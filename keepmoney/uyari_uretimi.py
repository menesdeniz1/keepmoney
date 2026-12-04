"""Uyarı üretimi — taramanın son adımı.

`worker.Tarayici` ürünün fiyatını işledikten sonra izleyicilere uyarı
üretir: HEDEF/ACİL, YÜZDE, DIP, SAHTE_INDIRIM, ALIM_SONRASI, SET_HEDEF ve
ürün seviyesinde KAYNAK_BOZUK. Kurallar, bekleme frenleri, sessiz saat
ertelemesi ve uyarı metni burada; okuma, kira ve aralık `worker.py`'de.

Biçim: `UyariUretici` bir karışımdır (mixin), `Tarayici` ondan türer.
Karışımın taşıyıcıdan beklediği yalnızca iki şey vardır — `db` oturumu ve
`_okuma_gecmisi(product_id)` (uyari_uret'e geçmiş verilmediğinde). Bu modül
`worker`'ı içe aktarmaz.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from . import analiz, olcumler
from .fiyat import ek_dahil_metni, ek_maliyetle, kisa_tl, tl
from .models import Alert, Product, Source, Watch
from .servisler import izleme as izleme_svc
from .servisler import setler as set_svc
from .servisler import urun as urun_svc
from .zaman import sessiz_saat_bitisi, sessiz_saat_mi, tr_gun, utc_simdi

# Log olayları taşımadan önceki adla aynı kalsın diye worker'ın kaydedicisi.
log = logging.getLogger("keepmoney.worker")

# ── Bildirim politikası ──────────────────────────────────────────
# Aynı uyarı bu süre geçmeden tekrarlanmaz. Yalnızca SET bütçe uyarısı
# (`_tek_set_uyarisi`) için — HEDEF/YÜZDE'nin kendi bekleme süresi BACKLOG
# E4'ten itibaren `Watch.yeniden_kur_gun` (kullanıcı seçimi, gün cinsinden,
# bkz. `YENIDEN_KUR_VARSAYILAN_GUN`). Setlerin kendi `yeniden_kur_gun`ü
# yok (F epiği), bu yüzden set bildirimleri hâlâ bu sabit süreyi kullanır.
HATIRLATMA_DK = 240                  # 4 saat

# BACKLOG E4: kullanıcı `yeniden_kur_gun`u hiç seçmediyse (None) bu
# varsayılan uygulanır — E1'in kendi şema yorumunda yazılıydı ("varsayılan
# 7"). Eski `HATIRLATMA_DK` (4 saat) HEDEF/YÜZDE için ÇOK sıktı; Keepa'nın
# "günde bir" felsefesine yakın bir varsayılana geçildi. Sabit ve etkin gün
# kuralı saf alan katmanında (`analiz.yeniden_kur_etkin_gun`, Kontrol
# noktası 2); ad burada da erişilebilir kalsın diye içe aktarılır.
YENIDEN_KUR_VARSAYILAN_GUN = analiz.YENIDEN_KUR_VARSAYILAN_GUN

# Cooldown içinde olsa bile fiyat bu kadar daha düşerse yeniden bildir.
# `yeniden_kur_gun == 0` ("hiç") bu istisnayı da KAPSAR — kullanıcı açıkça
# "bir daha rahatsız etme" dedi.
EK_DUSUS_YUZDE = 3.0

# Aynı izlemeye bu süre içinde ikinci bir DIP (K80'den beri SAHTE_INDIRIM de)
# uyarısı gitmez (bkz. `_yakin_uyari_var`). Şemada bu türlere özel bekleme
# alanı yok; son kayıt `Alert` tablosundan okunur.
DIP_BEKLEME_SAAT = 24

# "Aldım"dan sonraki uyarı penceresi (E1; bkz. `_alim_sonrasi_uyarisi`).
# Kural ve gün sayısı serviste (`servisler/izleme.py`); ad burada da
# erişilebilir kalsın diye içe aktarılır.
ALIM_SONRASI_GUN = izleme_svc.ALIM_SONRASI_GUN

# Sessiz saatler (Türkiye saati): uyarı yazılır, Telegram iletimi bitişe
# ertelenir. ACİL eşiği bunu deler.
SESSIZ_BASLANGIC, SESSIZ_BITIS = 0, 8

# ── Bozuk kaynak eşikleri ────────────────────────────────────────
# Kullanıcıya "bu ürünün fiyatını artık okuyamıyorum" demeden önce kaç tur
# beklenir. Tek turluk arıza gürültüdür (site bakımda olabilir); ÜST ÜSTE
# tekrarlayan arıza haberdir.
BOZUK_HATA_ESIGI = 3                 # üst üste indirilemeyen sayfa
BOZUK_SUPHE_ESIGI = 2                # üst üste yapısal olarak saçma fiyat


def govde_notlari(urun: Product, *, tek_satici: bool = True) -> list[str]:
    """Uyarı gövdesinin sonuna eklenen not satırları, sırayla: F7 kural
    sağlığı notu ("⚠️ …"; fiyatı veren kaynağın sağlık cümlesi), sonra F6
    tek satıcı notu. Geçerli olmayan not listede yer almaz. Cümleler ve
    seçim `urun_svc`'de (bot kartı ve CLI ile aynı). Yalnızca metin: hangi
    uyarının üretildiğini değiştirmez.

    `tek_satici=False`: yalnızca sağlık notu (SAHTE_INDIRIM gövdesi tek
    satıcı notu taşımaz)."""
    notlar = []
    saglik = urun_svc.urun_saglik_notu(urun)
    if saglik:
        notlar.append(f"⚠️ {saglik}")
    if tek_satici:
        not_ = urun_svc.tek_satici_cumlesi(urun_svc.pazar_ozeti(urun))
        if not_:
            notlar.append(not_)
    return notlar


def _not_satirlari(notlar: list[str]) -> str:
    """Notları gövdeye eklenecek metne çevirir: her not ayrı satırda."""
    return "".join(f"\n{n}" for n in notlar)


class UyariUretici:
    """`Tarayici`'nin uyarı üreten yarısı (karışım). Taşıyıcı `db` ve
    `_okuma_gecmisi`'ni sağlar."""

    db: Session

    if TYPE_CHECKING:
        def _okuma_gecmisi(self, product_id: int) -> list[analiz.Okuma]: ...

    # ── uyarı üretimi ────────────────────────────────────────────

    def uyari_uret(self, urun: Product, eski_fiyat: float | None,
                   gecmis: list[analiz.Okuma] | None = None,
                   baglam: analiz.Baglam | None = None,
                   fiyat_okundu: bool = True) -> int:
        """Ürünün fiyatı güncellendikten sonra izleyicilere uyarı üretir.

        Uyarı KİŞİSELDİR: aynı fiyat düşüşü, hedefi 50.000 olan kullanıcı için
        alarm, hedefi 40.000 olan için değildir. Bu yüzden döngü Watch üstünde.

        `gecmis` ve `baglam` dışarıdan verilebilir: `urun_tara` ikisini de
        bir kez hesaplayıp buraya, `_sonraki_aralik`e ve (BACKLOG A2)
        `Product` sütunlarına geçirir. Burada `baglam=None` verilirse (örn.
        bu metot tek başına çağrılırsa) kendi hesabını yapar — eski davranış
        korunur.

        `fiyat_okundu=False`: fiyat bu tur OKUNAMADI, `guncel_fiyat` bayat.
        Fiyata dayalı uyarıların hiçbiri üretilmez; yalnızca set uyarısı
        değerlendirilir.
        """
        fiyat = urun.guncel_fiyat
        if fiyat is None:
            return 0

        okumalar = self._okuma_gecmisi(urun.id) if gecmis is None else gecmis
        if baglam is None:
            baglam = analiz.fiyat_baglami(okumalar, fiyat)
        dip_kirildi, onceki_dip, _ = analiz.dip_kirildi_mi(okumalar, fiyat)

        uretilen = 0
        for w in self.db.query(Watch).filter(
                Watch.product_id == urun.id, Watch.aktif.is_(True)).all():
            uretilen += self._watch_uyarilari(
                w, urun, fiyat, eski_fiyat, baglam, dip_kirildi, onceki_dip,
                fiyat_okundu=fiyat_okundu)
        return uretilen

    def _watch_uyarilari(self, w: Watch, urun: Product, fiyat: float,
                         eski_fiyat: float | None, baglam, dip_kirildi: bool,
                         onceki_dip: float | None,
                         fiyat_okundu: bool = True) -> int:
        simdi = utc_simdi()

        if w.sustur_bitis and w.sustur_bitis > simdi:
            return 0

        if not fiyat_okundu:
            # Bayat fiyatla ne hedef/acil ne yüzde ne dip ne sahte indirim:
            # bunların hepsi "fiyat ŞU AN bu" iddiasıdır. Sessiz saat kuralı
            # set uyarısı için olduğu gibi geçerli (acil bayrağı yok):
            # yazılır, iletimi sabaha ertelenir.
            return self._set_uyarisi(w, simdi, self._iletim_ertelemesi(simdi))

        if w.kilitli:
            # E1 — "aldım" denen ürüne fiyat uyarısı (hedef/acil, yüzde, dip,
            # sahte indirim) gitmez: kullanıcı artık bu ürünün fiyatını
            # beklemiyor. Set uyarısı sürer — üye sete ödenen fiyatla girer
            # (`setler.uye_fiyati`). Acil olamayacağı için sessiz saat
            # kuralı normal: yazılır, iletimi ertelenir.
            #
            # Tek istisna ALIM_SONRASI: alımdan sonraki ilk günlerde fiyat
            # ödenenin altına inerse BİR kez haber verilir (iade/fiyat farkı
            # fırsatı). `son_bildirim_*`a dokunulmaz.
            erteleme = self._iletim_ertelemesi(simdi)
            uretilen = self._alim_sonrasi_uyarisi(w, urun, fiyat, simdi, erteleme)
            return uretilen + self._set_uyarisi(w, simdi, erteleme)

        # F5 — hedef/acil ETKİN fiyatla (ürün fiyatı + ek maliyet; kural
        # `izleme_svc.etkin_fiyat`). `_hatirlatma_zamani` ve
        # `son_bildirim_fiyat` HAM kalır: HEDEF ve YUZDE ortak freni
        # kullanıyor, biri etkin biri ham yazılırsa "ek düşüş"
        # karşılaştırması bozulur.
        etkin = ek_maliyetle(fiyat, w.ek_maliyet)
        acil = bool(w.acil_fiyat and etkin <= w.acil_fiyat)
        hedefte = bool(w.hedef_fiyat and etkin <= w.hedef_fiyat)

        # BACKLOG E2: mutlak hedefi BİLMEYEN kullanıcının doğal ifadesi
        # ("%15 düşerse haber ver"). Referans 90 GÜNLÜK MEDYAN — "en son
        # gördüğüm fiyat" referans alınırsa yükselip düşen fiyat sahte
        # uyarı üretir (E1'in model yorumunda not edilen gerekçe). Medyan
        # az veriyle güvenilmez — `analiz.UYARI_EN_AZ_GUN` şartı DIP kuralıyla
        # AYNI eşik (arayüzün yüzde kilidi de bu sabitten, T4).
        yuzde_esik_asildi = bool(
            w.dusus_yuzdesi and baglam
            and baglam.gun_sayisi >= analiz.UYARI_EN_AZ_GUN
            and baglam.medyan90 > 0
            and fiyat <= baglam.medyan90 * (1 - w.dusus_yuzdesi / 100)
        )

        # SESSİZ SAAT uyarının YAZILMASINI değil Telegram'a İLETİMİNİ yönetir
        # (MIMARI K69). Uyarı her saatte yazılır — web'de ve CLI'da
        # hemen görünür, bekleme frenleri (`son_bildirim_ts`, DIP 24 saat,
        # set 4 saat) de işler, yani sabah aynı olay için ikinci uyarı
        # çıkmaz. Sessiz saatte yazılan normal uyarı `iletim_sonrasi` ile
        # sessiz saatin bitişine ertelenir; gönderici o ana kadar seçmez.
        # ACİL geçişte erteleme yok: o geçişin bütün uyarıları hemen gider.
        # "ACİL geçiş" = ACİL uyarısı GERÇEKTEN yazıldı (aşağıda); eşikte olup
        # fren yüzünden yazılmadıysa gece ertelemesi sürer.
        #
        # Eskiden uyarı hiç yazılmıyordu ("durum güncellenmediği için sabah
        # kendiliğinden tetiklenir" varsayımı). Worker elle açıldığı için
        # sabah taraması çoğu zaman yoktu ve olay kayboluyordu.
        erteleme = self._iletim_ertelemesi(simdi)

        uretilen = 0

        # Bildirim metni TEK YERDEN üretilir (analiz.yorum) — aynı cümle
        # web kartında, bot mesajında ve e-postada birebir aynı çıksın.
        aciklama = analiz.yorum(baglam, fiyat)
        notlar = _not_satirlari(govde_notlari(urun))

        # Sıra acil → hedef → yüzde → dip (BACKLOG E2) — `elif` zinciri
        # AYNI taramada birden fazla uyarı çıkmasını engelliyor. Acil'in
        # kendi dalı YOK: `acil_fiyat` her zaman `hedef_fiyat`ın altında
        # kurulur (arayüz/bot bunu zorunlu kılar), yani acil'e inen fiyat
        # hedefe de inmiş demektir — `acil` burada yalnızca HEDEF dalının
        # emoji/cooldown'unu değiştiren bir BAYRAK.
        if hedefte and self._hatirlatma_zamani(w, fiyat, simdi, acil):
            onek = "🚨 ACİL — " if acil else "🎯 "
            if acil:
                erteleme = None
                # ACİL sessiz saati bu izleme için DELER: gece ertelenmiş
                # uyarıları (ör. 02:00'nin "🎯 45.000"i) 08:00'de eski
                # fiyatla tek başına gitmesin, ACİL ile birlikte şimdi
                # gitsin (gönderici `created_at` sırasıyla iletir).
                self._ertelenmisleri_serbest_birak(w, simdi)
            self._uyari_ekle(
                w, "HEDEF", f"{onek}{urun.ad}",
                f"{ek_dahil_metni(fiyat, w.ek_maliyet)} (hedef {tl(w.hedef_fiyat)}) · "
                f"{urun.guncel_satici}\n{aciklama}{notlar}",
                simdi=simdi, iletim_sonrasi=erteleme)
            w.son_bildirim_ts = simdi
            w.son_bildirim_fiyat = fiyat
            uretilen += 1

        elif yuzde_esik_asildi and self._hatirlatma_zamani(w, fiyat, simdi, False):
            gercek_dusus = (baglam.medyan90 - fiyat) / baglam.medyan90 * 100
            self._uyari_ekle(
                w, "YUZDE", f"📉 {urun.ad} medyanın %{w.dusus_yuzdesi} altına düştü",
                f"{tl(fiyat)} — 90 günlük medyan {tl(baglam.medyan90)}'ın "
                f"%{gercek_dusus:.0f} altında · {urun.guncel_satici}\n{aciklama}"
                f"{notlar}",
                simdi=simdi, iletim_sonrasi=erteleme)
            w.son_bildirim_ts = simdi
            w.son_bildirim_fiyat = fiyat
            uretilen += 1

        # Hedefe inmese bile haber değeri olan olay — ürünün ana vaadi bu.
        # `dip_kirildi` gün boyunca HER taramada True kalır (bugün hariç
        # tutulan dip kırılmış olarak durur) ve bu dalın bekleme süresi
        # yoktu: fiyat hiç değişmese de her tur yeni DIP uyarısı yazılıyordu.
        # Gün şartı, kapsama ve 24 saatlik tür freni
        # `_tarihsel_uyari_serbest`te (SAHTE_INDIRIM ile ortak, MIMARI K80);
        # "aynı düşüş bir kez" (K77) yalnızca DIP'te.
        elif (dip_kirildi and onceki_dip
              and self._tarihsel_uyari_serbest(w, "DIP", baglam, simdi)
              and not self._ayni_fiyat_icin_bildirildi(w, fiyat, simdi)):
            sure = baglam.en_dusuk_gun
            baslik = (f"📉 {urun.ad} son {sure} günün en düşüğünde"
                      if sure >= 7 else f"📉 {urun.ad} dip kırdı")
            self._uyari_ekle(
                w, "DIP", baslik,
                f"{tl(fiyat)} — önceki dip {tl(onceki_dip)} · "
                f"{urun.guncel_satici}\n{aciklama}{notlar}",
                simdi=simdi, iletim_sonrasi=erteleme)
            uretilen += 1

        # K80 — SAHTE_INDIRIM DIP'in gün şartı, kapsama koşulu ve 24 saatlik
        # tür freniyle. K77 freni BURADA YOK: "hedefe indi ama indirim sahte"
        # HEDEF/YUZDE'nin tekrarı değil tamamlayıcısıdır; aynı turda ikisi
        # birlikte yazılabilir.
        if (baglam and baglam.sahte_indirim and eski_fiyat
                and fiyat < eski_fiyat
                and self._tarihsel_uyari_serbest(w, "SAHTE_INDIRIM", baglam,
                                                 simdi)):
            self._uyari_ekle(
                w, "SAHTE_INDIRIM", f"🎭 {urun.ad} — sahte indirim",
                f"Fiyat {tl(eski_fiyat)} → {tl(fiyat)} düştü ama 90 günün "
                f"medyanı {tl(baglam.medyan90)}. Önce şişirilmiş olabilir."
                f"{_not_satirlari(govde_notlari(urun, tek_satici=False))}",
                simdi=simdi, iletim_sonrasi=erteleme)
            uretilen += 1

        uretilen += self._set_uyarisi(w, simdi, erteleme)
        return uretilen

    @staticmethod
    def _iletim_ertelemesi(simdi: datetime) -> datetime | None:
        """Sessiz saatteysek uyarının iletileceği an (sessiz saatin bitişi),
        değilsek None (hemen).

        "Sessiz saatte mi" kararı `sessiz_saat_mi`'ye sorulur (testler saati
        onunla sabitliyor); bitiş anı geçişin TEK `simdi`'sinden hesaplanır.
        İkisi bir an ayrışırsa (sınırda) `sessiz_saat_bitisi` None döner →
        erteleme yok: sınırdaki (00:00 / 08:00) bir uyarı hemen iletilir."""
        if not sessiz_saat_mi(SESSIZ_BASLANGIC, SESSIZ_BITIS):
            return None
        return sessiz_saat_bitisi(SESSIZ_BASLANGIC, SESSIZ_BITIS, simdi)

    def _hatirlatma_zamani(self, w: Watch, fiyat: float, simdi: datetime,
                           acil: bool) -> bool:
        """Mükerrer bildirim freni. ACİL cooldown beklemez ama kendi 3 saatlik
        freni vardır.

        BACKLOG E4: normal (HEDEF/YÜZDE) bekleme artık `w.yeniden_kur_gun`e
        (gün) göre — kullanıcı hiç seçmediyse `YENIDEN_KUR_VARSAYILAN_GUN`.
        `0` ("hiç") HEDEF/YUZDE için MUTLAK dur demektir: bir kez bildirildikten
        sonra bir daha ASLA — ek düşüş istisnası dahil, kullanıcı açıkça
        "rahatsız etme" dedi. ACİL eşiği ayrıca ve bilerek konmuş ikinci bir
        eşiktir: "hiç" iken ACİL, önceki bildirim ACİL düzeyinde DEĞİLSE (ör.
        900'de HEDEF, sonra 700'de ACİL) BİR kez gider; ACİL düzeyinde bir
        bildirimden sonra bir daha gitmez (3 saatlik tekrar ve ek düşüş
        istisnası yok).
        """
        if w.son_bildirim_ts is None:
            return True
        if w.yeniden_kur_gun == 0:
            if not acil:
                return False
            # `son_bildirim_fiyat` HAM yazılır; ACİL kararı ETKİN fiyatla
            # (`ek_maliyetle`) verilir — aynı terimle karşılaştırılır.
            onceki_acil = bool(
                w.son_bildirim_fiyat and w.acil_fiyat
                and ek_maliyetle(w.son_bildirim_fiyat, w.ek_maliyet)
                <= w.acil_fiyat)
            return not onceki_acil
        gecen = simdi - w.son_bildirim_ts
        if acil:
            # ACİL freni kullanıcıya HENÜZ ULAŞMAMIŞ bildirimi saymaz: gece
            # yazılıp sabaha ertelenen normal HEDEF de `son_bildirim_ts`i
            # günceller; fren onu sayarsa 03:00'teki ACİL bastırılır ve gece
            # hiçbir şey gitmezdi (K69).
            if self._son_fiyat_uyarisi_ertelenmis(w, simdi):
                return True
            return gecen > timedelta(hours=3)
        kur_gun = analiz.yeniden_kur_etkin_gun(w.yeniden_kur_gun)
        if gecen > timedelta(days=kur_gun):
            return True
        # Cooldown içinde olsa da fiyat belirgin şekilde daha düştüyse bildir
        if w.son_bildirim_fiyat:
            return fiyat <= w.son_bildirim_fiyat * (1 - EK_DUSUS_YUZDE / 100)
        return False

    def _son_fiyat_uyarisi_ertelenmis(self, w: Watch, simdi: datetime) -> bool:
        """Bu izlemenin EN SON HEDEF/YUZDE uyarısı (`created_at`, eşitlikte
        `id` azalan) hâlâ iletilmemiş VE ertelenmiş mi (`iletim_sonrasi >
        simdi`)?

        "Herhangi bir ertelenmiş uyarı" değil, bilerek EN SON HEDEF/YUZDE:
        `son_bildirim_ts`i yalnızca bu iki tür günceller. Böylece ACİL
        yazılıp serbest kalınca sonraki taramada fren yeniden işler; 3 saat
        içinde iletilmiş bir ACİL'den sonra araya giren ertelenmiş DIP/SET
        uyarısı da freni delmez."""
        son = (self.db.query(Alert.telegram_gonderildi, Alert.iletim_sonrasi)
               .filter(Alert.watch_id == w.id,
                       Alert.tur.in_(("HEDEF", "YUZDE")))
               .order_by(Alert.created_at.desc(), Alert.id.desc())
               .first())
        return bool(son and not son.telegram_gonderildi
                    and son.iletim_sonrasi is not None
                    and son.iletim_sonrasi > simdi)

    def _ertelenmisleri_serbest_birak(self, w: Watch, simdi: datetime) -> None:
        """Bu izlemenin hâlâ ertelenmiş ve iletilmemiş uyarılarını (tür
        ayırmadan) hemen iletilebilir yapar. Başka izlemelere dokunmaz."""
        (self.db.query(Alert)
         .filter(Alert.watch_id == w.id,
                 Alert.telegram_gonderildi.is_(False),
                 Alert.iletim_sonrasi.isnot(None),
                 Alert.iletim_sonrasi > simdi)
         .update({Alert.iletim_sonrasi: None}, synchronize_session="fetch"))

    def _alim_sonrasi_uyarisi(self, w: Watch, urun: Product, fiyat: float,
                              simdi: datetime,
                              erteleme: datetime | None) -> int:
        """"Aldıktan sonra ucuzladı" (E1): kilitli izlemede, alımdan sonraki
        `ALIM_SONRASI_GUN` gün içinde (sınır dahil) okunan fiyat ödenenin
        ALTINA inerse tek uyarı.

        Alım zamanı bilinmeyen kilit (`kilit_ts` boş — göçten önce ham API ile
        kurulmuş) ya da ödenen fiyatı olmayan kilit uyarı almaz. "Tek uyarı"
        `Alert` tablosundan sorulur: bu kilidin penceresinde (`created_at >=
        kilit_ts`) ALIM_SONRASI yazıldıysa bir daha yok. `vazgec` + yeniden
        `aldim` yeni `kilit_ts` ile yeni pencere açar. Kapatmak için izleme
        duraklatılır (duraklatılmış izleme taranmaz, uyarı almaz).

        Kilit, ödenen fiyat ve pencere denetimi `izleme_svc.alim_sonrasi_bitisi`
        (web ve CLI'nin "haber verilir" sözüyle aynı kural)."""
        if izleme_svc.alim_sonrasi_bitisi(w, simdi) is None:
            return 0
        # F5 — `kilitli_fiyat` ödenen toplamdır (ek maliyet dahil): bugünkü
        # fiyat da ek maliyetiyle karşılaştırılır.
        etkin = ek_maliyetle(fiyat, w.ek_maliyet)
        if not etkin < w.kilitli_fiyat:
            return 0
        onceki = self.db.query(Alert.id).filter(
            Alert.watch_id == w.id, Alert.tur == "ALIM_SONRASI",
            Alert.created_at >= w.kilit_ts,
        ).first()
        if onceki is not None:
            return 0
        # Gün TAKVİM günüdür (Türkiye): dün 22:00'de alınıp bu sabah okunan
        # düşüş "bugün" değil "1 gün"dür; aynı gün okunana "0 gün" denmez.
        gun = (tr_gun(simdi) - tr_gun(w.kilit_ts)).days
        sure = ("Bugün aldın" if gun <= 0
                else f"Alımın üzerinden {gun} gün geçti")
        self._uyari_ekle(
            w, "ALIM_SONRASI", f"🧾 {urun.ad} aldıktan sonra ucuzladı",
            f"Ödediğin {tl(w.kilitli_fiyat)}, şimdi {tl(etkin)}"
            f"{' (ek maliyet dahil)' if w.ek_maliyet else ''} "
            f"({tl(w.kilitli_fiyat - etkin)} daha ucuz) · "
            f"{urun.guncel_satici}\n"
            f"{sure}; iade ya da fiyat farkı için satıcıya bakabilirsin."
            f"{_not_satirlari(govde_notlari(urun))}",
            simdi=simdi, iletim_sonrasi=erteleme)
        return 1

    def _tarihsel_uyari_serbest(self, w: Watch, tur: str,
                                baglam: analiz.Baglam | None,
                                simdi: datetime) -> bool:
        """DIP ve SAHTE_INDIRIM'in ORTAK koşulları (MIMARI K80). İkisi de
        fiyatı GEÇMİŞLE kıyaslayan iddiadır; koşullar tek yerde ki dallar
        ayrışmasın. Tetikleyici olay (dip kırıldı / şişirilmiş fiyattan
        düşüş) çağıranda kalır.

        Sırayla:
        1. Bağlam var ve en az `analiz.UYARI_EN_AZ_GUN` okuma günü.
        2. Kapsama düşük değil (`baglam.dusuk_kapsama`, S3-a): aradaki
           günlerin fiyatı görülmediyse "geçmişe göre" iddiası kurulamaz.
           Kapsama bilinmiyorsa (`kapsam_gun == 0`) bu koşul engellemez.
        3. Son `DIP_BEKLEME_SAAT` içinde bu izlemeye AYNI türde uyarı
           gitmemiş (`_yakin_uyari_var`).

        K77'nin "aynı düşüş bir kez" freni (`_ayni_fiyat_icin_bildirildi`)
        burada DEĞİL, yalnızca DIP dalında: SAHTE_INDIRIM HEDEF/YUZDE'yi
        tekrarlamaz, tamamlar.
        """
        return bool(
            baglam
            and baglam.gun_sayisi >= analiz.UYARI_EN_AZ_GUN
            and not baglam.dusuk_kapsama
            and not self._yakin_uyari_var(w, tur, simdi))

    def _yakin_uyari_var(self, w: Watch, tur: str, simdi: datetime) -> bool:
        """Bu izleme için son `DIP_BEKLEME_SAAT` içinde `tur` uyarısı
        üretilmiş mi? Fren tür başınadır: DIP SAHTE_INDIRIM'i durdurmaz."""
        return self.db.query(Alert.id).filter(
            Alert.watch_id == w.id, Alert.tur == tur,
            Alert.created_at >= simdi - timedelta(hours=DIP_BEKLEME_SAAT),
        ).first() is not None

    @staticmethod
    def _ayni_fiyat_icin_bildirildi(w: Watch, fiyat: float,
                                    simdi: datetime) -> bool:
        """Bu izlemeye son `DIP_BEKLEME_SAAT` içinde HEDEF/YUZDE gittiyse ve
        o bildirimin fiyatı bugünkünden düşük ya da eşitse: DIP aynı düşüşü
        ikinci kez haber vermek olur (HEDEF sonrası taramada HEDEF freni
        tutarken DIP zincirin sonraki halkasında yazılıyordu). Fiyat
        bildirilenin ALTINA inerse yeni bir olaydır; DIP'in kendi koşulları
        ve 24 saatlik freni (`_yakin_uyari_var`) işler. 24 saatten
        eski bildirim sayılmaz: o fiyat artık bir önceki olaydır.
        Yalnızca DIP'e uygulanır, SAHTE_INDIRIM'e değil (K80).
        """
        return bool(
            w.son_bildirim_ts and w.son_bildirim_fiyat
            and simdi - w.son_bildirim_ts < timedelta(hours=DIP_BEKLEME_SAAT)
            and fiyat >= w.son_bildirim_fiyat)

    def _set_uyarisi(self, w: Watch, simdi: datetime,
                     erteleme: datetime | None = None) -> int:
        """İzlemenin ÜYESİ OLDUĞU setlerin toplamı bütçenin altına indi mi?

        Bir izleme BİRDEN ÇOK sette olabilir (bkz. models.set_uyeleri) ve her
        set kendi bütçesini ayrı takip eder — "PC Toplama" 150.000'in altına
        inerken "Kara Cuma" 200.000'i aşıyor olabilir. Bu yüzden setler tek
        tek değerlendiriliyor ve ikisi de hedefteyse İKİ uyarı gider: farklı
        bütçelerin tutması ayrı bilgidir.

        Bekleme sayacı (`son_bildirim_ts`) SETİN üstünde duruyor, izlemenin
        değil — yani aynı set, farklı ürünleri üzerinden tekrar tekrar
        bildirim yollamıyor.

        `erteleme`: uyarının Telegram'a iletilebileceği en erken an (sessiz
        saat), None = hemen.
        """
        return sum(self._tek_set_uyarisi(w, s, simdi, erteleme)
                   for s in w.setler)

    def _tek_set_uyarisi(self, w: Watch, s, simdi: datetime,
                         erteleme: datetime | None = None) -> int:
        """Tek bir set için: toplam bütçenin altında mı, uyarı gitmeli mi?

        Tüm üyelerin fiyatı bilinmiyorsa ya da sette duraklatılmış KİLİTSİZ
        bir üye varsa toplam eksik/güvenilmez olacağı için sessiz kalınır —
        yanlış "hedefte!" demektense.
        """
        if not s.hedef_butce:
            return 0
        if s.son_bildirim_ts and simdi - s.son_bildirim_ts < timedelta(
                minutes=HATIRLATMA_DK):
            return 0

        # F3 — `uye_fiyati` fiyatı eski üyeyi "eksik" sayar; yaşı bu turun
        # zamanıyla ölçülür. Üretim oturumu `autoflush=False`: az önce bu
        # turda eklenen `PriceReading` henüz flush edilmemişse yaş sorgusu
        # onu görmez ve yeni taranan ürün "eski" görünür — önce flush.
        self.db.flush()
        urun_svc.fiyat_yasini_isle(
            self.db, (u.product for u in s.watches if not u.kilitli), simdi)

        fiyatlar: list[float] = []
        for uye in s.watches:
            # Duraklatılmış, kilitsiz üye = eksik üye: başka aktif izlemesi
            # yoksa ürünü artık taranmıyor (bkz. `taranacak_urunler`), fiyatı
            # ve kaynak durumu donmuş olabilir. Kilitli üye sabit
            # `kilitli_fiyat` ile girer, taramaya bağlı değil — engellemez.
            if uye.aktif is not True and not uye.kilitli:
                return 0
            # Üye fiyatı kuralı `setler.ozet` ile ORTAK (tek yerde): şu an
            # satın alınamayan üye de "eksik" sayılır.
            f = set_svc.uye_fiyati(uye)
            if f is None:
                return 0                       # eksik üye → hesap güvenilmez
            fiyatlar.append(f)

        # Toplam ve karşılaştırma KURUŞ düzeyinde, `setler.ozet` ile AYNI
        # yardımcılarla: float toplam bütçeye tam eşit seti "aştı" sayıyordu.
        toplam = set_svc.kurusla_topla(fiyatlar)
        if not set_svc.butce_icinde_mi(toplam, s.hedef_butce):
            return 0

        # Satırda TOPLAMA GİREN fiyat gösterilir (kilitli üyede kilitli
        # fiyat): eskiden güncel fiyat yazılıyordu, satırların toplamı yazan
        # toplamı tutmuyordu.
        parcalar = "\n".join(
            f"  • {u.product.ad}: {kisa_tl(set_svc.uye_fiyati(u))}"
            f"{' (ek maliyet dahil)' if not u.kilitli and u.ek_maliyet else ''}"
            for u in s.watches if u.product)
        self._uyari_ekle(
            w, "SET_HEDEF", f"📦🔥 Set hedefte: {s.ad}",
            f"Toplam {tl(toplam)} (bütçe {tl(s.hedef_butce)})\n{parcalar}",
            simdi=simdi, iletim_sonrasi=erteleme)
        s.son_bildirim_ts = simdi
        return 1

    def _uyari_ekle(self, w: Watch, tur: str, baslik: str, mesaj: str, *,
                    simdi: datetime | None = None,
                    iletim_sonrasi: datetime | None = None) -> None:
        """Uyarı satırını yazar. `simdi`: geçişin tek zaman değeri
        (`created_at`); verilmezse şu an. `iletim_sonrasi`: Telegram'a bu
        andan önce iletilmez (sessiz saat ertelemesi), None = hemen."""
        self.db.add(Alert(user_id=w.user_id, watch_id=w.id, tur=tur,
                          baslik=baslik, mesaj=mesaj,
                          created_at=simdi or utc_simdi(),
                          iletim_sonrasi=iletim_sonrasi))
        olcumler.uretilen_uyari.labels(tur=tur).inc()
        log.info("Uyarı [%s] kullanıcı=%s: %s", tur, w.user_id, baslik)

    # ── bozuk kaynak bildirimi ───────────────────────────────────

    def _bozuk_kaynak_uyar(self, urun: Product) -> int:
        """"Bu ürünün fiyatını artık okuyamıyorum" bildirimi.

        NEDEN ÜRÜN SEVİYESİNDE: bir kaynak bozulsa da ürünün başka çalışan
        kaynağı varsa kullanıcının umurunda değildir — doğru fiyatı görmeye
        devam eder. Haber değeri, ürünün HİÇBİR kaynağından fiyat
        gelmemesindedir; ekranda duran fiyat o andan itibaren bayattır ve
        kullanıcı bunu bilmeden eski fiyata güvenir.

        `karar.dogrula` "bozuk" dediğinde durumu zaten işaretliyordu ama bu
        bildirim hiç üretilmiyordu: durum makinesi vardı, çıktısı yoktu.
        """
        bozuklar = [k for k in urun.sources if self._kaynak_bozuk_mu(k)]
        if not bozuklar:
            return 0
        if all(k.bozuk_uyarildi for k in bozuklar):
            return 0                      # bu arıza için zaten haber verildi

        # Kilitli ("aldım" denmiş) izleme bu uyarıyı almaz: fiyat uyarılarında
        # olduğu gibi (`_watch_uyarilari`) kullanıcı artık bu ürünün fiyatını
        # beklemiyor; set toplamına sabit `kilitli_fiyat` ile girer.
        izleyenler = [w for w in self.db.query(Watch).filter(
            Watch.product_id == urun.id, Watch.aktif.is_(True)).all()
            if not w.kilitli]

        sebepler = ", ".join(sorted({self._bozuk_sebebi(k) for k in bozuklar}))
        for w in izleyenler:
            self._uyari_ekle(
                w, "KAYNAK_BOZUK", f"⚠️ {urun.ad} — fiyat okunamıyor",
                f"Bu ürünün fiyatı {len(bozuklar)} kaynakta okunamıyor "
                f"({sebepler}). Ekranda görünen fiyat güncel olmayabilir; "
                "mağaza sayfasını kendin kontrol et.")

        # Bayrak, izleyeni olmasa bile düşer: kaynak durumu kullanıcıdan
        # bağımsız bir olgudur.
        for k in bozuklar:
            k.bozuk_uyarildi = True
        return len(izleyenler)

    @staticmethod
    def _kaynak_bozuk_mu(kaynak: Source) -> bool:
        """Geçici arıza mı, kalıcı bozukluk mu?

        `hata_serisi` bu kontrol için tutuluyordu ama HİÇ OKUNMUYORDU —
        artırılıp sıfırlanan, hiçbir karara girmeyen bir sayaçtı.
        """
        return (kaynak.durum == "OLU"
                or (kaynak.hata_serisi or 0) >= BOZUK_HATA_ESIGI
                or (kaynak.asiri_supheli_seri or 0) >= BOZUK_SUPHE_ESIGI)

    @staticmethod
    def _bozuk_sebebi(kaynak: Source) -> str:
        if kaynak.durum == "OLU":
            return "sayfa kaldırılmış"
        if (kaynak.asiri_supheli_seri or 0) >= BOZUK_SUPHE_ESIGI:
            return "okunan fiyat gerçekçi değil"
        # `son_guven` YALNIZCA sayfa indirilip ayrıştırıldığında yazılır
        # (indirilemeyen sayfada eski değeri kalır). "yok" görmek, sayfanın
        # AÇILDIĞI ama fiyatın bulunamadığı anlamına gelir — kullanıcıyı
        # "sayfaya erişilemiyor" diye yanlış yere yollamamak için ayrıldı:
        # biri ağ/erişim sorunu, diğeri mağazanın sayfa değiştirmesi.
        if kaynak.son_guven == "yok":
            return "sayfa açılıyor ama fiyat bulunamıyor"
        return "sayfaya erişilemiyor"
