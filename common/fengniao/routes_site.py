"""#28 施工进度和现场验收打卡 — API. Photos stay in data/fengniao/projects/<pid>/photos; phones need the
project's site token (from the QR code); the desktop on this machine needs none."""
from __future__ import annotations

import io
import os
import secrets
import threading
import time
from pathlib import Path

import cv2
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageDraw

from . import art, drawing, site_check, store

router = APIRouter()
_lock = threading.Lock()
LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}


def _project(pid: str) -> dict:
    try:
        return store.load(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None


def _allow(request: Request, p: dict, k: str | None, manager: bool = False) -> None:
    """This computer: always. Other devices: only with the project's token (from the QR code)."""
    host = request.client.host if request.client else ""
    if host in LOCAL:
        return
    if k and secrets.compare_digest(str(k), str(p.get("site_token", ""))):
        if manager and request.query_params.get("ro") == "1":
            raise HTTPException(403, "只读链接不能修改")
        return
    raise HTTPException(403, "没有项目口令：请扫描负责人发的点位码或手机打卡码")


def _base(request: Request) -> str:
    if os.environ.get("SAIG_HOST") == "0.0.0.0":
        from .server import lan_ip

        return f"http://{lan_ip()}:{request.url.port or 80}"
    return str(request.base_url).rstrip("/")


def _designs(pid: str, p: dict) -> dict:
    """{label: (item, path)} for every printed material that stands on the floor plan."""
    out = {}
    for it in art.print_items(p):
        if it["points"]:
            out[site_check.design_label(it)] = (it, store.art_file(pid, it["item_no"], 1200))
    return out


def _photo_dir(pid: str) -> Path:
    d = store.pdir(pid) / "photos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fmt(ts) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(ts)) if ts else ""


def _checkin_view(pid, c, k=""):
    q = f"?k={k}" if k else ""
    return {**{x: c[x] for x in ("id", "code", "ts", "worker", "verdict", "message", "kind")},
            "time": _fmt(c["ts"]), "photo": f"/api/site/{pid}/photo/{c['photo']}{q}",
            "marked": f"/api/site/{pid}/photo/{c['marked']}{q}" if c.get("marked") else "",
            "thumb": f"/api/site/{pid}/photo/{c['thumb']}{q}", "detail": c.get("detail", {}), "ai": c.get("ai")}


@router.get("/api/site/{pid}/state")
def state(pid: str, request: Request, k: str = ""):
    p = _project(pid)
    _allow(request, p, k)
    pr = site_check.progress(p)
    v = p["venue"]
    feed = sorted(p.get("checkins", []), key=lambda c: c["ts"], reverse=True)[:12]
    return {"id": pid, "name": p["name"], "title": p["brief"].get("title"), "date": p["brief"].get("date"),
            "venue": {"name": v["name"], "width": v["width"], "depth": v["depth"], "columns": v.get("columns", []), "doors": v["doors"]},
            "progress": pr, "teams": {z: site_check.team_of(p, z) for z in sorted({x["zone"] for x in pr["points"]})},
            "feed": [_checkin_view(pid, c, k) for c in feed], "token": p["site_token"] if (request.client and request.client.host in LOCAL) else None,
            "phone_url": f"{_base(request)}/m?p={pid}&k={p['site_token']}" if (request.client and request.client.host in LOCAL) else None,
            "lan_open": os.environ.get("SAIG_HOST") == "0.0.0.0"}


@router.get("/api/site/{pid}/point/{code}")
def point(pid: str, code: str, request: Request, k: str = ""):
    p = _project(pid)
    _allow(request, p, k)
    q = next((x for x in p["points"] if x["code"] == code), None)
    if not q:
        raise HTTPException(404, "没有这个点位")
    st = site_check.point_status(p, code)
    hist = sorted((c for c in p.get("checkins", []) if c["code"] == code), key=lambda c: c["ts"], reverse=True)
    item = next((g for g in p.get("bom", []) if code in g.get("points", [])), None)
    return {"code": code, "name": q["name"], "zone": q.get("zone", ""), "team": site_check.team_of(p, q.get("zone", "")),
            "kind": q["kind"], "printed": bool(q.get("face")), "face": q.get("face"), "item_no": item["item_no"] if item else "",
            "material": item["material"] if item else "", "spec": item["spec"] if item else "",
            "status": st["status"], "reason": st["reason"], "override": site_check.site_cfg(p)["overrides"].get(code),
            "ref": f"/api/site/{pid}/ref/{code}.png" + (f"?k={k}" if k else ""), "history": [_checkin_view(pid, c, k) for c in hist]}


@router.get("/api/site/{pid}/ref/{code}.png")
def ref(pid: str, code: str, request: Request, k: str = ""):
    """What the point should look like: its design, or (no printed face) its spot on the plan."""
    p = _project(pid)
    _allow(request, p, k)
    f = store.art_for_point(pid, code, 900)
    if f:
        return FileResponse(f)
    q = next((x for x in p["points"] if x["code"] == code), None)
    if not q:
        raise HTTPException(404)
    cache = store.pdir(pid) / "photos" / f"ref_{code}_{int(p.get('updated', 0))}.png"
    if not cache.exists():
        from .planner import bbox

        s = 40 / 1000
        img = drawing.png(p, px_per_m=40, title_block=False, show_dims=False)
        b = bbox(q) if q.get("w") and q.get("d") else (q["x"] - 300, q["y"] - 300, q["x"] + 300, q["y"] + 300)
        X = lambda x: (x + 2200) * s  # noqa: E731  (plan origin, see drawing.primitives)
        g = ImageDraw.Draw(img)
        g.rectangle([X(b[0]) - 6, X(b[1]) - 6, X(b[2]) + 6, X(b[3]) + 6], outline=(220, 38, 38), width=5)
        m = 4000 * s
        crop = img.crop((max(0, X(b[0]) - m), max(0, X(b[1]) - m), min(img.width, X(b[2]) + m), min(img.height, X(b[3]) + m)))
        _photo_dir(pid)
        crop.save(cache)
    return FileResponse(cache)


def _ai_review(img, q: dict, design: str, res: dict) -> dict | None:
    """看图大模型做第二意见：照片里这个点位装上了没有、和设计要求是否一致、有没有明显问题。

    结论以图像比对规则为准（判定可复现）；大模型意见写在打卡记录里供负责人参考，规则判「已存档」的无印刷点位尤其有用。
    """
    import io as _io
    import sys as _s
    _s.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from saig import llm
    if not llm.vision_enabled():
        return None
    im = img.copy()
    im.thumbnail((1024, 1024))
    buf = _io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=85)
    prompt = (f"这是活动布置施工现场的验收打卡照片。点位：{q.get('name', '')}（{q.get('zone', '')}）。"
              + (f"应安装的物料：{design}。" if design else "")
              + f"图像比对系统的结论是：{res.get('message', '')}。请你看图给第二意见，只输出 JSON："
              '{"installed": "是/否/看不清", "matches": "一致/不一致/无法判断", "issues": "看到的问题（破损、歪斜、遮挡、褶皱、安全隐患等），没有写无", '
              '"summary": "一句话结论，30字内"}')
    out = llm.vision(prompt, buf.getvalue(), "image/jpeg", order="28", purpose="现场照片复核")
    data = llm.parse_json(out)
    if not isinstance(data, dict):
        return {"model": llm.status()["vision_model"], "summary": (out or "")[:80]} if out else None
    return {"model": llm.status()["vision_model"], **{k: str(data.get(k, ""))[:120] for k in ("installed", "matches", "issues", "summary")}}


@router.post("/api/site/{pid}/checkin")
async def checkin(pid: str, request: Request, code: str = Form(...), worker: str = Form(""), k: str = Form(""),
                  file: UploadFile = File(...)):
    p = _project(pid)
    _allow(request, p, k)
    q = next((x for x in p["points"] if x["code"] == code), None)
    if not q:
        raise HTTPException(404, "没有这个点位")
    data = await file.read()
    if len(data) > 25 * 1024 * 1024:
        raise HTTPException(413, "照片太大")
    try:
        bgr = site_check.load_photo(data)
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "无法读取这张照片") from None
    designs = _designs(pid, p)
    own = next(((lab, path) for lab, (it, path) in designs.items() if code in it["points"]), None)
    res = site_check.check_photo(bgr, own, {lab: path for lab, (it, path) in designs.items()})
    cid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    worker = (worker or "").strip()[:20] or "未署名"
    d = _photo_dir(pid)
    ts = time.time()
    lines = [f"{code} {q['name']} · {q.get('zone', '')}", f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))} · {worker} · 仅限项目内部"]
    wm = site_check.watermark(bgr, lines)
    wm.save(d / f"{cid}.jpg", quality=85)
    thumb = wm.copy()
    thumb.thumbnail((360, 360))
    thumb.save(d / f"{cid}_t.jpg", quality=80)
    marked = ""
    if res.get("quad"):
        site_check.watermark(site_check.annotate(bgr, res), lines).save(d / f"{cid}_m.jpg", quality=85)
        marked = f"{cid}_m.jpg"
    # 本地核验结论先保存、先返回（工人不用等）；大模型看图复核放后台线程，写好后补进这条记录
    pending = _vision_on()
    rec = {"id": cid, "code": code, "ts": ts, "worker": worker, "verdict": res["verdict"], "message": res["message"],
           "ai": None, "ai_pending": pending,
           "kind": res["kind"], "photo": f"{cid}.jpg", "thumb": f"{cid}_t.jpg", "marked": marked,
           "detail": {x: res.get(x) for x in ("quality", "compare", "ms") if res.get(x) is not None}
           | ({"other": res["other"]["label"]} if res.get("other") else {})}
    with _lock:
        p = store.load(pid)
        p.setdefault("checkins", []).append(rec)
        store.save(p)
    if pending:
        threading.Thread(target=_ai_review_later, args=(pid, cid, wm, q, own[0] if own else "", res), daemon=True).start()
    st = site_check.point_status(p, code)
    return {**_checkin_view(pid, rec, k), "ai_pending": pending, "status": st["status"], "reason": st["reason"]}


def _vision_on() -> bool:
    try:
        import sys as _s
        _s.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from saig import llm
        return bool(llm.vision_enabled())
    except Exception:  # noqa: BLE001  没有大模型模块时只用本地核验
        return False


def _ai_review_later(pid: str, cid: str, img, q: dict, design: str, res: dict) -> None:
    """后台线程：大模型看图意见写回对应的打卡记录；失败或超时只是不补意见，本地结论不受影响。"""
    try:
        ai = _ai_review(img, q, design, res)
    except Exception:  # noqa: BLE001
        ai = None
    with _lock:
        try:
            p = store.load(pid)
        except KeyError:
            return
        for r in p.get("checkins", []):
            if r.get("id") == cid:
                r["ai"], r["ai_pending"] = ai, False
                store.save(p, "AI 看图复核")
                break


@router.get("/api/site/{pid}/photo/{name}")
def photo(pid: str, name: str, request: Request, k: str = ""):
    p = _project(pid)
    _allow(request, p, k)
    f = _photo_dir(pid) / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "private, max-age=3600"})


@router.post("/api/site/{pid}/override")
def override(pid: str, body: dict, request: Request, k: str = ""):
    """负责人：确认完成 / 退回整改 / 撤销."""
    p = _project(pid)
    _allow(request, p, k or body.get("k"), manager=True)
    code, action = body.get("code"), body.get("action")
    if action not in ("confirm", "reject", "clear"):
        raise HTTPException(400, "action 只能是 confirm / reject / clear")
    with _lock:
        p = store.load(pid)
        ov = site_check.site_cfg(p)["overrides"]
        if action == "clear":
            ov.pop(code, None)
        else:
            ov[code] = {"action": action, "note": str(body.get("note", ""))[:200], "ts": time.time(), "by": "负责人"}
        store.save(p)
    return site_check.point_status(p, code) | {"last": None}


@router.post("/api/site/{pid}/settings")
def settings(pid: str, body: dict, request: Request, k: str = ""):
    """截止核对 on/off, deadline (YYYY-MM-DDTHH:MM), zone -> team."""
    p = _project(pid)
    _allow(request, p, k, manager=True)
    with _lock:
        p = store.load(pid)
        s = site_check.site_cfg(p)
        if "cutoff" in body:
            s["cutoff"] = time.time() if body["cutoff"] else None
        if "deadline" in body:
            s["deadline"] = str(body["deadline"] or "")[:16]
        if isinstance(body.get("teams"), dict):
            s["teams"].update({str(z): str(t)[:20] for z, t in body["teams"].items() if t})
        store.save(p)
    return site_check.progress(p) | {"points": None}


@router.post("/api/site/{pid}/reset")
def reset(pid: str, request: Request):
    """Clear all check-ins of a project (this computer only)."""
    if not (request.client and request.client.host in LOCAL):
        raise HTTPException(403)
    with _lock:
        p = store.load(pid)
        p["checkins"] = []
        p["site"] = {}
        store.save(p)
    return {"ok": True}


# ---------------------------------------------------------------- outputs
def _qr(url: str, box: int = 8) -> Image.Image:
    import qrcode

    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=box, border=2)
    q.add_data(url)
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").get_image().convert("RGB")


@router.get("/api/site/{pid}/phone-qr.png")
def phone_qr(pid: str, request: Request):
    p = _project(pid)
    _allow(request, p, None)
    buf = io.BytesIO()
    _qr(f"{_base(request)}/m?p={pid}&k={p['site_token']}").save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


def _pdf_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    from .fonts import font_path

    fp = font_path()
    if fp and fp[0].lower().endswith((".ttf", ".ttc")):
        try:
            pdfmetrics.registerFont(TTFont("FNCJK", fp[0], subfontIndex=fp[1]))
            return "FNCJK"
        except Exception:  # noqa: BLE001
            pass
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


@router.get("/api/site/{pid}/qrcodes.pdf")
def qrcodes(pid: str, request: Request):
    """A4 sheets of point QR codes: stick each one at its point; scanning opens the check-in page."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    p = _project(pid)
    _allow(request, p, None)
    fn = _pdf_font()
    base = _base(request)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"{p['name']} 点位码")
    W, H = A4
    cols, rows = 3, 4
    cw, ch = (W - 20 * mm) / cols, (H - 30 * mm) / rows
    pts = sorted(p["points"], key=lambda x: x["code"])
    for i, q in enumerate(pts):
        k = i % (cols * rows)
        if k == 0:
            if i:
                c.showPage()
            c.setFont(fn, 11)
            c.drawString(10 * mm, H - 12 * mm, f"{p['name']} · 点位码（第 {i // (cols * rows) + 1} 页）  贴在对应点位，手机相机扫码即可拍照打卡  · 仅限项目内部")
        col, row = k % cols, k // cols
        x0, y0 = 10 * mm + col * cw, H - 20 * mm - (row + 1) * ch
        c.setDash(3, 3)
        c.setStrokeGray(0.6)
        c.rect(x0 + 2, y0 + 2, cw - 4, ch - 4)
        c.setDash()
        url = f"{base}/m?p={pid}&k={p['site_token']}&pt={q['code']}"
        qs = 36 * mm
        c.drawImage(ImageReader(_qr(url, 6)), x0 + (cw - qs) / 2, y0 + ch - qs - 4 * mm, qs, qs)
        c.setFont(fn, 20)
        c.drawCentredString(x0 + cw / 2, y0 + 16.5 * mm, q["code"])
        c.setFont(fn, 10)
        c.drawCentredString(x0 + cw / 2, y0 + 10.5 * mm, q["name"][:16])
        c.setFont(fn, 8)
        c.setFillGray(0.35)
        c.drawCentredString(x0 + cw / 2, y0 + 5.5 * mm, f"{q.get('zone', '')} · {site_check.team_of(p, q.get('zone', ''))} · 扫码拍照打卡")
        c.setFillGray(0)
    c.save()
    return Response(buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{_q(p['name'] + '_点位码.pdf')}"})


def _q(s):
    from urllib.parse import quote

    return quote(s.replace("/", "_"))


STATUS_FILL = {"已完成": "DCFCE7", "待确认": "FEF3C7", "不符待整改": "FEE2E2", "未开始": "F1F5F9", "缺项": "FECACA"}


@router.get("/api/site/{pid}/progress.xlsx")
def progress_xlsx(pid: str, request: Request, k: str = ""):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    p = _project(pid)
    _allow(request, p, k)
    pr = site_check.progress(p)
    wb = Workbook()
    ws = wb.active
    ws.title = "进度汇总"
    ws.append([f"施工进度表 · {p['name']}", "", "", "", "", "", "", "", f"导出：{time.strftime('%Y-%m-%d %H:%M')}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"总点位 {pr['total']}，已完成 {pr['counts']['已完成']}，完成率 {pr['rate']}%"
               + ("（已截止核对：未打卡记为缺项）" if pr["missing_mode"] else "")])
    ws.append([])
    head = ["施工队", "区域", "点位数", "已完成", "待确认", "不符待整改", "未开始", "缺项", "完成率%"]
    ws.append(head)
    for c in ws[4]:
        c.font = Font(bold=True)
    for g in pr["groups"]:
        ws.append([g["team"], g["zone"], g["total"], g["已完成"], g["待确认"], g["不符待整改"], g["未开始"], g["缺项"], g["rate"]])
    ws.append(["合计", "", pr["total"], *[pr["counts"][s] for s in ("已完成", "待确认", "不符待整改", "未开始", "缺项")], pr["rate"]])
    for col, w in zip("ABCDEFGHI", (12, 10, 8, 8, 8, 11, 8, 8, 9)):
        ws.column_dimensions[col].width = w
    d = wb.create_sheet("点位明细")
    d.append(["点位", "名称", "区域", "施工队", "状态", "说明", "最后打卡", "打卡人", "打卡次数"])
    for c in d[1]:
        c.font = Font(bold=True)
    for x in sorted(pr["points"], key=lambda x: (x["team"], x["zone"], x["code"])):
        d.append([x["code"], x["name"], x["zone"], x["team"], x["status"], x["reason"],
                  time.strftime("%Y-%m-%d %H:%M", time.localtime(x["ts"])) if x["ts"] else "", x["worker"], x["count"]])
        d.cell(d.max_row, 5).fill = PatternFill("solid", fgColor=STATUS_FILL[x["status"]])
        d.cell(d.max_row, 6).alignment = Alignment(wrap_text=True)
    for col, w in zip("ABCDEFGHI", (7, 18, 9, 10, 11, 50, 17, 10, 9)):
        d.column_dimensions[col].width = w
    d.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_q(p['name'] + '_施工进度表.xlsx')}"})


STATUS_RGB = {"已完成": (22, 163, 74), "待确认": (217, 119, 6), "不符待整改": (220, 38, 38), "未开始": (148, 163, 184), "缺项": (127, 29, 29)}


def report_image(p: dict) -> Image.Image:
    """Phone-sized daily report (日报) for the person in charge: one picture to forward on WeChat."""
    from .fonts import font

    pr = site_check.progress(p)
    W = 1080
    problems = [dict(x, reason=x["reason"] or "还没打卡") for x in pr["points"] if x["status"] != "已完成"]
    order = {"不符待整改": 0, "缺项": 1, "待确认": 2, "未开始": 3}
    problems.sort(key=lambda x: (order[x["status"]], x["code"]))
    H = 760 + 74 * len(pr["groups"]) + 66 * min(len(problems), 18) + 140
    img = Image.new("RGB", (W, H), (248, 250, 252))
    g = ImageDraw.Draw(img)
    g.rectangle([0, 0, W, 210], fill=(11, 31, 29))
    g.text((48, 42), "施工进度日报", font=font(54, True), fill=(255, 255, 255))
    g.text((48, 120), f"{p['name']} · {p['venue']['name']}", font=font(30), fill=(153, 246, 228))
    g.text((48, 162), time.strftime("%Y-%m-%d %H:%M 生成"), font=font(24), fill=(153, 246, 228))
    y = 250
    g.text((48, y), f"{pr['rate']:g}%", font=font(120, True), fill=(15, 118, 110))
    g.text((48, y + 150), f"完成率（{pr['counts']['已完成']}/{pr['total']} 个点位）", font=font(30), fill=(51, 65, 85))
    x0 = 560
    for i, s in enumerate(("已完成", "待确认", "不符待整改", "未开始" if not pr["missing_mode"] else "缺项")):
        yy = y + 8 + i * 50
        g.rounded_rectangle([x0, yy, x0 + 26, yy + 26], 6, fill=STATUS_RGB[s])
        g.text((x0 + 40, yy - 4), f"{s}  {pr['counts'][s]}", font=font(30), fill=(30, 41, 59))
    y += 230
    bar_w = W - 96
    g.rounded_rectangle([48, y, 48 + bar_w, y + 26], 13, fill=(226, 232, 240))
    xx = 48
    for s in ("已完成", "待确认", "不符待整改", "缺项"):
        w = bar_w * pr["counts"][s] / max(pr["total"], 1)
        if w > 0:
            g.rectangle([xx, y, xx + w, y + 26], fill=STATUS_RGB[s])
            xx += w
    y += 70
    g.text((48, y), "分施工队 / 区域", font=font(34, True), fill=(15, 23, 42))
    y += 60
    for gr in pr["groups"]:
        g.text((48, y), f"{gr['team']} · {gr['zone']}", font=font(28), fill=(30, 41, 59))
        g.text((W - 48, y), f"{gr['已完成']}/{gr['total']}  {gr['rate']:g}%", font=font(28), fill=(30, 41, 59), anchor="ra")
        g.rounded_rectangle([48, y + 42, W - 48, y + 54], 6, fill=(226, 232, 240))
        if gr["rate"] > 0:
            g.rounded_rectangle([48, y + 42, 48 + max(14, (W - 96) * gr["rate"] / 100), y + 54], 6, fill=(15, 118, 110))
        y += 74
    y += 20
    g.text((48, y), f"未完成点位（{len(problems)}）" if problems else "全部点位已完成", font=font(34, True), fill=(15, 23, 42))
    y += 60
    for x in problems[:18]:
        g.rounded_rectangle([48, y, 218, y + 44], 10, fill=STATUS_RGB[x["status"]])
        g.text((133, y + 22), x["status"], font=font(23 if len(x["status"]) > 3 else 25), fill=(255, 255, 255), anchor="mm")
        g.text((236, y + 4), f"{x['code']} {x['name']}  {x['team']}", font=font(27), fill=(30, 41, 59))
        reason = x["reason"][:30] + ("…" if len(x["reason"]) > 30 else "")
        g.text((236, y + 38), reason, font=font(20), fill=(100, 116, 139))
        y += 66
    if len(problems) > 18:
        g.text((48, y), f"……另有 {len(problems) - 18} 项，见进度表 Excel", font=font(24), fill=(100, 116, 139))
    g.text((W / 2, H - 50), "蜂鸟活动工作台 · 照片与进度仅限项目内部", font=font(22), fill=(148, 163, 184), anchor="mm")
    return img


@router.get("/api/site/{pid}/report.png")
def report_png(pid: str, request: Request, k: str = ""):
    p = _project(pid)
    _allow(request, p, k)
    buf = io.BytesIO()
    report_image(p).save(buf, "PNG", optimize=True)
    return Response(buf.getvalue(), media_type="image/png",
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{_q(p['name'] + '_施工日报.png')}"})


_ = cv2
