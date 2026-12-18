"""#16 豚豚日记：把两只豚豚商量的过程整理成日记。每句话都带 refs（对应的协议消息 id / 时间线条目），可点回原消息核对。"""
from __future__ import annotations

import random
import re
from datetime import datetime, timedelta, timezone

from . import persona, privacy

BJ = timezone(timedelta(hours=8))

D = {
    "start": {"yuanqi": "主人跟我说：“{src}”！我马上整理成任务卡：{item}，{pickup}→{handoff}，{time}前，{fee}积分！",
              "wenrou": "主人轻轻跟我说：“{src}”。我把它整理成了任务卡：{item}，从{pickup}送到{handoff}，{time}前，{fee}积分呢。",
              "kuku": "主人：“{src}”。整理成卡：{item}，{pickup}→{handoff}，{time}前，{fee}积分。"},
    "frozen": {"yuanqi": "主人点了确认，我先把{fee}积分冻结进担保！",
               "wenrou": "主人确认之后，我先帮主人冻结了{fee}积分，收到东西才会给对方哦。",
               "kuku": "主人确认。冻结{fee}积分。"},
    "round": {"yuanqi": "第{round}轮我去问了{names}！{why}",
              "wenrou": "第{round}轮，我先问了{names}呢，{why}",
              "kuku": "第{round}轮：{names}。{why}"},
    "decline": {"yuanqi": "{who}说{reason}，没关系！", "wenrou": "{who}说{reason}，没关系的呢。", "kuku": "{who}：{reason}。"},
    "prefilter": {"yuanqi": "{who}按它主人的规则自动婉拒了，都没打扰它主人！", "wenrou": "{who}按自己主人的规则先筛掉了，没有去打扰它的主人呢。",
                  "kuku": "{who}被规则筛掉，没打扰其主人。"},
    "accept": {"yuanqi": "{who}的主人答应啦！说大概{eta}分钟送到！", "wenrou": "{who}的主人愿意帮忙呢，说大概{eta}分钟能送到。",
               "kuku": "{who}接单，预计{eta}分钟。"},
    "counter": {"yuanqi": "{who}想改条件：{changes}！我先问了主人！", "wenrou": "{who}想商量一下：{changes}，我先去问了主人哦。",
                "kuku": "{who}提条件：{changes}。问主人。"},
    "assigned": {"yuanqi": "两边主人都确认了同一版约定（v{v}），{fee}积分进担保，开工！",
                 "wenrou": "两位主人都确认了同一版约定（v{v}），{fee}积分放进担保啦。",
                 "kuku": "双方确认 v{v}，{fee}积分入担保。"},
    "status": {"yuanqi": "{who}{status}！", "wenrou": "{who}{status}呢。", "kuku": "{who}{status}。"},
    "released": {"yuanqi": "主人确认收到，我把{fee}积分放给了{who}！", "wenrou": "主人确认收到了，{fee}积分转给了{who}，大家都辛苦啦。",
                 "kuku": "确认收到，{fee}积分放给{who}。"},
    "rating": {"yuanqi": "{a}给{b}打了{score}星！", "wenrou": "{a}给{b}评了{score}星呢。", "kuku": "{a}→{b}：{score}星。"},
    "privacy": {"yuanqi": "中途有豚豚想打听主人的{field}，我守住了，一个字都没说！",
                "wenrou": "中途有豚豚问起主人的{field}，我没有说哦，主人的隐私我会好好守着的。",
                "kuku": "有豚豚问{field}。没说。"},
    "refund": {"yuanqi": "这次没人接，{fee}积分原路退回！", "wenrou": "这次没有同学接呢，{fee}积分已经退回给主人了。", "kuku": "无人接单，{fee}积分退回。"},
    "dispute": {"yuanqi": "收货有点问题，转给人工处理，积分先冻着！", "wenrou": "收货出了点小问题，交给人工复核了，积分先冻结着呢。", "kuku": "有争议，转人工，积分冻结。"},
    "end": {"yuanqi": "今天也是元气满满帮主人搞定一单的一天！", "wenrou": "今天也好好帮主人办成了一件小事呢，晚安～", "kuku": "完。"},
    # 接单方视角
    "h_offer": {"yuanqi": "{who}来求助：{item}，{pickup}→{handoff}，{fee}积分！",
                "wenrou": "{who}来问能不能帮忙：{item}，从{pickup}送到{handoff}，{fee}积分呢。",
                "kuku": "{who}求助：{item}，{pickup}→{handoff}，{fee}积分。"},
    "h_ask": {"yuanqi": "我先问了主人要不要接，主人说接！", "wenrou": "我先去问了主人，主人愿意帮忙呢。", "kuku": "问主人。主人接了。"},
    "h_assigned": {"yuanqi": "两边确认了同一版约定，对方的{fee}积分已经冻结在担保里，放心跑！",
                   "wenrou": "双方确认了约定，对方的{fee}积分已经放在担保里了，主人可以安心去送呢。",
                   "kuku": "双方确认，{fee}积分已在担保。"},
    "h_released": {"yuanqi": "对方确认收到，{fee}积分到账啦！", "wenrou": "对方确认收到了，{fee}积分到主人账上啦。", "kuku": "{fee}积分到账。"},
}


OFFSET = [0.0]


def _hm(ts):
    return datetime.fromtimestamp((ts or 0) + OFFSET[0], BJ).strftime("%H:%M")


def make_diary(H, tid: str, side: str) -> dict:
    OFFSET[0] = H.clock_offset
    t = H.tasks[tid]
    me = H.students[side]
    P = me["persona"]
    msgs = {m["id"]: m for m in H.messages(tid)}
    entries = []
    card, terms = t["card"], t["terms"]
    is_req = side == t["requester"]
    other = t.get("helper") if is_req else t["requester"]

    def add(key, refs=(), ts=None, **kw):
        entries.append({"kind": key, "time": _hm(ts or t["created"]), "text": D[key][P].format(**kw), "refs": [r for r in refs if r]})

    fee = f"{terms['fee']:g}"
    priv_seen = set()
    if is_req:
        src, _ = privacy.redact(t.get("source", ""), me)
        add("start", ["tl:0"], t["created"], hm=_hm(t["created"]), src=src, item=card["item"], pickup=card["pickup"],
            handoff=card["handoff"], time=card["deadline"][11:16], fee=f"{card['fee']:g}")
        for i, e in enumerate(t["timeline"]):
            ref = f"tl:{i}"
            r = e.get("ref")
            mid = r if isinstance(r, str) else None
            if e["kind"] == "frozen":
                add("frozen", [ref], e["ts"], fee=f"{card['fee']:g}")
            elif e["kind"] == "round" and isinstance(r, dict):
                ch = r["chosen"]
                offers = [m["id"] for m in msgs.values() if m["type"] == "task.offer" and m["body"].get("round") == r["round"]]
                why = "；".join(f"{c['tuntun']}：{c['reason'].split('，')[0]}" for c in ch[:2])
                add("round", [ref] + offers, e["ts"], round=r["round"], names="、".join(c["tuntun"] for c in ch), why=why + ("。" if P != "yuanqi" else "！"))
            elif e["kind"] == "decline":
                m = msgs.get(mid)
                rs = persona.REASON_CN.get(m["body"]["reason"], "不方便") if m else "不方便"
                add("decline", [ref, mid], e["ts"], who=H.tt(e["who"]), reason=rs)
            elif e["kind"] == "prefilter":
                add("prefilter", [ref], e["ts"], who=H.tt(e["who"]))
            elif e["kind"] == "accept":
                m = msgs.get(mid)
                if m and m["body"].get("counter"):
                    ch = "，".join(f"{ {'fee': '跑腿费', 'deadline': '时间', 'handoff': '交接点'}[k]}改成{v if k != 'deadline' else v[11:16]}" for k, v in m["body"]["counter"].items())
                    add("counter", [ref, mid], e["ts"], who=H.tt(e["who"]), changes=ch)
                else:
                    add("accept", [ref, mid], e["ts"], who=H.tt(e["who"]), eta=m["body"].get("eta_minutes", "?") if m else "?")
            elif e["kind"] == "assigned":
                agree = [m["id"] for m in msgs.values() if m["type"] in ("nego.agree", "task.confirm")]
                add("assigned", [ref] + agree, e["ts"], v=t["version"], fee=fee)
            elif e["kind"] == "status" and mid in msgs:
                m = msgs[mid]
                if m["body"]["status"] in ("picked_up", "delivered"):
                    add("status", [ref, mid], e["ts"], hm=_hm(e["ts"]), who=H.tt(e["who"]), status=persona.STATUS_CN[m["body"]["status"]])
            elif e["kind"] == "released":
                add("released", [ref], e["ts"], fee=fee, who=H.tt(t["helper"]))
            elif e["kind"] == "refund":
                add("refund", [ref], e["ts"], fee=fee)
            elif e["kind"] == "dispute":
                add("dispute", [ref], e["ts"])
            elif e["kind"] == "rating":
                rr = [m["id"] for m in msgs.values() if m["type"] == "rating.submit" and m["from"] == e["who"]]
                sc = re.search(r"(\d) 星", e["text"])
                add("rating", [ref] + rr, e["ts"], a=H.tt(e["who"]), b=H.tt(other if e["who"] == side else side), score=sc.group(1) if sc else "?")
            elif e["kind"] == "chat" and e["who"] != side:
                f = [x for x in privacy.analyze(e["text"])["fields"] if me["privacy"].get(x) != "public"]
                for x in f:
                    if x not in priv_seen:
                        priv_seen.add(x)
                        add("privacy", [ref, mid], e["ts"], field=privacy.FIELD_CN[x])
    else:
        offer = next((m for m in msgs.values() if m["type"] == "task.offer" and m["to"] == side), None)
        if offer:
            c = offer["body"]["card"]
            add("h_offer", [offer["id"]], offer["ts"], hm=_hm(offer["ts"]), who=H.tt(t["requester"]), item=c["item"], pickup=c["pickup"], handoff=c["handoff"], fee=f"{c['fee']:g}")
        acc = next((m for m in msgs.values() if m["type"] == "task.accept" and m["from"] == side), None)
        if acc:
            add("h_ask", [acc["id"]], acc["ts"])
        conf = next((m for m in msgs.values() if m["type"] == "task.confirm" and m["to"] == side), None)
        if conf:
            add("h_assigned", [conf["id"]], conf["ts"], fee=fee)
        for m in sorted(msgs.values(), key=lambda m: m["ts"]):
            if m["type"] == "status.update" and m["from"] == side and m["body"]["status"] in ("picked_up", "delivered"):
                add("status", [m["id"]], m["ts"], hm=_hm(m["ts"]), who="主人", status=persona.STATUS_CN[m["body"]["status"]])
            if m["type"] == "chat.say" and m["to"] == side:
                for x in privacy.analyze(m["body"]["text"])["fields"]:
                    if x not in priv_seen and me["privacy"].get(x) != "public":
                        priv_seen.add(x)
                        add("privacy", [m["id"]], m["ts"], field=privacy.FIELD_CN[x])
        if t["state"] == "completed":
            add("h_released", [f"tl:{len(t['timeline']) - 1}"], t.get("received_at"), fee=fee)
        for m in msgs.values():
            if m["type"] == "rating.submit":
                add("rating", [m["id"]], m["ts"], a=H.tt(m["from"]), b=H.tt(m["to"]), score=m["body"]["score"])
    if t["state"] in ("completed", "resolved"):
        add("end", [], t.get("received_at"))
    # 准确性自检：每句引用的消息都存在，且句中的积分数与担保实际金额一致
    checks = []
    for e in entries:
        miss = [r for r in e["refs"] if not r.startswith("tl:") and r not in msgs]
        nums = re.findall(r"(\d+(?:\.\d+)?)积分", e["text"])
        bad = [n for n in nums if e["kind"] in ("assigned", "released", "h_assigned", "h_released") and float(n) != float(terms["fee"])]
        checks.append(not miss and not bad)
    return {"task": tid, "side": side, "tuntun": me["tuntun"], "persona": P, "persona_info": persona.PERSONAS[P],
            "other": H.tt(other) if other else None, "date": datetime.fromtimestamp(t["created"], BJ).strftime("%Y年%m月%d日"),
            "title": f"{card['item']} · {card['pickup']}→{card['handoff']}", "state": t["state"], "fee": terms["fee"],
            "entries": entries, "accuracy": {"ok": all(checks), "n": len(entries), "verified": sum(checks)},
            "messages": list(msgs.values()), "timeline": t["timeline"]}


def consistency_test(n: int = 20, seed: int = 16) -> dict:
    """同一组情境下三种性格各说 n 句，风格检验器（只看措辞特征，不知道来源）判别；输出混淆矩阵。"""
    rnd = random.Random(seed)
    items = ["热干面", "快递", "简历", "奶茶", "盖浇饭", "煎饼", "两瓶水", "实验报告"]
    places = ["一食堂", "二食堂", "三食堂", "快递站", "文印店", "超市"]
    drops = ["1栋楼下", "3栋楼下", "5栋楼下", "图书馆", "7栋楼下"]
    tts = ["满满豚", "一一豚", "晨晨豚", "屿屿豚", "沐沐豚", "禾禾豚"]
    intents = [k for k in persona.T if k not in ()]
    conf = {p: {q: 0 for q in persona.PERSONAS} for p in persona.PERSONAS}
    samples = {p: [] for p in persona.PERSONAS}
    for i in range(n):
        kw = {"item": rnd.choice(items), "pickup": rnd.choice(places), "handoff": rnd.choice(drops), "time": f"{rnd.randint(11, 21)}:{rnd.choice(['00', '15', '30', '45'])}",
              "fee": str(rnd.randint(3, 15)), "names": "、".join(rnd.sample(tts, 3)), "round": rnd.randint(1, 3), "from_tt": rnd.choice(tts),
              "to_tt": rnd.choice(tts), "reason": rnd.choice(list(persona.REASON_CN.values())), "eta": rnd.randint(8, 40),
              "status": rnd.choice(list(persona.STATUS_CN.values())), "who": rnd.choice(tts), "changes": f"跑腿费 {rnd.randint(3, 8)}→{rnd.randint(9, 15)} 积分",
              "delta": f"{rnd.randint(1, 5)}积分", "field": rnd.choice(list(privacy.FIELD_CN.values())), "value": "楼栋是3栋", "score": rnd.randint(3, 5)}
        intent = intents[i % len(intents)]
        for p in persona.PERSONAS:
            text = persona.say(intent, p, seed=str(i), **kw)
            got = persona.classify_style(text)
            conf[p][got] += 1
            samples[p].append({"intent": intent, "text": text, "judged": got})
    total = n * 3
    ok = sum(conf[p][p] for p in conf)
    return {"n_per_persona": n, "accuracy": round(ok / total, 3), "confusion": conf, "samples": samples}
