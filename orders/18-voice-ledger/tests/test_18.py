"""#18 自测：python -m pytest orders/18-voice-ledger/tests -q"""
import io
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
os.environ["SHOP_DATA"] = tempfile.mkdtemp()
os.environ["SHOP_ONLY"] = "18"
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE))

from fastapi.testclient import TestClient  # noqa: E402

from shop import db  # noqa: E402
from shop.app import create_app  # noqa: E402

db.use(Path(os.environ["SHOP_DATA"]) / "shop.db")
APP = create_app()
import o18_ledger as L  # noqa: E402
import o18_parse as P  # noqa: E402


@pytest.fixture(scope="module")
def c():
    cl = TestClient(APP)
    assert cl.post("/api/auth/login", json={"password": "test1234"}).status_code == 200
    cl.post("/api/admin/ledger/demo")
    return cl


@pytest.mark.parametrize("s,v", [("三十二", 32), ("两百五", 250), ("一千二", 1200), ("一万二", 12000), ("四百六", 460),
                                 ("一百零五", 105), ("十八点五", 18.5), ("两千零五十", 2050), ("十", 10), ("九千", 9000)])
def test_numbers(s, v):
    assert P.cn_to_num(s) == v


def test_all_text_cases_parse():
    """Every test sentence, typed as text, parses exactly (type, item, qty, amount, date)."""
    cases = json.loads((HERE / "samples" / "cases.json").read_text("utf-8"))
    menu = db.menu(include_inactive=True)
    import evaluate  # noqa: PLC0415
    for c in cases:
        r = P.parse(c["text"], menu, date(2026, 12, 18))
        assert len(r["entries"]) == len(c["expect"]), c["text"]
        for x in c["expect"]:
            assert any(evaluate.same(e, x) for e in r["entries"]), (c["text"], r["entries"])


def test_asr_mishearings_are_repaired():
    menu = db.menu()
    r = P.parse("今天卖了四十二万鱼子茶酱面每玩十八块", menu, date(2026, 12, 18))["entries"]
    assert (r[0]["item"], r[0]["qty"], r[0]["amount"]) == ("鱼籽炸酱面", 42, 75600)
    r = P.parse("买了三十碗牛肉炸酱面", menu)["entries"][0]  # 买/卖 only differ by tone
    assert r["kind"] == "收入" and r["amount"] == 66000 and r["flags"]
    r = P.parse("给两个员工发工资九欠", menu)["entries"][0]
    assert r["amount"] == 900000


def test_owner_only(c):
    anon = TestClient(APP)
    assert anon.get("/api/admin/ledger/report").status_code == 401
    assert anon.post("/api/admin/ledger/entries", json={"entries": []}).status_code == 401
    assert anon.get("/admin/ledger", follow_redirects=False).status_code == 303


def test_parse_does_not_save_until_confirmed(c):
    n0 = db.q1("SELECT COUNT(*) n FROM ledger")["n"]
    r = c.post("/api/admin/ledger/parse", json={"text": "进了二十斤猪肉末花了三百二"}).json()
    assert db.q1("SELECT COUNT(*) n FROM ledger")["n"] == n0
    ok = c.post("/api/admin/ledger/entries", json={"date": r["date"], "entries": r["entries"], "source": "文字"})
    assert ok.status_code == 200
    assert db.q1("SELECT COUNT(*) n FROM ledger")["n"] == n0 + 1
    assert c.post("/api/admin/ledger/entries", json={"entries": [{"kind": "支出", "item": "x", "amount": 0}]}).status_code == 400


def test_daily_and_weekly_match_sql(c):
    day = L.latest_day()
    r = c.get(f"/api/admin/ledger/report?kind=day&day={day}").json()
    scan = db.q1("SELECT SUM(pay) s, COUNT(*) n FROM orders WHERE status!='已取消' AND date(created_ts,'unixepoch','localtime')=?", day)
    led = {x["kind"]: x["s"] for x in db.q("SELECT kind, SUM(amount) s FROM ledger WHERE date=? GROUP BY kind", day)}
    assert r["income"] == (scan["s"] or 0) + led.get("收入", 0)
    assert r["expense"] == led.get("支出", 0)
    assert r["profit"] == r["income"] - r["expense"]
    assert r["orders"] == scan["n"]
    w = c.get(f"/api/admin/ledger/report?kind=week&day={day}").json()
    assert sum(d["income"] for d in w["days"]) == w["income"]
    assert sum(d["expense"] for d in w["days"]) == w["expense"]
    assert len(w["days"]) == 7
    cat_sum = sum(x["amount"] for x in w["expense_by_cat"])
    assert cat_sum == w["expense"]


def test_excel_export(c):
    from openpyxl import load_workbook
    day = L.latest_day()
    x = c.get(f"/api/admin/ledger/report.xlsx?kind=week&day={day}")
    assert x.status_code == 200
    wb = load_workbook(io.BytesIO(x.content))
    assert {"汇总", "菜品销量", "按天", "账目明细"} <= set(wb.sheetnames)
    w = c.get(f"/api/admin/ledger/report?kind=week&day={day}").json()
    vals = {row[0]: row[1] for row in wb["汇总"].iter_rows(values_only=True) if row and row[0]}
    assert abs(vals["收入合计"] - w["income"] / 100) < 0.01
    assert abs(vals["支出合计"] - w["expense"] / 100) < 0.01


def test_prep_has_reasons_and_rounding(c):
    r = c.get("/api/admin/ledger/prep?weather=小雨").json()
    assert r["factors"]["小雨"]["factor"] < 1 and r["factors"]["大雨"]["factor"] < r["factors"]["小雨"]["factor"] + 0.2
    assert r["ingredients"]
    steps = {i["name"]: i["step"] for i in db.q("SELECT * FROM ingredients")}
    for l in r["ingredients"]:
        assert "预计用" in l["reason"]
        assert abs(l["buy"] / steps[l["name"]] - round(l["buy"] / steps[l["name"]])) < 1e-6
    sunny = c.get("/api/admin/ledger/prep?weather=晴").json()
    noodles = lambda x: next(i for i in x["items"] if i["name"] == "鱼籽炸酱面")["forecast"]  # noqa: E731
    assert noodles(sunny) > noodles(r)  # rain → fewer bowls
    for it in r["items"]:
        assert "预计" in it["reason"]


def test_stock_count_changes_prep(c):
    before = c.get("/api/admin/ledger/prep?weather=晴").json()
    noodle = next(i for i in before["ingredients"] if i["name"] == "面条")
    c.post("/api/admin/ledger/stock", json={"counts": {"面条": 500}})
    after = c.get("/api/admin/ledger/prep?weather=晴").json()
    assert next(i for i in after["ingredients"] if i["name"] == "面条")["buy"] == 0 < noodle["buy"]


def test_purge_demo(c):
    from shop import demo
    demo.purge()
    assert db.q1("SELECT COUNT(*) n FROM ledger WHERE demo=1")["n"] == 0
