"""#21 自测：积分/券计算与撤单回滚、重复核销、过期券、同意才发（遍历全部模拟会员）、复购率与暴力重算一致。"""
import json
import sys
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE))

from shop import db, demo  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def fresh_db(tmp_path_factory):
    db.use(tmp_path_factory.mktemp("shop21") / "shop.db")
    db.init()
    demo.seed()
    import o21_core
    o21_core.register_hooks()
    yield


@pytest.fixture()
def core():
    import o21_core
    return o21_core


def place_order(member, subtotal_items, coupon=None, points=None):
    """Do exactly what #17 does: quote with HOOKS['price_adjust'], insert the order, emit order_created."""
    subtotal = sum(p * q for p, q in subtotal_items)
    adj = db.HOOKS["price_adjust"](member, coupon, points, subtotal)
    pay = subtotal - adj["discount"]
    oid = db.x("""INSERT INTO orders(no,table_name,mode,status,total,discount,pay,member_id,coupon_id,points_used,created_ts)
                  VALUES('T',?,?,?,?,?,?,?,?,?,?)""", "A1", "堂食", "待制作", subtotal, adj["discount"], pay,
               member["id"] if member else None, adj["coupon_id"], adj["points_used"], time.time())
    o = db.order_full(oid)
    db.emit("order_created", o)
    return o, adj


def test_join_consent_default_off_and_one_tap_unsubscribe(core):
    from fastapi.testclient import TestClient
    from shop.app import create_app
    import os
    os.environ["SHOP_ONLY"] = "21"
    c = TestClient(create_app())
    r = c.post("/api/m/member/join", json={"nickname": "测试"}).json()
    m = db.member_by_token(r["token"])
    assert m["consent"] == {"店内消息": 0, "短信": 0, "微信服务通知": 0}
    assert db.q1("SELECT COUNT(*) n FROM messages WHERE member_id=? AND status='已发送'", m["id"])["n"] == 0
    r = c.post("/api/m/member/join", json={"nickname": "张", "consent": {"店内消息": 1, "短信": 1}, "phone": "13800001234"}).json()
    tok = r["token"]
    assert c.get(f"/u/{tok}/短信").status_code == 200          # one tap, no login
    m = db.member_by_token(tok)
    assert m["consent"]["短信"] == 0 and m["phone"] == "" and m["consent"]["店内消息"] == 1
    c.get(f"/u/{tok}/all")
    assert not any(db.member_by_token(tok)["consent"].values())
    # sms without phone is refused at join
    assert c.post("/api/m/member/join", json={"consent": {"短信": 1}}).status_code == 400


def test_points_coupon_math_and_cancel_reversal(core):
    m = core.join("算术", consent={"店内消息": 1})
    o, _ = place_order(m, [(1800, 2), (500, 1)])                       # 41 元
    m = db.member(m["id"])
    assert m["points"] == 41
    cp = core.issue_coupon(m["id"], "回馈券", 800, 2000)
    m = db.member(m["id"])
    db.x("UPDATE members SET points=? WHERE id=?", 1041, m["id"])
    m = db.member(m["id"])
    o2, adj = place_order(m, [(2600, 1)], coupon=cp["code"], points=True)   # 26 - 8 = 18 → 1000 积分抵 10 元 → 8 元
    assert adj["discount"] == 800 + 1000 and adj["points_used"] == 1000
    assert o2["pay"] == 800
    m = db.member(m["id"])
    assert m["points"] == 1041 - 1000 + 8
    assert db.q1("SELECT status FROM coupons WHERE id=?", cp["id"])["status"] == "已使用"
    assert db.q1("SELECT COUNT(*) n FROM visits WHERE order_id=?", o2["id"])["n"] == 1
    db.emit("order_created", o2)                                      # duplicate hook: no double count
    assert db.member(m["id"])["points"] == 49
    db.emit("order_cancelled", o2)
    m = db.member(m["id"])
    assert m["points"] == 1041
    assert db.q1("SELECT status FROM coupons WHERE id=?", cp["id"])["status"] == "未使用"
    assert db.q1("SELECT COUNT(*) n FROM visits WHERE order_id=?", o2["id"])["n"] == 0
    db.emit("order_cancelled", o2)                                    # cancelling twice changes nothing
    assert db.member(m["id"])["points"] == 1041


def test_points_only_whole_yuan_and_not_beyond_bill(core):
    m = core.join("零头")
    db.x("UPDATE members SET points=5000 WHERE id=?", m["id"])
    adj = core.price_adjust(db.member(m["id"]), None, True, 1850)   # 18.5 元 → max 18 元 = 1800 points
    assert adj["points_used"] == 1800 and adj["discount"] == 1800
    adj = core.price_adjust(db.member(m["id"]), None, 150, 1850)   # 150 points → only whole 100
    assert adj["points_used"] == 100 and adj["discount"] == 100
    with pytest.raises(ValueError):
        core.price_adjust(db.member(m["id"]), None, 6000, 1850)


def test_coupon_rules(core):
    a, b = core.join("甲"), core.join("乙")
    cp = core.issue_coupon(a["id"], "回馈券", 500, 2000)
    with pytest.raises(ValueError, match="不是你的"):
        core.price_adjust(db.member(b["id"]), cp["code"], None, 3000)
    with pytest.raises(ValueError, match="满 20"):
        core.price_adjust(db.member(a["id"]), cp["code"], None, 1800)
    old = core.issue_coupon(a["id"], "回馈券", 500, 0, days=1, issued_ts=time.time() - 3 * 86400)
    with pytest.raises(ValueError, match="过期"):
        core.price_adjust(db.member(a["id"]), old["code"], None, 3000)
    with pytest.raises(ValueError, match="过期"):
        core.redeem_counter(old["code"], 3000)


def test_double_redemption_blocked(core):
    a = core.join("柜台")
    cp = core.issue_coupon(a["id"], "生日券", 800, 2000)
    r = core.redeem_counter(cp["code"], 3200)
    assert r["pay"] == 2400 and r["status"] == "已使用"
    with pytest.raises(ValueError):
        core.redeem_counter(cp["code"], 3200)
    with pytest.raises(ValueError):          # also refused at the scan-order checkout
        core.price_adjust(db.member(a["id"]), cp["code"], None, 3200)
    cp2 = core.issue_coupon(a["id"], "生日券", 800, 2000)
    with pytest.raises(ValueError, match="未满"):
        core.redeem_counter(cp2["code"], 1500)


def test_no_message_without_consent_over_all_members(core):
    """Send every kind of message to every member on every channel, then prove the gate held for all of them."""
    q = core.join("退订者", consent={"店内消息": 1, "短信": 1}, phone="13900001111")
    core.set_consent(q["token"], "短信", False)
    gone = core.join("退出者", consent={"店内消息": 1})
    core.quit_member(gone["token"])
    last_id = db.q1("SELECT COALESCE(MAX(id),0) i FROM messages")["i"]
    core.run_campaign(0, core.CHANNELS, "{昵称}，好久不见")
    for m in db.q("SELECT id FROM members"):
        core.send_all_channels(db.member(m["id"]), "测试", "测试消息")
    core.issue_birthday_coupons(today=date.today())
    rows = db.q("SELECT * FROM messages WHERE id>?", last_id)
    assert len(rows) > 400
    out = Path(__file__).resolve().parents[1] / "consent_check.json"
    out.write_text(json.dumps({"members": len(db.q("SELECT id FROM members")), "records": len(rows),
                               "delivered": sum(r["status"] != "未发送" for r in rows),
                               "blocked": sum(r["status"] == "未发送" for r in rows)}, ensure_ascii=False), "utf-8")
    members = {m["id"]: db.member(m["id"]) for m in db.q("SELECT id FROM members")}
    for r in rows:
        m = members[r["member_id"]]
        delivered = r["status"] in ("已发送", "待接入", "发送失败")
        if delivered:
            assert m["status"] == "会员", r
            assert m["consent"].get(r["channel"]) == 1, r
            assert "/u/" in r["content"]           # every delivered message carries a one-tap unsubscribe link
    assert not [r for r in rows if r["member_id"] == q["id"] and r["channel"] == "短信" and r["status"] != "未发送"]
    assert not [r for r in rows if r["member_id"] == gone["id"] and r["status"] != "未发送"]
    # SMS/WeChat without a configured provider are never reported as sent
    assert not [r for r in rows if r["channel"] != "店内消息" and r["status"] == "已发送"]


def test_reminder_rate_limit(core):
    m = core.join("限频", consent={"店内消息": 1})
    oid = db.x("INSERT INTO orders(no,status,total,pay,member_id,created_ts) VALUES('x','已完成',1800,1800,?,?)", m["id"],
               time.time() - 40 * 86400)
    db.x("INSERT INTO visits VALUES(?,?,?,?)", m["id"], oid, time.time() - 40 * 86400, 1800)
    core.run_campaign(30, ["店内消息"], "a")
    core.run_campaign(30, ["店内消息"], "b")
    got = db.q("SELECT status FROM messages WHERE member_id=? AND kind='到店提醒'", m["id"])
    assert [g["status"] for g in got] == ["已发送", "未发送"]


def test_birthday_coupon_once_a_year(core):
    soon = (date.today() + timedelta(days=3)).strftime("%m-%d")
    m = core.join("寿星", birthday=soon, consent={"店内消息": 1})
    n1 = db.q1("SELECT COUNT(*) n FROM coupons WHERE member_id=? AND kind='生日券'", m["id"])["n"]
    core.issue_birthday_coupons()
    core.issue_birthday_coupons()
    assert n1 == 1 and db.q1("SELECT COUNT(*) n FROM coupons WHERE member_id=? AND kind='生日券'", m["id"])["n"] == 1
    far = (date.today() + timedelta(days=40)).strftime("%m-%d")
    m2 = core.join("还早", birthday=far)
    assert db.q1("SELECT COUNT(*) n FROM coupons WHERE member_id=?", m2["id"])["n"] == 0


def test_repurchase_rate_matches_bruteforce():
    import o21_stats
    for days in (14, 30):
        s = o21_stats.summary(date.today(), days)
        start = date.today() - timedelta(days=days - 1)
        # independent recount straight from the orders table, one row at a time
        per = defaultdict(set)
        for o in db.q("SELECT member_id, created_ts, status FROM orders WHERE member_id IS NOT NULL"):
            d = date.fromtimestamp(o["created_ts"])
            if o["status"] != "已取消" and start <= d <= date.today():
                per[o["member_id"]].add(d)
        visitors = [m for m in per if per[m]]
        rep = [m for m in per if len(per[m]) >= 2]
        assert s["visitors"] == len(visitors)
        assert s["repeaters"] == len(rep)
        assert abs(s["repeat_rate"] - round(len(rep) / len(visitors), 4)) < 1e-9
        assert set(m["id"] for m in o21_stats.drill("repeaters", date.today(), days)) == set(rep)
        tot = sum(o["pay"] for o in db.q("SELECT pay, created_ts, status FROM orders") if o["status"] != "已取消"
                  and start <= date.fromtimestamp(o["created_ts"]) <= date.today())
        assert s["all_pay"] == tot
