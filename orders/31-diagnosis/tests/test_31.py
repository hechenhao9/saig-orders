"""Acceptance self-checks for #31 (run: python -m pytest orders/31-diagnosis/tests -q)."""
import io
import itertools
import json
import os
import random
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
os.environ["SAIG31_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as A  # noqa: E402
import engine  # noqa: E402
import guard  # noqa: E402
import render  # noqa: E402
from catalog import DEFAULT_SETTINGS, INDUSTRIES, ROLES, TEMPLATES  # noqa: E402

C = TestClient(A.app)


def random_answers(rng, ind=None):
    ind = ind or rng.choice(list(INDUSTRIES))
    a = {"industry": ind}
    a["size"] = rng.choice([v for v, _ in engine._opts("size", ind)])
    for k in ("flows", "pains", "data", "compliance"):
        opts = [v for v, _ in engine._opts(k, ind)]
        a[k] = rng.sample(opts, rng.randint(1, min(3, len(opts))))
    for k in ("it", "owner", "budget", "timeline"):
        a[k] = rng.choice([v for v, _ in engine._opts(k, ind)])
    if a["size"] == "xs":
        a.pop("it")
    return a


# ---------------- 红线：不承诺收益数字
@pytest.mark.parametrize("bad", ["上线后提升30%效率", "预计每年节省50万", "ROI 达到 200%", "保证三个月回本", "人工成本降低 40%",
                                 "效率提高两倍", "客服人力减少 3 人", "处理时间缩短一半天", "确保效率提升", "行业最好的方案", "第一品牌", "100%准确"])
def test_guard_catches_roi_promises_and_superlatives(bad):
    assert guard.check(bad), bad
    assert not guard.check(guard.clean(bad))


@pytest.mark.parametrize("ok", ["本报告不承诺任何收益、效率提升或成本节省数字", "第 2 周末组织 MVP 演示", "¥34,400–¥106,000",
                                "价格由销售经理最终确定", "降低数据泄露风险", "试点验证指标由企业自行测量：每周人工改写的条数"])
def test_guard_allows_neutral_text(ok):
    assert not guard.check(ok), guard.check(ok)


def test_generated_reports_never_contain_promises():
    rng = random.Random(7)
    for _ in range(300):
        r = engine.build_report(random_answers(rng))
        assert r["red_line"]["hits"] == 0
        assert guard.NEUTRAL not in json.dumps(r, ensure_ascii=False), "engine text itself must be clean, not only sanitized"
        visible = re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", render.report_html(r), flags=re.S))
        assert not guard.check(visible), guard.check(visible)
        assert not guard.check(render.report_md(r))


def test_catalog_text_is_clean():
    for t in TEMPLATES:
        for p, s in guard.walk(t):
            assert not guard.check(s), (t["id"], p, s)


def test_llm_polish_with_promise_falls_back(monkeypatch):
    from saig import llm
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "status", lambda: {"enabled": True, "model": "x"})
    monkeypatch.setattr(llm, "chat", lambda *a, **k: "上线后效率提升30%，三个月回本。")
    r = engine.build_report(random_answers(random.Random(1)))
    before = r["summary"]
    assert engine.polish(r)["summary"] == before and r["engine"] == "离线引擎"


# ---------------- 建议具体可落地：每个建议字段齐全
def test_every_recommendation_has_all_fields():
    rng = random.Random(3)
    for _ in range(300):
        a = random_answers(rng)
        r = engine.build_report(a)
        assert len(r["recs"]) == 3 and len({x["id"] for x in r["recs"]}) == 3
        for x in r["recs"]:
            for k in ("name", "tools", "solves", "mvp"):
                assert x[k].strip()
            assert x["connects"] and x["risks"] and x["prereq"] and x["checks"] and x["why"]
            assert all(x["review"][k].strip() for k in ("who", "when", "how"))
            assert len(x["phases"]) == 4 and x["phases"][1]["name"].startswith("MVP")
            assert x["mvp_week"] - x["phases"][0]["start"] == 2, "MVP at end of week 2"
            assert {rw["role"] for rw in x["price"]["rows"]} == set(ROLES)
        for x in r["recs"]:
            if engine.INDUSTRIES[a["industry"]]:
                assert a["industry"] in engine.TEMPLATE_BY_ID[x["id"]]["inds"] or "*" in engine.TEMPLATE_BY_ID[x["id"]]["inds"]


def test_top_pick_addresses_user_pain():
    rng = random.Random(11)
    hit = 0
    for _ in range(300):
        a = random_answers(rng)
        r = engine.build_report(a)
        hit += any(p in a["pains"] for p in engine.TEMPLATE_BY_ID[r["recs"][0]["id"]]["pains"])
    assert hit / 300 >= 0.9


def test_health_never_diagnostic():
    rng = random.Random(5)
    for _ in range(50):
        r = engine.build_report(random_answers(rng, "health"))
        assert any("非诊疗" in x for x in r["risks"])
        for x in r["recs"]:
            assert "诊断建议" not in x["solves"]


# ---------------- 价格区间有依据：公式可复算
def test_price_math():
    rng = random.Random(9)
    st = DEFAULT_SETTINGS
    for _ in range(200):
        r = engine.build_report(random_answers(rng))
        for x in r["recs"]:
            p = x["price"]
            lo = sum(rw["lo"] * st["rates"][rw["role"]][0] for rw in p["rows"])
            hi = sum(rw["hi"] * st["rates"][rw["role"]][1] for rw in p["rows"])
            assert (lo, hi) == (p["sub_lo"], p["sub_hi"])
            assert p["total_lo"] == round(lo * 1.1 / 100) * 100 and p["total_hi"] == round(hi * 1.1 / 100) * 100
            assert p["total_lo"] <= p["mid"] <= p["total_hi"]
            t = engine.TEMPLATE_BY_ID[x["id"]]
            for rw in p["rows"]:  # base effort + listed adjustments only
                extra = [a for a in p["adjust"] if a["role"] == rw["role"]]
                assert rw["lo"] == t["effort"][rw["role"]][0] + sum(a["lo"] for a in extra)
            assert all(f"{rw['lo']}–{rw['hi']} 人日" in rw["formula"] for rw in p["rows"])
        assert r["pricing"]["all_lo"] == sum(x["price"]["total_lo"] for x in r["recs"])


def test_rate_table_edit_changes_price_and_validates():
    a = random_answers(random.Random(2))
    base = engine.build_report(a)
    st = json.loads(json.dumps(DEFAULT_SETTINGS))
    st["rates"] = {k: [v[0] * 2, v[1] * 2] for k, v in st["rates"].items()}
    dbl = engine.build_report(a, st)
    assert abs(dbl["recs"][0]["price"]["sub_lo"] - 2 * base["recs"][0]["price"]["sub_lo"]) < 1
    assert C.post("/api/settings", json={"rates": {"dev": [3000, 1000]}}).status_code == 400
    assert C.post("/api/settings", json={"rates": {"dev": [1000, 3000]}}).status_code == 200
    assert C.get("/api/settings").json()["rates"]["dev"] == [1000, 3000]
    C.post("/api/settings/reset")
    assert C.get("/api/settings").json()["rates"]["dev"] == DEFAULT_SETTINGS["rates"]["dev"]


# ---------------- ≤10 问，按行业自适应
def test_question_count_every_path():
    for ind in INDUSTRIES:
        for size, _ in engine._opts("size", ind):
            ans, n, seen_flows = {"industry": ind, "size": size}, 2, None
            while (q := engine.next_question(ans)):
                n += 1
                assert q["total"] <= 10
                if q["key"] == "flows":
                    seen_flows = [o["value"] for o in q["options"]]
                ans[q["key"]] = [q["options"][0]["value"]] if q["multi"] > 1 else q["options"][0]["value"]
            assert n == len(engine.asked_keys(ans)) <= 10
            assert seen_flows == [v for v, _ in engine.FLOWS[ind]]
    assert len(engine.asked_keys({"size": "xs"})) == 9


@pytest.mark.parametrize("key,text,want", [
    ("industry", "我们是做五金配件的工厂", ["mfg"]), ("industry", "开了几家奶茶店", ["retail"]), ("industry", "口腔诊所", ["health"]),
    ("industry", "货运车队", ["logi"]), ("industry", "少儿编程培训", ["edu"]), ("industry", "律所", ["prof"]),
    ("size", "60 人左右", ["m"]), ("size", "就8个人", ["xs"]), ("budget", "15到20万", ["b3"]), ("budget", "3万", ["b1"]),
    ("budget", "还没想好", ["unknown"]), ("it", "有一个兼职网管", ["part"]), ("it", "有两个程序员在开发", ["dev"]),
    ("timeline", "越快越好", ["m1"]), ("owner", "运营经理负责", ["biz"]),
])
def test_free_text_parsing(key, text, want):
    assert engine.parse_answer(key, text, {"industry": "mfg"}) == want


def test_data_parsing_distinguishes_work_wechat_and_drawings():
    got = engine.parse_answer("data", "用企业微信，资料是 PDF 和图纸", {"industry": "prof"})
    assert "im_work" in got and "wechat" not in got and "paper" not in got and "docs" in got
    assert engine.parse_answer("size", "12家店，100来号人", {"industry": "retail"}) == ["m"]


# ---------------- 端到端：对话 → 报告 → 下载，并计时
def test_end_to_end_conversation_and_downloads():
    t0 = time.perf_counter()
    s = C.post("/api/session", json={"company": "测试物流（虚构）"}).json()
    sid, q = s["id"], s["question"]
    says = iter(["做货运物流的", "80人", "调度派车和回单", "司机回单要手工录入，调度靠经验", "TMS 系统和 Excel，回单是纸质的",
                 "1个IT", "业务经理", "客户地址电话", "10万", "3个月"])
    r = C.post(f"/api/session/{sid}/answer", json={"key": q["key"], "text": "随便聊聊"}).json()
    assert "clarify" in r  # unrecognised text does not consume a question
    n = 0
    while q:
        r = C.post(f"/api/session/{sid}/answer", json={"key": q["key"], "text": next(says)}).json()
        assert "clarify" not in r, q["key"]
        n += 1
        q = r["question"]
    assert n == 10
    f = C.post(f"/api/session/{sid}/finish").json()
    elapsed = time.perf_counter() - t0
    assert elapsed < 5 and f["duration_sec"] < 20 * 60
    rep = C.get(f"/api/reports/{f['report_id']}").json()
    assert rep["question_count"] == 10 and rep["recs"][0]["id"] in ("pod_receipt", "dispatch", "order_entry")
    h = C.get(f"/api/reports/{f['report_id']}/download.html")
    assert h.status_code == 200 and "<svg" in h.text and "价格区间与计算依据" in h.text and "/api/" not in h.text  # self-contained
    assert "## 四、价格区间与计算依据" in C.get(f"/api/reports/{f['report_id']}/download.md").text
    z = zipfile.ZipFile(io.BytesIO(C.get(f"/api/reports/{f['report_id']}/download.docx").content))
    assert "word/document.xml" in z.namelist()
    assert C.get(f"/report/{f['report_id']}").status_code == 200
    assert any(x["id"] == f["report_id"] for x in C.get("/api/reports").json())


def test_finish_early_uses_conservative_defaults():
    s = C.post("/api/session", json={}).json()
    sid = s["id"]
    assert C.post(f"/api/session/{sid}/finish").status_code == 400
    for v in (["edu"], ["s"], ["enroll"], ["qa"], ["wechat"]):
        C.post(f"/api/session/{sid}/answer", json={"values": v})
    f = C.post(f"/api/session/{sid}/finish").json()
    rep = C.get(f"/api/reports/{f['report_id']}").json()
    assert set(rep["assumed"]) == {"it", "owner", "compliance", "budget", "timeline"}
    assert rep["question_count"] == 5


def test_pdf_download_when_browser_available():
    r = C.get("/api/reports/1/download.pdf")
    if r.status_code == 503:
        pytest.skip("no Chromium/Chrome/Edge on this machine")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"


# ---------------- 3 份样例报告
def test_three_sample_reports_committed():
    meta = json.loads((HERE / "samples" / "companies.json").read_text("utf-8"))
    assert len(meta) == 3
    for co in meta:
        assert "虚构" in co["company"]
        assert (HERE / "samples" / f"{co['slug']}.html").exists() and (HERE / "samples" / f"{co['slug']}.pdf").exists()
        assert len(co["transcript"]) <= 10
    samples = [x for x in C.get("/api/reports").json() if x["sample"]]
    assert len(samples) == 3
