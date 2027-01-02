"""授权书：主人每一次点头，都留下一份带数字签名、别人能验证的凭据。

思路来自支付行业给“代理替人花钱”定的做法（Google AP2 的 mandate）：代理说“我主人同意了”不算数，
要拿得出主人自己签的字，而且这份签字只对写明的那一单、那一步、那个金额有效。

三件事分开说清楚，免得把话说过头：

- **签名**用浏览器自带的 WebCrypto：私钥在主人手机里生成、不可导出。服务器没有这把私钥。
- **钥匙是谁的**由平台担保：同学认领身份时登记公钥，平台用自己的钥匙给每只豚豚的名片签名（名片里写着
  主人的公钥）。验证的人对的是这张签过名的名片，不是授权书里自带的那把钥匙。平台如果作恶，可以给
  假钥匙签名片；这和任何发证机构一样，防不了，所以钥匙每次更换都记在公开的更换记录里。
- **签的是什么**由手机自己核对：签名之前，手机按屏幕上显示的那张任务卡或约定重算指纹，和要签的原文
  逐项比对，对不上不签。

签名算法 ES256（P-256 + SHA-256），签名是 r||s 共 64 字节的 base64url。规范 JSON 的写法是键按字母排序、
没有空格、UTF-8 不转义；原文里只有字符串和整数，在这个范围内和 RFC 8785（JCS）的结果一样。
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature, encode_dss_signature

MAX_SKEW_SECONDS = 300  # 授权书上的时间和服务器时间最多差这么多


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def canonical(value: Any) -> str:
    """固定写法的 JSON：键按字母排序、没有多余空格。签名和算指纹都用它，换台机器结果也一样。"""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def key_id(jwk: dict[str, str]) -> str:
    """一把公钥的编号：RFC 7638 的 JWK 指纹（必需成员按字母排序的 JSON 取 SHA-256，base64url）。
    页面上显示它的前 8 位。
    """
    required = {name: jwk[name] for name in ("crv", "kty", "x", "y")}
    return b64u(hashlib.sha256(canonical(required).encode()).digest())


def new_private_key() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def _load(pem: str) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    return key


def public_jwk(pem: str) -> dict[str, str]:
    numbers = _load(pem).public_key().public_numbers()
    return {
        "kty": "EC",
        "crv": "P-256",
        "x": b64u(numbers.x.to_bytes(32, "big")),
        "y": b64u(numbers.y.to_bytes(32, "big")),
    }


def sign(pem: str, signing_input: str) -> str:
    r, s = decode_dss_signature(_load(pem).sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
    return b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def valid_jwk(jwk: dict[str, str]) -> bool:
    try:
        _public(jwk)
    except (KeyError, ValueError):
        return False
    return True


def _public(jwk: dict[str, str]) -> ec.EllipticCurvePublicKey:
    if jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
        raise ValueError("只支持 P-256 公钥")
    x, y = (int.from_bytes(b64u_decode(jwk[k]), "big") for k in ("x", "y"))
    return ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()


def verify(jwk: dict[str, str], signing_input: str, signature: str) -> bool:
    try:
        raw = b64u_decode(signature)
        if len(raw) != 64:
            return False
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        _public(jwk).verify(der, signing_input.encode(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, KeyError, ValueError):
        return False
    return True


def body(
    *, owner: str, errand_id: str, kind: str, scope: list[str], amount: int, subject: str, at: datetime
) -> str:
    """授权书的原文。``kind`` 是为哪一步签的，``amount`` 是这一步最多动用多少积分，
    ``subject`` 是主人同意的那样东西的指纹（任务卡或约定）。
    """
    return canonical(
        {
            "typ": "tuntun.errand.mandate",
            "v": 2,
            "owner": owner,
            "errandId": errand_id,
            "kind": kind,
            "scope": sorted(scope),
            "amount": amount,
            "subject": subject,
            "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )


def matches(signing_input: str, expected: str, now: datetime) -> bool:
    """签回来的原文，除了时间之外必须和这一步应有的原文一字不差；时间不能离现在超过五分钟。"""
    try:
        got, want = json.loads(signing_input), json.loads(expected)
        at = datetime.strptime(got.pop("at"), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=now.tzinfo)
    except (ValueError, KeyError, AttributeError, TypeError):
        return False
    want.pop("at")
    return bool(got == want and abs((now - at).total_seconds()) <= MAX_SKEW_SECONDS)


def used_key(signing_input: str) -> str:
    """一份授权书的指纹，记在“用过的授权书”里。同一份原文第二次出现就是重放。

    按原文记，不按签名记：同一份原文的 ECDSA 签名可以改写成另一个同样有效的写法（s 换成 n−s），
    base64url 的末位也有多余的比特，按签名记的话同一份授权书能变出几个不同的指纹。
    原文里写着主人、单号、步骤、金额、内容指纹和签名时间（到秒），正常使用不会有两份一样的。
    """
    return hashlib.sha256(signing_input.encode()).hexdigest()


# ── 平台的钥匙：给名片签名，见证没有本机钥匙的同意 ─────────────────────────


def jws_sign(
    pem: str, payload: Any, *, kid: str, typ: str = "JOSE", header: dict[str, Any] | None = None
) -> dict[str, str]:
    """给一份 JSON 做分离式 JWS 签名（RFC 7515 附录 F）：返回 ``{protected, signature}``，正文另放。

    ``header`` 是要一起签进签名头的附加项（名片用它写签发时间和有效期）。
    """
    protected = b64u(canonical({"alg": "ES256", "kid": kid, "typ": typ, **(header or {})}).encode())
    return {
        "protected": protected,
        "signature": sign(pem, f"{protected}.{b64u(canonical(payload).encode())}"),
    }


def without_empty(value: Any) -> Any:
    """去掉空字符串、空列表、空对象和 null（一层层往里去）。全去空了返回 None。

    名片签名前要做这一步（A2A 规范 8.4.1）：标准客户端是把名片读成 protobuf 再写回 JSON 来验签的，
    这一来一回空值都会消失。签的时候不去掉，对方验的就是另一串字节。官方 Python SDK 的做法相同
    （a2a.utils.signing._clean_empty），tools/check_card_sdk.py 用它实测验过本站的名片。
    """
    if isinstance(value, dict):
        cleaned = {k: c for k, v in value.items() if (c := without_empty(v)) is not None}
        return cleaned or None
    if isinstance(value, list):
        return [c for v in value if (c := without_empty(v)) is not None] or None
    return None if value == "" else value  # noqa: PLC1901（0 和 False 要留下，不能写成 not value）


def jws_verify(
    jwk: dict[str, str], payload: dict[str, Any], signature: dict[str, str], *, typ: str | None = None
) -> bool:
    """验证分离式 JWS。给了 ``typ`` 就同时核对签名头里写的用途：平台同一把钥匙签名片、回执、见证的授权书，
    用途不对的签名不能拿来顶替。
    """
    if typ is not None:
        try:
            header = json.loads(b64u_decode(signature.get("protected", "")))
        except (ValueError, TypeError):
            return False
        if not isinstance(header, dict) or header.get("typ") != typ or header.get("alg") != "ES256":
            return False
    signing_input = f"{signature.get('protected', '')}.{b64u(canonical(payload).encode())}"
    return verify(jwk, signing_input, signature.get("signature", ""))
