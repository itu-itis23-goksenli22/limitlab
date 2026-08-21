"""Niyet sınıflandırıcısı — ağsız (httpx.MockTransport).

Sınanan asıl kural: model kural motorunun ÖNÜNE geçemez. Güvenlik, kumar,
küfür gibi niyetler sözlükten gelmeye devam etmeli; model yalnızca sözlüğün
boş döndüğü cümlelerde konuşmalı.
"""

import json

import httpx
import pytest

from app.config import Settings
from app.services.intent_classifier import (
    GeminiIntentClassifier,
    RuleIntentClassifier,
    VLLMIntentClassifier,
    _create_classifier,
)
from app.services.intent_service import Intent, detect_intent


def _vllm(handler, **ayar) -> VLLMIntentClassifier:
    settings = Settings(text_base_url="http://model.local", **ayar)
    return VLLMIntentClassifier(
        settings,
        client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://model.local"),
    )


def _reply(intent: str):
    def handler(request: httpx.Request) -> httpx.Response:
        handler.calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"intent": intent})}}]},
        )

    handler.calls = []
    return handler


# --- Varsayılan: yalnızca kural motoru ---------------------------------


def test_default_provider_makes_no_call():
    assert isinstance(_create_classifier(Settings()), RuleIntentClassifier)


def test_rule_classifier_matches_the_keyword_engine():
    kural = RuleIntentClassifier()

    assert kural.classify("kartım çalındı") is Intent.SECURITY_CONCERN
    assert kural.classify("bugün hava çok güzel") is None


# --- Kural önce, model sonra -------------------------------------------


def test_the_model_is_not_called_when_the_rules_match():
    """Kritik niyetler modele sorulmaz — hem deterministik hem ücretsiz."""
    handler = _reply("product")

    sonuc = _vllm(handler).classify("kartım çalındı")

    assert sonuc is Intent.SECURITY_CONCERN
    assert handler.calls == []


def test_the_model_fills_the_gap_when_the_rules_are_silent():
    handler = _reply("product")

    sonuc = _vllm(handler).classify("geçen gün gördüğüm o şeyi almak istiyorum")

    assert sonuc is Intent.PRODUCT
    assert len(handler.calls) == 1


def test_none_from_the_model_stays_none():
    """Model de bilmiyorsa zorlanmaz: alışveriş akışı uydurulmaz."""
    assert _vllm(_reply("none")).classify("kuantum fiziği üzerine düşünüyorum") is None


def test_an_unknown_label_is_ignored():
    """Uydurulmuş etiket niyet sayılmaz."""
    assert _vllm(_reply("satin_alma")).classify("bir şey lazım bana") is None


def test_a_broken_model_does_not_break_the_chat():
    def patlayan(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    assert _vllm(patlayan).classify("anlaşılmaz bir cümle") is None


def test_an_empty_message_is_not_sent_to_the_model():
    handler = _reply("greeting")

    assert _vllm(handler).classify("   ") is None
    assert handler.calls == []


# --- Yapılandırma -------------------------------------------------------


@pytest.mark.parametrize(
    "ayar,beklenen",
    [
        ({"intent_provider": "vllm", "text_base_url": "http://model.local"}, VLLMIntentClassifier),
        ({"intent_provider": "gemini", "gemini_api_key": "k"}, GeminiIntentClassifier),
    ],
)
def test_provider_selection(ayar, beklenen):
    assert isinstance(_create_classifier(Settings(**ayar)), beklenen)


def test_misconfiguration_falls_back_to_the_rules():
    """TEXT_BASE_URL yoksa sohbet düşmez, kural motoruyla devam eder."""
    assert isinstance(
        _create_classifier(Settings(intent_provider="vllm")), RuleIntentClassifier
    )


# --- Önek niyetleri: kök cümlenin başında, konu arkasında ---------------
#
# logs/limitini-sohbet-20260821-1203.json: iki gerçek soru "tabi" ve "değil"
# kökleri yüzünden onay/ret sayılıp kalıp "yardımcı olamam" cevabını aldı.


@pytest.mark.parametrize(
    "text",
    [
        "evet",
        "tamam",
        "aynen",
        "evet doğru",
        "tamam olur",
    ],
)
def test_bare_affirmations_are_still_affirmations(text: str):
    assert detect_intent(text) is Intent.AFFIRM


@pytest.mark.parametrize(
    "text",
    [
        "Tabi soruma cevap verirsen sakin devam edebilirim",
        "Peki bunu nasıl yapabilirim",
        "tamam ama önce şunu anlamam lazım",
    ],
)
def test_an_affirmation_prefix_does_not_swallow_the_sentence(text: str):
    """Kök önektir, mesajın kendisi değil — selamdaki kuralın aynısı."""
    assert detect_intent(text) is not Intent.AFFIRM


def test_a_suppressed_prefix_is_still_reported_for_the_reply():
    """Niyet elendi ama yanıt kurulurken bilinmeli: konu alan dışı değil."""
    from app.services.intent_service import suppressed_prefix_intent

    assert (
        suppressed_prefix_intent("Tabi soruma cevap verirsen sakin devam edebilirim")
        is Intent.AFFIRM
    )
