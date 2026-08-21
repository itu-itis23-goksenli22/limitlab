"""Senaryo A — perakende ürün akışı (Kişi 2 orchestrator + Kişi 3 kontrat).

Akış:
    1. /analyze       fotoğraf  -> ürün tanıma + tahmini fiyat aralığı
    2. /clarify       marka / model / fiyat sorusuna yanıt
    3. /confirm-price kullanıcı fiyatı doğrular -> karar motoru çalışır
    4. /offer         teklif kabul / ret (yanıtsız bırakmak da geçerli bir sonuçtur)

Adım mantığı `services/flow.py` içinde; burası HTTP kabuğu. Sohbet katmanı da
aynı akışı oradan çağırıyor.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.product import (
    OfferDecisionRequest,
    OfferDecisionResponse,
    PriceConfirmRequest,
    ProductAnalyzeResponse,
    ProductClarificationField,
    ProductClarifyRequest,
)
from app.models.vehicle import Confidence
from app.services import conversation, flow, product_price_service, session_store
from app.services.session_store import ProductSession
from app.services.upload import read_image
from app.services.vlm_client import VLMError, build_vlm_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/product", tags=["product"])


@router.post("/analyze", response_model=ProductAnalyzeResponse)
def analyze(
    image: UploadFile = File(..., description="Ürün fotoğrafı"),
    sessionId: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> ProductAnalyzeResponse:
    """Ürün fotoğrafını analiz eder ve fiyat doğrulaması ister."""
    data = read_image(image, settings)
    try:
        analysis = build_vlm_client(settings).analyze_product(data, image.filename or "")
    except VLMError as exc:
        logger.error("VLM çağrısı başarısız: %s", exc)
        raise HTTPException(502, str(exc) + " Birazdan tekrar dener misin?") from exc

    # Fiyat modelin tahmininden DEĞİL, emsal ilanlardan çözülür.
    price = product_price_service.resolve(analysis, settings, image_bytes=data)

    session = session_store.save(
        ProductSession(
            session_id=sessionId or session_store.new_session_id(),
            analysis=analysis,
            price=price,
        )
    )

    logger.info(
        "product/analyze: session=%s brand=%s name=%s confidence=%s clarify=%s fiyat=%s",
        session.session_id,
        analysis.brand,
        analysis.productName,
        analysis.confidence.value,
        analysis.needsClarification,
        price.basis.value if price else "yok",
    )

    return flow.product_response(
        session, conversation.build_product_message(analysis, price)
    )


@router.post("/clarify", response_model=ProductAnalyzeResponse)
def clarify(payload: ProductClarifyRequest) -> ProductAnalyzeResponse:
    """Marka / model / fiyat sorusuna verilen yanıtı oturuma işler."""
    session = session_store.get_typed(payload.sessionId, ProductSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")

    analysis = session.analysis
    value = payload.value.strip()

    if payload.field is ProductClarificationField.PRICE:
        return flow.apply_price(session, flow.parse_amount(value))

    if payload.field is ProductClarificationField.BRAND:
        analysis.brand = value
    else:
        analysis.productName = value

    # Kullanıcı ürünü adlandırdı: KİMLİK artık tahmin değil. Ama bu alan fiyat
    # tahminini de kapsıyor ve fiyat aralığı değişmedi — marka yanıtıyla "high"
    # demek, 400-800 TL gibi iki katlık bir aralığı kesinleşmiş göstermek oluyordu.
    # Prompt'un kendi ölçüsü de bu yönde: 2 kattan geniş aralık zaten "low"
    # demek (contracts/prompts/product_analysis_v1.md § 1, kural 3). Aralık darsa
    # yükseltiriz; değilse orta seviyede kalır, fiyat bir sonraki adımda zaten
    # kullanıcıya doğrulatılıyor.
    dar_aralik = analysis.price_spread is not None and analysis.price_spread <= 1.5
    analysis.confidence = Confidence.HIGH if dar_aralik else Confidence.MEDIUM
    analysis.needsClarification = False
    analysis.clarificationField = None
    analysis.clarificationQuestion = None

    # Yeni bilgiyle emsal araması BAŞTAN yapılır: markayı sormanın tek amacı
    # tahmini düzeltmekti, yoksa kullanıcı aynı yanlış çıpayı onaylıyordu.
    flow.refresh_product_price(session)
    session_store.save(session)

    message = f"Teşekkürler — {analysis.display_name} olarak güncelledim."
    return flow.product_response(session, message)


@router.post("/confirm-price", response_model=ProductAnalyzeResponse)
def confirm_price(
    payload: PriceConfirmRequest,
    settings: Settings = Depends(get_settings),
) -> ProductAnalyzeResponse:
    """Kullanıcının doğruladığı fiyatla alabilirlik değerlendirmesini çalıştırır."""
    session = session_store.get_typed(payload.sessionId, ProductSession)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")
    return flow.apply_price(session, payload.price, settings)


@router.post("/offer", response_model=OfferDecisionResponse, deprecated=True)
def decide_offer(payload: OfferDecisionRequest) -> OfferDecisionResponse:
    """Eski uç — /api/v1/offer'a taşındı. Geriye uyumluluk için duruyor."""
    from app.routers.offer import decide_offer as ortak

    return ortak(payload)
