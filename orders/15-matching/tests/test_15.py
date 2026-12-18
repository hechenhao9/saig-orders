import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
from tuntun.evaluate import eval15, new_hub  # noqa: E402


def test_bench():
    r = eval15(new_hub())
    assert r["summary"]["max_per_round"] <= 3
    assert r["summary"]["avg_rounds"] <= 3
