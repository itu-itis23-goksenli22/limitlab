"""contracts/test-cases/vehicle_cases.json senaryolarını doğrular.

Bugün MockVLMClient'ı test ediyor; gerçek VLM bağlandığında aynı senaryolar
model değerlendirme tablosunun girdisi olur.
"""

import json
from pathlib import Path

import pytest

from app.models.product import ProductAnalysis
from app.models.restaurant import RestaurantAnalysis
from app.models.scene import Scene, SceneTriage
from app.models.vehicle import VehicleAnalysis
from app.services.vlm_client import (
    FALLBACK_ANALYSIS,
    FALLBACK_PRODUCT_ANALYSIS,
    FALLBACK_SCENE_TRIAGE,
    PRODUCT_TEST_CASES_PATH,
    RESTAURANT_TEST_CASES_PATH,
    SCENE_TEST_CASES_PATH,
    MockVLMClient,
    TEST_CASES_PATH,
    parse_product_output,
    parse_scene_output,
    parse_vlm_output,
)

CASES = json.loads(Path(TEST_CASES_PATH).read_text(encoding="utf-8"))["cases"]
CASE_IDS = [c["id"] for c in CASES]

PRODUCT_CASES = json.loads(
    Path(PRODUCT_TEST_CASES_PATH).read_text(encoding="utf-8")
)["cases"]
PRODUCT_CASE_IDS = [c["id"] for c in PRODUCT_CASES]

RESTAURANT_CASES = json.loads(
    Path(RESTAURANT_TEST_CASES_PATH).read_text(encoding="utf-8")
)["cases"]
RESTAURANT_CASE_IDS = [c["id"] for c in RESTAURANT_CASES]

SCENE_CASES = json.loads(Path(SCENE_TEST_CASES_PATH).read_text(encoding="utf-8"))["cases"]
SCENE_CASE_IDS = [c["id"] for c in SCENE_CASES]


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


# --- Senaryo A: ürün kontratı ------------------------------------------


@pytest.mark.parametrize("case", PRODUCT_CASES, ids=PRODUCT_CASE_IDS)
def test_every_product_case_matches_the_schema(case):
    analysis = ProductAnalysis.model_validate(case["expected"])
    if analysis.needsClarification:
        assert analysis.clarificationField is not None
        assert analysis.clarificationQuestion
    else:
        assert analysis.clarificationField is None


@pytest.mark.parametrize("case", PRODUCT_CASES, ids=PRODUCT_CASE_IDS)
def test_mock_client_reproduces_product_case_by_filename(case):
    client = MockVLMClient()
    result = client.analyze_product(b"fake", case["input"]["imageHint"])
    assert result == ProductAnalysis.model_validate(case["expected"])


def test_price_is_always_a_range_never_a_single_number():
    """Fiyat tek sayı olarak dönmez; iki uç birlikte ya vardır ya yoktur."""
    for case in PRODUCT_CASES:
        lo = case["expected"]["estimatedPriceMin"]
        hi = case["expected"]["estimatedPriceMax"]
        assert (lo is None) == (hi is None), case["id"]
        if lo is not None:
            assert lo < hi, case["id"]


def test_wide_price_ranges_must_be_low_confidence():
    """Aralık 2 katından genişse model emin değil demektir (prompt § 1.3)."""
    for case in PRODUCT_CASES:
        e = case["expected"]
        if e["estimatedPriceMin"]:
            genislik = e["estimatedPriceMax"] / e["estimatedPriceMin"]
            if genislik > 2:
                assert e["confidence"] == "low", case["id"]


def test_low_confidence_product_always_asks_a_question():
    for case in PRODUCT_CASES:
        if case["expected"]["confidence"] == "low":
            assert case["expected"]["needsClarification"] is True, case["id"]


def test_unknown_product_filename_falls_back_to_demo_case():
    result = MockVLMClient().analyze_product(b"fake", "IMG_4242.jpg")
    assert (result.brand, result.productName) == ("Nike", "Air Force 1")


def test_product_parse_handles_markdown_wrapped_json():
    raw = '```json\n{"category":"sneaker","brand":"Nike","productName":"Air Force 1","attributes":[],"estimatedPriceMin":4000,"estimatedPriceMax":5200,"confidence":"high","needsClarification":false,"clarificationField":null,"clarificationQuestion":null}\n```'
    assert parse_product_output(raw).brand == "Nike"


def test_product_parse_returns_fallback_on_garbage():
    """Model saçmalarsa marka da fiyat da uydurulmaz."""
    result = parse_product_output("valla bilemedim")
    assert result == FALLBACK_PRODUCT_ANALYSIS
    assert result.estimatedPriceMin is None


def test_product_parse_rejects_inverted_price_range():
    raw = '{"category":"bag","brand":null,"productName":null,"attributes":[],"estimatedPriceMin":9000,"estimatedPriceMax":100,"confidence":"low","needsClarification":true,"clarificationField":"price","clarificationQuestion":"Fiyat?"}'
    assert parse_product_output(raw) == FALLBACK_PRODUCT_ANALYSIS


# --- Senaryo B: restoran kontratı --------------------------------------


@pytest.mark.parametrize("case", RESTAURANT_CASES, ids=RESTAURANT_CASE_IDS)
def test_every_restaurant_case_matches_the_schema(case):
    analysis = RestaurantAnalysis.model_validate(case["expected"])
    if analysis.needsClarification:
        assert analysis.clarificationField is not None
        assert analysis.clarificationQuestion
    else:
        assert analysis.clarificationField is None


@pytest.mark.parametrize("case", RESTAURANT_CASES, ids=RESTAURANT_CASE_IDS)
def test_mock_client_reproduces_restaurant_case_by_filename(case):
    result = MockVLMClient().analyze_restaurant(b"fake", case["input"]["imageHint"])
    assert result == RestaurantAnalysis.model_validate(case["expected"])


def test_district_is_never_guessed_without_a_clue():
    """İpucu yoksa semt tahmini yapılmaz — yanlış semt yanlış fiyat demek."""
    for case in RESTAURANT_CASES:
        e = case["expected"]
        if e["district"] and e["confidence"] != "high":
            assert e["needsClarification"] is True, case["id"]


def test_per_person_range_is_never_wider_than_double():
    for case in RESTAURANT_CASES:
        lo, hi = case["expected"]["perPersonMin"], case["expected"]["perPersonMax"]
        assert (lo is None) == (hi is None), case["id"]
        if lo:
            assert lo < hi <= lo * 2, case["id"]


# --- Sahne ön elemesi ---------------------------------------------------


@pytest.mark.parametrize("case", SCENE_CASES, ids=SCENE_CASE_IDS)
def test_every_scene_case_matches_the_schema(case):
    triage = SceneTriage.model_validate(case["expected"])
    if triage.needsClarification:
        assert triage.clarificationQuestion
    else:
        assert triage.clarificationQuestion is None


@pytest.mark.parametrize("case", SCENE_CASES, ids=SCENE_CASE_IDS)
def test_mock_returns_the_scene_case_for_its_hint(case):
    triage = MockVLMClient().triage(b"fake", case["input"]["imageHint"])

    assert triage.model_dump() == SceneTriage.model_validate(case["expected"]).model_dump()


def test_single_subject_never_asks_which_scenario():
    """Tek konu varsa soru sorulmaz — bu adımın var olma sebebi."""
    tekli = [c for c in SCENE_CASES if len(c["expected"]["candidates"]) == 1]
    assert tekli, "en az bir tek konulu senaryo olmalı"

    for case in tekli:
        triage = SceneTriage.model_validate(case["expected"])
        assert triage.needsClarification is False
        assert triage.routable_scene is not None


def test_two_different_subjects_always_ask():
    coklu = [
        c
        for c in SCENE_CASES
        if len({a["scene"] for a in c["expected"]["candidates"]}) > 1
    ]
    assert coklu, "en az bir çok konulu senaryo olmalı"

    for case in coklu:
        triage = SceneTriage.model_validate(case["expected"])
        assert triage.needsClarification is True
        assert triage.routable_scene is None


def test_broken_scene_output_falls_back_to_asking():
    """Bozuk çıktıda senaryo uydurulmaz."""
    triage = parse_scene_output("model bugün müsait değil")

    assert triage is FALLBACK_SCENE_TRIAGE
    assert triage.scene is Scene.UNKNOWN
    assert triage.routable_scene is None


def test_scene_output_survives_markdown_wrapping():
    ham = '```json\n{"scene":"vehicle","summary":"beyaz bir sedan",' \
          '"candidates":[{"scene":"vehicle","label":"sedan"}],"confidence":"high",' \
          '"needsClarification":false,"clarificationQuestion":null}\n```'

    assert parse_scene_output(ham).routable_scene is Scene.VEHICLE
