"""VLM istemcisi.

Gerçek on-prem endpoint (vLLM / Qwen-VL) bağlandığında değişecek TEK dosya burasıdır.
Kontrat (`VehicleAnalysis`) aynı kaldığı için frontend, orchestrator ve kredi servisi
bu değişiklikten etkilenmez.

Akış:
    MockVLMClient  -> contracts/test-cases/vehicle_cases.json senaryolarını taklit eder
    RealVLMClient  -> mentörlerden endpoint gelince doldurulacak (TODO)
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Protocol

from app.config import Settings
from app.models.vehicle import ClarificationField, Confidence, VehicleAnalysis

logger = logging.getLogger(__name__)

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts"
TEST_CASES_PATH = CONTRACTS_DIR / "test-cases" / "vehicle_cases.json"
PROMPT_PATH = CONTRACTS_DIR / "prompts" / "vehicle_analysis_v1.md"

#: Model hiç parse edilemeyen bir şey döndürürse kullanılacak güvenli çıktı.
#: Uydurmak yerine kullanıcıya sormak tercih edilir.
FALLBACK_ANALYSIS = VehicleAnalysis(
    brand=None,
    model=None,
    confidence=Confidence.LOW,
    needsClarification=True,
    clarificationField=ClarificationField.BRAND,
    clarificationQuestion="Fotoğraftan aracı net seçemedim, markasını yazar mısın?",
)


class VLMClient(Protocol):
    """Orchestrator'ın gördüğü arayüz."""

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis: ...


def parse_vlm_output(raw: str) -> VehicleAnalysis:
    """Modelin ham metnini VehicleAnalysis'e çevirir.

    Savunma katmanı: model JSON'u markdown bloğuna sarar veya önüne cümle koyarsa
    ilk '{' ile son '}' arası kesilip parse edilir. Yine olmazsa FALLBACK döner —
    asla uydurulmuş bir marka/model dönmez.
    """
    try:
        start, end = raw.index("{"), raw.rindex("}") + 1
        return VehicleAnalysis.model_validate(json.loads(raw[start:end]))
    except (ValueError, TypeError) as exc:
        logger.warning("VLM çıktısı parse edilemedi (%s); fallback kullanılıyor.", exc)
        return FALLBACK_ANALYSIS


class MockVLMClient:
    """Gerçek model yokken kontratı taklit eder.

    Deterministiktir: aynı dosya adı her zaman aynı senaryoyu döndürür, böylece
    frontend ve testler tahmin edilebilir davranır. Dosya adı hiçbir senaryoyla
    eşleşmezse demo hedefi olan "BMW 3 Series" sonucu döner.
    """

    DEFAULT_CASE_ID = "clear_bmw_sedan"

    def __init__(self, cases_path: Path = TEST_CASES_PATH) -> None:
        self._cases = self._load_cases(cases_path)

    @staticmethod
    def _load_cases(path: Path) -> dict[str, VehicleAnalysis]:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {
            case["id"]: VehicleAnalysis.model_validate(case["expected"])
            for case in data["cases"]
        }

    def _match_case_id(self, filename: str) -> str:
        """Dosya adından senaryo seçer.

        Örn. 'blurry_car.jpg' -> blurry_photo, 'IMG_bmw_logo.png' -> logo_only_model_unclear.
        """
        name = filename.lower()
        keywords: list[tuple[tuple[str, ...], str]] = [
            # Sıra önemli: "nologo" içinde "logo" da geçtiği için önce o kontrol edilir.
            (("nologo", "no_logo", "rear", "arka"), "no_logo_visible"),
            (("logo",), "logo_only_model_unclear"),
            (("blurry", "bulanik"), "blurry_photo"),
            (("night", "gece", "dark"), "night_photo"),
            (("shoe", "ayakkabi", "notcar"), "not_a_vehicle"),
            (("parking", "otopark", "multiple"), "multiple_vehicles"),
            (("corolla", "toyota"), "clear_toyota_corolla"),
            (("bmw",), "clear_bmw_sedan"),
        ]
        for tokens, case_id in keywords:
            if any(token in name for token in tokens):
                return case_id
        return self.DEFAULT_CASE_ID

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis:
        case_id = self._match_case_id(filename)
        logger.info("MockVLM: '%s' -> senaryo '%s'", filename, case_id)
        return self._cases[case_id].model_copy(deep=True)


class RealVLMClient:
    """On-prem VLM istemcisi.

    TODO(Kişi 2 + Kişi 3): mentörlerden endpoint geldiğinde doldurulacak.
      1. Görseli base64'e çevir, uzun kenarı 1024 px'e indir.
      2. contracts/prompts/vehicle_analysis_v1.md içindeki sistem prompt'unu gönder.
      3. Mümkünse guided_json / response_format={"type": "json_object"} kullan.
      4. Yanıtı parse_vlm_output() ile çöz — ham metne asla güvenme.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._system_prompt = self._load_system_prompt()

    @staticmethod
    def _load_system_prompt() -> str:
        text = PROMPT_PATH.read_text(encoding="utf-8")
        blocks = text.split("```text")
        if len(blocks) < 2:
            raise RuntimeError("Prompt dokümanında 'text' kod bloğu bulunamadı.")
        return blocks[1].split("```")[0].strip()

    def analyze_vehicle(self, image_bytes: bytes, filename: str) -> VehicleAnalysis:
        raise NotImplementedError(
            "Gerçek VLM endpointi henüz bağlanmadı. USE_MOCK_VLM=true ile çalışın."
        )


def build_vlm_client(settings: Settings) -> VLMClient:
    if settings.use_mock_vlm or not settings.vlm_base_url:
        return MockVLMClient()
    return RealVLMClient(settings)
