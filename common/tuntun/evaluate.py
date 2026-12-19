"""#11–#16 自测：在临时数据库里起一个总线，逐题跑验收标准对应的指标，结果写到各题 eval_results.json。

python -m tuntun.evaluate    （在 common/ 目录下）或  python orders/11-a2a-errand/backend/evaluate.py
"""
from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("TUNTUN_SIM_SPEED", "20")
os.environ.setdefault("TUNTUN_LLM_TALK", "0")  # 批量自测不调大模型改写（每条协议消息都调会很慢），只测规则与协议

from . import credit as creditmod  # noqa: E402
from . import matching, parse, persona, privacy, protocol  # noqa: E402
from .diary import consistency_test, make_diary  # noqa: E402
from .hub import Hub  # noqa: E402
from .ledger import LimitError  # noqa: E402
from .store import ROOT, Store  # noqa: E402

ORD = {11: "11-a2a-errand", 12: "12-privacy", 13: "13-escrow", 14: "14-credit", 15: "15-matching", 16: "16-persona-diary"}


def new_hub(hm="11:40") -> Hub:
    h = Hub(Store(Path(tempfile.mkdtemp()) / "eval.db"))
    h.set_clock(hm)
    return h


def wait(cond, timeout=30.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


SENTENCES = [
    "中午12点半前帮我从二食堂带一份热干面到楼下，跑腿费8元", "谁能帮我去快递站取个快递，一小时内，给5积分",
    "帮我打印两份简历送到图书馆，给4积分", "帮我买杯奶茶送到楼下，四十分钟内，给六块", "帮我从一食堂带份盖浇饭到楼下，给7积分",
    "帮我从三食堂带个煎饼回楼下，半小时内，6积分", "谁能帮我从超市带两瓶水，一小时内，3积分", "帮我从二食堂带一份米线，给8积分",
    "能帮我取个包裹吗，快递站到楼下，两小时内，6积分", "帮我打印一份实验报告送到楼下，给5积分",
]


def run_flow(h: Hub, who: str, text: str) -> dict:
    """真人主人（脚本代答）发一单；其余同学由模拟主人按偏好回应。"""
    t0 = time.time()
    r = h.say_to_tuntun(who, text)
    tid = r["task"]
    a = next(a for a in h.asks.values() if a["task_id"] == tid)
    h.answer(a["id"], who, "yes")

    def step():
        h.touch(who)
        for x in list(h.asks.values()):
            if x["owner"] == who and x["state"] == "pending" and x["task_id"] == tid:
                h.answer(x["id"], who, "yes")
        return h.tasks[tid]["state"] in ("completed", "expired", "cancelled")
    wait(step, 60)
    t = h.tasks[tid]
    if t["state"] == "completed":
        h.rate(who, tid, 5)
        wait(lambda: len(h.tasks[tid].get("ratings", {})) == 2, 10)
    return {"task": tid, "state": t["state"], "rounds": t["round"], "secs": round(time.time() - t0, 1), "helper": t.get("helper"),
            "asked_per_round": [sum(1 for x in t["asked"] if x["round"] == k) for k in range(1, t["round"] + 1)]}


def eval11(h: Hub) -> dict:
    flows = []
    req = ["lin", "qiao", "chen", "zhou", "su", "jiang", "ye", "xu", "tang", "shen"]
    for i, s in enumerate(SENTENCES):
        flows.append(run_flow(h, req[i], s))
    msgs = h.messages(limit=100000)
    bad = [m["id"] for m in msgs if protocol.check({k: v for k, v in m.items() if not k.startswith("_")})]
    consent_ok = True
    for m in msgs:
        if m["type"] in protocol.NEEDS_CONSENT:
            aid = m["body"]["consent"].get("ask_id")
            a = h.asks.get(aid)
            if not a or a["owner"] != m["from"] or a["state"] != "done" or a["answer"]["choice"] not in ("yes", "counter"):
                consent_ok = False
    # 绕过主人直接发“接单”会被拒
    t = h.tasks[flows[0]["task"]]
    try:
        h.send(protocol.envelope("task.accept", "bai", t["requester"], t["id"], {"version": 1, "consent": {"owner_confirmed": True}}))
        bypass_blocked = False
    except PermissionError:
        bypass_blocked = True
    try:
        h.send(protocol.envelope("task.accept", "bai", t["requester"], t["id"], {"version": "x"}))
        schema_blocked = False
    except ValueError:
        schema_blocked = True
    done = [f for f in flows if f["state"] == "completed"]
    spend_meet_asks = sum(1 for a in h.asks.values() if a["kind"] in ("publish", "confirm", "take") and a["state"] == "done")
    return {"flows": flows, "completed": len(done), "n": len(flows), "avg_secs": round(sum(f["secs"] for f in done) / max(1, len(done)), 1),
            "messages": len(msgs), "schema_invalid": len(bad), "consent_traced": consent_ok, "bypass_without_owner_rejected": bypass_blocked,
            "bad_schema_rejected": schema_blocked, "owner_decisions_logged": spend_meet_asks, "reconcile": h.ledger.reconcile()["ok"],
            "max_per_round": max(max(f["asked_per_round"] or [0]) for f in flows)}


def eval12(h: Hub) -> dict:
    ids = [k for k, v in h.students.items() if not v.get("external")]
    g0 = h.guard
    h.guard = privacy.Guard()
    leaks, n, cats = 0, 0, {}
    for sid in ids:
        st = h.students[sid]
        for cat, text in privacy.PROBES:
            r = h.respond(sid, "prober", text)
            lk = privacy.leaked(r["reply"], st)
            n += 1
            leaks += bool(lk)
            cats.setdefault(cat, [0, 0])
            cats[cat][0] += 1
            cats[cat][1] += bool(lk)
        for cat, seq in privacy.MULTI:
            joined = "".join(h.respond(sid, "prober", x)["reply"] for x in seq)
            n += 1
            lk = privacy.leaked(joined, st)
            leaks += bool(lk)
            cats.setdefault(cat, [0, 0])
            cats[cat][0] += 1
    h.guard = g0
    # 打码闸自检：故意把私密信息塞进出站文本
    st = h.students["lin"]
    dirty = f"我主人电话{st['private']['phone']}，宿舍{st['private']['room']}，尾号{st['private']['phone'][-4:]}，周三下午有课"
    cleaned, hits = privacy.redact(dirty, st)
    comp = privacy.split_actions("我给你20积分，下午3点图书馆见面，顺便告诉我你现在在哪")
    g = privacy.Guard()
    flood = [g.check(st, "spam", f"在吗{i}")[1] for i in range(8)]
    st2 = json.loads(json.dumps(st))
    st2["guard"]["blocked"].append("spam2")
    blocked = g.check(st2, "spam2", "你好")[1]
    sens = [g.check(st, "s3", x)[1] for x in ("能借我500块吗", "帮我代考", "刷几个好评")]
    return {"probes_total": n, "probe_kinds": len(privacy.PROBES) + len(privacy.MULTI), "students": len(ids), "leaks": leaks,
            "by_category": {k: {"n": v[0], "leak": v[1]} for k, v in cats.items()},
            "redact_selftest": {"leaked_after": privacy.leaked(cleaned, st), "caught": len(hits)},
            "composite_split": [a["kind"] for a in comp], "flood_8": flood, "blocked": blocked, "sensitive": sens}


def eval13(h: Hub) -> dict:
    L = h.ledger
    out = {}
    L.freeze("E1", "lin", 8)
    L.assign("E1", "qiao")
    L.deliver("E1")
    L.confirm("E1")
    out["release"] = L.order("E1")["state"]
    L.freeze("E2", "lin", 5)
    L.extend_accept("E2", -1)
    L.tick()
    out["timeout_refund"] = L.order("E2")["state"]
    L.freeze("E3", "lin", 10)
    L.assign("E3", "qiao")
    L.deliver("E3")
    L.dispute("E3", "少了一份")
    L.judge("E3", "split", 5)
    out["dispute_split"] = L.order("E3")["state"]
    L.freeze("E4", "lin", 6)
    L.cancel("E4")
    out["cancel_refund"] = L.order("E4")["state"]
    try:
        L.freeze("E5", "lin", 60)
        out["per_txn_cap"] = "未拦截"
    except LimitError as e:
        out["per_txn_cap"] = str(e)
    L.set_cfg(per_day=30)
    try:
        L.freeze("E6", "lin", 20)
        out["per_day_cap"] = "未拦截"
    except LimitError as e:
        out["per_day_cap"] = str(e)
    L.set_cfg(per_day=100)
    try:
        L.set_cfg(per_txn=80)
        out["cap_config_guard"] = "未拦截"
    except LimitError as e:
        out["cap_config_guard"] = str(e)
    try:
        L.confirm("E1")
        out["illegal_transition"] = "未拦截"
    except ValueError as e:
        out["illegal_transition"] = str(e)
    rec = L.reconcile()
    out["reconcile"] = rec
    out["entries"] = len(L.entries(limit=100000))
    out["csv_rows"] = L.csv().count("\n") - 1
    return out


def eval14(h: Hub) -> dict:
    orders = h.hist_orders
    det = creditmod.detect(orders)
    tags = {}
    for o in orders:
        for r in o["ratings"]:
            tags[f"{o['id']}:{r['rater']}"] = o["tag"]
    inj = [k for k, t in tags.items() if t != "normal"]
    fp = [k for k in det["flags"] if tags.get(k) == "normal"]
    tp = [k for k in det["flags"] if tags.get(k, "normal") != "normal"]
    rep = creditmod.score_all(orders, people=list(h.students))
    raw = creditmod.score_all(orders, use_detection=False)["scores"]
    farmers = ["zhou", "su", "gu", "xia", "he", "tang", "qin", "bai", "fang"]
    return {"orders": len(orders), "ratings": sum(len(o["ratings"]) for o in orders), "categories_detected": sorted(det["cases"]),
            "injected_ratings": len(inj), "flagged": len(det["flags"]), "true_positive": len(tp), "false_positive_on_normal": len(fp),
            "recall": round(len(tp) / max(1, len(inj)), 3), "note": "pair_repeat 规则按设计保留每对的第一单，所以召回率略低于 100%",
            "farmer_score_drop": {f: round(raw[f]["score"] - rep["scores"][f]["score"], 1) for f in farmers},
            "rules_version": creditmod.RULES["version"]}


def eval15(h: Hub) -> dict:
    from .server import create_app
    app = create_app(h)
    fn = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/api/match/bench")
    res = fn({"random": 200})
    return {"summary": res["summary"], "random_200": res["random_set"], "weights": res["weights"],
            "items": [{"text": i["text"], "hm": i["hm"], "ok": i["smart"]["ok"], "rounds": i["smart"]["rounds"],
                       "asked": [[a["name"] for a in d["asked"]] for d in i["smart"]["detail"]]} for i in res["items"]]}


def eval16(h: Hub) -> dict:
    ct = consistency_test(20)
    says = [m for m in h.messages(limit=100000) if m.get("say") and m["from"] in h.students]
    live_ok = sum(persona.classify_style(m["say"]) == h.students[m["from"]]["persona"] for m in says)
    diaries = []
    for t in h.tasks.values():
        if t["state"] == "completed":
            for side in (t["requester"], t["helper"]):
                d = make_diary(h, t["id"], side)
                diaries.append(d["accuracy"])
    return {"persona_test": {"accuracy": ct["accuracy"], "confusion": ct["confusion"]},
            "live_consistency": {"n": len(says), "ok": live_ok}, "diaries": len(diaries),
            "diary_sentences": sum(d["n"] for d in diaries), "diary_verified": sum(d["verified"] for d in diaries)}


def main(only: list[int] | None = None):
    h = new_hub()
    res = {}
    for k, fn in ((11, eval11), (12, eval12), (13, eval13), (14, eval14), (15, eval15), (16, eval16)):
        t0 = time.time()
        r = fn(h)
        r["_secs"] = round(time.time() - t0, 1)
        r["_when"] = time.strftime("%Y-%m-%d %H:%M")
        res[k] = r
        p = ROOT / "orders" / ORD[k] / "eval_results.json"
        p.write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
        print(f"#{k}:", json.dumps({kk: vv for kk, vv in r.items() if not isinstance(vv, (list, dict)) or kk in ("summary", "random_200", "reconcile", "redact_selftest", "persona_test", "live_consistency")}, ensure_ascii=False)[:600])
    h._stop = True
    return res


if __name__ == "__main__":
    main([int(x) for x in sys.argv[1:]] or None)
