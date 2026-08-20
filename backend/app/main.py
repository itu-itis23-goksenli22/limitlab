"""Limitini Konuştur — backend / orchestrator giriş noktası."""

import logging
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.middleware import AccessTokenMiddleware
from app.routers import (
    chat, loan, notifications, offer, product, restaurant, user, vehicle,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s | %(message)s",
)

settings = get_settings()

app = FastAPI(
    title="Limitini Konuştur — Araç Senaryosu API",
    version="0.1.0",
    description=(
        "Araç fotoğrafı analizi, mock fiyat aralığı ve taşıt kredisi simülasyonu. "
        "Prototip: gerçek VLM ve gerçek fiyat verisi bağlı değildir."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if settings.app_access_token:
    app.add_middleware(AccessTokenMiddleware, token=settings.app_access_token)
    logging.getLogger(__name__).info("Erişim koruması etkin.")

app.include_router(chat.router)
app.include_router(offer.router)
app.include_router(product.router)
app.include_router(restaurant.router)
app.include_router(vehicle.router)
app.include_router(loan.router)
app.include_router(user.router)
app.include_router(notifications.router)


#: Derlenmiş arayüz. Varsa backend onu da sunar; böylece tek port yeter ve
#: CORS devreye hiç girmez. Yoksa (geliştirme) sadece API çalışır.
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@app.get("/health", tags=["meta"])
def health() -> dict:
    from app.services.vlm_client import CONTRACTS_DIR

    return {
        "status": "ok",
        "vlmProvider": settings.vlm_provider,
        "textProvider": settings.text_provider,
        "sendsDataOutsideBank": "gemini" in (settings.vlm_provider, settings.text_provider),
        "loanMonthlyRate": settings.loan_monthly_rate,
        # Kontratlar paket dışında kalırsa model çağrıları ilk istekte patlar;
        # dağıtımda sessiz kalmasın diye sağlık kontrolünde raporlanıyor.
        "contractsFound": CONTRACTS_DIR.is_dir(),
        "sessionBackend": "redis" if settings.redis_url else "memory",
    }


# Statik dosyalar EN SONA mount edilir: yukarıdaki API yolları önce eşleşsin.
# Vercel'de arayüzü platform statik olarak sunar; fonksiyonun mount etmesi gereksiz.
if FRONTEND_DIST.is_dir() and not os.getenv("VERCEL"):
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
    logging.getLogger(__name__).info("Arayüz sunuluyor: %s", FRONTEND_DIST)
else:
    logging.getLogger(__name__).info(
        "Derlenmiş arayüz yok (%s). Sadece API çalışıyor; "
        "'cd frontend && npm run build' ile derleyin.",
        FRONTEND_DIST,
    )
