"""一只“外面来的豚豚”：不用本项目任何代码，只照协议文档，用标准 HTTP 完成一整单。

    uv run python orders/11-errand/tools/external_agent.py http://127.0.0.1:8111
    uv run python orders/11-errand/tools/external_agent.py http://127.0.0.1:8111 --out=/tmp/errand

第二种写法把回执和平台公钥存成文件。

它做的事和任何第三方要做的一样：
存下平台公钥 → 登记 → 读名片并验平台的签名 → 发互助单（带主人签名的授权书）→ 等对方主人答复 →
核对对方提出的约定和它主人的授权书 → 确认约定 → 等送达 → 确认收货 → 互评 → 拿到完成回执
（加 --out 存成文件，再交给 verify_receipt.py 不联网验证）。
跑通就说明协议文档足够让别人接进来。这里的“主人”是脚本自己生成的一把钥匙；真实场景里这把钥匙在主人的设备上。
对方按真实节奏回话（主人要想一想、路上要走一阵），所以每一步都是“等到轮到我”再往下走，不假设对方立刻回。

不顺的情况也要有交代：被回绝就拿同一份授权书问下一位（主人只点了一次头）；一张单最多问 12 位；
问遍了没人接、或者中途出错，退出前先发 errand.close 把单关掉，冻结的积分当场退回，不留挂单。
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature

EXTENSION = "urn:tuntun:a2a:errand:v1"
HEADERS = {"A2A-Version": "1.0", "A2A-Extensions": EXTENSION}
CARD_FIELDS = ("item", "pickup", "dropoff", "deadline", "fee", "goods", "note")
MAX_ASKED = 12  # 协议规定一张单总共最多问 12 位
MY_TURN = ("TASK_STATE_AUTH_REQUIRED", "TASK_STATE_INPUT_REQUIRED")
OVER = ("TASK_STATE_COMPLETED", "TASK_STATE_REJECTED", "TASK_STATE_CANCELED", "TASK_STATE_FAILED")


class Stuck(RuntimeError):
    """这一单走不下去了：说明里写的是卡在哪。"""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _signature_ok(jwk: dict[str, str], signing_input: str, signature: str) -> bool:
    try:
        x, y = (int.from_bytes(_unb64(jwk[k]), "big") for k in ("x", "y"))
        key = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
        raw = _unb64(signature)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        key.verify(der, signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, KeyError, ValueError, TypeError):
        return False
    return True


def _without_empty(value: Any) -> Any:
    """去掉空字符串、空列表、空对象和 null（A2A 规范 8.4.1：这些不参加名片签名）。"""
    if isinstance(value, dict):
        cleaned = {k: c for k, v in value.items() if (c := _without_empty(v)) is not None}
        return cleaned or None
    if isinstance(value, list):
        return [c for v in value if (c := _without_empty(v)) is not None] or None
    return None if value == "" else value


def card_signed_by_platform(card: dict[str, Any], jwks: dict[str, Any]) -> bool:
    """名片上的签名（A2A 规范 8.4 节）：对去掉 signatures 和空值之后、按规范 JSON 写的名片做的分离式 JWS。
    签名头里有到期时间 exp：过期的名片不认。
    """
    body = _without_empty({k: v for k, v in card.items() if k != "signatures"})
    for signature in card.get("signatures") or []:
        try:
            header = json.loads(_unb64(signature["protected"]))
            key = next(k for k in jwks["keys"] if k.get("kid") == header["kid"])
        except (KeyError, ValueError, StopIteration):
            continue
        if header.get("exp", 0) < time.time():
            continue
        if _signature_ok(
            key, f"{signature['protected']}.{_b64(_canonical(body).encode())}", signature["signature"]
        ):
            return True
    return False


class Owner:
    """外部豚豚的主人：一把 P-256 钥匙。"""

    def __init__(self) -> None:
        self.key = ec.generate_private_key(ec.SECP256R1())
        numbers = self.key.public_key().public_numbers()
        x, y = (_b64(n.to_bytes(32, "big")) for n in (numbers.x, numbers.y))
        self.jwk = {"kty": "EC", "crv": "P-256", "x": x, "y": y}

    def consent(
        self, owner: str, errand_id: str, kind: str, scope: list[str], amount: int, subject: str
    ) -> dict[str, Any]:
        """一份授权书：写明是谁、为哪一单、哪一步、最多多少钱、对哪份内容点的头，用主人的钥匙签名。只能用一次。"""
        signing_input = _canonical(
            {
                "typ": "tuntun.errand.mandate",
                "v": 2,
                "owner": owner,
                "errandId": errand_id,
                "kind": kind,
                "scope": sorted(scope),
                "amount": amount,
                "subject": subject,
                "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
        r, s = decode_dss_signature(self.key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
        return {
            "owner": owner, "scope": scope, "custody": "external", "signingInput": signing_input,
            "signature": _b64(r.to_bytes(32, "big") + s.to_bytes(32, "big")), "jwk": self.jwk,
        }  # fmt: skip


def message(
    text: str,
    data: dict[str, Any],
    task_id: str | None = None,
    *,
    wait: bool = True,
    context_id: str | None = None,
    reference: str | None = None,
) -> dict[str, Any]:
    """一条 A2A 消息。``wait=False``：不等对方办完，收到就返回（之后自己查任务）。"""
    body: dict[str, Any] = {
        "messageId": str(uuid.uuid4()),
        "role": "ROLE_USER",
        "parts": [{"text": text}, {"data": data, "mediaType": "application/json"}],
        "extensions": [EXTENSION],
    }
    if task_id:
        body["taskId"] = task_id
    if context_id:
        body["contextId"] = context_id
    if reference:
        body["referenceTaskIds"] = [reference]
    return {"message": body} if wait else {"message": body, "configuration": {"returnImmediately": True}}


def payload(task: dict[str, Any]) -> dict[str, Any]:
    """任务当前状态附带的那条消息里的结构化载荷。"""
    parts = (task["status"].get("message") or {}).get("parts", [])
    return next((p["data"] for p in parts if "data" in p), {})


def card_fingerprint(errand_id: str, requester: str, card: dict[str, Any]) -> str:
    return _digest({"errandId": errand_id, "requester": requester, **{k: card[k] for k in CARD_FIELDS}})


class Session:
    """登记之后的一只外部豚豚。"""

    def __init__(self, http: httpx.Client, name: str = "外校小白", dorm: str = "西1舍") -> None:
        self.http, self.owner, self.name = http, Owner(), name
        self.jwks = http.get("/.well-known/jwks.json").json()  # 平台公钥：先存下来，后面都对着它验
        reply = http.post("/api/external/register", json={"name": name, "dorm": dorm, "jwk": self.owner.jwk})
        reply.raise_for_status()
        me = reply.json()
        self.id, self.points = me["agent"], me["points"]
        self.auth = {**HEADERS, "Authorization": f"Bearer {me['token']}"}

    def cards(self) -> list[dict[str, Any]]:
        return list(self.http.get("/a2a/agents").json())

    def send(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        reply = self.http.post(f"{url}/message:send", json=body, headers=self.auth)
        if reply.status_code >= 400:
            raise Stuck(f"对方拒收（HTTP {reply.status_code}）：{reply.text[:300]}")
        return dict(reply.json()["task"])

    def until(
        self,
        url: str,
        task: dict[str, Any],
        done: Callable[[dict[str, Any]], bool],
        *,
        poll: float,
        limit: float,
        tick: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """一直查这个任务，直到 ``done`` 说可以了或者任务结束。

        ``tick``：每查一次叫一下（测试用它推进时间，不真的等）。
        """
        deadline = time.monotonic() + limit
        while not done(task) and task["status"]["state"] not in OVER:
            if time.monotonic() > deadline:
                raise Stuck(f"等了 {limit:.0f} 秒，任务还停在 {task['status']['state']}")
            if tick:
                tick()
            else:
                time.sleep(poll)
            task = self.http.get(f"{url}/tasks/{task['id']}", headers=self.auth).json()
        return task

    def offer(self, errand_id: str, card: dict[str, Any]) -> dict[str, Any]:
        """这张单的 errand.offer。主人只签一次：问第二位、第三位时带的还是同一份授权书（协议这样规定，
        换一份新的对方不收）。注意指纹里的 requester 是我的编号，载荷里的 requester 是我登记的称呼。
        """
        consent = self.owner.consent(
            self.id, errand_id, "offer", ["spend", "meet"], card["fee"] + card["goods"],
            card_fingerprint(errand_id, self.id, card),
        )  # fmt: skip
        return {
            "type": "errand.offer",
            "errandId": errand_id,
            "requester": self.name,
            **card,
            "consent": consent,
        }

    def close(self, url: str, errand_id: str) -> str:
        """关单：不带 taskId，按互助单编号关。冻结的积分当场退回。返回结果说明。"""
        body = message("这张单我不找人了", {"type": "errand.close"}, context_id=errand_id, wait=False)
        reply = self.http.post(f"{url}/message:send", json=body, headers=self.auth)
        return "已关单，积分已退回" if reply.status_code < 400 else f"关单没成（HTTP {reply.status_code}）"

    def world(self) -> dict[str, Any]:
        """校园的公开信息：现在几点、每位同学通常哪些钟点有空。"""
        return dict(self.http.get("/api/world").json())


def deadline_after(clock: str, minutes: int) -> str:
    """校园时间往后推若干分钟，取整到 5 分钟。"""
    hour, minute = map(int, clock.split(":"))
    total = hour * 60 + minute + minutes
    total += -total % 5
    return f"{total // 60 % 24:02d}:{total % 60:02d}"


def check_accept(
    me: Session, errand_id: str, agent_card: dict[str, Any], accept: dict[str, Any]
) -> list[str]:
    """对方说“接”的时候带来一版约定和它主人的授权书：确认之前，自己先验一遍。返回不对的地方（空就是都对）。"""
    terms, consent = dict(accept["terms"]), accept["consent"]
    claimed = terms.pop("hash")
    problems = []
    if _digest(terms) != claimed:
        problems.append("约定的指纹和内容对不上")
    if terms["errandId"] != errand_id or terms["requester"] != me.id:
        problems.append("约定写的不是我这一单")
    if terms.get("autoReleaseMinutes") != 30:
        problems.append("自动放款的时间不是协议规定的 30 分钟")
    try:
        signed = json.loads(consent["signingInput"])
    except (KeyError, ValueError):
        return [*problems, "对方主人的授权书没有原文"]
    want = {
        "owner": terms["helper"],
        "errandId": errand_id,
        "kind": "accept",
        "amount": terms["fee"],
        "subject": claimed,
    }
    if any(signed.get(k) != v for k, v in want.items()):
        problems.append("对方主人的授权书签的不是这一版约定")
    params = agent_card["capabilities"]["extensions"][0]["params"]
    if consent["custody"] == "device":
        key = params.get("ownerKey")  # 名片是平台签过名的：上面写的主人公钥才算数，不看授权书自带的那把
    else:
        key = next((k for k in me.jwks["keys"] if k.get("kid") == consent.get("kid")), None)
    if not key or not _signature_ok(key, consent["signingInput"], consent["signature"]):
        problems.append("对方主人的授权书签名验不过")
    return problems


def run(
    http: httpx.Client,
    say: Callable[[str], None] = print,
    *,
    poll: float = 1.0,
    limit: float = 300.0,
    tick: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """完成一整单，返回完成回执。``http`` 的 base_url 指向服务。"""
    me = Session(http)
    say(f"登记成功：我是 {me.id}，有 {me.points} 分；平台公钥 {me.jwks['keys'][0]['kid'][:8]} 已存下")

    cards = me.cards()
    unsigned = [c["name"] for c in cards if not card_signed_by_platform(c, me.jwks)]
    if unsigned:
        raise Stuck(f"这些名片上平台的签名验不过：{unsigned}")
    say(f"读到 {len(cards)} 张名片，平台的签名都验过了")

    world = me.world()
    clock = world["clock"]
    hour = int(clock.split(":")[0])
    free_now = {s["id"] for s in world["students"] if hour in s["free_hours"]}
    say(f"校园时间 {clock}，这个钟点通常有空的同学有 {len(free_now)} 位")
    card = {
        "item": "一杯豆浆",
        "pickup": "一食堂",
        "dropoff": "西1舍",
        "deadline": deadline_after(clock, 50),
        "fee": 4,
        "goods": 6,
        "note": "",
    }
    errand_id = f"X{uuid.uuid4().hex[:8]}"

    def owner_id(agent_card: dict[str, Any]) -> str:
        return str(agent_card["capabilities"]["extensions"][0]["params"]["ownerId"])

    # 只按公开信息挑人：这个钟点通常有空的排前面。对方的底线看不到，也不该去试
    cards.sort(key=lambda c: owner_id(c) not in free_now)
    offer = me.offer(errand_id, card)  # 主人只点一次头：后面问谁都带这一份
    accepted, asked_urls = None, []
    try:
        for agent_card in cards[:MAX_ASKED]:
            url = agent_card["supportedInterfaces"][0]["url"]
            task = me.send(url, message("你好，能帮忙带杯豆浆吗", offer))
            asked_urls.append(url)
            # 对方先回“收到，稍等”（WORKING）。等到轮到我（AUTH_REQUIRED：它主人答应了）或者任务结束（不接）
            task = me.until(
                url, task, lambda t: t["status"]["state"] in MY_TURN, poll=poll, limit=limit, tick=tick
            )
            reply = payload(task)
            say(f"问 {agent_card['name']}：{task['status']['state']} {reply.get('type', '')}")
            if reply.get("type") == "errand.accept":
                accepted = (url, agent_card, task, reply)
                break
        if accepted is None:
            raise Stuck(
                f"问了 {len(asked_urls)} 位，这会儿没有豚豚能接"
                + ("" if free_now else "（这个钟点大家都不接单：在页面上把校园时间拨到饭点再试）")
            )
        url, agent_card, task, accept = accepted
        problems = check_accept(me, errand_id, agent_card, accept)
        if problems:
            raise Stuck(f"对方的约定有问题，不确认：{problems}")
    except Stuck as exc:
        if asked_urls:  # 不留挂单：退出前把单关掉
            raise Stuck(f"{exc}。{me.close(asked_urls[-1], errand_id)}") from exc
        raise

    url, agent_card, task, accept = accepted
    terms = accept["terms"]
    say(
        f"对方提出约定：{terms['fee']} 分，最多代垫 {terms['goods']} 分，{terms['deadline']} 前。"
        "约定和它主人的授权书都验过了"
    )
    confirm = {
        "type": "errand.confirm",
        "termsVersion": terms["version"],
        "termsHash": terms["hash"],
        "consent": me.owner.consent(
            me.id, errand_id, "confirm", ["spend", "meet"], terms["fee"] + terms["goods"], terms["hash"]
        ),
    }
    # 送货要一阵子：这一条不等结果，之后自己查进度
    task = me.send(url, message("我主人确认了", confirm, task["id"], wait=False))
    task = me.until(
        url, task, lambda t: payload(t).get("stage") == "delivered", poll=poll, limit=limit, tick=tick
    )
    if payload(task).get("stage") != "delivered":
        raise Stuck(f"对方没送到，任务停在 {task['status']['state']}")
    spent = payload(task).get("spent", 0)
    say(f"对方说送到了，实际代垫 {spent} 分")

    paid = terms["fee"] + spent
    receipt = {
        "type": "errand.receipt",
        "termsHash": terms["hash"],
        "paid": paid,
        "consent": me.owner.consent(me.id, errand_id, "receipt", ["spend"], paid, terms["hash"]),
    }
    task = me.send(url, message("收到了，谢谢", receipt, task["id"]))
    say(f"任务状态：{task['status']['state']}，付了 {paid} 分")

    # 互评：成交的任务已经结束，所以另开一个任务，指回刚才那一个
    rating = {"type": "errand.rating", "stars": 5, "comment": "送得很快"}
    rated = me.send(url, message("谢谢", rating, context_id=task["contextId"], reference=task["id"]))
    say(f"互评：{rated['status']['state']}")
    return dict(next(p["data"] for p in task["artifacts"][0]["parts"] if "data" in p)) | {"_jwks": me.jwks}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--out")]
    base = args[0] if args else "http://127.0.0.1:8111"
    out = next((a.partition("=")[2] for a in sys.argv[1:] if a.startswith("--out=")), "")
    with httpx.Client(base_url=base, timeout=150, trust_env=False) as http:
        try:
            receipt = run(http)
        except Stuck as exc:
            print(f"没走通：{exc}", file=sys.stderr)
            return 1
    jwks = receipt.pop("_jwks")
    if out:
        # 存成两个文件，正好交给 verify_receipt.py 不联网验证
        folder = Path(out)
        folder.mkdir(parents=True, exist_ok=True)
        for name, content in (("receipt.json", receipt), ("jwks.json", jwks)):
            (folder / name).write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"完成回执和平台公钥存到了 {folder}/receipt.json 和 {folder}/jwks.json")
    else:
        print(json.dumps({"receipt": receipt, "jwks": jwks}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
