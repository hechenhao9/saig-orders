"""大模型等待策略（common/saig/llm.py）：住客提问不能干等。

用假的传输层模拟「主模型卡住 / 很慢 / 全部失败」，不联网：
- 主模型正常：直接用主模型的回答；
- 主模型迟迟不回：到 HEDGE_AFTER 并行问备用模型，谁先到用谁；
- 两边都没回：到 QA_DEADLINE 返回 None，调用方立即用本地引擎回答；
- 写作类调用走同样的策略，只是时间参数更宽。
"""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
from saig import llm  # noqa: E402

MSG = [{"role": "user", "content": "早餐几点开始？"}]


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "config", lambda: {"provider": "saig", "model": "main", "write": "writer",
                                                "fallback": "backup", "base": "", "key": "k"})
    monkeypatch.setattr(llm, "_log", lambda *a, **k: None)
    monkeypatch.setattr(llm, "_resolved_model", {})
    monkeypatch.setattr(llm, "HEDGE_AFTER", 0.3)
    monkeypatch.setattr(llm, "QA_DEADLINE", 1.5)
    monkeypatch.setattr(llm, "WRITE_HEDGE_AFTER", 0.3)
    monkeypatch.setattr(llm, "WRITE_DEADLINE", 1.5)
    delays = {}

    def one(body, timeout):
        d = delays.get(body["model"], 0.05)
        if d is None:
            raise RuntimeError("HTTP 502")
        time.sleep(d)
        return f"{body['model']} 的回答", "stop"

    monkeypatch.setattr(llm, "_one", one)
    return delays


def timed(**kw):
    t = time.time()
    out = llm.chat(MSG, **kw)
    return out, time.time() - t


def test_fast_primary_answers_directly(fake):
    out, took = timed(purpose="资料问答")
    assert out == "main 的回答" and took < 0.3


def test_slow_primary_is_hedged_by_backup(fake):
    fake["main"] = 5                      # 主模型卡住 5 秒
    out, took = timed(purpose="资料问答")
    assert out == "backup 的回答" and took < 1.0      # 0.3 秒后并行问备用，不用等满 5 秒


def test_failed_primary_switches_at_once(fake):
    fake["main"] = None                   # 主模型直接报错：不等 HEDGE_AFTER，立刻换备用
    out, took = timed(purpose="资料问答")
    assert out == "backup 的回答" and took < 0.3


def test_gives_up_at_deadline_so_caller_uses_local_engine(fake):
    fake["main"] = fake["backup"] = 5
    out, took = timed(purpose="资料问答")
    assert out is None and 1.4 < took < 2.2


def test_everything_down_returns_none_immediately(fake):
    fake["main"] = fake["backup"] = None
    out, took = timed(purpose="资料问答")
    assert out is None and took < 0.3


def test_writing_uses_writer_model_and_is_hedged_too(fake):
    out, _ = timed(purpose="活动宣传文案")
    assert out == "writer 的回答"
    fake["writer"] = 5
    out, took = timed(purpose="活动宣传文案")
    assert out == "backup 的回答" and took < 1.0
