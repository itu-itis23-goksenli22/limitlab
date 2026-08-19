"""Araç senaryosu endpointleri — Kişi 2 (orchestrator)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.config import Settings, get_settings
from app.models.vehicle import (
    ClarificationField,
    Confidence,
    VehicleAnalyzeResponse,
    VehicleClarifyRequest,
    VehicleCondition,
)
from app.services import conversation, price_service, session_store
from app.services.session_store import VehicleSession
from app.services.vlm_client import build_vlm_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/vehicle", tags=["vehicle"])

_ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic"}


def _read_image(file: UploadFile, settings: Settings) -> bytes:
    if file.content_type not in _ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            415,
            f"Desteklenmeyen dosya tipi: {file.content_type}. "
            "JPEG, PNG veya WEBP yükleyin.",
        )
    data = file.file.read()
    if not data:
        raise HTTPException(400, "Boş dosya yüklendi.")
    limit = settings.max_upload_mb * 1024 * 1024
    if len(data) > limit:
        raise HTTPException(413, f"Fotoğraf {settings.max_upload_mb} MB'tan büyük olamaz.")
    return data


def _next_step(
    session: VehicleSession,
) -> tuple[bool, ClarificationField | None, str | None]:
    """Sohbette sıradaki adımı belirler.

    VLM'in sorusu önceliklidir. Model emin olduğunda ve fiyat aralığı gösterildiğinde
    orchestrator ayrı bir adım olarak sıfır/2. el tercihini sorar — bu soru VLM'in
    işi değildir (bkz. contracts/prompts/vehicle_analysis_v1.md § 2).
    """
    a = session.analysis
    if a.needsClarification:
        return True, a.clarificationField, a.clarificationQuestion
    if session.price is not None and session.condition is None:
        return True, ClarificationField.CONDITION, conversation.CONDITION_QUESTION
    return False, None, None


def _to_response(session: VehicleSession, message: str) -> VehicleAnalyzeResponse:
    needs, field, question = _next_step(session)
    return VehicleAnalyzeResponse(
        sessionId=session.session_id,
        analysis=session.analysis,
        price=session.price,
        message=message,
        needsClarification=needs,
        clarificationField=field,
        clarificationQuestion=question,
    )


@router.post("/analyze", response_model=VehicleAnalyzeResponse)
def analyze(
    image: UploadFile = File(..., description="Araç fotoğrafı"),
    sessionId: str | None = Form(default=None),
    settings: Settings = Depends(get_settings),
) -> VehicleAnalyzeResponse:
    """Fotoğrafı analiz eder, mock fiyat aralığıyla birlikte döner.

    Gerçek VLM bağlanana kadar MockVLMClient kullanılır (bkz. USE_MOCK_VLM).
    """
    data = _read_image(image, settings)
    client = build_vlm_client(settings)

    analysis = client.analyze_vehicle(data, image.filename or "")
    price = price_service.get_price_range(
        analysis.brand, analysis.model, analysis.vehicleCategory
    )

    session = VehicleSession(
        session_id=sessionId or session_store.new_session_id(),
        analysis=analysis,
        price=price,
    )
    session_store.save(session)

    logger.info(
        "analyze: session=%s brand=%s model=%s confidence=%s clarify=%s",
        session.session_id,
        analysis.brand,
        analysis.model,
        analysis.confidence.value,
        analysis.needsClarification,
    )

    message = conversation.build_analysis_message(analysis, price)
    return _to_response(session, message)


@router.post("/clarify", response_model=VehicleAnalyzeResponse)
def clarify(payload: VehicleClarifyRequest) -> VehicleAnalyzeResponse:
    """Kullanıcının clarification yanıtını oturuma işler.

    brand/model yanıtı geldiğinde tahmin kesinleşir ve fiyat aralığı yeniden hesaplanır;
    condition yanıtı sıfır/2. el seçimini kaydeder.
    """
    session = session_store.get(payload.sessionId)
    if session is None:
        raise HTTPException(404, "Oturum bulunamadı, fotoğrafı tekrar yükler misin?")

    analysis = session.analysis
    value = payload.value.strip()

    if payload.field is ClarificationField.CONDITION:
        secim = value.lower()
        if secim not in {"new", "used", "sıfır", "sifir", "2. el", "ikinci el"}:
            raise HTTPException(422, "Geçersiz seçim: 'new' veya 'used' bekleniyor.")
        condition = (
            VehicleCondition.NEW if secim in {"new", "sıfır", "sifir"} else VehicleCondition.USED
        )
        session.condition = condition
        session_store.save(session)
        if session.price is None:
            raise HTTPException(409, "Bu oturum için fiyat aralığı yok.")
        message = conversation.build_condition_message(analysis, session.price, condition)
        return _to_response(session, message)

    if payload.field is ClarificationField.BRAND:
        analysis.brand = value
    else:
        analysis.model = value

    # Kullanıcı bilgiyi kendisi verdi: artık tahmin değil, kesin bilgi.
    if analysis.brand and analysis.model:
        analysis.confidence = Confidence.HIGH
        analysis.needsClarification = False
        analysis.clarificationField = None
        analysis.clarificationQuestion = None
    else:
        analysis.confidence = Confidence.MEDIUM
        analysis.needsClarification = True
        analysis.clarificationField = ClarificationField.MODEL
        analysis.clarificationQuestion = f"{analysis.brand} için model bilgisini yazar mısın?"

    session.price = price_service.get_price_range(
        analysis.brand, analysis.model, analysis.vehicleCategory
    )
    session_store.save(session)

    message = conversation.build_brand_updated_message(analysis)
    if session.price is not None:
        message += "\n" + conversation.build_analysis_message(analysis, session.price).split("\n", 1)[1]
    return _to_response(session, message)
