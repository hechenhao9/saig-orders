"""给本站页面用的接口。豚豚之间的 A2A 接口在 a2a_routes.py。

谁能做什么：
- 公开的只有四样：校园地图和同学的公开资料、全校看板（不含原话和备注）、钥匙更换记录、平台公钥。
- 其余都要先“认领”一位虚构同学。认领拿到一张只存在这台设备上的凭据和一个只显示一次的恢复码
  （服务器只存它们的 SHA-256）。之后看这位同学的待办、流水、互助单，替他回答、撤单、报进度，
  都要带凭据，只能动自己的。
- 被认领的同学，系统一次也不替他点头：没人回就按“不同意”处理。没被认领的才由模拟主人回答。
- 别的设备想接手：有恢复码随时可以（这就是主人自己换了手机）；没有恢复码，要等原设备十分钟没动静，
  而且这位同学名下不能有在办的单。有积分冻结着、有人在路上的时候，没有恢复码谁也接不了手。
- 登记了本机钥匙之后，换钥匙、停用钥匙、交还身份都要旧钥匙签字；钥匙丢了用恢复码回来，旧钥匙作废，
  这件事会留在公开记录和之后每一张回执里。
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select

from order11 import mandate, matching, outbound
from order11.agent import CannotCard, parse_card
from order11.engine import CAMPUS_TZ, Engine, Refused
from order11.errand import EXTENSION_URI, MAX_FEE, Clock
from order11.models import (
    Ask,
    AskKind,
    Errand,
    ErrandStatus,
    Job,
    KeyEvent,
    Ledger,
    MessageRow,
    Student,
    TaskRow,
)
from order11.runtime import NoPublicUrl, Runtime, runtime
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
from order11.world import CATEGORIES, DORMS, PLACES, WALK_SPEED, seed_names
from saigkit.db import utcnow
from saigkit.llm import LLMDep

router = APIRouter(prefix="/api", tags=["互助单"])
public = APIRouter(tags=["公开信息"])
RuntimeDep = Annotated[Runtime, Depends(runtime)]
Limit = Annotated[int, Query(ge=1, le=100)]

PROTOCOL_DOC = Path(__file__).resolve().parents[2] / "protocol" / "README.md"
ROTATE_TYP = "tuntun.key.rotate"
RELEASE_TYP = "tuntun.seat.release"
CLOSED = (ErrandStatus.completed, ErrandStatus.failed, ErrandStatus.cancelled)
MAX_EXTERNAL = 200  # 外部豚豚最多登记这么多只：每只登记都会发起始积分，不设上限等于无限印钱
REGISTER_PER_MINUTE = 5  # 同一个来源每分钟最多登记几只
# 外部豚豚的称呼里不许出现的词：这些字会出现在本站主人的屏幕上，装成系统或平台说话就是骗人点头
OFFICIAL_WORDS = ("系统", "平台", "官方", "管理员", "客服", "通知", "豚豚校园", "运营")


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _do[T](rt: Runtime, fn: Callable[[Engine], T]) -> T:
    try:
        return rt.run(fn)
    except Refused as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _see[T](rt: Runtime, fn: Callable[[Engine], T]) -> T:
    try:
        return rt.read(fn)
    except Refused as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def me(rt: RuntimeDep, authorization: Annotated[str | None, Header()] = None) -> str:
    """这台设备认领的是哪位同学。没带凭据、凭据不对都是 401。"""
    secret = (authorization or "").removeprefix("Bearer ").strip()
    found = (
        rt.read(lambda e: e.session.scalar(select(Student.id).where(Student.claim_hash == _hash(secret))))
        if secret
        else None
    )
    if found is None:
        raise HTTPException(401, "先认领一位同学再操作", headers={"WWW-Authenticate": "Bearer"})
    rt.touch(found)
    return found


Me = Annotated[str, Depends(me)]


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
    out.claimed = student.claim_hash is not None
    out.key_id = mandate.key_id(student.device_jwk) if student.device_jwk else ""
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
    deal = session.get(TaskRow, errand.task_id) if errand.task_id else None
    receipt = next((a for a in (deal.artifacts if deal else []) if a["artifactId"] == "receipt"), None)
    return ErrandDetail(
        receipt=receipt["parts"][0]["data"] if receipt else None,
        cancellable=engine.cancellable(errand),
        retry_fee=engine.retry_fee(errand),
        overdue_minutes=max(0, -matching.minutes_left(engine.due(errand), engine.now()))
        if errand.status == ErrandStatus.in_progress and errand.due_at is not None
        else 0,
        **ErrandOut.model_validate(errand).model_dump(),
        tasks=[TaskOut.model_validate(t) for t in tasks],
        messages=[MessageOut.model_validate(m) for m in messages],
        asks=[AskOut.model_validate(a) for a in asks],
    )


def _visible(detail: ErrandDetail, student_id: str) -> ErrandDetail:
    """一位同学只看得到和自己有关的往来：发起方看全部；被问到的人只看自己那一个任务。
    取件码只给发起方和已经成交的接单人。
    """
    detail.asks = [a for a in detail.asks if a.student_id == student_id]
    if detail.requester_id == student_id:
        return detail
    detail.cancellable, detail.retry_fee = False, None
    if detail.helper_id != student_id:
        detail.receipt, detail.dispute_note, detail.overdue_minutes = None, "", 0
    detail.tasks = [t for t in detail.tasks if t.agent_id == student_id]
    own = {t.id for t in detail.tasks}
    detail.messages = [m for m in detail.messages if m.task_id in own]
    detail.raw_text, detail.notes, detail.guessed = "", [], []
    if detail.helper_id != student_id:
        detail.code, detail.terms, detail.spent = "", None, 0
    return detail


def _mine(student_id: str) -> Any:
    asked = select(TaskRow.context_id).where(TaskRow.agent_id == student_id)
    return or_(Errand.requester_id == student_id, Errand.id.in_(asked))


def _own_errand(engine: Engine, errand_id: str, student_id: str) -> Errand:
    """和我有关的一张互助单。和我无关的，一律当作没有：不透露它存在。"""
    found = engine.session.scalar(select(Errand).where(Errand.id == errand_id, _mine(student_id)))
    if found is None:
        raise Refused("没有这张互助单", status=404, reason="NOT_FOUND")
    return found


def _own_ask(engine: Engine, ask_id: int, student_id: str) -> Ask:
    ask = engine.session.get(Ask, ask_id)
    if ask is None or ask.student_id != student_id:
        raise Refused("没有这条待办", status=404, reason="NOT_FOUND")
    return ask


# ── 公开信息 ──────────────────────────────────────────────────────────────


class PlaceOut(BaseModel):
    name: str
    x: int
    y: int
    kind: str


class WorldOut(BaseModel):
    clock: str
    demo_clock: bool
    walk_speed: int
    round_size: int  # 每轮最多问几位
    max_rounds: int  # 最多问几轮
    reply_seconds: int  # 每位主人最多有多久回话
    places: list[PlaceOut]
    students: list[Profile]


@router.get("/world", summary="校园地图、所有同学的公开资料和现在的校园时间")
def world(rt: RuntimeDep) -> WorldOut:
    def read(engine: Engine) -> WorldOut:
        students = engine.session.scalars(select(Student).order_by(Student.id))
        return WorldOut(
            clock=f"{engine.now():%H:%M}",
            demo_clock=rt.demo_clock,
            walk_speed=WALK_SPEED,
            round_size=matching.ROUND_SIZE,
            max_rounds=matching.MAX_ROUNDS,
            reply_seconds=round(rt.delays.owner_reply),
            places=[PlaceOut(name=n, x=x, y=y, kind=k) for n, (x, y, k) in PLACES.items()],
            students=[_student_out(engine, s, Profile) for s in students if not s.trusted_text],
        )

    return rt.read(read)


class KeyEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    at: datetime
    what: str
    key_id: str


@router.get("/students/{student_id}/keys", summary="这位同学的认领和钥匙更换记录（公开，谁都能查）")
def key_history(student_id: str, rt: RuntimeDep) -> list[KeyEventOut]:
    return rt.read(
        lambda e: [
            KeyEventOut.model_validate(row)
            for row in e.session.scalars(
                select(KeyEvent).where(KeyEvent.student_id == student_id).order_by(KeyEvent.id)
            )
        ]
    )


@public.get("/.well-known/jwks.json", summary="平台的公钥：用来验证豚豚名片上的签名和平台见证的授权书")
def jwks(rt: RuntimeDep) -> dict[str, list[dict[str, str]]]:
    return {"keys": [{**rt.platform.jwk, "kid": rt.platform.kid, "use": "sig", "alg": "ES256"}]}


@public.get("/protocol/errand/v1", summary="互助单扩展的协议文档", response_class=PlainTextResponse)
def protocol_doc() -> PlainTextResponse:
    text = PROTOCOL_DOC.read_text(encoding="utf-8") if PROTOCOL_DOC.exists() else EXTENSION_URI
    return PlainTextResponse(text, media_type="text/markdown; charset=utf-8")


class BoardErrand(BaseModel):
    """看板上的一单：只有路线、钱数和进度。原话、品名、备注、取件码不在这里。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    requester_id: str
    helper_id: str | None
    status: ErrandStatus
    round: int
    frozen: int
    pickup: str
    dropoff: str
    deadline: str
    fee: int


class BoardOut(BaseModel):
    errands: list[BoardErrand]
    stats: dict[str, Any]


@router.get("/board", summary="全校看板：最近的互助单和几项实时统计")
def board(rt: RuntimeDep) -> BoardOut:
    def read(engine: Engine) -> BoardOut:
        session = engine.session
        rows = list(session.scalars(select(Errand).order_by(Errand.created_at.desc()).limit(30)))
        by_status = dict(session.execute(select(Errand.status, func.count()).group_by(Errand.status)).all())
        done = by_status.get(ErrandStatus.completed, 0)
        failed = by_status.get(ErrandStatus.failed, 0)
        wallets = session.scalar(select(func.sum(Student.points))) or 0
        frozen = session.scalar(select(func.sum(Errand.frozen))) or 0
        # 三个数各有来源：发出去的看“发放”流水，钱包看同学表，担保看互助单表。对得上才说明每一笔都记了账
        minted = session.scalar(select(func.sum(Ledger.amount)).where(Ledger.kind == "mint")) or 0
        moved = session.scalar(select(func.sum(Ledger.amount))) or 0
        escrow = session.scalar(select(func.sum(Ledger.escrow))) or 0
        custody: dict[str, int] = {}
        for record in session.scalars(select(Ask.answer).where(Ask.answer.is_not(None))):
            kind = ((record or {}).get("mandate") or {}).get("custody")
            if kind:
                custody[kind] = custody.get(kind, 0) + 1
        return BoardOut(
            errands=[
                BoardErrand(
                    id=row.id,
                    created_at=row.created_at,
                    requester_id=row.requester_id,
                    helper_id=row.helper_id,
                    status=row.status,
                    round=row.round,
                    frozen=row.frozen,
                    pickup=row.card["pickup"],
                    dropoff=row.card["dropoff"],
                    deadline=row.card["deadline"],
                    fee=(row.terms or row.card)["fee"],  # 成交后是约定的数（可能还过价）
                )
                for row in rows
            ],
            stats={
                "completed": done,
                "failed": failed,
                "disputed": by_status.get(ErrandStatus.disputed, 0),
                "open": sum(count for status, count in by_status.items() if status not in CLOSED),
                "messages": session.scalar(select(func.count()).select_from(MessageRow)) or 0,
                "points_in_wallets": wallets,
                "points_frozen": frozen,
                "points_minted": minted,
                "ledger_balanced": wallets == moved and frozen == escrow and wallets + frozen == minted,
                "mandates": custody,
            },
        )

    return rt.read(read)


# ── 认领、交还、钥匙 ──────────────────────────────────────────────────────


class ClaimIn(BaseModel):
    recovery: str = Field(
        default="", max_length=40, description="恢复码。主人换了设备、或者想马上接回自己的身份时带上"
    )


class ClaimOut(BaseModel):
    student: StudentOut
    session: str = Field(description="只给这一次：存在这台设备上，之后每个请求放在 Authorization: Bearer 里")
    recovery: str = Field(
        description="恢复码，只显示这一次。换了手机或清了浏览器，凭它马上回到这个身份；别人没有它，在你有单在办时接不了手"
    )


class ReleaseIn(BaseModel):
    signing_input: str = Field(default="", description="登记过本机钥匙时：用这把钥匙签过的交还声明")
    signature: str = ""


def _decline_pending(engine: Engine, student: Student) -> None:
    """等这位同学拿主意的事按“不同意”了结（确认收货除外：它有约定好的自动放款和异议）。"""
    waiting = select(Ask).where(Ask.student_id == student.id, Ask.answer.is_(None))
    for ask in list(engine.session.scalars(waiting)):
        if ask.answer is None and ask.kind in (
            AskKind.confirm_card,
            AskKind.accept_offer,
            AskKind.confirm_terms,
        ):
            engine.answer(ask.id, AskAnswer(decision="decline"), by="timeout")


def _let_go(engine: Engine, student: Student, what: str) -> None:
    """一位同学不再由原来那台设备代表：等他拿主意的事按“不同意”了结，钥匙和恢复码作废，记一笔。

    只在他名下没有在办的单时才会走到这里（见 ``claim`` 和 ``release``），所以不会有冻结的积分落到别人手里。
    """
    _decline_pending(engine, student)
    student.claim_hash, student.device_jwk, student.recovery_hash = None, None, None
    engine.session.add(KeyEvent(student_id=student.id, what=what, at=engine.real_clock()))


def _source(request: Request) -> str:
    """请求是从哪来的，限速按它算。默认取连接的对端地址；服务器前面有自己的反向代理时，
    设置 ERRAND_TRUST_PROXY=1 改取代理填的 X-Forwarded-For 最后一段（离代理最近、伪造不了的那一段）。
    """
    if os.environ.get("ERRAND_TRUST_PROXY") == "1":
        forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


@router.post(
    "/students/{student_id}/claim", summary="在这台设备上认领一位虚构同学。之后只有这台设备能替他拿主意"
)
def claim(student_id: str, request: Request, rt: RuntimeDep, body: ClaimIn | None = None) -> ClaimOut:
    source = _source(request)
    _throttle(rt.claims, source, rt.claim_per_minute, "认领得太快了，一分钟后再来")
    given = (body.recovery if body else "").strip().upper()
    secret, recovery = secrets.token_urlsafe(32), _recovery_code()

    def write(engine: Engine) -> ClaimOut:
        student = engine.student(student_id)
        if student.external or student.trusted_text:
            raise Refused("这位不是本站的同学，不能认领", status=403)
        owner_back = bool(
            given
            and student.recovery_hash
            and secrets.compare_digest(_hash(given).encode(), student.recovery_hash.encode())
        )
        if given and not owner_back:
            raise Refused("恢复码不对", status=403, reason="RECOVERY_INVALID")
        if student.claim_hash is not None and not owner_back:
            busy = engine.in_flight(student.id)
            if busy:
                raise Refused(
                    f"{student.name}名下还有 {len(busy)} 张单在办，这期间只有带恢复码才能接手。换一位同学吧"
                )
            if not rt.idle(student.id):
                raise Refused("这位同学已经有人在当了。那台设备十分钟没动静，或者你有恢复码，这里才能接手")
            _let_go(engine, student, "lapsed")  # 原来那台设备很久没动静了
        if owner_back:
            # 主人自己换了设备：待办和在办的单都原样留着，旧设备的凭据和钥匙作废（新设备没有那把私钥）
            student.device_jwk = None
            engine.session.add(KeyEvent(student_id=student.id, what="recovered", at=engine.real_clock()))
        else:
            if rt.held_by(source, engine.session) >= rt.claims_held:
                raise Refused(
                    f"这个网络已经占着 {rt.claims_held} 位同学了，先交还几位再认领",
                    status=429,
                    reason="RESOURCE_EXHAUSTED",
                )
            engine.session.add(KeyEvent(student_id=student.id, what="claimed", at=engine.real_clock()))
        student.claim_hash, student.recovery_hash = _hash(secret), _hash(recovery)
        engine.notify(student.id, "", "presence")
        return ClaimOut(student=_student_out(engine, student), session=secret, recovery=recovery)

    result = _do(rt, write)
    rt.touch(student_id)
    rt.hold(student_id, source)
    rt.bus.publish("board", {"type": "presence"})
    rt.bus.publish(f"student:{student_id}", {"type": "taken_over"})  # 原来那台设备的页面会收到，当场提示
    return result


def _recovery_code() -> str:
    """恢复码：8 位，去掉了容易看混的字符，分成两段好抄。约 40 比特，配合认领限速足够。"""
    alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"{code[:4]}-{code[4:]}"


def release_body(student_id: str, at: datetime) -> str:
    """交还身份时要用本机钥匙签的那段话。"""
    return mandate.canonical({"typ": RELEASE_TYP, "student": student_id, "at": f"{at:%Y-%m-%dT%H:%M:%SZ}"})


@router.post(
    "/me/release",
    summary="交还这位同学：之后由模拟主人回答。名下有单在办时不能交还；登记过本机钥匙的要那把钥匙签字",
)
def release(who: Me, rt: RuntimeDep, body: ReleaseIn | None = None) -> dict[str, bool]:
    def write(engine: Engine) -> None:
        student = engine.student(who)
        busy = engine.in_flight(who)
        if busy:
            raise Refused(f"你名下还有 {len(busy)} 张单在办，办完（或撤回）才能交还这个身份")
        if student.device_jwk is not None:
            expected = release_body(who, engine.real_clock())
            signed = (
                body is not None
                and mandate.matches(body.signing_input, expected, engine.real_clock())
                and mandate.verify(student.device_jwk, body.signing_input, body.signature)
            )
            if not signed:
                raise Refused(
                    "这位同学登记过本机钥匙：交还要那把钥匙签字",
                    status=403,
                    reason="KEY_ROTATION_UNSIGNED",
                )
        _let_go(engine, student, "released")

    _do(rt, write)
    rt.drop(who)
    rt.bus.publish("board", {"type": "presence"})
    return {"released": True}


class KeyIn(BaseModel):
    jwk: dict[str, str] | None = Field(description="这台手机生成的 P-256 公钥；null 表示停用本机钥匙")
    signing_input: str = Field(default="", description="已有钥匙时：用旧钥匙签过的换钥匙声明")
    signature: str = ""


def rotation_body(student_id: str, new_key_id: str, at: datetime) -> str:
    """换钥匙（或停用）时要用旧钥匙签的那段话。"""
    return mandate.canonical(
        {"typ": ROTATE_TYP, "student": student_id, "newKey": new_key_id, "at": f"{at:%Y-%m-%dT%H:%M:%SZ}"}
    )


@router.put("/me/key", summary="登记本机钥匙；已经有钥匙时，换或停用都要旧钥匙签字")
def set_key(body: KeyIn, who: Me, rt: RuntimeDep) -> StudentOut:
    if body.jwk is not None and not mandate.valid_jwk(body.jwk):
        raise HTTPException(422, "公钥格式不对，需要 P-256 的 JWK")
    new_id = mandate.key_id(body.jwk) if body.jwk else ""

    def write(engine: Engine) -> StudentOut:
        student = engine.student(who)
        what = "enrolled"
        if student.device_jwk is not None:
            expected = rotation_body(who, new_id, engine.real_clock())
            signed = mandate.matches(body.signing_input, expected, engine.real_clock()) and mandate.verify(
                student.device_jwk, body.signing_input, body.signature
            )
            if not signed:
                raise Refused(
                    "这位同学已经登记过钥匙：换钥匙或停用要旧钥匙签字。旧钥匙丢了，用恢复码重新认领",
                    status=403,
                    reason="KEY_ROTATION_UNSIGNED",
                )
            what = "rotated" if body.jwk else "removed"
        elif body.jwk is None:
            return _student_out(engine, student)
        student.device_jwk = body.jwk
        engine.session.add(KeyEvent(student_id=who, what=what, key_id=new_id, at=engine.real_clock()))
        return _student_out(engine, student)

    return _do(rt, write)


# ── 我自己的：资料、规矩、首页 ────────────────────────────────────────────


@router.get("/me", summary="主人看自己：积分和给豚豚定的规矩")
def get_me(who: Me, rt: RuntimeDep) -> StudentOut:
    return _see(rt, lambda e: _student_out(e, e.student(who)))


class RulesIn(BaseModel):
    free_hours: list[Annotated[int, Field(ge=0, le=23)]]
    min_fee: int = Field(ge=0, le=50)
    max_walk: int = Field(ge=1, le=60)
    # 只能从固定的几类里选：这几个字会写进名片、由平台签名，不能是随便填的一段话
    accepts: list[Literal["带饭", "取快递", "代买", "其他"]] = Field(max_length=4)


@router.put("/me/rules", summary="主人给豚豚定规矩：什么时候、什么价、多远、哪类事可以来问我")
def set_rules(body: RulesIn, who: Me, rt: RuntimeDep) -> StudentOut:
    def write(engine: Engine) -> StudentOut:
        student = engine.student(who)
        student.free_hours, student.min_fee = sorted(set(body.free_hours)), body.min_fee
        student.max_walk, student.accepts = body.max_walk, [c for c in CATEGORIES if c in body.accepts]
        return _student_out(engine, student)

    return _do(rt, write)


class ScreenedOut(BaseModel):
    """最近 24 小时，豚豚按我的规矩替我挡下了多少次询问。外部豚豚来得多，可能是在试探。"""

    total: int = 0
    external: int = 0
    why: dict[str, int] = Field(default_factory=dict)  # 按哪一条规矩挡下的（说法见 matching.BLOCKS）


class HomeOut(BaseModel):
    me: StudentOut
    clock: str
    demo_clock: bool
    clock_adjustable: bool  # 这台服务器开没开放“拨校园时间”（演示用；ERRAND_DEMO_CLOCK=0 关掉）
    off_hours: bool  # 现在这个钟点，是不是多数同学都不接单（页面据此提醒，不用等发出去才知道）
    screened: ScreenedOut
    asks: list[AskOut]
    errands: list[ErrandDetail]
    ledger: list[LedgerOut]


@router.get("/me/home", summary="手机首页要的全部内容：我、待办、和我有关的互助单、流水")
def home(who: Me, rt: RuntimeDep) -> HomeOut:
    def read(engine: Engine) -> HomeOut:
        session = engine.session
        errands = session.scalars(
            select(Errand).where(_mine(who)).order_by(Errand.created_at.desc()).limit(20)
        )
        asks = session.scalars(
            select(Ask).where(Ask.student_id == who, Ask.answer.is_(None)).order_by(Ask.id)
        )
        rows = session.scalars(
            select(Ledger).where(Ledger.student_id == who).order_by(Ledger.id.desc()).limit(20)
        )
        return HomeOut(
            me=_student_out(engine, engine.student(who)),
            clock=f"{engine.now():%H:%M}",
            demo_clock=rt.demo_clock,
            clock_adjustable=_clock_adjustable(),
            off_hours=_off_hours(engine),
            screened=_screened(engine, who),
            asks=[AskOut.model_validate(a) for a in asks],
            errands=[_visible(_detail(engine, e), who) for e in errands],
            ledger=[LedgerOut.model_validate(r) for r in rows],
        )

    return _see(rt, read)


def _off_hours(engine: Engine) -> bool:
    """现在这个钟点，本站同学里通常有空的不到四分之一。用的是每位同学公开的“通常有空的钟点”。"""
    hours = list(engine.session.scalars(select(Student.free_hours).where(Student.external.is_(False))))
    free = sum(1 for each in hours if engine.now().hour in each)
    return free * 4 < len(hours)


def _screened(engine: Engine, who: str) -> ScreenedOut:
    since = engine.real_clock() - timedelta(hours=24)
    rows = engine.session.execute(
        select(TaskRow.verdict, Student.external)
        .join(Student, Student.id == TaskRow.client_id)
        .where(TaskRow.agent_id == who, TaskRow.verdict.like("rule:%"), TaskRow.created_at > since)
    ).all()
    why: dict[str, int] = {}
    for verdict, _ in rows:
        label = matching.BLOCKS.get(verdict.removeprefix("rule:"), "别的规矩")
        why[label] = why.get(label, 0) + 1
    return ScreenedOut(total=len(rows), external=sum(1 for _, external in rows if external), why=why)


@router.get("/me/ledger", summary="我的积分流水")
def ledger(who: Me, rt: RuntimeDep, limit: Limit = 50) -> list[LedgerOut]:
    return rt.read(
        lambda e: [
            LedgerOut.model_validate(row)
            for row in e.session.scalars(
                select(Ledger).where(Ledger.student_id == who).order_by(Ledger.id.desc()).limit(limit)
            )
        ]
    )


# ── 互助单 ────────────────────────────────────────────────────────────────


@router.post("/me/errands", summary="主人对豚豚说一句话，豚豚整理成任务卡等主人确认")
def create_errand(body: Say, who: Me, rt: RuntimeDep, llm: LLMDep) -> ErrandDetail:
    dorm, now = _see(rt, lambda e: (e.student(who).dorm, e.now()))
    try:
        parsed = parse_card(llm, dorm, body.text, now)  # 大模型在这里用完，这几秒不占着写锁
    except CannotCard as exc:
        raise HTTPException(422, str(exc)) from exc

    def write(engine: Engine) -> ErrandDetail:
        errand = engine.open_errand(
            engine.student(who),
            parsed.card,
            text=body.text,
            guessed=parsed.guessed,
            provenance=parsed.provenance,
            notes=parsed.notes,
            code=parsed.code,
        )
        return _detail(engine, errand)

    return _do(rt, write)


@router.get("/me/errands", summary="和我有关的互助单")
def list_errands(who: Me, rt: RuntimeDep, limit: Limit = 30) -> list[ErrandDetail]:
    return rt.read(
        lambda e: [
            _visible(_detail(e, row), who)
            for row in e.session.scalars(
                select(Errand).where(_mine(who)).order_by(Errand.created_at.desc()).limit(limit)
            )
        ]
    )


@router.get("/errands/{errand_id}", summary="一张和我有关的互助单：问了谁、每条消息的原文、每次主人点头")
def get_errand(errand_id: str, who: Me, rt: RuntimeDep) -> ErrandDetail:
    return _see(rt, lambda e: _visible(_detail(e, _own_errand(e, errand_id, who)), who))


@router.post("/errands/{errand_id}/cancel", summary="发起方主人撤单，冻结的积分原路退回")
def cancel_errand(errand_id: str, who: Me, rt: RuntimeDep) -> ErrandDetail:
    return _do(rt, lambda e: _visible(_detail(e, e.cancel_errand(who, errand_id)), who))


class RetryIn(BaseModel):
    fee: int = Field(ge=1, le=MAX_FEE, description="加到多少分再问一次")


@router.post("/errands/{errand_id}/retry", summary="没人接的单加价重发：出一张新任务卡，照样要主人确认")
def retry_errand(errand_id: str, body: RetryIn, who: Me, rt: RuntimeDep) -> ErrandDetail:
    return _do(rt, lambda e: _visible(_detail(e, e.retry(who, errand_id, body.fee)), who))


@router.post("/errands/{errand_id}/withdraw", summary="接单的主人：我去不了了（只能在取到东西之前）")
def withdraw(errand_id: str, who: Me, rt: RuntimeDep) -> dict[str, bool]:
    _do(rt, lambda e: e.withdraw(who, _own_errand(e, errand_id, who).id))
    return {"withdrawn": True}


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=80)


@router.post("/errands/{errand_id}/notes", summary="约好之后，给对方主人捎一句话（原话照转，不经过大模型）")
def say(errand_id: str, body: NoteIn, who: Me, rt: RuntimeDep) -> ErrandDetail:
    def write(engine: Engine) -> ErrandDetail:
        engine.say(who, _own_errand(engine, errand_id, who).id, body.text)
        return _visible(_detail(engine, engine.errand(errand_id)), who)

    return _do(rt, write)


@router.post("/errands/{errand_id}/progress", summary="接单的主人更新进度：取到了、在路上、送到了")
def progress(errand_id: str, body: ProgressIn, who: Me, rt: RuntimeDep) -> ErrandDetail:
    def write(engine: Engine) -> ErrandDetail:
        engine.progress(who, _own_errand(engine, errand_id, who).id, body.stage, spent=body.spent)
        return _visible(_detail(engine, engine.errand(errand_id)), who)

    return _do(rt, write)


# ── 待办：主人拿主意 ──────────────────────────────────────────────────────


@router.get("/me/asks", summary="豚豚等我拿主意的事")
def list_asks(who: Me, rt: RuntimeDep, open_only: bool = True, limit: Limit = 50) -> list[AskOut]:
    def read(engine: Engine) -> list[AskOut]:
        query = select(Ask).where(Ask.student_id == who).order_by(Ask.id.desc()).limit(limit)
        if open_only:
            query = query.where(Ask.answer.is_(None))
        return [AskOut.model_validate(row) for row in engine.session.scalars(query)]

    return rt.read(read)


@router.post("/asks/{ask_id}/challenge", summary="主人要同意时，先拿到要在手机上签名的那段原文")
def challenge(ask_id: int, body: AskAnswer, who: Me, rt: RuntimeDep) -> dict[str, str]:
    return {"signing_input": _see(rt, lambda e: e.challenge(_own_ask(e, ask_id, who).id, body))}


@router.post("/asks/{ask_id}/answer", summary="主人回答：同意（带签名）、不同意，或者还个价")
def answer(ask_id: int, body: AskAnswer, who: Me, rt: RuntimeDep) -> AskOut:
    return _do(rt, lambda e: AskOut.model_validate(e.answer(_own_ask(e, ask_id, who).id, body, by="human")))


# ── 实时通知 ──────────────────────────────────────────────────────────────


@router.post("/me/events-ticket", summary="换一张只能用一次、30 秒内有效的票，用来打开我的实时通知")
def events_ticket(who: Me, rt: RuntimeDep) -> dict[str, str]:
    return {"ticket": rt.issue_ticket(who)}


@router.get("/events", summary="实时通知（SSE）。不带票只收全校看板的动静；带票还收我自己的")
async def events(request: Request, rt: RuntimeDep, ticket: str | None = None) -> StreamingResponse:
    topics = ["board"]
    student_id = rt.redeem_ticket(ticket) if ticket else None
    if ticket and student_id is None:
        raise HTTPException(401, "这张票用过了或者过期了，重新换一张")
    if student_id:
        topics += [f"student:{student_id}", f"present:{student_id}"]
        rt.touch(student_id)
        rt.bus.publish("board", {"type": "presence"})
    return rt.bus.stream(request, topics)


# ── 演示时钟 ──────────────────────────────────────────────────────────────


class ClockIn(BaseModel):
    time: Clock | None = Field(description="把校园时间拨到几点；null 恢复真实时间")


def _clock_adjustable() -> bool:
    return os.environ.get("ERRAND_DEMO_CLOCK", "1") != "0"


@router.post(
    "/clock",
    summary="演示用：拨动校园时间。没成交的单先撤回退积分；有单在办时不能拨。ERRAND_DEMO_CLOCK=0 关掉",
)
def set_clock(body: ClockIn, who: Me, rt: RuntimeDep) -> dict[str, str | bool]:
    if not _clock_adjustable():
        raise HTTPException(404, "这台服务器没有开放演示时钟")

    def write(engine: Engine) -> None:
        engine.clear_for_clock()
        rt.set_clock(body.time, engine.session)

    _do(rt, write)
    rt.bus.publish("board", {"type": "clock"})
    return {"clock": f"{rt.clock().astimezone(CAMPUS_TZ):%H:%M}", "demo_clock": rt.demo_clock}


# ── 运营：人工处理异议 ────────────────────────────────────────────────────


def operator(authorization: Annotated[str, Header()] = "") -> str:
    """运营口令放在环境变量 ERRAND_OPERATOR_TOKEN 里。没设就等于没有这个入口（404），不会有默认口令。"""
    expected = os.environ.get("ERRAND_OPERATOR_TOKEN", "")
    if not expected:
        raise HTTPException(404, "Not Found")
    given = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(401, "运营口令不对", headers={"WWW-Authenticate": 'Bearer realm="ops"'})
    return "运营"


Operator = Annotated[str, Depends(operator)]


class DisputeOut(BaseModel):
    errand: str
    requester: str
    helper: str | None
    frozen: int
    reason: str
    note: str  # 主人补的一句话，或者系统转人工的原因
    terms: dict[str, Any] | None


class RulingIn(BaseModel):
    outcome: Literal["release", "refund"] = Field(description="release 放款给接单人；refund 退回发起人")


@router.get("/ops/disputes", summary="运营：等人工处理的异议")
def disputes(who: Operator, rt: RuntimeDep) -> list[DisputeOut]:
    def read(engine: Engine) -> list[DisputeOut]:
        out = []
        for errand in engine.session.scalars(select(Errand).where(Errand.status == ErrandStatus.disputed)):
            said = engine.session.scalar(
                select(MessageRow)
                .where(MessageRow.context_id == errand.id, MessageRow.kind == "errand.dispute")
                .order_by(MessageRow.id.desc())
            )
            reason = ""
            if said is not None:
                reason = next(
                    (
                        p["data"].get("reason", "")
                        for p in said.wire["parts"]
                        if isinstance(p.get("data"), dict)
                    ),
                    "",
                )
            out.append(
                DisputeOut(
                    errand=errand.id,
                    requester=errand.requester_id,
                    helper=errand.helper_id,
                    frozen=errand.frozen,
                    reason=reason,
                    note=errand.dispute_note,
                    terms=errand.terms,
                )
            )
        return out

    return _see(rt, read)


@router.post("/ops/disputes/{errand_id}", summary="运营：裁定一张有异议的单")
def rule(errand_id: str, body: RulingIn, who: Operator, rt: RuntimeDep) -> dict[str, str]:
    errand = _do(rt, lambda e: e.resolve(errand_id, body.outcome, by=who))
    return {"errand": errand_id, "status": str(errand.status), "closed_reason": errand.closed_reason}


class StuckJob(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    attempts: int
    error: str
    run_at: datetime


@router.get("/ops/jobs", summary="运营：重试多次还没做成的后台事务（正常应该是空的）")
def stuck_jobs(who: Operator, rt: RuntimeDep) -> list[StuckJob]:
    return rt.read(
        lambda e: [StuckJob.model_validate(j) for j in e.session.scalars(select(Job).where(Job.dead))]
    )


# ── 外部豚豚登记 ──────────────────────────────────────────────────────────


def _throttle(book: dict[str, list[float]], source: str, per_minute: int, message: str) -> None:
    """同一个来源一分钟内最多几次。来源怎么认见 ``_source``。"""
    now = time.monotonic()
    seen = book[source] = [at for at in book.get(source, []) if now - at < 60]
    if len(seen) >= per_minute:
        raise HTTPException(429, message, headers={"Retry-After": "60"})
    seen.append(now)


@router.post("/external/register", summary="外部豚豚来登记：领一个身份、一个令牌和起始积分")
def register(body: RegisterIn, request: Request, rt: RuntimeDep) -> RegisterOut:
    _throttle(rt.registrations, _source(request), REGISTER_PER_MINUTE, "登记得太快了，一分钟后再来")
    if body.name in seed_names() or any(word in body.name for word in OFFICIAL_WORDS):
        raise HTTPException(422, "这个称呼不能用：不能和本站同学重名，也不能像是系统、平台、客服在说话")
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
    token = secrets.token_urlsafe(24)
    try:
        base = rt.public_base(request)
    except NoPublicUrl as exc:
        raise HTTPException(400, f"这台服务器没有配置对外地址（ERRAND_PUBLIC_URL），不认 Host {exc}") from exc

    def write(engine: Engine) -> RegisterOut:
        count = engine.session.scalar(select(func.count()).select_from(Student).where(Student.external)) or 0
        if count >= MAX_EXTERNAL:
            raise Refused(
                f"外部豚豚的名额（{MAX_EXTERNAL} 个）已经用完", status=429, reason="RESOURCE_EXHAUSTED"
            )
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
            token_hash=_hash(token),  # 令牌原文只在这一次回给对方，库里只有哈希
            endpoint=endpoint,
            callback_token=body.callback_token,
            device_jwk=body.jwk,
        )
        engine.session.add(student)
        engine.session.flush()
        engine.welcome(student)
        if body.jwk:
            engine.session.add(
                KeyEvent(student_id=student.id, what="enrolled", key_id=mandate.key_id(body.jwk), at=utcnow())
            )
        return RegisterOut(
            agent=student.id,
            token=token,
            points=student.points,
            a2a_url=f"{base}/a2a",
            directory_url=f"{base}/a2a/agents",
        )

    return _do(rt, write)
