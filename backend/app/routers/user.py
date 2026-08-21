"""Kullanıcı profili — demo personaları.

Gerçek üründe profil çekirdek bankacılıktan gelir ve seçilemez; personalar
karar motorunun üç sonucunu tek demoda gösterebilmek için var.
"""

from fastapi import APIRouter

from app.models.user import UserProfileResponse
from app.services import user_profile
from app.services.user_profile import UserProfile

router = APIRouter(prefix="/api/v1/user", tags=["user"])


def _to_response(p: UserProfile) -> UserProfileResponse:
    return UserProfileResponse(
        profileId=p.profile_id,
        displayName=p.display_name,
        firstName=p.first_name,
        segment=p.segment,
        monthlyIncome=p.monthly_income,
        monthlyExpenses=p.monthly_expenses,
        existingMonthlyDebt=p.existing_monthly_debt,
        totalLimit=p.total_limit,
        availableLimit=p.available_limit,
        maxLimitIncrease=p.max_limit_increase,
        disposableIncome=p.disposable_income,
        note=p.note,
    )


@router.get("/profile", response_model=UserProfileResponse)
def profile(profileId: str | None = None) -> UserProfileResponse:
    return _to_response(user_profile.get_profile(profileId))


@router.get("/profiles", response_model=list[UserProfileResponse])
def profiles() -> list[UserProfileResponse]:
    return [_to_response(p) for p in user_profile.list_profiles()]
