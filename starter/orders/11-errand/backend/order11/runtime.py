"""把引擎接到真实世界：一次只让一个改动进行，提交之后推送通知，到点去做排好的事。

引擎（engine.py）只管“这一步该怎么变”，不碰线程和时间；这里负责：
- 串行：所有改动排队，一个做完再做下一个，账目不会被两个请求同时改乱（所以只能跑一个进程，见 README）；
- 排好的事：引擎把“过一会儿要做的事”写进 ``jobs`` 表，这里有一个循环到点取出来做。表在数据库里，
  进程重启后接着做，不会有单子因为重启卡在半路；
- 两个时钟：校园时间可以在演示时拨动，只用来判断“这位同学有没有空”“赶不赶得上”；
  签名、记录、计时一律用真实时间。

测试和生产走的是同一套代码：测试只是把各种“过一会儿”设成 0、把时钟换成手拨的，然后自己调 ``drain``。
"""

from __future__ import annotations

import ipaddress
import logging
import os
import secrets
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Any

from fastapi import FastAPI, Request
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from order11 import conformance, outbound, phrasing
from order11.a2a import Task
from order11.engine import CAMPUS_TZ, STAGES, Delays, Engine, Platform
from order11.models import Errand, ErrandStatus, Job, Setting, Student, TaskRow
from order11.world import seed_students
from saigkit.db import utcnow
from saigkit.events import EventBus
from saigkit.llm import LLM

log = logging.getLogger("order11")
SLOW = {"phrase", "relay", "poll", "recall"}  # 要等大模型或者别人服务器的事：另用一组线程，拖不住记账
POLL_LIMIT = 40  # 成交后去外部豚豚那里最多查这么多次（间隔逐次拉长，约两小时），之后留给主人按超时撤单
MAX_ATTEMPTS = 8  # 一件排好的事最多做几次。每次失败后隔得更久再试（5 秒起，翻倍，最长 5 分钟）
LLM_PER_MINUTE = 120  # 全站每分钟最多调多少次大模型去润色：超了的句子就用固定句式，不排队


class NoPublicUrl(Exception):
    """来访者用的地址不是本机或内网地址，而服务器没有配置自己的对外地址。"""


class Runtime:
    def __init__(self, app: FastAPI, *, delays: Delays | None = None, background: bool = True) -> None:
        self.factory: sessionmaker[Session] = app.state.session_factory
        self.llm: LLM = app.state.llm
        self.bus: EventBus = app.state.events
        self.lock = threading.RLock()
        self.only_process: IO[str] | None = None  # 数据目录上的独占锁，见 _only_process
        self.offset = timedelta(0)  # 演示时钟比真实时间快多少
        self.demo_clock = False
        self.skew = timedelta(0)  # 测试里把真实时间往前拨了多少（线上永远是 0）
        pace = float(os.environ.get("ERRAND_PACE", "4"))
        self.delays = delays or Delays(
            think=pace * 1.5,
            give_way=pace * 6,
            owner_reply=float(os.environ.get("ERRAND_ASK_TIMEOUT", "90")),
            owner_confirm=float(os.environ.get("ERRAND_CONFIRM_TIMEOUT", "300")),
            abandon=float(os.environ.get("ERRAND_ABANDON_SECONDS", "120")),
            step=pace,
            auto_release=float(value) if (value := os.environ.get("ERRAND_AUTO_RELEASE_SECONDS")) else None,
        )
        # 别的豚豚发消息来、要等结果时，最多陪它等多久（秒）：够对方主人回一次话
        self.settle_limit = self.delays.owner_reply + 10
        self.http = outbound.client()  # 去外部豚豚那里用的 HTTP 客户端（测试里换成假的）
        self.platform = _platform(app)
        self.background = background
        self.quick = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tuntun")
        self.slow = ThreadPoolExecutor(max_workers=4, thread_name_prefix="tuntun-io")
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._scripts: list[Callable[[Engine], None]] = []  # 协议自检豚豚照剧本往下走的几步，不落库
        self._loop: threading.Thread | None = None
        self._seen: dict[str, float] = {}
        self._tickets: dict[str, tuple[str, float]] = {}
        self.registrations: dict[str, list[float]] = {}  # 外部豚豚登记的限速：来源 → 最近几次的时刻
        self.claims: dict[str, list[float]] = {}  # 认领的限速，同上
        self._holders: dict[str, str] = {}  # 哪位同学是从哪个来源认领的（限制一个来源同时占几位）
        # 同一个来源同时最多占着几位同学：一个循环把 24 位全占掉，别人就没法用了
        self.claims_held = int(os.environ.get("ERRAND_CLAIMS_PER_SOURCE", "12"))
        self.claim_per_minute = int(os.environ.get("ERRAND_CLAIMS_PER_MINUTE", "12"))
        self._llm_calls: list[float] = []
        # 对外的地址：名片、登记结果里写的都是它。不从请求头里取，
        # 否则谁都能让平台给“指向他自己服务器”的名片签名
        self.public_url = os.environ.get("ERRAND_PUBLIC_URL", "").rstrip("/")
        self._started = time.monotonic()
        self.claim_idle = float(os.environ.get("ERRAND_CLAIM_IDLE_SECONDS", "600"))

    # ── 时钟和在线 ────────────────────────────────────────────────────────

    def real_clock(self) -> datetime:
        return utcnow() + self.skew

    def clock(self) -> datetime:
        """校园时间：真实时间加上演示时拨的偏移。"""
        return self.real_clock() + self.offset

    def set_clock(self, hhmm: str | None, session: Session | None = None) -> None:
        """把校园时间拨到今天的 hh:mm；传 None 恢复真实时间。给了 ``session`` 就记进数据库，重启后还在。"""
        if hhmm is None:
            self.offset, self.demo_clock = timedelta(0), False
        else:
            hour, minute = map(int, hhmm.split(":"))
            local = self.real_clock().astimezone(CAMPUS_TZ)
            self.offset = local.replace(hour=hour, minute=minute, second=0, microsecond=0) - local
            self.demo_clock = True
        if session is not None:
            value = {"offset_seconds": self.offset.total_seconds(), "demo": self.demo_clock}
            session.merge(Setting(key="clock", value=value))

    def _load_clock(self, session: Session) -> None:
        saved = session.get(Setting, "clock")
        if saved is not None:
            self.offset = timedelta(seconds=float(saved.value.get("offset_seconds", 0)))
            self.demo_clock = bool(saved.value.get("demo"))

    def public_base(self, request: Request) -> str:
        """本站对外的地址。配置了 ERRAND_PUBLIC_URL 就用它；没配置时只认本机和内网地址（开发、局域网演示），
        别的 Host 一律不认：名片上的接口地址要由平台签名，不能是来访者在请求头里随手写的。
        """
        if self.public_url:
            return self.public_url
        host = request.url.hostname or ""
        try:
            local = host in ("localhost", "testserver") or ipaddress.ip_address(host).is_private
        except ValueError:
            local = False
        if not local:
            raise NoPublicUrl(host)
        return str(request.base_url).rstrip("/")

    def hold(self, student_id: str, source: str) -> None:
        self._holders[student_id] = source

    def drop(self, student_id: str) -> None:
        self._holders.pop(student_id, None)

    def held_by(self, source: str, session: Session) -> int:
        """这个来源现在占着几位同学（已经被收回或交还的不算）。用调用方手上的会话查，不另开一个。"""
        claimed = set(session.scalars(select(Student.id).where(Student.claim_hash.is_not(None))))
        self._holders = {sid: src for sid, src in self._holders.items() if sid in claimed}
        return sum(1 for src in self._holders.values() if src == source)

    def llm_budget(self) -> bool:
        """这一分钟还能不能再调大模型润色。外部豚豚能让本站替自己的每条回复润色，不设上限等于让别人花我们的额度。"""
        now = time.monotonic()
        self._llm_calls = [at for at in self._llm_calls if now - at < 60]
        if len(self._llm_calls) >= LLM_PER_MINUTE:
            return False
        self._llm_calls.append(now)
        return True

    def touch(self, student_id: str) -> None:
        """这位同学的设备刚刚来过。"""
        self._seen[student_id] = time.monotonic()

    def idle(self, student_id: str) -> bool:
        """认领这位同学的设备是不是很久没动静了（默认十分钟）：是的话别人可以重新认领。"""
        last = self._seen.get(student_id, self._started)
        return not self.is_online(student_id) and time.monotonic() - last > self.claim_idle

    def issue_ticket(self, student_id: str) -> str:
        """浏览器的 EventSource 带不了请求头：先用凭据换一张一次性的票，再拿票开实时通知。"""
        now = time.monotonic()
        self._tickets = {t: v for t, v in self._tickets.items() if v[1] > now}
        ticket = secrets.token_urlsafe(24)
        self._tickets[ticket] = (student_id, now + 30)
        return ticket

    def redeem_ticket(self, ticket: str) -> str | None:
        student_id, expires = self._tickets.pop(ticket, ("", 0.0))
        return student_id if student_id and expires > time.monotonic() else None

    def is_online(self, student_id: str) -> bool:
        """这位同学的手机页面现在开着没有。只用于显示，不影响任何决定。"""
        return self.bus.online(f"present:{student_id}") > 0

    # ── 读和写 ────────────────────────────────────────────────────────────

    def _engine(self, session: Session) -> Engine:
        return Engine(
            session,
            platform=self.platform,
            clock=self.clock,
            real_clock=self.real_clock,
            is_online=self.is_online,
            delays=self.delays,
        )

    def read[T](self, fn: Callable[[Engine], T]) -> T:
        with self.factory() as session:
            return fn(self._engine(session))

    def run[T](self, fn: Callable[[Engine], T]) -> T:
        """做一次改动：成功就提交并推送通知；出错全部回滚，什么都不留下（包括它排的事）。"""
        with self.lock, self.factory() as session:
            engine = self._engine(session)
            try:
                result = fn(engine)
                session.commit()
            except Exception:
                session.rollback()
                raise
        for topic, event in engine.notices:
            self.bus.publish(topic, event)
        for delay, step in engine.scripts:
            self.script(delay, step)
        if self.background:
            self._wake.set()
        else:
            self.drain()
        return result

    def script(self, delay: float, step: Callable[[Engine], None]) -> None:
        """过一会儿再走一步。只给协议自检豚豚照剧本回话用：这几步不落库，重启就没了也无妨。"""
        if not self.background:
            self._scripts.append(step)
            return
        timer = threading.Timer(delay, lambda: self.quick.submit(self._guard, "script", self.run, step))
        timer.daemon = True
        timer.start()

    # ── 排好的事 ──────────────────────────────────────────────────────────

    def _take(self, limit: int = 50) -> list[tuple[int, str, dict[str, Any]]]:
        """取出到点的事，并标上“已经开始”。同一件事不会被取两次。"""
        now = self.real_clock()
        with self.lock, self.factory() as session:
            rows = session.scalars(
                select(Job)
                .where(Job.started_at.is_(None), Job.dead.is_(False), Job.run_at <= now)
                .order_by(Job.run_at, Job.id)
                .limit(limit)
            )
            taken = [(row.id, row.kind, dict(row.args)) for row in rows]
            if taken:
                session.execute(update(Job).where(Job.id.in_([t[0] for t in taken])).values(started_at=now))
                session.commit()
        return taken

    def drain(self) -> None:
        """把到点的事当场做完（做的过程中新排的、也到点了的，一并做完）。测试用它代替后台循环。"""
        if getattr(self, "_draining", False):
            return
        self._draining = True
        try:
            while True:
                scripts, self._scripts = self._scripts, []
                for step in scripts:
                    self.run(step)
                taken = self._take()
                if not taken and not self._scripts:
                    return
                for job_id, kind, args in taken:
                    self._do(job_id, kind, args)
        finally:
            self._draining = False

    def run_until_idle(self, within: float = 30.0) -> None:
        """测试和仿真用（只在不开后台循环时）：把时间拨到下一件排好的事上并做掉，
        直到 ``within`` 秒内没事可做。

        走的是和线上同一张任务表、同一套处理函数，只是不用真的等。
        """
        if self.background:
            raise RuntimeError("后台循环开着的时候不能拨时间")
        limit = self.real_clock() + timedelta(seconds=within)
        while True:
            self.drain()
            with self.factory() as session:
                due = session.scalar(
                    select(func.min(Job.run_at)).where(Job.started_at.is_(None), Job.dead.is_(False))
                )
            if due is None:
                return
            due = due if due.tzinfo else due.replace(tzinfo=limit.tzinfo)
            if due > limit:
                return
            self.skew += max(due - self.real_clock(), timedelta(0))

    def _tick(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(0.5)
            self._wake.clear()
            try:
                for job_id, kind, args in self._take():
                    pool = self.slow if kind in SLOW else self.quick
                    pool.submit(self._do, job_id, kind, args)
            except Exception:
                log.exception("取排好的事时出错")

    def _do(self, job_id: int, kind: str, args: dict[str, Any]) -> None:
        """做一件排好的事。做成了才从表里删掉；没做成就留着，隔一会儿再试，试够次数标成“卡住”等人看。

        每件事重做一遍都是安全的（处理函数开头都会先看现状，已经办过就什么都不做），所以可以放心重试。
        自动放款、到点收场这类事要是一出错就丢掉，冻结的积分就永远没人管了。
        """
        error = ""
        try:
            getattr(self, f"_job_{kind}")(**args)
        except Exception as exc:
            log.exception("后台的事没做成：%s", kind)  # 不记参数：里面可能有凭据
            error = type(exc).__name__
        with self.factory() as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            if not error:
                session.delete(job)
            else:
                job.attempts, job.error, job.started_at = job.attempts + 1, error, None
                job.dead = job.attempts >= MAX_ATTEMPTS
                job.run_at = self.real_clock() + timedelta(seconds=min(5 * 2**job.attempts, 300))
            session.commit()

    @staticmethod
    def _guard(kind: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        try:
            fn(*args, **kwargs)
        except Exception:
            log.exception("后台的事没做成：%s", kind)  # 不记参数：里面可能有凭据

    def _job_simulate(self, ask: int, patient: bool) -> None:
        self.run(lambda engine: engine.simulate(ask, patient=patient))

    def _job_expire(self, ask: int) -> None:
        self.run(lambda engine: engine.expire(ask))

    def _job_screened(self, task: str) -> None:
        self.run(lambda engine: engine.screened(task))

    def _job_abandoned(self, errand: str, asked: int) -> None:
        self.run(lambda engine: engine.abandoned(errand, asked))

    def _job_lapse(self, errand: str) -> None:
        self.run(lambda engine: engine.lapse(errand))

    def _job_auto_release(self, errand: str) -> None:
        self.run(lambda engine: engine.auto_release(errand))

    def _job_phrase(self, what: str, row: int) -> None:
        with self.factory() as session:
            errand_id = phrasing.phrase(self.llm if self.llm_budget() else None, session, what, row)
            if not errand_id:
                return
            errand = session.get(Errand, errand_id)
            audience = {errand.requester_id, errand.helper_id} if errand else set()
            audience |= set(session.scalars(select(TaskRow.agent_id).where(TaskRow.context_id == errand_id)))
        self.bus.publish("board", {"type": "phrased", "errand": errand_id})
        for student_id in audience - {None}:
            self.bus.publish(f"student:{student_id}", {"type": "phrased", "errand": errand_id})

    def _job_walk(self, errand: str) -> None:
        """替模拟主人跑腿：隔几秒走一步，直到送达。中途有真人认领了这位同学就停，剩下的由他自己点。"""

        def step(engine: Engine) -> None:
            row = engine.session.get(Errand, errand)
            if row is None or row.status != ErrandStatus.in_progress or not row.helper_id:
                return
            if engine.student(row.helper_id).claim_hash is not None:
                return
            task = engine.task(row.task_id)
            order = ["agreed", *STAGES]
            stage = order[order.index(task.stage) + 1]
            spent = (row.terms or {}).get("goods", 0) if stage == "delivered" else 0
            engine.progress(row.helper_id, errand, stage, spent=spent)
            if row.status == ErrandStatus.in_progress:
                engine.schedule("walk", engine.delays.step, errand=errand)

        self.run(step)

    # ── 请外部豚豚帮忙 ────────────────────────────────────────────────────

    def _job_relay(self, task: str) -> None:
        """把还没送到的消息发给外部豚豚，并照它的回复更新记录；还在等它回话就过一会儿去查。"""
        job = self.read(lambda e: e.outgoing(task))
        if job is None or not job.messages:
            return
        remote_id = job.remote_id
        try:
            for row_id, wire in job.messages:
                remote = outbound.send(self.http, job.endpoint, job.token, wire, remote_id)
                remote_id = remote.id
                self._heard_back(task, remote, row_id)
        except outbound.Unreachable as exc:
            log.warning("外部豚豚联系不上：%s", exc)
            self._gave_up(task, f"联系不上对方的豚豚（{exc}）")
            return
        self.run(lambda e: e.schedule("poll", e.delays.step, task=task, attempt=1))

    def _job_poll(self, task: str, attempt: int) -> None:
        """去外部豚豚那里看一眼任务的现状。成交前最多等一个“主人回话”的时间；成交后越查越稀，查够次数就停。"""
        job = self.read(lambda e: e.outgoing(task))
        if job is None or not job.remote_id or not job.waiting:
            return
        try:
            self._heard_back(task, outbound.look(self.http, job.endpoint, job.token, job.remote_id))
        except outbound.Unreachable as exc:
            self._gave_up(task, f"联系不上对方的豚豚（{exc}）")
        step = self.delays.step
        agreed = self.read(lambda e: bool(e.task(task).stage))
        if not agreed and attempt * step > self.delays.owner_reply:
            self._gave_up(task, "对方的豚豚一直没回话")
            return
        if attempt < POLL_LIMIT:
            wait = step if not agreed else min(step * 2 ** min(attempt // 4, 6), 300)
            self.run(lambda e: e.schedule("poll", wait, task=task, attempt=attempt + 1))

    def check_remote(self, task_id: str) -> None:
        """立刻去外部豚豚那里看一眼（测试和运营工具用）。"""
        self._job_poll(task_id, POLL_LIMIT)

    def _job_recall(self, student: str, remote: str) -> None:
        target = self.read(lambda e: (e.student(student).endpoint, e.student(student).callback_token))
        if target[0]:
            outbound.recall(self.http, target[0], target[1], remote)

    def _heard_back(self, task_id: str, remote: Task, relayed: int = 0) -> None:
        self.run(lambda engine: engine.remote_update(task_id, remote, relayed))

    def _gave_up(self, task_id: str, why: str) -> None:
        self.run(lambda engine: engine.remote_failed(task_id, why))

    # ── 启动和关闭 ────────────────────────────────────────────────────────

    def startup(self) -> None:
        """启动：写入虚构同学；上次进程取走但没做完的事放回去重做（每件事重做一遍都是安全的）。"""
        with self.factory() as session:
            engine = self._engine(session)
            for student in seed_students(session):
                engine.welcome(student)
            conformance.seed(session)
            self._load_clock(session)
            session.execute(update(Job).where(Job.started_at.is_not(None)).values(started_at=None))
            session.commit()
            count = len(list(session.scalars(select(Student.id))))
        log.info("校园里有 %d 只豚豚", count)
        if self.background:
            self._loop = threading.Thread(target=self._tick, name="tuntun-jobs", daemon=True)
            self._loop.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._loop is not None:
            self._loop.join(timeout=2)
        self.quick.shutdown(wait=False, cancel_futures=True)
        self.slow.shutdown(wait=False, cancel_futures=True)
        self.http.close()
        if self.only_process is not None:
            self.only_process.close()
            self.only_process = None


def _platform(app: FastAPI) -> Platform:
    """平台的钥匙放在数据目录里的一个文件里（只有本机用户可读），不进数据库。测试里每次现生成一把。"""
    directory: Path | None = getattr(app.state, "data_dir", None)
    if directory is None:
        return Platform.new()
    path = directory / "11-errand-platform-key.pem"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(Platform.new().pem, encoding="utf-8")
    return Platform.load(path.read_text(encoding="utf-8"))


def _only_process(directory: Path) -> IO[str]:
    """同一个数据目录只让一个进程用：串行执行、实时通知和限速都在进程内存里，开第二个进程会各算各的。
    第二个进程启动时在这里当场报错，而不是悄悄跑起来把账算乱。返回的文件句柄要一直拿着，进程退出时自动放开。
    """
    handle = (directory / "11-errand.lock").open("a+", encoding="utf-8")
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise RuntimeError(
            f"数据目录 {directory} 已经有一个进程在用。"
            "这道题只支持单进程：不要开多个 worker，也不要对同一个数据目录起两份。"
        ) from exc
    return handle


def install(app: FastAPI) -> Runtime:
    directory: Path | None = getattr(app.state, "data_dir", None)
    held = _only_process(directory) if directory is not None else None
    try:
        app.state.runtime = Runtime(app, background=os.environ.get("ERRAND_MANUAL_JOBS") != "1")
        app.state.runtime.only_process = held
        app.state.runtime.startup()
    except BaseException:
        if held is not None:
            held.close()
        raise
    return app.state.runtime  # type: ignore[no-any-return]


def runtime(request: Request) -> Runtime:
    rt: Runtime = request.app.state.runtime
    return rt
