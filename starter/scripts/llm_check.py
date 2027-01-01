"""用真实的大模型接口跑三种调用（一问一答、结构化、流式），并给各候选模型测速。

    uv run python scripts/llm_check.py                      # 测 .env 里配置的模型
    uv run python scripts/llm_check.py model-a model-b      # 另外给这些模型测速，用来选型

开赛拿到比赛方接口后第一时间跑一遍，在选手自己的电脑上跑（云端可能连不上比赛方接口）。
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable

import _common  # noqa: F401  统一输出编码
from pydantic import BaseModel

from saigkit.llm import LLM, LLMError, OpenAICompatLLM, user
from saigkit.settings import get_settings


class Sum(BaseModel):
    a: int
    b: int
    total: int


def timed(label: str, fn: Callable[[], str]) -> bool:
    started = time.perf_counter()
    try:
        detail = fn()
    except LLMError as exc:
        print(f"  ✗ {label}: {exc}")
        return False
    print(f"  ✓ {label}: {time.perf_counter() - started:.1f} 秒  {detail}")
    return True


def check(llm: LLM) -> bool:
    def structured() -> str:
        total = llm.structured([user("17 加 25 等于多少？")], Sum, purpose="自检-结构化").value.total
        return f"total={total}" + ("" if total == 42 else "（算错了）")

    def stream() -> str:
        started = time.perf_counter()
        first = 0.0
        pieces = 0
        for _ in llm.stream([user("用一句话介绍西湖。")], purpose="自检-流式"):
            first = first or time.perf_counter() - started
            pieces += 1
        return f"首字 {first:.1f} 秒，共 {pieces} 段"

    results = [
        timed(
            "一问一答", lambda: llm.chat([user("只回答两个字：你好")], purpose="自检-问答").text.strip()[:20]
        ),
        timed("结构化输出", structured),
        timed("流式输出", stream),
    ]
    return all(results)


def main() -> None:
    settings = get_settings()
    if not settings.llm_configured:
        sys.exit("还没有配置：把 .env.example 复制成 .env 并填写")
    candidates = sys.argv[1:] or [settings.llm_model_fast]
    ok = True
    for model in candidates:
        print(f"\n{model}  @ {settings.llm_base_url}")
        one = settings.model_copy(update={"llm_model_fast": model, "llm_model_fallback": ""})
        llm = OpenAICompatLLM(one)
        ok &= check(llm)
        llm.close()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
