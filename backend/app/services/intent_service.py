"""Niyet tespiti — kullanıcının hangi senaryoda olduğunu anlar.

Brief orchestrator'ın "ürün sorgusu / araç sorgusu / restoran sorgusu" ayrımını
kendisi yapmasını istiyor. Şu an kural tabanlı: anahtar kelime eşleşmesi.

Neden kural tabanlı: sohbet modeli (GPT-OSS 120B) henüz bağlı değil. Arayüz
(`detect_intent`) aynı kalacak şekilde tasarlandı; model geldiğinde bu dosyanın
içi değişir, çağıran taraf değişmez.
"""

from __future__ import annotations

import logging
import unicodedata
from enum import Enum

logger = logging.getLogger(__name__)


class Intent(str, Enum):
    PRODUCT = "product"
    VEHICLE = "vehicle"
    RESTAURANT = "restaurant"
    LIMIT_QUESTION = "limit_question"
    """Kullanıcı limitini/bütçesini soruyor."""
    GREETING = "greeting"
    HELP = "help"


#: Niyet -> tetikleyici kökler. Türkçe ekler için "başlıyor mu" bakılır.
_KEYWORDS: dict[Intent, tuple[str, ...]] = {
    Intent.VEHICLE: (
        "araba", "arac", "araç", "otomobil", "oto", "tasit", "taşıt",
        "bmw", "mercedes", "audi", "toyota", "renault", "volkswagen", "fiat", "honda",
        "sifir km", "sıfır km", "ikinci el", "2. el",
    ),
    Intent.RESTAURANT: (
        "restoran", "restaurant", "lokanta", "kafe", "cafe", "yemek", "hesap",
        "aksam yemegi", "akşam yemeği", "kahvalti", "kahvaltı", "menu", "menü",
        "garson", "masa", "rezervasyon", "bar", "mekan", "mekân", "kafeterya",
    ),
    Intent.PRODUCT: (
        "ayakkabi", "ayakkabı", "sneaker", "spor ayakkabi", "bot", "canta", "çanta",
        "saat", "telefon", "laptop", "bilgisayar", "kiyafet", "kıyafet", "ceket",
        "urun", "ürün", "magaza", "mağaza", "vitrin", "alisveris", "alışveriş",
    ),
    Intent.LIMIT_QUESTION: (
        "limit", "butce", "bütçe", "ne kadar param", "harcayabilir", "gelirim",
        "borcum", "taksitim", "odeyebilir", "ödeyebilir",
    ),
    Intent.GREETING: ("merhaba", "selam", "gunaydin", "günaydın", "iyi aksamlar", "hey"),
    Intent.HELP: ("yardim", "yardım", "nasil calis", "nasıl çalış", "ne yapabilir", "neler yapabilir"),
}

#: Belirsizlikte hangi niyetin öncelikli olduğu — daha spesifik olan önce.
_PRIORITY = (
    Intent.VEHICLE,
    Intent.RESTAURANT,
    Intent.PRODUCT,
    Intent.LIMIT_QUESTION,
    Intent.HELP,
    Intent.GREETING,
)


def normalize(text: str) -> str:
    """Küçük harfe indirger ve Türkçe aksanları sadeleştirir.

    Kullanıcı "araç" da yazabilir "arac" da; ikisi de eşleşmeli.
    """
    lowered = text.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")


def detect_intent(text: str) -> Intent | None:
    """Metinden niyet çıkarır; hiçbiri eşleşmezse None."""
    if not text or not text.strip():
        return None

    normalized = normalize(text)
    eslesen = {
        intent
        for intent, kokler in _KEYWORDS.items()
        if any(normalize(k) in normalized for k in kokler)
    }

    for intent in _PRIORITY:
        if intent in eslesen:
            logger.info("Niyet: '%s' -> %s", text[:40], intent.value)
            return intent

    return None


#: Fotoğraf geldiğinde niyet çıkarılamazsa sorulacak soru.
SCENARIO_QUESTION = "Fotoğrafta ne var — bir ürün mü, araç mı, yoksa bir mekân mı?"
