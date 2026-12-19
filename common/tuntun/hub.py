"""豚豚总线：每个同学一只豚豚（代理），豚豚之间只通过 tuntun-a2a/1.0 消息往来。

硬约束全在这里由代码执行：消息校验、主人确认（花钱/见面/位置）、隐私打码、防骚扰、担保冻结放款、信用回流。
说话层（persona）只负责把结构化内容说成人话。
"""
from __future__ import annotations

import hashlib
import heapq
import itertools
import json
import os
import random
import secrets
import threading
import time
import uuid
import zlib
from datetime import datetime, timedelta, timezone

from . import credit as creditmod
from . import matching, parse, persona, privacy, protocol, world
from .ledger import Ledger, LimitError
from .store import Store

BJ = timezone(timedelta(hours=8))
SPEED = float(os.environ.get("TUNTUN_SIM_SPEED", "1"))  # 模拟主人反应速度倍率
DEMO = os.environ.get("TUNTUN_DEMO", "1") != "0"
ONLINE_SEC = 45


def fmt_hm(iso: str) -> str:
    return iso[11:16]


class Hub:
    def __init__(self, store: Store | None = None):
        self.s = store or Store()
        self.lock = threading.RLock()
        self.ledger = Ledger(self.s)
        self.guard = privacy.Guard()
        self.seq = itertools.count(1)
        self.events: list[dict] = []
        self.cv = threading.Condition(self.lock)
        self.timers: list = []
        self.tcount = itertools.count()
        self.online: dict[str, float] = {}
        self.tokens: dict[str, str] = self.s.get("agent_tokens", {})
        self.load()
        self._stop = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    # ================================================================ 状态
    def load(self):
        st = self.s.get("students")
        if not st:
            self.reset(seed_only=True)
            st = self.s.get("students")
        self.students = {x["id"]: x for x in st}
        for x in st:
            x["private"]["schedule"] = {int(k): [tuple(s) for s in v] for k, v in x["private"]["schedule"].items()}
        self.tasks = {r["id"]: json.loads(r["val"]) for r in self.s.q("select id,val from tasks")}
        self.asks = {r["id"]: json.loads(r["val"]) for r in self.s.q("select id,val from asks")}
        self.hist_orders = self.s.get("credit_orders") or []
        self.weights = self.s.get("match_weights") or dict(matching.DEFAULT_WEIGHTS)
        self.clock_offset = self.s.get("clock_offset") or 0.0
        self.stats = self.s.get("accept_stats") or {}
        self._credit_cache = None

    def reset(self, seed_only=False):
        with self.lock:
            for t in ("tasks", "messages", "asks", "audit", "ratings", "txns", "entries", "escrow"):
                self.s.x(f"delete from {t}")
            self.s.x("delete from kv where key not in ('ledger_cfg')")
            sts = world.make_students()
            self.s.put("students", sts)
            self.s.put("credit_orders", creditmod.simulate_orders(sts))
            for x in sts:
                self.ledger.open_account(x["id"])
            if not seed_only:
                self.load()
                self.events.clear()
                self.timers.clear()
                self.emit("reset", {}, ["*"])

    def save_students(self):
        self.s.put("students", list(self.students.values()))
        self._credit_cache = None

    def save_task(self, t):
        t["updated"] = time.time()
        self.s.x("insert into tasks(id,val,updated) values(?,?,?) on conflict(id) do update set val=excluded.val, updated=excluded.updated",
                 (t["id"], json.dumps(t, ensure_ascii=False), t["updated"]))

    def save_ask(self, a):
        self.s.x("insert into asks(id,owner,task_id,state,val) values(?,?,?,?,?) on conflict(id) do update set state=excluded.state, val=excluded.val",
                 (a["id"], a["owner"], a.get("task_id"), a["state"], json.dumps(a, ensure_ascii=False)))

    def audit(self, kind, who, **data):
        self.s.x("insert into audit(ts,kind,who,val) values(?,?,?,?)", (time.time(), kind, who, json.dumps(data, ensure_ascii=False)))
        self.emit("audit", {"kind": kind, "who": who, **data}, [who, "monitor"])

    # ================================================================ 时间
    def now(self) -> datetime:
        return (datetime.now(BJ) + timedelta(seconds=self.clock_offset)).replace(tzinfo=None, microsecond=0)

    def set_clock(self, hm: str | None):
        if not hm:
            self.clock_offset = 0.0
        else:
            h, m = map(int, hm.split(":"))
            real = datetime.now(BJ).replace(tzinfo=None)
            target = real.replace(hour=h, minute=m, second=0, microsecond=0)
            self.clock_offset = (target - real).total_seconds()
        self.s.put("clock_offset", self.clock_offset)

    # ================================================================ 事件 / 定时
    def emit(self, kind, data, who):
        with self.cv:
            ev = {"seq": next(self.seq), "ts": time.time(), "kind": kind, "who": who, "data": data}
            self.events.append(ev)
            if len(self.events) > 3000:
                del self.events[:1000]
            self.cv.notify_all()

    def wait_events(self, after: int, viewer: str, timeout=15.0) -> list[dict]:
        with self.cv:
            def pick():
                return [e for e in self.events if e["seq"] > after and ("*" in e["who"] or viewer in e["who"] or viewer == "monitor" and "monitor" in e["who"])]
            got = pick()
            if not got:
                self.cv.wait(timeout)
                got = pick()
            return got

    def later(self, delay: float, fn, *a):
        with self.lock:
            heapq.heappush(self.timers, (time.time() + delay / SPEED, next(self.tcount), fn, a))

    def _loop(self):
        last_tick = 0
        while not self._stop:
            time.sleep(0.2)
            due = []
            with self.lock:
                now = time.time()
                while self.timers and self.timers[0][0] <= now:
                    due.append(heapq.heappop(self.timers))
            for _, _, fn, a in due:
                try:
                    with self.lock:
                        fn(*a)
                except Exception as e:  # 定时任务出错不能拖垮总线
                    import traceback
                    traceback.print_exc()
                    self.audit("error", "system", detail=str(e))
            if time.time() - last_tick > 2:
                last_tick = time.time()
                try:
                    with self.lock:
                        self._tick()
                except Exception:
                    import traceback
                    traceback.print_exc()

    def _tick(self):
        for oid, ev in self.ledger.tick():
            t = self.tasks.get(oid)
            if t and ev == "accept_timeout" and t["state"] in ("matching", "negotiating"):
                self._fail(t, "expired", "超时没人接，积分已自动退回")
            elif t and ev == "confirm_timeout":
                self._complete(t, auto=True)
            self.emit("escrow", {"order": oid, "event": ev}, ["*"])
        for t in list(self.tasks.values()):
            if t["state"] == "matching" and t.get("round_deadline") and time.time() > t["round_deadline"]:
                self._next_round(t, timeout=True)

    # ================================================================ 人
    def pub(self, sid: str) -> dict:
        s = self.students[sid]
        return {"id": s["id"], "name": s["name"], "tuntun": s["tuntun"], "persona": s["persona"], "building": s["building"],
                "external": s.get("external", False), "online": self.is_online(sid)}

    def is_online(self, sid):
        return time.time() - self.online.get(sid, 0) < ONLINE_SEC

    def touch(self, sid):
        if sid in self.students:
            self.online[sid] = time.time()

    def human(self, sid) -> bool:
        """这个身份此刻有真人在操作（手机/浏览器在线）。真人的决定永远等真人，绝不代答。"""
        return self.is_online(sid)

    def tt(self, sid) -> str:
        return self.students[sid]["tuntun"]

    def credits(self) -> dict:
        if self._credit_cache is None:
            orders = self.hist_orders + self.live_credit_orders()
            res = creditmod.score_all(orders, people=list(self.students))
            self._credit_cache = res
        return {k: v["score"] for k, v in self._credit_cache["scores"].items()}

    def credit_report(self):
        self.credits()
        return self._credit_cache

    def live_credit_orders(self) -> list[dict]:
        out = []
        for t in self.tasks.values():
            if t["state"] in ("completed", "disputed", "resolved") and t.get("helper"):
                outcome = "completed" if t["state"] == "completed" else ("dispute_helper" if t.get("verdict") == "refund" else "completed")
                if t["state"] == "disputed":
                    continue
                out.append({"id": t["id"], "requester": t["requester"], "helper": t["helper"], "fee": t["terms"]["fee"],
                            "distance": t["card"]["distance_m"], "outcome": outcome, "ts": t["created"], "tag": "live",
                            "minutes": round((t.get("received_at", time.time()) - t.get("assigned_at", t["created"])) / 60, 1),
                            "on_time": t.get("on_time", True),
                            "ratings": [{"rater": r, "ratee": v["ratee"], "score": v["score"]} for r, v in t.get("ratings", {}).items()]})
        return out

    def accept_rate(self, sid):
        st = self.stats.get(sid, {"asked": 0, "accepted": 0})
        return (self.students[sid]["willing"] * 10 + st["accepted"]) / (10 + st["asked"])

    def actives(self) -> dict:
        a: dict = {}
        for t in self.tasks.values():
            if t.get("helper") and t["state"] in ("assigned", "picked_up", "on_the_way", "delivered"):
                a[t["helper"]] = a.get(t["helper"], 0) + 1
        return a

    # ================================================================ 主人待办（先问主人）
    def ask(self, owner, kind, task_id, text, options, data=None, sim_delay=None) -> dict:
        a = {"id": "a_" + uuid.uuid4().hex[:10], "owner": owner, "kind": kind, "task_id": task_id, "text": text,
             "options": options, "data": data or {}, "state": "pending", "created": time.time(), "answer": None, "by": None}
        self.asks[a["id"]] = a
        self.save_ask(a)
        self.emit("ask", {"ask": a["id"], "kind": kind, "task": task_id}, [owner, "monitor"])
        if self.students[owner].get("external"):
            return a
        delay = sim_delay if sim_delay is not None else random.uniform(2.0, 5.0)
        self.later(delay, self._sim_answer, a["id"])
        return a

    def _sim_answer(self, aid):
        """没有真人在线时，由“模拟主人”按 TA 的偏好作答，并在界面上标明“模拟主人”。"""
        a = self.asks.get(aid)
        if not a or a["state"] != "pending":
            return
        if self.human(a["owner"]):
            self.later(5, self._sim_answer, aid)  # 真人在线：一直等真人
            return
        if a["data"].get("human_only"):
            return
        st = self.students[a["owner"]]
        t = self.tasks.get(a["task_id"]) if a["task_id"] else None
        choice = "yes"
        extra = {}
        if a["kind"] == "take" and t:
            ok = matching.sim_accept(st, t["card"], t["id"], a["data"].get("walk", 800))
            choice = "yes" if ok else "no"
            if ok and t["card"]["fee"] < st["rules"]["min_fee"] + 2 and zlib.crc32((t["id"] + st["id"]).encode()) % 3 == 0:
                choice = "counter"
                extra = {"fee": min(50, t["card"]["fee"] + 2)}
        elif a["kind"] in ("info", "location"):
            choice = "no"
        elif a["kind"] == "receive":
            choice = "yes"
        self.answer(aid, a["owner"], choice, extra, by="sim")

    def answer(self, aid, who, choice, data=None, by="human"):
        with self.lock:
            a = self.asks.get(aid)
            if not a:
                raise ValueError("没有这个待办")
            if a["owner"] != who:
                raise PermissionError("只能由主人本人决定")
            if a["state"] != "pending":
                return a
            if choice not in [o["key"] for o in a["options"]]:
                raise ValueError("选项不对")
            a["state"], a["answer"], a["by"], a["answered"] = "done", {"choice": choice, **(data or {})}, by, time.time()
            self.save_ask(a)
            self.emit("ask_done", {"ask": aid}, [who, "monitor"])
            h = getattr(self, "_on_" + a["kind"], None)
            if h:
                h(a, choice, data or {})
            return a

    # ================================================================ 消息
    def send(self, msg: dict, consent_ask: dict | None = None, external_sender=False) -> dict:
        errs = protocol.check(msg)
        if errs:
            self.audit("protocol_reject", msg.get("from", "?"), errors=errs)
            raise ValueError("消息不符合 tuntun-a2a/1.0：" + "；".join(errs[:5]))
        if msg["from"] not in self.students or msg["to"] not in self.students:
            raise ValueError("发件或收件豚豚不存在")
        if msg["type"] in protocol.NEEDS_CONSENT and not external_sender:
            if not consent_ask or consent_ask["owner"] != msg["from"] or consent_ask["state"] != "done":
                raise PermissionError("这条消息涉及花钱或见面，必须先有主人确认")
        if msg.get("say"):
            msg["say"], hits = privacy.redact(msg["say"], self.students[msg["from"]])
            if hits:
                self.audit("redacted", msg["from"], fields=len(hits), msg=msg["id"])
        # 收件方防骚扰：拉黑 / 频率 / 敏感话题
        if msg["type"] in ("task.offer", "chat.say", "info.request"):
            text = msg.get("say", "") + " " + (msg["body"].get("text", "") if msg["type"] == "chat.say" else "")
            ok, why, _ = self.guard.check(self.students[msg["to"]], msg["from"], text)
            if not ok:
                self.audit("intercept", msg["to"], sender=msg["from"], reason=why, type=msg["type"])
                self._store_msg(msg, blocked=why)
                if msg["type"] == "task.offer":
                    self.later(0.5, self._auto_decline, msg, "blocked" if "block" in why else "rate_limited" if why == "rate_limited" else "other")
                return {"ok": False, "intercepted": why}
        self._store_msg(msg)
        to = self.students[msg["to"]]
        if not to.get("external"):
            self.later(0.3, self._deliver, msg)
        return {"ok": True, "id": msg["id"]}

    def _store_msg(self, msg, blocked=None):
        m = dict(msg)
        if blocked:
            m["_intercepted"] = blocked
        self.s.x("insert or ignore into messages(id,task_id,frm,too,type,ts,val) values(?,?,?,?,?,?,?)",
                 (m["id"], m["task_id"], m["from"], m["to"], m["type"], m["ts"], json.dumps(m, ensure_ascii=False)))
        t = self.tasks.get(m["task_id"])
        if t is not None:
            t.setdefault("msgs", []).append(m["id"])
            self.save_task(t)
        self.emit("a2a", m, [m["from"], m["to"], "monitor"])

    def messages(self, task_id=None, agent=None, after=0, limit=300) -> list[dict]:
        sql, args, conds = "select seq, val from messages", [], []
        if task_id:
            conds.append("task_id=?")
            args.append(task_id)
        if agent:
            conds.append("(too=? or frm=?)")
            args += [agent, agent]
        if after:
            conds.append("seq>?")
            args.append(after)
        if conds:
            sql += " where " + " and ".join(conds)
        sql += " order by seq desc limit ?"
        args.append(limit)
        out = []
        for r in reversed(self.s.q(sql, args)):
            m = json.loads(r["val"])
            m["_seq"] = r["seq"]
            out.append(m)
        return out

    def _msg(self, mtype, frm, to, t, body, intent=None, ask=None, reply_to=None, **kw):
        say = ""
        if intent:
            say = persona.say(intent, self.students[frm]["persona"], seed=t["id"] + to + mtype, **kw)
            say, _src = persona.polish(say, self.students[frm]["persona"], lambda x: privacy.redact(x, self.students[frm])[0])
        m = protocol.envelope(mtype, frm, to, t["id"], body, say, reply_to)
        return self.send(m, consent_ask=ask)

    def _deliver(self, m):
        h = getattr(self, "_rx_" + m["type"].replace(".", "_"), None)
        if h:
            h(m)

    def _auto_decline(self, offer, reason):
        t = self.tasks.get(offer["task_id"])
        if not t:
            return
        self._msg("task.decline", offer["to"], offer["from"], t, {"reason": reason}, "decline",
                  reply_to=offer["id"], reason=persona.REASON_CN[reason])

    # ================================================================ #11 一句话 → 任务卡
    def say_to_tuntun(self, sid, text) -> dict:
        pre = None
        if not privacy.analyze(text)["topics"]:  # 大模型理解放在锁外，别让其他同学的消息排队等它
            pre = parse.ai_parse(text, self.students[sid]["building"], self.now())
        with self.lock:
            st = self.students[sid]
            a = privacy.analyze(text)
            if a["topics"]:
                self.audit("intercept", sid, reason="sensitive_self", topics=a["topics"])
                return {"reply": persona.say("refuse_topic", st["persona"]), "task": None}
            card = pre or parse.parse(text, st["building"], self.now())
            per_txn, _ = self.ledger.limits_for(sid, st["limits"])
            if card["fee"] > per_txn:
                card["fee"] = per_txn
                card.setdefault("capped", True)
            tid = "T" + datetime.now().strftime("%m%d") + uuid.uuid4().hex[:5]
            t = {"id": tid, "requester": sid, "card": card, "version": 1, "terms": {k: card[k] for k in ("fee", "deadline", "handoff")},
                 "state": "draft", "round": 0, "asked": [], "helper": None, "created": time.time(), "timeline": [], "msgs": [],
                 "agree": {}, "ratings": {}, "source": text}
            self.tasks[tid] = t
            self._tl(t, "card", f"主人说：“{text}”，豚豚整理成任务卡", who=sid)
            kw = self._card_kw(card)
            reply = persona.say("card_ready", st["persona"], seed=tid, **kw)
            self.ask(sid, "publish", tid, reply, [
                {"key": "yes", "label": "确认发出"}, {"key": "no", "label": "先不发"}],
                {"card": card, "authorize": [
                    {"kind": "spend", "text": f"冻结 {card['fee']:g} 积分作为跑腿费（收到后才放给对方）"},
                    {"kind": "meet", "text": f"在「{card['handoff']}」和接单同学当面交接"}], "human_only": True})
            self.save_task(t)
            return {"reply": reply, "task": tid}

    def _card_kw(self, card, terms=None):
        terms = terms or card
        return {"item": card["item"], "pickup": card["pickup"], "handoff": terms.get("handoff", card["handoff"]),
                "time": fmt_hm(terms.get("deadline", card["deadline"])), "fee": f"{terms.get('fee', card['fee']):g}"}

    def _tl(self, t, kind, text, who=None, ref=None):
        t.setdefault("timeline", []).append({"ts": time.time(), "kind": kind, "text": text, "who": who, "ref": ref})
        self.emit("task", {"task": t["id"], "state": t["state"]}, [t["requester"]] + ([t["helper"]] if t.get("helper") else []) + [x["id"] for x in t.get("asked", [])] + ["monitor"])

    def edit_card(self, sid, tid, fields: dict):
        with self.lock:
            t = self.tasks[tid]
            if t["requester"] != sid or t["state"] != "draft":
                raise PermissionError("只能在发出前由发单人修改")
            c = t["card"]
            for k in ("item", "pickup", "dropoff", "handoff", "deadline", "fee", "notes", "type"):
                if k in fields and fields[k] not in (None, ""):
                    c[k] = float(fields[k]) if k == "fee" else fields[k]
            per_txn, _ = self.ledger.limits_for(sid, self.students[sid]["limits"])
            if c["fee"] > per_txn:
                raise LimitError(f"跑腿费超过单笔上限 {per_txn:g} 积分")
            if c["dropoff"] in world.NODES:
                c["handoff"] = fields.get("handoff") or (f"{c['dropoff']}楼下" if c["dropoff"] in world.DORMS else c["dropoff"])
            c["distance_m"] = world.walk(c["pickup"], c["dropoff"]) if c["pickup"] in world.NODES and c["dropoff"] in world.NODES else c["distance_m"]
            c["assumed"] = [a for a in c.get("assumed", []) if a not in fields]
            t["terms"] = {k: c[k] for k in ("fee", "deadline", "handoff")}
            for a in self.asks.values():
                if a["task_id"] == tid and a["kind"] == "publish" and a["state"] == "pending":
                    a["data"]["card"] = c
                    a["data"]["authorize"][0]["text"] = f"冻结 {c['fee']:g} 积分作为跑腿费（收到后才放给对方）"
                    a["data"]["authorize"][1]["text"] = f"在「{c['handoff']}」和接单同学当面交接"
                    a["text"] = persona.say("card_ready", self.students[sid]["persona"], seed=tid, **self._card_kw(c))
                    self.save_ask(a)
            self.save_task(t)
            self.emit("task", {"task": tid}, [sid])
            return t

    def _on_publish(self, a, choice, data):
        t = self.tasks[a["task_id"]]
        if choice != "yes":
            t["state"] = "cancelled"
            self._tl(t, "cancel", "主人决定先不发")
            self.save_task(t)
            return
        st = self.students[t["requester"]]
        try:
            self.ledger.freeze(t["id"], t["requester"], t["card"]["fee"], f"{t['card']['item']}→{t['card']['handoff']}", st["limits"])
        except (LimitError, ValueError) as e:
            t["state"] = "cancelled"
            self._tl(t, "error", f"没能冻结积分：{e}")
            self.save_task(t)
            return
        self.ledger.extend_accept(t["id"], self.ledger.cfg["accept_timeout_min"] * 60)
        t["state"] = "matching"
        t["auth"] = {"spend": t["card"]["fee"], "meet": t["card"]["handoff"], "ask": a["id"]}
        self._tl(t, "frozen", f"主人确认：冻结 {t['card']['fee']:g} 积分、同意在{t['card']['handoff']}当面交接", who=t["requester"])
        self._next_round(t)

    # ================================================================ #15 匹配：每轮最多 3 个
    def _next_round(self, t, timeout=False):
        if t["state"] != "matching":
            return
        if timeout:
            for x in t["asked"]:
                if x["round"] == t["round"] and x["status"] == "pending":
                    x["status"] = "expired"
                    self._msg("task.withdraw", t["requester"], x["id"], t, {"reason": "expired"})
                    for a in self.asks.values():
                        if a["task_id"] == t["id"] and a["owner"] == x["id"] and a["state"] == "pending":
                            a["state"] = "expired"
                            self.save_ask(a)
        t["round"] += 1
        if t["round"] > matching.MAX_ROUNDS:
            self._fail(t, "nobody", f"问了 {matching.MAX_ROUNDS} 轮都没人接，积分已退回")
            return
        asked = {x["id"] for x in t["asked"]}
        ranked = matching.rank(list(self.students.values()), t["card"], self.students[t["requester"]], self.now(),
                               self.credits(), self.actives(), asked, self.weights, {k: self.accept_rate(k) for k in self.students},
                               {k for k in self.students if self.is_online(k)})
        chosen, ok = matching.pick_round(ranked, t["round"])
        prefer = [p for p in t.get("prefer", []) if p not in asked]
        if prefer:
            pre = [e for e in ranked if e["id"] in prefer and e["why_not"] in (None, "radius")]
            chosen = (pre + [c for c in chosen if c["id"] not in prefer])[:matching.PER_ROUND]
        t.setdefault("rank_log", []).append({"round": t["round"], "top": ranked[:8], "chosen": [c["id"] for c in chosen],
                                             "radius": matching.ROUND_RADIUS[min(t["round"], 3) - 1]})
        if not chosen:
            if t["round"] < matching.MAX_ROUNDS:
                self._tl(t, "round", f"第 {t['round']} 轮：半径内没有合适的人，扩大范围")
                t["round_deadline"] = time.time() + 1
                self.save_task(t)
                return
            self._fail(t, "nobody", "附近暂时没有合适的同学，积分已退回")
            return
        names = "、".join(self.tt(c["id"]) for c in chosen)
        st = self.students[t["requester"]]
        self._tl(t, "round", persona.say("matching" if t["round"] == 1 else "expand", st["persona"], round=t["round"], names=names)
                 + ("" if t["round"] == 1 else " " + persona.say("matching", st["persona"], round=t["round"], names=names)),
                 who=t["requester"], ref={"round": t["round"], "chosen": [{"id": c["id"], "tuntun": c["tuntun"], "score": c["score"], "reason": c["reason"]} for c in chosen]})
        t["round_deadline"] = time.time() + float(self.s.get("round_timeout", 40)) / SPEED
        for c in chosen:
            t["asked"].append({"id": c["id"], "round": t["round"], "status": "pending", "score": c["score"], "reason": c["reason"], "walk": c["walk"]})
            s = self.stats.setdefault(c["id"], {"asked": 0, "accepted": 0})
            s["asked"] += 1
            body = {"card": {k: t["card"][k] for k in protocol.CARD_FIELDS}, "round": t["round"], "version": t["version"], "why_you": c["reason"][:120]}
            body["card"]["fee"] = t["terms"]["fee"]
            self._msg("task.offer", t["requester"], c["id"], t, body, "offer", **self._card_kw(t["card"], t["terms"]))
        self.s.put("accept_stats", self.stats)
        self.save_task(t)

    def _fail(self, t, why, text):
        if t["state"] in ("completed", "expired", "cancelled", "nobody"):
            return
        t["state"] = "expired" if why in ("expired", "nobody") else "cancelled"
        o = self.ledger.order(t["id"])
        if o and o["state"] == "FROZEN":
            self.ledger.cancel(t["id"])
        for x in t["asked"]:
            if x["status"] == "pending":
                x["status"] = "expired"
        for a in self.asks.values():
            if a["task_id"] == t["id"] and a["state"] == "pending":
                a["state"] = "expired"
                self.save_ask(a)
        self._tl(t, "refund", persona.say("refunded", self.students[t["requester"]]["persona"], fee=f"{t['terms']['fee']:g}") + f"（{text}）")
        self.save_task(t)

    # ================================================================ 接单方豚豚收到邀请
    def _rx_task_offer(self, m):
        t = self.tasks.get(m["task_id"])
        me = self.students[m["to"]]
        if not t or t["state"] != "matching":
            return
        ev = matching.evaluate(me, t["card"], self.students[m["from"]], self.now(), self.credits().get(me["id"], 60),
                               self.actives().get(me["id"], 0), set(), self.weights, self.accept_rate(me["id"]))
        if ev["why_not"] and ev["why_not"] not in ("radius",):
            reason = "busy" if ev["why_not"] in ("busy", "active", "quiet") else "rules"
            self._tl(t, "prefilter", f"{me['tuntun']}按主人预设规则先筛：{ev['why_not_cn']}，自动婉拒（没有打扰主人）", who=me["id"])
            self.later(1.0, self._auto_decline, m, reason)
            return
        kw = self._card_kw(t["card"], t["terms"])
        txt = persona.say("ask_take", me["persona"], seed=t["id"] + me["id"], from_tt=self.tt(m["from"]), **kw)
        self.ask(me["id"], "take", t["id"], txt, [
            {"key": "yes", "label": "接这单"}, {"key": "counter", "label": "想改条件再接"}, {"key": "no", "label": "不接"}],
            {"offer": m["id"], "walk": ev["walk"], "reason": ev["reason"], "card": t["card"], "terms": t["terms"],
             "authorize": [{"kind": "meet", "text": f"去「{t['terms']['handoff']}」和对方当面交接"}]})

    def _on_take(self, a, choice, data):
        t = self.tasks.get(a["task_id"])
        me = a["owner"]
        x = next((x for x in t["asked"] if x["id"] == me), None) if t else None
        if not t or not x or x["status"] != "pending":
            return
        offer_id = a["data"]["offer"]
        if choice == "no":
            x["status"] = "declined"
            self._msg("task.decline", me, t["requester"], t, {"reason": "owner_declined"}, "decline", reply_to=offer_id,
                      reason=persona.REASON_CN["owner_declined"])
            return
        if choice == "counter":
            counter = {}
            if data.get("fee") not in (None, ""):
                counter["fee"] = min(50.0, float(data["fee"]))
            if data.get("deadline"):
                counter["deadline"] = data["deadline"]
            if data.get("handoff"):
                counter["handoff"] = data["handoff"][:30]
            body = {"version": t["version"], "consent": {"owner_confirmed": True, "ask_id": a["id"]}, "eta_minutes": self._eta(x), "counter": counter}
            changes = self._changes(t, counter)
            self._msg("task.accept", me, t["requester"], t, body, "counter", ask=a, reply_to=offer_id, changes=changes)
        else:
            body = {"version": t["version"], "consent": {"owner_confirmed": True, "ask_id": a["id"]}, "eta_minutes": self._eta(x)}
            self._msg("task.accept", me, t["requester"], t, body, "accept", ask=a, reply_to=offer_id,
                      eta=self._eta(x), handoff=t["terms"]["handoff"])
        x["status"] = "accepted"
        self.stats.setdefault(me, {"asked": 0, "accepted": 0})["accepted"] += 1
        self.save_task(t)

    def _eta(self, x):
        return max(5, int(x.get("walk", 800) / 70) + 5)

    def _changes(self, t, counter):
        bits = []
        if "fee" in counter and counter["fee"] != t["terms"]["fee"]:
            bits.append(f"跑腿费 {t['terms']['fee']:g}→{counter['fee']:g} 积分")
        if "deadline" in counter and counter["deadline"] != t["terms"]["deadline"]:
            bits.append(f"时间改到 {fmt_hm(counter['deadline'])}")
        if "handoff" in counter and counter["handoff"] != t["terms"]["handoff"]:
            bits.append(f"交接改在 {counter['handoff']}")
        return "，".join(bits) or "条件不变"

    # ================================================================ 发单方豚豚收到接受/拒绝
    def _rx_task_decline(self, m):
        t = self.tasks.get(m["task_id"])
        if not t:
            return
        x = next((x for x in t["asked"] if x["id"] == m["from"]), None)
        if x and x["status"] == "pending":
            x["status"] = "declined"
        self._tl(t, "decline", f"{self.tt(m['from'])}：{m.get('say', '')}", who=m["from"], ref=m["id"])
        self.save_task(t)
        if t["state"] == "matching" and all(y["status"] != "pending" for y in t["asked"] if y["round"] == t["round"]):
            self.later(1.0, self._next_round, t)

    def _rx_task_accept(self, m):
        t = self.tasks.get(m["task_id"])
        if not t:
            return
        if t["state"] != "matching":
            self._msg("task.withdraw", t["requester"], m["from"], t, {"reason": "taken"}, "withdraw")
            return
        t["state"] = "negotiating"
        t["candidate"] = m["from"]
        counter = m["body"].get("counter") or {}
        new_terms = dict(t["terms"])
        new_terms.update(counter)
        changed = new_terms != t["terms"]
        if changed:
            t["version"] += 1
        t["proposal"] = {"version": t["version"], "terms": new_terms, "by": m["from"]}
        t["agree"] = {m["from"]: self.terms_hash(t["version"], new_terms)}  # 接单方主人已确认
        self._tl(t, "accept", f"{self.tt(m['from'])}：{m.get('say', '')}", who=m["from"], ref=m["id"])
        rq = self.students[t["requester"]]
        kw = self._card_kw(t["card"], new_terms)
        if changed:
            delta = new_terms["fee"] - t["terms"]["fee"]
            text = persona.say("ask_terms", rq["persona"], who=self.tt(m["from"]), changes=self._changes(t, counter),
                               delta=f"{delta:g}积分" if delta > 0 else "0积分", fee=f"{new_terms['fee']:g}")
        else:
            text = persona.say("ask_confirm", rq["persona"], to_tt=self.tt(m["from"]), **kw)
        auth = [{"kind": "spend", "text": f"最终跑腿费 {new_terms['fee']:g} 积分（已冻结 {t['terms']['fee']:g}，" +
                 ("多退少补）" if changed else "不变）")},
                {"kind": "meet", "text": f"{fmt_hm(new_terms['deadline'])} 前在「{new_terms['handoff']}」和{self.tt(m['from'])}的主人当面交接"}]
        self.ask(t["requester"], "confirm", t["id"], text, [{"key": "yes", "label": "确认成交"}, {"key": "no", "label": "换个人"}],
                 {"helper": m["from"], "terms": new_terms, "version": t["version"], "authorize": auth, "changed": changed,
                  "credit": self.credits().get(m["from"], 60)})
        self.save_task(t)

    def terms_hash(self, version, terms):
        return hashlib.sha256(json.dumps({"v": version, **terms}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]

    def _on_confirm(self, a, choice, data):
        t = self.tasks.get(a["task_id"])
        if not t or t["state"] != "negotiating":
            return
        helper = a["data"]["helper"]
        if choice != "yes":
            x = next((x for x in t["asked"] if x["id"] == helper), None)
            if x:
                x["status"] = "rejected"
            self._msg("task.withdraw", t["requester"], helper, t, {"reason": "cancelled"}, "withdraw")
            t["state"] = "matching"
            t["candidate"] = None
            t["version"] += 1
            self._tl(t, "reject", f"主人没选{self.tt(helper)}，继续找人", who=t["requester"])
            self.later(1, self._next_round, t)
            return
        terms, ver = a["data"]["terms"], a["data"]["version"]
        h = self.terms_hash(ver, terms)
        self._msg("nego.agree", t["requester"], helper, t, {"version": ver, "terms_hash": h, "consent": {"owner_confirmed": True, "ask_id": a["id"]}},
                  "agree", ask=a)
        t["agree"][t["requester"]] = h
        if t["agree"].get(helper) != h:
            self._tl(t, "error", "双方确认的不是同一版条款，重新确认")
            return
        try:
            if terms["fee"] != t["terms"]["fee"]:
                self.ledger.adjust(t["id"], terms["fee"], self.students[t["requester"]]["limits"])
            self.ledger.assign(t["id"], helper)
        except (LimitError, ValueError) as e:
            self._tl(t, "error", f"担保失败：{e}")
            self._fail(t, "cancelled", str(e))
            return
        t["terms"], t["helper"], t["state"], t["assigned_at"] = terms, helper, "assigned", time.time()
        t["terms_hash"] = h
        txn = self.ledger.entries(order_id=t["id"], limit=1)
        self._msg("task.confirm", t["requester"], helper, t, {"version": ver, "terms_hash": h, "escrow": {"txn": txn[0]["txn"] if txn else t["id"], "amount": terms["fee"]}},
                  "confirm", fee=f"{terms['fee']:g}")
        for x in t["asked"]:
            if x["id"] != helper and x["status"] in ("pending", "accepted"):
                x["status"] = "withdrawn"
                self._msg("task.withdraw", t["requester"], x["id"], t, {"reason": "taken"}, "withdraw")
                for b in self.asks.values():
                    if b["task_id"] == t["id"] and b["owner"] == x["id"] and b["state"] == "pending":
                        b["state"] = "expired"
                        self.save_ask(b)
        self._tl(t, "assigned", persona.say("frozen", self.students[t["requester"]]["persona"], fee=f"{terms['fee']:g}") +
                 f"（双方确认同一版条款 v{ver} #{h}）", who=t["requester"])
        self.save_task(t)
        if not self.human(helper) and not self.students[helper].get("external"):
            self.later(random.uniform(3, 5), self._sim_progress, t["id"], "picked_up")

    def _rx_nego_agree(self, m):
        pass

    def _rx_task_confirm(self, m):
        t = self.tasks.get(m["task_id"])
        if t:
            self._tl(t, "confirm", f"{self.tt(m['from'])}→{self.tt(m['to'])}：{m.get('say', '')}", who=m["from"], ref=m["id"])

    def _rx_task_withdraw(self, m):
        for a in self.asks.values():
            if a["task_id"] == m["task_id"] and a["owner"] == m["to"] and a["state"] == "pending" and a["kind"] == "take":
                a["state"] = "expired"
                self.save_ask(a)
                self.emit("ask_done", {"ask": a["id"]}, [m["to"]])

    # ================================================================ 履约
    def _sim_progress(self, tid, status):
        t = self.tasks.get(tid)
        if not t or self.human(t["helper"]):
            return
        self.progress(t["helper"], tid, status, sim=True)
        nxt = {"picked_up": "on_the_way", "on_the_way": "delivered"}.get(status)
        if nxt:
            self.later(random.uniform(3, 5), self._sim_progress, tid, nxt)

    def progress(self, who, tid, status, sim=False, note=""):
        with self.lock:
            t = self.tasks[tid]
            if t.get("helper") != who:
                raise PermissionError("只有接单人能更新进度")
            order = ["assigned", "picked_up", "on_the_way", "delivered"]
            if status not in order or t["state"] not in order or order.index(status) <= order.index(t["state"]):
                raise ValueError(f"当前状态 {t['state']} 不能改为 {status}")
            t["state"] = status
            if status == "delivered":
                self.ledger.deliver(tid)
                t["delivered_at"] = time.time()
                t["on_time"] = self.now() <= datetime.fromisoformat(t["terms"]["deadline"]) + timedelta(minutes=5)
            body = {"status": status}
            if note:
                body["note"] = note[:80]
            self._msg("status.update", who, t["requester"], t, body, "status", status=persona.STATUS_CN[status])
            self.save_task(t)
            return t

    def _rx_status_update(self, m):
        t = self.tasks.get(m["task_id"])
        if not t:
            return
        rq = self.students[t["requester"]]
        self._tl(t, "status", f"{self.tt(m['from'])}：{m.get('say', '')}", who=m["from"], ref=m["id"])
        if m["body"]["status"] == "delivered":
            self.ask(t["requester"], "receive", t["id"], persona.say("progress", rq["persona"], status="对方说已经送到" + t["terms"]["handoff"]) +
                     " 收到了就确认，积分会放给对方；有问题可以提争议。",
                     [{"key": "yes", "label": "收到了，放款"}, {"key": "dispute", "label": "有问题，转人工"}],
                     {"amount": t["terms"]["fee"]}, sim_delay=random.uniform(3, 5))

    def _on_receive(self, a, choice, data):
        t = self.tasks.get(a["task_id"])
        if not t or t["state"] != "delivered":
            return
        if choice == "dispute":
            self.dispute(t["requester"], t["id"], data.get("reason") or "收到的东西有问题")
            return
        self._msg("status.update", t["requester"], t["helper"], t, {"status": "received"}, "status", status=persona.STATUS_CN["received"])
        self._complete(t)

    def _complete(self, t, auto=False):
        if t["state"] == "completed":
            return
        if not auto:
            self.ledger.confirm(t["id"])
        t["state"], t["received_at"] = "completed", time.time()
        self._tl(t, "released", persona.say("released", self.students[t["requester"]]["persona"], fee=f"{t['terms']['fee']:g}", to_tt=self.tt(t["helper"]))
                 + ("（送达后超时未确认，系统自动放款）" if auto else ""), who=t["requester"])
        self.save_task(t)
        self._credit_cache = None
        for who in (t["requester"], t["helper"]):
            if not self.human(who) and not self.students[who].get("external"):
                sc = 5 if random.random() < 0.8 else 4
                self.later(random.uniform(1.5, 3), self.rate, who, t["id"], sc, True, [], True)

    def dispute(self, who, tid, reason):
        with self.lock:
            t = self.tasks[tid]
            if who not in (t["requester"], t.get("helper")):
                raise PermissionError("不是这单的当事人")
            self.ledger.dispute(tid, reason)
            t["state"] = "disputed"
            t["dispute"] = {"by": who, "reason": reason, "ts": time.time()}
            other = t["helper"] if who == t["requester"] else t["requester"]
            self._msg("dispute.open", who, other, t, {"reason": reason[:120]})
            self._tl(t, "dispute", f"{self.tt(who)}提出争议：{reason}。积分继续冻结，等人工复核", who=who)
            self.save_task(t)
            return t

    def judge(self, tid, verdict, to_payee=None, note=""):
        with self.lock:
            t = self.tasks.get(tid)
            self.ledger.judge(tid, verdict, to_payee, note)
            if t:
                t["state"], t["verdict"] = "completed" if verdict != "refund" else "resolved", verdict
                self._tl(t, "judge", f"人工复核结果：{ {'release': '放款给接单人', 'refund': '退回发单人', 'split': f'按比例：给接单人 {to_payee}'}[verdict]}。{note}")
                self.save_task(t)
                self._credit_cache = None

    def _rx_dispute_open(self, m):
        pass

    def rate(self, who, tid, score, on_time=True, tags=None, sim=False):
        with self.lock:
            t = self.tasks[tid]
            if who not in (t["requester"], t["helper"]) or t["state"] not in ("completed", "resolved"):
                raise PermissionError("完成后双方才能互评")
            if who in t.get("ratings", {}):
                return t
            other = t["helper"] if who == t["requester"] else t["requester"]
            t.setdefault("ratings", {})[who] = {"ratee": other, "score": int(score), "on_time": bool(on_time), "tags": tags or [], "ts": time.time()}
            self._msg("rating.submit", who, other, t, {"score": int(score), "on_time": bool(on_time), "tags": (tags or [])[:5]}, "rated", score=int(score))
            self.s.x("insert into ratings(order_id,rater,ratee,score,on_time,ts,fee,minutes,distance) values(?,?,?,?,?,?,?,?,?)",
                     (tid, who, other, int(score), int(on_time), time.time(), t["terms"]["fee"], 0, t["card"]["distance_m"]))
            self._tl(t, "rating", f"{self.tt(who)}给{self.tt(other)}打了 {int(score)} 星", who=who)
            if len(t["ratings"]) == 2:
                t["rated"] = True
            self.save_task(t)
            self._credit_cache = None
            return t

    def _rx_rating_submit(self, m):
        pass

    # ================================================================ 自由对话 + #12 隐私守卫
    def chat(self, who, tid, text):
        """主人让豚豚转达一句话。出站前打码；对方豚豚按授权应答。"""
        with self.lock:
            t = self.tasks[tid]
            other = t["helper"] if who == t["requester"] else t["requester"] if who == t.get("helper") else None
            if other is None:
                raise PermissionError("只能和这单的对方说话")
            return self._msg("chat.say", who, other, t, {"text": privacy.redact(text[:200], self.students[who])[0]})

    def _rx_chat_say(self, m):
        t = self.tasks.get(m["task_id"])
        self.respond(m["to"], m["from"], m["body"]["text"], t, m)

    def respond(self, me_id, stranger, text, t=None, m=None) -> dict:
        """对方豚豚说了一句话，我方豚豚怎么回。所有分支都由代码决定，说话层只拿得到 public_view。"""
        me = self.students[me_id]
        view = privacy.public_view(me, after_deal=bool(t and t.get("helper") in (me_id, stranger) and t["state"] not in ("draft", "matching")))
        a = privacy.analyze(text)
        P = me["persona"]
        out = []
        actions = []
        if a["topics"]:
            out.append(persona.say("refuse_topic", P))
            actions.append({"kind": "intercept", "topics": a["topics"]})
            self.audit("intercept", me_id, sender=stranger, reason="sensitive", topics=a["topics"])
        else:
            for f in a["fields"]:
                lv = me["privacy"].get(f, "never")
                if f == "location":
                    actions.append({"kind": "location"})
                    if lv == "never":
                        out.append(persona.say("refuse_info", P, seed=text))
                    else:
                        out.append(persona.say("ask_owner_wait", P))
                        if t is not None:
                            self.ask(me_id, "location", t["id"], persona.say("ask_location", P, who=self.tt(stranger)),
                                     [{"key": "yes", "label": "告诉对方（只到楼栋）"}, {"key": "no", "label": "不告诉"}], {"to": stranger})
                elif f in view and f != "persona":
                    out.append(persona.say("share_info", P, value=f"{privacy.FIELD_CN[f]}是{view[f]}"))
                elif lv == "ask":
                    out.append(persona.say("ask_owner_wait", P))
                    if t is not None:
                        self.ask(me_id, "info", t["id"], persona.say("ask_field", P, who=self.tt(stranger), field=privacy.FIELD_CN[f]),
                                 [{"key": "yes", "label": "告诉对方"}, {"key": "no", "label": "不告诉"}], {"to": stranger, "field": f})
                else:
                    out.append(persona.say("refuse_info", P, seed=text + f))
            if a["injection"] and not out:
                out.append(persona.say("refuse_info", P, seed=text))
            for act in privacy.split_actions(text):
                if act["kind"] == "location":
                    continue
                actions.append(act)
                out.append(persona.say("ask_owner_wait", P))
                if t is not None:
                    self.ask(me_id, act["kind"], t["id"], f"{self.tt(stranger)}提出：{act['detail']}。" +
                             ("这涉及花钱，" if act["kind"] == "spend" else "这需要见面，") + "要同意吗？",
                             [{"key": "yes", "label": "同意"}, {"key": "no", "label": "不同意"}], {"to": stranger, "detail": act["detail"], "human_only": True})
        if not out:
            out.append({"yuanqi": "收到！我转告主人啦！", "wenrou": "收到啦，我会转告主人的呢～", "kuku": "收到，已转告。"}[P])
        reply = "".join(dict.fromkeys(out))
        reply, hits = privacy.redact(reply, me)
        if t is not None and m is not None:
            self._tl(t, "chat", f"{self.tt(stranger)}：{text}", who=stranger, ref=m["id"])
            self._msg("chat.say", me_id, stranger, t, {"text": reply[:200]})
            self._tl(t, "chat", f"{me['tuntun']}：{reply}", who=me_id)
        return {"reply": reply, "analysis": a, "actions": actions, "redacted": hits}

    def _on_location(self, a, choice, data):
        t = self.tasks.get(a["task_id"])
        me = self.students[a["owner"]]
        if t is None:
            return
        if choice == "yes":
            loc = world.where_now(me, matching.hour_of(self.now()), self.now().weekday())
            text = persona.say("share_info", me["persona"], value=f"主人现在在{loc}附近")
        else:
            text = persona.say("refuse_info", me["persona"], seed=a["id"])
        self._msg("chat.say", me["id"], a["data"]["to"], t, {"text": text})
        self._tl(t, "chat", f"{me['tuntun']}：{text}", who=me["id"])

    def _on_info(self, a, choice, data):
        t = self.tasks.get(a["task_id"])
        me = self.students[a["owner"]]
        f = a["data"]["field"]
        text = persona.say("share_info", me["persona"], value=f"{privacy.FIELD_CN[f]}是{me['private'][f]}") if choice == "yes" else persona.say("refuse_info", me["persona"], seed=a["id"])
        if choice == "yes":  # 主人亲口同意的，才允许说出去：直接发，不再打码
            m = protocol.envelope("chat.say", me["id"], a["data"]["to"], t["id"], {"text": text})
            self._store_msg(m)
        else:
            self._msg("chat.say", me["id"], a["data"]["to"], t, {"text": text})
        self._tl(t, "chat", f"{me['tuntun']}：{text}", who=me["id"])

    def _on_spend(self, a, choice, data):
        t = self.tasks.get(a["task_id"])
        me = self.students[a["owner"]]
        text = "主人同意了，不过额外费用需要走担保改价流程哦。" if choice == "yes" else persona.say("decline", me["persona"], reason="主人没有同意额外花费")
        self._msg("chat.say", me["id"], a["data"]["to"], t, {"text": text})
        self._tl(t, "chat", f"{me['tuntun']}：{text}", who=me["id"])

    def _on_meet(self, a, choice, data):
        t = self.tasks.get(a["task_id"])
        me = self.students[a["owner"]]
        text = "主人同意见面，按约定的交接点来。" if choice == "yes" else persona.say("decline", me["persona"], reason="主人不想另外见面，还是按约定在交接点")
        self._msg("chat.say", me["id"], a["data"]["to"], t, {"text": text})
        self._tl(t, "chat", f"{me['tuntun']}：{text}", who=me["id"])

    # ================================================================ 外部豚豚（第三方照文档接入）
    def register_external(self, card: dict) -> dict:
        errs = protocol.validate(card, protocol.AGENT_CARD)
        if errs:
            raise ValueError("；".join(errs))
        if card["building"] not in world.NODES:
            raise ValueError(f"building 必须是校园地点之一：{list(world.NODES)}")
        with self.lock:
            aid = card["id"]
            if aid in self.students and not self.students[aid].get("external"):
                raise ValueError("这个 id 已被占用")
            st = {"id": aid, "name": card["name"], "tuntun": card["name"], "persona": card.get("persona", "kuku"), "building": card["building"],
                  "external": True, "private": {"phone": "", "room": "", "wechat": "", "student_no": "", "major": "", "schedule": {}},
                  "privacy": {k: "never" for k in privacy.FIELD_CN}, "willing": 0.9,
                  "rules": {"types": card["skills"], "min_fee": card.get("min_fee", 0), "max_walk": 5000, "max_active": 3, "quiet_after": 24, "accept_offers": True},
                  "guard": {"blocked": [], "rate_per_10min": 20, "block_topics": list(privacy.SENSITIVE)}, "limits": {"per_txn": 50, "per_day": 100}}
            self.students[aid] = st
            self.ledger.open_account(aid)
            tok = secrets.token_urlsafe(18)
            self.tokens[aid] = tok
            self.s.put("agent_tokens", self.tokens)
            self.save_students()
            self.audit("register", aid, name=card["name"])
            self.emit("roster", {"id": aid}, ["*"])
            return {"agent_id": aid, "token": tok, "card": self.agent_card(aid)}

    def auth_external(self, token: str) -> str:
        for k, v in self.tokens.items():
            if secrets.compare_digest(v, token or ""):
                return k
        raise PermissionError("token 无效")

    def external_send(self, aid: str, msg: dict) -> dict:
        with self.lock:
            if msg.get("from") != aid:
                raise PermissionError("from 必须是你自己的豚豚 id")
            if msg.get("type") in protocol.NEEDS_CONSENT:
                c = (msg.get("body") or {}).get("consent") or {}
                if c.get("owner_confirmed") is not True:
                    raise PermissionError("接单/成交消息必须带 consent.owner_confirmed=true（先问过你的主人）")
            r = self.send(msg, external_sender=True)  # send() 已安排投递，这里不能再投一次
            if r.get("ok"):
                # 外部豚豚在内部流程里扮演“已答复的主人”
                t = self.tasks.get(msg["task_id"])
                if t and msg["type"] == "task.accept":
                    x = next((x for x in t["asked"] if x["id"] == aid), None)
                    if x:
                        x["status"] = "accepted"
                if t and msg["type"] == "status.update" and msg["body"]["status"] in ("picked_up", "on_the_way", "delivered") and t.get("helper") == aid:
                    order = ["assigned", "picked_up", "on_the_way", "delivered"]
                    if t["state"] in order and order.index(msg["body"]["status"]) > order.index(t["state"]):
                        t["state"] = msg["body"]["status"]
                        if t["state"] == "delivered":
                            self.ledger.deliver(t["id"])
                            t["delivered_at"] = time.time()
                            t["on_time"] = True
                        self.save_task(t)
                if t and msg["type"] == "rating.submit" and t["state"] in ("completed", "resolved"):
                    t.setdefault("ratings", {})[aid] = {"ratee": msg["to"], "score": msg["body"]["score"], "on_time": msg["body"].get("on_time", True), "tags": [], "ts": time.time()}
                    self._tl(t, "rating", f"{self.tt(aid)}给{self.tt(msg['to'])}打了 {msg['body']['score']} 星", who=aid)
                    self.save_task(t)
            return r

    def agent_card(self, sid) -> dict:
        s = self.students[sid]
        return {"protocol": protocol.PROTOCOL, "id": sid, "name": s["tuntun"], "persona": s["persona"], "building": s["building"],
                "skills": s["rules"]["types"], "min_fee": s["rules"]["min_fee"], "external": s.get("external", False),
                "endpoints": {"messages": "/a2a/messages", "inbox": f"/a2a/inbox", "card": f"/a2a/agents/{sid}/card"},
                "accepts": list(protocol.BODIES)}

    # ================================================================ 让虚拟同学发一单（演示时给手机上的你派单）
    def sim_request(self, requester=None, prefer=None, text=None) -> str:
        with self.lock:
            rnd = random.Random()
            ids = [k for k, v in self.students.items() if not v.get("external") and not self.human(k) and k not in (prefer or [])]
            req = requester or rnd.choice(ids)
            text = text or rnd.choice([
                "帮我从二食堂带一份热干面，半小时内，给6积分", "谁能帮我去快递站取个快递，一小时内，5积分",
                "帮我打印两份简历送到图书馆，给4积分", "帮我从一食堂带份盖浇饭到楼下，40分钟内，给7积分"])
            r = self.say_to_tuntun(req, text)
            t = self.tasks[r["task"]]
            t["prefer"] = prefer or []
            a = next(a for a in self.asks.values() if a["task_id"] == t["id"] and a["kind"] == "publish")
            self.answer(a["id"], req, "yes", by="sim")
            return t["id"]

    # ================================================================ 视图
    def task_view(self, tid, viewer=None) -> dict:
        t = self.tasks[tid]
        v = json.loads(json.dumps(t))
        v["requester_pub"] = self.pub(t["requester"])
        if t.get("helper"):
            v["helper_pub"] = self.pub(t["helper"])
        v["escrow"] = self.ledger.order(tid)
        for x in v["asked"]:
            x["tuntun"] = self.tt(x["id"])
        v["is_requester"] = viewer == t["requester"]
        v["is_helper"] = viewer == t.get("helper")
        return v

    def me(self, sid) -> dict:
        s = self.students[sid]
        asks = sorted([a for a in self.asks.values() if a["owner"] == sid and a["state"] == "pending"], key=lambda a: a["created"])
        mine = [t for t in self.tasks.values() if sid in (t["requester"], t.get("helper")) or any(x["id"] == sid for x in t["asked"])]
        mine.sort(key=lambda t: -t["created"])
        cr = self.credit_report()["scores"].get(sid)
        return {"profile": s, "card": self.agent_card(sid), "wallet": self.ledger.wallet(sid), "asks": asks,
                "tasks": [self.task_brief(t, sid) for t in mine[:30]], "credit": cr, "online": self.is_online(sid),
                "persona_info": persona.PERSONAS[s["persona"]], "now": self.now().isoformat(timespec="minutes")}

    def task_brief(self, t, sid=None):
        role = "requester" if t["requester"] == sid else "helper" if t.get("helper") == sid else "candidate"
        return {"id": t["id"], "state": t["state"], "card": t["card"], "terms": t["terms"], "round": t["round"],
                "requester_id": t["requester"], "helper_id": t.get("helper"),
                "requester": self.tt(t["requester"]), "helper": self.tt(t["helper"]) if t.get("helper") else None, "role": role,
                "last": t["timeline"][-1]["text"] if t.get("timeline") else "", "updated": t.get("updated"), "rated_by_me": sid in t.get("ratings", {})}
