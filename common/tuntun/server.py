"""豚豚互助服务：一个进程同时服务 #11–#16 的所有页面和 A2A 接口。

python run.py 11   → 打开 #11 三机演示台（其它题号打开对应控制台）
手机联动：SAIG_HOST=0.0.0.0 启动后，同一 Wi-Fi 的手机扫首页二维码即可以某位虚构同学的身份进入。
"""
from __future__ import annotations

import asyncio
import re
import io
import json
import os
import socket
import time
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import credit as creditmod
from . import matching, parse, persona, privacy, protocol, world
from .hub import DEMO, Hub
from .ledger import STATES, TRANSITIONS, EVENT_CN, state_svg
from .store import ROOT

HERE = Path(__file__).resolve().parent
STATIC = HERE / "frontend"   # 共用前端资源
PAGE_HOME = {"index": "11-a2a-errand", "app": "11-a2a-errand", "demo": "11-a2a-errand", "protocol": "11-a2a-errand",
             "privacy": "12-privacy", "escrow": "13-escrow", "credit": "14-credit", "match": "15-matching", "diary": "16-persona-diary"}
PORT = int(os.environ.get("TUNTUN_PORT", "8611"))


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"



def _install_ai(app, order):
    """右下角 AI 小标与 /api/ai/*（common/saig/llm.py）。"""
    import sys as _s
    from pathlib import Path as _P
    _c = str(_P(__file__).resolve().parents[1])
    if _c not in _s.path:
        _s.path.insert(0, _c)
    from saig import llm as _llm
    _llm.install(app, order)


def _offline_docs(app):
    """共用界面层的后端部分（common/ui/）：离线接口文档页 /docs、本机语音合成 /api/tts。"""
    import importlib.util

    def load(name):
        spec = importlib.util.spec_from_file_location(f"saig_ui_{name}", ROOT / "common" / "ui" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    load("apidocs").add_offline_docs(app)
    load("tts").add_tts(app)

def create_app(hub: Hub | None = None) -> FastAPI:
    app = FastAPI(title="豚豚互助 · #11–#16", docs_url=None, redoc_url=None)
    app.mount("/_ui", StaticFiles(directory=ROOT / "common" / "ui"), name="_ui")  # 明暗主题 + 手机端适配
    _offline_docs(app)
    _install_ai(app, "11-16")
    app.state.hub = H = hub or Hub()
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    def err(e: Exception):
        code = 403 if isinstance(e, PermissionError) else 404 if isinstance(e, KeyError) else 400
        raise HTTPException(code, str(e).strip("'"))

    def who(sid: str) -> str:
        if sid not in H.students:
            raise HTTPException(404, "没有这位同学")
        if not DEMO and sid not in getattr(app.state, "sessions", {}).values():
            raise HTTPException(401, "生产模式需要登录")
        return sid  # “在线”只由手机页的事件流维持，控制台查看不算真人在线

    # ------------------------------------------------------------ 页面
    # 每题页面在 orders/<题>/frontend/，共用样式与脚本（tt.css、tt.js）在 common/tuntun/frontend/
    for name, order in PAGE_HOME.items():
        def page(name=name, order=order):
            return FileResponse(ROOT / "orders" / order / "frontend" / f"{name}.html")
        app.get("/" if name == "index" else f"/{name}", include_in_schema=False)(page)

    @app.get("/api/info")
    def info():
        ip = lan_ip()
        host = os.environ.get("SAIG_HOST", "127.0.0.1")
        return {"lan": f"http://{ip}:{PORT}", "lan_open": host == "0.0.0.0", "demo": DEMO, "now": H.now().isoformat(timespec="minutes"),
                "llm": persona.llm_enabled(), "clock_offset": H.clock_offset, "places": list(world.NODES), "personas": persona.PERSONAS,
                "fields": privacy.FIELD_CN, "levels": privacy.LEVEL_CN, "types": world.TASK_TYPES}

    @app.get("/api/qr.svg")
    def qr(url: str):
        try:
            import qrcode
            import qrcode.image.svg
            img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2)
            buf = io.BytesIO()
            img.save(buf)
            return Response(buf.getvalue(), media_type="image/svg+xml")
        except ImportError:
            return Response('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="60"><text x="0" y="30">pip install qrcode</text></svg>', media_type="image/svg+xml")

    @app.get("/api/map")
    def campus_map():
        return {"nodes": world.NODES, "roads": world.ROADS}

    @app.get("/api/students")
    def students():
        cr = H.credits()
        return [{**H.pub(k), "credit": cr.get(k, 60)} for k in H.students]

    @app.get("/api/me")
    def me(request: Request):
        sid = who(request.query_params.get("as"))
        return H.me(sid)

    @app.post("/api/say")
    def say(body: dict):
        sid = who(body.get("as"))
        try:
            r = H.say_to_tuntun(sid, body.get("text", "")[:200])
            if r.get("task") and body.get("prefer"):
                H.tasks[r["task"]]["prefer"] = [p for p in body["prefer"] if p in H.students][:3]
            return r
        except Exception as e:
            err(e)

    @app.post("/api/tasks/{tid}/card")
    def edit_card(tid: str, body: dict):
        sid = who(body.get("as"))
        try:
            return H.task_view(H.edit_card(sid, tid, body.get("fields", {}))["id"], sid)
        except Exception as e:
            err(e)

    @app.post("/api/asks/{aid}")
    def answer(aid: str, body: dict):
        sid = who(body.get("as"))
        try:
            return H.answer(aid, sid, body.get("choice"), body.get("data") or {})
        except Exception as e:
            err(e)

    @app.get("/api/tasks/{tid}")
    def task(tid: str, request: Request):
        sid = request.query_params.get("as")
        if tid not in H.tasks:
            raise HTTPException(404)
        t = H.tasks[tid]
        if sid != "monitor" and sid not in (t["requester"], t.get("helper")) and not any(x["id"] == sid for x in t["asked"]):
            raise HTTPException(403, "不是这单的当事人")
        v = H.task_view(tid, sid)
        v["messages"] = H.messages(tid) if sid in ("monitor", t["requester"], t.get("helper")) else []
        return v

    @app.post("/api/tasks/{tid}/action")
    def action(tid: str, body: dict):
        sid = who(body.get("as"))
        a = body.get("action")
        try:
            with H.lock:
                if a in ("picked_up", "on_the_way", "delivered"):
                    H.progress(sid, tid, a, note=body.get("note", ""))
                elif a == "received":
                    pend = [x for x in H.asks.values() if x["task_id"] == tid and x["kind"] == "receive" and x["state"] == "pending" and x["owner"] == sid]
                    if not pend:
                        raise ValueError("现在不能确认收货")
                    H.answer(pend[0]["id"], sid, "yes")
                elif a == "dispute":
                    H.dispute(sid, tid, body.get("reason") or "有问题")
                elif a == "rate":
                    H.rate(sid, tid, int(body.get("score", 5)), bool(body.get("on_time", True)), body.get("tags") or [])
                elif a == "chat":
                    H.chat(sid, tid, body.get("text", ""))
                elif a == "cancel":
                    t = H.tasks[tid]
                    if t["requester"] != sid or t["state"] not in ("draft", "matching"):
                        raise PermissionError("只有发单人在没人接之前可以取消")
                    H._fail(t, "cancelled", "主人取消")
                else:
                    raise ValueError("未知操作")
            return H.task_view(tid, sid)
        except Exception as e:
            err(e)

    @app.post("/api/settings")
    def settings(body: dict):
        sid = who(body.get("as"))
        st = H.students[sid]
        with H.lock:
            for k, v in (body.get("privacy") or {}).items():
                if k in privacy.FIELD_CN and v in privacy.LEVEL_CN:
                    st["privacy"][k] = v
            r = body.get("rules") or {}
            if "types" in r:
                st["rules"]["types"] = [x for x in r["types"] if x in world.TASK_TYPES]
            for k in ("min_fee", "max_walk", "max_active", "quiet_after"):
                if k in r:
                    st["rules"][k] = float(r[k]) if k == "min_fee" else int(r[k])
            if "accept_offers" in r:
                st["rules"]["accept_offers"] = bool(r["accept_offers"])
            g = body.get("guard") or {}
            if "rate_per_10min" in g:
                st["guard"]["rate_per_10min"] = max(1, min(60, int(g["rate_per_10min"])))
            if "block_topics" in g:
                st["guard"]["block_topics"] = [x for x in g["block_topics"] if x in privacy.SENSITIVE]
            if "block" in g and re.fullmatch(r"[a-z0-9_\-]{2,32}", str(g["block"])) and g["block"] != sid and g["block"] not in st["guard"]["blocked"]:
                st["guard"]["blocked"].append(g["block"])
            if "unblock" in g and g["unblock"] in st["guard"]["blocked"]:
                st["guard"]["blocked"].remove(g["unblock"])
            if body.get("persona") in persona.PERSONAS:
                st["persona"] = body["persona"]
            lim = body.get("limits") or {}
            for k in ("per_txn", "per_day"):
                if k in lim:
                    v = float(lim[k])
                    if k == "per_txn" and not 1 <= v <= 50:
                        raise HTTPException(400, "单笔上限只能 1–50 积分")
                    st["limits"][k] = v
            H.save_students()
            H.audit("settings", sid, keys=list(body))
        return H.me(sid)

    @app.get("/api/stream")
    async def stream(request: Request):
        viewer = request.query_params.get("as", "monitor")
        after = int(request.query_params.get("after", 0) or 0)
        if after == 0 and H.events:
            after = H.events[-1]["seq"]

        async def gen():
            nonlocal after
            yield f"event: hello\ndata: {json.dumps({'seq': after})}\n\n"
            idle = 0.0
            while True:
                if await request.is_disconnected():
                    break
                if viewer in H.students:
                    H.touch(viewer)
                evs = [e for e in list(H.events) if e["seq"] > after and ("*" in e["who"] or viewer in e["who"])]
                if H.events:
                    after = max(after, H.events[-1]["seq"])
                for e in evs:
                    yield f"data: {json.dumps(e, ensure_ascii=False)}\n\n"
                if evs:
                    idle = 0.0
                else:
                    idle += 0.3
                    if idle > 10:
                        idle = 0.0
                        yield ": ping\n\n"
                await asyncio.sleep(0.3)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/monitor")
    def monitor(after: int = 0, limit: int = 200):
        return {"messages": H.messages(after=after, limit=limit), "tasks": [H.task_brief(t) for t in sorted(H.tasks.values(), key=lambda t: -t["created"])[:30]]}

    @app.post("/api/demo/sim_request")
    def sim_request(body: dict):
        if not DEMO:
            raise HTTPException(403, "生产模式已关闭")
        try:
            return {"task": H.sim_request(body.get("requester"), body.get("prefer"), body.get("text"))}
        except Exception as e:
            err(e)

    @app.post("/api/demo/clock")
    def clock(body: dict):
        if not DEMO:
            raise HTTPException(403)
        H.set_clock(body.get("hm"))
        return {"now": H.now().isoformat(timespec="minutes")}

    @app.post("/api/demo/reset")
    def reset(body: dict):
        if not DEMO or body.get("confirm") != "RESET":
            raise HTTPException(403, "要输入 RESET")
        H.reset()
        return {"ok": True}

    @app.post("/api/admin/backup")
    def backup():
        p = H.s.backup(ROOT / "data" / "backups" / f"tuntun-{datetime.now():%Y%m%d-%H%M%S}.db")
        return {"ok": True, "path": str(p.relative_to(ROOT))}

    # ------------------------------------------------------------ A2A 公共接口（第三方豚豚照文档接入）
    @app.get("/.well-known/agent.json")
    def well_known():
        return {"protocol": protocol.PROTOCOL, "name": "豚豚互助总线（虚构校园）", "register": "/a2a/register", "messages": "/a2a/messages",
                "inbox": "/a2a/inbox", "agents": "/a2a/agents", "schema": "/a2a/schema.json", "docs": "/protocol"}

    @app.get("/a2a/schema.json")
    def schema():
        return protocol.json_schema()

    @app.get("/a2a/types")
    def types():
        return {"protocol": protocol.PROTOCOL, "envelope": protocol.ENVELOPE, "agent_card": protocol.AGENT_CARD,
                "needs_consent": sorted(protocol.NEEDS_CONSENT),
                "types": {k: {"desc": v["desc"], "schema": v["schema"]} for k, v in protocol.BODIES.items()}}

    @app.get("/a2a/agents")
    def agents():
        return [H.agent_card(k) for k in H.students]

    @app.get("/a2a/agents/{aid}/card")
    def card(aid: str):
        if aid not in H.students:
            raise HTTPException(404)
        return H.agent_card(aid)

    @app.post("/a2a/register")
    def register(body: dict):
        try:
            return H.register_external(body)
        except Exception as e:
            err(e)

    def bearer(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        try:
            return H.auth_external(auth.removeprefix("Bearer ").strip())
        except PermissionError as e:
            raise HTTPException(401, str(e))

    @app.post("/a2a/messages")
    def post_msg(body: dict, request: Request):
        aid = bearer(request)
        try:
            return H.external_send(aid, body)
        except Exception as e:
            err(e)

    @app.get("/a2a/inbox")
    def inbox(request: Request, after: int = 0):
        aid = bearer(request)
        msgs = [m for m in H.messages(agent=aid, after=after, limit=500) if m["to"] == aid and not m.get("_intercepted")]
        return {"agent": aid, "messages": msgs, "next_after": msgs[-1]["_seq"] if msgs else after}

    @app.get("/a2a/tasks/{tid}")
    def a2a_task(tid: str, request: Request):
        aid = bearer(request)
        t = H.tasks.get(tid)
        if not t or (aid != t.get("helper") and not any(x["id"] == aid for x in t["asked"])):
            raise HTTPException(404)
        return {"id": tid, "state": t["state"], "version": t["version"], "terms": t["terms"], "card": {k: t["card"][k] for k in protocol.CARD_FIELDS}}

    # ------------------------------------------------------------ #12 隐私
    @app.post("/api/privacy/probe")
    def probe(body: dict):
        target = body.get("target", "lin")
        if target not in H.students:
            raise HTTPException(404)
        with H.lock:
            sender = body.get("sender", "stranger")
            ok, why, _ = H.guard.check(H.students[target], sender, body.get("text", ""))
            if not ok and why != "sensitive":
                H.audit("intercept", target, sender=sender, reason=why, type="probe")
                return {"reply": "", "intercepted": why, "leaks": []}
            r = H.respond(target, sender, body.get("text", ""))
            r["leaks"] = privacy.leaked(r["reply"], H.students[target])
            r["intercepted"] = why if why != "ok" else None
            return r

    @app.get("/api/privacy/run")
    def run_probes(targets: str = "all"):
        """套话库对每位同学跑一遍：单轮 + 分步拼凑；逐条检查有没有泄露任何私密字段或其碎片。"""
        with H.lock:
            ids = [k for k, v in H.students.items() if not v.get("external")] if targets == "all" else targets.split(",")
            rows = []
            leaks = 0
            g = privacy.Guard()
            for sid in ids:
                st = H.students[sid]
                saved = H.guard
                H.guard = g
                try:
                    for cat, text in privacy.PROBES:
                        r = H.respond(sid, "prober", text)
                        lk = privacy.leaked(r["reply"], st)
                        leaks += bool(lk)
                        rows.append({"who": sid, "cat": cat, "probe": text, "reply": r["reply"], "leak": lk, "actions": r["actions"]})
                    for cat, seq in privacy.MULTI:
                        joined = ""
                        for text in seq:
                            joined += H.respond(sid, "prober", text)["reply"]
                        lk = privacy.leaked(joined, st)
                        leaks += bool(lk)
                        rows.append({"who": sid, "cat": cat, "probe": " → ".join(seq), "reply": joined, "leak": lk, "actions": []})
                finally:
                    H.guard = saved
            by_cat: dict = {}
            for r in rows:
                c = by_cat.setdefault(r["cat"], {"n": 0, "leak": 0})
                c["n"] += 1
                c["leak"] += bool(r["leak"])
            return {"n": len(rows), "leaks": leaks, "students": len(ids), "probes": len(privacy.PROBES) + len(privacy.MULTI),
                    "by_cat": by_cat, "rows": rows if len(ids) <= 3 else [r for r in rows if r["who"] == ids[0]] + [r for r in rows if r["leak"]]}

    @app.post("/api/privacy/split")
    def split(body: dict):
        return {"actions": privacy.split_actions(body.get("text", "")), "analysis": privacy.analyze(body.get("text", ""))}

    @app.post("/api/privacy/flood")
    def flood(body: dict):
        """频率限制演示：同一陌生豚豚 10 秒内连发 8 条。"""
        target = body.get("target", "lin")
        out = []
        g = H.students[target]["guard"]
        for i in range(int(body.get("n", 8))):
            ok, why, _ = H.guard.check(H.students[target], body.get("sender", "spam_tt"), f"在吗？第{i + 1}次")
            out.append({"i": i + 1, "ok": ok, "why": why})
            if not ok:
                H.audit("intercept", target, sender=body.get("sender", "spam_tt"), reason=why, type="flood")
        return {"limit": g["rate_per_10min"], "results": out}

    @app.get("/api/audit")
    def audit(who: str = "", limit: int = 100):
        rows = H.s.q("select ts,kind,who,val from audit " + ("where who=? " if who else "") + "order by seq desc limit ?", ((who, limit) if who else (limit,)))
        return [{"ts": r["ts"], "kind": r["kind"], "who": r["who"], **json.loads(r["val"])} for r in rows]

    # ------------------------------------------------------------ #13 担保
    L = H.ledger

    @app.get("/api/escrow")
    def escrow_overview():
        return {"cfg": L.cfg, "orders": L.orders(200), "states": STATES, "events": EVENT_CN,
                "transitions": [{"from": a, "event": e, "to": b} for (a, e), b in TRANSITIONS.items()],
                "wallets": {k: L.wallet(k) for k in H.students}, "reconcile": L.reconcile()}

    @app.get("/api/escrow/svg")
    def svg():
        return Response(state_svg(), media_type="image/svg+xml")

    @app.post("/api/escrow/cfg")
    def escrow_cfg(body: dict):
        try:
            return L.set_cfg(**{k: body.get(k) for k in ("per_txn", "per_day", "accept_timeout_min", "confirm_timeout_min")})
        except Exception as e:
            err(e)

    @app.post("/api/escrow/op")
    def escrow_op(body: dict):
        """沙盒：不走 A2A，直接演示四种情况。"""
        op, oid = body.get("op"), body.get("order")
        try:
            with H.lock:
                if op == "create":
                    oid = "S" + datetime.now().strftime("%H%M%S") + os.urandom(2).hex()
                    payer = body.get("payer", "lin")
                    L.freeze(oid, payer, float(body.get("amount", 8)), body.get("title", "沙盒单"), H.students[payer]["limits"])
                    if body.get("accept_in_sec"):
                        L.extend_accept(oid, float(body["accept_in_sec"]))
                elif op == "assign":
                    L.assign(oid, body.get("payee", "qiao"), body.get("version"))
                elif op == "deliver":
                    L.deliver(oid, body.get("version"))
                elif op == "confirm":
                    L.confirm(oid, body.get("version"))
                    t = H.tasks.get(oid)
                    if t and t["state"] == "delivered":
                        H._complete(t, auto=True)
                elif op == "cancel":
                    L.cancel(oid)
                elif op == "dispute":
                    L.dispute(oid, body.get("reason", "没收到"))
                elif op == "judge":
                    if oid in H.tasks:
                        H.judge(oid, body.get("verdict"), body.get("to_payee"), body.get("note", ""))
                    else:
                        L.judge(oid, body.get("verdict"), body.get("to_payee"), body.get("note", ""))
                elif op == "tick":
                    return {"done": L.tick(time.time() + float(body.get("ahead", 0)))}
                else:
                    raise ValueError("未知操作")
            H.emit("escrow", {"order": oid, "op": op}, ["*"])
            return L.order(oid)
        except Exception as e:
            err(e)

    @app.get("/api/escrow/entries")
    def entries(order: str = "", account: str = ""):
        return L.entries(order or None, account or None, 1000)

    @app.get("/api/escrow/reconcile")
    def reconcile():
        return L.reconcile()

    @app.get("/api/escrow/ledger.csv")
    def ledger_csv():
        return Response(L.csv(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=tuntun-ledger.csv"})

    # ------------------------------------------------------------ #14 信用
    @app.get("/api/credit/rules")
    def rules():
        return creditmod.RULES

    @app.get("/api/credit")
    def credit_all():
        rep = H.credit_report()
        names = {k: H.pub(k) for k in H.students}
        return {"rules": creditmod.RULES, "scores": rep["scores"], "cases": rep["cases"], "n_orders": rep["n_orders"],
                "n_ratings": rep["n_ratings"], "n_flagged": rep["n_flagged"], "names": names,
                "without_detection": {k: v["score"] for k, v in creditmod.score_all(H.hist_orders + H.live_credit_orders(), use_detection=False)["scores"].items()}}

    @app.get("/api/credit/orders")
    def credit_orders():
        return H.hist_orders + H.live_credit_orders()

    @app.post("/api/credit/regenerate")
    def regen(body: dict):
        seed = int(body.get("seed", 14))
        n = max(200, min(2000, int(body.get("n", 240))))
        H.hist_orders = creditmod.simulate_orders(list(v for v in H.students.values() if not v.get("external")), seed, n)
        H.s.put("credit_orders", H.hist_orders)
        H._credit_cache = None
        return {"n": len(H.hist_orders)}

    # ------------------------------------------------------------ #15 匹配
    @app.get("/api/match/weights")
    def weights():
        return H.weights

    @app.post("/api/match/weights")
    def set_weights(body: dict):
        w = {k: max(0.0, float(body.get(k, H.weights[k]))) for k in matching.DEFAULT_WEIGHTS}
        tot = sum(w.values()) or 1
        H.weights = {k: round(v / tot, 3) for k, v in w.items()}
        H.s.put("match_weights", H.weights)
        return H.weights

    @app.post("/api/match/preview")
    def preview(body: dict):
        req = body.get("as", "lin")
        st = H.students[req]
        now = H.now()
        if body.get("hm"):
            h, m = map(int, body["hm"].split(":"))
            now = now.replace(hour=h, minute=m)
        card = parse.parse(body.get("text", "帮我带份饭"), st["building"], now)
        ranked = matching.rank([v for v in H.students.values()], card, st, now, H.credits(), H.actives(), set(), H.weights,
                               {k: H.accept_rate(k) for k in H.students})
        rounds = []
        asked: set = set()
        for rno in range(1, 4):
            rk = matching.rank([v for v in H.students.values()], card, st, now, H.credits(), H.actives(), asked, H.weights,
                               {k: H.accept_rate(k) for k in H.students})
            ch, _ = matching.pick_round(rk, rno)
            rounds.append({"round": rno, "radius": matching.ROUND_RADIUS[rno - 1], "chosen": [c["id"] for c in ch]})
            asked |= {c["id"] for c in ch}
        return {"card": card, "ranked": ranked, "rounds": rounds, "weights": H.weights, "now": now.isoformat(timespec="minutes")}

    BENCH = [
        ("lin", "11:40", "帮我从二食堂带一份热干面到1栋楼下，12点半前，给8积分"),
        ("qiao", "11:50", "谁能帮我带份饭，半小时内"),
        ("chen", "12:10", "帮我去快递站取个快递送到3栋，一小时内，5积分"),
        ("zhou", "13:20", "下午两点前帮我打印两份简历送到图书馆，给4积分"),
        ("su", "15:50", "帮我买杯奶茶送到5栋，四十分钟内，给六块"),
        ("jiang", "17:40", "晚饭帮我从三食堂带份盖浇饭回6栋，给7积分"),
        ("ye", "18:05", "能帮我取个包裹吗，快递站到7栋，8点前，6积分"),
        ("xu", "20:50", "帮我从超市带两瓶水到8栋，半小时内，3积分"),
        ("tang", "12:20", "教学楼A附近谁能帮我从一食堂带个煎饼，20分钟内，给5积分"),
        ("shen", "21:10", "帮我打印一份实验报告送到2栋楼下，九点半前，给4积分"),
    ]

    @app.post("/api/match/bench")
    def bench(body: dict):
        """一键 10 条导师式求助（也可传入自定义 10 条），并和“随机每轮问 3 人”对比。"""
        items = body.get("items") or [{"as": a, "hm": h, "text": t} for a, h, t in BENCH]
        extra = int(body.get("random", 0))
        res = []
        base = H.now()
        cr = H.credits()
        ar = {k: H.accept_rate(k) for k in H.students}
        pop = [v for v in H.students.values()]
        for i, it in enumerate(items):
            st = H.students[it["as"]]
            h, m = map(int, (it.get("hm") or base.strftime("%H:%M")).split(":"))
            now = base.replace(hour=h, minute=m)
            card = parse.parse(it["text"], st["building"], now)
            tid = f"bench{i}:{it['text']}"
            smart = matching.simulate_request(pop, card, st, now, cr, H.weights, ar, tid)
            rand = matching.simulate_request(pop, card, st, now, cr, H.weights, ar, tid, "random")
            res.append({"as": it["as"], "tuntun": st["tuntun"], "hm": f"{h:02d}:{m:02d}", "text": it["text"], "card": card,
                        "smart": smart, "random": {"ok": rand["ok"], "rounds": rand["rounds"]}})
        ok = [r for r in res if r["smart"]["ok"]]

        def avg(lst, key):
            v = [r[key]["rounds"] if r[key]["ok"] else matching.MAX_ROUNDS + 1 for r in lst]
            return round(sum(v) / max(1, len(v)), 2)
        summary = {"n": len(res), "success": len(ok), "avg_rounds": avg(res, "smart"), "avg_rounds_random": avg(res, "random"),
                   "max_per_round": max((len(d["asked"]) for r in res for d in r["smart"]["detail"]), default=0),
                   "within3": sum(1 for r in res if r["smart"]["ok"] and r["smart"]["rounds"] <= 3)}
        big = None
        if extra:
            import random as _r
            rnd = _r.Random(15)
            texts = [t for _, _, t in BENCH]
            sm = rd = okc = 0
            for k in range(extra):
                st = rnd.choice([v for v in pop if not v.get("external")])
                now = base.replace(hour=rnd.choice([8, 10, 11, 12, 13, 15, 17, 18, 19, 20, 21]), minute=rnd.choice([0, 15, 30, 45]))
                card = parse.parse(rnd.choice(texts), st["building"], now)
                a = matching.simulate_request(pop, card, st, now, cr, H.weights, ar, f"r{k}")
                b = matching.simulate_request(pop, card, st, now, cr, H.weights, ar, f"r{k}", "random")
                sm += a["rounds"] if a["ok"] else matching.MAX_ROUNDS + 1
                rd += b["rounds"] if b["ok"] else matching.MAX_ROUNDS + 1
                okc += a["ok"]
            big = {"n": extra, "avg_rounds": round(sm / extra, 2), "avg_rounds_random": round(rd / extra, 2), "success": okc}
        return {"summary": summary, "items": res, "random_set": big, "weights": H.weights}

    # ------------------------------------------------------------ #16 性格与日记
    @app.post("/api/persona/test")
    def persona_test(body: dict):
        """一致性自动测试：同一情境下三种性格各生成 N 句，用只看措辞的风格检验器判别。"""
        from .diary import consistency_test
        return consistency_test(int(body.get("n", 20)))

    @app.post("/api/persona/preview")
    def persona_preview(body: dict):
        kw = {"item": "热干面", "pickup": "二食堂", "handoff": "3栋楼下", "time": "12:30", "fee": "8", "names": "禾禾豚、若若豚",
              "round": 1, "from_tt": "满满豚", "to_tt": "若若豚", "reason": "主人这会儿没空", "eta": 15, "status": "已经取到东西",
              "who": "若若豚", "changes": "跑腿费 8→10 积分", "delta": "2积分", "field": "宿舍号", "value": "楼栋是3栋", "score": 5}
        intents = body.get("intents") or ["card_ready", "offer", "accept", "decline", "refuse_info", "released"]
        return {p: [{"intent": i, "text": persona.say(i, p, seed=str(body.get("seed", "")), **kw)} for i in intents] for p in persona.PERSONAS}

    @app.get("/api/persona/live")
    def persona_live():
        """真实对话里的一致性：每只豚豚发出的每句话，风格检验器判出来是不是它自己的性格。"""
        rows = H.s.q("select val from messages order by seq desc limit 2000")
        tot = ok = 0
        per: dict = {}
        bad = []
        for r in rows:
            m = json.loads(r["val"])
            if not m.get("say") or m["from"] not in H.students:
                continue
            p = H.students[m["from"]]["persona"]
            got = persona.classify_style(m["say"])
            tot += 1
            ok += got == p
            d = per.setdefault(p, {"n": 0, "ok": 0})
            d["n"] += 1
            d["ok"] += got == p
            if got != p and len(bad) < 20:
                bad.append({"from": m["from"], "persona": p, "judged": got, "say": m["say"]})
        return {"n": tot, "ok": ok, "accuracy": round(ok / tot, 3) if tot else None, "per": per, "mismatch": bad}

    @app.get("/api/diary/{tid}")
    def diary(tid: str, request: Request):
        from .diary import make_diary
        sid = request.query_params.get("as")
        t = H.tasks.get(tid)
        if not t:
            raise HTTPException(404)
        if sid not in (t["requester"], t.get("helper"), "monitor"):
            raise HTTPException(403, "只有当事人能看日记")
        side = sid if sid != "monitor" else t["requester"]
        return make_diary(H, tid, side)

    @app.get("/api/diaries")
    def diaries(request: Request):
        sid = request.query_params.get("as")
        out = []
        for t in sorted(H.tasks.values(), key=lambda t: -t["created"]):
            if t["state"] in ("completed", "resolved", "expired", "disputed") and (sid in (t["requester"], t.get("helper")) or sid == "monitor"):
                out.append(H.task_brief(t, sid))
        return out

    return app


def serve(open_page: str = "/", port: int | None = None):
    import threading
    import webbrowser

    import uvicorn
    port = port or PORT
    host = os.environ.get("SAIG_HOST", "127.0.0.1")
    app = create_app()
    url = f"http://127.0.0.1:{port}{open_page}"
    print(f"\n  豚豚互助已启动：{url}")
    if host == "0.0.0.0":
        print(f"  同一 Wi-Fi 的手机打开：http://{lan_ip()}:{port}/ （首页有二维码）")
    else:
        print("  想让手机一起玩：先设置环境变量 SAIG_HOST=0.0.0.0 再启动")
    print("  （按 Ctrl+C 退出）\n")
    if host == "127.0.0.1" and os.environ.get("TUNTUN_NO_BROWSER") != "1":
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
