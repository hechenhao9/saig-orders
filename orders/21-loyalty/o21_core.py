"""#21 老顾客复购助手：入会/退订、积分、优惠券、到店提醒（只发给同意的渠道）。

All money in 分. Points rule comes from db.shop(): points_per_yuan (earn), points_value (how many points = 1 元).
Every state change for an order is idempotent per order id, so a retried or duplicated hook never double-counts.
"""
from __future__ import annotations

import json
import secrets
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "common"))
from shop import db  # noqa: E402

CHANNELS = db.CHANNELS  # ["店内消息", "短信", "微信服务通知"]
CHANNEL_TEXT = {
    "店内消息": "打开会员页时能看到：生日券、积分到账、偶尔的到店提醒。",
    "短信": "发到你留的手机号：只发生日券和到店提醒，每 7 天最多 1 条。",
    "微信服务通知": "通过微信服务通知发：只发生日券和到店提醒，每 7 天最多 1 条（需门店接通公众号）。",
}
REMIND_GAP_DAYS = 7
CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXY3456789"  # no 0/O, 1/I/L, 2/Z


class LoyaltyError(ValueError):
    pass


def now() -> float:
    return time.time()


def mask_phone(p: str) -> str:
    p = p or ""
    return p[:3] + "****" + p[-4:] if len(p) >= 7 else p


def rules() -> dict:
    s = db.shop()
    return {"points_per_yuan": int(s.get("points_per_yuan", 1)), "points_value": int(s.get("points_value", 100)),
            "birthday_coupon": int(s.get("birthday_coupon", 800)),
            "birthday_min_spend": int(s.get("birthday_min_spend", 2000)),
            "coupon_days": int(s.get("coupon_days", 30)), "birthday_days": int(s.get("birthday_days", 7))}


# ---------- join / consent / quit ----------

def _clean_consent(c: dict | None) -> dict:
    c = c or {}
    return {ch: int(bool(c.get(ch))) for ch in CHANNELS}


def join(nickname: str = "", birthday: str = "", phone: str = "", consent: dict | None = None) -> dict:
    consent = _clean_consent(consent)
    phone = "".join(ch for ch in (phone or "") if ch.isdigit())
    if consent["短信"] and len(phone) != 11:
        raise LoyaltyError("勾选了短信提醒，需要填 11 位手机号；不想留号码就别勾短信")
    if birthday:
        try:
            datetime.strptime("2000-" + birthday[-5:], "%Y-%m-%d")
            birthday = birthday[-5:]
        except ValueError:
            raise LoyaltyError("生日格式是 月-日，例如 03-08")
    nickname = (nickname or "").strip()[:12] or "会员"
    token = secrets.token_urlsafe(12)
    mid = db.x("""INSERT INTO members(nickname,phone,birthday,consent,token,points,status,join_ts)
                  VALUES(?,?,?,?,?,0,'会员',?)""", nickname, phone if consent["短信"] else "", birthday,
               json.dumps(consent, ensure_ascii=False), token, now())
    if consent["店内消息"]:
        send(db.member(mid), "店内消息", "欢迎",
             f"欢迎加入陶仙居会员。每消费 1 元积 {rules()['points_per_yuan']} 分，"
             f"{rules()['points_value']} 分抵 1 元；留了生日会在生日前收到生日券。")
    issue_birthday_coupons(member_id=mid)
    return db.member(mid)


def set_consent(token: str, channel: str, on: bool) -> dict:
    m = db.member_by_token(token)
    if not m or m["status"] != "会员":
        raise LoyaltyError("会员不存在或已退出")
    chans = CHANNELS if channel in ("all", "全部") else [channel]
    for ch in chans:
        if ch not in CHANNELS:
            raise LoyaltyError("没有这个提醒渠道")
        m["consent"][ch] = int(bool(on))
    phone = m["phone"] if m["consent"]["短信"] else ""
    db.x("UPDATE members SET consent=?, phone=? WHERE id=?", json.dumps(m["consent"], ensure_ascii=False), phone,
         m["id"])
    return db.member(m["id"])


def update_profile(token: str, nickname=None, birthday=None, phone=None) -> dict:
    m = db.member_by_token(token)
    if not m or m["status"] != "会员":
        raise LoyaltyError("会员不存在或已退出")
    if phone is not None:
        phone = "".join(ch for ch in phone if ch.isdigit())
        if phone and len(phone) != 11:
            raise LoyaltyError("手机号要 11 位")
    if birthday:
        try:
            datetime.strptime("2000-" + birthday[-5:], "%Y-%m-%d")
        except ValueError:
            raise LoyaltyError("生日格式是 月-日，例如 03-08")
    db.x("UPDATE members SET nickname=COALESCE(?,nickname), birthday=COALESCE(?,birthday), phone=COALESCE(?,phone) WHERE id=?",
         (nickname or None) and nickname[:12], (birthday or None) and birthday[-5:], phone, m["id"])
    return db.member(m["id"])


def quit_member(token: str) -> dict:
    """One tap: stop every message, delete phone/birthday/nickname, void unused coupons. Visits stay as anonymous
    counts so last month's repurchase numbers do not change retroactively."""
    m = db.member_by_token(token)
    if not m:
        raise LoyaltyError("会员不存在")
    if m["status"] != "会员":
        return {"ok": True, "already": True}
    with db.LOCK:
        c = db.conn()
        c.execute("""UPDATE members SET status='已退出', consent='{}', phone='', birthday='', nickname='已退出会员',
                     token=?, quit_ts=? WHERE id=?""", ("quit-" + secrets.token_urlsafe(12), now(), m["id"]))
        c.execute("UPDATE coupons SET status='已作废' WHERE member_id=? AND status='未使用'", (m["id"],))
        c.commit()
    return {"ok": True}


# ---------- messages (consent gate lives here and only here) ----------

def _deliver_external(m: dict, channel: str, content: str) -> tuple[str, str]:
    hook = (db.get("loyalty_webhook") or "").strip()
    if not hook:
        return "待接入", "未配置短信/微信发送接口，消息已记录，接通后可补发"
    try:
        req = urllib.request.Request(hook, data=json.dumps(
            {"channel": channel, "phone": m.get("phone", ""), "member_id": m["id"], "content": content},
            ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return ("已发送", "") if 200 <= r.status < 300 else ("发送失败", f"接口返回 {r.status}")
    except Exception as e:  # noqa: BLE001
        return "发送失败", str(e)[:120]


CHANNEL_CODE = {"店内消息": "inapp", "短信": "sms", "微信服务通知": "wechat", "all": "all"}
CODE_CHANNEL = {v: k for k, v in CHANNEL_CODE.items()}


def unsub_link(m: dict, channel: str) -> str:
    """Relative inside the member page; absolute (shop's public address) for SMS / WeChat."""
    path = f"/u/{m['token']}/{CHANNEL_CODE.get(channel, 'all')}"
    if channel == "店内消息":
        return path
    try:
        from shop.app import public_base
        return public_base() + path
    except Exception:  # noqa: BLE001
        return path


def send(m: dict, channel: str, kind: str, content: str, rate_limited: bool = False) -> dict:
    """Send one message. Refuses (and records why) unless the member is active and opted in to this channel."""
    status, reason = "已发送", ""
    if not m or m.get("status") != "会员":
        status, reason = "未发送", "已退出会员"
    elif channel not in CHANNELS:
        status, reason = "未发送", "未知渠道"
    elif not (m.get("consent") or {}).get(channel):
        status, reason = "未发送", "未同意此渠道"
    elif channel == "短信" and not m.get("phone"):
        status, reason = "未发送", "没有手机号"
    elif rate_limited:
        status, reason = "未发送", f"{REMIND_GAP_DAYS} 天内已提醒过"
    full = content
    if status == "已发送":
        full = f"{content}（不想再收：{unsub_link(m, channel)}）"
        if channel != "店内消息":
            status, reason = _deliver_external(m, channel, full)
    mid = db.x("INSERT INTO messages(member_id,channel,kind,content,status,reason,ts) VALUES(?,?,?,?,?,?,?)",
               m["id"] if m else None, channel, kind, full, status, reason, now())
    return {"id": mid, "status": status, "reason": reason}


def recently_reminded(member_id: int) -> bool:
    last = db.q1("""SELECT MAX(ts) t FROM messages WHERE member_id=? AND kind='到店提醒'
                    AND status IN ('已发送','待接入')""", member_id)["t"]
    return bool(last and now() - last < REMIND_GAP_DAYS * 86400)


def send_all_channels(m: dict, kind: str, content: str, rate_limited: bool = False) -> list[dict]:
    return [send(m, ch, kind, content, rate_limited) for ch in CHANNELS]


# ---------- coupons ----------

def _code() -> str:
    while True:
        c = "".join(secrets.choice(CODE_CHARS) for _ in range(6))
        if not db.q1("SELECT 1 FROM coupons WHERE code=?", c):
            return c


def issue_coupon(member_id: int, kind: str, value: int, min_spend: int = 0, days: int = 30,
                 issued_ts: float | None = None) -> dict:
    ts = issued_ts or now()
    cid = db.x("""INSERT INTO coupons(member_id,kind,value,min_spend,code,issued_ts,expires_ts,status)
                  VALUES(?,?,?,?,?,?,?,'未使用')""", member_id, kind, int(value), int(min_spend), _code(), ts,
               ts + days * 86400)
    return db.q1("SELECT * FROM coupons WHERE id=?", cid)


def expire_coupons() -> int:
    with db.LOCK:
        c = db.conn()
        n = c.execute("UPDATE coupons SET status='已过期' WHERE status='未使用' AND expires_ts<?", (now(),)).rowcount
        c.commit()
    return n


def _next_birthday(bday: str, today: date) -> date | None:
    try:
        mth, d = int(bday[:2]), int(bday[3:5])
    except (ValueError, TypeError):
        return None
    for y in (today.year, today.year + 1):
        try:
            nb = date(y, mth, d)
        except ValueError:  # 02-29 in a non-leap year
            nb = date(y, 3, 1)
        if nb >= today:
            return nb
    return None


def issue_birthday_coupons(today: date | None = None, member_id: int | None = None) -> list[dict]:
    """Issue one birthday coupon per member per year, `birthday_days` before the birthday; notify on consented
    channels only. Safe to run any number of times a day."""
    r = rules()
    today = today or date.today()
    out = []
    sql = "SELECT * FROM members WHERE status='会员' AND birthday!=''" + (" AND id=?" if member_id else "")
    for m in db.q(sql, *([member_id] if member_id else [])):
        nb = _next_birthday(m["birthday"], today)
        if not nb or (nb - today).days > r["birthday_days"]:
            continue
        if db.q1("SELECT 1 FROM coupons WHERE member_id=? AND kind='生日券' AND issued_ts>=?", m["id"],
                 now() - 300 * 86400):
            continue  # one birthday coupon a year
        days = (nb - today).days + r["coupon_days"]
        cp = issue_coupon(m["id"], "生日券", r["birthday_coupon"], r["birthday_min_spend"], days)
        mm = db.member(m["id"])
        txt = (f"{mm['nickname']}，{nb.month}月{nb.day}日生日快乐。送你一张 {db.yuan(cp['value'])} 元生日券"
               f"（满 {db.yuan(cp['min_spend'])} 元可用，券码 {cp['code']}，{_d(cp['expires_ts'])} 前有效），到店出示即可。")
        cp["sent"] = send_all_channels(mm, "生日券", txt)
        out.append(cp)
    return out


def _d(ts: float) -> str:
    t = time.localtime(ts)
    return f"{t.tm_mon}月{t.tm_mday}日"


def coupon_view(c: dict) -> dict:
    c = dict(c)
    if c["status"] == "未使用" and c["expires_ts"] < now():
        c["status"] = "已过期"
    c["value_yuan"] = db.yuan(c["value"])
    c["min_yuan"] = db.yuan(c["min_spend"])
    c["expires"] = time.strftime("%Y-%m-%d", time.localtime(c["expires_ts"]))
    return c


def lookup_coupon(code: str) -> dict:
    code = (code or "").strip().upper()
    c = db.q1("SELECT * FROM coupons WHERE code=?", code)
    if not c:
        raise LoyaltyError("券码不存在，请核对")
    v = coupon_view(c)
    m = db.member(c["member_id"]) or {}
    v["member"] = {"id": m.get("id"), "nickname": m.get("nickname"), "phone": mask_phone(m.get("phone", "")),
                   "status": m.get("status")}
    return v


def redeem_counter(code: str, spend: int, note: str = "") -> dict:
    """Owner redeems a coupon at the counter (no scan order). Atomic: a second tap on the same code fails."""
    v = lookup_coupon(code)
    if v["status"] != "未使用":
        raise LoyaltyError(f"这张券{v['status']}，不能再用")
    if spend < v["min_spend"]:
        raise LoyaltyError(f"消费 {db.yuan(spend)} 元，未满 {v['min_yuan']} 元，不能用这张券")
    if v["member"]["status"] != "会员":
        raise LoyaltyError("会员已退出，券已作废")
    with db.LOCK:
        c = db.conn()
        n = c.execute("UPDATE coupons SET status='已使用', used_ts=? WHERE id=? AND status='未使用' AND expires_ts>=?",
                      (now(), v["id"], now())).rowcount
        c.commit()
    if n != 1:
        raise LoyaltyError("这张券刚刚已被核销")
    return {**lookup_coupon(code), "pay": spend - v["value"]}


# ---------- hooks for #17 ordering ----------

def price_adjust(member: dict | None, coupon_code: str | None, use_points, subtotal: int) -> dict:
    """Quote the member discount for a cart. use_points: True = as many as allowed, int = that many points."""
    out = {"discount": 0, "coupon_id": None, "points_used": 0, "lines": []}
    if not member:
        if coupon_code or use_points:
            raise LoyaltyError("先加入会员才能用券和积分")
        return out
    m = db.member(member["id"]) if "id" in member else None
    if not m or m["status"] != "会员":
        raise LoyaltyError("会员已退出，不能用券和积分")
    remaining = int(subtotal)
    if coupon_code:
        c = db.q1("SELECT * FROM coupons WHERE code=?", coupon_code.strip().upper())
        if not c or c["member_id"] != m["id"]:
            raise LoyaltyError("这张券不是你的，或券码不对")
        cv = coupon_view(c)
        if cv["status"] != "未使用":
            raise LoyaltyError(f"这张券{cv['status']}")
        if remaining < c["min_spend"]:
            raise LoyaltyError(f"满 {db.yuan(c['min_spend'])} 元才能用这张券，还差 {db.yuan(c['min_spend'] - remaining)} 元")
        d = min(c["value"], remaining)
        remaining -= d
        out["discount"] += d
        out["coupon_id"] = c["id"]
        out["lines"].append(f"{c['kind']} -{db.yuan(d)} 元")
    if use_points:
        pv = rules()["points_value"]
        want = m["points"] if use_points is True else int(use_points)
        if want < 0 or want > m["points"]:
            raise LoyaltyError(f"积分不够，现有 {m['points']} 分")
        cents_per_point = 100 / pv          # 100 分(钱) per pv points
        usable = min(want, int(remaining // cents_per_point))
        usable -= usable % pv               # whole yuan only, easy to check at the counter
        if usable > 0:
            d = int(round(usable * cents_per_point))
            remaining -= d
            out["discount"] += d
            out["points_used"] = usable
            out["lines"].append(f"积分 {usable} 分抵 {db.yuan(d)} 元")
    return out


def _done(order_id: int, reason: str) -> bool:
    return bool(db.q1("SELECT 1 FROM points_log WHERE order_id=? AND reason=?", order_id, reason))


def on_order_created(o: dict) -> None:
    oid, mid = o.get("id"), o.get("member_id")
    if not oid or not mid:
        return
    m = db.member(mid)
    if not m or m["status"] != "会员":
        return
    ts = o.get("created_ts") or now()
    with db.LOCK:
        c = db.conn()
        if c.execute("SELECT 1 FROM points_log WHERE order_id=? AND reason IN ('消费积分','积分抵扣')", (oid,)).fetchone():
            return  # already applied
        if o.get("coupon_id"):
            n = c.execute("UPDATE coupons SET status='已使用', used_ts=?, order_id=? WHERE id=? AND member_id=? AND status='未使用'",
                          (ts, oid, o["coupon_id"], mid)).rowcount
            if n != 1:
                raise LoyaltyError("优惠券已被使用")
        used = int(o.get("points_used") or 0)
        if used:
            c.execute("UPDATE members SET points=points-? WHERE id=?", (used, mid))
            c.execute("INSERT INTO points_log VALUES(?,?,?,?,?)", (mid, -used, "积分抵扣", oid, ts))
        pay = o.get("pay") if o.get("pay") is not None else o.get("total", 0)
        earn = int(pay) // 100 * rules()["points_per_yuan"]
        c.execute("UPDATE members SET points=points+? WHERE id=?", (earn, mid))
        c.execute("INSERT INTO points_log VALUES(?,?,?,?,?)", (mid, earn, "消费积分", oid, ts))
        if not c.execute("SELECT 1 FROM visits WHERE order_id=?", (oid,)).fetchone():
            c.execute("INSERT INTO visits VALUES(?,?,?,?)", (mid, oid, ts, int(pay)))
        c.commit()


def on_order_cancelled(o: dict) -> None:
    oid, mid = o.get("id"), o.get("member_id")
    if not oid or not mid:
        return
    with db.LOCK:
        c = db.conn()
        applied = c.execute("SELECT reason, delta FROM points_log WHERE order_id=?", (oid,)).fetchall()
        reasons = {r[0] for r in applied}
        if "撤单退回" in reasons or not ({"消费积分", "积分抵扣"} & reasons):
            return
        net = sum(r[1] for r in applied)
        c.execute("UPDATE members SET points=points-? WHERE id=?", (net, mid))
        c.execute("INSERT INTO points_log VALUES(?,?,?,?,?)", (mid, -net, "撤单退回", oid, now()))
        c.execute("""UPDATE coupons SET status=CASE WHEN expires_ts<? THEN '已过期' ELSE '未使用' END, used_ts=NULL,
                     order_id=NULL WHERE order_id=? AND status='已使用'""", (now(), oid))
        c.execute("DELETE FROM visits WHERE order_id=?", (oid,))
        c.commit()


def register_hooks() -> None:
    db.HOOKS["price_adjust"] = price_adjust
    db.on("order_created", on_order_created)
    db.on("order_cancelled", on_order_cancelled)


# ---------- campaigns: 到店提醒 ----------

def lapsed_members(days: int, max_days: int = 90) -> list[dict]:
    """Active members whose last visit was `days`..`max_days` days ago."""
    t1, t0 = now() - days * 86400, now() - max_days * 86400
    return db.q("""SELECT m.*, MAX(v.ts) last_ts, COUNT(v.order_id) visits FROM members m JOIN visits v ON v.member_id=m.id
                   WHERE m.status='会员' GROUP BY m.id HAVING last_ts<? AND last_ts>=? ORDER BY last_ts DESC""", t1, t0)


def campaign_preview(days: int, channels: list[str]) -> dict:
    ms = lapsed_members(days)
    per = {}
    for ch in channels:
        ok = sum(1 for m in ms if json.loads(m["consent"] or "{}").get(ch) and (ch != "短信" or m["phone"]))
        per[ch] = {"will_send": ok, "blocked": len(ms) - ok}
    return {"targets": len(ms), "channels": per}


def run_campaign(days: int, channels: list[str], template: str) -> dict:
    ms = lapsed_members(days)
    res = {"targets": len(ms), "sent": 0, "pending": 0, "blocked": 0, "rate_limited": 0}
    for row in ms:
        m = db.member(row["id"])
        last = time.localtime(row["last_ts"])
        txt = template.replace("{昵称}", m["nickname"]).replace("{上次}", f"{last.tm_mon}月{last.tm_mday}日")
        limited = recently_reminded(m["id"])
        for ch in channels:
            r = send(m, ch, "到店提醒", txt, rate_limited=limited)
            if r["status"] == "已发送":
                res["sent"] += 1
            elif r["status"] == "待接入":
                res["pending"] += 1
            elif "天内" in r["reason"]:
                res["rate_limited"] += 1
            else:
                res["blocked"] += 1
    return res
