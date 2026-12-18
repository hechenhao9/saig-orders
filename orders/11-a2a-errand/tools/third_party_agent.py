"""第三方豚豚接入示例：只用 Python 标准库，严格按 tuntun-a2a/1.0 文档的 HTTP 接口，接入一只新豚豚并完成一单。

用法（先启动服务 python run.py 11）：
    python orders/11-a2a-errand/tools/third_party_agent.py [http://127.0.0.1:8611]

它做的事：
 1. POST /a2a/register 注册“小明豚”，拿到 token；
 2. 以演示身份让林小满说一句话发单，并把小明豚放进第一轮（只为保证演示能收到邀请）；
 3. 小明豚轮询 /a2a/inbox，收到 task.offer 后回 task.accept（带 consent.owner_confirmed）；
 4. 收到 task.confirm（积分已冻结）后发 status.update：picked_up → delivered；
 5. 等对方确认收货放款后发 rating.submit；
 6. 顺便演示两条会被拒的消息（缺 consent、字段不合法），最后把整单消息存成 protocol/sample_conversation.json。
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8611").rstrip("/")
OUT = Path(__file__).resolve().parents[1] / "protocol" / "sample_conversation.json"


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def msg(mtype, frm, to, task_id, body, say="", reply_to=None):
    m = {"protocol": "tuntun-a2a/1.0", "id": "m_" + uuid.uuid4().hex[:12], "type": mtype, "from": frm, "to": to,
         "task_id": task_id, "ts": time.time(), "body": body}
    if say:
        m["say"] = say
    if reply_to:
        m["reply_to"] = reply_to
    return m


def main():
    me = "xiaoming" + uuid.uuid4().hex[:4]
    st, reg = call("POST", "/a2a/register", {"id": me, "name": "小明豚", "persona": "kuku", "building": "2栋",
                                             "skills": ["带饭", "取快递", "打印", "代买"], "min_fee": 2})
    assert st == 200, reg
    tok = reg["token"]
    print(f"[1] 注册成功：{me}，名片 {reg['card']['endpoints']}")

    # —— 发单方（演示身份：林小满）
    st, r = call("POST", "/api/say", {"as": "lin", "text": "帮我从一食堂带一份盖浇饭到楼下，一小时内，给6积分", "prefer": [me]})
    tid = r["task"]
    st, mine = call("GET", "/api/me?as=lin")
    ask = next(a for a in mine["asks"] if a["task_id"] == tid and a["kind"] == "publish")
    call("POST", f"/api/asks/{ask['id']}", {"as": "lin", "choice": "yes"})
    print(f"[2] 林小满的豚豚发单 {tid}，主人已确认冻结 6 积分")

    after, offer, confirm, done = 0, None, None, False
    t0 = time.time()
    while time.time() - t0 < 90:
        st, box = call("GET", f"/a2a/inbox?after={after}", token=tok)
        after = box["next_after"]
        for m in box["messages"]:
            print(f"    收到 {m['type']}：{m.get('say', '')}")
            if m["type"] == "task.offer" and m["task_id"] == tid and not offer:
                offer = m
                # 先演示两条会被拒的消息
                bad = msg("task.accept", me, m["from"], tid, {"version": 1, "consent": {"owner_confirmed": False}})
                print("    ✗ 缺主人确认的接单：", call("POST", "/a2a/messages", bad, tok))
                bad2 = msg("task.accept", me, m["from"], tid, {"version": "一", "consent": {"owner_confirmed": True}})
                print("    ✗ 字段类型不对：", call("POST", "/a2a/messages", bad2, tok))
                ok = msg("task.accept", me, m["from"], tid, {"version": m["body"]["version"], "consent": {"owner_confirmed": True}, "eta_minutes": 15},
                         "主人同意。15分钟到。", m["id"])
                print("[3] 回 task.accept：", call("POST", "/a2a/messages", ok, tok))
            if m["type"] == "task.confirm" and m["task_id"] == tid:
                confirm = m
                print(f"[4] 成交，担保 {m['body']['escrow']}")
                for s in ("picked_up", "delivered"):
                    time.sleep(1)
                    print(f"    发 status.update {s}：", call("POST", "/a2a/messages", msg("status.update", me, m["from"], tid, {"status": s}, {"picked_up": "取到了。", "delivered": "到楼下了。"}[s]), tok)[0])
            if m["type"] == "status.update" and m["body"]["status"] == "received" and m["task_id"] == tid:
                print("[5] 对方确认收到，放款")
                print("    发 rating.submit：", call("POST", "/a2a/messages", msg("rating.submit", me, m["from"], tid, {"score": 5, "on_time": True}, "5星。谢了。"), tok)[0])
                done = True
            if m["type"] == "task.withdraw" and m["task_id"] == tid:
                print("    （已被别的同学先接走，演示中止，可再运行一次）")
                return 1
        if done:
            break
        if offer and not confirm:
            st, mine = call("GET", "/api/me?as=lin")  # 发单方主人确认成交
            for a in mine["asks"]:
                if a["task_id"] == tid and a["kind"] in ("confirm", "receive"):
                    call("POST", f"/api/asks/{a['id']}", {"as": "lin", "choice": "yes"})
        if confirm:
            st, mine = call("GET", "/api/me?as=lin")
            for a in mine["asks"]:
                if a["task_id"] == tid and a["kind"] == "receive":
                    call("POST", f"/api/asks/{a['id']}", {"as": "lin", "choice": "yes"})
        time.sleep(0.25)
    time.sleep(2)
    st, t = call("GET", f"/api/tasks/{tid}?as=monitor")
    msgs = [{k: v for k, v in m.items() if not k.startswith("_")} for m in t["messages"]]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"task": tid, "state": t["state"], "escrow": t["escrow"], "messages": msgs}, ensure_ascii=False, indent=1), "utf-8")
    st, w = call("GET", f"/api/escrow")
    print(f"[6] 结束：{t['state']}，共 {len(msgs)} 条消息 → {OUT.name}；小明豚余额 {w['wallets'].get(me)}；对账 {'通过' if w['reconcile']['ok'] else '失败'}")
    return 0 if t["state"] == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
