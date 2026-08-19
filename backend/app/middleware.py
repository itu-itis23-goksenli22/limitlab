"""Erişim koruması.

`APP_ACCESS_TOKEN` tanımlıysa API çağrıları bu token'ı ister. Amaç gizlilik değil,
**kota koruması**: kimlik doğrulaması olmayan bir görsel analiz endpoint'i internete
açıldığında herkes sizin model kotanızı harcayabilir.

Token boşsa koruma devre dışıdır (yerel geliştirme).
"""

from __future__ import annotations

import logging
import secrets

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)

#: Korumasız kalması gereken yollar: sağlık kontrolü ve statik arayüz.
OPEN_PATHS = ("/health", "/docs", "/openapi.json", "/redoc")

HEADER = "x-access-token"


class AccessTokenMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, token: str) -> None:
        super().__init__(app)
        self._token = token

    async def dispatch(self, request: Request, call_next):
        yol = request.url.path

        if not yol.startswith("/api/") or yol in OPEN_PATHS:
            return await call_next(request)

        gelen = request.headers.get(HEADER, "")
        # Zamanlama saldırısına karşı sabit süreli karşılaştırma.
        if not secrets.compare_digest(gelen, self._token):
            logger.warning("Erişim reddedildi: %s", yol)
            return JSONResponse(
                {"detail": "Erişim anahtarı gerekli."}, status_code=401
            )

        return await call_next(request)
