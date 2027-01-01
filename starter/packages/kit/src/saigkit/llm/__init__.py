"""大模型层。各题这样用::

from saigkit.llm import LLMDep, system, user

@router.post("/api/things")
def create(body: ThingIn, llm: LLMDep) -> ThingOut:
    draft = llm.structured([system(PROMPT), user(body.text)], ThingDraft, purpose="整理需求")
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
    LLMResult,
    LLMUnavailable,
    Message,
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
    "LLMResult",
    "LLMUnavailable",
    "Message",
    "OpenAICompatLLM",
    "assistant",
    "extract_json",
    "get_llm",
    "system",
    "user",
]
