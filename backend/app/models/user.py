"""Kullanıcı profili modelleri.

Daha önce `models/product.py` içindeydi; ürün akışıyla ilgisi yok, kullanıcı
ucunun (routers/user.py) sözleşmesi.
"""

from __future__ import annotations

from pydantic import BaseModel


class UserProfileResponse(BaseModel):
    profileId: str
    displayName: str
    """Adı soyadı."""
    firstName: str
    """Asistanın hitap ettiği ad."""
    segment: str = ""
    """Personanın uzmanlığı: "Üniversite öğrencisi", "Emekli öğretmen"…"""
    monthlyIncome: float
    monthlyExpenses: float
    existingMonthlyDebt: float
    totalLimit: float
    availableLimit: float
    maxLimitIncrease: float
    disposableIncome: float
    note: str = ""
    """Personanın demoda ne gösterdiği — seçicide açıklama olarak kullanılır."""
