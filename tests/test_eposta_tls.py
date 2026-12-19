"""SMTP bağlantısında TLS doğrulaması.

Neden ayrı test: `smtplib` `context` verilmezse `starttls()` sertifikayı ve
ana makine adını DOĞRULAMAZ. Bağlantı "şifreli" görünür ama araya giren
herkes kendi sertifikasıyla SMTP parolasını okuyabilir (MITM). Bu testler,
her iki yolun da (STARTTLS ve 465'te doğrudan SSL) doğrulayan bir bağlam
verdiğini kilitler. Ağ yok: `smtplib` sahte sınıflarla değiştirilir.
"""
from __future__ import annotations

import ssl

import pytest

from keepmoney import eposta
from keepmoney.ayarlar import ayarlar


class _SahteSmtp:
    """`smtplib.SMTP` yerine geçer; yalnızca çağrıları kaydeder."""

    son: _SahteSmtp | None = None

    def __init__(self, sunucu, port, timeout=None, **kwargs):
        self.sunucu = sunucu
        self.port = port
        self.kwargs = kwargs
        self.starttls_baglami: object = "cagrilmadi"
        self.giris: tuple[str, str] | None = None
        self.gonderilen = None
        type(self).son = self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, *args, **kwargs):
        # Konumsal ya da adlı verilmiş olsun, bağlamı yakala.
        self.starttls_baglami = kwargs.get("context", args[2] if len(args) > 2 else None)

    def login(self, kullanici, parola):
        self.giris = (kullanici, parola)

    def send_message(self, mesaj):
        self.gonderilen = mesaj


class _SahteSmtpSsl(_SahteSmtp):
    son: _SahteSmtpSsl | None = None


@pytest.fixture
def smtp_ortami(monkeypatch):
    monkeypatch.setattr(eposta.smtplib, "SMTP", _SahteSmtp)
    monkeypatch.setattr(eposta.smtplib, "SMTP_SSL", _SahteSmtpSsl)
    _SahteSmtp.son = None
    _SahteSmtpSsl.son = None
    monkeypatch.setenv("KEEPMONEY_SMTP_SUNUCU", "smtp.ornek.test")
    monkeypatch.setenv("KEEPMONEY_SMTP_KULLANICI", "kullanici")
    monkeypatch.setenv("KEEPMONEY_SMTP_PAROLA", "gizli")

    def _port(port: int) -> None:
        monkeypatch.setenv("KEEPMONEY_SMTP_PORT", str(port))
        ayarlar.cache_clear()

    yield _port
    # Sonraki testler ortamdaki SMTP ayarlarını görmesin.
    monkeypatch.undo()
    ayarlar.cache_clear()


def _dogrulayan_baglam_mi(baglam) -> None:
    assert isinstance(baglam, ssl.SSLContext), f"SSL bağlamı verilmedi: {baglam!r}"
    assert baglam.verify_mode == ssl.CERT_REQUIRED
    assert baglam.check_hostname is True


def test_starttls_dogrulayan_baglamla_yapilir(smtp_ortami):
    smtp_ortami(587)
    assert eposta.SmtpPostaci().gonder("a@ornek.test", "Konu", "Gövde") is True

    s = _SahteSmtp.son
    assert s is not None and _SahteSmtpSsl.son is None
    _dogrulayan_baglam_mi(s.starttls_baglami)
    # Parola ancak doğrulanmış TLS'ten SONRA gönderilmeli.
    assert s.giris == ("kullanici", "gizli")
    assert s.gonderilen is not None


def test_dogrudan_ssl_dogrulayan_baglamla_kurulur(smtp_ortami):
    smtp_ortami(465)
    assert eposta.SmtpPostaci().gonder("a@ornek.test", "Konu", "Gövde") is True

    s = _SahteSmtpSsl.son
    assert s is not None
    _dogrulayan_baglam_mi(s.kwargs.get("context"))
    # 465'te bağlantı zaten şifreli; ikinci kez STARTTLS denenmemeli.
    assert s.starttls_baglami == "cagrilmadi"
    assert s.giris == ("kullanici", "gizli")
