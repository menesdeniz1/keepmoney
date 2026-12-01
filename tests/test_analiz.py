"""Fiyat zekâsı testleri — ürünün kalbi burası, en sıkı test edilen katman."""
from datetime import date, datetime, timedelta

from keepmoney.analiz import (
    MIN_GUN,
    Okuma,
    dip_kirildi_mi,
    en_dusuk_sure,
    fiyat_baglami,
    gunluk_minimumlar,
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
