"""大模型调用记录：存库，并提供 /api/ai/status 和 /api/ai/calls 给页面和评委看。

调用记录存在单独的数据库文件里（data/<题目>.calls.db），不和业务数据放一起：
SQLite 同一时间只允许一个写入者，业务请求“先存一行、再调模型”时手里正拿着写锁，
记录要是写同一个文件就会卡住直到超时。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from saigkit.db import UTCDateTime, make_engine, make_session_factory, utcnow
from saigkit.llm.types import CallRecord, LLMRateLimited
from saigkit.settings import Settings


class _CallsBase(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime}  # noqa: RUF012


class AiCall(_CallsBase):
    __tablename__ = "ai_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    purpose: Mapped[str]
    role: Mapped[str]
    model: Mapped[str]
    ms: Mapped[int]
    ok: Mapped[bool]
    error: Mapped[str] = mapped_column(default="")  # 归类后的原因（超时、被限流……），不含上游原文
    prompt_tokens: Mapped[int | None]
    completion_tokens: Mapped[int | None]


class CallLog:
    """调用记录的读写，以及按小时限流。"""

    def __init__(self, url: str, *, max_per_hour: int = 0) -> None:
        self._engine: Engine = make_engine(url)
        self._sessions = make_session_factory(self._engine)
        self._max_per_hour = max_per_hour
        _CallsBase.metadata.create_all(self._engine)

    def close(self) -> None:
        self._engine.dispose()

    def record(self, call: CallRecord) -> None:
        with self._sessions.begin() as session:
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

    def guard(self) -> None:
        """每次调用前执行：最近一小时的调用数到上限就拒绝。"""
        if not self._max_per_hour:
            return
        since = utcnow() - timedelta(hours=1)
        with self._sessions() as session:
            recent = session.scalar(select(func.count(AiCall.id)).where(AiCall.at >= since)) or 0
        if recent >= self._max_per_hour:
            raise LLMRateLimited(f"最近一小时大模型调用已达上限（{self._max_per_hour} 次），请稍后再试")

    def counts(self) -> tuple[int, int]:
        with self._sessions() as session:
            total = session.scalar(select(func.count(AiCall.id))) or 0
            failed = session.scalar(select(func.count(AiCall.id)).where(AiCall.ok.is_(False))) or 0
        return total, failed

    def recent(self, limit: int) -> list[AiCall]:
        with self._sessions() as session:
            return list(session.scalars(select(AiCall).order_by(AiCall.id.desc()).limit(limit)))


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
def ai_status(request: Request) -> AiStatus:
    settings: Settings = request.app.state.settings
    calls: CallLog = request.app.state.call_log
    total, failed = calls.counts()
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
def ai_calls(request: Request, limit: int = 50) -> list[AiCallOut]:
    calls: CallLog = request.app.state.call_log
    return [AiCallOut.model_validate(row) for row in calls.recent(min(max(limit, 1), 500))]
