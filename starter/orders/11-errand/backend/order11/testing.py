"""测试和仿真用的大模型替身。不联网；真模型的效果另外实测（见 tools/）。"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from order11 import mandate
from saigkit.llm import LLM, LLMResult, Message, Provenance, TextStream


@dataclass
class ScriptedLLM(LLM):
    """听懂主人的话：返回事先排好的任务卡；替豚豚说话：默认把意思原样说出来，也可以排一句“坏话”测防线。"""

    cards: list[dict[str, object]] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    purposes: list[str] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)  # 交给大模型的每一段话：用来检查什么没被交出去

    def chat(self, messages: Sequence[Message], *, purpose: str, **_: object) -> LLMResult:
        self.purposes.append(purpose)
        self.seen.extend(str(message["content"]) for message in messages)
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


@dataclass
class Phone:
    """一台认领了某位同学的手机：带着凭据，可选带一把本机钥匙。测试和仿真用它代替浏览器。"""

    http: Any  # fastapi.testclient.TestClient 或 httpx.Client
    student: str
    session: str = ""
    key: str = ""  # 本机私钥（PEM）；空表示没登记钥匙，同意由平台见证
    recovery: str = ""  # 恢复码：认领时只给一次

    @classmethod
    def claim(cls, http: Any, student: str, *, with_key: bool = False, recovery: str = "") -> Phone:
        reply = http.post(f"/api/students/{student}/claim", json={"recovery": recovery})
        assert reply.status_code == 200, reply.text
        phone = cls(http, student, reply.json()["session"], recovery=reply.json()["recovery"])
        if with_key:
            phone.key = mandate.new_private_key()
            phone.put("/api/me/key", {"jwk": mandate.public_jwk(phone.key)})
        return phone

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.session}"}

    def get(self, path: str, **params: object) -> Any:
        reply = self.http.get(path, params=params, headers=self.auth)
        assert reply.status_code == 200, reply.text
        return reply.json()

    def post(self, path: str, body: object = None, *, expect: int = 200) -> Any:
        reply = self.http.post(path, json=body, headers=self.auth)
        assert reply.status_code == expect, reply.text
        return reply.json()

    def put(self, path: str, body: object, *, expect: int = 200) -> Any:
        reply = self.http.put(path, json=body, headers=self.auth)
        assert reply.status_code == expect, reply.text
        return reply.json()

    def me(self) -> Any:
        return self.get("/api/me")

    def errand(self, errand_id: str) -> Any:
        return self.get(f"/api/errands/{errand_id}")

    def open_ask(self, kind: str) -> Any:
        asks = [ask for ask in self.get("/api/me/asks") if ask["kind"] == kind]
        assert asks, f"{self.student} 没有 {kind} 待办"
        return asks[0]

    def answer(self, ask: dict[str, Any], body: dict[str, Any], *, expect: int = 200) -> Any:
        """回答一条待办。要同意、又有本机钥匙时：先拿授权原文，签了再交。"""
        if self.key and body["decision"] != "decline" and ask["kind"] != "rate":
            text = self.post(f"/api/asks/{ask['id']}/challenge", body)["signing_input"]
            body = {**body, "signing_input": text, "signature": mandate.sign(self.key, text)}
        return self.post(f"/api/asks/{ask['id']}/answer", body, expect=expect)

    def approve(self, kind: str, **extra: object) -> Any:
        return self.answer(self.open_ask(kind), {"decision": "approve", "spend": True, "meet": True, **extra})

    def decline(self, kind: str, **extra: object) -> Any:
        return self.answer(self.open_ask(kind), {"decision": "decline", **extra})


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
