import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
from tuntun.evaluate import eval13, new_hub  # noqa: E402


def test_four_cases_limits_reconcile():
    r = eval13(new_hub())
    assert (r["release"], r["timeout_refund"], r["dispute_split"], r["cancel_refund"]) == ("RELEASED", "REFUNDED", "SPLIT", "REFUNDED")
    assert "单笔上限" in r["per_txn_cap"] and "每日上限" in r["per_day_cap"] and "1–50" in r["cap_config_guard"]
    assert r["reconcile"]["ok"]
