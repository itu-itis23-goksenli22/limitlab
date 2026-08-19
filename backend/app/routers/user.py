"""Kullanıcı profili — arayüzün limit/gelir bilgisini gösterebilmesi için."""

from fastapi import APIRouter

from app.models.product import UserProfileResponse
from app.services import user_profile

router = APIRouter(prefix="/api/v1/user", tags=["user"])


@router.get("/profile", response_model=UserProfileResponse)
def profile() -> UserProfileResponse:
    p = user_profile.get_profile()
    return UserProfileResponse(
        displayName=p.display_name,
        monthlyIncome=p.monthly_income,
        monthlyExpenses=p.monthly_expenses,
        existingMonthlyDebt=p.existing_monthly_debt,
        totalLimit=p.total_limit,
        availableLimit=p.available_limit,
        maxLimitIncrease=p.max_limit_increase,
        disposableIncome=p.disposable_income,
    )
