"""测试替身：按“用途”返回预先写好的回复，不联网。

只用来测我们自己的代码（解析、入库、接口）。它通过不代表真模型答得好——
真模型的效果用 scripts/llm_check.py 和当面演示来验。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from saigkit.llm.types import LLM, LLMResult, Message, Provenance, TextStream
from saigkit.settings import Role


@dataclass
class FakeLLM(LLM):
    replies: dict[str, list[str]] = field(default_factory=dict)
    calls: list[tuple[str, list[Message]]] = field(default_factory=list)

    def script(self, purpose: str, *replies: str) -> None:
        """为某个用途排好接下来的回复，按顺序各用一次。"""
        self.replies.setdefault(purpose, []).extend(replies)

    def _next(self, purpose: str, messages: Sequence[Message]) -> str:
        self.calls.append((purpose, list(messages)))
        queue = self.replies.get(purpose)
        if not queue:
            raise AssertionError(f"FakeLLM：没有为用途“{purpose}”准备回复")
        return queue.pop(0)

    def chat(
        self,
        messages: Sequence[Message],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.3,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> LLMResult:
        return LLMResult(text=self._next(purpose, messages), model="fake", ms=0)

    def stream(
        self,
        messages: Sequence[Message],
        *,
        purpose: str,
        role: Role = "fast",
        temperature: float = 0.3,
        max_tokens: int | None = None,
    ) -> TextStream:
        text = self._next(purpose, messages)
        pieces = (text[i : i + 4] for i in range(0, len(text), 4))
        return TextStream(pieces, lambda: Provenance(source="model", model="fake"))
