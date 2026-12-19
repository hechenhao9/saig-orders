import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
from tuntun.diary import consistency_test  # noqa: E402


def test_persona_consistency():
    r = consistency_test(20)
    assert r["accuracy"] >= 0.95


def test_polish_never_blocks_the_order(monkeypatch):
    """大模型慢的时候，豚豚先用模板把话说出去（放款等动作不被拖住），后台生成好再进缓存。"""
    import time

    from tuntun import persona

    class SlowLLM:
        @staticmethod
        def enabled():
            return True

        @staticmethod
        def chat(*_a, **_k):
            time.sleep(1.0)
            return "搞定啦！5 积分已经放款啦！"

    monkeypatch.setattr(persona, "_llm", lambda: SlowLLM)
    monkeypatch.setattr(persona, "POLISH_WAIT", 0.2)
    monkeypatch.delenv("TUNTUN_LLM_TALK", raising=False)
    persona._cache.clear()
    text = "已放款 5 积分。"
    t0 = time.perf_counter()
    out, src = persona.polish(text, "yuanqi")
    assert (out, src) == (text, "template") and time.perf_counter() - t0 < 0.6
    time.sleep(1.2)  # 后台生成完成后写入缓存
    assert persona.polish(text, "yuanqi") == ("搞定啦！5 积分已经放款啦！", "llm")
