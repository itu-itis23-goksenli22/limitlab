"""Sahne ön eleme modelleri.

contracts/scene-triage.schema.json dosyasının Python karşılığı.

Orchestrator, üç uzman analizden (ürün / araç / restoran) hangisini çağıracağını
analizden önce bilmek zorunda. Eskiden bunu kullanıcıya soruyordu; apaçık bir araba
fotoğrafına "bu bir ürün mü, araç mı?" diye sormak asistanı kör gösteriyordu.
Artık önce bu ucuz çağrı yapılır, soru yalnızca kadrajda gerçekten birden fazla
konu varsa sorulur.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.models.vehicle import Confidence


class Scene(str, Enum):
    PRODUCT = "product"
    VEHICLE = "vehicle"
    RESTAURANT = "restaurant"
    UNKNOWN = "unknown"


class SceneCandidate(BaseModel):
    """Kadrajda bulunan bir konu."""

    scene: Scene
    label: str = Field(min_length=1, max_length=40)
    """Kullanıcıya gösterilecek kısa isim: 'spor ayakkabı', 'kırmızı araba'."""


class SceneTriage(BaseModel):
    """VLM'in yönlendirme adımında döndürdüğü tek çıktı."""

    scene: Scene = Scene.UNKNOWN
    summary: str | None = None
    """Ne gördüğünün tek cümlelik gözlemi — asistan bunu söyleyerek konuşmayı kişiselleştirir."""
    candidates: list[SceneCandidate] = Field(default_factory=list, max_length=3)
    confidence: Confidence = Confidence.LOW
    needsClarification: bool = True
    clarificationQuestion: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "SceneTriage":
        if self.needsClarification and not self.clarificationQuestion:
            raise ValueError("needsClarification=true ise clarificationQuestion dolu olmalı.")
        if not self.needsClarification and self.clarificationQuestion:
            raise ValueError("needsClarification=false ise clarificationQuestion null olmalı.")
        return self

    @property
    def routable_scene(self) -> Scene | None:
        """Soru sormadan doğrudan gidilebilecek senaryo — yoksa None.

        Model emin değilse ya da kadrajda birden fazla konu varsa None döner;
        o zaman kullanıcıya sorulur.
        """
        if self.needsClarification or self.scene is Scene.UNKNOWN:
            return None
        return self.scene

    @property
    def distinct_candidate_scenes(self) -> list[Scene]:
        """Adaylarda geçen farklı senaryolar, ilk görülme sırasında."""
        gorulen: list[Scene] = []
        for aday in self.candidates:
            if aday.scene not in gorulen:
                gorulen.append(aday.scene)
        return gorulen
