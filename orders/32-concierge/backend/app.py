"""#32 巴公房子中英文住客助手 — local web app (http://127.0.0.1:8032/).

Guest page  /          bilingual Q&A, history cards with sources, nearby schematic, one-tap front desk
Desk page   /desk      PIN login, live ticket queue (polling), accept / reply / done, QR for phones
Self-test   /selftest  runs the 20+20 question evaluation, redaction and hand-off flow live
"""
import os
import secrets
import socket
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException, Request, Response  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from saig import llm  # noqa: E402
from saig.server import make_app, run  # noqa: E402

import engine  # noqa: E402
import kb  # noqa: E402
import store  # noqa: E402

PORT = 8032
app = make_app(HERE, "#32 巴公房子中英文住客助手")
DESK_PIN = os.environ.get("CONCIERGE_PIN", "2468")   # fictional demo PIN; set your own in production
TOKENS: dict[str, str] = {}                           # desk session token -> staff name


@app.get("/desk")
def desk_page():
    return FileResponse(HERE / "frontend" / "desk.html")


@app.get("/selftest")
def selftest_page():
    return FileResponse(HERE / "frontend" / "selftest.html")


@app.get("/health")
def health():
    return {"ok": True, "order": "32", "kb_entries": len(kb.FAQ), "llm": llm.status(), "db": str(store.db_path().name)}


@app.get("/api/kb")
def kb_data():
    return {"history": [{"year": h["year"], "title_zh": h["title_zh"], "title_en": h["title_en"],
                         "lines": [{"zh": z, "en": e, "src": s} for z, e, s in h["lines"]]} for h in kb.HISTORY],
            "sources": kb.SOURCES, "nearby": kb.NEARBY, "rules": kb.RULES, "rules_label": kb.RULES_LABEL,
            "quick": kb.QUICK, "emergency": kb.EMERGENCY_NUMBERS, "llm": llm.status()}


# ------------------------------------------------------------------ guest side
def _reason(ans: dict) -> str:
    if ans.get("urgent"):
        return {"fire": "紧急：火情", "medical": "紧急：医疗", "police": "紧急：治安"}[ans["urgent"]]
    if ans["intent"] == "unknown":
        return "助手无把握，转人工"
    return {"booking_price": "房价/房态（实时信息）", "refund_complaint": "退款/投诉", "repair_lost": "报修/失物",
            "medical_nonurgent": "身体不适", "human": "住客要求人工"}.get(ans["intent"], "住客请求")


@app.post("/api/chat")
def chat(body: dict):
    text = str(body.get("text", ""))[:500].strip()
    if not text:
        raise HTTPException(400, "empty")
    ans = engine.answer(text, body.get("lang"))
    sid = store.ensure_conv(body.get("sid"), ans["lang"])
    meta_g = {"redacted": ans["redacted"]}
    gmsg = store.add_message(sid, "guest", ans["clean_text"], meta_g)
    out = {"sid": sid, "guest_msg": gmsg, "ticket": None}
    t = store.open_ticket(sid)
    if t and t["status"] == "accepted" and not ans.get("urgent"):
        # a colleague is already talking with this guest: the bot steps back
        note = {"zh": "已转给正在为您服务的前台同事。", "en": "Passed straight to the colleague who's helping you."}[ans["lang"]]
        out["answer"] = {"lang": ans["lang"], "intent": "to_staff", "answer": note, "sources": [], "handoff": False,
                         "warning": ans.get("warning")}
        out["bot_msg"] = store.add_message(sid, "system", note, {"intent": "to_staff"})
        out["ticket"] = t
        return out
    if isinstance(body.get("history"), list):
        ans["_history"] = body["history"]
    ans = engine.polish(ans)
    ans.pop("_history", None)
    if ans["handoff"]:
        t, _ = store.create_ticket(sid, ans["lang"], _reason(ans), body.get("room", ""), ans.get("urgent"), ans["clean_text"])
        out["ticket"] = t
    meta = {k: ans.get(k) for k in ("intent", "confidence", "sources", "rules", "estimate", "handoff",
                                    "suggest_handoff", "urgent", "emergency", "warning", "lang", "polished", "by", "model")}
    out["bot_msg"] = store.add_message(sid, "bot", ans["answer"], meta)
    ans.pop("clean_text", None)
    out["answer"] = ans
    return out


@app.post("/api/handoff")
def handoff(body: dict):
    lang = body.get("lang") if body.get("lang") in ("zh", "en") else "zh"
    sid = store.ensure_conv(body.get("sid"), lang)
    note, n = engine.redact(str(body.get("note", ""))[:300], lang)
    if note.strip():
        store.add_message(sid, "guest", note, {"redacted": n})
    last = [m for m in store.messages(sid) if m["role"] == "guest"]
    summary = last[-1]["text"] if last else ("住客点击“联系前台”" if lang == "zh" else "Guest tapped 'Talk to front desk'")
    t, created = store.create_ticket(sid, lang, "住客点击“联系前台”", body.get("room", ""), None, summary)
    if body.get("room") and t["room"] != store.clean_room(body.get("room")):
        store.set_room(t["id"], body.get("room"))
        t = store.get_ticket(t["id"])
    msg = {"zh": "已为您联系前台，消息已送达。前台接单后会在这里回复您。", "en": "Your message is with the front desk. A colleague will reply right here once they pick it up."}[lang]
    if created:
        store.add_message(sid, "system", msg, {"ticket": t["id"]})
    return {"sid": sid, "ticket": t, "created": created, "warning": engine.MSG["redacted"][lang] if n else None}


@app.get("/api/conv/{sid}")
def conv(sid: str, after: int = 0):
    return {"sid": sid, "messages": store.messages(sid, after), "ticket": store.latest_ticket(sid)}


@app.post("/api/ticket/{tid}/rate")
def rate(tid: int, body: dict):
    return {"ok": store.rate(tid, str(body.get("sid", "")), int(body.get("stars", 5)))}


# ------------------------------------------------------------------ desk side
def _staff(req: Request) -> str:
    tok = req.cookies.get("desk") or req.headers.get("x-desk-token", "")
    if tok not in TOKENS:
        raise HTTPException(401, "请先输入前台 PIN 登录")
    return TOKENS[tok]


@app.post("/api/desk/login")
def desk_login(body: dict, response: Response):
    if str(body.get("pin", "")) != DESK_PIN:
        time.sleep(0.5)
        raise HTTPException(401, "PIN 不正确")
    tok = secrets.token_urlsafe(16)
    TOKENS[tok] = (str(body.get("staff") or "前台值班（虚构）"))[:20]
    response.set_cookie("desk", tok, httponly=True, samesite="lax", max_age=12 * 3600)
    return {"ok": True, "staff": TOKENS[tok], "token": tok}


@app.get("/api/desk/tickets")
def desk_tickets(req: Request):
    staff = _staff(req)
    ts = store.tickets()
    for t in ts:
        t["context"] = store.messages(t["sid"])[-20:]
    return {"staff": staff, "tickets": ts, "stats": store.stats(), "now": time.time()}


@app.post("/api/desk/tickets/{tid}/accept")
def desk_accept(tid: int, req: Request):
    staff = _staff(req)
    t = store.accept(tid, staff)
    if not t:
        raise HTTPException(404)
    note = {"zh": f"前台已接单（{staff}），请稍候。", "en": f"The front desk has picked this up ({staff}) — one moment please."}[t["lang"] or "zh"]
    store.add_message(t["sid"], "system", note, {"ticket": tid, "status": "accepted"})
    return t


@app.post("/api/desk/tickets/{tid}/reply")
def desk_reply(tid: int, body: dict, req: Request):
    staff = _staff(req)
    t = store.get_ticket(tid)
    if not t:
        raise HTTPException(404)
    if t["status"] == "sent":
        desk_accept(tid, req)
    text = engine.ad_safe(str(body.get("text", ""))[:600]).strip()
    if not text:
        raise HTTPException(400, "empty")
    store.add_message(t["sid"], "staff", text, {"staff": staff, "ticket": tid})
    store.mark_reply(tid)
    return store.get_ticket(tid)


@app.post("/api/desk/tickets/{tid}/done")
def desk_done(tid: int, req: Request):
    _staff(req)
    t = store.done(tid)
    if not t:
        raise HTTPException(404)
    note = {"zh": "前台已将此事标记为“已处理”。还有需要随时再找我们，也欢迎给这次服务打个分。",
            "en": "The front desk has marked this as resolved. Reach out any time — and we'd love a quick rating."}[t["lang"] or "zh"]
    store.add_message(t["sid"], "system", note, {"ticket": tid, "status": "done"})
    return t


def _lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


@app.get("/api/qr")
def qr(req: Request, target: str = "desk"):
    import segno
    host = req.headers.get("host", f"127.0.0.1:{PORT}")
    if host.startswith(("127.", "localhost")):
        host = f"{_lan_ip()}:{PORT}"
    path = "/desk" if target == "desk" else "/"
    url = f"http://{host}{path}"
    svg = segno.make(url, error="m").svg_inline(scale=4, dark="#3b2416", omitsize=True)
    lan_open = os.environ.get("SAIG_HOST", "127.0.0.1") == "0.0.0.0"
    return {"url": url, "svg": svg, "lan_open": lan_open}


# ------------------------------------------------------------------ self-test
@app.get("/api/selftest")
def selftest():
    import evaluate
    from fastapi.testclient import TestClient
    client = TestClient(app)
    res = evaluate.run_eval(client)
    store.purge(res["handoff"].get("sids", []))    # self-test tickets never stay in the real desk queue
    return res


if __name__ == "__main__":
    run(app, PORT)
