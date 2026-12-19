"""#19 外卖评价回复助手：读入评价 → 分好 / 中 / 差 → 写回复草稿 → 店主确认后才发出；差评即时提醒。

All routes are owner-only. Reviews live in the shared data/shop.db (table reviews19), next to #17's menu and orders.
Nothing is ever sent without the owner pressing 确认发出 on that one review.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import queue
import statistics
import sys
import threading
import time
import urllib.request
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response, StreamingResponse

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

from shop import db  # noqa: E402
from shop.app import owner, owner_page  # noqa: E402

import o19_judge as J  # noqa: E402
import o19_model as M  # noqa: E402
import o19_reply as R  # noqa: E402

router = APIRouter()
OWN = [Depends(owner)]

SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews19(
  id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT UNIQUE, platform TEXT, nickname TEXT DEFAULT '', stars INTEGER,
  text TEXT, order_ref TEXT DEFAULT '', created_ts REAL, imported_ts REAL,
  label_auto TEXT, label TEXT, conf REAL, needs_check INTEGER DEFAULT 0, aspects TEXT, urgent INTEGER DEFAULT 0,
  why TEXT, p_pos REAL, engine TEXT, owner_fixed INTEGER DEFAULT 0,
  status TEXT DEFAULT '待回复', draft TEXT DEFAULT '', tone TEXT DEFAULT '亲切', reply TEXT DEFAULT '', replied_ts REAL,
  demo INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS reply_log19(id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER, ts REAL, action TEXT,
  detail TEXT DEFAULT '');
"""


def _init():
    db.conn().executescript(SCHEMA)


_init()


def _purge_demo(_payload=None):
    ids = [r["id"] for r in db.q("SELECT id FROM reviews19 WHERE demo=1")]
    for i in ids:
        db.x("DELETE FROM reply_log19 WHERE review_id=?", i)
    db.x("DELETE FROM reviews19 WHERE demo=1")


db.on("demo_purged", _purge_demo)

# 第一次启动时在后台下载 / 加载点评模型；加载完成前用规则引擎
if os.environ.get("SHOP_REVIEW_MODEL") != "0":
    threading.Thread(target=lambda: M.get(download=True), daemon=True).start()


def _log(rid: int, action: str, detail: str = ""):
    db.x("INSERT INTO reply_log19(review_id,ts,action,detail) VALUES(?,?,?,?)", rid, time.time(), action, detail)


def _row(r: dict) -> dict:
    r = dict(r)
    r["aspects"] = json.loads(r.get("aspects") or "[]")
    r["why"] = json.loads(r.get("why") or "[]")
    nick = r.get("nickname") or ""
    r["nickname_masked"] = nick if ("*" in nick or nick in ("", "匿名用户")) else (nick[:1] + "**")
    return r


# ---------- import ----------

TEXT_COLS = ["评价内容", "评论内容", "用户评价", "顾客评价", "评价", "评论", "内容", "review", "content", "comment"]
STAR_COLS = ["总体评分", "商品评分", "口味评分", "评分", "星级", "打分", "star", "stars", "rating", "score"]
TIME_COLS = ["评价时间", "创建时间", "时间", "日期", "time", "date"]
NICK_COLS = ["用户昵称", "昵称", "用户名", "顾客", "用户", "nickname", "user", "name"]
ORDER_COLS = ["订单号", "订单编号", "订单id", "order", "order_id"]
PLAT_COLS = ["平台", "来源", "platform", "source"]


def _parse_stars(v) -> int | None:
    if v is None or v == "":
        return None
    s = str(v).strip()
    if "★" in s:
        return min(5, s.count("★"))
    import re
    m = re.search(r"(\d+(\.\d+)?)", s)
    if not m:
        return None
    x = float(m.group(1))
    if x > 5:  # 百分制或十分制
        x = x / 20 if x > 10 else x / 2
    return max(1, min(5, round(x)))


def _parse_time(v) -> float | None:
    if v is None or v == "":
        return None
    if hasattr(v, "timestamp"):
        return v.timestamp()
    s = str(v).strip().replace("/", "-").replace("年", "-").replace("月", "-").replace("日", "")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%m-%d %H:%M"):
        try:
            t = time.strptime(s, fmt)
            if fmt.startswith("%m"):
                t = time.strptime(f"{time.localtime().tm_year}-{s}", "%Y-" + fmt)
            return time.mktime(t)
        except ValueError:
            continue
    return None


def _pick(header: list[str], names: list[str]) -> int | None:
    low = [str(h or "").strip().lower() for h in header]
    for n in names:
        for i, h in enumerate(low):
            if h == n.lower():
                return i
    for n in names:
        for i, h in enumerate(low):
            if n.lower() in h:
                return i
    return None


def rows_from_table(rows: list[list], platform: str) -> tuple[list[dict], dict]:
    """Map a 美团 / 饿了么 / 大众点评 export (any column order) to review dicts."""
    if not rows:
        return [], {}
    header = [str(c or "") for c in rows[0]]
    cols = {"text": _pick(header, TEXT_COLS), "stars": _pick(header, STAR_COLS), "time": _pick(header, TIME_COLS),
            "nickname": _pick(header, NICK_COLS), "order_ref": _pick(header, ORDER_COLS),
            "platform": _pick(header, PLAT_COLS)}
    if cols["text"] is None:
        raise HTTPException(400, "表格里没找到评价内容列（列名如「评价内容」「评论」）")
    out = []
    for r in rows[1:]:
        get = lambda k: (r[cols[k]] if cols[k] is not None and cols[k] < len(r) else None)  # noqa: E731
        text = str(get("text") or "").strip()
        if not text:
            continue
        out.append({"text": text, "stars": _parse_stars(get("stars")), "created_ts": _parse_time(get("time")),
                    "nickname": str(get("nickname") or "").strip(), "order_ref": str(get("order_ref") or "").strip(),
                    "platform": str(get("platform") or platform or "其他").strip()})
    return out, {k: (header[v] if v is not None else None) for k, v in cols.items()}


def rows_from_paste(text: str, platform: str) -> list[dict]:
    """One review per line. Optional star prefix: "1星 …", "[3] …", "★★ …", "5分 …". Tab-separated lines with a
    header row are treated as a table."""
    import re
    lines = [x for x in text.splitlines() if x.strip()]
    if lines and "\t" in lines[0] and _pick(lines[0].split("\t"), TEXT_COLS) is not None:
        return rows_from_table([x.split("\t") for x in lines], platform)[0]
    out = []
    pat = re.compile(r"^\s*(?:\[(\d)\]|(\d)\s*星|(★{1,5})|(\d)\s*分)\s*[:：,，\s]?\s*(.*)$")
    for line in lines:
        m = pat.match(line)
        stars, body = None, line.strip()
        if m and m.group(5):
            g = m.group(1) or m.group(2) or m.group(4)
            stars = int(g) if g else len(m.group(3))
            stars = max(1, min(5, stars))
            body = m.group(5).strip()
        out.append({"text": body, "stars": stars, "platform": platform or "其他", "nickname": "", "order_ref": "",
                    "created_ts": None})
    return out


def ingest(items: list[dict], demo: bool = False) -> dict:
    """Dedupe, classify in one batch, store, and alert on 差评 / 紧急."""
    now = time.time()
    fresh, seen = [], set()
    for it in items:
        it["text"] = it["text"].strip()[:1000]
        h = hashlib.sha1("|".join([it.get("platform", ""), it.get("nickname", ""), it["text"],
                                   str(int(it.get("created_ts") or 0))]).encode()).hexdigest()
        if h in seen or db.q1("SELECT 1 FROM reviews19 WHERE hash=?", h):
            continue
        seen.add(h)
        it["hash"] = h
        fresh.append(it)
    if not fresh:
        return {"added": 0, "duplicates": len(items), "alerts": 0, "ids": []}
    verdicts = J.judge([it["text"] for it in fresh], [it.get("stars") for it in fresh])
    ids, alerts = [], 0
    for it, v in zip(fresh, verdicts):
        rid = db.x("""INSERT INTO reviews19(hash,platform,nickname,stars,text,order_ref,created_ts,imported_ts,label_auto,label,
                      conf,needs_check,aspects,urgent,why,p_pos,engine,demo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   it["hash"], it.get("platform") or "其他", it.get("nickname") or "", it.get("stars"), it["text"],
                   it.get("order_ref") or "", it.get("created_ts") or now, now, v["label"], v["label"], v["conf"],
                   int(v["review"]), json.dumps(v["aspects"], ensure_ascii=False), int(v["urgent"]),
                   json.dumps(v["why"], ensure_ascii=False), v["p_pos"], v["engine"], int(demo))
        ids.append(rid)
        if v["label"] == "差评" or v["urgent"]:
            alerts += 1
            r = _row(db.q1("SELECT * FROM reviews19 WHERE id=?", rid))
            db.publish("review_alert", {"review": {k: r[k] for k in ("id", "platform", "stars", "text", "label",
                                                                       "urgent", "aspects", "nickname_masked")}})
    return {"added": len(ids), "duplicates": len(items) - len(ids), "alerts": alerts, "ids": ids}


def load_demo() -> dict:
    if db.q1("SELECT 1 FROM reviews19 WHERE demo=1"):
        return {"added": 0, "note": "示例评价已在"}
    rows = [json.loads(x) for x in (HERE / "data" / "demo_reviews.jsonl").read_text("utf-8").splitlines() if x.strip()]
    now = time.time()
    items = []
    for i, r in enumerate(rows):
        items.append({"text": r["text"], "stars": r["stars"], "platform": r["platform"], "nickname": r["nickname"],
                      "order_ref": "", "created_ts": now - (len(rows) - i) * 3600 * 1.3})
    res = ingest(items, demo=True)
    db.x("UPDATE reviews19 SET imported_ts=created_ts WHERE demo=1")
    # 前几天的一部分已经回复过，用来展示"差评等了多久才回"的统计
    old = db.q("SELECT * FROM reviews19 WHERE demo=1 ORDER BY id LIMIT 42")
    done = [r for k, r in enumerate(old) if (r["label"] == "差评" and k % 3 != 0) or (r["label"] != "差评" and k % 3 != 2)]
    for k, r in enumerate(done):
        d = R.draft(r["text"], r["label"], "亲切")
        wait = (0.4 + (k % 5) * 0.9) * 3600 if r["label"] != "差评" else (0.3 + (k % 4) * 1.6) * 3600
        db.x("UPDATE reviews19 SET status='已回复', reply=?, draft=?, replied_ts=?, imported_ts=created_ts WHERE id=?",
             d["text"], d["text"], r["created_ts"] + wait, r["id"])
        _log(r["id"], "确认发出", "示例")
    return res


# ---------- pages & API ----------

@router.get("/admin/reviews")
def page(request: Request):
    return owner_page(request, HERE / "frontend" / "reviews.html")


def stats() -> dict:
    now = time.time()
    all_ = db.q("SELECT label,status,urgent,needs_check,imported_ts,created_ts,replied_ts,aspects FROM reviews19")
    by = {k: sum(1 for r in all_ if r["label"] == k) for k in ("好评", "中评", "差评")}
    bad = [r for r in all_ if r["label"] == "差评"]
    waited = [(r["replied_ts"] - (r["imported_ts"] or r["created_ts"])) / 60 for r in bad if r["replied_ts"]]
    open_bad = [r for r in bad if r["status"] == "待回复"]
    asp = {}
    for r in all_:
        if r["label"] != "好评":
            for a in json.loads(r["aspects"] or "[]"):
                asp[a] = asp.get(a, 0) + 1
    return {"total": len(all_), "by_label": by, "to_reply": sum(1 for r in all_ if r["status"] == "待回复"),
            "bad_open": len(open_bad), "urgent_open": sum(1 for r in open_bad if r["urgent"]),
            "needs_check": sum(1 for r in all_ if r["needs_check"] and r["status"] == "待回复"),
            "bad_wait_median_min": round(statistics.median(waited)) if waited else None,
            "bad_within_2h": f"{sum(w <= 120 for w in waited)}/{len(waited)}" if waited else "—",
            "oldest_open_bad_min": round(max((now - (r["imported_ts"] or r["created_ts"])) / 60 for r in open_bad))
            if open_bad else None,
            "complaint_aspects": sorted(asp.items(), key=lambda kv: -kv[1])[:8],
            "model": M.state(), "llm": R.llm_available(), "llm_model": R._llm().status()["model"]}


@router.get("/api/admin/reviews", dependencies=OWN)
def list_reviews(f: str = "待回复", q: str = "", limit: int = 300):
    where, args = ["1=1"], []
    if f in ("好评", "中评", "差评"):
        where.append("label=?")
        args.append(f)
    elif f == "待回复":
        where.append("status='待回复'")
    elif f == "待确认":
        where.append("needs_check=1 AND status='待回复'")
    elif f == "已回复":
        where.append("status='已回复'")
    elif f == "紧急":
        where.append("urgent=1")
    if q:
        where.append("text LIKE ?")
        args.append(f"%{q}%")
    order = "ORDER BY (status='待回复') DESC, urgent DESC, (label='差评') DESC, needs_check DESC, created_ts DESC"
    rows = db.q(f"SELECT * FROM reviews19 WHERE {' AND '.join(where)} {order} LIMIT ?", *args, limit)
    return {"items": [_row(r) for r in rows], "stats": stats()}


@router.post("/api/admin/reviews/import", dependencies=OWN)
def import_paste(body: dict):
    items = rows_from_paste(str(body.get("text", "")), str(body.get("platform") or "其他"))
    if not items:
        raise HTTPException(400, "没有读到评价，每行一条")
    return ingest(items)


@router.post("/api/admin/reviews/upload", dependencies=OWN)
async def import_file(file: UploadFile = File(...), platform: str = Form("其他")):
    raw = await file.read()
    name = (file.filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        rows = [list(r) for r in wb.active.iter_rows(values_only=True)]
    else:
        for enc in ("utf-8-sig", "gb18030"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        rows = list(csv.reader(io.StringIO(txt)))
    items, mapping = rows_from_table(rows, platform)
    res = ingest(items)
    res["columns"] = mapping
    return res


@router.post("/api/admin/reviews/add", dependencies=OWN)
def add_one(body: dict):
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "评价内容不能为空")
    return ingest([{"text": text, "stars": _parse_stars(body.get("stars")), "platform": body.get("platform") or "其他",
                    "nickname": str(body.get("nickname") or ""), "order_ref": "", "created_ts": None}])


@router.post("/api/admin/reviews/demo", dependencies=OWN)
def demo():
    return load_demo()


@router.post("/api/admin/reviews/{rid}/label", dependencies=OWN)
def relabel(rid: int, body: dict):
    lab = body.get("label")
    if lab not in ("好评", "中评", "差评"):
        raise HTTPException(400, "分类只能是 好评 / 中评 / 差评")
    r = db.q1("SELECT * FROM reviews19 WHERE id=?", rid)
    if not r:
        raise HTTPException(404)
    db.x("UPDATE reviews19 SET label=?, needs_check=0, owner_fixed=? WHERE id=?", lab, int(lab != r["label_auto"]), rid)
    _log(rid, "店主改判", f"{r['label']} → {lab}")
    return _row(db.q1("SELECT * FROM reviews19 WHERE id=?", rid))


def _recent_openers() -> list[str]:
    rows = db.q("SELECT reply FROM reviews19 WHERE status='已回复' ORDER BY replied_ts DESC LIMIT 6")
    return [r["reply"].split("。")[0] + "。" for r in rows if r["reply"]]


@router.post("/api/admin/reviews/{rid}/draft", dependencies=OWN)
def make_draft(rid: int, body: dict):
    r = db.q1("SELECT * FROM reviews19 WHERE id=?", rid)
    if not r:
        raise HTTPException(404)
    tone = body.get("tone") or "亲切"
    d = None
    if body.get("use_llm", True) and R.llm_available():  # 配置了大模型就默认由大模型写草稿
        tmpl = R.draft(r["text"], r["label"], tone)["text"]
        facts = "；".join(f"{m['name']}{db.yuan(m['price'])}元：{m['descr']}" for m in db.menu()[:8])
        d = R.llm_draft(r, r["label"], tone, facts, tmpl)
    if d is None:
        d = R.draft(r["text"], r["label"], tone, seed=int(body.get("seed") or 0), avoid=_recent_openers())
    d["check"] = R.check(d["text"], r)
    db.x("UPDATE reviews19 SET draft=?, tone=? WHERE id=?", d["text"], tone, rid)
    _log(rid, "生成草稿", f"{d['engine']}·{tone}")
    return d


@router.post("/api/admin/reviews/{rid}/check", dependencies=OWN)
def check(rid: int, body: dict):
    r = db.q1("SELECT * FROM reviews19 WHERE id=?", rid)
    if not r:
        raise HTTPException(404)
    return R.check(str(body.get("text", "")), r)


@router.post("/api/admin/reviews/{rid}/send", dependencies=OWN)
def send(rid: int, body: dict):
    """The only way a reply leaves the shop: the owner looked at this exact text and pressed 确认发出."""
    if body.get("confirm") is not True:
        raise HTTPException(400, "需要店主确认后才能发出")
    text = str(body.get("text", "")).strip()
    r = db.q1("SELECT * FROM reviews19 WHERE id=?", rid)
    if not r:
        raise HTTPException(404)
    if not text:
        raise HTTPException(400, "回复内容是空的")
    chk = R.check(text, r)
    if chk["privacy"]:
        raise HTTPException(400, "回复里有顾客信息，已拦住：" + "、".join(chk["privacy"]))
    if chk.get("rules"):
        raise HTTPException(400, "回复违反外卖平台规则，已拦住：" + "、".join(chk["rules"]))
    now = time.time()
    db.x("UPDATE reviews19 SET status='已回复', reply=?, replied_ts=?, needs_check=0 WHERE id=?", text, now, rid)
    _log(rid, "确认发出", text)
    hook = (db.get("review_webhook") or "").strip()
    pushed = None
    if hook.startswith(("http://", "https://")):
        try:
            req = urllib.request.Request(hook, data=json.dumps({"platform": r["platform"], "review_id": rid,
                                                                 "order_ref": r["order_ref"], "reply": text},
                                                                ensure_ascii=False).encode(),
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=8).read()
            pushed = "已推送到你设置的接口"
        except Exception as e:
            pushed = f"推送失败：{e}（回复已复制，可手动粘贴）"
        _log(rid, "推送接口", pushed)
    db.publish("review_replied", {"id": rid})
    return {"ok": True, "platform_url": R.PLATFORM_URL.get(r["platform"], ""), "pushed": pushed,
            "waited_min": round((now - (r["imported_ts"] or r["created_ts"])) / 60)}


@router.post("/api/admin/reviews/{rid}/ignore", dependencies=OWN)
def ignore(rid: int):
    db.x("UPDATE reviews19 SET status='不回复' WHERE id=?", rid)
    _log(rid, "标记不回复")
    return {"ok": True}


@router.get("/api/admin/reviews/{rid}/log", dependencies=OWN)
def log(rid: int):
    return db.q("SELECT * FROM reply_log19 WHERE review_id=? ORDER BY ts", rid)


@router.get("/api/admin/reviews-settings", dependencies=OWN)
def get_settings():
    return {"webhook": db.get("review_webhook") or "", "llm": R.llm_available(), "model": M.state()}


@router.post("/api/admin/reviews-settings", dependencies=OWN)
def put_settings(body: dict):
    db.put("review_webhook", str(body.get("webhook") or "").strip())
    return get_settings()


@router.get("/api/admin/reviews-export.csv", dependencies=OWN)
def export_csv():
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["编号", "平台", "星级", "评价内容", "自动分类", "最终分类", "店主改判", "问题方面", "紧急", "状态", "回复内容",
                "评价时间", "回复时间", "等待分钟"])
    fmt = lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else ""  # noqa: E731
    for r in db.q("SELECT * FROM reviews19 ORDER BY id"):
        w.writerow([r["id"], r["platform"], r["stars"] or "", r["text"], r["label_auto"], r["label"],
                    "是" if r["owner_fixed"] else "", "、".join(json.loads(r["aspects"] or "[]")),
                    "是" if r["urgent"] else "", r["status"], r["reply"], fmt(r["created_ts"]), fmt(r["replied_ts"]),
                    round((r["replied_ts"] - (r["imported_ts"] or r["created_ts"])) / 60) if r["replied_ts"] else ""])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=reviews.csv"})


@router.get("/api/admin/reviews-stream", dependencies=OWN)
def stream():
    """Server-sent events: a new 差评 / 紧急 review pops up on every open owner page within a second."""
    qu = db.subscribe()

    def gen():
        try:
            yield "retry: 2000\n\n"
            while True:
                try:
                    msg = qu.get(timeout=15)
                except queue.Empty:
                    yield ": ping\n\n"
                    continue
                if msg.get("kind") in ("review_alert", "review_replied"):
                    yield f"data: {json.dumps(msg, ensure_ascii=False)}\n\n"
        finally:
            db.unsubscribe(qu)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})
