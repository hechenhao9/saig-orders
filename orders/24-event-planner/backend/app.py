"""#24 文化活动策划和报名助手 — local web app (http://127.0.0.1:8024/).

主办方控制台只对本机（127.0.0.1）开放管理密钥；手机经局域网只能打开报名页 /s/<活动号> 和自己的个人页。
"""
import csv
import io
import json
import os
import socket
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import Header, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response  # noqa: E402
from saig.server import make_app, run  # noqa: E402

from ep24 import notify, planner, render  # noqa: E402
from ep24.store import CONSENT_TEXT, Store, fmt, offset_label  # noqa: E402

PORT = 8024
DATA = Path(os.environ.get("SAIG24_DATA", HERE / "data"))
STORE = Store(os.environ.get("SAIG24_DB", DATA / "ep24.db"))
SCHED = notify.Scheduler(STORE, interval=float(os.environ.get("SAIG24_TICK", "15")))
app = make_app(HERE, "#24 文化活动策划和报名助手")
STATIC = HERE / "frontend"


# ------------------------------------------------------------------ helpers
def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # 不发包，只让系统选出局域网网卡地址
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def base_url() -> str:
    if os.environ.get("SAIG_PUBLIC_URL"):
        return os.environ["SAIG_PUBLIC_URL"].rstrip("/")
    host = os.environ.get("SAIG_HOST", "127.0.0.1")
    if host in ("0.0.0.0", "::"):
        return f"http://{lan_ip()}:{PORT}"
    return f"http://{host}:{PORT}"


notify.BASE_URL = base_url()


def lan_ready() -> bool:
    return bool(os.environ.get("SAIG_PUBLIC_URL")) or os.environ.get("SAIG_HOST", "127.0.0.1") not in ("127.0.0.1", "localhost")


def signup_url(eid: int) -> str:
    return f"{base_url()}/s/{eid}"


def ev_dir(eid: int) -> Path:
    d = DATA / f"ev{eid}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_local(req: Request) -> bool:
    return (req.client.host if req.client else "") in ("127.0.0.1", "::1", "localhost", "testclient")


def admin(eid: int, key: str | None) -> dict:
    """管理接口：必须带该活动自己的管理密钥。A 活动的密钥打不开 B 活动。"""
    e = STORE.event(eid)
    if not e:
        raise HTTPException(404, "活动不存在")
    if not key or key != e["admin_key"]:
        raise HTTPException(403, "管理密钥不对（每个活动的密钥只管这一个活动）")
    return e


def ensure_poster(e: dict, force: bool = False) -> dict:
    d = ev_dir(e["id"])
    url = signup_url(e["id"])
    meta_p = d / "poster.json"
    meta = json.loads(meta_p.read_text("utf-8")) if meta_p.exists() else {}
    if force or meta.get("url") != url or not (d / "poster.png").exists():
        render.poster(e["plan"], url, d / "poster.png", d / "poster_A4.pdf", d / "poster_A3.pdf", d / "poster_phone.png")
        meta = {"url": url, "ts": time.time()}
        meta_p.write_text(json.dumps(meta), "utf-8")
    return meta


def summary_stats(e: dict) -> dict:
    s = STORE.stats(e["id"])
    plan = dict(e["plan"])
    plan["_offset_labels"] = [offset_label(o) for o in e["offsets"]]
    s["suggestions"] = render.suggestions(s, plan)
    return s


def page(name: str) -> HTMLResponse:
    return HTMLResponse((STATIC / name).read_text("utf-8"), headers={"Cache-Control": "no-store"})


# ------------------------------------------------------------------ pages
@app.get("/s/{eid}")
def signup_page(eid: int):
    return page("signup.html")


@app.get("/me/{eid}/{token}")
def me_page(eid: int, token: str):
    return page("me.html")


@app.get("/c/{eid}/{token}")
def cancel_page(eid: int, token: str):
    return page("me.html")  # 一键取消链接：打开个人页并直接弹出取消确认


# ------------------------------------------------------------------ planning
@app.get("/api/info")
def info(request: Request):
    return {"base_url": base_url(), "lan_ready": lan_ready(), "local": is_local(request), "smtp": notify.smtp_config() is not None,
            "scheduler": {"interval": SCHED.interval, "last_run": fmt(SCHED.last_run, "%H:%M:%S") if SCHED.last_run else "", "runs": SCHED.runs},
            "defaults": planner.DEFAULTS, "consent": CONSENT_TEXT}


@app.post("/api/plan")
def make_plan(body: dict):
    try:
        plan = planner.generate(body)
    except (ValueError, TypeError) as ex:
        raise HTTPException(400, f"输入有误：{ex}")
    if body.get("ai", True):
        plan = ai_copy(plan)
    return plan


def ai_copy(plan: dict) -> dict:
    """大模型按主题重写四份宣传文案：时间、地点、名额、费用、史实出处只能用规则稿里的，极限词检查不过就保留规则稿。"""
    import json as _json
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
    from saig import llm
    if not llm.enabled():
        return plan
    base = {k: plan["copy"][k] for k in ("wechat_title", "wechat", "moments", "xhs_title", "xhs", "notice")}
    data = llm.chat_json([
        {"role": "system", "content": "你是武汉江岸区一家文化机构的活动运营。把下面按规则生成的活动宣传稿改写得更有吸引力、更有画面感，"
                                      "但时间、地点、名额、费用、报名方式、隐私说明、史实和出处标注必须原样保留，不得新增任何事实、数字、嘉宾或承诺；"
                                      "不用“最”“第一”“唯一”“顶级”等极限词。每份结尾保留“（AI 辅助生成）”或同义标注。"
                                      "xhs_title 不超过 20 字。按同样的键输出 JSON。"},
        {"role": "user", "content": _json.dumps(base, ensure_ascii=False)}], temperature=0.7, max_tokens=2000,
        order="24", purpose="活动宣传文案")
    if not isinstance(data, dict):
        return plan
    evidence = _json.dumps(base, ensure_ascii=False) + _json.dumps(plan["event"], ensure_ascii=False)
    used = []
    for k, v in base.items():
        nv = data.get(k)
        if not isinstance(nv, str) or not nv.strip() or planner.check_banned(nv) or not llm.numbers_supported(nv, evidence):
            continue
        nv = nv.strip()
        if k == "xhs_title":
            nv = nv[:20]
        elif "AI" not in nv:
            nv += "（AI 辅助生成）"
        plan["copy"][k] = nv
        used.append(k)
    plan["copy"]["check"] = {k: planner.check_banned(v) for k, v in plan["copy"].items() if k != "check"}
    plan["ai"] = {"model": llm.status()["model"], "rewritten": used}
    return plan


@app.post("/api/check")
def check(body: dict):
    return {"hits": planner.check_banned(str(body.get("text", "")))}


@app.post("/api/events")
def create_event(body: dict, request: Request):
    if not is_local(request):
        raise HTTPException(403, "只能在主办方电脑（本机）上创建活动")
    plan = body.get("plan") or planner.generate(body.get("input") or {})
    for k in ("wechat", "moments", "xhs", "notice"):  # 主办方手改过的文案也要过极限词检查
        if body.get("copy", {}).get(k):
            plan["copy"][k] = str(body["copy"][k])[:3000]
    plan["copy"]["check"] = {k: planner.check_banned(v) for k, v in plan["copy"].items() if isinstance(v, str)}
    bad = {k: v for k, v in plan["copy"]["check"].items() if v}
    if bad:
        raise HTTPException(400, "文案含广告法极限用语，请先修改：" + "、".join(sorted({h["word"] for v in bad.values() for h in v})))
    e = STORE.create_event(plan)
    ensure_poster(e)
    return {"id": e["id"], "admin_key": e["admin_key"], "signup_url": signup_url(e["id"])}


@app.get("/api/events")
def list_events(request: Request):
    local = is_local(request)
    out = []
    for e in STORE.events():
        p = e["plan"]["event"]
        row = {"id": e["id"], "title": e["title"], "date": p["date"], "start": p["start"], "status": e["status"], "capacity": e["capacity"],
               "confirmed": e["confirmed"], "waitlist": e["waitlist"], "checked_in": e["checked_in"]}
        if local:
            row["admin_key"] = e["admin_key"]
        out.append(row)
    return out


@app.get("/api/ev/{eid}")
def ev_admin(eid: int, x_admin_key: str = Header(None)):
    e = admin(eid, x_admin_key)
    meta = ensure_poster(e) if e["status"] != "purged" or (ev_dir(eid) / "poster.png").exists() else {}
    return {"id": eid, "plan": e["plan"], "status": e["status"], "capacity": e["capacity"], "offsets": e["offsets"],
            "offset_labels": [offset_label(o) for o in e["offsets"]], "purge_days": e["purge_days"],
            "start": fmt(e["start_ts"]), "end": fmt(e["end_ts"]), "purge_at": fmt(e["end_ts"] + e["purge_days"] * 86400),
            "purged_at": fmt(e["purged_ts"]), "counts": STORE.counts(eid), "signup_url": signup_url(eid), "poster_url": meta.get("url"),
            "next_due": fmt(STORE.next_due(eid)), "ended": time.time() > e["end_ts"]}


@app.post("/api/ev/{eid}/poster")
def regen_poster(eid: int, x_admin_key: str = Header(None)):
    e = admin(eid, x_admin_key)
    return ensure_poster(e, force=True)


FILES = {"poster.png": ("poster.png", "image/png"), "poster_phone.png": ("poster_phone.png", "image/png"),
         "poster_A4.pdf": ("poster_A4.pdf", "application/pdf"), "poster_A3.pdf": ("poster_A3.pdf", "application/pdf"),
         "plan.pdf": ("plan.pdf", "application/pdf"), "plan.md": ("plan.md", "text/markdown; charset=utf-8"),
         "budget.xlsx": ("budget.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
         "summary.png": ("summary.png", "image/png"), "summary.pdf": ("summary.pdf", "application/pdf")}


@app.get("/api/ev/{eid}/file/{name}")
def ev_file(eid: int, name: str, k: str = ""):
    """海报 / 策划案 / 预算 / 小结下载。文件本身不含个人信息；仍需管理密钥（放在 ?k= 里便于 <img> 和下载链接）。"""
    e = admin(eid, k)
    if name not in FILES:
        raise HTTPException(404)
    d = ev_dir(eid)
    fn, mime = FILES[name]
    if name.startswith("poster"):
        ensure_poster(e)
    elif name == "plan.pdf":
        render.plan_pdf(e["plan"], d / fn)
    elif name == "plan.md":
        (d / fn).write_text(planner.to_markdown(e["plan"]), "utf-8")
    elif name == "budget.xlsx":
        render.budget_xlsx(e["plan"], d / fn)
    elif name.startswith("summary"):
        render.summary_png(e, summary_stats(e), d / "summary.png", d / "summary.pdf")
    dl = {"poster.png": "海报", "poster_phone.png": "海报-手机版", "poster_A4.pdf": "海报-A4", "poster_A3.pdf": "海报-A3", "plan.pdf": "策划案",
          "plan.md": "策划案", "budget.xlsx": "预算表", "summary.png": "一页小结", "summary.pdf": "一页小结"}[name] + Path(fn).suffix
    from urllib.parse import quote
    return FileResponse(d / fn, media_type=mime, headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(dl)}", "Cache-Control": "no-store"})


@app.get("/api/ev/{eid}/regs")
def ev_regs(eid: int, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    rows = STORE.regs(eid)
    for r in rows:  # 控制台只看打码手机号
        r.pop("phone", None)
        r["email"] = (r["email"][:2] + "***@" + r["email"].split("@")[-1]) if r.get("email") else ""
        for k in ("created_ts", "cancelled_ts", "promoted_ts", "checkin_ts"):
            r[k] = fmt(r[k], "%m-%d %H:%M")
    return rows


@app.get("/api/ev/{eid}/export.csv")
def ev_export(eid: int, k: str = ""):
    """只导出本活动的签到名单（打码手机号）；没有跨活动导出接口；每次导出写审计日志。"""
    e = admin(eid, k)
    rows = STORE.export_rows(eid)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"仅限「{e['title']}」签到使用，活动后请销毁"])
    w.writerow(["签到码", "称呼", "手机（打码）", "状态", "候补位次", "协助需求", "签到时间"])
    st = {"confirmed": "正式", "waitlist": "候补", "cancelled": "已取消"}
    for r in rows:
        w.writerow([r["code"], r["name"], r["phone_masked"], st.get(r["status"], r["status"]), r.get("wait_pos", ""), r["needs"], fmt(r["checkin_ts"])])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=event{eid}_checkin_list.csv"})


@app.get("/api/ev/{eid}/outbox")
def ev_outbox(eid: int, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    rows = STORE.outbox(eid)
    for r in rows:
        r["due"] = fmt(r["due_ts"], "%m-%d %H:%M")
        r["sent"] = fmt(r["sent_ts"], "%m-%d %H:%M")
    return {"rows": rows, "smtp": notify.smtp_config() is not None,
            "scheduler": {"interval": SCHED.interval, "last_run": fmt(SCHED.last_run, "%H:%M:%S") if SCHED.last_run else "未运行", "runs": SCHED.runs}}


@app.post("/api/ev/{eid}/simulate")
def ev_simulate(eid: int, x_admin_key: str = Header(None)):
    """演示用：把时钟拨到“下一个待发时点”，把到点的通知全部发出（发件记录标注“模拟到点”）。"""
    admin(eid, x_admin_key)
    nd = STORE.next_due(eid)
    if nd is None:
        return {"ok": False, "msg": "没有待发的通知", "done": []}
    done = notify.dispatch(STORE, nd, eid, simulated=True)
    labels = sorted({o["label"] for o in done})
    return {"ok": True, "at": fmt(nd), "msg": f"已模拟到 {fmt(nd)}：处理 {len(done)} 条（{'、'.join(labels)}）",
            "done": [{"label": o["label"], "channel": o["channel"], "status": o["status"]} for o in done]}


@app.post("/api/ev/{eid}/dispatch")
def ev_dispatch(eid: int, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    done = notify.dispatch(STORE, time.time(), eid)
    return {"ok": True, "n": len(done)}


@app.post("/api/ev/{eid}/broadcast")
def ev_broadcast(eid: int, body: dict, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    subj, text = str(body.get("subject", "")).strip(), str(body.get("body", "")).strip()
    if not subj or not text:
        raise HTTPException(400, "请填写标题和内容")
    n = STORE.broadcast(eid, subj, text)
    notify.dispatch(STORE, time.time(), eid)
    return {"ok": True, "n": n}


@app.post("/api/ev/{eid}/close")
def ev_close(eid: int, body: dict, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    STORE.close(eid, bool(body.get("closed", True)))
    return {"ok": True}


@app.post("/api/ev/{eid}/checkin")
def ev_checkin(eid: int, body: dict, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    return STORE.checkin(eid, str(body.get("code", "")))


def decode_qr(cv2, img) -> str:
    """多策略解码：原图 → 灰度二值化 → 放大 2 倍；OpenCV 新版另试 Aruco 版检测器。摄像头画面模糊、光线差时更稳。"""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    big = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    detectors = [cv2.QRCodeDetector()]
    if hasattr(cv2, "QRCodeDetectorAruco"):
        detectors.append(cv2.QRCodeDetectorAruco())
    for det in detectors:
        for frame in (img, bw, big):
            try:
                txt, _pts, _ = det.detectAndDecode(frame)
            except cv2.error:
                continue
            if txt:
                return txt
    return ""


@app.post("/api/ev/{eid}/scan")
async def ev_scan(eid: int, request: Request, x_admin_key: str = Header(None)):
    """签到台摄像头的一帧（JPEG）→ 本机 OpenCV 解二维码 → 签到。不保存图像。"""
    admin(eid, x_admin_key)
    import cv2
    import numpy as np

    raw = await request.body()
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return {"ok": False, "found": False}
    txt = decode_qr(cv2, img)
    if not txt:
        return {"ok": False, "found": False}
    return {"found": True, "raw": txt, **STORE.checkin(eid, txt)}


@app.post("/api/ev/{eid}/walkin")
def ev_walkin(eid: int, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    r = STORE.walk_in_promote(eid)
    notify.dispatch(STORE, time.time(), eid)
    return r


@app.post("/api/ev/{eid}/cancel/{code}")
def ev_cancel_for(eid: int, code: str, x_admin_key: str = Header(None)):
    """主办方代为取消（报名者电话告知不来时）。"""
    admin(eid, x_admin_key)
    reg = next((r for r in STORE.regs(eid) if r["code"] == code.upper()), None)
    if not reg:
        raise HTTPException(404, "没有这个签到码")
    with STORE._c() as c:
        tok = c.execute("SELECT token FROM regs WHERE id=?", (reg["id"],)).fetchone()[0]
    try:
        r = STORE.cancel(eid, tok, actor="主办方（代取消）")
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    notify.dispatch(STORE, time.time(), eid)
    return r


@app.get("/api/ev/{eid}/summary")
def ev_summary(eid: int, x_admin_key: str = Header(None)):
    e = admin(eid, x_admin_key)
    return summary_stats(e)


@app.get("/api/ev/{eid}/audit")
def ev_audit(eid: int, x_admin_key: str = Header(None)):
    admin(eid, x_admin_key)
    rows = STORE.audit_log(eid)
    for r in rows:
        r["time"] = fmt(r["ts"], "%m-%d %H:%M:%S")
    return rows


@app.post("/api/ev/{eid}/purge")
def ev_purge(eid: int, body: dict, x_admin_key: str = Header(None)):
    e = admin(eid, x_admin_key)
    if str(body.get("confirm", "")).strip() != e["title"][:6]:
        raise HTTPException(400, f"请输入活动标题前 6 个字「{e['title'][:6]}」确认删除")
    s = summary_stats(e)  # 删除前先出一页小结（只含统计数字）
    render.summary_png(e, s, ev_dir(eid) / "summary.png", ev_dir(eid) / "summary.pdf")
    return STORE.purge(eid, "主办方", "手动删除")


# ------------------------------------------------------------------ public: signup & personal page
@app.get("/api/pub/{eid}")
def pub_event(eid: int):
    e = STORE.public_event(eid)
    if not e:
        raise HTTPException(404, "活动不存在")
    full = STORE.event(eid)
    e["sources"] = full["plan"].get("sources", [])
    e["aigc"] = full["plan"]["aigc"]
    return e


@app.post("/api/pub/{eid}/register")
def pub_register(eid: int, body: dict):
    try:
        r = STORE.register(eid, str(body.get("name", "")), str(body.get("phone", "")), str(body.get("email", "")),
                           str(body.get("needs", "")), bool(body.get("consent")))
    except KeyError as ex:
        raise HTTPException(404, str(ex))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    notify.dispatch(STORE, time.time(), eid)  # 报名确认 / 候补通知立刻进个人页
    return {"token": r["token"], "status": r["status"], "code": r["code"], "wait_pos": r["wait_pos"], "duplicate": r["duplicate"],
            "me": f"/me/{eid}/{r['token']}"}


def _me(eid: int, token: str) -> dict:
    try:
        return STORE.reg(eid, token)
    except KeyError as ex:
        raise HTTPException(404, str(ex))


@app.get("/api/me/{eid}/{token}")
def me(eid: int, token: str):
    d = _me(eid, token)
    e = STORE.public_event(eid)
    out = {k: d[k] for k in ("name", "code", "status", "wait_pos", "needs", "feedback_done")}
    out["phone"] = d["phone"][:3] + "****" + d["phone"][-4:]
    out["email"] = d["email"]
    out["checked_in"] = fmt(d["checkin_ts"], "%m-%d %H:%M")
    out["inbox"] = [{**m, "time": fmt(m["sent_ts"], "%m-%d %H:%M")} for m in d["inbox"]]
    out["upcoming"] = [{"label": u["label"], "time": fmt(u["due_ts"], "%m-%d %H:%M")} for u in d["upcoming"]]
    out["event"] = e
    out["feedback_open"] = d["status"] == "confirmed" and not d["feedback_done"] and (
        e["ended"] or any(m["kind"] == "feedback" for m in d["inbox"]))
    return out


@app.get("/api/me/{eid}/{token}/qr.png")
def me_qr(eid: int, token: str):
    d = _me(eid, token)
    if d["status"] == "cancelled":
        raise HTTPException(410)
    return Response(render.qr_png_bytes(f"SAIG24:{eid}:{d['code']}", 480), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/me/{eid}/{token}/event.ics")
def me_ics(eid: int, token: str):
    d = _me(eid, token)
    e = STORE.event(eid)
    return Response(notify.ics(e, d["code"]), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=event{eid}.ics"})


@app.post("/api/me/{eid}/{token}/read")
def me_read(eid: int, token: str):
    _me(eid, token)
    STORE.mark_read(eid, token)
    return {"ok": True}


@app.post("/api/me/{eid}/{token}/cancel")
def me_cancel(eid: int, token: str):
    _me(eid, token)
    try:
        r = STORE.cancel(eid, token)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    notify.dispatch(STORE, time.time(), eid)
    return r


@app.post("/api/me/{eid}/{token}/feedback")
def me_feedback(eid: int, token: str, body: dict):
    if not me(eid, token)["feedback_open"]:
        raise HTTPException(400, "活动结束后（或收到反馈邀请后）才能填写反馈")
    try:
        STORE.add_feedback(eid, token, int(body.get("rating", 0)), [str(t) for t in body.get("tags", [])], str(body.get("text", "")))
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    return {"ok": True}


@app.get("/api/qr.png")
def any_qr(text: str):
    return Response(render.qr_png_bytes(text[:300], 360), media_type="image/png")


if __name__ == "__main__":
    if os.environ.get("SAIG24_NO_SCHEDULER") != "1":
        SCHED.start()  # 后台定时器：到点发提醒、到期删除报名数据
    run(app, PORT)
