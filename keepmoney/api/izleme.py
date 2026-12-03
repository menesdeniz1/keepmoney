"""İstek kimliği ve merkezî hata yakalama.

İKİ EKSİĞİ KAPATIR:

1. KORELASYON KİMLİĞİ. Üretimde bir kullanıcı "saat 14:30'da hata aldım"
   dediğinde, o isteğe ait TÜM log satırlarını tek bir anahtarla toplamanın
   yolu olmalı. `gunluk.py` zaten `merge_contextvars` işlemcisini kuruyordu
   ama bağlama yazan kimse yoktu — altyapı vardı, kullanan yoktu.

2. İŞLENMEMİŞ İSTİSNALAR. Beklenmeyen bir hata Starlette'in varsayılan
   işleyicisine düşüyor, gövdesi düz metin "Internal Server Error" oluyor
   ve iz kaydı yapılandırılmamış biçimde stderr'e gidiyordu. Yani istemci
   JSON beklerken metin alıyor, biz de hatayı isteğe bağlayamıyorduk.

KULLANICIYA İZ KAYDI GÖSTERİLMEZ: yığın izi iç yapıyı (dosya yolları,
kütüphane sürümleri, sorgu parçaları) sızdırır. Kullanıcı yalnızca istek
kimliğini görür ve desteğe onu söyler; ayrıntı logda kalır.
"""
from __future__ import annotations

import math
import re
import uuid

import structlog
from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from ..gunluk import log

logger = log("keepmoney.api.istek")

BASLIK = "X-Request-ID"

# Kabul edilen gelen kimlik biçimi. Değer log bağlamına, yanıt başlığına ve
# 500 gövdesine giriyor; doğrulanmadığında 4000 karakterlik (ya da işaretleme
# içeren) değer olduğu gibi geri yansıyordu (ÖLÇÜLDÜ).
_GECERLI_KIMLIK = re.compile(r"[A-Za-z0-9_-]{1,64}")


class IstekKimligi(BaseHTTPMiddleware):
    """Her isteğe bir kimlik bağlar; yanıt başlığında geri verir.

    Gelen istekte GEÇERLİ bir `X-Request-ID` varsa KORUNUR: ters vekil ya da
    çağıran servis zaten bir kimlik ürettiyse zincir kopmamalı. Yoksa ya da
    biçime (`[A-Za-z0-9_-]{1,64}`) uymuyorsa yok sayılır, yenisi üretilir.
    """

    async def dispatch(self, istek: Request, sonraki):
        gelen = istek.headers.get(BASLIK)
        kimlik = (gelen if gelen and _GECERLI_KIMLIK.fullmatch(gelen)
                  else uuid.uuid4().hex[:16])

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            istek_kimligi=kimlik,
            yol=istek.url.path,
            yontem=istek.method,
        )
        istek.state.istek_kimligi = kimlik
        try:
            yanit = await sonraki(istek)
        finally:
            structlog.contextvars.clear_contextvars()
        yanit.headers[BASLIK] = kimlik
        return yanit


def _sonlu(deger):
    """JSON'a yazılamayan float'ları (inf, -inf, nan) metne çevirir."""
    if isinstance(deger, float) and not math.isfinite(deger):
        return str(deger)
    if isinstance(deger, dict):
        return {k: _sonlu(v) for k, v in deger.items()}
    if isinstance(deger, (list, tuple)):
        return [_sonlu(v) for v in deger]
    return deger


async def dogrulama_hatasi(istek: Request,
                           hata: RequestValidationError) -> JSONResponse:
    """FastAPI'nin varsayılan 422 işleyicisi + sonlu olmayan sayı onarımı.

    Varsayılan işleyici hatalı girdiyi (`input`) gövdeye geri koyuyor. Girdi
    JSON `Infinity`/`NaN` olduğunda bu değer JSON'a YAZILAMIYOR ve 422
    yerine 500 dönüyordu — `allow_inf_nan=False` reddi doğru yapıyor ama
    yanıtı üretilemiyordu. Biçim varsayılanla aynı: `{"detail": [...]}`.
    """
    return JSONResponse(status_code=422,
                        content={"detail": _sonlu(jsonable_encoder(hata.errors()))})


async def beklenmeyen_hata(istek: Request, hata: Exception) -> JSONResponse:
    """İşlenmemiş istisna → yapılandırılmış log + güvenli JSON yanıt."""
    kimlik = getattr(istek.state, "istek_kimligi", "-")
    logger.exception(
        "beklenmeyen_hata",
        istek_kimligi=kimlik,
        yol=istek.url.path,
        yontem=istek.method,
        hata_turu=type(hata).__name__,
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Beklenmeyen bir hata oluştu. Sorun sürerse bu kodu "
                      f"destekle paylaş: {kimlik}",
            "istek_kimligi": kimlik,
        },
        headers={BASLIK: kimlik},
    )


class HataYakalayici:
    """İşlenmemiş istisnayı ara katman zincirinin İÇİNDE 500 yanıtına çevirir.

    Neden: `app.add_exception_handler(Exception, ...)` işleyicisi Starlette'in
    EN DIŞTAKİ `ServerErrorMiddleware`inde koşar — güvenlik başlıkları ve CORS
    ara katmanlarının DIŞINDA. 500 yanıtı bu yüzden CSP/nosniff/HSTS ve
    `Access-Control-Allow-Origin` taşımıyordu (tarayıcı hatayı CORS hatası
    diye gösteriyordu). Burada yanıt bu katmanlardan GEÇEREK döner.

    Yanıt gövdesi başladıktan sonra çıkan hata yeniden fırlatılır (yarım
    yanıtı değiştirmek mümkün değil); o durumda dıştaki işleyici devrede.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        basladi = False

        async def send_izle(mesaj) -> None:
            nonlocal basladi
            if mesaj["type"] == "http.response.start":
                basladi = True
            await send(mesaj)

        try:
            await self.app(scope, receive, send_izle)
        except Exception as hata:
            if basladi:
                raise
            yanit = await beklenmeyen_hata(Request(scope, receive), hata)
            await yanit(scope, receive, send)
