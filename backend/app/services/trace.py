"""Tur izleyici — DEMO/GELİŞTİRME ARACI, ürünün parçası değil.

Sunumda ve hata ayıklarken sorulan iki soru var: "ajan şu an hangi durumda?"
ve "modele tam olarak ne gitti?". İkisinin cevabı da log'a düşüyordu; log ise
demo sırasında kimsenin bakmadığı yer. Bu modül aynı bilgiyi yanıtın yanına
iliştirir, arayüz de kenar rayındaki panelde gösterir (`frontend/src/dev/`).

Tasarım kararları:

- **Ürün davranışı değişmez.** İzleyici kapalıyken (TRACE_ENABLED=false) ya da
  bir kayıt hatası olduğunda akış aynen devam eder; `record` hiçbir koşulda
  istisna sızdırmaz.
- **İmzalara "debug" parametresi eklenmez.** Kayıt request-scoped bir
  ContextVar'da durur; composer ve VLM istemcisi oradan bulur. Böylece servis
  arayüzleri izleyiciden habersiz kalır.
- **Görsel baytları taşınmaz.** İstek gövdesi kaydedilirken base64 veri
  boyutuyla değiştirilir (`redact`), yani panelde ağa giden JSON'un birebir
  kopyası ama görselsiz hâli görünür.
"""

from __future__ import annotations

import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from typing import Any, Iterator

from app.models.trace import PromptCall, TraceStep, TurnTrace

logger = logging.getLogger(__name__)

_current: ContextVar[TurnTrace | None] = ContextVar("limitini_trace", default=None)
_started: ContextVar[float] = ContextVar("limitini_trace_start", default=0.0)

#: Görsel verisi UZUNLUĞA göre değil BİÇİME göre ayıklanır: base64 gövdesi
#: yalnızca base64 alfabesinden oluşur, prompt metni ise noktalama ve Türkçe
#: harf içerir. Önce uzunluğa bakılıyordu ve 2 KB'ı geçen sistem prompt'ları
#: "görsel" sanılıp gizleniyordu — izleyicinin tek işi olan şey kayboluyordu.
_B64_RE = re.compile(r"[A-Za-z0-9+/=]+")
_B64_MIN = 512
#: Biçimi tanınmasa da bu boyuttan sonrası panele taşınmaz (güvenlik ağı).
_HARD_LIMIT = 100_000


@contextmanager
def turn(
    *,
    enabled: bool,
    text_provider: str,
    vlm_provider: str,
    user_message: str | None = None,
    image_name: str | None = None,
) -> Iterator[None]:
    """Bir sohbet turu boyunca kaydı açar. Kapalıysa hiçbir şey toplanmaz."""
    if not enabled:
        yield
        return

    jeton = _current.set(
        TurnTrace(
            textProvider=text_provider,
            vlmProvider=vlm_provider,
            userMessage=user_message,
            imageName=image_name,
        )
    )
    jeton_sure = _started.set(perf_counter())
    try:
        yield
    finally:
        _current.reset(jeton)
        _started.reset(jeton_sure)


def current() -> TurnTrace | None:
    return _current.get()


def active() -> bool:
    """Kayıt açık mı? Pahalı gövde kurulumlarını buna bakarak atlayın."""
    return _current.get() is not None


def step(label: str, detail: str | None = None) -> None:
    """Ajanın attığı bir adımı kaydeder ("niyet: vehicle", "sahne ön elemesi")."""
    iz = _current.get()
    if iz is not None:
        iz.steps.append(TraceStep(label=label, detail=detail))


def set_intent(intent: str | None) -> None:
    iz = _current.get()
    if iz is not None:
        iz.intent = intent


def set_profile_id(profile_id: str | None) -> None:
    """Turun etkin personasını iz kaydına yazar.

    Oturum açılmadan da gerekiyor: "limitim ne kadar" sorusunun yanıtı
    kullanıcının gelirine göre kuruluyor ama fotoğrafsız turlarda ortada oturum
    olmadığı için kayıtta persona boş kalıyordu.
    """
    iz = _current.get()
    if iz is not None and profile_id:
        iz.profileId = profile_id


def current_profile_id() -> str | None:
    """`set_profile_id` ile yazılan persona; yazılmadıysa None."""
    iz = _current.get()
    return iz.profileId if iz is not None else None


def record(call: PromptCall) -> None:
    """Bir model çağrısını (ya da yapılmayan çağrıyı) kaydeder."""
    iz = _current.get()
    if iz is not None:
        iz.prompts.append(call)


@contextmanager
def call(
    *,
    step_name: str,
    label: str,
    provider: str,
    model: str | None = None,
    sent: bool = True,
    system_prompt: str | None = None,
    user_prompt: str | None = None,
    payload: dict | None = None,
    note: str | None = None,
) -> Iterator[PromptCall]:
    """Model çağrısını süresiyle birlikte kaydeder.

    Gövde içinde `kayit.response` / `kayit.note` doldurulur. İstisna çıkarsa
    hata kaydedilir ve olduğu gibi yukarı gider — izleyici akışı yutmaz.
    """
    kayit = PromptCall(
        step=step_name,
        label=label,
        provider=provider,
        model=model,
        sent=sent,
        systemPrompt=system_prompt,
        userPrompt=user_prompt,
        payload=_dump(payload) if payload is not None else None,
        note=note,
    )
    basla = perf_counter()
    try:
        yield kayit
    except Exception as exc:
        kayit.error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        kayit.durationMs = round((perf_counter() - basla) * 1000, 1)
        record(kayit)


def redact(value: Any) -> Any:
    """İstek gövdesinden görsel baytlarını çıkarır, gerisine dokunmaz.

    Uzun metinler (base64 görsel, data: URL) boyutlarıyla değiştirilir. Yapı
    aynen korunur ki panelde görünen JSON ağa gidenle birebir olsun.
    """
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str) and _is_binary(value):
        return f"<{len(value) // 1024} KB ikili veri (görsel) — izleyicide gizlendi>"
    return value


def _is_binary(value: str) -> bool:
    """Metin base64 görsel gövdesi mi? Prompt metinleri bu testi geçmez."""
    if len(value) > _HARD_LIMIT:
        return True
    if len(value) <= _B64_MIN:
        return False
    if value.startswith("data:"):
        return True
    return _B64_RE.fullmatch(value) is not None


def _dump(payload: dict) -> str:
    try:
        return json.dumps(redact(payload), ensure_ascii=False, indent=2)
    except (TypeError, ValueError) as exc:  # izleyici akışı düşürmemeli
        logger.debug("İstek gövdesi kaydedilemedi: %s", exc)
        return "<gövde kaydedilemedi>"


def finish(
    *,
    session_id: str | None = None,
    scenario: str | None = None,
    session_kind: str | None = None,
    profile_id: str | None = None,
    pending_field: str | None = None,
    verdict: str | None = None,
) -> TurnTrace | None:
    """Turu kapatır: yanıttan okunan son durumu iz kaydına yazar."""
    iz = _current.get()
    if iz is None:
        return None

    iz.sessionId = session_id
    iz.scenario = scenario
    iz.sessionKind = session_kind
    iz.profileId = profile_id
    iz.pendingField = pending_field
    iz.verdict = verdict
    iz.durationMs = round((perf_counter() - _started.get()) * 1000, 1)
    return iz
