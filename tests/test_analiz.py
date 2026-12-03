"""Fiyat zekâsı testleri — ürünün kalbi burası, en sıkı test edilen katman."""
from datetime import date, datetime, timedelta

from keepmoney.analiz import (
    DUSUK_KAPSAMA_ESIGI,
    MIN_GUN,
    PENCERE_GUN,
    ZINCIR_BOSLUK_GUN,
    Okuma,
    _iyelik_bulunma,
    dip_kirildi_mi,
    en_dusuk_sure,
    fiyat_baglami,
    gunluk_minimumlar,
    pencere_gun_sayisi,
    sahte_indirim_mi,
    trend,
    yorum,
)

BUGUN = date(2026, 8, 15)


def seri(fiyatlar, bitis=BUGUN, gun_basina=1):
    """En eskiden yeniye günlük okuma listesi üretir."""
    n = len(fiyatlar)
    out = []
    for i, f in enumerate(fiyatlar):
        g = bitis - timedelta(days=(n - 1 - i))
        for k in range(gun_basina):
            out.append(Okuma(datetime(g.year, g.month, g.day, k % 24, (k * 7) % 60), f))
    return out


# ---------- günlük minimum ----------

def test_gunluk_minimum_gun_basina_tek_deger():
    o = [
        Okuma(datetime(2026, 8, 14, 9), 1000),
        Okuma(datetime(2026, 8, 14, 18), 900),    # aynı gün, daha ucuz
        Okuma(datetime(2026, 8, 15, 9), 950),
    ]
    assert gunluk_minimumlar(o) == {date(2026, 8, 14): 900, date(2026, 8, 15): 950}


def test_gunluk_minimum_sik_tarama_medyani_bozmaz():
    """Sık taranan ürün ham listede medyanı domine ederdi; günlük minimum
    bunu engeller — 3 gün, günde 20 okuma → yine 3 değer."""
    o = seri([1000, 1100, 1200], gun_basina=20)
    assert len(gunluk_minimumlar(o)) == 3


# ---------- fiyat bağlamı ----------

def test_baglam_yetersiz_veride_none():
    assert fiyat_baglami(seri([100] * (MIN_GUN - 1)), 100, BUGUN) is None


def test_baglam_dip_bolgesi():
    b = fiyat_baglami(seri([1000, 1000, 950, 980, 1000, 900]), 900, BUGUN)
    assert b is not None
    assert b.sinyal == "dip"
    assert b.emoji == "🟢"
    assert b.dip90 == 900


def test_baglam_dip_toleransi_kurus_farkini_affeder():
    """901 TL, 900'lük dibin %2'si içinde → yine dip sayılmalı."""
    b = fiyat_baglami(seri([1000, 1000, 950, 980, 1000, 900]), 901, BUGUN)
    assert b.sinyal == "dip"


def test_baglam_ortalamanin_alti():
    b = fiyat_baglami(seri([1000, 1200, 1100, 900, 1300, 1000]), 990, BUGUN)
    assert b.sinyal == "ucuz"
    assert b.emoji == "🟡"


def test_baglam_pahali_donem():
    b = fiyat_baglami(seri([1000, 900, 950, 1000, 980, 1100]), 1400, BUGUN)
    assert b.sinyal == "pahali"
    assert b.emoji == "🔴"


def test_baglam_yuzdelik_dilim():
    """5 günün 4'ünde bugünkünden pahalıydı → %80'inden ucuz."""
    b = fiyat_baglami(seri([1500, 1400, 1300, 1200, 900]), 1000, BUGUN)
    assert b.yuzdelik == 80


def test_baglam_tum_zamanlar_dibi_tarihiyle():
    o = seri([1000, 700, 1100, 1200, 1300, 1250])
    b = fiyat_baglami(o, 1250, BUGUN)
    assert b.tum_zamanlar_dibi == 700
    assert b.tum_zamanlar_dibi_tarih == BUGUN - timedelta(days=4)


def test_baglam_90_gun_disi_veriyi_saymaz():
    eski = [Okuma(datetime(2026, 1, 1), 10)]      # 7 ay önce, 90g dışı
    o = eski + seri([1000, 1000, 1000, 1000, 1000, 1000])
    b = fiyat_baglami(o, 1000, BUGUN)
    assert b.dip90 == 1000        # 10 TL pencereye girmemeli
    assert b.tum_zamanlar_dibi == 10   # ama tüm zamanlar dibi onu görmeli


def test_iyi_firsat_dip_ve_sahte_degil():
    b = fiyat_baglami(seri([1000, 1000, 950, 980, 1000, 900]), 900, BUGUN)
    assert b.iyi_firsat is True


# ---------- sahte indirim (bull-trap) ----------

def test_sahte_indirim_siserilip_indirilen_fiyat():
    """900 seyrinde giden ürün 1500'e çıkarılıp 1300'e 'indiriliyor' —
    hâlâ medyanın çok üstünde → tuzak."""
    g = gunluk_minimumlar(seri([900, 900, 900, 900, 1500, 1300]))
    assert sahte_indirim_mi(1300, g, BUGUN) is True


def test_sahte_indirim_gercek_indirimde_tetiklenmez():
    g = gunluk_minimumlar(seri([1000, 1000, 1000, 1000, 1000, 800]))
    assert sahte_indirim_mi(800, g, BUGUN) is False


def test_sahte_indirim_pahali_ama_dusus_yoksa_tetiklenmez():
    """Sadece pahalı olmak yetmez — bir 'indirim' anlatısı da olmalı."""
    g = gunluk_minimumlar(seri([900, 900, 900, 900, 900, 1300]))
    assert sahte_indirim_mi(1300, g, BUGUN) is False


def test_sahte_indirim_yetersiz_veride_false():
    g = gunluk_minimumlar(seri([1000, 500]))
    assert sahte_indirim_mi(500, g, BUGUN) is False


# ---------- trend ----------

def test_trend_dusuyor():
    yon, guc = trend(gunluk_minimumlar(seri([1200, 1150, 1100, 1000, 950, 900])), BUGUN)
    assert yon == "dusuyor"
    assert guc > 0


def test_trend_yukseliyor():
    yon, _ = trend(gunluk_minimumlar(seri([900, 950, 1000, 1100, 1150, 1200])), BUGUN)
    assert yon == "yukseliyor"


def test_trend_sabit():
    yon, guc = trend(gunluk_minimumlar(seri([1000, 1000, 1000, 1000, 1000])), BUGUN)
    assert yon == "sabit"
    assert guc == 0.0


def test_trend_tek_veride_cokmez():
    assert trend({BUGUN: 100}, BUGUN) == ("sabit", 0.0)


# ---------- 30 günün dibi ----------

def test_dip_kirildi_bugunu_haric_tutar():
    """Bugünkü okuma dibin kendisi; dahil edilirse asla kırılmış sayılmaz."""
    o = seri([1000, 950, 980, 1000, 900])   # sonuncu = bugün = 900
    kirildi, onceki_dip, gun = dip_kirildi_mi(o, 900, 30, BUGUN)
    assert kirildi is True
    assert onceki_dip == 950
    assert gun == 4


def test_dip_kirilmadi():
    o = seri([1000, 800, 980, 1000, 900])
    kirildi, onceki_dip, _ = dip_kirildi_mi(o, 900, 30, BUGUN)
    assert kirildi is False
    assert onceki_dip == 800


def test_dip_veri_yoksa():
    assert dip_kirildi_mi([], 900, 30, BUGUN) == (False, None, 0)


# ---------- "kaç gündür en düşüğü" ----------

def test_en_dusuk_sure_rekor_kirildi():
    """30 gündür düşmeyen fiyat bugün dibi kırdı → 30 gün."""
    o = seri([1000] * 30 + [900])
    assert en_dusuk_sure(o, 900, BUGUN) == 30


def test_en_dusuk_sure_daha_ucuz_gun_varsa_kisalir():
    """5 gün önce daha ucuzdu → rekor sadece o güne kadar."""
    o = seri([1000, 1000, 800, 1000, 1000, 900])
    assert en_dusuk_sure(o, 900, BUGUN) == 2


def test_en_dusuk_sure_rekor_yoksa_sifir():
    o = seri([1000, 900, 800, 1000, 1000, 1200])
    assert en_dusuk_sure(o, 1200, BUGUN) == 0


def test_en_dusuk_sure_veri_yoksa_sifir():
    assert en_dusuk_sure([], 900, BUGUN) == 0


def test_baglam_en_dusuk_gunu_tasir():
    b = fiyat_baglami(seri([1000] * 20 + [850]), 850, BUGUN)
    assert b.en_dusuk_gun == 20


# ---------- yorum (insan cümlesi) ----------

def test_yorum_veri_yoksa_durust():
    metin = yorum(None)
    assert "yeterli geçmiş yok" in metin


def test_yorum_aylik_rekoru_ay_olarak_soyler():
    b = fiyat_baglami(seri([1000] * 190 + [850]), 850, BUGUN)
    metin = yorum(b, 850)
    assert "6 ayın en düşüğü" in metin
    assert "🟢" in metin


def test_yorum_gunluk_rekoru_gun_olarak_soyler():
    b = fiyat_baglami(seri([1000] * 20 + [850]), 850, BUGUN)
    assert "20 günün en düşüğü" in yorum(b, 850)


def test_yorum_pahali_donemde_uyarir():
    b = fiyat_baglami(seri([900, 900, 900, 900, 900, 1400]), 1400, BUGUN)
    metin = yorum(b, 1400)
    assert "🔴" in metin
    assert "medyan" in metin


def test_yorum_sahte_indirimi_bildirir():
    b = fiyat_baglami(seri([900, 900, 900, 900, 1500, 1300]), 1300, BUGUN)
    metin = yorum(b, 1300)
    assert "şişirilmiş" in metin


def test_yorum_iyi_firsati_isaretler():
    b = fiyat_baglami(seri([1000] * 40 + [800]), 800, BUGUN)
    assert "iyi bir alım noktası" in yorum(b, 800)


def test_yorum_yuzdelik_her_zaman_var():
    b = fiyat_baglami(seri([1000, 1100, 1200, 1300, 1400, 950]), 950, BUGUN)
    assert "'inden ucuz" in yorum(b, 950)


# ---------- README örneği (sözleşme) ----------

def test_readme_ornegi_birebir_ayni_sonucu_verir():
    """README'deki örnek kullanıcıya verilmiş bir söz: çıktısı değişmemeli."""
    okumalar = [Okuma(datetime(2026, 8, g), f) for g, f in
                [(1, 52000), (3, 51500), (7, 49900), (10, 53000), (14, 48500)]]
    b = fiyat_baglami(okumalar, guncel=48500, bugun=date(2026, 8, 14))
    assert f"{b.emoji} {b.etiket}" == "🟢 dip bölgesi"
    assert b.dip90 == 48500
    assert b.yuzdelik == 100
    assert b.sahte_indirim is False
    assert b.trend_yonu == "sabit"


# ---------- sabit fiyat "dip" sayılmaz ----------

def test_baglam_sabit_fiyat_dip_sayilmaz():
    """120 gün boyunca hep 1000 TL olan ürün bugün de 1000 TL: bu bir dip
    değil, ürünün olağan fiyatı. 'İyi fırsat' sinyali çıkmamalı."""
    b = fiyat_baglami(seri([1000] * 120), 1000, BUGUN)
    assert b is not None
    assert b.sinyal != "dip"
    assert b.etiket != "dip bölgesi"
    assert b.iyi_firsat is False


def test_baglam_sabit_fiyatta_yuzdelik_notr():
    """Eşit günler 'daha pahalı' sayılırsa sabit fiyat %100 çıkar; aralık
    yokken dürüst cevap ortadır."""
    b = fiyat_baglami(seri([1000] * 120), 1000, BUGUN)
    assert b.yuzdelik == 50


def test_baglam_sabit_fiyatta_rekor_ve_firsat_cumlesi_yok():
    b = fiyat_baglami(seri([1000] * 120), 1000, BUGUN)
    assert b.en_dusuk_gun == 0
    metin = yorum(b, 1000)
    assert "en düşüğü" not in metin
    assert "iyi bir alım noktası" not in metin


def test_baglam_dar_bantta_oynayan_fiyat_dip_sayilmaz():
    """%2'nin altında kıpırdayan fiyat (1000-1015) da pratikte sabittir."""
    b = fiyat_baglami(seri([1010, 1015, 1005, 1012, 1000] * 10), 1000, BUGUN)
    assert b.sinyal != "dip"


def test_baglam_sabit_seriden_gercek_dusus_hala_dip():
    """Aylarca 1000 olan ürün bugün 900'e indi → gerçek düşüş, dip kalmalı
    (güncel fiyat okumalara henüz yazılmamış olsa bile)."""
    gecmis = seri([1000] * 120, bitis=BUGUN - timedelta(days=1))
    b = fiyat_baglami(gecmis, 900, BUGUN)
    assert b.sinyal == "dip"
    assert b.iyi_firsat is True
    b2 = fiyat_baglami(seri([1000] * 120 + [900]), 900, BUGUN)
    assert b2.sinyal == "dip"
    assert b2.yuzdelik == 100


def test_en_dusuk_sure_sabit_fiyatta_sifir():
    """Her gün aynı fiyat → 'bu kadar ucuz değildi' denebilecek gün yok."""
    assert en_dusuk_sure(seri([1000] * 120), 1000, BUGUN) == 0


def test_en_dusuk_sure_esit_eski_gun_rekoru_keser():
    """11 gün önce de 900'dü → rekor 11 değil, 10 gün."""
    o = seri([900] + [1000] * 10 + [900])
    assert en_dusuk_sure(o, 900, BUGUN) == 10


def test_en_dusuk_sure_dusus_platosu_rekoru_korur():
    """Dün 900'e inen fiyat bugün de 900: dünkü eşit gün aynı düşüşün
    parçası, rekoru sıfırlamamalı."""
    o = seri([1000] * 30 + [900, 900])
    assert en_dusuk_sure(o, 900, BUGUN) == 31


# ---------- trend takvime göre ----------

def test_trend_aylarca_bosluk_kisa_vadeli_dusus_sayilmaz():
    """200 gün önceki 5 gün 2000 + son 2 gün 1000: aradaki boşluk 'kısa
    vadeli düşüş' değil; uzun pencerede yeterli gün yok → sabit."""
    eski = seri([2000] * 5, bitis=BUGUN - timedelta(days=200))
    yeni = seri([1000] * 2)
    assert trend(gunluk_minimumlar(eski + yeni), BUGUN) == ("sabit", 0.0)


def test_trend_bugune_gore_hesaplanir():
    """Son kayıt 30 gün önce: o günkü düşüş BUGÜNÜN trendi değildir."""
    o = seri([1200, 1150, 1100, 1000, 950, 900], bitis=BUGUN - timedelta(days=30))
    assert trend(gunluk_minimumlar(o), BUGUN) == ("sabit", 0.0)


def test_trend_ileri_tarihli_kaydi_saymaz():
    o = seri([1000] * 7) + [Okuma(datetime(2026, 8, 17), 500)]
    assert trend(gunluk_minimumlar(o), BUGUN) == ("sabit", 0.0)


# ---------- pencere tam N gün ----------

def test_baglam_90_gunluk_pencere_tam_90_gun():
    """Bugün dahil son 90 gün; 90 gün önceki kayıt pencere dışında."""
    o = seri([10] + [1000] * 90)          # ilk kayıt = BUGUN - 90 gün
    b = fiyat_baglami(o, 1000, BUGUN)
    assert b.gun_sayisi == 90
    assert b.dip90 == 1000
    assert "son 90 günün" in yorum(b, 1000)


def test_baglam_ileri_tarihli_kaydi_pencereye_almaz():
    o = seri([1000, 1100, 1050, 1000, 1080]) + [Okuma(datetime(2026, 8, 16), 10)]
    b = fiyat_baglami(o, 1000, BUGUN)
    assert b.dip90 == 1000
    assert b.gun_sayisi == 5


def test_dip_kirildi_pencere_tam_n_gun():
    """30 gün önceki 800, 'son 30 günün dibi' penceresine girmez."""
    o = seri([800] + [1000] * 29 + [900])   # ilk kayıt = BUGUN - 30 gün
    kirildi, onceki_dip, gun = dip_kirildi_mi(o, 900, 30, BUGUN)
    assert kirildi is True
    assert onceki_dip == 1000
    assert gun == 29


# ---------- boşluklu geçmiş (D1) ----------

def okumalar_gunlerde(gun_fiyat):
    """{bugünden kaç gün önce: fiyat} → o günlerde birer okuma."""
    return [Okuma(datetime(g.year, g.month, g.day, 10), f)
            for g, f in ((BUGUN - timedelta(days=d), f) for d, f in gun_fiyat.items())]


def test_bosluklu_80_gunluk_5_okuma_ay_rekoru_demez():
    """80 güne yayılı 5 okuma (araları 20 gün): aradaki kampanyalar hiç
    görülmemiş olabilir. "2 ayın en düşüğü" yerine okunan günü sayar."""
    o = okumalar_gunlerde({80: 1000, 60: 1050, 40: 1100, 20: 1000, 0: 900})
    b = fiyat_baglami(o, 900, BUGUN)
    assert b.seyrek is True
    assert b.en_dusuk_gun == 0
    metin = yorum(b, 900)
    assert "ayın en düşüğü" not in metin
    assert "okuma yapılan 5 günün" in metin


def test_kesintisiz_30_gunde_yorum_degismez():
    """Boşluksuz veride cümle D1 öncesiyle harfi harfine aynı (beklenen
    metinler değişiklikten önceki koddan üretildi)."""
    fs = [1000 + (i % 5) * 20 for i in range(29)] + [900]
    b = fiyat_baglami(seri(fs), 900, BUGUN)
    assert b.seyrek is False
    assert yorum(b, 900) == ("🟢 Son 29 günün en düşüğü · son 30 günün "
                             "%100'inden ucuz. Tarihsel olarak iyi bir alım noktası.")
    b2 = fiyat_baglami(seri([1000, 1050, 950, 1100, 980] * 6), 980, BUGUN)
    assert yorum(b2, 980) == ("🟡 Ortalamanın altında · son 30 günün %80'inden "
                              "ucuz · tüm zamanlar dibi 950 TL.")


def test_en_dusuk_sure_tam_14_gunluk_bosluk_zinciri_kesmez():
    assert ZINCIR_BOSLUK_GUN == 14
    o = okumalar_gunlerde({30: 1000, 16: 1000, 2: 1000, 0: 900})
    assert en_dusuk_sure(o, 900, BUGUN) == 30


def test_en_dusuk_sure_15_gunluk_bosluk_zinciri_keser():
    """2 → 17 arası 15 gün: 17 ve 30 gün önceki okumalar süreye katılmaz."""
    o = okumalar_gunlerde({30: 1000, 17: 1000, 2: 1000, 0: 900})
    assert en_dusuk_sure(o, 900, BUGUN) == 2


def test_en_dusuk_sure_bugune_15_gunluk_bosluk_sifir():
    """Bugünden önceki en yeni okuma 15 gün önce: zincir hiç kurulmaz."""
    o = okumalar_gunlerde({20: 1000, 15: 1000, 0: 900})
    assert en_dusuk_sure(o, 900, BUGUN) == 0
    o14 = okumalar_gunlerde({20: 1000, 14: 1000, 0: 900})
    assert en_dusuk_sure(o14, 900, BUGUN) == 20


def test_seyrek_bayragi_bosluk_sinirlari():
    """Tam 14 gün boşluk değil, 15 gün boşluk; en yeni okuma ile bugün
    arası da sayılır."""
    tam = okumalar_gunlerde({56: 1000, 42: 1000, 28: 1000, 14: 1000, 0: 900})
    assert fiyat_baglami(tam, 900, BUGUN).seyrek is False
    assert "son 5 günün" in yorum(fiyat_baglami(tam, 900, BUGUN), 900)
    fazla = okumalar_gunlerde({58: 1000, 44: 1000, 29: 1000, 15: 1000, 1: 900})
    assert fiyat_baglami(fazla, 900, BUGUN).seyrek is True    # 44 → 29: 15 gün
    bugune = okumalar_gunlerde({40: 1000, 30: 1000, 25: 1000, 20: 1000, 16: 950})
    assert fiyat_baglami(bugune, 900, BUGUN).seyrek is True    # 16 → bugün


def test_seyrek_pencere_basi_bosluk_sayilmaz():
    """Veri 10 gün önce başladıysa pencerenin ilk 80 günü boşluk değildir;
    pencere dışındaki eski okumalarla aradaki boşluk da sayılmaz."""
    o = seri([1000] * 10 + [900])
    assert fiyat_baglami(o, 900, BUGUN).seyrek is False
    eski = okumalar_gunlerde({200: 1000, 150: 1000})
    assert fiyat_baglami(eski + o, 900, BUGUN).seyrek is False


# ---------- gösterge penceresi (D2) ----------

def test_pencere_gun_sayisi_sinyal_kapisiyla_ayni():
    """Gösterge, fiyat_baglami'nin gun_sayisi'yla aynı sayıyı verir; 90
    günden eski ve ileri tarihli günler sayılmaz."""
    assert PENCERE_GUN == 90
    o = seri([1000] * 95) + [Okuma(datetime(2026, 8, 16), 10)]
    assert pencere_gun_sayisi(o, BUGUN) == 90
    assert fiyat_baglami(o, 1000, BUGUN).gun_sayisi == 90


def test_pencere_gun_sayisi_eski_veriyi_saymaz():
    """100+ gün önce 6 okuma günü + bugün: gösterge 1, bağlam yok."""
    eski = seri([1000] * 6, bitis=BUGUN - timedelta(days=100))
    o = eski + seri([900])
    assert pencere_gun_sayisi(o, BUGUN) == 1
    assert fiyat_baglami(o, 900, BUGUN) is None
    assert pencere_gun_sayisi([], BUGUN) == 0


# ---------- kapsama (F4) ----------

def test_dusuk_kapsamada_80_gunluk_5_okuma_firsat_demez():
    """80 güne yayılı 5 okuma günü, sinyal dip: "tarihsel olarak iyi"
    iddiası yerine okunan/kapsanan gün çekincesi."""
    o = okumalar_gunlerde({80: 1000, 60: 1050, 40: 1100, 20: 1000, 0: 900})
    b = fiyat_baglami(o, 900, BUGUN)
    assert b.sinyal == "dip"
    assert b.kapsam_gun == 81
    assert b.dusuk_kapsama is True
    metin = yorum(b, 900)
    assert "iyi bir alım noktası" not in metin
    assert "Geçmiş seyrek okundu (81 günün 5'inde)" in metin
    assert metin == ("🟢 Dip bölgesinde · okuma yapılan 5 günün %100'inden ucuz. "
                     "Geçmiş seyrek okundu (81 günün 5'inde); arada kaçan "
                     "fiyat olabilir.")


def test_kesintisiz_ve_yari_kapsamada_yorum_degismez():
    """Kesintisiz 30 gün (kapsama 1) ve iki günde bir okunan 90 gün
    (kapsama 1/2): cümle F4 öncesiyle harfi harfine aynı (beklenen metinler
    değişiklikten önceki koddan üretildi)."""
    fs = [1000 + (i % 5) * 20 for i in range(29)] + [900]
    b = fiyat_baglami(seri(fs), 900, BUGUN)
    assert (b.kapsam_gun, b.dusuk_kapsama) == (30, False)
    assert yorum(b, 900) == ("🟢 Son 29 günün en düşüğü · son 30 günün "
                             "%100'inden ucuz. Tarihsel olarak iyi bir alım noktası.")

    yari = {d: 1000 + (d % 7) * 10 for d in range(88, 0, -2)}
    yari[0] = 900
    b = fiyat_baglami(okumalar_gunlerde(yari), 900, BUGUN)
    assert (b.gun_sayisi, b.kapsam_gun, b.dusuk_kapsama) == (45, 89, False)
    assert yorum(b, 900) == ("🟢 Son 2 ayın en düşüğü · son 45 günün "
                             "%100'inden ucuz. Tarihsel olarak iyi bir alım noktası.")

    yari2 = {d: 1000 + (d % 7) * 30 for d in range(88, 0, -2)}
    yari2[0] = 1100
    b = fiyat_baglami(okumalar_gunlerde(yari2), 1100, BUGUN)
    assert yorum(b, 1100) == ("🔴 Pahalı dönem · son 45 günün %44'inden ucuz · "
                              "medyan 1.090 TL. Fiyat düşüş eğiliminde, beklemek "
                              "mantıklı olabilir.")


def test_kapsama_tam_ucte_birde_cekince_yok_altinda_var():
    assert DUSUK_KAPSAMA_ESIGI == 1 / 3
    tam = okumalar_gunlerde({14: 1000, 11: 1000, 8: 1000, 4: 1000, 0: 900})
    b = fiyat_baglami(tam, 900, BUGUN)
    assert (b.gun_sayisi, b.kapsam_gun) == (5, 15)
    assert b.dusuk_kapsama is False
    assert "seyrek okundu" not in yorum(b, 900)
    assert "iyi bir alım noktası" in yorum(b, 900)

    alt = okumalar_gunlerde({15: 1000, 11: 1000, 8: 1000, 4: 1000, 0: 900})
    b = fiyat_baglami(alt, 900, BUGUN)
    assert (b.gun_sayisi, b.kapsam_gun) == (5, 16)
    assert b.dusuk_kapsama is True
    assert "Geçmiş seyrek okundu (16 günün 5'inde)" in yorum(b, 900)
    assert "iyi bir alım noktası" not in yorum(b, 900)


def test_kapsam_gun_ilk_okuma_bugunse_bir_ve_eski_okumalari_saymaz():
    """Bugün dahil sayılır: ilk okuma bugünse 1, 4 gün önceyse 5. Pencere
    dışındaki eski okumalar kapsama girmez.

    Yalnızca bugünkü okumayla fiyat_baglami MIN_GUN yüzünden None döner;
    "ilk okuma bugün" durumu bu yüzden alanın kendisiyle denenir."""
    b = fiyat_baglami(seri([1000, 1100, 1050, 1000, 900]), 900, BUGUN)
    assert b.kapsam_gun == 5
    bugunluk = [Okuma(datetime(2026, 8, 15, s), 1000 - s) for s in range(5)]
    assert fiyat_baglami(bugunluk, 996, BUGUN) is None
    from keepmoney.analiz import Baglam
    tek = Baglam(sinyal="dip", etiket="", dip90=1, medyan90=1, yuzdelik=100,
                 tum_zamanlar_dibi=1, tum_zamanlar_dibi_tarih=BUGUN,
                 gun_sayisi=1, sahte_indirim=False, trend_yonu="sabit",
                 trend_gucu=0.0, kapsam_gun=1)
    assert tek.dusuk_kapsama is False
    eski = okumalar_gunlerde({200: 500, 150: 500, 120: 500})
    b = fiyat_baglami(eski + seri([1000, 1100, 1050, 1000, 900]), 900, BUGUN)
    assert b.kapsam_gun == 5
    assert b.dusuk_kapsama is False


def test_kapsam_gun_doldurulmamissa_dusuk_kapsama_yanlis():
    b = fiyat_baglami(seri([1000, 1100, 1050, 1000, 900]), 900, BUGUN)
    from dataclasses import replace
    assert replace(b, kapsam_gun=0).dusuk_kapsama is False


def test_dusuk_kapsama_cekincesi_sahte_indirimden_sonra_gelir():
    o = okumalar_gunlerde({40: 1000, 30: 1000, 20: 1000, 10: 1500, 0: 1200})
    b = fiyat_baglami(o, 1200, BUGUN)
    assert b.sahte_indirim is True
    assert b.dusuk_kapsama is True
    assert yorum(b, 1200).endswith(
        " ⚠️ Dikkat: bu indirim şişirilmiş bir fiyattan yapılmış görünüyor."
        " Geçmiş seyrek okundu (41 günün 5'inde); arada kaçan fiyat olabilir.")


def test_dusuk_kapsama_cekincesi_ucuz_sinyalde_de_var():
    o = okumalar_gunlerde({60: 1200, 45: 900, 30: 1100, 15: 1000, 0: 950})
    b = fiyat_baglami(o, 950, BUGUN)
    assert b.sinyal == "ucuz"
    assert yorum(b, 950).endswith(
        "Geçmiş seyrek okundu (61 günün 5'inde); arada kaçan fiyat olabilir.")


def test_iyelik_bulunma_eki_sayiya_uyar():
    beklenen = {
        1: "1'inde", 2: "2'sinde", 3: "3'ünde", 4: "4'ünde", 5: "5'inde",
        6: "6'sında", 7: "7'sinde", 8: "8'inde", 9: "9'unda", 10: "10'unda",
        20: "20'sinde", 30: "30'unda", 40: "40'ında", 50: "50'sinde",
        60: "60'ında", 70: "70'inde", 80: "80'inde", 90: "90'ında",
        11: "11'inde", 26: "26'sında", 100: "100'ünde", 1000: "1000'inde",
    }
    for n, metin in beklenen.items():
        assert _iyelik_bulunma(n) == metin, n
