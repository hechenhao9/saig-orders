import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
from tuntun.diary import consistency_test  # noqa: E402


def test_persona_consistency():
    r = consistency_test(20)
    assert r["accuracy"] >= 0.95
