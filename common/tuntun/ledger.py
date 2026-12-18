"""#13 担保结算沙盒：复式记账（每笔流水借贷相加为 0）+ 担保单状态机 + 上限 + 超时 + 一键对账。

只有虚拟积分；不接任何真实支付。单笔上限默认 50，最高也只能设到 50。
"""
from __future__ import annotations

import csv
import io
import time
import uuid
from datetime import datetime, timedelta, timezone

from .store import Store

BJ = timezone(timedelta(hours=8))
HARD_CAP = 50
OPENING = 100

STATES = {
    "FROZEN": "已冻结·等人接", "ASSIGNED": "已接单·履约中", "DELIVERED": "已送达·待确认",
    "RELEASED": "已放款", "REFUNDED": "已退回", "DISPUTED": "争议·人工处理", "SPLIT": "争议·按比例结算",
}
# (当前状态, 事件) -> 下一状态。状态图 SVG 和代码都从这一张表来。
TRANSITIONS = {
    ("START", "freeze"): "FROZEN",
    ("FROZEN", "assign"): "ASSIGNED",
    ("FROZEN", "accept_timeout"): "REFUNDED",
    ("FROZEN", "cancel"): "REFUNDED",
    ("ASSIGNED", "deliver"): "DELIVERED",
    ("ASSIGNED", "dispute"): "DISPUTED",
    ("ASSIGNED", "cancel_mutual"): "REFUNDED",
    ("DELIVERED", "confirm"): "RELEASED",
    ("DELIVERED", "confirm_timeout"): "RELEASED",
    ("DELIVERED", "dispute"): "DISPUTED",
    ("DISPUTED", "judge_release"): "RELEASED",
    ("DISPUTED", "judge_refund"): "REFUNDED",
    ("DISPUTED", "judge_split"): "SPLIT",
}
EVENT_CN = {"freeze": "下单冻结", "assign": "有人接单", "accept_timeout": "超时没人接·自动退回", "cancel": "发单人取消",
            "deliver": "送达", "dispute": "提出争议", "cancel_mutual": "双方同意取消", "confirm": "确认收到·放款",
            "confirm_timeout": "超时未确认·自动放款", "judge_release": "人工裁定放款", "judge_refund": "人工裁定退回",
            "judge_split": "人工裁定按比例"}
OPEN_STATES = {"FROZEN", "ASSIGNED", "DELIVERED", "DISPUTED"}


class LimitError(ValueError):
    pass


class Ledger:
    def __init__(self, store: Store):
        self.s = store
        cfg = self.s.get("ledger_cfg")
        if not cfg:
            self.s.put("ledger_cfg", {"per_txn": 50, "per_day": 100, "accept_timeout_min": 15, "confirm_timeout_min": 120})

    # ---------------------------------------------------------- 配置
    @property
    def cfg(self) -> dict:
        return self.s.get("ledger_cfg")

    def set_cfg(self, **kw):
        c = self.cfg
        for k, v in kw.items():
            if v is None:
                continue
            v = float(v)
            if k == "per_txn":
                if not 1 <= v <= HARD_CAP:
                    raise LimitError(f"单笔上限只能设在 1–{HARD_CAP} 积分之间")
            elif k == "per_day":
                if not 1 <= v <= 500:
                    raise LimitError("每日上限只能设在 1–500 积分之间")
            elif k in ("accept_timeout_min", "confirm_timeout_min"):
                if not 0.1 <= v <= 60 * 72:
                    raise LimitError("超时时间不合理")
            else:
                continue
            c[k] = v
        self.s.put("ledger_cfg", c)
        return c

    def limits_for(self, uid: str, user_limits: dict | None = None) -> tuple[float, float]:
        c = self.cfg
        per_txn = min(c["per_txn"], (user_limits or {}).get("per_txn", HARD_CAP), HARD_CAP)
        per_day = min(c["per_day"], (user_limits or {}).get("per_day", 10 ** 6))
        return per_txn, per_day

    # ---------------------------------------------------------- 记账
    def _post(self, db, kind: str, order_id: str, memo: str, legs: list[tuple[str, float]]):
        assert abs(sum(a for _, a in legs)) < 1e-9, "借贷不平"
        tid = "t_" + uuid.uuid4().hex[:10]
        now = time.time()
        day = datetime.fromtimestamp(now, BJ).strftime("%Y-%m-%d")
        db.execute("insert into txns values(?,?,?,?,?,?)", (tid, now, kind, order_id, memo, day))
        for acct, amt in legs:
            db.execute("insert into entries(txn_id,account,amount) values(?,?,?)", (tid, acct, round(amt, 2)))
        return tid

    def balance(self, account: str, db=None) -> float:
        r = (db or self.s.db).execute("select coalesce(sum(amount),0) from entries where account=?", (account,)).fetchone()[0]
        return round(r, 2)

    def wallet(self, uid: str) -> float:
        with self.s.lock:
            return self.balance(f"wallet:{uid}")

    def open_account(self, uid: str, amount: float = OPENING):
        with self.s.tx() as db:
            if db.execute("select 1 from entries where account=? limit 1", (f"wallet:{uid}",)).fetchone():
                return None
            return self._post(db, "open", "", f"开户赠送 {amount} 虚拟积分", [("issuer", -amount), (f"wallet:{uid}", amount)])

    def spent_today(self, uid: str, db) -> float:
        day = datetime.now(BJ).strftime("%Y-%m-%d")
        r = db.execute("""select coalesce(sum(e.amount),0) from entries e join txns t on t.id=e.txn_id
                          where e.account=? and t.day=? and t.kind in ('freeze','adjust')""", (f"wallet:{uid}", day)).fetchone()[0]
        back = db.execute("""select coalesce(sum(e.amount),0) from entries e join txns t on t.id=e.txn_id
                          where e.account=? and t.day=? and t.kind in ('refund')""", (f"wallet:{uid}", day)).fetchone()[0]
        return round(-r - back, 2)

    # ---------------------------------------------------------- 担保单
    def _move(self, db, oid: str, event: str, expect_version: int | None = None):
        row = db.execute("select * from escrow where order_id=?", (oid,)).fetchone()
        cur = row["state"] if row else "START"
        nxt = TRANSITIONS.get((cur, event))
        if not nxt:
            raise ValueError(f"担保单 {oid} 当前是「{STATES.get(cur, cur)}」，不能「{EVENT_CN.get(event, event)}」")
        if row and expect_version is not None and row["version"] != expect_version:
            raise ValueError(f"担保单已被别人改过（版本 {row['version']}≠{expect_version}），请刷新后重试")
        return row, nxt

    def _hist(self, db, oid, row, event, nxt, extra=""):
        import json
        h = json.loads(row["history"]) if row and row["history"] else []
        h.append({"ts": time.time(), "event": event, "to": nxt, "note": extra})
        db.execute("update escrow set state=?, version=version+1, updated=?, history=? where order_id=?",
                   (nxt, time.time(), json.dumps(h, ensure_ascii=False), oid))

    def freeze(self, oid: str, payer: str, amount: float, title: str = "", user_limits: dict | None = None) -> str:
        import json
        amount = round(float(amount), 2)
        per_txn, per_day = self.limits_for(payer, user_limits)
        if amount <= 0:
            raise LimitError("金额要大于 0")
        if amount > per_txn:
            raise LimitError(f"超过单笔上限 {per_txn:g} 积分")
        with self.s.tx() as db:
            self._move(db, oid, "freeze")
            if self.spent_today(payer, db) + amount > per_day:
                raise LimitError(f"超过每日上限 {per_day:g} 积分（今天已用 {self.spent_today(payer, db):g}）")
            if self.balance(f"wallet:{payer}", db) < amount:
                raise LimitError(f"余额不足（余额 {self.balance(f'wallet:{payer}', db):g}）")
            t = self._post(db, "freeze", oid, f"冻结跑腿费 {amount:g}", [(f"wallet:{payer}", -amount), (f"escrow:{oid}", amount)])
            now = time.time()
            db.execute("insert into escrow values(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (oid, payer, None, amount, "FROZEN", 1, now, now + self.cfg["accept_timeout_min"] * 60, None, now, title,
                        json.dumps([{"ts": now, "event": "freeze", "to": "FROZEN", "note": f"{amount:g} 积分"}], ensure_ascii=False)))
            return t

    def adjust(self, oid: str, new_amount: float, user_limits: dict | None = None) -> str | None:
        """成交前改价：多退少补（主人已确认）。"""
        with self.s.tx() as db:
            row = db.execute("select * from escrow where order_id=?", (oid,)).fetchone()
            if not row or row["state"] not in ("FROZEN",):
                raise ValueError("只有等人接单时才能改价")
            per_txn, per_day = self.limits_for(row["payer"], user_limits)
            new_amount = round(float(new_amount), 2)
            if new_amount > per_txn:
                raise LimitError(f"超过单笔上限 {per_txn:g} 积分")
            d = round(new_amount - row["amount"], 2)
            if d == 0:
                return None
            if d > 0:
                if self.spent_today(row["payer"], db) + d > per_day:
                    raise LimitError(f"超过每日上限 {per_day:g} 积分")
                if self.balance(f"wallet:{row['payer']}", db) < d:
                    raise LimitError("余额不足")
            t = self._post(db, "adjust" if d > 0 else "refund", oid, f"改价 {row['amount']:g}→{new_amount:g}",
                           [(f"wallet:{row['payer']}", -d), (f"escrow:{oid}", d)])
            db.execute("update escrow set amount=?, version=version+1, updated=? where order_id=?", (new_amount, time.time(), oid))
            return t

    def assign(self, oid: str, payee: str, expect_version: int | None = None):
        with self.s.tx() as db:
            row, nxt = self._move(db, oid, "assign", expect_version)
            db.execute("update escrow set payee=? where order_id=?", (payee, oid))
            self._hist(db, oid, row, "assign", nxt, payee)

    def deliver(self, oid: str, expect_version: int | None = None):
        with self.s.tx() as db:
            row, nxt = self._move(db, oid, "deliver", expect_version)
            db.execute("update escrow set delivered_at=? where order_id=?", (time.time(), oid))
            self._hist(db, oid, row, "deliver", nxt)

    def _settle(self, oid, event, to_payee: float | None, note="", expect_version=None):
        with self.s.tx() as db:
            row, nxt = self._move(db, oid, event, expect_version)
            bal = self.balance(f"escrow:{oid}", db)
            if to_payee is None:
                to_payee = bal if nxt == "RELEASED" else 0.0
            to_payee = round(min(max(to_payee, 0), bal), 2)
            back = round(bal - to_payee, 2)
            legs = [(f"escrow:{oid}", -bal)]
            if to_payee:
                legs.append((f"wallet:{row['payee']}", to_payee))
            if back:
                legs.append((f"wallet:{row['payer']}", back))
            kind = "release" if to_payee and not back else "refund" if back and not to_payee else "split"
            t = self._post(db, kind, oid, f"{EVENT_CN[event]}" + (f"：给接单人 {to_payee:g}，退发单人 {back:g}" if kind == "split" else ""), legs)
            self._hist(db, oid, row, event, nxt, note)
            return t

    def confirm(self, oid, expect_version=None):
        return self._settle(oid, "confirm", None, expect_version=expect_version)

    def cancel(self, oid, mutual=False):
        return self._settle(oid, "cancel_mutual" if mutual else "cancel", 0)

    def dispute(self, oid, reason: str):
        with self.s.tx() as db:
            row, nxt = self._move(db, oid, "dispute")
            self._hist(db, oid, row, "dispute", nxt, reason)

    def judge(self, oid, verdict: str, to_payee: float | None = None, note=""):
        ev = {"release": "judge_release", "refund": "judge_refund", "split": "judge_split"}[verdict]
        amt = None if verdict == "release" else 0 if verdict == "refund" else to_payee
        return self._settle(oid, ev, amt, note)

    def tick(self, now: float | None = None) -> list[tuple[str, str]]:
        """定时任务：超时没人接→退回；送达后超时未确认→放款。返回 [(order, event)]。"""
        now = now or time.time()
        done = []
        c = self.cfg
        for r in self.s.q("select order_id, accept_by from escrow where state='FROZEN' and accept_by<?", (now,)):
            try:
                self._settle(r["order_id"], "accept_timeout", 0, "自动")
                done.append((r["order_id"], "accept_timeout"))
            except ValueError:
                pass
        for r in self.s.q("select order_id from escrow where state='DELIVERED' and delivered_at<?", (now - c["confirm_timeout_min"] * 60,)):
            try:
                self._settle(r["order_id"], "confirm_timeout", None, "自动")
                done.append((r["order_id"], "confirm_timeout"))
            except ValueError:
                pass
        return done

    def extend_accept(self, oid: str, seconds: float):
        self.s.x("update escrow set accept_by=? where order_id=? and state='FROZEN'", (time.time() + seconds, oid))

    def order(self, oid: str) -> dict | None:
        import json
        r = self.s.q("select * from escrow where order_id=?", (oid,))
        if not r:
            return None
        d = dict(r[0])
        d["history"] = json.loads(d["history"] or "[]")
        d["escrow_balance"] = self.balance(f"escrow:{oid}")
        d["state_cn"] = STATES[d["state"]]
        return d

    def orders(self, limit=100) -> list[dict]:
        return [self.order(r[0]) for r in self.s.q("select order_id from escrow order by created desc limit ?", (limit,))]

    def entries(self, order_id: str | None = None, account: str | None = None, limit=500) -> list[dict]:
        sql = """select t.id txn, t.ts, t.kind, t.order_id, t.memo, e.account, e.amount from entries e join txns t on t.id=e.txn_id"""
        args: list = []
        conds = []
        if order_id:
            conds.append("t.order_id=?")
            args.append(order_id)
        if account:
            conds.append("e.account=?")
            args.append(account)
        if conds:
            sql += " where " + " and ".join(conds)
        sql += " order by t.ts desc, e.id limit ?"
        args.append(limit)
        return [dict(r) for r in self.s.q(sql, args)]

    # ---------------------------------------------------------- 对账
    def reconcile(self) -> dict:
        with self.s.lock:
            db = self.s.db
            checks = []
            bad = db.execute("select txn_id, round(sum(amount),2) s from entries group by txn_id having abs(s)>0.001").fetchall()
            n_tx = db.execute("select count(*) from txns").fetchone()[0]
            checks.append({"name": "每笔流水借贷相加为 0", "ok": not bad, "detail": f"{n_tx} 笔流水，不平 {len(bad)} 笔"})
            issued = -self.balance("issuer", db)
            held = db.execute("select coalesce(round(sum(amount),2),0) from entries where account!='issuer'").fetchone()[0]
            checks.append({"name": "钱包 + 担保 = 开户发放总额", "ok": abs(issued - held) < 0.001, "detail": f"发放 {issued:g}，钱包与担保合计 {held:g}"})
            neg = db.execute("select account, round(sum(amount),2) s from entries where account like 'wallet:%' group by account having s< -0.001").fetchall()
            checks.append({"name": "没有负余额", "ok": not neg, "detail": f"负余额账户 {len(neg)} 个"})
            mism = []
            for r in db.execute("select order_id, state, amount from escrow").fetchall():
                bal = self.balance(f"escrow:{r['order_id']}", db)
                want = r["amount"] if r["state"] in OPEN_STATES else 0
                if abs(bal - want) > 0.001:
                    mism.append(r["order_id"])
            n_o = db.execute("select count(*) from escrow").fetchone()[0]
            checks.append({"name": "担保余额与状态一致（未结=冻结额，已结=0）", "ok": not mism, "detail": f"{n_o} 单，不一致 {len(mism)} 单"})
            over = db.execute(f"select count(*) from escrow where amount>{HARD_CAP}").fetchone()[0]
            checks.append({"name": f"没有超过 {HARD_CAP} 积分的单笔", "ok": over == 0, "detail": f"超限 {over} 单"})
            return {"ok": all(c["ok"] for c in checks), "checks": checks, "issued": issued, "ts": time.time()}

    def csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["时间(北京)", "流水号", "类型", "担保单", "说明", "账户", "金额(积分)"])
        for r in reversed(self.entries(limit=100000)):
            w.writerow([datetime.fromtimestamp(r["ts"], BJ).strftime("%Y-%m-%d %H:%M:%S"), r["txn"], r["kind"], r["order_id"], r["memo"], r["account"], r["amount"]])
        return "\ufeff" + buf.getvalue()


def state_svg() -> str:
    """状态流转图：直接从 TRANSITIONS 生成，代码改了图就跟着变。"""
    pos = {"START": (70, 190), "FROZEN": (250, 190), "ASSIGNED": (480, 190), "DELIVERED": (710, 190), "RELEASED": (920, 70),
           "REFUNDED": (200, 380), "DISPUTED": (710, 380), "SPLIT": (920, 380)}
    col = {"RELEASED": "#1f9d55", "REFUNDED": "#8a6d00", "SPLIT": "#6b4bd8", "DISPUTED": "#d64545"}
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 440" font-family="sans-serif" font-size="13">',
             '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="#667"/></marker></defs>']
    seen: dict = {}
    total: dict = {}
    for (a, ev), b in TRANSITIONS.items():
        total[(a, b)] = total.get((a, b), 0) + 1
    for (a, ev), b in TRANSITIONS.items():
        (x1, y1), (x2, y2) = pos[a], pos[b]
        k = (a, b)
        off = seen.get(k, 0)
        seen[k] = off + 1
        dx, dy = x2 - x1, y2 - y1
        ln = max(1, (dx * dx + dy * dy) ** 0.5)
        sx, sy, ex, ey = x1 + dx / ln * 62, y1 + dy / ln * 26, x2 - dx / ln * 62, y2 - dy / ln * 26
        bend = 0 if total[k] == 1 else (-45 if off == 0 else 45)
        nx, ny = -dy / ln, dx / ln
        mx, my = (sx + ex) / 2 + nx * bend, (sy + ey) / 2 + ny * bend
        parts.append(f'<path d="M{sx:.0f},{sy:.0f} Q{mx:.0f},{my:.0f} {ex:.0f},{ey:.0f}" fill="none" stroke="#99a" stroke-width="1.4" marker-end="url(#ar)"/>')
        lx, ly = (sx + 2 * mx + ex) / 4, (sy + 2 * my + ey) / 4
        if not bend and abs(dy) > 20 and abs(dx) > 20:  # 斜线：标签放在靠起点 35% 处、线的右侧
            lx, ly = sx + (ex - sx) * 0.35 + 8, sy + (ey - sy) * 0.35
        side = nx * bend if bend else (1 if abs(dy) > abs(dx) else 0)
        anchor = "middle" if abs(side) < 1 or abs(dx) > abs(dy) else ("start" if side > 0 else "end")
        if not bend and abs(dy) > 20 and abs(dx) > 20:
            anchor = "start"
        lx += 6 if anchor == "start" else -6 if anchor == "end" else 0
        ly += (ny * bend * 0.25 if abs(dx) > abs(dy) else 0) - 4
        parts.append(f'<text x="{lx:.0f}" y="{ly:.0f}" text-anchor="{anchor}" fill="#445" font-size="12">{EVENT_CN[ev]}</text>')
    for s, (x, y) in pos.items():
        c = col.get(s, "#3d7bff")
        label = "开始" if s == "START" else STATES[s]
        parts.append(f'<rect x="{x - 60}" y="{y - 24}" width="120" height="48" rx="12" fill="white" stroke="{c}" stroke-width="2"/>')
        parts.append(f'<text x="{x}" y="{y - 3}" text-anchor="middle" font-weight="bold" fill="{c}">{s if s != "START" else ""}</text>')
        parts.append(f'<text x="{x}" y="{y + 14}" text-anchor="middle" fill="#334">{label}</text>')
    parts.append("</svg>")
    return "".join(parts)
