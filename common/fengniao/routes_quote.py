"""#27 报价核算 API. Uploaded sheets live only in this process's memory (never written to disk, never sent anywhere)
and can be dropped at once with DELETE /api/quote/{sid}."""
from __future__ import annotations

import secrets
import threading
import time
from urllib.parse import quote as urlq

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from . import catalog, quote_check as qc, store, xlsx

router = APIRouter()
SESS: dict[str, dict] = {}
_lock = threading.Lock()
TTL = 4 * 3600
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _gc():
    now = time.time()
    with _lock:
        for k in [k for k, v in SESS.items() if now - v["ts"] > TTL]:
            SESS.pop(k, None)


def _sess(sid: str) -> dict:
    s = SESS.get(sid)
    if not s:
        raise HTTPException(404, "这次核对已清除或已过期，请重新上传")
    s["ts"] = time.time()
    return s


def _points(source: str, pid: str | None, pfile: bytes | None, pname: str, prices):
    if source == "upload" and pfile:
        return qc.points_from_file(pfile, pname, prices), f"上传的点位清单（{pname}）"
    if source == "project" and pid:
        p = store.load(pid)
        return qc.points_from_project(p), f"项目「{p['name']}」的物料清单（{len(p.get('bom', []))} 类）"
    return None, "不对照点位清单"


def _run(s: dict) -> dict:
    prices = catalog.load_prices()
    t0 = time.perf_counter()
    try:
        sheet, res = qc.run(s["data"], s["name"], s["points"], prices)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"读不了这个文件：{e}") from e
    res["sheet_name"] = sheet.sheet_name
    s["sheet"], s["result"] = sheet, res
    out = {k: v for k, v in res.items() if k != "corrected_lines"}
    out.update(sid=s["sid"], file=s["name"], points_label=s["points_label"], grid=qc.grid_view(sheet, res),
               ms=round((time.perf_counter() - t0) * 1000), exam=bool(s.get("key")), title=sheet.title,
               lines_preview=[{"row": l["row"] if "row" in l else None, "item_no": l["item_no"], "name": l["name"], "qty": str(l["qty"]),
                               "price_fen": l["price_fen"], "amount_fen": l["amount_fen"], "added": l.get("added", False)}
                              for l in res["corrected_lines"]])
    return out


@router.post("/api/quote/check")
async def check(source: str = Form("project"), pid: str = Form(""), points_source: str = Form("project"),
                file: UploadFile | None = File(None), points_file: UploadFile | None = File(None)):
    _gc()
    prices = catalog.load_prices()
    if source == "upload":
        if not file:
            raise HTTPException(400, "请选择报价单文件（xlsx 或 csv）")
        data, name = await file.read(), file.filename or "报价单.xlsx"
        if name.lower().endswith(".xls"):
            raise HTTPException(400, "这是旧版 .xls：请在 Excel / WPS 里另存为 .xlsx 再上传")
    else:
        try:
            p = store.load(pid)
        except KeyError:
            raise HTTPException(404, "项目不存在") from None
        data, name = xlsx.quote_xlsx(p), f"{p['name']}_报价单.xlsx"
    pf = await points_file.read() if points_file else None
    try:
        pts, label = _points(points_source, pid, pf, points_file.filename if points_file else "", prices)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    sid = secrets.token_urlsafe(9)
    s = {"sid": sid, "ts": time.time(), "data": data, "name": name, "points": pts, "points_label": label, "pid": pid}
    with _lock:
        SESS[sid] = s
    return _run(s)


@router.post("/api/quote/exam")
def exam(body: dict):
    """考题：把当前项目的报价单随机改错 n 处（导师现场改错的模拟），答案先藏起来。"""
    _gc()
    pid, n = body.get("pid", ""), int(body.get("n", 5))
    try:
        p = store.load(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    q, key = qc.inject(p["quote"], max(1, min(n, len(qc.MUTATIONS))), seed=body.get("seed"))
    data = qc.quote_bytes(q, p["brief"].get("title", ""), p["venue"]["name"], p["brief"].get("date", ""))
    sid = secrets.token_urlsafe(9)
    s = {"sid": sid, "ts": time.time(), "data": data, "name": f"{p['name']}_报价单_考题.xlsx", "points": qc.points_from_project(p),
         "points_label": f"项目「{p['name']}」的物料清单（{len(p.get('bom', []))} 类）", "pid": pid, "key": key}
    with _lock:
        SESS[sid] = s
    out = _run(s)
    out["key_count"] = len(key)
    return out


@router.get("/api/quote/{sid}/answer")
def answer(sid: str):
    s = _sess(sid)
    key = s.get("key")
    if not key:
        raise HTTPException(400, "这不是考题")
    hits = qc.found(key, s["result"])
    return {"key": [{**k, "found": h} for k, h in zip(key, hits)], "found": sum(hits), "total": len(key)}


@router.post("/api/quote/{sid}/recheck")
def recheck(sid: str):
    """复检：对修正版再核一遍（应为 0 个错误）。"""
    s = _sess(sid)
    data = qc.corrected_xlsx(s["sheet"], s["result"])
    s2 = {**s, "data": data, "name": s["name"].rsplit(".", 1)[0] + "_修正版.xlsx", "key": None, "ts": time.time(),
          "sid": secrets.token_urlsafe(9)}
    with _lock:
        SESS[s2["sid"]] = s2
    return _run(s2)


def _dl(data: bytes, name: str) -> Response:
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{urlq(name)}"})


@router.get("/api/quote/{sid}/source.xlsx")
def source(sid: str):
    s = _sess(sid)
    return _dl(s["data"], s["name"] if s["name"].endswith(".xlsx") else s["name"] + ".xlsx")


@router.get("/api/quote/{sid}/annotated.xlsx")
def annotated(sid: str):
    s = _sess(sid)
    return _dl(qc.annotated_xlsx(s["data"], s["name"], s["result"]), s["name"].rsplit(".", 1)[0] + "_批注版.xlsx")


@router.get("/api/quote/{sid}/corrected.xlsx")
def corrected(sid: str):
    s = _sess(sid)
    return _dl(qc.corrected_xlsx(s["sheet"], s["result"]), s["name"].rsplit(".", 1)[0] + "_修正版.xlsx")


@router.delete("/api/quote/{sid}")
def drop(sid: str):
    """删除本次上传：报价单、点位清单和核对结果立即从内存清除。"""
    with _lock:
        gone = SESS.pop(sid, None) is not None
    return {"ok": True, "deleted": gone}


@router.get("/api/quote/types")
def types():
    return [{"type": k, "name": v[0], "severity": v[1]} for k, v in qc.TYPES.items()]
