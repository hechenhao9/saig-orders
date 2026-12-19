"""#31 企业 AI 转型快速诊断 — local web app (http://127.0.0.1:8031/)."""
import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException  # noqa: E402
from fastapi.responses import HTMLResponse, Response  # noqa: E402
from saig import llm  # noqa: E402
from saig.server import make_app, run  # noqa: E402

import engine  # noqa: E402
import render  # noqa: E402
from catalog import DEFAULT_SETTINGS, ROLES, TEMPLATES  # noqa: E402

DATA = Path(os.environ.get("SAIG31_DATA") or HERE.parents[1] / "data" / "31")  # tests point this at a temp dir
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / "diagnosis.db"
LOCK = threading.Lock()
SAMPLES = HERE / "samples"

app = make_app(HERE, "#31 企业 AI 转型快速诊断")


def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, company TEXT, started REAL, answers TEXT, transcript TEXT, report_id INTEGER);
    CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT, company TEXT, industry TEXT, created REAL,
        duration REAL, total_lo INTEGER, total_hi INTEGER, first_lo INTEGER, first_hi INTEGER, sample INTEGER DEFAULT 0, body TEXT);
    CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
    """)


# ------------------------------------------------------------------ settings
def get_settings() -> dict:
    st = json.loads(json.dumps(DEFAULT_SETTINGS))
    with db() as c:
        row = c.execute("SELECT v FROM settings WHERE k='main'").fetchone()
    if row:
        st.update(json.loads(row["v"]))
    return st


def _validate(st: dict) -> dict:
    out = get_settings()
    rates = st.get("rates", out["rates"])
    clean = {}
    for r in ROLES:
        lo, hi = (float(x) for x in rates.get(r, out["rates"][r]))
        if not (0 < lo <= hi <= 100000):
            raise HTTPException(400, f"{ROLES[r]} 的单价需满足 0 < 下限 ≤ 上限")
        clean[r] = [round(lo), round(hi)]
    out["rates"] = clean
    for k in ("token_price", "ocr_price", "hosting"):
        if k in st:
            lo, hi = (float(x) for x in st[k])
            if not (0 <= lo <= hi):
                raise HTTPException(400, f"{k} 需满足 0 ≤ 下限 ≤ 上限")
            out[k] = [lo, hi]
    if "reserve_pct" in st:
        p = float(st["reserve_pct"])
        if not 0 <= p <= 50:
            raise HTTPException(400, "预留比例需在 0–50% 之间")
        out["reserve_pct"] = p
    if "workdays" in st:
        out["workdays"] = max(1, min(31, int(st["workdays"])))
    return out


@app.get("/api/settings")
def settings_get():
    return {**get_settings(), "role_labels": ROLES, "defaults": DEFAULT_SETTINGS}


@app.post("/api/settings")
def settings_put(body: dict):
    st = _validate(body)
    with db() as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES('main', ?)", (json.dumps(st, ensure_ascii=False),))
    return {"ok": True, "settings": st}


@app.post("/api/settings/reset")
def settings_reset():
    with db() as c:
        c.execute("DELETE FROM settings")
    return {"ok": True, "settings": get_settings()}


@app.get("/api/status")
def status():
    s = llm.status()
    return {"engine": f"大模型：{s['model']}（仅润色）" if s["enabled"] else "离线引擎", "templates": len(TEMPLATES),
            "max_questions": len(engine.QUESTION_ORDER)}


# ------------------------------------------------------------------ conversation
def _session(sid):
    with db() as c:
        row = c.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "会话不存在")
    return dict(row) | {"answers": json.loads(row["answers"]), "transcript": json.loads(row["transcript"])}


def _save(s):
    with db() as c:
        c.execute("UPDATE sessions SET answers=?, transcript=?, report_id=? WHERE id=?",
                  (json.dumps(s["answers"], ensure_ascii=False), json.dumps(s["transcript"], ensure_ascii=False), s.get("report_id"), s["id"]))


@app.post("/api/session")
def session_start(body: dict | None = None):
    body = body or {}
    company = (body.get("company") or "").strip()[:40]
    sid = uuid.uuid4().hex[:12]
    ans = {"_company": company} if company else {}
    with db() as c:
        c.execute("INSERT INTO sessions VALUES(?,?,?,?,?,NULL)", (sid, company, time.time(), json.dumps(ans, ensure_ascii=False), "[]"))
    return {"id": sid, "question": engine.next_question(ans), "started": time.time()}


@app.post("/api/session/{sid}/answer")
def session_answer(sid: str, body: dict):
    s = _session(sid)
    ans = s["answers"]
    q = engine.next_question(ans)
    if not q:
        return {"done": True, "question": None}
    key = body.get("key") or q["key"]
    if key != q["key"]:
        raise HTTPException(409, "问题顺序不一致，请刷新")
    valid = {o["value"] for o in q["options"]}
    values = [v for v in (body.get("values") or []) if v in valid]
    text = (body.get("text") or "").strip()[:300]
    if text:
        for v in engine.parse_answer(key, text, ans):
            if v not in values:
                values.append(v)
        if not values:  # 规则对不上，交给大模型理解原话
            values = engine.ai_parse_answer(key, text, ans)
    if not values:
        return {"clarify": "这个回答我没能对上选项。请点选最接近的一项，或换个说法（例如：" +
                           "、".join(o["label"] for o in q["options"][:3]) + "）。", "question": q, "elapsed": time.time() - s["started"]}
    values = values[:q["multi"]]
    ans[key] = values if q["multi"] > 1 else values[0]
    shown = "；".join(engine.label(key, v, ans.get("industry")) for v in values)
    s["transcript"].append({"key": key, "q": q["text"], "a": (text + " → " if text else "") + shown})
    _save(s)
    nq = engine.next_question(ans)
    return {"ack": engine.ACK[key].format(v=shown), "understood": shown, "question": nq, "done": nq is None,
            "elapsed": time.time() - s["started"]}


@app.post("/api/session/{sid}/back")
def session_back(sid: str):
    s = _session(sid)
    if s["transcript"]:
        last = s["transcript"].pop()
        s["answers"].pop(last["key"], None)
        if last["key"] == "size":
            s["answers"].pop("it", None)
        _save(s)
    return {"question": engine.next_question(s["answers"]), "answers": s["answers"]}


def _store_report(r: dict, sample: bool = False) -> int:
    with db() as c:
        cur = c.execute("INSERT INTO reports(company,industry,created,duration,total_lo,total_hi,first_lo,first_hi,sample,body) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (r["company"], r["industry_label"], time.time(), r.get("duration_sec"), r["pricing"]["all_lo"], r["pricing"]["all_hi"],
                         r["pricing"]["first_lo"], r["pricing"]["first_hi"], int(sample), json.dumps(r, ensure_ascii=False)))
        return cur.lastrowid


@app.post("/api/session/{sid}/finish")
def session_finish(sid: str):
    s = _session(sid)
    ans = s["answers"]
    if not engine.CORE <= set(ans):
        raise HTTPException(400, "至少需要回答前 5 个问题（行业、规模、环节、耗时事项、数据）")
    with LOCK:
        meta = {"company": s["company"] or "未命名企业", "duration_sec": round(time.time() - s["started"], 1),
                "transcript": s["transcript"], "question_count": len(s["transcript"])}
        r = engine.polish(engine.build_report(ans, get_settings(), meta))
        rid = _store_report(r)
    s["report_id"] = rid
    _save(s)
    return {"report_id": rid, "duration_sec": r["duration_sec"], "engine_ms": r["engine_ms"]}


# ------------------------------------------------------------------ reports
def _report(rid: int) -> dict:
    with db() as c:
        row = c.execute("SELECT body FROM reports WHERE id=?", (rid,)).fetchone()
    if not row:
        raise HTTPException(404, "报告不存在")
    r = json.loads(row["body"])
    r["id"] = rid
    return r


@app.get("/api/reports")
def reports_list():
    with db() as c:
        rows = c.execute("SELECT id,company,industry,created,duration,total_lo,total_hi,first_lo,first_hi,sample FROM reports ORDER BY sample DESC, CASE WHEN sample=1 THEN id ELSE -id END").fetchall()
    return [dict(r) for r in rows]


@app.get("/api/reports/{rid}")
def report_json(rid: int):
    return _report(rid)


@app.delete("/api/reports/{rid}")
def report_delete(rid: int):
    with db() as c:
        c.execute("DELETE FROM reports WHERE id=? AND sample=0", (rid,))
    return {"ok": True}


@app.post("/api/reports/{rid}/regenerate")
def report_regen(rid: int):
    """Re-run the engine on the stored answers with the current rate table (after editing settings)."""
    old = _report(rid)
    meta = {k: old.get(k) for k in ("company", "duration_sec", "transcript", "question_count", "fictional", "replay")}
    r = engine.build_report(old["answers"], get_settings(), meta)
    r["engine"] = old.get("engine", "离线引擎")
    r["replay"] = old.get("replay")
    with db() as c:
        c.execute("UPDATE reports SET body=?, total_lo=?, total_hi=?, first_lo=?, first_hi=? WHERE id=?",
                  (json.dumps(r, ensure_ascii=False), r["pricing"]["all_lo"], r["pricing"]["all_hi"], r["pricing"]["first_lo"], r["pricing"]["first_hi"], rid))
    return {"ok": True, "report_id": rid}


def _fname(r, ext):
    import urllib.parse
    return urllib.parse.quote(f"AI诊断报告_{r['company']}.{ext}")


def _toolbar(rid):
    return (f'<nav class="toolbar" aria-label="报告操作"><b>诊断报告 #{rid}</b>'
            f'<a href="/api/reports/{rid}/download.html">下载 HTML</a><a href="/api/reports/{rid}/download.pdf">下载 PDF</a>'
            f'<a href="/api/reports/{rid}/download.docx">下载 Word</a><a href="/api/reports/{rid}/download.md">下载 Markdown</a>'
            f'<button type="button" id="printbtn">打印 / 另存为 PDF</button><a href="/">返回工作台</a>'
            f'<span class="sp">PDF 若无法生成，可用「打印 / 另存为 PDF」</span></nav>'
            '<script>document.getElementById("printbtn").addEventListener("click",()=>window.print())</script>')


@app.get("/report/{rid}", response_class=HTMLResponse)
def report_view(rid: int):
    return render.report_html(_report(rid), _toolbar(rid))


@app.get("/api/reports/{rid}/download.{ext}")
def report_download(rid: int, ext: str):
    r = _report(rid)
    cd = {"Content-Disposition": f"attachment; filename*=UTF-8''{_fname(r, ext)}"}
    if ext == "html":
        return Response(render.report_html(r), media_type="text/html; charset=utf-8", headers=cd)
    if ext == "md":
        return Response(render.report_md(r), media_type="text/markdown; charset=utf-8", headers=cd)
    if ext == "docx":
        return Response(render.report_docx(r), headers=cd,
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    if ext == "pdf":
        cache = DATA / f"report_{rid}_{hash(json.dumps(r, sort_keys=True, ensure_ascii=False)) & 0xffffffff:x}.pdf"
        if not cache.exists():
            pdf = render.html_to_pdf(render.report_html(r))
            if not pdf:
                raise HTTPException(503, "本机没有可用的 Chromium/Chrome/Edge 生成 PDF，请打开报告后点「打印 / 另存为 PDF」。")
            cache.write_bytes(pdf)
        return Response(cache.read_bytes(), media_type="application/pdf", headers=cd)
    raise HTTPException(404)


# ------------------------------------------------------------------ samples (3 fictional companies)
def seed_samples():
    f = SAMPLES / "companies.json"
    if not f.exists():
        return
    with db() as c:
        if c.execute("SELECT COUNT(*) FROM reports WHERE sample=1").fetchone()[0]:
            return
    for co in json.loads(f.read_text("utf-8")):
        r = engine.build_report(co["answers"], get_settings(), {
            "company": co["company"], "fictional": True, "transcript": co["transcript"],
            "question_count": len(co["transcript"]), "duration_sec": co.get("duration_sec")})
        r["engine"] = "离线引擎"
        r["replay"] = True
        _store_report(r, sample=True)


@app.get("/api/samples")
def samples_meta():
    f = SAMPLES / "companies.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else []


seed_samples()

if __name__ == "__main__":
    run(app, 8031)
