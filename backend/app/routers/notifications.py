"""Yarım kalan sohbet bildirimi (mock push).

Brief'in bildirim etiği kuralı: bildirim **tek seferlik** ve **kapatılabilir**
olmalıdır. Bu yüzden:

- Bir oturum bildirimi bir kez alır (`notified` bayrağı).
- Kullanıcı teklifi yanıtladığı anda oturum bekleyenler listesinden düşer.
- Kapatma isteği oturumu kalıcı olarak sessize alır.

Gerçek push altyapısı yok; arayüz bu ucu yoklayıp kendi banner'ını gösteriyor.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from pydantic import BaseModel

from app.services import session_store
from app.services.conversation import format_try

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


class PendingNotification(BaseModel):
    sessionId: str
    title: str
    body: str


class NotificationResponse(BaseModel):
    notification: PendingNotification | None = None


class DismissRequest(BaseModel):
    sessionId: str


def _build(session) -> PendingNotification:
    tutar = session.decision.metrics.requested_amount
    # Kredi oturumunda ortada bir alışveriş yok, kullanıcının kendi verdiği bir
    # tutar var; aynı cümleyi kurmak yanlış olurdu.
    konu = "kredi" if isinstance(session, session_store.LoanSession) else "alışveriş"
    return PendingNotification(
        sessionId=session.session_id,
        title="Yarım kalan bir konuşman var",
        body=(
            f"{format_try(tutar)} tutarındaki {konu} için hazırladığım teklif hâlâ "
            "duruyor. Bakmak ister misin?"
        ),
    )


@router.get("", response_model=NotificationResponse)
def pending(sessionId: str | None = None) -> NotificationResponse:
    """Yanıtsız kalmış bir teklif varsa bir kez bildirir.

    Bildirim **yalnızca** istekte belirtilen oturuma göre verilir. sessionId yoksa
    hiçbir şey dönmez: aksi hâlde uç, çağıranın kendi oturumu olmayan bir sohbetin
    tutarını sızdırıyordu (tek kullanıcılı demoda zararsız, paylaşılan kurulumda değil).
    """
    if not sessionId:
        return NotificationResponse()

    bekleyenler = [
        s for s in session_store.pending_offers() if not s.notified and s.session_id == sessionId
    ]
    if not bekleyenler:
        return NotificationResponse()

    session = bekleyenler[0]
    session.notified = True
    session_store.save(session)

    logger.info("Bildirim gönderildi: session=%s", session.session_id)
    return NotificationResponse(notification=_build(session))


@router.post("/dismiss", response_model=NotificationResponse)
def dismiss(payload: DismissRequest) -> NotificationResponse:
    """Kullanıcı bildirimi kapattı — bir daha gösterilmez."""
    session = session_store.get(payload.sessionId)
    if session is not None and hasattr(session, "notified"):
        session.notified = True
        session_store.save(session)
    return NotificationResponse()
