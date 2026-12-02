"""SMTP gönderiminin TLS doğrulaması — gerçek ağ YOK.

`starttls()` ve `SMTP_SSL()` context verilmeden çağrılınca stdlib
SERTİFİKA DOĞRULAMAYAN bir context kullanıyor. Aradaki biri (MITM) SMTP
parolasını ve e-postadaki parola sıfırlama bağlantısını okuyabilir —
o bağlantı hesabı devralmaya yeter.
"""
from __future__ import annotations

import smtplib
import ssl
from typing import ClassVar

import pytest

from keepmoney.eposta import SmtpPostaci


class _SahteSmtp:
    """`smtplib.SMTP` / `SMTP_SSL` yerine geçer; çağrıları kaydeder."""

    ornekler: ClassVar[list[_SahteSmtp]] = []

    def __init__(self, sunucu, port, timeout=None, context=None, **kw):
        self.sunucu, self.port, self.context = sunucu, port, context
        self.starttls_context = "cagrilmadi"
        self.gonderilen = []
        _SahteSmtp.ornekler.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None, **kw):
        self.starttls_context = context

    def login(self, kullanici, parola):
        pass

    def send_message(self, mesaj):
        self.gonderilen.append(mesaj)


@pytest.fixture
def postaci(monkeypatch):
    _SahteSmtp.ornekler = []
    monkeypatch.setattr(smtplib, "SMTP", _SahteSmtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _SahteSmtp)
    p = SmtpPostaci()
    p.sunucu, p.kullanici, p.parola = "smtp.ornek.com", "bot", "gizli"
    p.gonderen = "bot@ornek.com"
    return p


def _dogrulayan_context_mi(ctx) -> bool:
    return (isinstance(ctx, ssl.SSLContext)
            and ctx.verify_mode == ssl.CERT_REQUIRED
            and ctx.check_hostname is True)


def test_starttls_sertifika_dogrulayan_context_ile_cagrilir(postaci):
    postaci.port = 587
    assert postaci.gonder("a@b.com", "konu", "govde") is True
    s = _SahteSmtp.ornekler[0]
    assert _dogrulayan_context_mi(s.starttls_context)


def test_smtp_ssl_sertifika_dogrulayan_context_ile_acilir(postaci):
    postaci.port = 465
    assert postaci.gonder("a@b.com", "konu", "govde") is True
    s = _SahteSmtp.ornekler[0]
    assert _dogrulayan_context_mi(s.context)
    assert s.starttls_context == "cagrilmadi"     # 465'te STARTTLS yok


@pytest.mark.parametrize(("sunucu", "beklenen"), [("smtp.ornek.com", True), ("", False)])
def test_gonderim_yapilandirildi_postaci_secimiyle_ayni(monkeypatch, sunucu, beklenen):
    """Arayüz/CLI'nin gösterdiği bilgi ile gerçek postacı seçimi AYRIŞMAMALI:
    "gönderim açık" denirken bağlantılar günlüğe düşerse not yalan söyler."""
    from keepmoney.ayarlar import ayarlar
    from keepmoney.eposta import GunlukPostaci, gonderim_yapilandirildi
    from keepmoney.eposta import postaci as postaci_sec

    monkeypatch.setenv("KEEPMONEY_SMTP_SUNUCU", sunucu)
    ayarlar.cache_clear()
    try:
        assert gonderim_yapilandirildi() is beklenen
        secilen = postaci_sec()
        assert isinstance(secilen, SmtpPostaci if beklenen else GunlukPostaci)
    finally:
        ayarlar.cache_clear()
