"""去别人的服务器上请外部豚豚帮忙：本站作为 A2A 客户端。

外部豚豚登记时可以留下自己的 A2A 地址（HTTP+JSON 绑定）。匹配到它时，本站把互助单发到那个地址，
之后定时去查对方任务的状态。发出去的报文和别人发给我们的是同一种，对方照协议文档实现就能接单。

地址是别人填的，所以出门前先检查：只走 http/https，默认不许指向本机和内网（防止借本站去探内部服务），
不跟随跳转，超时和回复大小都有上限。本机联调时设 ``ERRAND_ALLOW_LOCAL_ENDPOINTS=1`` 放开本机地址。
"""

from __future__ import annotations

import ipaddress
import os
import socket
from typing import Any
from urllib.parse import urlsplit

import httpx

from order11 import errand as ext
from order11.a2a import PROTOCOL_VERSION, Task

TIMEOUT = httpx.Timeout(10, connect=5)
MAX_REPLY_BYTES = 256_000


class Unreachable(Exception):
    """对方的地址不能用、连不上，或者回的不是协议规定的内容。"""


def local_allowed() -> bool:
    return os.environ.get("ERRAND_ALLOW_LOCAL_ENDPOINTS") == "1"


def check_endpoint(url: str) -> str:
    """检查外部豚豚留的地址能不能去。返回去掉末尾斜杠的地址；不能去就抛 ``Unreachable`` 并说明原因。"""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise Unreachable("地址要以 http:// 或 https:// 开头，不能带用户名密码")
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise Unreachable(f"解析不了这个域名：{parts.hostname}") from exc
    for entry in found:
        address = ipaddress.ip_address(entry[4][0])
        if not address.is_global and not local_allowed():
            raise Unreachable("地址指向本机或内网，不能用")
    return url.rstrip("/")


def client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, follow_redirects=False, trust_env=False)


def _headers(token: str) -> dict[str, str]:
    headers = {"A2A-Version": PROTOCOL_VERSION, "A2A-Extensions": ext.EXTENSION_URI}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _task(reply: httpx.Response, key: str | None) -> Task:
    if len(reply.content) > MAX_REPLY_BYTES:
        raise Unreachable("对方回的内容太大")
    if reply.status_code >= 400:
        raise Unreachable(f"对方回了 HTTP {reply.status_code}")
    try:
        body: Any = reply.json()
        return Task.model_validate(body[key] if key else body)
    except (ValueError, KeyError, TypeError) as exc:
        raise Unreachable("对方回的不是 A2A 规定的任务格式") from exc


def send(http: httpx.Client, endpoint: str, token: str, message: dict[str, Any], remote_id: str) -> Task:
    """把一条消息送到外部豚豚那里（不等它办完，之后自己去查）。返回它那边的任务。"""
    wire = {k: v for k, v in message.items() if k not in ("taskId", "contextId")}
    if remote_id:
        wire["taskId"] = remote_id  # 任务编号各管各的：对它说话用它的编号
    body = {"message": wire, "configuration": {"returnImmediately": True}}
    try:
        reply = http.post(f"{check_endpoint(endpoint)}/message:send", json=body, headers=_headers(token))
    except httpx.HTTPError as exc:
        raise Unreachable(f"连不上对方：{type(exc).__name__}") from exc
    return _task(reply, "task")


def look(http: httpx.Client, endpoint: str, token: str, remote_id: str) -> Task:
    """去查外部豚豚那边任务的现状。"""
    try:
        reply = http.get(f"{check_endpoint(endpoint)}/tasks/{remote_id}", headers=_headers(token))
    except httpx.HTTPError as exc:
        raise Unreachable(f"连不上对方：{type(exc).__name__}") from exc
    return _task(reply, None)


def recall(http: httpx.Client, endpoint: str, token: str, remote_id: str) -> None:
    """告诉外部豚豚这个请求撤回了。通知不到也不要紧：我方已经不再等它。"""
    try:
        http.post(f"{check_endpoint(endpoint)}/tasks/{remote_id}:cancel", headers=_headers(token))
    except (httpx.HTTPError, Unreachable):
        return
