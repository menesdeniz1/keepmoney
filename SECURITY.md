# Güvenlik politikası / Security policy

## Açık bildirme

Bir güvenlik açığı bulduysan **herkese açık issue açma**. GitHub'ın özel
bildirim kanalını kullan:

**Security → Report a vulnerability**
(<https://github.com/menesdeniz1/keepmoney/security/advisories/new>)

Bildirimde şunlar işini kolaylaştırır: etkilenen dosya ya da uç, yeniden
üretme adımları, beklenen ve gözlenen davranış, varsa önerilen düzeltme.

Bu kişisel bir portföy projesidir; yanıt süresi için söz verilmez, ama
bildirimler okunur ve doğrulanan açıklar düzeltilir.

## Kapsam

Kapsamda: bu depodaki kod — API (`keepmoney/api`), tarama motoru ve çekici
(`keepmoney/worker.py`, `keepmoney/cekici.py`, `keepmoney/aglar.py`),
Telegram botu, arayüz (`arayuz/`), dağıtım dosyaları (`Dockerfile`,
`compose.yaml`, `dagitim/`).

Kapsam dışı: üçüncü taraf mağaza sitelerinin kendi davranışı, yalnızca
kullanıcının kendi makinesine fiziksel ya da yerel erişimle mümkün olan
senaryolar (ör. komut satırı arayüzü bilinçli olarak parola sormaz).

## Desteklenen sürüm

Yalnızca `main` dalının son hâli.

---

**English:** Please do not open a public issue for vulnerabilities. Use
GitHub's private reporting (Security → Report a vulnerability). This is a
personal portfolio project maintained on a best-effort basis; only the latest
`main` is supported.
