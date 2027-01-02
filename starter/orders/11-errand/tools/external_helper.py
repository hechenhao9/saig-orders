"""一只“别人家的”接单豚豚：自己起一个 A2A 服务，等本站的豚豚来请它帮忙。

    uv run python orders/11-errand/tools/external_helper.py --site http://localhost:8111 --port 9100

和 external_agent.py 相反的方向：那一只是来请人的，这一只是被请的。它同样只照 protocol/README.md 写，
不引用本项目的任何代码。启动后向本站登记自己的地址；本站的豚豚匹配到它时，会把互助单发到这个地址。

它的主人很好说话：出价不低于 ``--min-fee`` 就接，低了就按 ``--min-fee`` 还价。
成交以后，对方每来查一次进度，它往前走一步（取到了、在路上、送到了）。

本站默认不去本机和内网的地址（防止被人借去探内部服务）。本机联调时，启动本站之前先设
``ERRAND_ALLOW_LOCAL_ENDPOINTS=1``。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
import uvicorn
from external_agent import EXTENSION, Owner, _signature_ok, card_signed_by_platform
from fastapi import FastAPI, Header, HTTPException, Request

STAGES = ["picked_up", "on_the_way", "delivered"]
SAID = {"picked_up": "东西取到了", "on_the_way": "在路上了", "delivered": "送到了，请确认收货"}


@dataclass
class Job:
    """别人请我办的一件事。"""

    id: str
    context_id: str
    offer: dict[str, Any]
    state: str = "TASK_STATE_SUBMITTED"
    said: dict[str, Any] | None = None  # 我最近回的一条消息
    terms: dict[str, Any] | None = None
    stage: int = -1  # 已经走到 STAGES 的第几步；-1 是还没成交
    history: list[dict[str, Any]] = field(default_factory=list)

    def wire(self) -> dict[str, Any]:
        status: dict[str, Any] = {"state": self.state, "timestamp": datetime.now(UTC).isoformat()}
        if self.said:
            status["message"] = self.said
        return {"id": self.id, "contextId": self.context_id, "status": status, "history": self.history}


def _seal(terms: dict[str, Any]) -> dict[str, Any]:
    """约定的指纹：除 hash 外的字段写成键排序、没有空格的 JSON，取 SHA-256。"""
    text = json.dumps(terms, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return {**terms, "hash": hashlib.sha256(text.encode()).hexdigest()}


def offer_is_backed(site: httpx.Client, jwks: dict[str, Any], offer: dict[str, Any]) -> bool:
    """对方说“我主人同意花这笔钱”：接单之前自己验一遍授权书，不听它一面之词。

    主人自己手机签的：钥匙要和平台签过名的名片上那把一致；平台见证的：钥匙要是平台公布的那把。
    """
    consent = offer.get("consent") or {}
    try:
        signed = json.loads(consent["signingInput"])
    except (KeyError, ValueError):
        return False
    card = {k: offer.get(k, d) for k, d in CARD_DEFAULTS}
    body = {"errandId": offer["errandId"], "requester": consent["owner"], **card}
    subject = hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    want = {"owner": consent["owner"], "errandId": offer["errandId"], "kind": "offer",
            "amount": offer["fee"] + offer.get("goods", 0), "subject": subject}  # fmt: skip
    if any(signed.get(k) != v for k, v in want.items()):
        return False
    if consent.get("custody") == "device":
        theirs = site.get(f"/a2a/{consent['owner']}/.well-known/agent-card.json").json()
        if not card_signed_by_platform(theirs, jwks):
            return False
        key = theirs["capabilities"]["extensions"][0]["params"].get("ownerKey")
    else:
        key = next((k for k in jwks["keys"] if k.get("kid") == consent.get("kid")), None)
    return bool(key) and _signature_ok(key, consent["signingInput"], consent["signature"])


CARD_DEFAULTS = (
    ("item", ""),
    ("pickup", ""),
    ("dropoff", ""),
    ("deadline", ""),
    ("fee", 0),
    ("goods", 0),
    ("note", ""),
)


def build(owner: Owner, me: dict[str, Any], site: httpx.Client, min_fee: int = 3) -> FastAPI:
    """这只豚豚的 A2A 服务。``me`` 是向本站登记后拿到的身份，``site`` 用来去本站读名片和平台公钥。"""
    jwks = site.get("/.well-known/jwks.json").json()
    app = FastAPI(title="别人家的接单豚豚")
    jobs: dict[str, Job] = {}

    def say(job: Job, text: str, data: dict[str, Any] | None, state: str) -> None:
        parts: list[dict[str, Any]] = [{"text": text}]
        if data:
            parts.append({"data": data, "mediaType": "application/json"})
        job.said = {
            "messageId": str(uuid.uuid4()),
            "role": "ROLE_AGENT",
            "parts": parts,
            "taskId": job.id,
            "contextId": job.context_id,
            "extensions": [EXTENSION],
        }
        job.history.append(job.said)
        job.state = state

    def check(authorization: str | None, version: str | None) -> None:
        if version != "1.0":
            raise HTTPException(400, "只支持 A2A 1.0")
        if authorization != f"Bearer {me['callback']}":  # 本站来请我时，出示的是我登记时自己定的凭据
            raise HTTPException(401, "不认识的来访者")

    @app.get("/.well-known/agent-card.json")
    def card(request: Request) -> dict[str, Any]:
        url = str(request.base_url).rstrip("/")
        return {
            "name": "别人家的接单豚豚",
            "description": "照豚豚互助单协议接单的第三方示例",
            "version": "1.0.0",
            "supportedInterfaces": [{"url": url, "protocolBinding": "HTTP+JSON", "protocolVersion": "1.0"}],
            "capabilities": {"streaming": False, "extensions": [{"uri": EXTENSION, "required": True}]},
            "defaultInputModes": ["application/json"],
            "defaultOutputModes": ["application/json"],
            "skills": [{"id": "errand", "name": "校园互助", "description": "帮忙带饭", "tags": ["带饭"]}],
        }

    @app.post("/message:send")
    def send(
        body: dict[str, Any],
        authorization: str | None = Header(default=None),
        a2a_version: str | None = Header(default=None),
    ) -> dict[str, Any]:
        check(authorization, a2a_version)
        message = body["message"]
        data = next((p["data"] for p in message["parts"] if "data" in p), {})
        kind = data.get("type")
        if kind == "errand.offer":
            job = Job(id=str(uuid.uuid4()), context_id=data["errandId"], offer=data)
            jobs[job.id] = job
            job.history.append(message)
            if not offer_is_backed(site, jwks, data):
                refuse = {"type": "errand.decline", "reason": "unavailable"}
                say(job, "你主人的授权书我验不过，这单不接", refuse, "TASK_STATE_REJECTED")
                return {"task": job.wire()}
            fee = max(int(data["fee"]), min_fee)
            terms = _seal(
                {
                    "version": 1,
                    "errandId": data["errandId"],
                    "requester": data["consent"]["owner"],
                    "helper": me["agent"],
                    "item": data["item"],
                    "pickup": data["pickup"],
                    "handoff": f"{data['dropoff']}一楼大厅",
                    "deadline": data["deadline"],
                    "fee": fee,
                    "goods": data.get("goods", 0),
                    "autoReleaseMinutes": 30,
                }
            )
            job.terms = terms
            consent = owner.consent(me["agent"], data["errandId"], "accept", ["meet"], fee, terms["hash"])
            price = f"{fee} 分可以" if fee == data["fee"] else f"想要 {fee} 分"
            accept = {"type": "errand.accept", "terms": terms, "consent": consent}
            # 我主人答应了，等对方主人授权：AUTH_REQUIRED
            say(job, f"我主人愿意接，{price}", accept, "TASK_STATE_AUTH_REQUIRED")
            return {"task": job.wire()}
        job = jobs.get(message.get("taskId", ""))
        if job is None:
            raise HTTPException(404, "没有这个任务")
        job.history.append(message)
        if kind == "errand.confirm" and job.terms and data.get("termsHash") == job.terms["hash"]:
            job.stage = 0
            say(job, "约好了，我主人这就去办", None, "TASK_STATE_WORKING")
        elif kind == "errand.receipt":
            say(job, "收到，谢谢，合作愉快", None, "TASK_STATE_COMPLETED")
        return {"task": job.wire()}

    @app.get("/tasks/{task_id}")
    def get(
        task_id: str,
        authorization: str | None = Header(default=None),
        a2a_version: str | None = Header(default=None),
    ) -> dict[str, Any]:
        check(authorization, a2a_version)
        job = jobs.get(task_id)
        if job is None:
            raise HTTPException(404, "没有这个任务")
        if job.state == "TASK_STATE_WORKING" and 0 <= job.stage < len(STAGES):  # 每被查一次，往前走一步
            stage = STAGES[job.stage]
            job.stage += 1
            done = stage == "delivered"
            state = "TASK_STATE_INPUT_REQUIRED" if done else "TASK_STATE_WORKING"
            data = {"type": "errand.progress", "stage": stage}
            if done:  # 送到时报实际垫了多少：这里按约定的上限报
                data["spent"] = int((job.terms or {}).get("goods", 0))
            say(job, f"我主人说：{SAID[stage]}", data, state)
        return job.wire()

    @app.post("/tasks/{task_id}:cancel")
    def cancel(
        task_id: str,
        authorization: str | None = Header(default=None),
        a2a_version: str | None = Header(default=None),
    ) -> dict[str, Any]:
        check(authorization, a2a_version)
        job = jobs.get(task_id)
        if job is None:
            raise HTTPException(404, "没有这个任务")
        job.state, job.said = "TASK_STATE_CANCELED", None
        return job.wire()

    app.state.jobs = jobs
    return app


def register(site: httpx.Client, owner: Owner, endpoint: str, dorm: str = "东2舍") -> dict[str, Any]:
    """向本站登记：留下主人的公钥和自己的 A2A 地址。"""
    callback = uuid.uuid4().hex  # 本站来找我时要出示的凭据：我自己定，和本站发给我的令牌不是一个
    body = {
        "name": "外校阿远",
        "dorm": dorm,
        "jwk": owner.jwk,
        "endpoint": endpoint,
        "callback_token": callback,
    }
    reply = site.post("/api/external/register", json=body)
    reply.raise_for_status()
    registered: dict[str, Any] = reply.json()
    return {**registered, "callback": callback}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", default="http://localhost:8111", help="本站地址")
    parser.add_argument("--port", type=int, default=9100)
    parser.add_argument("--min-fee", type=int, default=3)
    args = parser.parse_args()
    owner = Owner()
    with httpx.Client(base_url=args.site, trust_env=False) as site:
        me = register(site, owner, f"http://127.0.0.1:{args.port}")
        print(f"登记成功：我是 {me['agent']}，在 {args.port} 端口等人来请")
        uvicorn.run(build(owner, me, site, args.min_fee), port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
