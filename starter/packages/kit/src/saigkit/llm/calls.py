"""大模型调用记录：存库，并提供 /api/ai/status 和 /api/ai/calls 给页面和评委看。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Mapped, Session, mapped_column, sessionmaker

from saigkit.db import Base, SessionDep, utcnow
from saigkit.llm.types import CallRecord, Recorder
from saigkit.settings import Settings


class AiCall(Base):
    __tablename__ = "ai_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    purpose: Mapped[str]
    role: Mapped[str]
    model: Mapped[str]
    ms: Mapped[int]
    ok: Mapped[bool]
    error: Mapped[str] = mapped_column(default="")
    prompt_tokens: Mapped[int | None]
    completion_tokens: Mapped[int | None]


def db_recorder(factory: sessionmaker[Session]) -> Recorder:
    """每条记录单独提交：业务请求失败回滚时，调用记录仍然留下。"""

    def record(call: CallRecord) -> None:
        with factory.begin() as session:
            session.add(
                AiCall(
                    purpose=call.purpose,
                    role=call.role,
                    model=call.model,
                    ms=call.ms,
                    ok=call.ok,
                    error=call.error,
                    prompt_tokens=call.prompt_tokens,
                    completion_tokens=call.completion_tokens,
                )
            )

    return record


class AiCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    purpose: str
    role: str
    model: str
    ms: int
    ok: bool
    error: str
    prompt_tokens: int | None
    completion_tokens: int | None


class AiStatus(BaseModel):
    configured: bool
    models: dict[str, str]
    calls: int
    failures: int


router = APIRouter(prefix="/api/ai", tags=["大模型"])


@router.get("/status", summary="大模型是否配置好、用的哪些模型、调用了多少次")
def ai_status(request: Request, session: SessionDep) -> AiStatus:
    settings: Settings = request.app.state.settings
    total = session.scalar(select(func.count(AiCall.id))) or 0
    failed = session.scalar(select(func.count(AiCall.id)).where(AiCall.ok.is_(False))) or 0
    return AiStatus(
        configured=settings.llm_configured,
        models={
            "fast": settings.model_for("fast"),
            "writer": settings.model_for("writer"),
            "vision": settings.model_for("vision"),
            "fallback": settings.llm_model_fallback,
        },
        calls=total,
        failures=failed,
    )


@router.get("/calls", summary="最近的大模型调用记录（新的在前）")
def ai_calls(session: SessionDep, limit: int = 50) -> list[AiCallOut]:
    rows = session.scalars(select(AiCall).order_by(AiCall.id.desc()).limit(min(max(limit, 1), 500)))
    return [AiCallOut.model_validate(r) for r in rows]
