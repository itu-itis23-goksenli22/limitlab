"""Kullanıcının finansal profili — prototipte mock.

Gerçek uygulamada bu bilgiler çekirdek bankacılık sisteminden gelir (gelir beyanı,
hesap hareketleri, mevcut kredi/kart taksitleri, ön onaylı limit kapasitesi).
Prototipte demo profili sabit; arayüz (get_profile) aynı kalacak şekilde tasarlandı.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UserProfile:
    user_id: str
    display_name: str
    monthly_income: float
    """Aylık net gelir."""
    monthly_expenses: float
    """Düzenli aylık gider (kira, fatura, market…)."""
    existing_monthly_debt: float
    """Mevcut kredi ve kart taksitlerinin aylık toplamı."""
    total_limit: float
    """Toplam hazır limit."""
    available_limit: float
    """Hazır limitin kullanılabilir kalan kısmı."""
    max_limit_increase: float
    """Ön onaylı limit artırım kapasitesi."""

    @property
    def disposable_income(self) -> float:
        """Gider ve mevcut taksitler sonrası aylık nefes payı."""
        return self.monthly_income - self.monthly_expenses - self.existing_monthly_debt

    @property
    def funding_capacity(self) -> float:
        """Limit ürünleriyle finanse edilebilecek azami tutar."""
        return self.available_limit + self.max_limit_increase


DEMO_PROFILE = UserProfile(
    user_id="demo",
    display_name="Demo Kullanıcı",
    monthly_income=65_000,
    monthly_expenses=38_000,
    existing_monthly_debt=6_500,
    total_limit=50_000,
    available_limit=32_000,
    max_limit_increase=25_000,
)


def get_profile(user_id: str | None = None) -> UserProfile:
    """Prototipte her zaman demo profilini döner."""
    return DEMO_PROFILE
