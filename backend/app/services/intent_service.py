"""Niyet tespiti — kullanıcının hangi senaryoda olduğunu anlar.

Brief orchestrator'ın "ürün sorgusu / araç sorgusu / restoran sorgusu" ayrımını
kendisi yapmasını istiyor. Şu an kural tabanlı: anahtar kelime eşleşmesi.

Eşleşme **kelime sınırında** yapılır, ham `in` ile değil. Ham substring araması
sessizce yanlış senaryoya götürüyordu: "oto" kökü "fotoğraf" kelimesinin içinde
geçtiği için "fotoğrafı yükledim" mesajı araç senaryosuna düşüyor, asistan ürün
fotoğrafına "BMW 3 Series" diyordu. Aynı şekilde "masa" kökü "masaüstü"nün,
"bot" kökü "robot"un içinde geçiyordu.

Kural: metin kelimelere bölünür; bir kök, kelimenin **başına** uyuyorsa eşleşir
(Türkçe ekler için: "araba" -> "arabayı"). Kısa ve başka kelimelerin içinde
geçmeye müsait kökler `_EXACT_ONLY` içinde işaretlenir; onlar tam kelime olarak
aranır.

Neden kural tabanlı: sohbet modeli (GPT-OSS 120B) henüz bağlı değil. Arayüz
(`detect_intent`) aynı kalacak şekilde tasarlandı; model geldiğinde bu dosyanın
içi değişir, çağıran taraf değişmez.
"""

from __future__ import annotations

import logging
import re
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

    # --- Alışverişten uzaklaşan niyetler --------------------------------
    # Bunlar olmadan her eşleşmeyen mesaj "ne almak istediğini yazabilirsin"e
    # düşüyordu; yani asistan, alışveriş istemediğini söyleyen kullanıcıyı bile
    # alışverişe davet ediyordu.

    FINANCIAL_STRESS = "financial_stress"
    """Kullanıcı parasal zorluk anlatıyor: "borçlarıma zor yetişiyorum".
    Her şeyin önünde gelir — bu mesaja ürün önerisiyle karşılık verilmez."""
    PUSHBACK = "pushback"
    """Kullanıcı asistanın kendisinden şikâyetçi: "beni almaya zorluyorsun"."""
    DECLINE = "decline"
    """Kullanıcı almak istemediğini söylüyor: "bir şey almak istemiyorum"."""


#: Niyet -> tetikleyici kökler. Kelime başına uyan kök eşleşir (ek alabilir).
_KEYWORDS: dict[Intent, tuple[str, ...]] = {
    Intent.VEHICLE: (
        "araba", "arac", "araç", "otomobil", "oto", "tasit", "taşıt",
        "bmw", "mercedes", "audi", "toyota", "renault", "volkswagen", "fiat", "honda",
        "sifir km", "sıfır km", "ikinci el", "2. el",
    ),
    Intent.RESTAURANT: (
        "restoran", "restaurant", "lokanta", "kafe", "cafe", "yemek", "yemeg", "yemeğ",
        "hesap", "hesabi", "hesabı", "hesaba",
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
        "borcum", "taksitim", "odeyebilir", "ödeyebilir", "hesabim", "hesabım",
    ),
    Intent.GREETING: ("merhaba", "selam", "gunaydin", "günaydın", "iyi aksamlar", "hey"),
    Intent.FINANCIAL_STRESS: (
        "zor yetis", "zor yetiş", "yetisemiyorum", "yetişemiyorum",
        "odeyemiyorum", "ödeyemiyorum", "gecinemiyorum", "geçinemiyorum",
        "param yok", "paramiz yok", "param bitti", "maasim yetmiyor", "maaşım yetmiyor",
        "borc batag", "borç batağ", "borctan", "borçtan", "borcum cok", "borçlarım çok",
        "borclarim cok", "sikintidayim", "sıkıntıdayım", "zor durumda", "dar bogaz",
        "darbogaz", "darboğaz", "issizim", "işsizim", "zar zor", "iflas",
        "kira bile", "faturalari odeyem", "faturaları ödeyem",
    ),
    Intent.PUSHBACK: (
        "zorluyorsun", "zorlama", "baski yapiyorsun", "baskı yapıyorsun",
        "israr etme", "ısrar etme", "satmaya calis", "satmaya çalış",
        "reklam yapma", "kandirmaya", "kandırmaya", "niye beni",
    ),
    Intent.DECLINE: (
        "istemiyorum", "istemem", "almayacagim", "almayacağım", "almam",
        "gerek yok", "vazgectim", "vazgeçtim", "ilgilenmiyorum", "bosver", "boşver",
    ),
    Intent.HELP: ("yardim", "yardım", "nasil calis", "nasıl çalış", "ne yapabilir", "neler yapabilir"),
}

#: Başka kelimelerin içinde geçebilen kısa kökler — tam kelime olarak aranır.
#: "oto" -> otomatik/fotoğraf değil; "masa" -> masaüstü değil; "bar" -> bardak değil.
#: Karşılaştırma normalize edilmiş biçim üzerinden yapılır (bkz. _EXACT_ONLY_NORM),
#: yoksa "hesabı" ile "hesabi" ayrı köklermiş gibi davranır.
_EXACT_ONLY: frozenset[str] = frozenset(
    {"oto", "bar", "masa", "bot", "hesap", "hesabı", "hesaba", "hey", "saat"}
)

#: Alışveriş niyetini iptal eden ifadeler. "ürün almak istemiyorum" cümlesindeki
#: "ürün" kelimesi eskiden ürün senaryosunu başlatıyordu; olumsuzlama görülürse
#: alışveriş niyetleri düşürülür.
_NEGATION: tuple[str, ...] = (
    "istemiyorum", "istemem", "almayacagim", "almayacağım", "almam",
    "gerek yok", "vazgectim", "vazgeçtim", "ilgilenmiyorum",
)

#: Olumsuzlama ile düşürülecek niyetler.
_SHOPPING = frozenset({Intent.PRODUCT, Intent.VEHICLE, Intent.RESTAURANT})

#: Belirsizlikte hangi niyetin öncelikli olduğu.
#:
#: Parasal zorluk her şeyin önünde: "borçlarıma zor yetişiyorum" cümlesinde geçen
#: "ürün" kelimesi yüzünden asistanın ürün fotoğrafı istemesi kabul edilemez.
#: Şikâyet ve ret de alışverişin önünde gelir.
_PRIORITY = (
    Intent.FINANCIAL_STRESS,
    Intent.PUSHBACK,
    Intent.DECLINE,
    Intent.VEHICLE,
    Intent.RESTAURANT,
    Intent.PRODUCT,
    Intent.LIMIT_QUESTION,
    Intent.HELP,
    Intent.GREETING,
)

#: Sohbeti alışverişten çıkaran niyetler — bekleyen soruyu bile bunlar geçer.
DISENGAGING = frozenset({Intent.FINANCIAL_STRESS, Intent.PUSHBACK, Intent.DECLINE})

_WORD_SPLIT = re.compile(r"[^0-9a-z]+")


def normalize(text: str) -> str:
    """Küçük harfe indirger ve Türkçe aksanları sadeleştirir.

    Kullanıcı "araç" da yazabilir "arac" da; ikisi de eşleşmeli.
    """
    lowered = text.casefold()
    decomposed = unicodedata.normalize("NFKD", lowered)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return stripped.replace("ı", "i").replace("ğ", "g").replace("ş", "s")


def _phrase(text: str) -> str:
    """Metni kelimelere bölüp tek boşlukla birleştirir — sınır aramasının zemini."""
    return " ".join(w for w in _WORD_SPLIT.split(normalize(text)) if w)


#: `_EXACT_ONLY` köklerinin normalize edilmiş hâli — modül yüklenirken bir kez.
_EXACT_ONLY_NORM: frozenset[str] = frozenset(_phrase(k) for k in _EXACT_ONLY)


def _matches(root: str, haystack: str) -> bool:
    """Kök, metinde kelime sınırında geçiyor mu?

    Kök `_EXACT_ONLY` içindeyse tam kelime aranır; değilse kelimenin başına
    uyması yeterlidir (Türkçe ekler: "limit" -> "limitim").
    """
    kok = _phrase(root)
    if not kok:
        return False
    son = r"(?: |$)" if kok in _EXACT_ONLY_NORM else ""
    return re.search(rf"(?:^| ){re.escape(kok)}{son}", haystack) is not None


def detect_intent(text: str) -> Intent | None:
    """Metinden niyet çıkarır; hiçbiri eşleşmezse None."""
    if not text or not text.strip():
        return None

    haystack = _phrase(text)
    if not haystack:
        return None

    eslesen = {
        intent
        for intent, kokler in _KEYWORDS.items()
        if any(_matches(kok, haystack) for kok in kokler)
    }

    # "araba almak istemiyorum" -> araç senaryosu başlatılmaz.
    if any(_matches(kok, haystack) for kok in _NEGATION):
        eslesen -= _SHOPPING

    for intent in _PRIORITY:
        if intent in eslesen:
            logger.info("Niyet: '%s' -> %s", text[:40], intent.value)
            return intent

    return None


#: Fotoğraf geldiğinde niyet çıkarılamazsa sorulacak soru.
SCENARIO_QUESTION = "Fotoğrafta ne var — bir ürün mü, araç mı, yoksa bir mekân mı?"
