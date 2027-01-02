"""实时推送：后端把事件发到主题上，浏览器用一条 SSE 长连接收。

多端联动（三台手机同时看到进度）靠它。只在单进程里工作，和本模板“一题一个进程”的部署方式一致。

    bus = app.state.events
    bus.publish("student:s01", {"type": "ask", "id": 3})          # 任何线程里都可以发

    @router.get("/api/events")
    async def events(request: Request, me: str) -> StreamingResponse:
        return bus.stream(request, [f"student:{me}", "board"])

事件只是“有变化了”的通知，不带完整数据也可以：前端收到后重新拉一次接口，断线重连后也不会漏状态。
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections import defaultdict
from collections.abc import AsyncIterator, Iterable
from typing import Any

from fastapi import Request
from fastapi.responses import StreamingResponse

HEARTBEAT_SECONDS = 15.0  # 代理和手机网络会掐掉长时间没动静的连接，定时发一行注释保活
_Queue = asyncio.Queue[str]


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: dict[str, set[tuple[asyncio.AbstractEventLoop, _Queue]]] = defaultdict(set)

    def publish(self, topic: str, event: dict[str, Any]) -> None:
        """发给这个主题当前所有在线的连接。没人在线就丢掉，不排队、不报错。"""
        payload = json.dumps({"topic": topic, **event}, ensure_ascii=False)
        with self._lock:
            targets = list(self._subscribers.get(topic, ()))
        for loop, queue in targets:
            if not loop.is_closed():
                loop.call_soon_threadsafe(queue.put_nowait, payload)

    def subscribe(self, topic: str, entry: tuple[asyncio.AbstractEventLoop, _Queue]) -> None:
        """自己管队列的订阅（想在收到通知后再做点事、而不是原样转发给浏览器时用）。用完要 unsubscribe。"""
        with self._lock:
            self._subscribers[topic].add(entry)

    def unsubscribe(self, topic: str, entry: tuple[asyncio.AbstractEventLoop, _Queue]) -> None:
        with self._lock:
            self._subscribers[topic].discard(entry)

    def online(self, topic: str) -> int:
        """这个主题现在有几条连接在听。用来判断某个人是不是真的在线。"""
        with self._lock:
            return len(self._subscribers.get(topic, ()))

    def stream(self, request: Request, topics: Iterable[str]) -> StreamingResponse:
        wanted = list(topics)
        entry = (asyncio.get_running_loop(), _Queue())

        async def events() -> AsyncIterator[str]:
            with self._lock:
                for topic in wanted:
                    self._subscribers[topic].add(entry)
            try:
                yield 'data: {"type": "hello"}\n\n'
                while not await request.is_disconnected():
                    try:
                        payload = await asyncio.wait_for(entry[1].get(), HEARTBEAT_SECONDS)
                        yield f"data: {payload}\n\n"
                    except TimeoutError:
                        yield ": ping\n\n"
            finally:
                with self._lock:
                    for topic in wanted:
                        self._subscribers[topic].discard(entry)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
