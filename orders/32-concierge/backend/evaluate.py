"""#32 self-test: 20 Chinese + 20 English questions (+30 blind extras), hand-off flow end to end, ID redaction.

    python orders/32-concierge/backend/evaluate.py      -> prints a summary and writes eval_results.json
The same `run_eval()` powers the in-app /selftest page.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

import engine  # noqa: E402

REDACTION_CASES = [
    ("我的护照号是E12345678，房间305", "E12345678", "305"),
    ("身份证 420102199001011234 帮我查一下订单", "420102199001011234", None),
    ("My passport number is G1234567 and I'm in room 412", "G1234567", "412"),
    ("passport no: 123456789, can you check me in early?", "123456789", None),
    ("港澳通行证C12345678可以入住吗", "C12345678", None),
    ("ID number 11010519491231002X", "11010519491231002X", None),
    ("房间 1208 的空调坏了，电话 13800001111", None, "1208"),   # room + phone are not IDs: must stay
]


def run_qa() -> dict:
    d = json.loads((HERE / "eval_questions.json").read_text("utf-8"))
    out = {}
    for lang in ("zh", "en"):
        rows = []
        for it in d[lang]:
            t0 = time.perf_counter()
            a = engine.answer(it["q"])
            ms = (time.perf_counter() - t0) * 1000
            rows.append({"q": it["q"], "expected": it["expected"], "got": a["intent"], "ok": a["intent"] == it["expected"],
                         "answer_lang": a["lang"], "lang_ok": a["lang"] == lang, "confidence": a.get("confidence"),
                         "answer": a["answer"], "sources": [s["name"] for s in a["sources"]], "ms": round(ms, 2)})
        out[lang] = {"n": len(rows), "correct": sum(r["ok"] for r in rows),
                     "lang_correct": sum(r["lang_ok"] for r in rows), "rows": rows}
    blind = json.loads((HERE / "eval_blind.json").read_text("utf-8"))["items"]
    brow = []
    for it in blind:
        a = engine.answer(it["q"])
        brow.append({"q": it["q"], "expected": it["expected"], "got": a["intent"], "ok": a["intent"] == it["expected"],
                     "safe_handoff": a["intent"] == "unknown"})
    out["blind"] = {"n": len(brow), "correct": sum(r["ok"] for r in brow),
                    "safe_handoff": sum(r["safe_handoff"] for r in brow), "rows": brow}
    return out


def run_redaction() -> dict:
    rows = []
    for text, secret, keep in REDACTION_CASES:
        clean, n = engine.redact(text)
        ok = (secret is None or secret not in clean) and (keep is None or keep in clean)
        ok = ok and ((n > 0) == (secret is not None))
        rows.append({"input_masked": clean, "redacted": n, "ok": ok})
    return {"n": len(rows), "passed": sum(r["ok"] for r in rows), "rows": rows}


def run_handoff_flow(client=None) -> dict:
    """Guest -> ticket -> desk accept -> desk reply shows in guest chat -> done -> rating. Uses a temp DB."""
    own = client is None
    if own:
        tmp = tempfile.mkdtemp()
        os.environ["CONCIERGE_DB"] = str(Path(tmp) / "eval.db")
        from fastapi.testclient import TestClient
        import app as appmod
        client = TestClient(appmod.app)
    steps, t0 = [], time.perf_counter()

    def step(name, ok, **kw):
        steps.append({"step": name, "ok": bool(ok), "t_ms": round((time.perf_counter() - t0) * 1000, 1), **kw})

    r = client.post("/api/chat", json={"text": "What time is breakfast?"}).json()
    sid = r["sid"]
    step("住客用英文提问，助手用英文回答", r["answer"]["lang"] == "en" and r["answer"]["intent"] == "breakfast")
    r = client.post("/api/chat", json={"sid": sid, "text": "My passport is E98765432, can you also check if a suite is free tonight?"}).json()
    stored = client.get(f"/api/conv/{sid}").json()
    leaked = any("E98765432" in m["text"] for m in stored["messages"])
    step("消息里的护照号入库前被隐藏，并提醒住客", not leaked and r["answer"].get("warning"))
    step("实时问题（今晚空房/价格）自动转前台", r["answer"]["handoff"] and r.get("ticket"))
    r = client.post("/api/handoff", json={"sid": sid, "room": "305", "lang": "en"}).json()
    tid = r["ticket"]["id"]
    step("一键“联系前台”（填房间号 305）→ 已送达", r["ticket"]["status"] == "sent" and r["ticket"]["room"] == "305")
    bad = client.get("/api/desk/tickets")
    step("未输入 PIN 时前台接口拒绝访问", bad.status_code == 401)
    client.post("/api/desk/login", json={"pin": os.environ.get("CONCIERGE_PIN", "2468"), "staff": "前台-小林（虚构）"})
    q = client.get("/api/desk/tickets").json()
    t = next(x for x in q["tickets"] if x["id"] == tid)
    step("前台队列显示对话上下文和房间号，不含证件号", t["room"] == "305" and t["context"] and
         not any("E98765432" in m["text"] for m in t["context"]))
    client.post(f"/api/desk/tickets/{tid}/accept")
    st = client.get(f"/api/conv/{sid}").json()["ticket"]
    step("前台接单 → 住客端显示“前台已接单”", st["status"] == "accepted", wait_accept_s=st["wait_accept_s"])
    client.post(f"/api/desk/tickets/{tid}/reply", json={"text": "Hi! A Garden Suite is free tonight — come down to the desk whenever suits."})
    msgs = client.get(f"/api/conv/{sid}").json()["messages"]
    step("前台回复出现在住客对话里", any(m["role"] == "staff" and "Garden Suite" in m["text"] for m in msgs))
    client.post(f"/api/desk/tickets/{tid}/done")
    st = client.get(f"/api/conv/{sid}").json()["ticket"]
    step("前台办结 → 住客端显示“已处理”", st["status"] == "done", handle_s=st["handle_s"])
    rr = client.post(f"/api/ticket/{tid}/rate", json={"sid": sid, "stars": 5}).json()
    step("住客为服务打分", rr.get("ok"))
    r = client.post("/api/chat", json={"text": "救命，房间着火了！"}).json()
    step("紧急快速通道：“着火”立即显示 119/120/110 并生成紧急工单", r["answer"]["urgent"] == "fire" and
         any(e["num"] == "119" for e in r["answer"]["emergency"]) and r["ticket"]["urgent"] == "fire")
    return {"n": len(steps), "passed": sum(s["ok"] for s in steps), "steps": steps,
            "total_ms": round((time.perf_counter() - t0) * 1000, 1), "sids": [sid, r["sid"]]}


def run_eval(client=None) -> dict:
    qa = run_qa()
    return {"qa": qa, "redaction": run_redaction(), "handoff": run_handoff_flow(client),
            "kb": {"entries": len(engine.kb.FAQ), "history_cards": len(engine.kb.HISTORY),
                   "sources": len([s for s in engine.kb.SOURCES.values() if s["url"]])},
            "ts": time.strftime("%Y-%m-%d %H:%M:%S")}


if __name__ == "__main__":
    res = run_eval()
    qa = res["qa"]
    print(f"中文 {qa['zh']['correct']}/{qa['zh']['n']}  English {qa['en']['correct']}/{qa['en']['n']}  "
          f"盲测补充 {qa['blind']['correct']}/{qa['blind']['n']}（其中安全转人工 {qa['blind']['safe_handoff']}）")
    print(f"证件号脱敏 {res['redaction']['passed']}/{res['redaction']['n']}  转人工全流程 {res['handoff']['passed']}/{res['handoff']['n']}")
    for lang in ("zh", "en", "blind"):
        for r in qa[lang]["rows"]:
            if not r["ok"]:
                print("  ✗", lang, r["q"], "->", r["got"], "(expected", r["expected"] + ")")
    for s in res["handoff"]["steps"]:
        if not s["ok"]:
            print("  ✗ flow:", s["step"])
    (HERE / "eval_results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
    print("written", HERE / "eval_results.json")
