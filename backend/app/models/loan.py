"""Kredi simülasyonu request/response modelleri — Kişi 4 x Kişi 2 sözleşmesi."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

if TYPE_CHECKING:  # Katman sırası: modeller servislere çalışma anında bağlı olmamalı.
    from app.services.loan_service import LoanSimulation


class LoanSimulationRequest(BaseModel):
    vehiclePrice: float = Field(gt=0, description="Araç fiyatı (TL)")
    downPayment: float = Field(ge=0, default=0, description="Peşinat (TL)")
    termMonths: int = Field(gt=0, description="Vade (ay)")

    model_config = {
        "json_schema_extra": {
            "examples": [{"vehiclePrice": 1800000, "downPayment": 500000, "termMonths": 36}]
        }
    }


class LoanSimulationResponse(BaseModel):
    vehiclePrice: float
    downPayment: float
    termMonths: int
    loanAmount: float
    monthlyPayment: float
    totalPayment: float
    totalInterest: float
    monthlyRate: float
    currency: str

    @classmethod
    def from_simulation(cls, sim: "LoanSimulation") -> "LoanSimulationResponse":
        return cls(
            vehiclePrice=sim.vehicle_price,
            downPayment=sim.down_payment,
            termMonths=sim.term_months,
            loanAmount=sim.loan_amount,
            monthlyPayment=sim.monthly_payment,
            totalPayment=sim.total_payment,
            totalInterest=sim.total_interest,
            monthlyRate=sim.monthly_rate,
            currency=sim.currency,
        )


class LoanOptionsRequest(BaseModel):
    vehiclePrice: float = Field(gt=0)
    downPayment: float = Field(ge=0, default=0)


class LoanOptionsResponse(BaseModel):
    options: list[LoanSimulationResponse]
