"""把引擎接到真实世界：一次只让一个改动进行，提交之后再推送、润色、计时。

引擎（engine.py）只管“这一步该怎么变”，不碰线程和时间；这里负责：
- 串行：所有改动排队，一个做完再做下一个，账目不会被两个请求同时改乱；
- 提交之后：通知在线的页面、把固定句式交给大模型润色、给真人主人的待办计时、替模拟主人跑腿；
- 校园时钟：演示时可以把时间拨到饭点，页面上会标明是演示时间。
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

from fastapi import FastAPI, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from order11 import conformance, outbound
from order11.a2a import Task
from order11.engine import CAMPUS_TZ, STAGES, Engine, phrase
from order11.models import Ask, Errand, ErrandStatus, MessageRow, Student, TaskRow
from order11.world import seed_students
from saigkit.db import utcnow
from saigkit.events import EventBus
from saigkit.llm import LLM, Provenance

log = logging.getLogger("order11")


class Runtime:
    def __init__(self, app: FastAPI) -> None:
        self.factory: sessionmaker[Session] = app.state.session_factory
        self.llm: LLM = app.state.llm
        self.bus: EventBus = app.state.events
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tuntun")
        self.offset = timedelta(0)  # 演示时钟比真实时间快多少
        self.attended: set[str] = set()  # 不靠页面连接、直接声明“有真人守着”的同学（测试和脚本用）
        self.demo_clock = False
        # inline：提交后的事当场做完再返回（测试、仿真用）；否则交给后台，页面先看到结果再看到润色
        self.inline = os.environ.get("ERRAND_INLINE") == "1"
        self.ask_timeout = float(os.environ.get("ERRAND_ASK_TIMEOUT", "90"))  # 真人主人多久不回算超时（秒）
        self.pace = float(os.environ.get("ERRAND_PACE", "4"))  # 模拟主人跑腿时每一步隔几秒
        # 别的豚豚发消息来、要等结果时，最多陪它等多久（秒）：够对方主人回一次话
        self.settle_limit = self.ask_timeout + 10
        self.http = outbound.client()  # 去外部豚豚那里用的 HTTP 客户端（测试里换成假的）

    # ── 时钟和在线 ────────────────────────────────────────────────────────

    def clock(self) -> datetime:
        return utcnow() + self.offset

    def set_clock(self, hhmm: str | None) -> None:
        """把校园时间拨到今天的 hh:mm；传 None 恢复真实时间。"""
        if hhmm is None:
            self.offset, self.demo_clock = timedelta(0), False
            return
        hour, minute = map(int, hhmm.split(":"))
        local = utcnow().astimezone(CAMPUS_TZ)
        self.offset = local.replace(hour=hour, minute=minute, second=0, microsecond=0) - local
        self.demo_clock = True

    def is_online(self, student_id: str) -> bool:
        """这位同学现在有没有真人守着（手机页面开着并声明“我在”）。"""
        return student_id in self.attended or self.bus.online(f"present:{student_id}") > 0

    # ── 读和写 ────────────────────────────────────────────────────────────

    def read[T](self, fn: Callable[[Engine], T]) -> T:
        with self.factory() as session:
            return fn(Engine(session, is_online=self.is_online, clock=self.clock))

    def _engine(self, session: Session) -> Engine:
        return Engine(session, is_online=self.is_online, clock=self.clock, defer_simulated=not self.inline)

    def run[T](self, fn: Callable[[Engine], T]) -> T:
        """做一次改动：成功就提交并处理后续；出错全部回滚，什么都不留下。"""
        with self.lock, self.factory() as session:
            engine = self._engine(session)
            try:
                result = fn(engine)
                session.commit()
            except Exception:
                session.rollback()
                raise
        self._after(engine)
        return result

    def _after(self, engine: Engine) -> None:
        for topic, event in engine.notices:
            self.bus.publish(topic, event)
        for kind, row_id in engine.unphrased:
            self._later(0, self._phrase, kind, row_id)
        for ask_id in engine.think:
            self._later(self.pace * 1.5, self._simulate, ask_id, True)
        for ask_id in engine.yielded:
            self._later(self.pace * 6, self._simulate, ask_id, False)
        for delay, step in engine.later:
            self._later(delay, self.run, step)
        for errand_id in engine.legwork:
            self._later(self.pace, self._walk, errand_id)
        for task_id in engine.outbound:
            self._later(0, self._relay, task_id)
        for endpoint, token, remote_id in engine.recalls:
            self._later(0, outbound.recall, self.http, endpoint, token, remote_id)
        if not self.inline:
            for ask_id in engine.timeouts:
                self._later(self.ask_timeout, self._expire, ask_id)

    def _later(self, delay: float, fn: Callable[..., None], *args: Any) -> None:
        if self.inline:
            fn(*args)
        elif delay:
            timer = threading.Timer(delay, lambda: self.pool.submit(self._guard, fn, *args))
            timer.daemon = True
            timer.start()
        else:
            self.pool.submit(self._guard, fn, *args)

    @staticmethod
    def _guard(fn: Callable[..., None], *args: Any) -> None:
        try:
            fn(*args)
        except Exception:
            log.exception("后台任务出错：%s%s", fn.__name__, args)

    # ── 请外部豚豚帮忙 ────────────────────────────────────────────────────

    def _relay(self, task_id: str) -> None:
        """把还没送到的消息发给外部豚豚，并照它的回复更新记录；还在等它回话就过一会儿去查。"""
        job = self.read(lambda e: e.outgoing(task_id))
        if job is None:
            return
        remote_id = job.remote_id
        try:
            for row_id, wire in job.messages:
                remote = outbound.send(self.http, job.endpoint, job.token, wire, remote_id)
                remote_id = remote.id
                self._heard_back(task_id, remote, row_id)
        except outbound.Unreachable as exc:
            log.warning("外部豚豚 %s 联系不上：%s", job.endpoint, exc)
            self._gave_up(task_id, f"联系不上对方的豚豚（{exc}）")
            return
        if not self.inline:  # 测试里没有“过一会儿”，由测试自己调 check_remote
            self._later(self.pace, self.check_remote, task_id, self.clock())

    def check_remote(self, task_id: str, since: datetime | None = None) -> None:
        """去外部豚豚那里看一眼任务的现状。成交前最多等一个“主人回话”的时间；成交后一直看到这一单收场。"""
        job = self.read(lambda e: e.outgoing(task_id))
        if job is None or not job.remote_id or not job.waiting:
            return
        try:
            self._heard_back(task_id, outbound.look(self.http, job.endpoint, job.token, job.remote_id))
        except outbound.Unreachable as exc:
            self._gave_up(task_id, f"联系不上对方的豚豚（{exc}）")
        if since and (self.clock() - since).total_seconds() > self.ask_timeout:
            self._gave_up(task_id, "对方的豚豚一直没回话")
        if not self.inline:
            self._later(self.pace, self.check_remote, task_id, since)

    def _heard_back(self, task_id: str, remote: Task, relayed: int = 0) -> None:
        def write(engine: Engine) -> None:
            engine.remote_update(task_id, remote, relayed)

        self.run(write)

    def _gave_up(self, task_id: str, why: str) -> None:
        def write(engine: Engine) -> None:
            engine.remote_failed(task_id, why)

        self.run(write)

    # ── 提交之后的几件事 ──────────────────────────────────────────────────

    def _phrase(self, kind: str, row_id: int) -> None:
        with self.factory() as session:
            errand_id = phrase(self.llm, session, kind, row_id)
        if errand_id:
            self.bus.publish("board", {"type": "phrased", "errand": errand_id})
            with self.factory() as session:
                errand = session.get(Errand, errand_id)
                audience = {errand.requester_id, errand.helper_id} if errand else set()
                audience |= set(
                    session.scalars(select(TaskRow.agent_id).where(TaskRow.context_id == errand_id))
                )
            for student_id in audience - {None}:
                self.bus.publish(f"student:{student_id}", {"type": "phrased", "errand": errand_id})

    def phrase_task(self, task_id: str) -> None:
        """把一个任务里还没润色的话当场润色完。外部豚豚同步等回复时用，保证它拿到的就是最终的话。"""
        with self.factory() as session:
            ids = list(
                session.scalars(
                    select(MessageRow.id).where(MessageRow.task_id == task_id, MessageRow.persona != "")
                )
            )
        for row_id in ids:
            self._phrase("message", row_id)

    def _simulate(self, ask_id: int, patient: bool) -> None:
        self.run(lambda engine: engine.simulate(ask_id, patient=patient))

    def _expire(self, ask_id: int) -> None:
        self.run(lambda engine: engine.expire(ask_id))

    def _walk(self, errand_id: str) -> None:
        """替模拟主人跑腿：隔几秒走一步，直到送达。真人中途上线接手就停。"""

        def step(engine: Engine) -> bool:
            errand = engine.session.get(Errand, errand_id)
            if errand is None or errand.status != ErrandStatus.in_progress or not errand.helper_id:
                return False
            if engine.is_online(errand.helper_id):
                return False
            task = engine.task(errand.task_id)
            order = ["agreed", *STAGES]
            engine.progress(errand.helper_id, errand_id, order[order.index(task.stage) + 1])
            return errand.status == ErrandStatus.in_progress

        if self.run(step):
            self._later(self.pace, self._walk, errand_id)

    def startup(self) -> None:
        """启动时：写入虚构同学；上次没润色完的话按固定句式定稿，不留半截状态。"""
        with self.factory() as session:
            seed_students(session)
            conformance.seed(session)
            stale = Provenance.rule("服务重启，这句话没来得及润色").model_dump()
            for message in session.scalars(select(MessageRow).where(MessageRow.persona != "")):
                message.persona, message.provenance = "", stale
            for ask in session.scalars(select(Ask).where(Ask.persona != "")):
                ask.persona, ask.provenance = "", stale
            session.commit()
            count = len(list(session.scalars(select(Student.id))))
        log.info("校园里有 %d 只豚豚", count)


def install(app: FastAPI) -> None:
    app.state.runtime = Runtime(app)
    app.state.runtime.startup()


def runtime(request: Request) -> Runtime:
    rt: Runtime = request.app.state.runtime
    return rt
