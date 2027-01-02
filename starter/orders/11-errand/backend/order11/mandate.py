"""授权书：主人每一次点头，都留下一份带数字签名、别人能离线验证的凭据。

思路来自支付行业给“代理替人花钱”定的做法（Google AP2 的 mandate、W3C 可验证凭证）：
代理说“我主人同意了”不算数，要拿得出主人自己签的字。这里用浏览器自带的 WebCrypto：
私钥在主人手机里生成、不可导出，服务器只有公钥，所以服务器想替主人点头也点不了。

签名算法 ES256（P-256 + SHA-256），签名格式和 JWS 一样是 r||s 共 64 字节的 base64url。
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


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()[:16]


def new_custodial_key() -> str:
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
    *,
    owner: str,
    ask_id: int | None,
    errand_id: str,
    kind: str,
    scope: list[str],
    decision: str,
    fee: int,
    subject: str,
    at: datetime,
) -> str:
    """授权书的原文。``subject`` 是主人同意的那样东西的指纹（任务卡或约定）。"""
    return canonical(
        {
            "v": 1,
            "owner": owner,
            "askId": ask_id,
            "errandId": errand_id,
            "kind": kind,
            "scope": sorted(scope),
            "decision": decision,
            "fee": fee,
            "subject": subject,
            "at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    )


def same_except_time(signing_input: str, expected: str, now: datetime) -> bool:
    """手机签回来的原文，除了时间之外必须和服务器算的一字不差；时间不能离现在太远。"""
    try:
        got, want = json.loads(signing_input), json.loads(expected)
        at = datetime.strptime(got.pop("at"), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=now.tzinfo)
    except (ValueError, KeyError, AttributeError, TypeError):
        return False
    want.pop("at")
    return bool(got == want and abs((now - at).total_seconds()) <= MAX_SKEW_SECONDS)
