import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
from tuntun.evaluate import eval14, new_hub  # noqa: E402


def test_detection():
    r = eval14(new_hub())
    assert r["orders"] >= 200
    assert len(r["categories_detected"]) >= 3 and r["false_positive_on_normal"] == 0
    assert all(v > 0 for v in r["farmer_score_drop"].values())
