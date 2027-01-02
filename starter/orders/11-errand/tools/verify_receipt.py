"""离线验证一张完成回执：不连我们的服务器，只用回执、平台公钥和 Python 的密码学库。

    uv run python orders/11-errand/tools/verify_receipt.py receipt.json jwks.json

回执是 A2A 任务完成时附带的产物（artifact）。``jwks.json`` 是平台的公钥，要事先从
``/.well-known/jwks.json`` 存下来（或者从别的可信渠道拿）：它是整条验证链的起点。检查的是：

1. 回执是平台签的，没被改过；
2. 约定的指纹和内容一致，付的钱等于跑腿费加实际代垫、不超过约定的上限；
3. 每一次主人点头都有授权书：签名验得过；签的就是这一单、这一步、这个金额、这份内容；
   钥匙是平台作证登记在这位主人名下的那一把（主人自己的钥匙），或者是平台的钥匙（如实标成“平台见证”或“模拟主人”）。

能说明什么、不能说明什么：主人自己的钥匙签的授权书，平台伪造不了；但“这把钥匙是这位主人的”是平台作的证，
和任何证书机构一样要信它。换钥匙会留在公开记录里（``GET /api/students/{id}/keys``），主人可以自己核对。
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

CUSTODY = {
    "device": "主人手机上的钥匙",
    "external": "外部主人自己的钥匙",
    "witnessed": "平台见证（真人点的，设备没有本机钥匙）",
    "simulated": "模拟主人（平台的钥匙，如实标注）",
    "declared": "对方声明，没有签名",
}
# 每一步的授权书该签多少钱
STEP = {
    "errand.offer": "offer",
    "errand.accept": "accept",
    "errand.confirm": "confirm",
    "errand.receipt": "receipt",
}
CARD_FIELDS = (
    ("item", ""),
    ("pickup", ""),
    ("dropoff", ""),
    ("deadline", ""),
    ("fee", 0),
    ("goods", 0),
    ("note", ""),
)


def _b64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def key_id(jwk: dict[str, str]) -> str:
    """钥匙的编号：RFC 7638 的 JWK 指纹。"""
    required = {k: jwk[k] for k in ("crv", "kty", "x", "y")}
    return _b64e(hashlib.sha256(canonical(required).encode()).digest())


def signature_ok(jwk: dict[str, str], signing_input: str, signature: str) -> bool:
    try:
        x, y = (int.from_bytes(_b64(jwk[k]), "big") for k in ("x", "y"))
        key = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
        raw = _b64(signature)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        key.verify(der, signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, KeyError, ValueError, TypeError):
        return False
    return True


RECEIPT_TYP = "tuntun.errand.receipt"
KEY_SET = ("enrolled", "rotated")  # 这些记录之后，主人名下有一把钥匙
KEY_CLEARED = ("removed", "released", "lapsed", "recovered", "claimed")  # 这些记录之后，主人名下没有钥匙
SIGN_WINDOW = "5 分钟"


def jws_ok(jwks: dict[str, Any], payload: dict[str, Any], signature: dict[str, str]) -> bool:
    """分离式 JWS：protected 头里的 kid 要在平台公钥里找得到，用途（typ）要写明是回执，
    签名对的是规范 JSON 写法的正文。平台同一把钥匙还签名片和见证的授权书，用途不对的签名不能拿来顶替。
    """
    try:
        header = json.loads(_b64(signature["protected"]))
        key = next(k for k in jwks["keys"] if k.get("kid") == header["kid"])
    except (KeyError, ValueError, StopIteration, TypeError):
        return False
    signing_input = f"{signature['protected']}.{_b64e(canonical(payload).encode())}"
    return (
        header.get("alg") == "ES256"
        and header.get("typ") == RECEIPT_TYP
        and signature_ok(key, signing_input, signature.get("signature", ""))
    )


def keys_around(events: list[dict[str, str]], at: str) -> set[str]:
    """签名那一刻，登记在这位主人名下的钥匙编号。

    ``events`` 是平台签进回执里的认领和钥匙更换记录（按时间先后）。授权书上的时间是手机来取原文的时刻，
    签好交回最多晚五分钟，所以这五分钟里新登记的钥匙也算。时间都是 ``YYYY-MM-DDTHH:MM:SSZ``，可以直接比大小。
    """
    try:
        moment = datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return set()
    until = f"{moment + timedelta(minutes=5):%Y-%m-%dT%H:%M:%SZ}"
    active, found = "", set()
    for event in events:
        if event.get("at", "") > until:
            break
        if event.get("what") in KEY_SET:
            active = event.get("keyId", "")
        elif event.get("what") in KEY_CLEARED:
            active = ""
        if event.get("at", "") > at and active:
            found.add(active)
        elif event.get("at", "") <= at:
            found = {active} if active else set()
    return found


def verify(receipt: dict[str, Any], jwks: dict[str, Any]) -> list[tuple[bool, str]]:
    """返回逐项检查结果：(是否通过, 说明)。"""
    body = {k: v for k, v in receipt.items() if k != "signature"}
    results = [(jws_ok(jwks, body, receipt.get("signature") or {}), "回执由平台签名，内容没被改过")]
    platform = {k["kid"]: k for k in jwks.get("keys", [])}

    terms = dict(receipt["terms"])
    claimed = terms.pop("hash")
    results.append((digest(terms) == claimed, "约定的指纹和内容一致"))
    results.append(
        (terms["errandId"] == receipt["errandId"] and terms["requester"] == receipt["from"]
         and terms["helper"] == receipt["to"], "约定写的就是这一单、这两个人")
    )  # fmt: skip
    spent, paid = receipt["spent"], receipt["paid"]
    results.append(
        (paid == terms["fee"] + spent, f"实付 {paid} 分 = 跑腿费 {terms['fee']} + 实际代垫 {spent}")
    )
    results.append((spent <= terms["goods"], f"实际代垫 {spent} 分没有超过约定的上限 {terms['goods']} 分"))

    card = receipt["card"]
    card_print = digest(
        {
            "errandId": receipt["errandId"],
            "requester": receipt["from"],
            **{k: card.get(k, d) for k, d in CARD_FIELDS},
        }
    )
    amounts = {
        "offer": (card["fee"] + card.get("goods", 0), card_print),
        "accept": (terms["fee"], claimed),
        "confirm": (terms["fee"] + terms["goods"], claimed),
        "receipt": (paid, claimed),
    }
    owners = {
        "offer": receipt["from"],
        "accept": receipt["to"],
        "confirm": receipt["from"],
        "receipt": receipt["from"],
    }
    seen: list[str] = []
    for item in receipt["mandates"]:
        step = STEP.get(item["in"], item["in"])
        seen.append(step)
        custody = item.get("custody", "declared")
        label = f"{step} 这一步的授权书（{item['owner']}，{CUSTODY.get(custody, custody)}）"
        results.append((item["owner"] == owners.get(step), f"{label}：点头的是该点头的那位主人"))
        if custody == "declared":
            results.append((True, f"{label}：没有签名可验，如实标注为对方声明"))
            continue
        text = item.get("signingInput") or item.get("signing_input") or ""
        try:
            signed = json.loads(text)
        except ValueError:
            signed = {}
        if custody in ("witnessed", "simulated"):
            key = platform.get(item.get("kid", ""))
            results.append((key is not None, f"{label}：用的是平台公布的钥匙"))
        else:
            key = item.get("jwk")
            events = receipt.get("keyEvents", {}).get(item["owner"], [])
            registered = keys_around(events, str(signed.get("at", "")))
            results.append(
                (
                    bool(key) and key_id(key) in registered,
                    f"{label}：签名那一刻，这把钥匙登记在这位主人名下（平台签进回执的钥匙记录）",
                )
            )
        results.append(
            (bool(key) and signature_ok(key, text, item.get("signature", "")), f"{label}：签名有效")
        )
        amount, subject = amounts.get(step, (None, None))
        bound = (
            signed.get("typ") == "tuntun.errand.mandate"
            and signed.get("owner") == item["owner"]
            and signed.get("errandId") == receipt["errandId"]
            and signed.get("kind") == step
            and signed.get("amount") == amount
            and signed.get("subject") == subject
        )
        results.append((bound, f"{label}：签的就是这一单、这一步、{amount} 分、这份内容"))
    needed = ["offer", "accept", "confirm"]
    results.append((seen[:3] == needed, "发单、接单、确认约定三次点头齐全，顺序对"))
    if "receipt" in seen:
        results.append((True, "放款依据：发起方主人确认收货的授权书"))
    else:
        results.append((True, f"放款依据不是主人当场确认：{receipt.get('settledBy', '')}"))
    for note in handovers(receipt):
        results.append((True, note))
    return results


def handovers(receipt: dict[str, Any]) -> list[str]:
    """这一单进行期间，哪位主人换过设备或被收回过身份。不算不通过，但验证的人应该知道。"""
    times = []
    for item in receipt.get("mandates", []):
        try:
            times.append(json.loads(item.get("signingInput") or item.get("signing_input") or "{}")["at"])
        except (ValueError, KeyError):
            continue
    if not times:
        return []
    start, end = min(times), receipt.get("settledAt", "9")
    words = {"recovered": "用恢复码换了设备", "lapsed": "身份因为很久没动静被收回", "released": "交还了身份"}
    notes = []
    for owner, events in receipt.get("keyEvents", {}).items():
        for event in events:
            if start < event.get("at", "") <= end and event.get("what") in words:
                notes.append(f"提示：这一单进行期间，{owner} {words[event['what']]}（{event['at']}）")
    return notes


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    receipt, jwks = (json.loads(Path(arg).read_text(encoding="utf-8")) for arg in sys.argv[1:3])
    results = verify(receipt, jwks)
    for ok, text in results:
        print(("通过  " if ok else "不通过 ") + text)
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
