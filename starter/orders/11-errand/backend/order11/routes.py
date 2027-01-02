"""给本站页面用的接口。豚豚之间的 A2A 接口在 a2a_routes.py。

页面上“我是谁”只靠 student_id：同学全是虚构的，谁都可以扮演任何一位。
真正防冒充的是授权书：主人的手机登记公钥之后，花钱和见面的同意必须带这台手机的签名。
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from order11 import mandate, outbound
from order11.agent import NotAnErrand
from order11.engine import CAMPUS_TZ, Engine, Refused
from order11.errand import Clock
from order11.models import Ask, Errand, ErrandStatus, Ledger, MessageRow, Student, TaskRow
from order11.runtime import Runtime, runtime
from order11.schemas import (
    AskAnswer,
    AskOut,
    ErrandDetail,
    ErrandOut,
    LedgerOut,
    MessageOut,
    Profile,
    ProgressIn,
    RegisterIn,
    RegisterOut,
    Say,
    StudentOut,
    TaskOut,
)
from order11.world import DORMS, PLACES, WALK_SPEED
from saigkit.llm import LLMDep

router = APIRouter(prefix="/api", tags=["互助单"])
RuntimeDep = Annotated[Runtime, Depends(runtime)]


def _do[T](rt: Runtime, fn: Callable[[Engine], T]) -> T:
    try:
        return rt.run(fn)
    except Refused as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _student_out[T: Profile](engine: Engine, student: Student, shape: type[T] = StudentOut) -> T:  # type: ignore[assignment]
    out = shape.model_validate(student)
    out.online = engine.is_online(student.id)
    out.rating, _ = engine.reputation(student.id)
    out.done = (
        engine.session.scalar(
            select(func.count())
            .select_from(Errand)
            .where(Errand.helper_id == student.id, Errand.status == ErrandStatus.completed)
        )
        or 0
    )
    out.signing = "device" if student.device_jwk else "custodial"
    return out


def _detail(engine: Engine, errand: Errand) -> ErrandDetail:
    session = engine.session
    tasks = session.scalars(
        select(TaskRow).where(TaskRow.context_id == errand.id).order_by(TaskRow.created_at)
    )
    messages = session.scalars(
        select(MessageRow).where(MessageRow.context_id == errand.id).order_by(MessageRow.id)
    )
    asks = session.scalars(select(Ask).where(Ask.errand_id == errand.id).order_by(Ask.id))
    return ErrandDetail(
        **ErrandOut.model_validate(errand).model_dump(),
        tasks=[TaskOut.model_validate(t) for t in tasks],
        messages=[MessageOut.model_validate(m) for m in messages],
        asks=[AskOut.model_validate(a) for a in asks],
    )


class PlaceOut(BaseModel):
    name: str
    x: int
    y: int
    kind: str


class WorldOut(BaseModel):
    clock: str
    demo_clock: bool
    walk_speed: int
    places: list[PlaceOut]
    students: list[Profile]


@router.get("/world", summary="校园地图、所有同学和现在的校园时间")
def world(rt: RuntimeDep) -> WorldOut:
    def read(engine: Engine) -> WorldOut:
        students = engine.session.scalars(select(Student).order_by(Student.id))
        return WorldOut(
            clock=f"{engine.now():%H:%M}",
            demo_clock=rt.demo_clock,
            walk_speed=WALK_SPEED,
            places=[PlaceOut(name=n, x=x, y=y, kind=k) for n, (x, y, k) in PLACES.items()],
            students=[_student_out(engine, s, Profile) for s in students],
        )

    return rt.read(read)


class ClockIn(BaseModel):
    time: Clock | None = Field(description="把校园时间拨到几点；null 恢复真实时间")


@router.post("/clock", summary="演示用：拨动校园时间（页面会标明是演示时间）")
def set_clock(body: ClockIn, rt: RuntimeDep) -> dict[str, str | bool]:
    rt.set_clock(body.time)
    rt.bus.publish("board", {"type": "clock"})
    return {"clock": f"{rt.clock().astimezone(CAMPUS_TZ):%H:%M}", "demo_clock": rt.demo_clock}


class RulesIn(BaseModel):
    free_hours: list[Annotated[int, Field(ge=0, le=23)]]
    min_fee: int = Field(ge=0, le=50)
    max_walk: int = Field(ge=1, le=60)
    accepts: list[str]


@router.put(
    "/students/{student_id}/rules", summary="主人给豚豚定规矩：什么时候、什么价、多远、哪类事可以来问我"
)
def set_rules(student_id: str, body: RulesIn, rt: RuntimeDep) -> StudentOut:
    def write(engine: Engine) -> StudentOut:
        student = engine.student(student_id)
        student.free_hours, student.min_fee = sorted(set(body.free_hours)), body.min_fee
        student.max_walk, student.accepts = body.max_walk, body.accepts
        return _student_out(engine, student)

    return _do(rt, write)


class KeyIn(BaseModel):
    jwk: dict[str, str] | None = Field(
        description="这台手机生成的 P-256 公钥；null 表示这台设备不再代表这位同学"
    )


@router.put(
    "/students/{student_id}/key", summary="登记主人手机的公钥。之后花钱、见面的同意必须带这台手机的签名"
)
def set_key(student_id: str, body: KeyIn, rt: RuntimeDep) -> StudentOut:
    if body.jwk is not None and not mandate.valid_jwk(body.jwk):
        raise HTTPException(422, "公钥格式不对，需要 P-256 的 JWK")

    def write(engine: Engine) -> StudentOut:
        student = engine.student(student_id)
        student.device_jwk = body.jwk
        return _student_out(engine, student)

    return _do(rt, write)


@router.get("/students/{student_id}", summary="主人看自己：积分和给豚豚定的规矩")
def get_student(student_id: str, rt: RuntimeDep) -> StudentOut:
    try:
        return rt.read(lambda e: _student_out(e, e.student(student_id)))
    except Refused as exc:
        raise HTTPException(exc.status, str(exc)) from exc


class HomeOut(BaseModel):
    me: StudentOut
    clock: str
    demo_clock: bool
    asks: list[AskOut]
    errands: list[ErrandDetail]
    ledger: list[LedgerOut]


@router.get("/students/{student_id}/home", summary="手机首页要的全部内容：我、待办、和我有关的互助单、流水")
def home(student_id: str, rt: RuntimeDep) -> HomeOut:
    def read(engine: Engine) -> HomeOut:
        session = engine.session
        me = engine.student(student_id)
        asked = select(TaskRow.context_id).where(TaskRow.agent_id == student_id)
        mine = or_(Errand.requester_id == student_id, Errand.id.in_(asked))
        errands = session.scalars(select(Errand).where(mine).order_by(Errand.created_at.desc()).limit(8))
        asks = session.scalars(
            select(Ask).where(Ask.student_id == student_id, Ask.answer.is_(None)).order_by(Ask.id)
        )
        rows = session.scalars(
            select(Ledger).where(Ledger.student_id == student_id).order_by(Ledger.id.desc()).limit(20)
        )
        return HomeOut(
            me=_student_out(engine, me),
            clock=f"{engine.now():%H:%M}",
            demo_clock=rt.demo_clock,
            asks=[AskOut.model_validate(a) for a in asks],
            errands=[_visible(_detail(engine, e), student_id) for e in errands],
            ledger=[LedgerOut.model_validate(r) for r in rows],
        )

    try:
        return rt.read(read)
    except Refused as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _visible(detail: ErrandDetail, student_id: str) -> ErrandDetail:
    """一位同学只看得到和自己有关的往来：发起方看全部；被问到的人只看自己那一个任务。"""
    if detail.requester_id == student_id:
        detail.asks = [a for a in detail.asks if a.student_id == student_id]
        return detail
    detail.tasks = [t for t in detail.tasks if t.agent_id == student_id]
    own = {t.id for t in detail.tasks}
    detail.messages = [m for m in detail.messages if m.task_id in own]
    detail.asks = [a for a in detail.asks if a.student_id == student_id]
    return detail


@router.get("/students/{student_id}/ledger", summary="这位同学的积分流水")
def ledger(student_id: str, rt: RuntimeDep) -> list[LedgerOut]:
    return rt.read(
        lambda e: [
            LedgerOut.model_validate(row)
            for row in e.session.scalars(
                select(Ledger).where(Ledger.student_id == student_id).order_by(Ledger.id.desc()).limit(50)
            )
        ]
    )


@router.post("/students/{student_id}/errands", summary="主人对豚豚说一句话，豚豚整理成任务卡等主人确认")
def create_errand(student_id: str, body: Say, rt: RuntimeDep, llm: LLMDep) -> ErrandDetail:
    try:
        return _do(rt, lambda e: _detail(e, e.create_errand(student_id, body.text, llm)))
    except NotAnErrand as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/errands", summary="互助单列表。带 student_id 只看和这位同学有关的")
def list_errands(rt: RuntimeDep, student_id: str | None = None, limit: int = 30) -> list[ErrandOut]:
    def read(engine: Engine) -> list[ErrandOut]:
        query = select(Errand).order_by(Errand.created_at.desc()).limit(min(limit, 100))
        if student_id:
            asked = select(TaskRow.context_id).where(TaskRow.agent_id == student_id)
            query = query.where(or_(Errand.requester_id == student_id, Errand.id.in_(asked)))
        return [ErrandOut.model_validate(row) for row in engine.session.scalars(query)]

    return rt.read(read)


@router.get("/errands/{errand_id}", summary="一张互助单的全部经过：问了谁、每条消息的原文、每次主人点头")
def get_errand(errand_id: str, rt: RuntimeDep) -> ErrandDetail:
    try:
        return rt.read(lambda e: _detail(e, e.errand(errand_id)))
    except Refused as exc:
        raise HTTPException(exc.status, str(exc)) from exc


class Actor(BaseModel):
    student_id: str


@router.post("/errands/{errand_id}/cancel", summary="发起方主人撤单，冻结的积分原路退回")
def cancel_errand(errand_id: str, body: Actor, rt: RuntimeDep) -> ErrandDetail:
    return _do(rt, lambda e: _detail(e, e.cancel_errand(body.student_id, errand_id)))


class ProgressBody(ProgressIn):
    student_id: str


@router.post("/errands/{errand_id}/progress", summary="接单的主人更新进度：取到了、在路上、送到了")
def progress(errand_id: str, body: ProgressBody, rt: RuntimeDep) -> ErrandDetail:
    def write(engine: Engine) -> ErrandDetail:
        engine.progress(body.student_id, errand_id, body.stage)
        return _detail(engine, engine.errand(errand_id))

    return _do(rt, write)


@router.get("/asks", summary="豚豚等主人拿主意的事")
def list_asks(rt: RuntimeDep, student_id: str, open_only: bool = True) -> list[AskOut]:
    def read(engine: Engine) -> list[AskOut]:
        query = select(Ask).where(Ask.student_id == student_id).order_by(Ask.id.desc()).limit(50)
        if open_only:
            query = query.where(Ask.answer.is_(None))
        return [AskOut.model_validate(row) for row in engine.session.scalars(query)]

    return rt.read(read)


@router.get("/asks/{ask_id}", summary="一条待办和主人的回答（含授权书），任何人可查")
def get_ask(ask_id: int, rt: RuntimeDep) -> AskOut:
    def read(engine: Engine) -> AskOut:
        ask = engine.session.get(Ask, ask_id)
        if ask is None:
            raise HTTPException(404, "没有这条待办")
        return AskOut.model_validate(ask)

    return rt.read(read)


@router.post("/asks/{ask_id}/challenge", summary="主人要同意时，先拿到要在手机上签名的那段原文")
def challenge(ask_id: int, body: AskAnswer, rt: RuntimeDep) -> dict[str, str]:
    try:
        return {"signing_input": rt.read(lambda e: e.challenge(ask_id, body))}
    except Refused as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/asks/{ask_id}/answer", summary="主人回答：同意（带签名）、不同意，或者还个价")
def answer(ask_id: int, body: AskAnswer, rt: RuntimeDep) -> AskOut:
    return _do(rt, lambda e: AskOut.model_validate(e.answer(ask_id, body, by="human")))


@router.get("/events", summary="实时通知（SSE）。present=true 表示真人守着这位同学，豚豚会等他回答")
async def events(
    request: Request, rt: RuntimeDep, student_id: str | None = None, present: bool = False
) -> StreamingResponse:
    topics = ["board"]
    if student_id:
        topics.append(f"student:{student_id}")
        if present:
            topics.append(f"present:{student_id}")
            rt.bus.publish("board", {"type": "presence"})
    return rt.bus.stream(request, topics)


class BoardOut(BaseModel):
    errands: list[ErrandOut]
    stats: dict[str, Any]


@router.get("/board", summary="全校看板：最近的互助单和几项实时统计")
def board(rt: RuntimeDep) -> BoardOut:
    def read(engine: Engine) -> BoardOut:
        session = engine.session
        rows = list(session.scalars(select(Errand).order_by(Errand.created_at.desc()).limit(30)))
        by_status = dict(session.execute(select(Errand.status, func.count()).group_by(Errand.status)).all())
        done = by_status.get(ErrandStatus.completed, 0)
        failed = by_status.get(ErrandStatus.failed, 0)
        points = session.scalar(select(func.sum(Student.points))) or 0
        frozen = session.scalar(select(func.sum(Errand.frozen))) or 0
        minted = 100 * (session.scalar(select(func.count()).select_from(Student)) or 0)
        custody = {"device": 0, "custodial": 0}
        for record in session.scalars(select(Ask.answer).where(Ask.answer.is_not(None))):
            kind = ((record or {}).get("mandate") or {}).get("custody")
            if kind in custody:
                custody[kind] += 1
        return BoardOut(
            errands=[ErrandOut.model_validate(row) for row in rows],
            stats={
                "completed": done,
                "failed": failed,
                "open": sum(by_status.values()) - done - failed - by_status.get(ErrandStatus.cancelled, 0),
                "messages": session.scalar(select(func.count()).select_from(MessageRow)) or 0,
                "points_in_wallets": points,
                "points_frozen": frozen,
                "points_minted": minted,
                "ledger_balanced": points + frozen == minted,
                "mandates": custody,
            },
        )

    return rt.read(read)


@router.post("/external/register", summary="外部豚豚来登记：领一个身份、一个令牌和 100 积分")
def register(body: RegisterIn, request: Request, rt: RuntimeDep) -> RegisterOut:
    if body.dorm not in DORMS:
        raise HTTPException(422, f"宿舍要从这些里选：{'、'.join(DORMS)}")
    if body.jwk is not None and not mandate.valid_jwk(body.jwk):
        raise HTTPException(422, "公钥格式不对，需要 P-256 的 JWK")
    endpoint = ""
    if body.endpoint:
        try:
            endpoint = outbound.check_endpoint(body.endpoint)
        except outbound.Unreachable as exc:
            raise HTTPException(422, f"你留的 A2A 地址不能用：{exc}") from exc

    def write(engine: Engine) -> RegisterOut:
        student = Student(
            id=f"x{secrets.token_hex(3)}",
            name=body.name,
            dorm=body.dorm,
            persona="brief",
            bio="外部接入的豚豚",
            free_hours=list(range(24)),
            min_fee=0,
            max_walk=60,
            accepts=list(body.accepts) if endpoint else [],  # 留了地址才会被请去帮忙
            external=True,
            token=secrets.token_urlsafe(24),
            endpoint=endpoint,
            device_jwk=body.jwk,
        )
        engine.session.add(student)
        engine.session.flush()
        base = str(request.base_url).rstrip("/")
        return RegisterOut(
            agent=student.id,
            token=student.token or "",
            points=student.points,
            a2a_url=f"{base}/a2a",
            directory_url=f"{base}/a2a/agents",
        )

    return _do(rt, write)
