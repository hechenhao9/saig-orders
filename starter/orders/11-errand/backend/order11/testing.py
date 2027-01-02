"""测试和仿真用的大模型替身。不联网；真模型的效果另外实测（见 tools/）。"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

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
        stamp = Provenance(source="model", model="fake")  # audit: ok（测试替身，只被测试引用）
        return TextStream(iter(()), lambda: stamp)


LUNCH = {
    "is_errand": True,
    "item": "黄焖鸡米饭",
    "pickup": "二食堂",
    "dropoff": "东3舍",
    "deadline": "12:30",
    "fee": 3,
}


def load_tool(name: str) -> ModuleType:
    """按文件路径加载 tools/ 里的独立脚本（它们故意不是本包的一部分）。"""
    path = Path(__file__).resolve().parents[2] / "tools" / f"{name}.py"
    if name in sys.modules:
        return sys.modules[name]
    if str(path.parent) not in sys.path:
        sys.path.append(str(path.parent))  # 这些脚本之间互相引用时，按“同一个目录”找
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
