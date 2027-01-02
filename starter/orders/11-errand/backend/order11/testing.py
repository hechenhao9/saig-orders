"""测试和仿真用的大模型替身。不联网；真模型的效果另外实测（见 tools/）。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field

from saigkit.llm import LLM, LLMResult, Message, Provenance, TextStream


@dataclass
class ScriptedLLM(LLM):
    """听懂主人的话：返回事先排好的任务卡；替豚豚说话：默认把意思原样说出来，也可以排一句“坏话”测防线。"""

    cards: list[dict[str, object]] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    purposes: list[str] = field(default_factory=list)

    def chat(self, messages: Sequence[Message], *, purpose: str, **_: object) -> LLMResult:
        self.purposes.append(purpose)
        if purpose == "听懂主人的话":
            return LLMResult(text=json.dumps(self.cards.pop(0), ensure_ascii=False), model="fake", ms=1)
        if self.lines:
            return LLMResult(text=self.lines.pop(0), model="fake", ms=1)
        content = messages[-1]["content"]
        assert isinstance(content, str)
        return LLMResult(text=content.split("要表达的意思：", 1)[1], model="fake", ms=1)

    def stream(self, messages: Sequence[Message], *, purpose: str, **_: object) -> TextStream:
        return TextStream(iter(()), lambda: Provenance(source="model", model="fake"))


LUNCH = {
    "is_errand": True,
    "item": "黄焖鸡米饭",
    "pickup": "二食堂",
    "dropoff": "东3舍",
    "deadline": "12:30",
    "fee": 3,
}
