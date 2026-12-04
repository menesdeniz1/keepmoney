# KeepMoney — asistan notları

Kişisel fiyat ve bütçe takibi: FastAPI + SQLAlchemy arka uç, React arayüz
(`arayuz/`), Telegram botu, tarama worker'ı. Kod, yorumlar, test adları ve
commit mesajları **Türkçe**. Derin bağlam: `docs/DEVIR.md` (durum, tuzaklar),
`docs/YOL_HARITASI.md` (onaylı plan, bekleyen kararlar), `docs/MIMARI.md`
(karar kayıtları), `docs/CALISTIRMA.md` (kurulum).

## Uygulamayı kullanıcı adına kullanmak

Kullanıcı "izlediklerimi analiz et", "şu linki ekle", "fiyatları kontrol et"
gibi bir şey isterse arayüzü açma; komut satırı arayüzünü kullan. Çıktıyı
`--json` ile al, kullanıcıya özetle.

```powershell
.venv\Scripts\python.exe -m keepmoney.cli durum --json
.venv\Scripts\python.exe -m keepmoney.cli liste --json
.venv\Scripts\python.exe -m keepmoney.cli detay <id> --json
.venv\Scripts\python.exe -m keepmoney.cli firsatlar --json
.venv\Scripts\python.exe -m keepmoney.cli setler --json
.venv\Scripts\python.exe -m keepmoney.cli karsilastir <set_id> --json
.venv\Scripts\python.exe -m keepmoney.cli uyarilar --okunmamis --json
.venv\Scripts\python.exe -m keepmoney.cli uyarilar --izleme <id> --tur <TUR> <TUR> --json
.venv\Scripts\python.exe -m keepmoney.cli uyari-okundu <uyari_id> <uyari_id>
.venv\Scripts\python.exe -m keepmoney.cli uyari-okundu --hepsi
.venv\Scripts\python.exe -m keepmoney.cli ekle <url> --hedef <fiyat>
.venv\Scripts\python.exe -m keepmoney.cli hedef <id> <fiyat|yok>
.venv\Scripts\python.exe -m keepmoney.cli sil <id>
.venv\Scripts\python.exe -m keepmoney.cli aldim <id> [fiyat]
.venv\Scripts\python.exe -m keepmoney.cli vazgec <id>
.venv\Scripts\python.exe -m keepmoney.cli ek-maliyet <id> <tutar|yok>
.venv\Scripts\python.exe -m keepmoney.cli kaynak-onayla <id> [--kaynak <kaynak_id>]
.venv\Scripts\python.exe -m keepmoney.cli kaynak-ara <id> [--sorgu "<metin>"] --json
.venv\Scripts\python.exe -m keepmoney.cli kaynak-ekle <id> <url>
.venv\Scripts\python.exe -m keepmoney.cli sustur <id> <gun|yok>
.venv\Scripts\python.exe -m keepmoney.cli tara --izleme <id>
.venv\Scripts\python.exe -m keepmoney.cli tara --set <set_id>
.venv\Scripts\python.exe -m keepmoney.cli tara --gunluk [--sure <dk>]
.venv\Scripts\python.exe -m keepmoney.cli duraklat <id> <id>
.venv\Scripts\python.exe -m keepmoney.cli surdur <id> <id>
.venv\Scripts\python.exe -m keepmoney.cli set-olustur "<ad>" --butce <fiyat> --izleme <id> <id>
.venv\Scripts\python.exe -m keepmoney.cli set-guncelle <set_id> --ad "<ad>" --butce <fiyat|yok>
.venv\Scripts\python.exe -m keepmoney.cli set-ekle <set_id> <id> <id>
.venv\Scripts\python.exe -m keepmoney.cli set-cikar <set_id> <id>
.venv\Scripts\python.exe -m keepmoney.cli set-sil <set_id>
```

- Birden fazla hesap varsa komutlar `--eposta` ister. Hangi hesap olduğunu
  kullanıcıya sor; e-postaları veritabanından listeleme.
- `ekle`, `hedef`, `sil`, `aldim`, `vazgec`, `ek-maliyet`, `kaynak-onayla`,
  `duraklat`, `surdur`, `uyari-okundu`, `sustur`, `kaynak-ekle` ve `set-*`
  (`set-guncelle` dahil) veriyi değiştirir: kullanıcı açıkça
  istediğinde çalıştır. `sil` ve `set-sil` her zaman onay ister (`--evet`
  yalnızca kullanıcı onayladıysa). `set-cikar`/`set-sil` izlemeleri silmez.
  `kaynak-onayla` "ürün değişmiş olabilir" / "okuma yöntemi zayıfladı"
  işaretini kaldırır; yalnızca kullanıcı linki kontrol edip işaretin yanlış
  olduğunu söylediyse çalıştır.
- `kaynak-ara` toplayıcıya (akakçe) istek atar, ağa çıkar: yalnızca
  istendiğinde çalıştır. Hiçbir şey yazmaz; adayı kullanıcıya göster,
  `kaynak-ekle` yalnızca kullanıcının seçtiği URL ile (otomatik bağlama yok).
- `tara` gerçek mağaza sitelerine istek atar ve dakikalar sürebilir; yalnızca
  istendiğinde ve dar kapsamla (`--izleme` ya da `--set`) çalıştır;
  `--gunluk` (bugün okunmamış ürünler) istenince çalışabilir. Sonunda
  bekleyen uyarıları Telegram'a iletir (sessiz saatte ertelenenler bekler; bot
  token yoksa atlanır); sonuç çıktıda/JSON'da `telegram` alanında.
- `tara --json` ürün başına sonucu `urunler` listesinde verir (`durum`, yeni
  `fiyat` ya da `sebep`, `yontem`, `sonraki_kontrol`, kaynak başına
  `kaynaklar`); kullanıcıya tarama özetini sayılardan değil bu listeden yap.
- `.env` gerçek sırlar içerir; açma, içeriğini yazdırma.

## Geliştirme

```powershell
# Hızlı koşu (~1 dk): gerçek tarayıcı testleri hariç. Çalışırken bunu kullan.
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --ignore=tests/test_e2e_arayuz.py --ignore=tests/test_playwright.py
# Tam paket (~5 dk, Playwright dahil): PR açmadan önce bir kez.
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
.venv\Scripts\python.exe -m ruff check .
```

Arayüz (`arayuz/` içinde): `npx tsc --noEmit`, `npx vitest run`, `npx eslint src`.

CI PR'da beş iş koşar (`test`, `windows`, `tarayici-motoru`, `uctan-uca`,
`arayuz`); `postgres`, `imaj` ve `yigin` yalnızca `main`'e push'ta ve elle
tetiklemede. Göç ya da Docker dosyası değiştiren PR'da birleştirmeden önce:
`gh workflow run CI --ref <dal>`.

- İş kuralı **servis katmanında** (`keepmoney/servisler/`) yaşar; API rotaları,
  bot ve CLI yalnızca onu çağırır. Kuralı üç yüzden birine yazma.
- Alan katmanı (`analiz.py`, `karar.py`, `fiyat.py`, `zaman.py`) saftır:
  veritabanı, ağ, framework içe aktarmaz.
- Üretim oturumu `autoflush=False`; worker testlerinde `db_uretim` fikstürünü kullan.
- Şema değişikliği = yeni Alembic göçü. SQLite'ta `batch_alter_table` tabloyu
  yeniden kurar ve yabancı anahtarlar açıkken bağlı satırları etkiler
  (bkz. `a3c81f47b2d9` göçündeki "oku → kur → geri yaz" düzeni).
- Dışarıdan gelen her URL `aglar.url_sorunu` kapısından geçer; yeni bir istek
  yolu eklerken yönlendirmeleri `cekici.yonlendirmeleri_izle` ile izle.
- Telegram metinleri eski Markdown (v1) ile gider: dış veri kalının içinde
  `kartlar._kalin`, dışında `kartlar._govde` ile kaçışlanır.
