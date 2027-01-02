"""用 A2A 官方 Python SDK 验本站名片上的签名：不是用我们自己的代码验我们自己的签名。

    uv run --with "a2a-sdk[signing]" python orders/11-errand/tools/check_card_sdk.py http://localhost:8111

做三件事，任何一件不成就以非零码退出：
1. 名片按官方的 AgentCard 结构解析，不认识的字段算错；
2. 用 SDK 的 create_signature_verifier 验每一张名片的签名，钥匙取自本站公开的 /.well-known/jwks.json；
3. 把名片里的名字改一个字再验，必须验不过（确认验的确实是内容）。
"""

from __future__ import annotations

import json
import sys
import urllib.request
from typing import Any


def _get(url: str) -> Any:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 本机地址不走代理
    with opener.open(url, timeout=10) as reply:
        return json.load(reply)


def main(base: str) -> int:
    try:
        from a2a.types import AgentCard
        from a2a.utils.signing import SignatureVerificationError, create_signature_verifier
        from google.protobuf.json_format import ParseDict
        from jwt.api_jwk import PyJWK
    except ImportError:
        print('缺官方 SDK：请用 uv run --with "a2a-sdk[signing]" 运行')
        return 2
    base = base.rstrip("/")
    keys = {key["kid"]: key for key in _get(f"{base}/.well-known/jwks.json")["keys"]}

    def key_for(kid: str | None, _jku: str | None) -> PyJWK:
        return PyJWK(keys[kid or ""])  # 只信本站 JWKS 里的钥匙，不去取名片自己给的地址

    verify = create_signature_verifier(key_for, ["ES256"])
    cards = _get(f"{base}/a2a/agents")
    for raw in cards:
        card = ParseDict(raw, AgentCard())  # 有官方结构里没有的字段会在这里报错
        verify(card)
    tampered = ParseDict({**cards[0], "name": cards[0]["name"] + "x"}, AgentCard())
    try:
        verify(tampered)
    except SignatureVerificationError:
        pass
    else:
        print("不对：改过内容的名片也验过了")
        return 1
    from importlib.metadata import version as installed

    version = installed("a2a-sdk")
    print(f"官方 SDK（a2a-sdk {version}）验过 {len(cards)} 张名片的签名，全部有效；改一个字的名片验不过。")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8111"))
