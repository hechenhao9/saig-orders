"""#23 江岸老街故事讲解智能体 — local web app (http://127.0.0.1:8023/)."""
import csv
import io
import os
import socket
import sqlite3
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402

from common.saig.server import make_app, run  # noqa: E402

import engine  # noqa: E402

STATIC = HERE / "frontend"
DB = HERE / "saves" / "gaps.sqlite"
app = make_app(HERE, "#23 江岸老街故事讲解智能体")
_lock = threading.Lock()


def _db():
    DB.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS gaps(id INTEGER PRIMARY KEY, ts REAL, question TEXT, lang TEXT, "
                "building TEXT, status TEXT, reason TEXT)")
    return con


def log_gap(r: dict, context):
    with _lock, _db() as con:
        con.execute("INSERT INTO gaps(ts, question, lang, building, status, reason) VALUES (?,?,?,?,?,?)",
                    (time.time(), r["question"][:300], r["lang"], ",".join(r.get("buildings") or []) or (context or ""),
                     r["status"], r.get("reason", "")))


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the outgoing interface
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


@app.get("/health")
def health():
    b, s, f = engine.load()
    return {"ok": True, "order": "23", "buildings": len(b), "facts": len(f), "sources": len(s)}


@app.get("/api/kb")
def kb():
    b, s, _ = engine.load()
    return {"buildings": [{k: x[k] for k in ("id", "name", "name_en", "street", "level", "intro")} | {"n_facts": len(x["facts"])} for x in b],
            "sources": list(s.values())}


@app.get("/api/building/{bid}")
def get_building(bid: str):
    b = engine.building(bid)
    if not b:
        raise HTTPException(404, "没有这栋建筑")
    return b


def _ai_narrate(q, ctx, r, history=None):
    """大模型讲解：在规则引擎找到的建筑范围内，由大模型用讲解员口吻组织回答，并标出引用的史实卡片。

    规则引擎的拒答（无记载 / 超出范围）一律保留，那是陷阱题的防线；大模型只在可回答时接手，
    回答必须引用资料卡、出现的年份数字必须在引用的卡片里，否则退回逐句史实。
    """
    from common.saig import llm

    if not llm.enabled() or (r["refusal"] and r["status"] != "need_building"):
        return {**r, "by": "rule"}
    b, _, facts = engine.load()
    en = r["lang"] == "en"
    ids = r["buildings"] or ([ctx] if ctx and engine.building(ctx) else [x["id"] for x in b])
    names = {x["id"]: (x["name_en"] if en else x["name"]) for x in b}
    cards = [{"id": f["id"], "text": f"{names[f['building']]}：{f['en' if en else 'zh']}"}
             for f in facts.values() if f["building"] in ids]
    g = llm.grounded_answer(q, cards, "你是武汉江岸老街的讲解员，面向游客讲建筑故事，亲切有画面感。", "en" if en else "zh",
                            order="23", history=history if isinstance(history, list) else None,
                            extra_rules="不要推测动机、原话或传闻。")
    if not g:
        return {**r, "by": "rule"}
    if g["status"] == "no_record":
        return {**r, "by": "rule"} if not r["refusal"] else {**r, "by": "llm", "model": g["model"]}
    ok = engine._ok([facts[i] for i in g["ids"]], ids, en, q, bool(ctx and not r["buildings"]), r.get("note"))
    return {**ok, "narration": g["text"], "by": "llm", "model": g["model"]}


@app.post("/api/ask")
def ask(body: dict):
    q = str(body.get("q", "")).strip()[:300]
    if not q:
        raise HTTPException(400, "请输入问题")
    ctx = body.get("building") or None
    r = engine.answer(q, ctx, body.get("lang"))
    r = _ai_narrate(q, ctx, r, body.get("history"))
    if r["refusal"] and r["status"] != "need_building":
        log_gap(r, ctx)
    return r


@app.get("/api/intro/{bid}")
def intro(bid: str, lang: str = "zh"):
    if not engine.building(bid):
        raise HTTPException(404, "没有这栋建筑")
    return engine.intro(bid, lang)


@app.get("/b/{bid}")
def building_page(bid: str):
    if not engine.building(bid):
        raise HTTPException(404, "没有这栋建筑")
    return FileResponse(STATIC / "index.html")


@app.get("/sources")
def sources_page():
    return FileResponse(STATIC / "sources.html")


@app.get("/plates")
def plates_page():
    return FileResponse(STATIC / "plates.html")


@app.get("/admin")
def admin_page():
    return FileResponse(STATIC / "admin.html")


def _source_rows():
    b, s, f = engine.load()
    used = {sid: [] for sid in s}
    for fact in f.values():
        for sid in fact["src"]:
            used[sid].append(fact["id"])
    return [dict(src, facts=used[src["id"]], n_facts=len(used[src["id"]])) for src in s.values()]


@app.get("/api/sources")
def api_sources():
    return _source_rows()


@app.get("/api/sources.csv")
def sources_csv():
    b, s, f = engine.load()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["史实编号", "建筑", "主题", "史实（中文）", "Fact (English)", "出处编号", "发布单位", "资料标题", "发布日期", "网址", "访问日期"])
    names = {x["id"]: x["name"] for x in b}
    for fact in f.values():
        for sid in fact["src"]:
            src = s[sid]
            w.writerow([fact["id"], names[fact["building"]], engine.TOPIC_NAME[fact["topic"]], fact["zh"], fact["en"], sid,
                        src["publisher"], src["title"], src["date"], src["url"], src["accessed"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=saig23_sources.csv"})


def sources_markdown() -> str:
    b, s, f = engine.load()
    out = ["# 江岸老街故事讲解 · 出处清单", "", "访问日期均为 2026-12-18。每条史实后的编号对应下表资料。", "", "## 资料", "",
           "| 编号 | 类型 | 发布单位 | 标题 | 日期 | 网址 |", "|---|---|---|---|---|---|"]
    for x in s.values():
        out.append(f"| {x['id']} | {x['type']} | {x['publisher']} | {x['title']} | {x['date']} | {x['url']} |")
    out += ["", "## 史实卡片", ""]
    for x in b:
        out += [f"### {x['name']}（{x['street']}）", ""]
        for fact in x["facts"]:
            out.append(f"- {fact['zh']} [{', '.join(fact['src'])}]")
        out.append("")
    return "\n".join(out)


@app.get("/api/sources.md")
def sources_md():
    return Response(sources_markdown(), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=saig23_sources.md"})


@app.get("/api/plates")
def plates(request: Request, base: str = ""):
    host = os.environ.get("SAIG_HOST", "127.0.0.1")
    if not base:
        base = str(request.base_url).rstrip("/")
        if host == "0.0.0.0" and ("127.0.0.1" in base or "localhost" in base):
            base = f"http://{lan_ip()}:{request.url.port or 8023}"
    b, _, _ = engine.load()
    return {"base": base, "lan_ip": lan_ip(), "host": host, "local_only": host == "127.0.0.1",
            "plates": [{"id": x["id"], "name": x["name"], "name_en": x["name_en"], "street": x["street"], "level": x["level"],
                        "url": f"{base}/b/{x['id']}"} for x in b]}


@app.get("/qr.svg")
def qr_svg(url: str):
    import qrcode
    import qrcode.image.svg

    if len(url) > 300:
        raise HTTPException(400)
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2)
    return Response(img.to_string(), media_type="image/svg+xml")


@app.get("/api/gaps")
def gaps():
    with _db() as con:
        rows = con.execute("SELECT id, ts, question, lang, building, status, reason FROM gaps ORDER BY id DESC LIMIT 500").fetchall()
    return [dict(zip(("id", "ts", "question", "lang", "building", "status", "reason"), r),
                 time=time.strftime("%Y-%m-%d %H:%M", time.localtime(r[1]))) for r in rows]


@app.get("/api/gaps.csv")
def gaps_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["编号", "时间", "问题", "语言", "建筑", "类型", "原因"])
    for g in gaps():
        w.writerow([g["id"], g["time"], g["question"], g["lang"], g["building"], g["status"], g["reason"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=saig23_gaps.csv"})


@app.get("/api/selftest")
def selftest():
    p = HERE / "eval_results.json"
    if not p.exists():
        return JSONResponse({"missing": True})
    return JSONResponse(content=__import__("json").loads(p.read_text("utf-8")))


if __name__ == "__main__":
    run(app, 8023)
