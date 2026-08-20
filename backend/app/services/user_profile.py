"""Kullanıcının finansal profili — prototipte seçilebilir personalar.

Gerçek üründe bu veriler çekirdek bankacılıktan gelir ve kullanıcı SEÇMEZ.
Demo için üç persona var: karar motorunun üç farklı sonucunu (uygun / limit
artırımı / dürüst ret) aynı fotoğrafla gösterebilmek için. Sunumda bu ayrım
açıkça söylenmeli.

Arayüz (get_profile) aynı kaldığı için gerçek kaynak bağlandığında yalnızca
bu dosya değişir.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UserProfile:
    profile_id: str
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


DEFAULT_PROFILE_ID = "orta"

PROFILES: dict[str, UserProfile] = {
    "dar": UserProfile(
        profile_id="dar",
        display_name="Dar Bütçe (Öğrenci)",
        monthly_income=28_000,
        monthly_expenses=22_000,
        existing_monthly_debt=2_500,
        total_limit=15_000,
        available_limit=8_000,
        max_limit_increase=5_000,
    ),
    "orta": UserProfile(
        profile_id="orta",
        display_name="Orta Gelir",
        monthly_income=65_000,
        monthly_expenses=38_000,
        existing_monthly_debt=6_500,
        total_limit=50_000,
        available_limit=32_000,
        max_limit_increase=25_000,
    ),
    "genis": UserProfile(
        profile_id="genis",
        display_name="Yüksek Gelir",
        monthly_income=180_000,
        monthly_expenses=90_000,
        existing_monthly_debt=15_000,
        total_limit=300_000,
        available_limit=250_000,
        max_limit_increase=150_000,
    ),
}

#: Geriye dönük uyumluluk — eski testler ve dokümanlar bunu kullanıyor.
DEMO_PROFILE = PROFILES[DEFAULT_PROFILE_ID]


def get_profile(profile_id: str | None = None) -> UserProfile:
    """Persona döner; bilinmeyen/boş kimlikte varsayılana düşer."""
    return PROFILES.get((profile_id or "").strip().lower(), DEMO_PROFILE)


def list_profiles() -> list[UserProfile]:
    return list(PROFILES.values())
