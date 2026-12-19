"""#21 老顾客复购助手 — routes mounted into the shared shop app (customer /m/member, owner /admin/members)."""
from __future__ import annotations

import csv
import io
import os
import sys
import threading
import time
from datetime import date
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import APIRouter, Depends, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, Response  # noqa: E402
from shop import db  # noqa: E402
from shop.app import owner, owner_page, public_base  # noqa: E402

import o21_core as core  # noqa: E402
import o21_stats as stats  # noqa: E402

router = APIRouter()
STATIC = HERE / "frontend"
core.register_hooks()


def _err(e: Exception):
    raise HTTPException(400, str(e))


def _member_public(m: dict) -> dict:
    core.expire_coupons()
    coupons = [core.coupon_view(c) for c in db.q("SELECT * FROM coupons WHERE member_id=? ORDER BY status='未使用' DESC, expires_ts", m["id"])]
    visits = db.q("""SELECT v.ts, v.amount, o.no FROM visits v LEFT JOIN orders o ON o.id=v.order_id
                     WHERE v.member_id=? ORDER BY v.ts DESC LIMIT 30""", m["id"])
    msgs = db.q("""SELECT kind, content, ts FROM messages WHERE member_id=? AND channel='店内消息' AND status='已发送'
                   ORDER BY ts DESC LIMIT 20""", m["id"])
    log = db.q("SELECT delta, reason, ts FROM points_log WHERE member_id=? ORDER BY ts DESC LIMIT 30", m["id"])
    r = core.rules()
    return {"id": m["id"], "nickname": m["nickname"], "birthday": m["birthday"], "phone": core.mask_phone(m["phone"]),
            "has_phone": bool(m["phone"]), "consent": m["consent"], "points": m["points"], "status": m["status"],
            "points_yuan": db.yuan(m["points"] // r["points_value"] * 100), "join_ts": m["join_ts"],
            "coupons": coupons, "visits": visits, "messages": msgs, "points_log": log, "rules": r,
            "visit_count": db.q1("SELECT COUNT(*) n FROM visits WHERE member_id=?", m["id"])["n"]}


# ---------------- customer side ----------------

@router.get("/m/member")
def member_page():
    return FileResponse(STATIC / "member.html", headers={"Cache-Control": "no-store"})


@router.get("/api/m/member/info")
def member_info():
    s = db.shop()
    return {"shop": s["name"], "channels": core.CHANNELS, "channel_text": core.CHANNEL_TEXT, "rules": core.rules()}


@router.post("/api/m/member/join")
def member_join(body: dict):
    try:
        m = core.join(body.get("nickname", ""), body.get("birthday", ""), body.get("phone", ""), body.get("consent"))
    except core.LoyaltyError as e:
        _err(e)
    return {"token": m["token"], "member": _member_public(m)}


def _by_token(token: str) -> dict:
    m = db.member_by_token(token or "")
    if not m or m["status"] != "会员":
        raise HTTPException(404, "没有找到会员（可能已退出）")
    return m


@router.get("/api/m/member")
def member_get(token: str):
    m = _by_token(token)
    core.issue_birthday_coupons(member_id=m["id"])
    return _member_public(db.member(m["id"]))


@router.post("/api/m/member/consent")
def member_consent(body: dict):
    try:
        m = core.set_consent(body.get("token", ""), body.get("channel", ""), bool(body.get("on")))
    except core.LoyaltyError as e:
        _err(e)
    return _member_public(m)


@router.post("/api/m/member/profile")
def member_profile(body: dict):
    try:
        m = core.update_profile(body.get("token", ""), body.get("nickname"), body.get("birthday"), body.get("phone"))
    except core.LoyaltyError as e:
        _err(e)
    return _member_public(m)


@router.post("/api/m/member/quit")
def member_quit(body: dict):
    try:
        return core.quit_member(body.get("token", ""))
    except core.LoyaltyError as e:
        _err(e)


UNSUB_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>退订</title><link rel="stylesheet" href="/shop/shop.css"><style>body{{display:flex;min-height:100vh;align-items:center;justify-content:center;font-size:18px}}.card{{width:min(420px,92vw);text-align:center}}button{{font-size:17px;padding:9px 18px;margin:6px}}</style></head>
<body><div class="card"><h2 style="justify-content:center">{title}</h2><p>{body}</p>{extra}<p class="note">{shop}</p></div>
<script src="/shop/shop.js"></script><script>
async function resub(){{await api('/api/m/member/consent',{{token:{tok!r},channel:{ch!r},on:true}});document.querySelector('.card').innerHTML='<h2>已重新订阅</h2><p>谢谢，以后照常收到提醒。</p>';}}
</script></body></html>"""


@router.get("/u/{token}/{channel}")
def unsubscribe(token: str, channel: str):
    """One-tap unsubscribe straight from the link inside any message. No login, no confirmation step."""
    shop = db.shop()["name"]
    m = db.member_by_token(token)
    if not m or m["status"] != "会员":
        return HTMLResponse(UNSUB_HTML.format(title="已经不会再收到消息", body="这个会员已退出，门店不会再给你发任何消息。",
                                              extra="", shop=shop, tok="", ch=""))
    ch = core.CODE_CHANNEL.get(channel, channel)
    ch = "all" if ch in ("all", "全部") else ch
    if ch != "all" and ch not in core.CHANNELS:
        raise HTTPException(404)
    core.set_consent(token, ch, False)
    label = "全部提醒" if ch == "all" else f"「{ch}」提醒"
    extra = (f'<button onclick="resub()">点错了，重新订阅</button>'
             f'<p><a href="/m/member">打开我的会员页</a></p>')
    return HTMLResponse(UNSUB_HTML.format(title="已退订", body=f"你已退订{label}，从现在起不会再收到。积分和优惠券照常保留。",
                                          extra=extra, shop=shop, tok=token, ch=ch))


# ---------------- owner side ----------------

@router.get("/admin/members")
def admin_page(request: Request):
    return owner_page(request, STATIC / "admin.html")


def _end(end: str | None) -> date | None:
    return date.fromisoformat(end) if end else None


@router.get("/api/admin/members/summary", dependencies=[Depends(owner)])
def summary(days: int = 30, end: str | None = None):
    core.expire_coupons()
    s = stats.summary(_end(end), max(7, min(days, 180)))
    s["join_url"] = public_base() + "/m/member"
    return s


@router.get("/api/admin/members/drill", dependencies=[Depends(owner)])
def drill(kind: str, days: int = 30, end: str | None = None):
    try:
        return stats.drill(kind, _end(end), max(7, min(days, 180)))
    except ValueError:
        raise HTTPException(400, "未知口径")


def _row(m: dict) -> dict:
    import json
    c = json.loads(m["consent"] or "{}")
    return {"id": m["id"], "nickname": m["nickname"], "phone": core.mask_phone(m["phone"]), "birthday": m["birthday"],
            "consent": c, "points": m["points"], "status": m["status"], "join_ts": m["join_ts"],
            "visits": m.get("visits", 0), "last_ts": m.get("last_ts"), "demo": m.get("demo", 0)}


def _list(qtext: str = "", status: str = "") -> list[dict]:
    sql = """SELECT m.*, COUNT(v.order_id) visits, MAX(v.ts) last_ts FROM members m LEFT JOIN visits v ON v.member_id=m.id
             WHERE 1=1"""
    args = []
    if qtext:
        sql += " AND (m.nickname LIKE ? OR m.phone LIKE ? OR CAST(m.id AS TEXT)=?)"
        args += [f"%{qtext}%", f"%{qtext}%", qtext]
    if status:
        sql += " AND m.status=?"
        args.append(status)
    sql += " GROUP BY m.id ORDER BY last_ts IS NULL, last_ts DESC"
    return [_row(m) for m in db.q(sql, *args)]


@router.get("/api/admin/members/list", dependencies=[Depends(owner)])
def member_list(q: str = "", status: str = "", limit: int = 200):
    rows = _list(q, status)
    return {"total": len(rows), "rows": rows[:limit]}


@router.get("/api/admin/members/detail/{mid}", dependencies=[Depends(owner)])
def member_detail(mid: int):
    m = db.member(mid)
    if not m:
        raise HTTPException(404)
    d = _member_public(m)
    d["all_messages"] = db.q("SELECT * FROM messages WHERE member_id=? ORDER BY ts DESC LIMIT 50", mid)
    return d


def _csv(name: str, header: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


def _t(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""


@router.get("/api/admin/members.csv", dependencies=[Depends(owner)])
def members_csv():
    rows = [[r["id"], r["nickname"], r["phone"], r["birthday"], r["status"], r["points"], r["visits"], _t(r["last_ts"]),
             _t(r["join_ts"])] + [("是" if r["consent"].get(ch) else "否") for ch in core.CHANNELS] for r in _list()]
    return _csv("会员名单.csv", ["编号", "昵称", "手机（已打码）", "生日", "状态", "积分", "到店次数", "最近到店", "入会时间"]
                + [f"同意{ch}" for ch in core.CHANNELS], rows)


@router.get("/api/admin/members/messages", dependencies=[Depends(owner)])
def messages(limit: int = 100, status: str = ""):
    sql = "SELECT g.*, m.nickname FROM messages g LEFT JOIN members m ON m.id=g.member_id"
    args = []
    if status:
        sql += " WHERE g.status=?"
        args.append(status)
    rows = db.q(sql + " ORDER BY g.id DESC LIMIT ?", *args, limit)
    agg = db.q("SELECT status, COUNT(*) n FROM messages GROUP BY status")
    return {"rows": rows, "by_status": {a["status"]: a["n"] for a in agg}}


@router.get("/api/admin/members/messages.csv", dependencies=[Depends(owner)])
def messages_csv():
    rows = [[r["id"], _t(r["ts"]), r["member_id"], r["nickname"], r["channel"], r["kind"], r["status"], r["reason"],
             r["content"]] for r in db.q("""SELECT g.*, m.nickname FROM messages g LEFT JOIN members m ON m.id=g.member_id
                                          ORDER BY g.id""")]
    return _csv("消息记录.csv", ["编号", "时间", "会员编号", "昵称", "渠道", "类型", "状态", "原因", "内容"], rows)


@router.get("/api/admin/coupons/{code}", dependencies=[Depends(owner)])
def coupon_lookup(code: str):
    try:
        return core.lookup_coupon(code)
    except core.LoyaltyError as e:
        raise HTTPException(404, str(e))


@router.post("/api/admin/coupons/redeem", dependencies=[Depends(owner)])
def coupon_redeem(body: dict):
    try:
        spend = int(round(float(body.get("spend", 0)) * 100))
        return core.redeem_counter(body.get("code", ""), spend)
    except (core.LoyaltyError, ValueError) as e:
        _err(e)


@router.post("/api/admin/members/{mid}/coupon", dependencies=[Depends(owner)])
def give_coupon(mid: int, body: dict):
    m = db.member(mid)
    if not m or m["status"] != "会员":
        raise HTTPException(404, "会员不存在或已退出")
    value = int(round(float(body.get("value", 5)) * 100))
    min_spend = int(round(float(body.get("min_spend", 0)) * 100))
    if not 0 < value <= 5000:
        raise HTTPException(400, "券面额要在 0–50 元之间")
    cp = core.issue_coupon(mid, body.get("kind") or "回馈券", value, min_spend, int(body.get("days", 30)))
    txt = f"{m['nickname']}，送你一张 {db.yuan(value)} 元{cp['kind']}（券码 {cp['code']}，{cp and time.strftime('%m月%d日', time.localtime(cp['expires_ts']))} 前有效）。"
    sent = core.send_all_channels(m, cp["kind"], txt)
    return {"coupon": core.coupon_view(cp), "sent": sent}


@router.post("/api/admin/members/campaign/preview", dependencies=[Depends(owner)])
def campaign_preview(body: dict):
    return core.campaign_preview(int(body.get("days", 30)), [c for c in body.get("channels", []) if c in core.CHANNELS])


@router.post("/api/admin/members/campaign/ai", dependencies=[Depends(owner)])
def campaign_ai(body: dict):
    """大模型写回店提醒：只写店里真实的菜和营业信息，保留 {昵称}{上次} 占位符，不送券不承诺优惠；店主改好再发。"""
    import sys as _s
    _s.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
    from saig import llm
    if not llm.enabled():
        raise HTTPException(400, "没有配置大模型（右下角 AI 面板里配置）")
    shop, menu = db.shop(), db.menu()
    facts = f"店名：{shop.get('name')}；营业：{shop.get('hours')}；菜：" + "、".join(m["name"] for m in menu[:10])
    days = int(body.get("days", 30))
    out = llm.chat([{"role": "system", "content": "你是小面馆店主，给很久没来的老顾客写一条回店提醒短信。必须包含占位符 {昵称} 和 {上次}"
                                                  "（会被替换成顾客昵称和上次到店日期）。只提店里真实有的菜，不送券、不承诺优惠，"
                                                  "不用“最”“第一”“正宗”“顶级”，不写功效。口吻像熟人，60 字以内，只输出短信正文。"},
                    {"role": "user", "content": f"{facts}。这批顾客超过 {days} 天没来了。" + str(body.get("hint", ""))[:60]}],
                   temperature=0.8, max_tokens=150, order="21", purpose="回店提醒")
    if not out:
        raise HTTPException(502, "大模型没有响应：" + llm.status()["last_error"][:100])
    out = out.strip().strip('"「」')
    if "{昵称}" not in out:
        out = "{昵称}，" + out
    bad = [w for w in ("最正宗", "第一", "最好", "顶级", "治疗", "养生") if w in out]
    return {"text": out[:120], "bad": bad, "model": llm.status()["model"]}


@router.post("/api/admin/members/campaign/send", dependencies=[Depends(owner)])
def campaign_send(body: dict):
    tpl = (body.get("template") or "").strip()
    if not tpl:
        raise HTTPException(400, "提醒内容不能为空")
    bad = [w for w in ("最正宗", "第一", "最好", "顶级", "治疗", "养生") if w in tpl]
    if bad:
        raise HTTPException(400, f"提醒内容里有不能用的词：{'、'.join(bad)}")
    chans = [c for c in body.get("channels", []) if c in core.CHANNELS]
    if not chans:
        raise HTTPException(400, "至少选一个渠道")
    return core.run_campaign(int(body.get("days", 30)), chans, tpl[:120])


@router.post("/api/admin/members/birthday/run", dependencies=[Depends(owner)])
def birthday_run():
    out = core.issue_birthday_coupons()
    return {"issued": len(out), "coupons": [core.coupon_view(c) for c in out]}


@router.get("/api/admin/members/settings", dependencies=[Depends(owner)])
def get_settings():
    return {**core.rules(), "webhook": db.get("loyalty_webhook") or ""}


@router.post("/api/admin/members/settings", dependencies=[Depends(owner)])
def put_settings(body: dict):
    cur = db.get("shop", {}) or {}
    for k in ("points_per_yuan", "points_value", "birthday_coupon", "birthday_min_spend", "coupon_days", "birthday_days"):
        if k in body:
            v = int(body[k])
            if v < 0 or v > 100000:
                raise HTTPException(400, f"{k} 数值不合理")
            cur[k] = v
    if cur.get("points_value", 100) <= 0:
        raise HTTPException(400, "多少积分抵 1 元必须大于 0")
    db.put("shop", cur)
    if "webhook" in body:
        w = str(body["webhook"]).strip()
        if w and not w.startswith(("http://", "https://")):
            raise HTTPException(400, "接口地址要以 http:// 或 https:// 开头")
        db.put("loyalty_webhook", w)
    return get_settings()


@router.get("/api/admin/members/join-qr.svg", dependencies=[Depends(owner)])
def join_qr():
    url = public_base() + "/m/member"
    try:
        import qrcode
        import qrcode.image.svg
        img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=12)
        buf = io.BytesIO()
        img.save(buf)
        return Response(buf.getvalue(), media_type="image/svg+xml")
    except ImportError:
        raise HTTPException(501, "缺少 qrcode 库：pip install qrcode")


# birthday coupons go out by themselves while the shop is running (hourly; idempotent)
def _birthday_loop():
    time.sleep(5)
    while True:
        try:
            core.expire_coupons()
            core.issue_birthday_coupons()
        except Exception as e:  # noqa: BLE001
            print("  [#21] 生日券任务出错：", e)
        time.sleep(3600)


if os.environ.get("SHOP_PORT") and not os.environ.get("SHOP_NO_TIMERS"):
    threading.Thread(target=_birthday_loop, daemon=True).start()
