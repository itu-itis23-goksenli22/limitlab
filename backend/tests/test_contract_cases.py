"""contracts/test-cases/vehicle_cases.json senaryolarını doğrular.

Bugün MockVLMClient'ı test ediyor; gerçek VLM bağlandığında aynı senaryolar
model değerlendirme tablosunun girdisi olur.
"""

import json
from pathlib import Path

import pytest

from app.models.vehicle import VehicleAnalysis
from app.services.vlm_client import (
    FALLBACK_ANALYSIS,
    MockVLMClient,
    TEST_CASES_PATH,
    parse_vlm_output,
)

CASES = json.loads(Path(TEST_CASES_PATH).read_text(encoding="utf-8"))["cases"]
CASE_IDS = [c["id"] for c in CASES]


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_every_case_matches_the_schema(case):
    """Beklenen çıktılar VehicleAnalysis kontratına uymalı."""
    analysis = VehicleAnalysis.model_validate(case["expected"])
    if analysis.needsClarification:
        assert analysis.clarificationField is not None
        assert analysis.clarificationQuestion
    else:
        assert analysis.clarificationField is None


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_mock_client_reproduces_case_by_filename(case):
    """Mock istemci, senaryonun dosya adıyla çağrıldığında o senaryoyu döndürür."""
    client = MockVLMClient()
    result = client.analyze_vehicle(b"fake", case["input"]["imageHint"])
    assert result == VehicleAnalysis.model_validate(case["expected"])


def test_low_confidence_always_asks_a_question():
    """Halüsinasyon kuralı: emin değilse mutlaka sorar."""
    for case in CASES:
        expected = case["expected"]
        if expected["confidence"] == "low":
            assert expected["needsClarification"] is True, case["id"]


def test_unknown_filename_falls_back_to_demo_case():
    client = MockVLMClient()
    result = client.analyze_vehicle(b"fake", "IMG_1234.jpg")
    assert (result.brand, result.model) == ("BMW", "3 Series")


def test_mock_is_deterministic():
    client = MockVLMClient()
    assert client.analyze_vehicle(b"a", "bmw.jpg") == client.analyze_vehicle(b"b", "bmw.jpg")


# --- parse_vlm_output savunma katmanı ---------------------------------


def test_parse_handles_markdown_wrapped_json():
    raw = '```json\n{"brand":"BMW","model":"3 Series","vehicleCategory":"sedan","confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}\n```'
    assert parse_vlm_output(raw).brand == "BMW"


def test_parse_handles_leading_prose():
    raw = 'Tabii! İşte sonuç: {"brand":"Toyota","model":"Corolla","vehicleCategory":"sedan","confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}'
    assert parse_vlm_output(raw).model == "Corolla"


def test_parse_returns_fallback_on_garbage():
    """Model saçmalarsa marka uydurulmaz, kullanıcıya sorulur."""
    assert parse_vlm_output("bilmiyorum abi") == FALLBACK_ANALYSIS


def test_parse_returns_fallback_when_schema_violated():
    raw = '{"brand":"BMW","confidence":"çok eminim"}'
    assert parse_vlm_output(raw) == FALLBACK_ANALYSIS
