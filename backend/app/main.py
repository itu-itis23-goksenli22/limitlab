"""Limitini Konuştur — backend / orchestrator giriş noktası."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import chat, loan, notifications, product, restaurant, user, vehicle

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

app.include_router(chat.router)
app.include_router(product.router)
app.include_router(restaurant.router)
app.include_router(vehicle.router)
app.include_router(loan.router)
app.include_router(user.router)
app.include_router(notifications.router)


@app.get("/health", tags=["meta"])
def health() -> dict:
    return {
        "status": "ok",
        "vlmProvider": settings.vlm_provider,
        "textProvider": settings.text_provider,
        "sendsDataOutsideBank": "gemini" in (settings.vlm_provider, settings.text_provider),
        "loanMonthlyRate": settings.loan_monthly_rate,
    }
