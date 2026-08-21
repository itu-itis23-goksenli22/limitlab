"""Kullanıcının finansal profili — prototipte seçilebilir personalar.

Gerçek üründe bu veriler çekirdek bankacılıktan gelir ve kullanıcı SEÇMEZ.
Demo için birden çok persona var: karar motorunun farklı sonuçlarını (uygun /
limit artırımı / ihtiyaç kredisi / dürüst ret) aynı fotoğrafla gösterebilmek
için. Sunumda bu ayrım açıkça söylenmeli.

Personaların kendisi `contracts/decision-rules.json` içinde durur — eşiklerle
aynı dosyada, çünkü ikisi birlikte anlam taşıyor ve frontend demo motoru da
aynı dosyayı okuyor.

Arayüz (get_profile) aynı kaldığı için gerçek kaynak bağlandığında yalnızca
bu dosya değişir.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import DEFAULT_PERSONA_ID, PERSONA_RULES


@dataclass(frozen=True)
class UserProfile:
    profile_id: str
    display_name: str
    """Müşterinin adı soyadı — persona seçicide ve dışa aktarılan kayıtta görünür."""
    first_name: str
    """Asistanın hitap ettiği ad. Sohbette "Zeynep, ..." diye seslenmek için;
    soyadıyla hitap etmek bankacılık sohbetinde fazla resmî kaçıyor."""
    segment: str
    """Personanın uzmanlığı/hayat durumu (öğrenci, emekli öğretmen, serbest
    tasarımcı…). Rakamlar tek başına kimin konuştuğunu anlatmıyordu."""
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
    note: str = ""
    """Bu personanın demoda ne gösterdiği — sunumda seçiciyi açıklamak için."""

    @property
    def disposable_income(self) -> float:
        """Gider ve mevcut taksitler sonrası aylık nefes payı."""
        return self.monthly_income - self.monthly_expenses - self.existing_monthly_debt

    @property
    def funding_capacity(self) -> float:
        """Limit ürünleriyle finanse edilebilecek azami tutar."""
        return self.available_limit + self.max_limit_increase


DEFAULT_PROFILE_ID = DEFAULT_PERSONA_ID

PROFILES: dict[str, UserProfile] = {
    kayit["profileId"]: UserProfile(
        profile_id=kayit["profileId"],
        display_name=kayit["displayName"],
        # Ad alanları sözleşmeye sonradan girdi: eski bir decision-rules.json
        # ile de çalışsın diye ada soyadın ilk parçasından düşülüyor.
        first_name=kayit.get("firstName") or kayit["displayName"].split()[0],
        segment=kayit.get("segment", ""),
        monthly_income=kayit["monthlyIncome"],
        monthly_expenses=kayit["monthlyExpenses"],
        existing_monthly_debt=kayit["existingMonthlyDebt"],
        total_limit=kayit["totalLimit"],
        available_limit=kayit["availableLimit"],
        max_limit_increase=kayit["maxLimitIncrease"],
        note=kayit.get("note", ""),
    )
    for kayit in PERSONA_RULES
}

#: Geriye dönük uyumluluk — eski testler ve dokümanlar bunu kullanıyor.
DEMO_PROFILE = PROFILES[DEFAULT_PROFILE_ID]


def get_profile(profile_id: str | None = None) -> UserProfile:
    """Persona döner; bilinmeyen/boş kimlikte varsayılana düşer."""
    return PROFILES.get((profile_id or "").strip().lower(), DEMO_PROFILE)


def list_profiles() -> list[UserProfile]:
    return list(PROFILES.values())
