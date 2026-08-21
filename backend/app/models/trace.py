"""İzleyici modelleri — DEMO/GELİŞTİRME ARACI, ürünün parçası değil.

Bir sohbet turunda ne olduğunu arayüzün kenar rayına taşıyan kontrat: hangi
niyet çıktı, hangi adımlardan geçildi, modele TAM olarak ne gönderildi, ne
döndü. Arayüz tarafı `frontend/src/dev/` altındaki paneller.

Ürün akışı bu alanları OKUMAZ; `ChatResponse.trace` boş geldiğinde (izleyici
kapalıyken) sohbet birebir aynı çalışır.

Gizlilik: görsel baytları taşınmaz. İstek gövdesi kaydedilirken base64 görsel
verisi boyutuyla değiştirilir (bkz. services/trace.py `redact`).
"""

from __future__ import annotations

from pydantic import BaseModel


class TraceStep(BaseModel):
    """Ajanın o turda attığı bir adım — durum makinesinin okunur hâli."""

    label: str
    detail: str | None = None


class PriceMatch(BaseModel):
    """Fiyat aralığının arkasındaki tek bir ilan — izleyicide bağlantılı gösterilir.

    "Bu rakam nereden geldi?" sorusunun cevabı. Aralık bir istatistik; bu, o
    istatistiğe en yakın gerçek ürün. Yanlış ürün eşleşmişse (metin sorgusu
    alakasız bir şey bulmuşsa) tek bakışta görülür.
    """

    title: str
    price: float
    link: str | None = None
    source: str | None = None
    """Satıcı adı: Trendyol, FLO, BOA Ayakkabı…"""


class PromptCall(BaseModel):
    """Bir model çağrısı: gönderilen istem ve dönen ham yanıt.

    `sent=False` ise çağrı gerçekleşmedi (sağlayıcı `template`/`mock`): istem
    yine de gösterilir, çünkü gerçek sağlayıcıya geçildiğinde modele TAM olarak
    bu metin gidecek.
    """

    step: str
    """Makine adı: scene_triage | vehicle_analysis | product_analysis |
    restaurant_analysis | compose."""
    label: str
    """İnsan okunur başlık — panelde görünen."""
    provider: str
    """gemini | vllm | mock | template"""
    model: str | None = None
    sent: bool = True
    """False ise istem hazırlandı ama dış çağrı yapılmadı."""
    systemPrompt: str | None = None
    userPrompt: str | None = None
    payload: str | None = None
    """Ağa giden JSON gövdesinin birebir kopyası; görsel base64'ü gizlenmiş."""
    response: str | None = None
    """Modelin ham yanıtı — parse edilmeden önceki hâli."""
    note: str | None = None
    """Çağrı yapılmadıysa nedeni, ya da kalıp metne düşüldüyse gerekçesi."""
    error: str | None = None
    closestMatch: PriceMatch | None = None
    """Gösterilen tutara en yakın ilan. Yalnızca fiyat aramalarında dolu."""
    durationMs: float = 0.0


class TurnTrace(BaseModel):
    """Tek bir sohbet turunun izi."""

    intent: str | None = None
    intentSource: str = "kural"
    """Niyet nereden geldi: kural motoru (anahtar kök eşleşmesi)."""
    scenario: str | None = None
    sessionKind: str | None = None
    """Oturumda hangi uzman akış açık: product | vehicle | restaurant."""
    sessionId: str | None = None
    profileId: str | None = None
    pendingField: str | None = None
    """Turun sonunda kullanıcıdan beklenen alan (clarification)."""
    verdict: str | None = None
    """Karar motoru çalıştıysa sonucu."""
    userMessage: str | None = None
    imageName: str | None = None
    steps: list[TraceStep] = []
    prompts: list[PromptCall] = []
    textProvider: str = "template"
    vlmProvider: str = "mock"
    durationMs: float = 0.0
