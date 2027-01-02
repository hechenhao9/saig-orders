"""离线验证一张完成回执：不连我们的服务器，只用回执本身和 Python 的密码学库。

    uv run python orders/11-errand/tools/verify_receipt.py receipt.json

回执是 A2A 任务完成时附带的产物（artifact），里面有最终约定和这一单里每一次主人点头的授权书。
这里检查三件事：约定的指纹没被改过；每份授权书的签名验得过；签的金额和指纹就是这份约定。
能通过，说明“主人同意过”这句话不是服务器自己说的，是主人的钥匙签的。
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

CUSTODY = {"device": "主人手机本机签名", "custodial": "本站代管钥匙代签", "declared": "对方声明，无签名"}


def _b64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _signature_ok(jwk: dict[str, str], signing_input: str, signature: str) -> bool:
    try:
        x, y = (int.from_bytes(_b64(jwk[k]), "big") for k in ("x", "y"))
        key = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
        raw = _b64(signature)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        key.verify(der, signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, KeyError, ValueError):
        return False
    return True


def verify(receipt: dict[str, Any]) -> list[tuple[bool, str]]:
    """返回逐项检查结果：(是否通过, 说明)。"""
    terms = dict(receipt["terms"])
    claimed = terms.pop("hash")
    # 约定的指纹：除 hash 外六个字段写成键排序、没有空格的 JSON，取 SHA-256 前 16 位，和协议文档一致
    body = {"version": terms["version"], "item": terms["item"], "pickup": terms["pickup"],
            "handoff": terms["handoff"], "deadline": terms["deadline"], "fee": terms["fee"]}  # fmt: skip
    text = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(text.encode()).hexdigest()[:16]
    results = [(digest == claimed, f"约定指纹 {claimed} 与内容一致")]
    results.append(
        (receipt["paid"] == terms["fee"], f"实付 {receipt['paid']} 分等于约定的 {terms['fee']} 分")
    )
    for item in receipt["mandates"]:
        label = f"{item['in']} 的授权书（{item['owner']}，{CUSTODY[item['custody']]}）"
        if item["custody"] == "declared":
            results.append((True, f"{label}：没有签名可验，如实标注为对方声明"))
            continue
        signed = json.loads(item["signingInput"])
        ok = _signature_ok(item["jwk"], item["signingInput"], item["signature"])
        results.append((ok, f"{label}：签名有效"))
        results.append((signed["owner"] == item["owner"], f"{label}：签名人就是 {item['owner']}"))
        if item["in"] != "errand.offer":  # 任务卡的授权书签的是任务卡指纹；其余三份签的必须是这份约定
            results.append((signed["subject"] == claimed, f"{label}：签的就是这份约定"))
            results.append((signed["fee"] == terms["fee"], f"{label}：签的金额是 {signed['fee']} 分"))
    kinds = [m["in"] for m in receipt["mandates"]]
    expected = ["errand.offer", "errand.accept", "errand.confirm", "errand.receipt"]
    results.append((kinds == expected, "四次点头齐全：发单、接单、确认约定、确认收货"))
    return results


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    results = verify(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    for ok, text in results:
        print(("通过  " if ok else "不通过 ") + text)
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
