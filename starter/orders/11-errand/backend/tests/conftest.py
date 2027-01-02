"""测试夹具：内存数据库 + 大模型替身，不联网、不写盘。

后台循环不开，排好的事由测试自己推进（``settle``）：走的是和线上同一张任务表、同一套处理函数，
只是把“等几秒”换成“把时间拨到那一刻”。另有 test_recovery.py 里的几条开着后台循环、按真实节奏跑。
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from saigkit import Settings

ORDER_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ORDER_ROOT / "backend"))

from order11.runtime import Runtime  # noqa: E402
from order11.testing import Phone, ScriptedLLM  # noqa: E402

ME = "s05"  # 沈星河，东3舍：测试里的“我”


@pytest.fixture
def llm() -> ScriptedLLM:
    return ScriptedLLM()


@pytest.fixture
def client(llm: ScriptedLLM, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from order11.wiring import build

    monkeypatch.setenv("ERRAND_MANUAL_JOBS", "1")
    monkeypatch.setenv("ERRAND_PACE", "1")
    app = build(settings=Settings(_env_file=None), llm=llm, database_url="sqlite://")
    with TestClient(app) as http:
        rt: Runtime = app.state.runtime
        rt.set_clock("11:40")  # 饭点
        rt.settle_limit = 0.2  # 等结果的请求不用久等
        rt.claims_held = rt.claim_per_minute = 1000  # 测试都从同一个来源认领；限速另有专门的测试
        yield http


@pytest.fixture
def rt(client: TestClient) -> Runtime:
    runtime: Runtime = client.app.state.runtime  # type: ignore[attr-defined]
    return runtime


@pytest.fixture
def settle(rt: Runtime) -> Callable[..., None]:
    """把接下来 ``within`` 秒里排好的事都做完（模拟主人回答、跑腿、润色）。默认不包括“主人超时”。"""

    def run(within: float = 30.0) -> None:
        rt.run_until_idle(within)

    return run


@pytest.fixture
def me(client: TestClient) -> Phone:
    """沈星河的手机：认领了，并登记了本机钥匙。其他同学没人认领，由模拟主人回答。"""
    return Phone.claim(client, ME, with_key=True)


@pytest.fixture
def points(rt: Runtime) -> Callable[[str], int]:
    """直接从库里看一位同学的积分（页面接口只给本人看自己的）。"""
    return lambda student_id: rt.read(lambda e: e.student(student_id).points)


@pytest.fixture
def rules(rt: Runtime) -> Callable[..., None]:
    """直接改一位没人认领的同学给豚豚定的规矩。"""

    def change(student_id: str, **values: object) -> None:
        def write(engine: object) -> None:
            student = engine.student(student_id)  # type: ignore[attr-defined]
            for name, value in values.items():
                setattr(student, name, value)

        rt.run(write)

    return change
