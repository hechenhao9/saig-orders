"""大模型层。各题这样用::

from saigkit.llm import LLMDep, system, user

@router.post("/api/things")
def create(body: ThingIn, llm: LLMDep) -> ThingOut:
    parsed = llm.structured([system(PROMPT), user(body.text)], ThingDraft, purpose="整理需求")
        # parsed.value 是校验过的数据；parsed.provenance 是来源（模型、耗时、有没有降级），一起存、一起返回
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from saigkit.llm.client import OpenAICompatLLM
from saigkit.llm.fake import FakeLLM
from saigkit.llm.types import (
    LLM,
    CallRecord,
    LLMBadOutput,
    LLMError,
    LLMNotConfigured,
    LLMRateLimited,
    LLMResult,
    LLMUnavailable,
    Message,
    Parsed,
    Provenance,
    TextStream,
    assistant,
    extract_json,
    system,
    user,
)


def get_llm(request: Request) -> LLM:
    llm: LLM = request.app.state.llm
    return llm


LLMDep = Annotated[LLM, Depends(get_llm)]

__all__ = [
    "LLM",
    "CallRecord",
    "FakeLLM",
    "LLMBadOutput",
    "LLMDep",
    "LLMError",
    "LLMNotConfigured",
    "LLMRateLimited",
    "LLMResult",
    "LLMUnavailable",
    "Message",
    "OpenAICompatLLM",
    "Parsed",
    "Provenance",
    "TextStream",
    "assistant",
    "extract_json",
    "get_llm",
    "system",
    "user",
]
