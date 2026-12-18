# 部分思路基于 37chengshan/saig-24-culture-event-planner engine/registration_db.py（MIT License，见 ../LICENSE-37chengshan-MIT.txt）改进：
# 增加名额 + 候补自动递补、个人页令牌与一键取消、发件箱（站内信 / 邮件 / 待发）、按时间点触发的提醒、
# 按活动隔离的数据访问、到期自动删除个人信息、手动删除与审计日志、匿名反馈。
"""#24 报名数据层（SQLite）。所有时间存 UTC 秒；活动时间按 Asia/Shanghai（UTC+8，无夏令时）解释。"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8), "Asia/Shanghai")  # 中国自 1991 年起不用夏令时；不依赖 tzdata，Windows 也可用
_LOCK = threading.RLock()
CODE_ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 去掉 0/O/1/I，现场念码不易错

CONSENT_TEXT = ("我同意主办方收集我填写的称呼、手机号、邮箱（选填）和协助需求，仅用于本次活动的报名确认、提醒、签到和活动后反馈；"
                "不用于其他活动或营销，不向第三方提供；活动结束后按期删除。")


def cst_ts(d: str, hm: str) -> float:
    """'2027-01-09', '14:00' (北京时间) → UTC 时间戳。"""
    return datetime.strptime(f"{d} {hm}", "%Y-%m-%d %H:%M").replace(tzinfo=CST).timestamp()


def fmt(ts: float | None, pattern: str = "%Y-%m-%d %H:%M") -> str:
    return datetime.fromtimestamp(ts, CST).strftime(pattern) if ts else ""


def offset_label(minutes: int) -> str:
    if minutes % 1440 == 0:
        return f"T-{minutes // 1440}天"
    if minutes % 60 == 0:
        return f"T-{minutes // 60}小时"
    return f"T-{minutes}分钟"


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._c() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, title TEXT, plan_json TEXT, start_ts REAL, end_ts REAL,
              capacity INTEGER, admin_key TEXT, purge_days INTEGER, offsets_json TEXT, status TEXT DEFAULT 'open',
              stats_json TEXT, created_ts REAL, purged_ts REAL);
            CREATE TABLE IF NOT EXISTS regs(id INTEGER PRIMARY KEY, event_id INTEGER, token TEXT UNIQUE, code TEXT, name TEXT,
              phone TEXT, email TEXT, needs TEXT, status TEXT, created_ts REAL, cancelled_ts REAL, promoted_ts REAL,
              checkin_ts REAL, consent_ts REAL, consent_hash TEXT, feedback_done INTEGER DEFAULT 0, UNIQUE(event_id, code));
            CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, event_id INTEGER, reg_id INTEGER, kind TEXT, label TEXT,
              channel TEXT, due_ts REAL, status TEXT, sent_ts REAL, subject TEXT, body TEXT, note TEXT, simulated INTEGER DEFAULT 0,
              read_ts REAL);
            CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY, event_id INTEGER, rating INTEGER, tags TEXT, text TEXT, ts REAL);
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, event_id INTEGER, ts REAL, actor TEXT, action TEXT, detail TEXT);
            CREATE INDEX IF NOT EXISTS ix_regs_ev ON regs(event_id);
            CREATE INDEX IF NOT EXISTS ix_out_due ON outbox(status, due_ts);
            """)

    def _c(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    # ------------------------------------------------------------ audit
    def audit(self, c, eid, actor, action, detail=""):
        c.execute("INSERT INTO audit(event_id, ts, actor, action, detail) VALUES (?,?,?,?,?)", (eid, time.time(), actor, action, detail))

    def audit_log(self, eid: int, limit: int = 200) -> list[dict]:
        with self._c() as c:
            return [dict(r) for r in c.execute("SELECT * FROM audit WHERE event_id=? ORDER BY id DESC LIMIT ?", (eid, limit))]

    # ------------------------------------------------------------ events
    def create_event(self, plan: dict) -> dict:
        p = plan["event"]
        with _LOCK, self._c() as c:
            cur = c.execute("INSERT INTO events(title, plan_json, start_ts, end_ts, capacity, admin_key, purge_days, offsets_json, created_ts)"
                            " VALUES (?,?,?,?,?,?,?,?,?)",
                            (p["title"], json.dumps(plan, ensure_ascii=False), cst_ts(p["date"], p["start"]),
                             cst_ts(p["date"], p["start"]) + p["minutes"] * 60, p["capacity"], secrets.token_urlsafe(12),
                             p["purge_days"], json.dumps(p["offsets"]), time.time()))
            eid = cur.lastrowid
            self.audit(c, eid, "主办方", "创建活动", p["title"])
        return self.event(eid)

    def update_plan(self, eid: int, plan: dict):
        with _LOCK, self._c() as c:
            c.execute("UPDATE events SET plan_json=? WHERE id=?", (json.dumps(plan, ensure_ascii=False), eid))

    def event(self, eid: int) -> dict | None:
        with self._c() as c:
            r = c.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        if not r:
            return None
        e = dict(r)
        e["plan"] = json.loads(e.pop("plan_json"))
        e["offsets"] = json.loads(e.pop("offsets_json"))
        e["stats"] = json.loads(e["stats_json"]) if e.get("stats_json") else None
        e.pop("stats_json", None)
        return e

    def events(self) -> list[dict]:
        with self._c() as c:
            rows = c.execute("SELECT id FROM events ORDER BY id DESC").fetchall()
        out = []
        for r in rows:
            e = self.event(r["id"])
            e.update(self.counts(e["id"]))
            out.append(e)
        return out

    def public_event(self, eid: int) -> dict | None:
        """报名页看到的活动信息：不含名单、不含管理密钥。"""
        e = self.event(eid)
        if not e:
            return None
        p = e["plan"]["event"]
        cnt = self.counts(eid)
        return {"id": eid, "title": p["title"], "theme": p["theme"], "date": p["date"], "weekday": e["plan"]["weekday"],
                "start": p["start"], "end": p["end"], "venue": p["venue"], "capacity": e["capacity"], "fee": p["fee"],
                "host": p["host"], "audience": p["audience"], "status": e["status"], "confirmed": cnt["confirmed"],
                "waitlist": cnt["waitlist"], "left": max(0, e["capacity"] - cnt["confirmed"]), "purge_days": e["purge_days"],
                "consent_text": CONSENT_TEXT, "ended": time.time() > e["end_ts"],
                "stops": [s["name"] for s in e["plan"].get("stops", [])]}

    def counts(self, eid: int) -> dict:
        with self._c() as c:
            rows = dict(c.execute("SELECT status, COUNT(*) FROM regs WHERE event_id=? GROUP BY status", (eid,)).fetchall())
            ci = c.execute("SELECT COUNT(*) FROM regs WHERE event_id=? AND checkin_ts IS NOT NULL", (eid,)).fetchone()[0]
        return {"confirmed": rows.get("confirmed", 0), "waitlist": rows.get("waitlist", 0), "cancelled": rows.get("cancelled", 0),
                "checked_in": ci}

    # ------------------------------------------------------------ registration
    def _new_code(self, c, eid):
        while True:
            code = "".join(secrets.choice(CODE_ALPHA) for _ in range(6))
            if not c.execute("SELECT 1 FROM regs WHERE event_id=? AND code=?", (eid, code)).fetchone():
                return code

    def register(self, eid: int, name: str, phone: str, email: str = "", needs: str = "", consent: bool = False,
                 now: float | None = None) -> dict:
        now = now or time.time()
        name, phone, email, needs = name.strip()[:20], "".join(ch for ch in phone if ch.isdigit())[:11], email.strip()[:80], needs.strip()[:60]
        if not consent:
            raise ValueError("请先阅读并勾选“报名信息仅用于本次活动”的同意说明")
        if not name:
            raise ValueError("请填写称呼")
        if len(phone) != 11 or not phone.startswith("1"):
            raise ValueError("请填写 11 位手机号")
        if email and ("@" not in email or "." not in email.split("@")[-1]):
            raise ValueError("邮箱格式不对")
        with _LOCK, self._c() as c:
            e = c.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            if not e:
                raise KeyError("活动不存在")
            if e["status"] != "open" or now > e["start_ts"]:
                raise ValueError("本活动已停止报名")
            dup = c.execute("SELECT token FROM regs WHERE event_id=? AND phone=? AND status!='cancelled'", (eid, phone)).fetchone()
            if dup:
                return {"token": dup["token"], "duplicate": True, **self._reg(c, eid, dup["token"])}
            n_conf = c.execute("SELECT COUNT(*) FROM regs WHERE event_id=? AND status='confirmed'", (eid,)).fetchone()[0]
            status = "confirmed" if n_conf < e["capacity"] else "waitlist"
            token, code = secrets.token_urlsafe(16), self._new_code(c, eid)
            cur = c.execute("INSERT INTO regs(event_id, token, code, name, phone, email, needs, status, created_ts, consent_ts, consent_hash)"
                            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (eid, token, code, name, phone, email, needs, status, now, now,
                             hashlib.sha256(CONSENT_TEXT.encode()).hexdigest()[:16]))
            rid = cur.lastrowid
            title = e["title"]
            if status == "confirmed":
                self._notify(c, eid, rid, "confirm", "报名成功", now, f"报名成功：{title}",
                             f"{name}，你已报名「{title}」，签到码 {code}。时间 {fmt(e['start_ts'])}。到场请出示个人页上的签到二维码。")
                self._schedule(c, e, rid, now)
            else:
                pos = self._wait_pos(c, eid, rid)
                self._notify(c, eid, rid, "waitlist", "进入候补", now, f"已进入候补：{title}",
                             f"{name}，「{title}」名额已满，你在候补第 {pos} 位。有人取消时系统会自动递补并通知你。")
            self.audit(c, eid, "报名者", "报名" if status == "confirmed" else "报名（候补）", f"签到码 {code}")
            return {"token": token, "duplicate": False, **self._reg(c, eid, token)}

    def _wait_pos(self, c, eid, rid) -> int:
        ids = [r[0] for r in c.execute("SELECT id FROM regs WHERE event_id=? AND status='waitlist' ORDER BY created_ts, id", (eid,))]
        return ids.index(rid) + 1 if rid in ids else 0

    def _notify(self, c, eid, rid, kind, label, due, subject, body):
        """一条通知 = 站内信 1 条 + （填了邮箱时）邮件 1 条，进发件箱等待发送。"""
        c.execute("INSERT INTO outbox(event_id, reg_id, kind, label, channel, due_ts, status, subject, body) VALUES (?,?,?,?,?,?,?,?,?)",
                  (eid, rid, kind, label, "站内信", due, "pending", subject, body))
        em = c.execute("SELECT email FROM regs WHERE id=?", (rid,)).fetchone()["email"]
        if em:
            c.execute("INSERT INTO outbox(event_id, reg_id, kind, label, channel, due_ts, status, subject, body) VALUES (?,?,?,?,?,?,?,?,?)",
                      (eid, rid, kind, label, "邮件", due, "pending", subject, body))

    def _schedule(self, c, e, rid, now):
        """为已确认的报名排提醒：每个偏移一条；报名时已过的时点不补发（记为跳过）；活动结束 1 小时后发反馈邀请。"""
        title, code = e["title"], c.execute("SELECT code FROM regs WHERE id=?", (rid,)).fetchone()["code"]
        plan = json.loads(e["plan_json"])["event"]
        for off in json.loads(e["offsets_json"]):
            due = e["start_ts"] - off * 60
            lab = offset_label(off)
            body = (f"「{title}」将于 {fmt(e['start_ts'])} 开始（{lab.replace('T-', '还有 ')}）。地点：{plan['venue']}。"
                    f"签到码 {code}。如不能参加，请在个人页点“取消报名”，名额会自动让给候补。")
            if due <= now:
                c.execute("INSERT INTO outbox(event_id, reg_id, kind, label, channel, due_ts, status, subject, body, note) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (e["id"], rid, "reminder", lab, "站内信", due, "skipped", f"{lab}提醒", body, "报名时已过此提醒时点，不补发"))
            else:
                self._notify(c, e["id"], rid, "reminder", f"{lab}提醒", due, f"{lab}提醒：{title}", body)
        self._notify(c, e["id"], rid, "feedback", "反馈邀请", e["end_ts"] + 3600, f"感谢参加：{title}",
                     f"「{title}」已结束，花 1 分钟在个人页给活动打个分吧（匿名统计）。")

    def _reg(self, c, eid, token) -> dict:
        r = c.execute("SELECT * FROM regs WHERE event_id=? AND token=?", (eid, token)).fetchone()
        if not r:
            raise KeyError("没有找到这条报名（或已被删除）")
        d = dict(r)
        d["wait_pos"] = self._wait_pos(c, eid, d["id"]) if d["status"] == "waitlist" else 0
        return d

    def reg(self, eid: int, token: str) -> dict:
        """按（活动, 令牌）取报名；令牌不属于该活动时一律视为不存在。"""
        with self._c() as c:
            d = self._reg(c, eid, token)
            d["inbox"] = [dict(x) for x in c.execute(
                "SELECT id, kind, label, subject, body, sent_ts, read_ts FROM outbox WHERE event_id=? AND reg_id=? AND channel='站内信'"
                " AND status='sent' ORDER BY sent_ts DESC, id DESC", (eid, d["id"]))]
            d["upcoming"] = [dict(x) for x in c.execute(
                "SELECT label, due_ts FROM outbox WHERE event_id=? AND reg_id=? AND channel='站内信' AND status='pending' ORDER BY due_ts",
                (eid, d["id"]))]
        return d

    def mark_read(self, eid: int, token: str):
        with _LOCK, self._c() as c:
            d = self._reg(c, eid, token)
            c.execute("UPDATE outbox SET read_ts=? WHERE reg_id=? AND event_id=? AND read_ts IS NULL AND status='sent'", (time.time(), d["id"], eid))

    def cancel(self, eid: int, token: str, now: float | None = None, actor: str = "报名者") -> dict:
        """取消报名；若取消的是已确认名额，自动把候补第 1 位转正并通知、排提醒。"""
        now = now or time.time()
        with _LOCK, self._c() as c:
            d = self._reg(c, eid, token)
            if d["status"] == "cancelled":
                return {"ok": True, "already": True, "promoted": None}
            e = c.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
            if now > e["start_ts"]:
                raise ValueError("活动已开始，不能在线取消")
            c.execute("UPDATE regs SET status='cancelled', cancelled_ts=? WHERE id=?", (now, d["id"]))
            c.execute("UPDATE outbox SET status='skipped', note='报名已取消' WHERE reg_id=? AND status IN ('pending')", (d["id"],))
            self._notify(c, eid, d["id"], "cancel", "取消确认", now, f"已取消：{e['title']}",
                         f"{d['name']}，你已取消「{e['title']}」的报名。之后不会再收到本活动的提醒。")
            self.audit(c, eid, actor, "取消报名", f"签到码 {d['code']}")
            promoted = None
            if d["status"] == "confirmed":
                w = c.execute("SELECT * FROM regs WHERE event_id=? AND status='waitlist' ORDER BY created_ts, id LIMIT 1", (eid,)).fetchone()
                if w:
                    c.execute("UPDATE regs SET status='confirmed', promoted_ts=? WHERE id=?", (now, w["id"]))
                    self._notify(c, eid, w["id"], "promote", "候补转正", now, f"候补转正：{e['title']}",
                                 f"{w['name']}，有人取消了报名，你已从候补转为正式名额！签到码 {w['code']}，时间 {fmt(e['start_ts'])}。"
                                 "如不能参加请在个人页取消，名额会继续让给下一位。")
                    self._schedule(c, e, w["id"], now)
                    self.audit(c, eid, "系统", "候补自动转正", f"签到码 {w['code']}")
                    promoted = w["code"]
            return {"ok": True, "already": False, "promoted": promoted}

    # ------------------------------------------------------------ organizer views
    def regs(self, eid: int) -> list[dict]:
        with self._c() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM regs WHERE event_id=? ORDER BY created_ts, id", (eid,))]
        w = 0
        for r in rows:
            if r["status"] == "waitlist":
                w += 1
                r["wait_pos"] = w
            r.pop("token", None)
            r["phone_masked"] = r["phone"][:3] + "****" + r["phone"][-4:] if r["phone"] else ""
        return rows

    def export_rows(self, eid: int, actor="主办方") -> list[dict]:
        rows = self.regs(eid)
        with _LOCK, self._c() as c:
            self.audit(c, eid, actor, "导出本活动名单 CSV", f"{len(rows)} 条")
        return rows

    def checkin(self, eid: int, code: str, now: float | None = None, actor: str = "签到员") -> dict:
        now = now or time.time()
        code = code.strip().upper()
        if code.startswith("SAIG24:"):  # 二维码内容：SAIG24:<活动号>:<签到码>
            parts = code.split(":")
            if len(parts) != 3 or parts[1] != str(eid):
                return {"ok": False, "msg": "这不是本活动的签到码"}
            code = parts[2]
        with _LOCK, self._c() as c:
            r = c.execute("SELECT * FROM regs WHERE event_id=? AND code=?", (eid, code)).fetchone()
            if not r:
                return {"ok": False, "msg": f"签到码 {code} 不存在"}
            base = {"code": code, "name": r["name"], "needs": r["needs"]}
            if r["status"] == "cancelled":
                return {"ok": False, "msg": "该报名已取消", **base}
            if r["status"] == "waitlist":
                return {"ok": False, "msg": f"该报名者仍在候补，请在名额有空缺时现场递补", **base}
            if r["checkin_ts"]:
                return {"ok": True, "already": True, "msg": f"已于 {fmt(r['checkin_ts'], '%H:%M')} 签到过", **base}
            c.execute("UPDATE regs SET checkin_ts=? WHERE id=?", (now, r["id"]))
            self.audit(c, eid, actor, "签到", f"签到码 {code}")
            return {"ok": True, "already": False, "msg": "签到成功", **base}

    def walk_in_promote(self, eid: int, now: float | None = None) -> dict:
        """活动开始后现场递补：把候补第 1 位转正（不再排提醒），用于“名额内有人未到”时。"""
        now = now or time.time()
        with _LOCK, self._c() as c:
            w = c.execute("SELECT * FROM regs WHERE event_id=? AND status='waitlist' ORDER BY created_ts, id LIMIT 1", (eid,)).fetchone()
            if not w:
                return {"ok": False, "msg": "没有候补"}
            c.execute("UPDATE regs SET status='confirmed', promoted_ts=? WHERE id=?", (now, w["id"]))
            e = c.execute("SELECT title FROM events WHERE id=?", (eid,)).fetchone()
            self._notify(c, eid, w["id"], "promote", "现场递补", now, f"现场递补：{e['title']}", f"{w['name']}，现场有空位，你已递补成功，请到签到台出示签到码 {w['code']}。")
            self.audit(c, eid, "签到员", "现场递补", f"签到码 {w['code']}")
            return {"ok": True, "code": w["code"], "name": w["name"]}

    def broadcast(self, eid: int, subject: str, body: str, now: float | None = None) -> int:
        """群发（如雨天改场）：发给所有已确认报名者。"""
        now = now or time.time()
        with _LOCK, self._c() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM regs WHERE event_id=? AND status='confirmed'", (eid,))]
            for rid in ids:
                self._notify(c, eid, rid, "broadcast", "群发通知", now, subject[:60], body[:500])
            self.audit(c, eid, "主办方", "群发通知", f"{subject[:30]}（{len(ids)} 人）")
        return len(ids)

    # ------------------------------------------------------------ outbox
    def outbox(self, eid: int, limit: int = 500) -> list[dict]:
        with self._c() as c:
            return [dict(r) for r in c.execute(
                "SELECT o.*, r.code, r.name FROM outbox o LEFT JOIN regs r ON r.id=o.reg_id WHERE o.event_id=? "
                "ORDER BY CASE o.status WHEN 'pending' THEN 1 ELSE 0 END, COALESCE(o.sent_ts, o.due_ts) DESC, o.id DESC LIMIT ?", (eid, limit))]

    def due(self, now: float, eid: int | None = None, include_queued: bool = False) -> list[dict]:
        sts = "('pending','queued')" if include_queued else "('pending')"
        q = f"SELECT o.*, r.email, r.token, r.status AS reg_status FROM outbox o JOIN regs r ON r.id=o.reg_id WHERE o.status IN {sts} AND o.due_ts<=?"
        args = [now]
        if eid is not None:
            q += " AND o.event_id=?"
            args.append(eid)
        with self._c() as c:
            return [dict(r) for r in c.execute(q + " ORDER BY o.due_ts, o.id", args)]

    def next_due(self, eid: int) -> float | None:
        with self._c() as c:
            r = c.execute("SELECT MIN(due_ts) FROM outbox WHERE event_id=? AND status='pending'", (eid,)).fetchone()
        return r[0]

    def set_out(self, oid: int, status: str, note: str = "", sent_ts: float | None = None, simulated: bool = False):
        with _LOCK, self._c() as c:
            c.execute("UPDATE outbox SET status=?, note=?, sent_ts=?, simulated=? WHERE id=?", (status, note, sent_ts, int(simulated), oid))

    # ------------------------------------------------------------ feedback
    def add_feedback(self, eid: int, token: str, rating: int, tags: list[str], text: str, now: float | None = None):
        now = now or time.time()
        if not 1 <= int(rating) <= 5:
            raise ValueError("评分为 1–5 分")
        with _LOCK, self._c() as c:
            d = self._reg(c, eid, token)
            if d["status"] != "confirmed":
                raise ValueError("只有正式报名者可以反馈")
            if d["feedback_done"]:
                raise ValueError("你已经提交过反馈，谢谢！")
            # 反馈与报名记录不关联（匿名），只在报名记录上标记“已反馈”防止重复
            c.execute("INSERT INTO feedback(event_id, rating, tags, text, ts) VALUES (?,?,?,?,?)",
                      (eid, int(rating), ",".join(t[:12] for t in tags[:6]), text.strip()[:200], now))
            c.execute("UPDATE regs SET feedback_done=1 WHERE id=?", (d["id"],))

    def feedback(self, eid: int) -> list[dict]:
        with self._c() as c:
            return [dict(r) for r in c.execute("SELECT rating, tags, text, ts FROM feedback WHERE event_id=? ORDER BY id", (eid,))]

    # ------------------------------------------------------------ stats / purge
    def stats(self, eid: int) -> dict:
        e = self.event(eid)
        if e["status"] == "purged" and e["stats"]:
            s = dict(e["stats"])
        else:
            with self._c() as c:
                regs = [dict(r) for r in c.execute("SELECT status, checkin_ts, promoted_ts, cancelled_ts, needs FROM regs WHERE event_id=?", (eid,))]
                ob = dict(c.execute("SELECT status, COUNT(*) FROM outbox WHERE event_id=? GROUP BY status", (eid,)).fetchall())
                ever_wait = c.execute("SELECT COUNT(*) FROM audit WHERE event_id=? AND action='报名（候补）'", (eid,)).fetchone()[0]
                walk_in = c.execute("SELECT COUNT(*) FROM audit WHERE event_id=? AND action='现场递补'", (eid,)).fetchone()[0]
            conf = [r for r in regs if r["status"] == "confirmed"]
            s = {"total_signups": len(regs), "confirmed": len(conf), "waitlist_now": sum(r["status"] == "waitlist" for r in regs),
                 "ever_waitlisted": ever_wait, "walk_in": walk_in, "promoted": sum(1 for r in regs if r["promoted_ts"]) - walk_in,
                 "cancelled": sum(r["status"] == "cancelled" for r in regs), "checked_in": sum(1 for r in conf if r["checkin_ts"]),
                 "needs": sum(1 for r in regs if r["needs"]), "msgs_sent": ob.get("sent", 0), "msgs_queued": ob.get("queued", 0),
                 "msgs_failed": ob.get("failed", 0), "msgs_pending": ob.get("pending", 0), "msgs_skipped": ob.get("skipped", 0)}
        fb = self.feedback(eid)
        s["capacity"] = e["capacity"]
        s["attendance_rate"] = round(s["checked_in"] / s["confirmed"] * 100, 1) if s["confirmed"] else 0.0
        s["feedback_n"] = len(fb)
        s["rating_avg"] = round(sum(f["rating"] for f in fb) / len(fb), 2) if fb else None
        s["rating_dist"] = [sum(1 for f in fb if f["rating"] == k) for k in range(1, 6)]
        tags: dict[str, int] = {}
        for f in fb:
            for t in filter(None, (f["tags"] or "").split(",")):
                tags[t] = tags.get(t, 0) + 1
        s["tags"] = sorted(tags.items(), key=lambda x: -x[1])
        s["comments"] = [f["text"] for f in fb if f["text"]][:8]
        s["purged"] = e["status"] == "purged"
        return s

    def purge(self, eid: int, actor: str = "主办方", reason: str = "手动删除") -> dict:
        """删除本活动全部报名个人信息与发件内容；先把统计数字存成快照（不含个人信息），匿名反馈保留。"""
        snap = self.stats(eid)
        keep = {k: snap[k] for k in ("total_signups", "confirmed", "waitlist_now", "ever_waitlisted", "walk_in", "promoted", "cancelled",
                                     "checked_in", "needs", "msgs_sent", "msgs_queued", "msgs_failed", "msgs_pending", "msgs_skipped")}
        with _LOCK, self._c() as c:
            n = c.execute("SELECT COUNT(*) FROM regs WHERE event_id=?", (eid,)).fetchone()[0]
            c.execute("DELETE FROM outbox WHERE event_id=?", (eid,))
            c.execute("DELETE FROM regs WHERE event_id=?", (eid,))
            c.execute("UPDATE events SET status='purged', stats_json=?, purged_ts=? WHERE id=?", (json.dumps(keep), time.time(), eid))
            self.audit(c, eid, actor, "删除本活动报名数据", f"{reason}：删除 {n} 条报名及其全部通知")
        with self._c() as c:
            c.execute("VACUUM")
        return {"ok": True, "deleted": n}

    def purge_expired(self, now: float | None = None) -> list[int]:
        now = now or time.time()
        with self._c() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM events WHERE status!='purged' AND end_ts + purge_days*86400 <= ?", (now,))]
        for eid in ids:
            self.purge(eid, "系统", "到期自动删除")
        return ids

    def close(self, eid: int, closed: bool = True):
        with _LOCK, self._c() as c:
            c.execute("UPDATE events SET status=? WHERE id=? AND status!='purged'", ("closed" if closed else "open", eid))
            self.audit(c, eid, "主办方", "停止报名" if closed else "重新开放报名")
