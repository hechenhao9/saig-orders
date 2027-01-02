"""数据表。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from saigkit.db import TYPE_ANNOTATIONS, utcnow


class Base(DeclarativeBase):
    """这道题自己的表都继承它。每题一个独立的基类，和别的题互不影响。"""

    type_annotation_map = TYPE_ANNOTATIONS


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
    # 这张工单是哪个模型整理的，见 saigkit.llm.Provenance
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)

    photo: Mapped[Photo | None] = relationship(cascade="all, delete-orphan", lazy="joined", uselist=False)
    answers: Mapped[list[Answer]] = relationship(cascade="all, delete-orphan", order_by="Answer.id")

    @property
    def has_photo(self) -> bool:
        return self.photo is not None


class Photo(Base):
    """随工单上传的现场照片。已缩小成几百 KB 的 JPEG，直接存库：备份和迁移只有一个文件。"""

    __tablename__ = "photos"

    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), primary_key=True)
    mime: Mapped[str]
    data: Mapped[bytes] = mapped_column(deferred=True)  # 列工单时不读图片内容


class Answer(Base):
    """就某张工单问过的问题和回答。存下来：刷新不丢，评委能回看，也是“AI 真的答过”的记录。"""

    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    question: Mapped[str]
    text: Mapped[str]
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)
