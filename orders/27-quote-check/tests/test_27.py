"""Acceptance self-checks for #27 (run: python -m pytest orders/27-quote-check/tests -q)."""
import sys
from decimal import Decimal
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from fengniao import catalog, quote_check as qc, store, xlsx  # noqa: E402
from fengniao.money import daxie, parse_daxie, to_fen  # noqa: E402

store.ensure_samples()
PIDS = ["demo-saig-hall", "demo-riverside-hall"]


def proj(pid):
    p = store.load(pid)
    return p, qc.points_from_project(p)


# ---------- 合计和税点算对 ----------
@pytest.mark.parametrize("pid", PIDS)
def test_clean_export_has_no_errors(pid):
    p, pts = proj(pid)
    _, res = qc.run(xlsx.quote_xlsx(p), "q.xlsx", pts)
    assert res["counts"]["error"] == 0 and res["counts"]["warn"] == 0
    c = res["corrected"]
    assert c["total_fen"] == p["quote"]["total_fen"]
    assert c["tax_fen"] == p["quote"]["tax_fen"]


def test_footer_chain_is_exact_in_fen():
    lines = [{"amount_fen": 3876_00}, {"amount_fen": 480_00}, {"amount_fen": 1}]
    t = qc.totals_from(lines, Decimal("0.08"), Decimal("0.06"))
    assert t["subtotal_fen"] == 435601
    assert t["mgmt_fen"] == 34848  # 4356.01 * 8% = 348.4808 -> 348.48
    assert t["tax_fen"] == round((435601 + 34848) * 0.06)
    assert t["total_fen"] == t["pretax_fen"] + t["tax_fen"]


@pytest.mark.parametrize("mut,typ", [("subtotal", "SUBTOTAL"), ("mgmt", "MGMT"), ("total", "TOTAL"), ("tax_rate", "TAX_RATE")])
def test_footer_errors_are_reported_once(mut, typ):
    p, pts = proj("demo-saig-hall")
    q, key = qc.inject(p["quote"], kinds=[mut], seed=1)
    _, res = qc.run(qc.quote_bytes(q), "x.xlsx", pts)
    errs = [i for i in res["issues"] if i["severity"] == "error"]
    assert any(i["type"] == typ for i in errs)
    # one wrong footer must not cascade into a wall of errors
    assert len([i for i in errs if i["type"] in ("SUBTOTAL", "MGMT", "PRETAX", "TAX", "TOTAL")]) <= 2


# ---------- 大小写一致 ----------
@pytest.mark.parametrize("y", ["0.05", "1", "10", "100010", "1010000", "10100", "12345.67", "1000.05", "35685.82"])
def test_daxie_roundtrip(y):
    f = to_fen(y)
    assert parse_daxie(daxie(f)) == f


def test_daxie_mismatch_and_style():
    p, pts = proj("demo-riverside-hall")
    q, _ = qc.inject(p["quote"], kinds=["daxie"], seed=3)
    _, res = qc.run(qc.quote_bytes(q), "x.xlsx", pts)
    d = [i for i in res["issues"] if i["type"] == "DAXIE"]
    assert d and d[0]["fix"] == "人民币" + daxie(p["quote"]["total_fen"])
    q2 = dict(p["quote"], total_daxie="二万一千五百九十九元三角四分")
    _, res = qc.run(qc.quote_bytes(q2), "x.xlsx", pts)
    assert any(i["type"] == "DAXIE_STYLE" for i in res["issues"])


# ---------- 导师改 5 处能找出 ≥4 ----------
@pytest.mark.parametrize("pid", PIDS)
def test_mentor_five_errors(pid):
    p, pts = proj(pid)
    ok = 0
    for seed in range(40):
        q, key = qc.inject(p["quote"], 5, seed=seed)
        _, res = qc.run(qc.quote_bytes(q), "x.xlsx", pts)
        ok += sum(qc.found(key, res)) >= 4
    assert ok == 40


@pytest.mark.parametrize("mut", qc.MUTATIONS)
def test_each_mutation_kind_is_caught(mut):
    p, pts = proj("demo-saig-hall")
    q, key = qc.inject(p["quote"], kinds=[mut], seed=11)
    _, res = qc.run(qc.quote_bytes(q), "x.xlsx", pts)
    assert all(qc.found(key, res)), (mut, res["issues"])


def test_issue_points_at_cell_with_fix():
    p, pts = proj("demo-saig-hall")
    q, key = qc.inject(p["quote"], kinds=["amount_typo"], seed=5)
    _, res = qc.run(qc.quote_bytes(q), "x.xlsx", pts)
    it = next(i for i in res["issues"] if i["type"] == "AMOUNT")
    assert it["cell"].startswith("J") and it["fix"]


# ---------- 漏项 / 外部版式 ----------
def test_missing_item_against_points():
    p, pts = proj("demo-saig-hall")
    q, key = qc.inject(p["quote"], kinds=["delete"], seed=2)
    _, res = qc.run(qc.quote_bytes(q), "x.xlsx", pts)
    assert any(i["type"] == "MISSING" and i["code"] == key[0]["target"] for i in res["issues"])


def test_external_layout_and_csv_encoding():
    s = HERE / "samples"
    p, pts = proj("demo-saig-hall")
    sheet, res = qc.run((s / "外部版式报价单.csv").read_bytes(), "a.csv", pts)
    assert sheet.cols["price"] and sheet.cols["amount"] and len(sheet.lines) == 21
    assert res["counts"]["error"] == 0
    sheet, res = qc.run((s / "外部版式报价单_含错.xlsx").read_bytes(), "b.xlsx", pts)
    types = {i["type"] for i in res["issues"] if i["severity"] == "error"}
    assert {"AMOUNT", "PRICE", "MISSING", "TAX_RATE", "DAXIE"} <= types


@pytest.mark.parametrize("s,mm", [("3000×2000mm", (3000, 2000)), ("3m×2m", (3000, 2000)), ("300x200cm", (3000, 2000)),
                                  ("15000*4600", (15000, 4600)), ("12m×3.8m", (12000, 3800)), ("P3.9 4000×2250mm", (4000, 2250))])
def test_spec_parsing(s, mm):
    w, h = qc.parse_spec(s)
    assert (float(w), float(h)) == mm


def test_points_list_upload_per_point():
    p, _ = proj("demo-saig-hall")
    pts = qc.points_from_file((HERE / "samples" / "点位清单_示例.csv").read_bytes(), "p.csv", catalog.load_prices())
    _, res = qc.run(xlsx.quote_xlsx(p), "q.xlsx", pts)
    assert res["counts"]["error"] == 0


# ---------- 修正版复检为 0 ----------
@pytest.mark.parametrize("seed", range(6))
def test_corrected_file_rechecks_clean(seed):
    p, pts = proj("demo-saig-hall")
    q, key = qc.inject(p["quote"], 5, seed=seed)
    data = qc.quote_bytes(q)
    sheet, res = qc.run(data, "x.xlsx", pts)
    fixed = qc.corrected_xlsx(sheet, res)
    _, res2 = qc.run(fixed, "fixed.xlsx", pts)
    assert res2["counts"]["error"] == 0, res2["issues"]
    ann = qc.annotated_xlsx(data, "x.xlsx", res)
    from openpyxl import load_workbook
    import io
    wb = load_workbook(io.BytesIO(ann))
    assert wb.sheetnames[0] == "核对结果"
    ws = wb[wb.sheetnames[1]]
    marked = [c for row in ws.iter_rows() for c in row if c.comment]
    assert marked


def test_api_session_is_memory_only_and_deletable():
    from fastapi.testclient import TestClient

    from fengniao.server import create_app

    c = TestClient(create_app("quote", 8027))
    r = c.post("/api/quote/exam", json={"pid": "demo-saig-hall", "n": 5, "seed": 9}).json()
    assert r["counts"]["error"] >= 4
    a = c.get(f"/api/quote/{r['sid']}/answer").json()
    assert a["found"] >= 4
    assert c.get(f"/api/quote/{r['sid']}/annotated.xlsx").status_code == 200
    assert c.delete(f"/api/quote/{r['sid']}").json()["deleted"]
    assert c.get(f"/api/quote/{r['sid']}/annotated.xlsx").status_code == 404
