import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
import os  # noqa: E402

os.environ["TUNTUN_SIM_SPEED"] = "20"
from tuntun import protocol  # noqa: E402
from tuntun.evaluate import new_hub, run_flow  # noqa: E402
from tuntun.parse import parse  # noqa: E402
from datetime import datetime  # noqa: E402


def test_parse_card():
    c = parse("中午12点半前帮我从二食堂带一份热干面到3栋楼下，跑腿费8元", "1栋", datetime(2026, 12, 18, 11, 0))
    assert (c["type"], c["item"], c["pickup"], c["dropoff"], c["deadline"][11:], c["fee"]) == ("带饭", "热干面", "二食堂", "3栋", "12:30", 8)


def test_schema_rejects_bad_message():
    m = protocol.envelope("task.accept", "lin", "qiao", "T1234", {"version": 1})
    assert protocol.check(m)  # 缺 consent
    m["body"]["consent"] = {"owner_confirmed": True}
    assert not protocol.check(m)


def test_full_flow_and_consent():
    h = new_hub()
    r = run_flow(h, "lin", "中午12点半前帮我从二食堂带一份热干面到楼下，跑腿费8元")
    assert r["state"] in ("completed", "expired")
    assert max(r["asked_per_round"]) <= 3
    assert h.ledger.reconcile()["ok"]
    for m in h.messages(limit=1000):
        assert not protocol.check({k: v for k, v in m.items() if not k.startswith("_")})
        if m["type"] in protocol.NEEDS_CONSENT:
            a = h.asks[m["body"]["consent"]["ask_id"]]
            assert a["owner"] == m["from"] and a["state"] == "done"
