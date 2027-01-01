"""数据表。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from saigkit import Base
from saigkit.db import utcnow


class Urgency(StrEnum):
    low = "low"
    normal = "normal"
    high = "high"


class Status(StrEnum):
    open = "open"
    doing = "doing"
    done = "done"


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    raw_text: Mapped[str]  # 用户的原话，原样保存，随时可以对照
    title: Mapped[str]
    category: Mapped[str]
    urgency: Mapped[Urgency]
    summary: Mapped[str]
    steps: Mapped[list[str]] = mapped_column(JSON)
    status: Mapped[Status] = mapped_column(default=Status.open)
    provenance: Mapped[dict[str, Any]] = mapped_column(
        JSON
    )  # 这张工单是哪个模型整理的，见 saigkit.llm.Provenance
