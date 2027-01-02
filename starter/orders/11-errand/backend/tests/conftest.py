"""测试夹具：内存数据库 + 大模型替身，不联网、不写盘。后台的事（润色、计时、跑腿）改成当场做完。"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from saigkit import Settings

ORDER_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ORDER_ROOT / "backend"))

from order11.testing import ScriptedLLM  # noqa: E402


@pytest.fixture
def llm() -> ScriptedLLM:
    return ScriptedLLM()


@pytest.fixture
def client(llm: ScriptedLLM, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from order11.wiring import build

    monkeypatch.setenv("ERRAND_INLINE", "1")
    app = build(settings=Settings(_env_file=None), llm=llm, database_url="sqlite://")
    with TestClient(app) as http:
        assert http.post("/api/clock", json={"time": "11:40"}).status_code == 200  # 饭点
        app.state.runtime.settle_limit = 0.2  # 测试里没有“过一会儿”：等结果的请求不用久等
        app.state.runtime.attended.add("s05")  # 测试里“我”是沈星河，真人守着；其他同学是模拟主人
        yield http
