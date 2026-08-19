"""Kredi simülasyonu endpointleri."""

from fastapi import APIRouter, Depends, HTTPException

from app.config import Settings, get_settings
from app.models.loan import (
    LoanOptionsRequest,
    LoanOptionsResponse,
    LoanSimulationRequest,
    LoanSimulationResponse,
)
from app.services.loan_service import (
    LoanValidationError,
    simulate_all_terms,
    simulate_loan,
)

router = APIRouter(prefix="/api/v1/loan", tags=["loan"])


@router.post("/simulate", response_model=LoanSimulationResponse)
def simulate(
    payload: LoanSimulationRequest,
    settings: Settings = Depends(get_settings),
) -> LoanSimulationResponse:
    """Tek bir vade için taksit hesaplar."""
    try:
        sim = simulate_loan(
            payload.vehiclePrice,
            payload.downPayment,
            payload.termMonths,
            monthly_rate=settings.loan_monthly_rate,
            allowed_terms=settings.loan_term_options,
            currency=settings.currency,
        )
    except LoanValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return LoanSimulationResponse.from_simulation(sim)


@router.post("/options", response_model=LoanOptionsResponse)
def options(
    payload: LoanOptionsRequest,
    settings: Settings = Depends(get_settings),
) -> LoanOptionsResponse:
    """Tüm vade seçeneklerini tek seferde döner (vade karşılaştırma tablosu için)."""
    try:
        sims = simulate_all_terms(
            payload.vehiclePrice,
            payload.downPayment,
            monthly_rate=settings.loan_monthly_rate,
            allowed_terms=settings.loan_term_options,
            currency=settings.currency,
        )
    except LoanValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    return LoanOptionsResponse(
        options=[LoanSimulationResponse.from_simulation(s) for s in sims]
    )
