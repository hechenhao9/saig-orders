"""一只“外面来的豚豚”：不用本项目任何代码，只照协议文档，用标准 HTTP 完成一整单。

    uv run python orders/11-errand/tools/external_agent.py http://127.0.0.1:8111

它做的事和任何第三方要做的一样：登记 → 读名片 → 发互助单（带主人签名的授权书）→ 等对方答应 →
确认约定 → 等送达 → 确认收货 → 拿到完成回执并离线验证。跑通就说明协议文档足够让别人接进来。
这里的“主人”是脚本自己生成的一把钥匙；真实场景里这把钥匙在主人的设备上。
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

EXTENSION = "https://github.com/hechenhao9/saig-orders/blob/main/starter/orders/11-errand/protocol/README.md"
HEADERS = {"A2A-Version": "1.0", "A2A-Extensions": EXTENSION}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class Owner:
    """外部豚豚的主人：一把 P-256 钥匙。"""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        numbers = self.key.public_key().public_numbers()
        x, y = (_b64(n.to_bytes(32, "big")) for n in (numbers.x, numbers.y))
        self.jwk = {"kty": "EC", "crv": "P-256", "x": x, "y": y}

    def consent(self, owner: str, scope: list[str], fee: int, subject: str) -> dict[str, Any]:
        """一份授权书：写明同意的金额和对象指纹，用主人的钥匙签名。"""
        signing_input = _canonical(
            {
                "v": 1,
                "owner": owner,
                "scope": sorted(scope),
                "fee": fee,
                "subject": subject,
                "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
        r, s = decode_dss_signature(self.key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
        return {
            "owner": owner, "scope": scope, "custody": "device", "signingInput": signing_input,
            "signature": _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big")), "jwk": self.jwk,
        }  # fmt: skip


def _message(
    text: str, data: dict[str, Any], task_id: str | None = None, *, wait: bool = True
) -> dict[str, Any]:
    """一条 A2A 消息。``wait=False``：不等对方办完，收到就返回（之后自己查任务）。"""
    message: dict[str, Any] = {
        "messageId": str(uuid.uuid4()),
        "role": "ROLE_USER",
        "parts": [{"text": text}, {"data": data, "mediaType": "application/json"}],
        "extensions": [EXTENSION],
    }
    if task_id:
        message["taskId"] = task_id
    return (
        {"message": message} if wait else {"message": message, "configuration": {"returnImmediately": True}}
    )


def _payload(task: dict[str, Any]) -> dict[str, Any]:
    """任务当前状态附带的那条消息里的结构化载荷。"""
    parts = (task["status"].get("message") or {}).get("parts", [])
    return next((p["data"] for p in parts if "data" in p), {})


def run(http: httpx.Client, say: Any = print, wait: float = 1.0) -> dict[str, Any]:
    """完成一整单，返回完成回执。``http`` 的 base_url 指向服务。"""
    owner = Owner()
    me = http.post(
        "/api/external/register", json={"name": "外校小白", "dorm": "西1舍", "jwk": owner.jwk}
    ).json()
    auth = {**HEADERS, "Authorization": f"Bearer {me['token']}"}
    say(f"登记成功：我是 {me['agent']}，有 {me['points']} 分")

    cards = http.get("/a2a/agents").json()
    say(f"读到 {len(cards)} 张名片，都声明支持互助单扩展")
    card = {
        "item": "一杯豆浆",
        "pickup": "一食堂",
        "dropoff": "西1舍",
        "deadline": "23:50",
        "fee": 4,
        "note": "",
    }
    subject = hashlib.sha256(_canonical(card).encode()).hexdigest()[:16]
    errand_id = f"X{uuid.uuid4().hex[:8]}"
    offer = {"type": "errand.offer", "errandId": errand_id, "requester": "外校小白", **card,
             "consent": owner.consent(me["agent"], ["spend", "meet"], card["fee"], subject)}  # fmt: skip

    accepted = None
    for agent_card in cards:
        url = agent_card["supportedInterfaces"][0]["url"]
        # 默认等到对方的主人回了话（接、还价或者不接）才返回，不用自己轮询
        reply = http.post(f"{url}/message:send", json=_message("你好，能帮忙带杯豆浆吗", offer), headers=auth)
        reply.raise_for_status()
        task = reply.json()["task"]
        payload = _payload(task)
        say(f"问 {agent_card['name']}：{task['status']['state']} {payload.get('type', '')}")
        if payload.get("type") == "errand.accept":
            accepted = (url, task, payload["terms"])
            break
    if accepted is None:
        raise SystemExit('这会儿没有豚豚能接（试试把校园时间拨到白天：POST /api/clock {"time": "11:40"}）')

    url, task, terms = accepted
    say(f"对方提出约定：{terms['fee']} 分，{terms['deadline']} 前，指纹 {terms['hash']}")
    confirm = {
        "type": "errand.confirm",
        "termsVersion": terms["version"],
        "termsHash": terms["hash"],
        "consent": owner.consent(me["agent"], ["spend", "meet"], terms["fee"], terms["hash"]),
    }
    send = f"{url}/message:send"
    # 送货要一阵子：这一条不等结果，之后自己查进度
    body = _message("我主人确认了", confirm, task["id"], wait=False)
    task = http.post(send, json=body, headers=auth).json()["task"]

    for _ in range(120):
        task = http.get(f"{url}/tasks/{task['id']}", headers=auth).json()
        if _payload(task).get("stage") == "delivered":
            break
        time.sleep(wait)
    else:
        raise SystemExit("等了很久对方还没送到")
    say("对方说送到了")

    receipt = {"type": "errand.receipt", "termsHash": terms["hash"],
               "consent": owner.consent(me["agent"], ["spend"], terms["fee"], terms["hash"])}  # fmt: skip
    task = http.post(send, json=_message("收到了，谢谢", receipt, task["id"]), headers=auth).json()["task"]
    say(f"任务状态：{task['status']['state']}")
    return next(p["data"] for p in task["artifacts"][0]["parts"] if "data" in p)


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8111"
    with httpx.Client(base_url=base, timeout=60) as http:
        receipt = run(http)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
