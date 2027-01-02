"""接口的输入输出，以及要求大模型输出的结构。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from order00.models import Status, Urgency
from saigkit.llm import Provenance


class TicketDraft(BaseModel):
    """大模型把一句话（或一张照片）整理成的工单草稿。字段说明会随 JSON Schema 一起发给模型。"""

    title: str = Field(min_length=2, max_length=30, description="一句话标题，不超过 30 个字")
    category: str = Field(max_length=10, description="类别，如：报修、咨询、投诉、建议")
    urgency: Urgency = Field(description="紧急程度：low 不急，normal 一般，high 影响安全或正常营业")
    summary: str = Field(max_length=120, description="用第三人称概括发生了什么，不添加原话里没有的事实")
    steps: list[str] = Field(min_length=1, max_length=5, description="建议的处理步骤，每步一句话")


class TicketCreate(BaseModel):
    text: str = Field(min_length=4, max_length=2000)


class TicketUpdate(BaseModel):
    status: Status


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    raw_text: str
    title: str
    category: str
    urgency: Urgency
    summary: str
    steps: list[str]
    status: Status
    provenance: Provenance
    has_photo: bool


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class AnswerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    question: str
    text: str
    provenance: Provenance
