"""去别人的服务器上请外部豚豚帮忙：本站作为 A2A 客户端。

外部豚豚登记时可以留下自己的 A2A 地址（HTTP+JSON 绑定）。匹配到它时，本站把互助单发到那个地址，
之后定时去查对方任务的状态。发出去的报文和别人发给我们的是同一种，对方照协议文档实现就能接单。

地址是别人填的，所以每次出门都先检查：
- 只走 http/https，默认不许指向本机和内网（防止借本站去探内部服务），不跟随跳转；
- 域名只解析一次，检查的是哪个 IP，连的就是哪个 IP（防止检查时指向外网、连接时改指内网）；
- 一次请求从头到尾有总时限；回复边收边数，超过上限立刻断开，不会先把它全读进内存；
- 出示的是对方登记时自己定的凭据，不是本站发给它的令牌。
本机联调时设 ``ERRAND_ALLOW_LOCAL_ENDPOINTS=1`` 放开本机地址。
"""

from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import socket
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from order11 import errand as ext
from order11.a2a import PROTOCOL_VERSION, Task

TIMEOUT = httpx.Timeout(10, connect=5)
DEADLINE_SECONDS = 15.0  # 一次请求总共最多花多久（单次读写的超时管不住“每秒回一个字节”的对手）
MAX_REPLY_BYTES = 256_000


class Unreachable(Exception):
    """对方的地址不能用、连不上，或者回的不是协议规定的内容。"""


def local_allowed() -> bool:
    return os.environ.get("ERRAND_ALLOW_LOCAL_ENDPOINTS") == "1"


@dataclass(frozen=True)
class Target:
    """检查过的地址：``url`` 里的主机已经换成解析出来的 IP，原来的域名放在 Host 头和证书校验里。"""

    url: str
    host: str
    secure: bool


def _resolve(url: str) -> Target:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise Unreachable("地址要以 http:// 或 https:// 开头，不能带用户名密码")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        found = socket.getaddrinfo(parts.hostname, port, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise Unreachable(f"解析不了这个域名：{parts.hostname}") from exc
    addresses = [ipaddress.ip_address(entry[4][0]) for entry in found]
    if not addresses:
        raise Unreachable(f"解析不了这个域名：{parts.hostname}")
    if not local_allowed() and any(not address.is_global for address in addresses):
        raise Unreachable("地址指向本机或内网，不能用")
    first = addresses[0]
    literal = f"[{first}]" if first.version == 6 else str(first)
    pinned = parts._replace(netloc=f"{literal}:{port}").geturl().rstrip("/")
    host = parts.hostname if parts.port is None else f"{parts.hostname}:{parts.port}"
    return Target(url=pinned, host=host, secure=parts.scheme == "https")


def check_endpoint(url: str) -> str:
    """登记时检查外部豚豚留的地址能不能去。返回去掉末尾斜杠的地址；不能去就抛 ``Unreachable`` 并说明原因。"""
    _resolve(url)
    return url.rstrip("/")


def client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False)


def _headers(token: str, host: str) -> dict[str, str]:
    headers = {"A2A-Version": PROTOCOL_VERSION, "A2A-Extensions": ext.EXTENSION_URI, "Host": host}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _call(
    http: httpx.Client, method: str, endpoint: str, path: str, token: str, body: Any = None
) -> tuple[int, bytes]:
    """去对方那里一趟。返回（状态码，回复内容）。"""
    target = _resolve(endpoint)
    started = time.monotonic()
    extensions = {"sni_hostname": target.host.split(":")[0]} if target.secure else {}
    try:
        with http.stream(
            method, target.url + path, json=body, headers=_headers(token, target.host), extensions=extensions
        ) as reply:
            chunks, size = [], 0
            for chunk in reply.iter_bytes():
                size += len(chunk)
                if size > MAX_REPLY_BYTES:
                    raise Unreachable("对方回的内容太大")
                if time.monotonic() - started > DEADLINE_SECONDS:
                    raise Unreachable("对方回得太慢")
                chunks.append(chunk)
            return reply.status_code, b"".join(chunks)
    except httpx.HTTPError as exc:
        raise Unreachable(f"连不上对方：{type(exc).__name__}") from exc


def _task(status: int, content: bytes, key: str | None) -> Task:
    if status >= 400:
        raise Unreachable(f"对方回了 HTTP {status}")
    try:
        body: Any = json.loads(content)
        return Task.model_validate(body[key] if key else body)
    except (ValueError, KeyError, TypeError) as exc:
        raise Unreachable("对方回的不是 A2A 规定的任务格式") from exc


def send(http: httpx.Client, endpoint: str, token: str, message: dict[str, Any], remote_id: str) -> Task:
    """把一条消息送到外部豚豚那里（不等它办完，之后自己去查）。返回它那边的任务。"""
    wire = {k: v for k, v in message.items() if k not in ("taskId", "contextId")}
    if remote_id:
        wire["taskId"] = remote_id  # 任务编号各管各的：对它说话用它的编号
    body = {"message": wire, "configuration": {"returnImmediately": True}}
    return _task(*_call(http, "POST", endpoint, "/message:send", token, body), "task")


def look(http: httpx.Client, endpoint: str, token: str, remote_id: str) -> Task:
    """去查外部豚豚那边任务的现状。"""
    return _task(*_call(http, "GET", endpoint, f"/tasks/{remote_id}", token), None)


def recall(http: httpx.Client, endpoint: str, token: str, remote_id: str) -> None:
    """告诉外部豚豚这个请求撤回了。通知不到也不要紧：我方已经不再等它。"""
    with contextlib.suppress(Unreachable):
        _call(http, "POST", endpoint, f"/tasks/{remote_id}:cancel", token)
