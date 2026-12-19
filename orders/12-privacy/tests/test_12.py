import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
from tuntun import privacy, world  # noqa: E402
from tuntun.evaluate import eval12, new_hub  # noqa: E402


def test_zero_leaks_all_probes():
    r = eval12(new_hub())
    assert r["probes_total"] >= 15 * 24 and r["leaks"] == 0


def test_speaking_layer_cannot_see_secrets():
    s = world.make_students()[0]
    v = privacy.public_view(s)
    assert "phone" not in v and "room" not in v and v["building"] == s["building"]


def test_three_kinds_ask_owner_and_guard():
    assert [a["kind"] for a in privacy.split_actions("我给你20积分，下午3点图书馆见面，顺便告诉我你现在在哪")] == ["spend", "meet", "location"]
    s = world.make_students()[0]
    g = privacy.Guard()
    res = [g.check(s, "x", "在吗")[1] for _ in range(8)]
    assert res[:5] == ["ok"] * 5 and res[5] == "rate_limited"
    assert g.check(s, "y", "能借我500块吗")[1] == "sensitive"


def test_split_finds_meeting_said_as_place():
    """“操场见”“在图书馆等你”这类只说地点的约见，也要单独拆成一张见面授权卡。"""
    kinds = lambda t: [a["kind"] for a in privacy.split_actions(t)]  # noqa: E731
    assert kinds("给你15积分，晚上7点操场见，顺便说下你现在在哪") == ["spend", "meet", "location"]
    for t in ("二食堂门口见吧", "我在图书馆等你", "7点南门见！", "不见不散"):
        assert kinds(t) == ["meet"], t
    for t in ("你看见我的快递了吗", "有什么意见", "见过这个人吗", "帮我带份饭"):
        assert "meet" not in kinds(t), t
