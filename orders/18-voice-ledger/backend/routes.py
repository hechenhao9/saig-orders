"""#18 店主语音记账和备料建议 — routes mounted into the shared shop app (owner login required for everything)."""
from __future__ import annotations

import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.responses import Response  # noqa: E402

from shop import db  # noqa: E402
from shop.app import owner, owner_page  # noqa: E402

import o18_asr as asr  # noqa: E402
import o18_ledger as L  # noqa: E402
import o18_parse as P  # noqa: E402
import o18_llm  # noqa: E402

if "pytest" not in sys.modules:  # 自测时不下载
    asr.upgrade_in_background()

router = APIRouter()
L.init()
OWN = [Depends(owner)]


@router.get("/admin/ledger")
def page(request: Request):
    return owner_page(request, HERE / "frontend" / "ledger.html")


@router.get("/api/admin/ledger/status", dependencies=OWN)
def status():
    return {"asr": asr.available(), "llm": o18_llm.enabled(), "latest": L.latest_day(),
            "today": date.today().isoformat(),
            "demo": bool(db.q1("SELECT 1 FROM ledger WHERE demo=1 LIMIT 1") or db.q1("SELECT 1 FROM orders WHERE demo=1 LIMIT 1")),
            "examples": ["今天卖了四十二碗鱼籽炸酱面，每碗十八", "进了二十斤猪肉末花了三百二，鱼籽三斤一百八",
                         "外卖平台进账八百五", "昨天付了燃气费四百二", "卖了十五个卤蛋二十杯酸梅汤",
                         "鸡蛋两板一共三十六块"]}


def _parse(text: str, day: str | None) -> dict:
    today = date.fromisoformat(day) if day else date.today()
    t0 = time.time()
    r = P.parse(text, db.menu(include_inactive=True), today)
    r["engine"] = "本地规则"
    if o18_llm.enabled() and (not r["entries"] or any(e.get("flags") and any("没听出" in f for f in e["flags"])
                                                       for e in r["entries"])):
        try:
            alt = o18_llm.parse(text, db.menu(), today)
            if alt and alt["entries"]:
                r = {**alt, "engine": "大模型（本地规则没把握时启用）", "rules": r}
        except Exception as e:  # never block bookkeeping on the network
            r["llm_error"] = str(e)[:80]
    r["ms"] = round((time.time() - t0) * 1000)
    # double-count guard: the scan system already recorded these dishes that day
    already = L.scan_sales_today(r["date"])
    for e in r["entries"]:
        if e["kind"] == "收入" and e.get("menu_id") and already.get(e["item"]):
            e.setdefault("flags", []).append(
                f"扫码点单当天已自动记了 {already[e['item']]:g}{e.get('unit') or '份'}{e['item']}；这次说的如果是同一批，请删掉这一笔")
    return r


@router.post("/api/admin/ledger/parse", dependencies=OWN)
def parse_text(body: dict):
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "没有内容")
    return _parse(text, body.get("today"))


@router.post("/api/admin/ledger/voice", dependencies=OWN)
async def voice(audio: UploadFile = File(...), today: str = Form("")):
    data = await audio.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(400, "音频太大（最多 25 MB）")
    st = asr.available()
    if not st["ok"]:
        raise HTTPException(503, "语音识别模型没装好，请先运行 start.cmd 安装依赖；也可以直接打字")
    try:
        samples, sr = asr.load_audio(data, audio.filename or "")
        t = asr.transcribe(samples, sr)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not t["text"]:
        raise HTTPException(400, "没听清，再说一遍，或者直接打字")
    r = _parse(t["text"], today or None)
    r["asr"] = t
    return r


@router.post("/api/admin/ledger/entries", dependencies=OWN)
def save(body: dict):
    day = body.get("date") or date.today().isoformat()
    try:
        ids = L.add_entries(day, body.get("entries") or [], body.get("source") or "手记", body.get("raw") or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "ids": ids}


@router.get("/api/admin/ledger/entries", dependencies=OWN)
def entries(start: str = "", end: str = "", limit: int = 200):
    end = end or date.today().isoformat()
    start = start or (date.fromisoformat(end) - timedelta(days=6)).isoformat()
    return db.q("SELECT * FROM ledger WHERE date BETWEEN ? AND ? ORDER BY date DESC, id DESC LIMIT ?",
                start, end, min(limit, 2000))


@router.delete("/api/admin/ledger/entries/{eid}", dependencies=OWN)
def delete(eid: int):
    try:
        L.delete_entry(eid)
    except KeyError:
        raise HTTPException(404, "这一笔不存在")
    return {"ok": True}


@router.get("/api/admin/ledger/report", dependencies=OWN)
def report(kind: str = "day", day: str = ""):
    day = day or L.latest_day()
    return L.daily(day) if kind == "day" else L.weekly(day)


@router.get("/api/admin/ledger/report.xlsx", dependencies=OWN)
def report_xlsx(kind: str = "day", day: str = ""):
    day = day or L.latest_day()
    rep = L.daily(day) if kind == "day" else L.weekly(day)
    name = f"{'日报' if kind == 'day' else '周报'}_{rep['start']}" + ("" if kind == "day" else f"_{rep['end']}")
    from urllib.parse import quote
    return Response(L.excel(rep), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.xlsx"})


@router.get("/api/admin/ledger/prep", dependencies=OWN)
def prep(day: str = "", weather: str = "", margin: float = 0.1):
    target = day or (date.today() + timedelta(days=1)).isoformat()
    w = L.weather_for(target, weather or None)
    r = L.prep(target, w["kind"], max(0.0, min(0.5, margin)))
    r["weather_source"] = w["source"]
    return r


@router.get("/api/admin/ledger/stock", dependencies=OWN)
def stock():
    est = L.stock_estimate()
    rows = db.q("SELECT * FROM ingredients ORDER BY sort")
    rec = L.recipes()
    return {"ingredients": [{**r, **est.get(r["name"], {})} for r in rows],
            "recipes": [{"menu": m["name"], "parts": rec.get(m["name"], {})} for m in db.menu(include_inactive=True)]}


@router.post("/api/admin/ledger/stock", dependencies=OWN)
def count_stock(body: dict):
    """Evening stock count: {"counts": {"面条": 8, ...}} — becomes the new base for tomorrow's estimate."""
    today = date.today().isoformat()
    for name, v in (body.get("counts") or {}).items():
        if v in ("", None):
            continue
        db.x("UPDATE ingredients SET stock=?, counted_date=? WHERE name=?", max(0.0, float(v)), today, name)
    return {"ok": True}


@router.post("/api/admin/ledger/ingredient", dependencies=OWN)
def upsert_ingredient(body: dict):
    name = str(body.get("name", "")).strip()
    if not name:
        raise HTTPException(400, "原料名必填")
    db.x("""INSERT INTO ingredients(name,unit,step,price,stock,sort) VALUES(?,?,?,?,0,99)
            ON CONFLICT(name) DO UPDATE SET unit=excluded.unit, step=excluded.step, price=excluded.price""",
         name, body.get("unit") or "斤", float(body.get("step") or 1), int(body.get("price") or 0))
    return {"ok": True}


@router.post("/api/admin/ledger/recipe", dependencies=OWN)
def set_recipe(body: dict):
    menu_name = str(body.get("menu", "")).strip()
    parts = body.get("parts") or {}
    if not db.q1("SELECT 1 FROM menu_items WHERE name=?", menu_name):
        raise HTTPException(400, "菜单里没有这道菜")
    db.x("DELETE FROM recipes WHERE menu_name=?", menu_name)
    for ing, q in parts.items():
        if q not in ("", None) and float(q) > 0:
            db.x("INSERT INTO recipes VALUES(?,?,?)", menu_name, ing, float(q))
    return {"ok": True}


@router.post("/api/admin/ledger/demo", dependencies=OWN)
def seed_demo():
    return L.seed_demo()


@router.get("/api/admin/ledger/selftest", dependencies=OWN)
def selftest():
    """Run the bundled 30 test recordings through recognition + parsing, right here, in front of the mentor."""
    import evaluate  # noqa: PLC0415
    if not asr.available()["ok"]:
        raise HTTPException(503, "语音识别模型没装好")
    t = time.time()
    r = evaluate.run(False)
    r["seconds"] = round(time.time() - t, 1)
    r["model"] = asr.available()["name"]
    return r


@router.get("/o18/samples/{name}", dependencies=OWN)
def sample_wav(name: str, request: Request):
    from fastapi.responses import FileResponse  # noqa: PLC0415
    p = HERE / "samples" / Path(name).name
    if not p.exists() or p.suffix != ".wav":
        raise HTTPException(404)
    return FileResponse(p, media_type="audio/wav")
