"""一张互助单从头到尾怎么走。所有“能不能”“该不该”都在这个文件里，由代码决定。

两只豚豚各管各的主人：
- 发起方的豚豚（client）：把任务卡发给候选人的豚豚，收到回复后决定下一步，需要主人拿主意时建一条待办；
- 被请求的豚豚（agent）：按主人预设的规则先筛，过了才问主人，主人答应了才回“接”。

它们之间只通过 A2A 消息往来（``receive`` 就是协议入口，HTTP 进来的外部豚豚和本站的豚豚走同一个函数）。
涉及花钱、见面的每一步，都必须有一条主人回答过并签了名的待办（Ask）作凭据，否则消息发不出去。

这个文件是一台状态机，所以没有按“发起方 / 接单方”拆成几个文件：两边的每一步都要在同一个事务里
互相推进（对方一答应，我方立刻要决定问不问主人），拆开只会变成几个文件互相调用。拆出去的是能独立成立的部分：
模拟主人的回答（simulated.py）、大模型润色（phrasing.py）、文字检查（hygiene.py）、授权书（mandate.py）、
排候选人（matching.py）、回执的验证（receipt.py）。

这里不碰大模型、线程和计时：每句话先用固定句式写下“要表达的意思”，状态立刻往下走；过一会儿才做的事
（润色、模拟主人想一会儿、待办超时、自动放款、给外部豚豚送消息）写进 ``jobs`` 表，和这次改动同一个事务提交，
由 runtime.py 到点取出来做。所以大模型慢、进程重启，都不影响成交和记账。
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from order11 import errand as ext
from order11 import hygiene, mandate, matching, simulated
from order11.a2a import JSON, Artifact, Message, Part, Role, Task, TaskState, TaskStatus
from order11.models import (
    Ask,
    AskKind,
    Errand,
    ErrandStatus,
    Job,
    Ledger,
    MessageRow,
    RatingRow,
    Student,
    TaskRow,
    UsedMandate,
)
from order11.schemas import AskAnswer, Card
from order11.world import PICKUPS, PLACES
from saigkit.db import utcnow
from saigkit.llm import Provenance

CAMPUS_TZ = ZoneInfo("Asia/Shanghai")
STAGES = {"picked_up": "东西取到了", "on_the_way": "在路上了", "delivered": "送到了"}
OVERDUE_GRACE = 15  # 过了约定时间这么多分钟还没送到，发起方可以撤单拿回积分
OPEN = (ErrandStatus.awaiting_owner, ErrandStatus.dispatching, ErrandStatus.negotiating)
WELCOME = 100  # 每位同学的起始积分。发放也记一笔流水（mint），全校的账从流水加出来
# 固定句式里的“空”。对方填的文字（要带什么、外部豚豚的名字）不交给大模型：句子带着这个记号去润色，
# 润色回来记号必须原样还在，再把原文填回去。大模型从头到尾没见过对方写的字，也就没法被它带偏。
ITEM, WHO = "⟦物品⟧", "⟦对方⟧"
MANDATE_KIND: dict[AskKind, ext.MandateKind] = {
    AskKind.confirm_card: "offer",
    AskKind.accept_offer: "accept",
    AskKind.confirm_terms: "confirm",
    AskKind.confirm_delivery: "receipt",
}


class Refused(Exception):
    """这一步不允许。``status`` 是 HTTP 状态码，``reason`` 是 A2A 错误里的机器可读原因。"""

    def __init__(self, message: str, *, status: int = 409, reason: str = "FAILED_PRECONDITION") -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason


@dataclass(frozen=True)
class Delays:
    """各种“过一会儿”是多久（秒）。真实运行用默认值；测试里全是 0，由测试自己拨动时间。"""

    think: float = 6  # 模拟主人看到待办后想多久
    give_way: float = 24  # 同一单里有真人在看时，模拟主人再让多久
    owner_reply: float = 90  # 真人主人多久不回，按“不接 / 不同意”处理
    step: float = 4  # 模拟主人跑腿时每一步隔多久；也是去外部豚豚那里查看的间隔
    auto_release: float | None = None  # 送达后多久自动放款；None 表示按约定里写的分钟数


@dataclass(frozen=True)
class Platform:
    """平台自己的钥匙：给名片签名，见证没有本机钥匙的同意。"""

    pem: str
    kid: str
    jwk: dict[str, str]

    @classmethod
    def new(cls) -> Platform:
        return cls.load(mandate.new_private_key())

    @classmethod
    def load(cls, pem: str) -> Platform:
        jwk = mandate.public_jwk(pem)
        return cls(pem=pem, kid=mandate.key_id(jwk), jwk=jwk)


@dataclass(frozen=True)
class Outgoing:
    """要送给一只外部豚豚的东西。"""

    endpoint: str
    token: str  # 对方登记时给本站的回调凭据。带上它，对方就能认出这个请求确实来自本站
    remote_id: str  # 这个任务在对方那边的编号；还没送过就是空的
    messages: list[tuple[int, dict[str, Any]]]  # （本站的消息序号，A2A 报文）
    waiting: bool  # 还在等对方回话（要不要接、进度如何）


def _nobody_online(_student_id: str) -> bool:
    return False


@dataclass
class Engine:
    """一次请求（或一次后台处理）里用的引擎：带着数据库会话，攒下提交之后要推送的通知。"""

    session: Session
    platform: Platform
    clock: Callable[[], datetime] = utcnow  # 校园时间（演示时可以拨动），只用来判断“有没有空”“赶不赶得上”
    real_clock: Callable[[], datetime] = utcnow  # 真实时间：签名、记录、计时都用它
    is_online: Callable[[str], bool] = _nobody_online  # 只用于页面上显示“在线”，不影响任何决定
    delays: Delays = field(default_factory=Delays)
    notices: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # 提交之后要推送给页面的通知
    scripts: list[tuple[float, Callable[[Engine], None]]] = field(default_factory=list)  # 协议自检豚豚的剧本
    _fanning_out: bool = False

    # ── 小工具 ────────────────────────────────────────────────────────────

    def now(self) -> datetime:
        """校园当地时间。"""
        return self.clock().astimezone(CAMPUS_TZ)

    def student(self, student_id: str) -> Student:
        student = self.session.get(Student, student_id)
        if student is None:
            raise Refused(f"没有这位同学：{student_id}", status=404, reason="NOT_FOUND")
        return student

    def errand(self, errand_id: str) -> Errand:
        errand = self.session.get(Errand, errand_id)
        if errand is None:
            raise Refused("没有这张互助单", status=404, reason="NOT_FOUND")
        return errand

    def task(self, task_id: str | None) -> TaskRow:
        task = self.session.get(TaskRow, task_id or "")
        if task is None:
            raise Refused("没有这个任务", status=404, reason="TASK_NOT_FOUND")
        return task

    def notify(self, student_id: str, errand_id: str, what: str) -> None:
        self.notices.append((f"student:{student_id}", {"type": what, "errand": errand_id}))
        self.notices.append(("board", {"type": what, "errand": errand_id}))

    def schedule(self, kind: str, delay: float, **args: Any) -> None:
        """过 ``delay`` 秒做一件事。和这次改动一起提交；这次改动回滚了，这件事也就不存在。"""
        self.session.add(Job(run_at=self.real_clock() + timedelta(seconds=delay), kind=kind, args=args))

    def move(
        self, student: Student, errand_id: str, kind: str, amount: int, *, escrow: int = 0, note: str = ""
    ) -> None:
        """记一笔积分流水。钱包和这一单的担保账户一出一进；余额不够直接拒绝，不会出现负数。"""
        if student.points + amount < 0:
            raise Refused(f"{student.name}的积分不够（现有 {student.points}，需要 {-amount}）", status=422)
        student.points += amount
        self.session.add(
            Ledger(
                at=self.real_clock(),
                errand_id=errand_id,
                student_id=student.id,
                kind=kind,
                amount=amount,
                escrow=escrow,
                balance=student.points,
                note=note,
            )
        )

    def welcome(self, student: Student) -> None:
        """给新来的同学发起始积分。"""
        self.session.flush()
        self.move(student, "", "mint", WELCOME, note="起始积分")

    def _freeze(self, owner: Student, errand: Errand, amount: int) -> None:
        if amount > 0:
            self.move(owner, errand.id, "freeze", -amount, escrow=amount)
            errand.frozen += amount

    def _refund(self, owner: Student, errand: Errand, note: str = "") -> None:
        if errand.frozen:
            self.move(owner, errand.id, "refund", errand.frozen, escrow=-errand.frozen, note=note)
            errand.frozen = 0

    # ── 问主人，和主人的授权书 ─────────────────────────────────────────────

    def ask(
        self,
        student: Student,
        errand: Errand,
        kind: AskKind,
        meaning: str,
        *,
        scope: list[str],
        task: TaskRow | None = None,
        payload: dict[str, Any] | None = None,
        slots: dict[str, str] | None = None,
    ) -> Ask:
        """豚豚有事要问主人。有真人认领的同学：一直等他本人，花钱见面的事最多等到超时按“不同意”办；
        没人认领的虚构同学：由“模拟主人”按他的规矩回答，并如实标注。
        """
        row = Ask(
            student_id=student.id,
            errand_id=errand.id,
            task_id=task.id if task else None,
            kind=kind,
            scope=scope,
            prompt=_fill(meaning, slots),
            template=meaning if slots else "",
            slots=slots or {},
            payload=payload or {},
            persona=student.persona,
            provenance=Provenance.rule().model_dump(),
        )
        self.session.add(row)
        self.session.flush()
        self.schedule("phrase", 0, what="ask", row=row.id)
        self.notify(student.id, errand.id, "ask")
        if student.external:
            return row
        if student.claim_hash is None:
            if kind != AskKind.confirm_card:  # 发单这一步没有模拟：没人说话就没有单
                self.schedule("simulate", self.delays.think, ask=row.id, patient=True)
        elif kind in (AskKind.accept_offer, AskKind.confirm_terms):
            self.schedule("expire", self.delays.owner_reply, ask=row.id)
        return row

    def simulate(self, ask_id: int, *, patient: bool = True) -> None:
        """模拟主人回答一条待办。等他“想”的这几秒里待办已经作废，或者有真人认领了这位同学，就不替他答。

        同一单里还有真人没回答时，模拟主人先让一让（``patient``）：真人在看卡片，
        不该被一个几秒钟就点头的模拟主人抢走。让过一次就不再让。
        """
        ask = self.session.get(Ask, ask_id)
        if ask is None or ask.answer is not None:
            return
        student = self.student(ask.student_id)
        if student.claim_hash is not None:
            if ask.kind in (AskKind.accept_offer, AskKind.confirm_terms):
                self.schedule("expire", self.delays.owner_reply, ask=ask.id)
            return
        if patient and ask.kind == AskKind.accept_offer and self._humans_deciding(ask):
            self.schedule("simulate", self.delays.give_way, ask=ask.id, patient=False)
            return
        self.answer(ask_id, simulated.answer(ask, student, self.now()), by="simulated")

    def _humans_deciding(self, ask: Ask) -> bool:
        """同一单里，有没有真人还没回答要不要接。"""
        pending = select(Ask.student_id).where(
            Ask.errand_id == ask.errand_id, Ask.kind == AskKind.accept_offer, Ask.answer.is_(None)
        )
        humans = (
            select(func.count())
            .select_from(Student)
            .where(Student.id.in_(pending), Student.id != ask.student_id, Student.claim_hash.is_not(None))
        )
        return bool(self.session.scalar(humans))

    def _agreed(self, ask: Ask, errand: Errand, answer: AskAnswer) -> tuple[int, str]:
        """主人这次点头，同意的是最多多少钱、哪样东西（指纹）。授权书签的就是这两样。"""
        if ask.kind == AskKind.confirm_card:
            card = answer.card.model_dump() if answer.card else errand.card
            return card["fee"] + card["goods"], ext.card_fingerprint(errand.id, errand.requester_id, card)
        if ask.kind == AskKind.accept_offer:
            terms = self._terms_from(
                errand, ask.student_id, ext.Offer.model_validate(ask.payload["offer"]), answer
            )
            return terms.fee, terms.hash
        terms = ext.Terms.model_validate(ask.payload["terms"])
        if ask.kind == AskKind.confirm_delivery:
            return terms.fee + errand.spent, terms.hash
        return terms.fee + terms.goods, terms.hash

    def challenge(self, ask_id: int, answer: AskAnswer) -> str:
        """主人要同意时，手机先来拿这段原文，和屏幕上的内容核对无误后在本机签名，连同回答一起交回。"""
        ask = self.session.get(Ask, ask_id)
        if ask is None or ask.answer is not None:
            raise Refused("这条待办不存在或已经回答过了", status=404, reason="NOT_FOUND")
        return self._mandate_body(ask, self.errand(ask.errand_id), answer)

    def _mandate_body(self, ask: Ask, errand: Errand, answer: AskAnswer) -> str:
        amount, subject = self._agreed(ask, errand, answer)
        return mandate.body(
            owner=ask.student_id,
            errand_id=errand.id,
            kind=MANDATE_KIND[ask.kind],
            scope=ask.scope,
            amount=amount,
            subject=subject,
            at=self.real_clock(),
        )

    def _sign_off(self, ask: Ask, errand: Errand, answer: AskAnswer, by: str) -> dict[str, Any]:
        """生成这次点头的授权书。

        主人登记过手机公钥的，必须是那台手机签的，没有别的路。设备不支持本机签名的真人，和模拟主人，
        由平台的钥匙记下“谁、在什么时候、同意了什么”，并如实标成 witnessed / simulated。
        """
        owner = self.student(ask.student_id)
        expected = self._mandate_body(ask, errand, answer)
        kid = ""
        if by == "human" and owner.device_jwk:
            ok = (
                answer.signature
                and mandate.matches(answer.signing_input, expected, self.real_clock())
                and mandate.verify(owner.device_jwk, answer.signing_input, answer.signature)
            )
            if not ok:
                raise Refused(
                    "这次同意没有带上你手机的签名，或者签的内容和这条待办对不上",
                    status=403,
                    reason="MANDATE_INVALID",
                )
            custody, signing_input, signature, jwk = (
                "device",
                answer.signing_input,
                answer.signature,
                owner.device_jwk,
            )
        else:
            custody = "witnessed" if by == "human" else "simulated"
            signing_input, signature = expected, mandate.sign(self.platform.pem, expected)
            jwk, kid = self.platform.jwk, self.platform.kid
        self._use_once(signature, errand.id, MANDATE_KIND[ask.kind])
        return ext.OwnerConsent(
            owner=owner.id,
            scope=cast("list[ext.Scope]", ask.scope),
            ask_id=ask.id,
            custody=cast("ext.Custody", custody),
            signing_input=signing_input,
            signature=signature,
            jwk=jwk,
            kid=kid,
        ).model_dump()

    def _use_once(self, signature: str, errand_id: str, kind: str) -> None:
        key = mandate.used_key(signature)
        if self.session.get(UsedMandate, key) is not None:
            raise Refused("这份授权书已经用过了，一份只能用一次", status=403, reason="MANDATE_INVALID")
        self.session.add(
            UsedMandate(signature_hash=key, at=self.real_clock(), errand_id=errand_id, kind=kind)
        )
        self.session.flush()

    def consent(self, ask: Ask) -> ext.OwnerConsent:
        """取出一条待办的授权书。主人没同意过就拿不到，消息也就发不出去。"""
        stored = (ask.answer or {}).get("mandate")
        if stored is None:
            raise Refused("主人还没有同意，这条消息不能发")
        return ext.OwnerConsent.model_validate(stored)

    def _vet(
        self,
        signer: Student,
        consent: ext.OwnerConsent,
        *,
        errand_id: str,
        kind: ext.MandateKind,
        scope: set[str],
        amount: int,
        subject: str,
    ) -> None:
        """检查外部豚豚带来的授权书。本站豚豚的授权书是本站刚签发的，不用再查。

        登记过公钥的外部豚豚必须带签名：原文要写明是它的主人、为这一单、这一步、这个金额、这份内容签的，
        签出来不超过五分钟，而且没用过。没登记公钥的只能标 declared，页面和回执上都会写明“没有签名”。
        """
        if not signer.external:
            return
        bad = Refused(
            "授权书验不过：签名、主人、单号、用途、金额或指纹和这条消息对不上",
            status=403,
            reason="MANDATE_INVALID",
        )
        if consent.owner != signer.id or not scope <= set(consent.scope):
            raise bad
        if signer.device_jwk is None:
            if consent.signature or consent.custody != "declared":
                raise Refused(
                    "你没有登记公钥：授权只能标 declared，不带签名", status=400, reason="MANDATE_INVALID"
                )
            return
        expected = mandate.body(
            owner=signer.id,
            errand_id=errand_id,
            kind=kind,
            scope=sorted(consent.scope),
            amount=amount,
            subject=subject,
            at=self.real_clock(),
        )
        if (
            consent.custody != "external"
            or not mandate.matches(consent.signing_input, expected, self.real_clock())
            or not mandate.verify(signer.device_jwk, consent.signing_input, consent.signature)
        ):
            raise bad
        self._use_once(consent.signature, errand_id, kind)

    def answer(self, ask_id: int, answer: AskAnswer, *, by: str) -> Ask:
        """主人回答一条待办。``by``：human 真人、simulated 模拟主人、timeout 没人回。"""
        ask = self.session.get(Ask, ask_id)
        if ask is None:
            raise Refused("没有这条待办", status=404, reason="NOT_FOUND")
        if ask.answer is not None:
            raise Refused("这条待办已经回答过了")
        errand = self.errand(ask.errand_id)
        approving = answer.decision != "decline"
        record = answer.model_dump(mode="json", exclude={"signing_input", "signature"})
        if approving and ask.kind != AskKind.rate:
            if any(not getattr(answer, s) for s in ask.scope):
                raise Refused(
                    "要同意的话，花钱和见面这两项都得你亲自勾上", status=422, reason="CONSENT_REQUIRED"
                )
            record["mandate"] = self._sign_off(ask, errand, answer, by)
        ask.answer, ask.answered_by, ask.answered_at = record, by, self.real_clock()
        self.session.flush()
        if ask.kind == AskKind.confirm_card:
            self._card_confirmed(errand, ask, answer)
        elif ask.kind == AskKind.accept_offer:
            self._offer_answered(errand, ask, answer, by)
        elif ask.kind == AskKind.confirm_terms:
            self._terms_confirmed(errand, ask, answer)
        elif ask.kind == AskKind.confirm_delivery:
            self._delivery_answered(errand, ask, answer)
        elif approving and answer.stars:
            self._rate(errand.id, ask.student_id, ask.payload["to"], answer.stars, answer.comment)
        self.notify(ask.student_id, errand.id, "ask")
        self.notify(errand.requester_id, errand.id, "errand")
        return ask

    def expire(self, ask_id: int) -> None:
        """真人主人太久没回：按“不接 / 不同意”处理，让这一单往下走。系统只会替他说“不”，不会替他说“好”。"""
        ask = self.session.get(Ask, ask_id)
        if (
            ask is not None
            and ask.answer is None
            and ask.kind in (AskKind.accept_offer, AskKind.confirm_terms)
        ):
            self.answer(ask_id, AskAnswer(decision="decline"), by="timeout")

    def _void_asks(self, *where: Any) -> None:
        for pending in self.session.scalars(select(Ask).where(Ask.answer.is_(None), *where)):
            pending.answer, pending.answered_by, pending.answered_at = (
                {"decision": "void"},
                "void",
                self.real_clock(),
            )
            self.notify(pending.student_id, pending.errand_id, "ask")

    # ── 发起方：任务卡 → 主人确认 → 一轮一轮地问 ─────────────────────────────

    def open_errand(
        self,
        owner: Student,
        card: Card,
        *,
        text: str,
        guessed: list[str],
        provenance: Provenance,
        notes: list[str] | None = None,
        code: str = "",
    ) -> Errand:
        """主人说的话已经整理成任务卡（大模型在进这里之前就用完了）：存下来，拿给主人确认。"""
        errand = Errand(
            id=f"E{secrets.token_hex(4)}",
            created_at=self.real_clock(),
            requester_id=owner.id,
            raw_text=text,
            card=card.model_dump(),
            guessed=guessed,
            notes=notes or [],
            provenance=provenance.model_dump(),
            code=code,
        )
        self.session.add(errand)
        self.session.flush()
        total = card.fee + card.goods
        money = f"跑腿费 {card.fee} 分" + (f"，代垫的东西钱最多 {card.goods} 分" if card.goods else "")
        meaning = (
            f"我把你的话整理成了任务卡：从{card.pickup}带{ITEM}到{card.dropoff}，{card.deadline}前，{money}。"
            f"要冻结这 {total} 分并且同意当面交接，我才去找人，可以吗"
        )
        self.ask(
            owner,
            errand,
            AskKind.confirm_card,
            meaning,
            scope=["spend", "meet"],
            payload={"card": errand.card, "total": total},
            slots={ITEM: card.item},
        )
        return errand

    def _card_confirmed(self, errand: Errand, ask: Ask, answer: AskAnswer) -> None:
        owner = self.student(errand.requester_id)
        if answer.decision != "approve":
            self._close(errand, ErrandStatus.cancelled, "主人没有同意发出去")
            return
        if answer.card is not None:
            card = answer.card
            if card.pickup not in PICKUPS or card.dropoff not in PLACES:
                raise Refused("取的地点和送的地点要从校园地点里选", status=422, reason="INVALID_ARGUMENT")
            if card.fee + card.goods > ext.MAX_FEE:
                raise Refused(f"跑腿费和代垫的东西钱加起来不能超过 {ext.MAX_FEE} 分", status=422)
            errand.card, errand.guessed, errand.notes = card.model_dump(), [], []
        errand.due_at = matching.due_at(errand.card["deadline"], self.now())
        self._lapse_at_deadline(errand)
        self._freeze(owner, errand, errand.card["fee"] + errand.card["goods"])
        errand.status = ErrandStatus.dispatching
        self._next_round(errand)

    def _offer(self, errand: Errand) -> ext.Offer:
        first = self.session.scalar(
            select(Ask).where(Ask.errand_id == errand.id, Ask.kind == AskKind.confirm_card).order_by(Ask.id)
        )
        if first is None:
            raise Refused("主人还没有确认任务卡")
        return ext.Offer(
            errand_id=errand.id,
            requester=self.student(errand.requester_id).name,
            consent=self.consent(first),
            **errand.card,
        )

    def _busy(self) -> set[str]:
        """手上正有一单在办的同学：这会儿不再去问他。"""
        rows = self.session.scalars(
            select(Errand.helper_id).where(
                Errand.status == ErrandStatus.in_progress, Errand.helper_id.is_not(None)
            )
        )
        return {row for row in rows if row}

    def _next_round(self, errand: Errand) -> None:
        """再问一轮：挑还没问过的前三位。没人可问或轮数用完就收场，把积分退回去。"""
        offer = self._offer(errand)
        asked = set(self.session.scalars(select(TaskRow.agent_id).where(TaskRow.context_id == errand.id)))
        students = {s.id: s for s in self.session.scalars(select(Student))}
        stars = {sid: star for sid, (star, _) in self.reputations().items()}
        ranked = matching.rank(
            [matching.Public.of(s) for s in students.values()],
            offer,
            self.now(),
            exclude=asked | self._busy() | {errand.requester_id},
            stars=stars,
        )
        if errand.round >= matching.MAX_ROUNDS or not ranked:
            self._close(errand, ErrandStatus.failed, self._nobody_took(errand, len(asked)))
            return
        errand.round += 1
        me = self.student(errand.requester_id)
        meaning = (
            f"你好，我主人{me.name}想请人从{offer.pickup}带{ITEM}到{offer.dropoff}，"
            f"{offer.deadline}前送到，跑腿费 {offer.fee} 分，你主人方便吗"
        )
        self._fanning_out = True  # 这一轮的几位都问到了，再统一看回复
        try:
            for candidate in ranked[: matching.ROUND_SIZE]:
                message = _message(Role.user, _fill(meaning, {ITEM: offer.item}), offer, context_id=errand.id)
                self.receive(
                    client=me,
                    agent=students[candidate.student.id],
                    message=message,
                    reasons=candidate.reasons,
                    round_=errand.round,
                    template=(meaning, {ITEM: offer.item}),
                )
        finally:
            self._fanning_out = False
        self._after_replies(errand)

    def _nobody_took(self, errand: Errand, asked: int) -> str:
        """没人接时告诉主人的话：问了几位，其中有没有人是嫌钱少（只说有没有，不说是谁、底线多少）。"""
        wanted_more = self.session.scalar(
            select(func.count())
            .select_from(TaskRow)
            .where(TaskRow.context_id == errand.id, TaskRow.terms.is_not(None))
        )
        hint = "；有同学愿意接但要价更高，加一两分再发更容易成" if wanted_more else ""
        return f"问了 {asked} 位同学，这会儿没人能接，积分已退回{hint}"

    def _after_replies(self, errand: Errand) -> None:
        """发起方的豚豚看一眼这一轮的回复：有人愿意接就去问主人；全都回绝了就再问一轮。"""
        if errand.status != ErrandStatus.dispatching or self._fanning_out:
            return
        if self.student(errand.requester_id).external:
            return  # 外部豚豚自己看任务状态、自己决定确认哪一个；不想找了就发 errand.close
        tasks = list(self.session.scalars(select(TaskRow).where(TaskRow.context_id == errand.id)))
        accepted = [t for t in tasks if t.terms is not None and t.state == TaskState.auth_required]
        if accepted:  # 几位都愿意：先看要价低的，一样就看谁先答应
            self._consider(
                errand, min(accepted, key=lambda t: (t.terms["fee"] if t.terms else 0, t.updated_at))
            )
        elif all(TaskState(t.state).terminal for t in tasks if t.round == errand.round):
            self._next_round(errand)

    def _consider(self, errand: Errand, task: TaskRow) -> None:
        """有人愿意接：把对方提出的这一版约定拿给主人确认（价格、对象、交接点）。"""
        owner, helper = self.student(errand.requester_id), self.student(task.agent_id)
        terms = ext.Terms.model_validate(task.terms)
        errand.status, errand.task_id = ErrandStatus.negotiating, task.id
        extra = max(terms.fee + terms.goods - errand.frozen, 0)
        money = f"对方想要 {terms.fee} 分，比你出的多 {extra} 分" if extra else f"跑腿费 {terms.fee} 分"
        who = WHO if helper.external else helper.name
        meaning = (
            f"{who}愿意接，{money}，{terms.deadline}前在{terms.handoff}交接。"
            f"送到后 {terms.auto_release_minutes} 分钟内你不确认也不提异议，会自动放款。确认就按这一版约定办"
        )
        self.ask(
            owner,
            errand,
            AskKind.confirm_terms,
            meaning,
            scope=["spend", "meet"],
            task=task,
            payload={"terms": terms.model_dump(), "helper": helper.id, "extra": extra},
            slots={WHO: helper.name} if helper.external else None,
        )

    def _terms_confirmed(self, errand: Errand, ask: Ask, answer: AskAnswer) -> None:
        task = self.task(ask.task_id)
        owner, helper = self.student(errand.requester_id), self.student(task.agent_id)
        if answer.decision != "approve":
            self.cancel(client=owner, task=task)
            errand.status, errand.task_id = ErrandStatus.dispatching, None
            self._after_replies(errand)
            return
        terms = ext.Terms.model_validate(ask.payload["terms"])
        self._freeze(
            owner, errand, terms.fee + terms.goods - errand.frozen
        )  # 对方还了价：差额也冻结，主人刚确认过
        payload = ext.Confirm(
            terms_version=terms.version, terms_hash=terms.hash, consent=self.consent(ask), code=errand.code
        )
        meaning = f"我主人确认了：{terms.fee} 分，{terms.deadline}前在{terms.handoff}交接，麻烦你主人了"
        self.receive(
            client=owner,
            agent=helper,
            message=_message(Role.user, meaning, payload, context_id=errand.id, task_id=task.id),
        )

    def _delivery_answered(self, errand: Errand, ask: Ask, answer: AskAnswer) -> None:
        task = self.task(errand.task_id)
        owner, helper = self.student(errand.requester_id), self.student(task.agent_id)
        terms = ext.Terms.model_validate(errand.terms)
        if answer.decision != "approve":
            # 主人有异议：积分继续冻结，自动放款停下，告诉对方，转人工
            reason = answer.dispute or "not_received"
            self.receive(
                client=owner,
                agent=helper,
                message=_message(
                    Role.user,
                    "我主人说还没收到，这一单先停在这里，等人工处理",
                    ext.Dispute(reason=reason),
                    context_id=errand.id,
                    task_id=task.id,
                ),
            )
            return
        total = terms.fee + errand.spent
        payload = ext.Receipt(terms_hash=terms.hash, paid=total, consent=self.consent(ask))
        meaning = f"东西收到了，{total} 分已经转给你主人，谢谢"
        self.receive(
            client=owner,
            agent=helper,
            message=_message(Role.user, meaning, payload, context_id=errand.id, task_id=task.id),
        )

    def _close(self, errand: Errand, status: ErrandStatus, reason: str) -> None:
        """收场：还冻结着的积分原路退回，没结束的询问全部撤回。"""
        owner = self.student(errand.requester_id)
        for task in self.session.scalars(select(TaskRow).where(TaskRow.context_id == errand.id)):
            if not TaskState(task.state).terminal:
                self.cancel(client=owner, task=task, force=True)
        self._void_asks(Ask.errand_id == errand.id)
        self._refund(owner, errand, reason)
        errand.status, errand.closed_reason = status, reason
        self.notify(owner.id, errand.id, "errand")

    def due(self, errand: Errand, deadline: str = "") -> datetime:
        """这一单的最晚时间（校园时间）。还没定下来的单，按任务卡上的 ``deadline`` 现算。

        库里存的是校园时间的钟点、不带时区（SQLite 不存时区）。读出来要明说它是校园时间；
        直接 ``astimezone`` 会把它当成服务器所在地的时间，服务器不在东八区就差出几个小时。
        """
        value = errand.due_at or matching.due_at(deadline or errand.card["deadline"], self.now())
        return value.replace(tzinfo=CAMPUS_TZ) if value.tzinfo is None else value.astimezone(CAMPUS_TZ)

    def _lapse_at_deadline(self, errand: Errand) -> None:
        """到了最晚时间还没成交的单自动收场、退回积分：没人管的单不会一直占着钱。"""
        if errand.due_at is not None:
            wait = (self.due(errand) - self.now()).total_seconds()
            self.schedule("lapse", max(0.0, wait), errand=errand.id)

    def lapse(self, errand_id: str) -> None:
        errand = self.session.get(Errand, errand_id)
        if errand is not None and errand.status in OPEN:
            self._close(errand, ErrandStatus.failed, "到了最晚时间还没成交，冻结的积分已退回")

    def cancellable(self, errand: Errand) -> bool:
        """发起方现在能不能撤这一单。"""
        if errand.status in OPEN:
            return True
        if errand.status != ErrandStatus.in_progress or errand.due_at is None:
            return False
        return -matching.minutes_left(self.due(errand), self.now()) >= OVERDUE_GRACE

    def cancel_errand(self, requester_id: str, errand_id: str) -> Errand:
        """发起方主人撤单。成交前随时可以；成交后只有对方超时没送到才行。积分原路退回。"""
        errand = self.errand(errand_id)
        if errand.requester_id != requester_id:
            raise Refused("没有这张互助单", status=404, reason="NOT_FOUND")
        if errand.status in OPEN:
            self._close(errand, ErrandStatus.cancelled, "主人撤回了这一单")
        elif errand.status == ErrandStatus.in_progress and errand.due_at is not None:
            late = -matching.minutes_left(self.due(errand), self.now())
            if not self.cancellable(errand):
                raise Refused(f"对方正在办。过了约定时间 {OVERDUE_GRACE} 分钟还没送到，才可以撤单退积分")
            task = self.task(errand.task_id)
            helper = self.student(task.agent_id)
            self._reply(
                task, helper, TaskState.failed, None, "超过约定时间没有送到，这单作废，积分退回给你主人"
            )
            self._close(errand, ErrandStatus.failed, f"超过约定时间 {late} 分钟没有送到")
            # 放鸽子要留记录：记成发起方给的一星，和普通评价一样进口碑、影响以后的排序（同一个人只算一票）
            self.session.add(
                RatingRow(
                    errand_id=errand.id,
                    from_id=requester_id,
                    to_id=helper.id,
                    stars=1,
                    comment=f"系统记录：接了单，超过约定时间 {late} 分钟没有送到",
                )
            )
            self.notify(helper.id, errand.id, "errand")
        else:
            raise Refused("这一单现在不能撤。东西已经送到的话，请确认收货，或者提出异议")
        return errand

    # ── 协议入口：一只豚豚收到一条 A2A 消息 ─────────────────────────────────

    def receive(
        self,
        *,
        client: Student,
        agent: Student,
        message: Message,
        reasons: list[str] | None = None,
        round_: int = 1,
        template: tuple[str, dict[str, str]] | None = None,
    ) -> TaskRow:
        """``agent`` 的豚豚收到 ``client`` 的豚豚发来的一条消息。返回这条消息所属的任务。"""
        payload = _payload(message)
        if message.role != Role.user:
            raise Refused("发给豚豚的消息 role 必须是 ROLE_USER", status=400, reason="INVALID_ARGUMENT")
        duplicate = self.session.scalar(
            select(MessageRow).where(
                MessageRow.sender_id == client.id,
                MessageRow.receiver_id == agent.id,
                MessageRow.message_id == message.message_id,
            )
        )
        if duplicate is not None:  # 网络重试发了两次：不重复办，直接返回原来的任务
            if duplicate.wire.get("parts") != message.wire().get("parts"):
                raise Refused(
                    "这个 messageId 已经用过了，内容却不一样", status=400, reason="INVALID_ARGUMENT"
                )
            return self.task(duplicate.task_id)
        if isinstance(payload, ext.Offer):
            if message.task_id:
                raise Refused(
                    "errand.offer 用来开启新任务，不能带 taskId", status=400, reason="INVALID_ARGUMENT"
                )
            if message.context_id not in (None, payload.errand_id):
                raise Refused("contextId 要和载荷里的 errandId 一样", status=400, reason="INVALID_ARGUMENT")
            return self._on_offer(client, agent, message, payload, reasons or [], round_, template)
        if isinstance(payload, ext.Rating) and not message.task_id:
            return self._on_rating(client, agent, message, payload)
        task = self.task(message.task_id)
        if task.agent_id != agent.id or task.client_id != client.id:
            raise Refused("没有这个任务", status=404, reason="TASK_NOT_FOUND")
        if message.context_id not in (None, task.context_id):
            raise Refused("contextId 和这个任务对不上", status=400, reason="INVALID_ARGUMENT")
        if TaskState(task.state).terminal:
            raise Refused("这个任务已经结束了，不能再发消息", reason="UNSUPPORTED_OPERATION")
        if isinstance(payload, ext.Confirm):
            return self._on_confirm(client, agent, task, message, payload)
        if isinstance(payload, ext.Receipt):
            return self._on_receipt(client, agent, task, message, payload)
        if isinstance(payload, ext.Dispute):
            return self._on_dispute(client, agent, task, message, payload)
        if isinstance(payload, ext.Close):
            return self._on_close(client, agent, task, message, payload)
        raise Refused(f"发起方现在不能发 {payload.type}", status=400, reason="INVALID_ARGUMENT")

    def _on_offer(
        self,
        client: Student,
        agent: Student,
        message: Message,
        offer: ext.Offer,
        reasons: list[str],
        round_: int,
        template: tuple[str, dict[str, str]] | None,
    ) -> TaskRow:
        if client.id == agent.id:
            raise Refused("不能给自己发单", status=400, reason="INVALID_ARGUMENT")
        if offer.requester != client.name:
            raise Refused("requester 要写你登记的名字", status=400, reason="INVALID_ARGUMENT")
        card = offer.model_dump(include={name for name, _ in ext.CARD_FIELDS})
        total = offer.fee + offer.goods
        errand = self.session.get(Errand, offer.errand_id)
        if errand is None:  # 外部豚豚发来的新单：替它建档，并先把它的积分冻结住
            if not client.external:
                raise Refused("没有这张互助单", status=404, reason="NOT_FOUND")
            if offer.pickup not in PICKUPS or offer.dropoff not in PLACES or total > ext.MAX_FEE:
                raise Refused(
                    f"取的地点只能是 {'、'.join(PICKUPS)}，送的地点要是校园里的楼，"
                    f"跑腿费和代垫的钱加起来不超过 {ext.MAX_FEE} 分",
                    status=400,
                    reason="INVALID_ARGUMENT",
                )
            self._vet(
                client,
                offer.consent,
                errand_id=offer.errand_id,
                kind="offer",
                scope={"spend", "meet"},
                amount=total,
                subject=ext.card_fingerprint(offer.errand_id, client.id, card),
            )
            errand = Errand(
                id=offer.errand_id,
                created_at=self.real_clock(),
                requester_id=client.id,
                raw_text="（外部豚豚通过 A2A 发来）",
                card=card,
                provenance=Provenance.rule("外部豚豚发来的任务卡").model_dump(),
                status=ErrandStatus.dispatching,
                round=1,
                due_at=matching.due_at(offer.deadline, self.now()),
            )
            self.session.add(errand)
            self.session.flush()
            self._freeze(client, errand, total)
            self._lapse_at_deadline(errand)
        elif errand.requester_id != client.id:
            raise Refused("没有这张互助单", status=404, reason="NOT_FOUND")  # 不说它存在，也不说是谁的
        elif errand.status not in OPEN:
            raise Refused("这张互助单已经成交或结束了")
        elif errand.card != card:
            raise Refused("同一张互助单发给不同人的内容必须一样", status=400, reason="INVALID_ARGUMENT")
        elif client.external and offer.consent.signature != self._first_offer_signature(errand.id):
            # 主人为这张单点过一次头：问后面几位用的必须还是那一份授权书，换一份不认
            raise Refused(
                "问同一张单的其他人，要带主人最初签的那份授权书", status=403, reason="MANDATE_INVALID"
            )
        tasks = list(self.session.scalars(select(TaskRow).where(TaskRow.context_id == errand.id)))
        if any(t.agent_id == agent.id for t in tasks):
            raise Refused("这张互助单已经问过这位同学了")
        # 不群发，对谁都一样：同时最多问三位，一张单总共最多问十二位
        waiting = sum(1 for t in tasks if not TaskState(t.state).terminal)
        if waiting >= matching.ROUND_SIZE or len(tasks) >= matching.ROUND_SIZE * matching.MAX_ROUNDS:
            raise Refused(
                f"一张互助单同时最多问 {matching.ROUND_SIZE} 位，总共最多问 "
                f"{matching.ROUND_SIZE * matching.MAX_ROUNDS} 位。等这几位回了再问下一位",
                status=429,
                reason="RESOURCE_EXHAUSTED",
            )

        task = TaskRow(
            id=str(uuid.uuid4()),
            context_id=errand.id,
            client_id=client.id,
            agent_id=agent.id,
            state=TaskState.submitted,
            round=round_,
            reasons=reasons,
            created_at=self.real_clock(),
            updated_at=self.real_clock(),
        )
        self.session.add(task)
        self.session.flush()
        self.log(
            task, client, agent, message.model_copy(update={"task_id": task.id}), offer, template=template
        )
        if agent.external:  # 对方的豚豚在别人的服务器上：规则筛选和问主人都是它自己的事
            return task

        if matching.rule_check(agent, offer, self.now(), self.due(errand, offer.deadline)) is not None:
            # 只说“规则不允许”，不把主人的底线告诉对方
            self._reply(
                task, agent, TaskState.rejected, ext.Decline(reason="rule"), "我主人这会儿接不了这类单，抱歉"
            )
            return task
        self._reply(task, agent, TaskState.working, ext.Asking(), "规则上可以，我去问问主人，稍等")
        detour = matching.route_minutes(agent, offer)
        who = WHO if client.external else client.name
        goods = f"，要先垫最多 {offer.goods} 分的东西钱（送到后连跑腿费一起给你）" if offer.goods else ""
        meaning = (
            f"{who}想请你从{offer.pickup}带{ITEM}到{offer.dropoff}，{offer.deadline}前，"
            f"来回大约 {detour} 分钟，跑腿费 {offer.fee} 分{goods}。"
            f"接的话需要你去{offer.dropoff}一楼大厅当面交接"
        )
        slots = {ITEM: offer.item, **({WHO: client.name} if client.external else {})}
        self.ask(
            agent,
            errand,
            AskKind.accept_offer,
            meaning,
            scope=["meet"],
            task=task,
            payload={"offer": offer.model_dump(), "detour": detour, "requester": client.id},
            slots=slots,
        )
        return task

    def _first_offer_signature(self, errand_id: str) -> str:
        first = self.session.scalar(
            select(MessageRow)
            .where(MessageRow.context_id == errand_id, MessageRow.kind == "errand.offer")
            .order_by(MessageRow.id)
            .limit(1)
        )
        consent = wire_payload(first.wire).get("consent", {}) if first else {}
        return str(consent.get("signature", ""))

    def _terms_from(self, errand: Errand, helper_id: str, offer: ext.Offer, answer: AskAnswer) -> ext.Terms:
        """接单方主人答应之后的这一版约定。交接点只到楼栋大厅，不到寝室。"""
        fee = answer.fee if answer.decision == "counter" and answer.fee else offer.fee
        return ext.Terms(
            version=1,
            errand_id=errand.id,
            requester=errand.requester_id,
            helper=helper_id,
            item=offer.item,
            pickup=offer.pickup,
            handoff=f"{offer.dropoff}一楼大厅",
            deadline=offer.deadline,
            fee=fee,
            goods=offer.goods,
        ).sealed()

    def _offer_answered(self, errand: Errand, ask: Ask, answer: AskAnswer, by: str) -> None:
        task = self.task(ask.task_id)
        helper = self.student(task.agent_id)
        offer = ext.Offer.model_validate(ask.payload["offer"])
        due = self.due(errand, offer.deadline)
        if answer.decision == "decline":
            reason: ext.DeclineReason = "timeout" if by == "timeout" else "owner"
            said = "我主人一直没回，先不耽误你了" if by == "timeout" else "问过主人了，主人这会儿不方便，抱歉"
            self._reply(task, helper, TaskState.rejected, ext.Decline(reason=reason), said)
        elif matching.minutes_left(due, self.now()) < ask.payload["detour"]:
            self._reply(
                task,
                helper,
                TaskState.rejected,
                ext.Decline(reason="rule"),
                "主人回得晚了，现在去已经赶不上，抱歉",
            )
        elif (answer.fee or offer.fee) + offer.goods > ext.MAX_FEE:
            raise Refused(f"跑腿费和代垫的东西钱加起来不能超过 {ext.MAX_FEE} 分", status=422)
        else:
            terms = self._terms_from(errand, helper.id, offer, answer)
            task.terms = terms.model_dump()
            price = f"不过想要 {terms.fee} 分" if terms.fee != offer.fee else f"{terms.fee} 分可以"
            said = f"我主人愿意接，{price}，{terms.deadline}前在{terms.handoff}交接，等你主人确认"
            self._reply(
                task,
                helper,
                TaskState.auth_required,
                ext.Accept(terms=terms, consent=self.consent(ask)),
                said,
            )
        self._after_replies(errand)

    def _on_confirm(
        self, client: Student, agent: Student, task: TaskRow, message: Message, confirm: ext.Confirm
    ) -> TaskRow:
        errand = self.errand(task.context_id)
        if task.terms is None or task.stage:
            raise Refused("对方还没有提出约定，或者已经确认过了")
        terms = ext.Terms.model_validate(task.terms)
        if (confirm.terms_version, confirm.terms_hash) != (terms.version, terms.hash):
            raise Refused("确认的不是对方提出的这一版约定（版本或指纹对不上）", reason="TERMS_MISMATCH")
        if errand.helper_id is not None:
            raise Refused("这张互助单已经和别人约定好了")
        self._vet(
            client,
            confirm.consent,
            errand_id=errand.id,
            kind="confirm",
            scope={"spend", "meet"},
            amount=terms.fee + terms.goods,
            subject=terms.hash,
        )
        self._freeze(
            client, errand, terms.fee + terms.goods - errand.frozen
        )  # 外部发起方补差额；本站的已经补过
        self.log(task, client, agent, message, confirm)
        errand.helper_id, errand.task_id, errand.terms = agent.id, task.id, terms.model_dump()
        errand.status = ErrandStatus.in_progress
        task.stage = "agreed"
        for other in self.session.scalars(select(TaskRow).where(TaskRow.context_id == errand.id)):
            if other.id != task.id and not TaskState(other.state).terminal:
                self.cancel(client=client, task=other, taken=True)
        self._reply(task, agent, TaskState.working, None, "约好了，我主人这就去办")
        if not agent.external and agent.claim_hash is None:
            self.schedule("walk", self.delays.step, errand=errand.id)
        self.notify(agent.id, errand.id, "errand")
        self.notify(client.id, errand.id, "errand")
        return task

    def progress(
        self, helper_id: str, errand_id: str, stage: str, *, spent: int = 0, said: Message | None = None
    ) -> None:
        """接单的主人点了“取到了 / 在路上 / 送到了”。只能按顺序往前走。送到时报实际垫了多少钱。"""
        errand = self.errand(errand_id)
        if errand.helper_id != helper_id or errand.status != ErrandStatus.in_progress or errand.terms is None:
            raise Refused("这一单现在不能更新进度")
        task = self.task(errand.task_id)
        order = ["agreed", *STAGES]
        if stage not in STAGES or order.index(stage) != order.index(task.stage) + 1:
            raise Refused(f"要先“{STAGES[order[order.index(task.stage) + 1]]}”")
        helper, owner = self.student(helper_id), self.student(errand.requester_id)
        terms = ext.Terms.model_validate(errand.terms)
        task.stage = stage
        self.notify(owner.id, errand.id, "errand")
        if stage != "delivered":
            payload = ext.Progress(stage=cast("ext.Stage", stage))
            self._reply(task, helper, TaskState.working, payload, f"我主人说：{STAGES[stage]}", said=said)
            return
        if not 0 <= spent <= terms.goods:
            raise Refused(f"垫的钱不能超过约定的 {terms.goods} 分", status=422)
        errand.status, errand.spent, errand.delivered_at = ErrandStatus.delivered, spent, self.real_clock()
        total = terms.fee + spent
        cost = f"，垫了 {spent} 分" if terms.goods else ""
        self._reply(
            task,
            helper,
            TaskState.input_required,
            ext.Progress(stage="delivered", spent=spent),
            f"我主人说送到了{cost}，请你主人确认收货",
            said=said,
        )
        wait = self.delays.auto_release
        self.schedule(
            "auto_release", terms.auto_release_minutes * 60 if wait is None else wait, errand=errand.id
        )
        if not owner.external:
            who = WHO if helper.external else helper.name
            meaning = (
                f"{who}说东西送到了{cost}。确认收到的话，{total} 分就转给对方；"
                f"{terms.auto_release_minutes} 分钟内你不确认也不提异议，会按约定自动放款"
            )
            self.ask(
                owner,
                errand,
                AskKind.confirm_delivery,
                meaning,
                scope=["spend"],
                task=task,
                payload={"terms": errand.terms, "spent": spent, "total": total},
                slots={WHO: helper.name} if helper.external else None,
            )

    def _settle(self, errand: Errand, task: TaskRow, how: str) -> None:
        """放款：跑腿费和实际垫的钱给接单人，多冻结的退回发起人。``how`` 写进流水，说明是谁让放的。"""
        client, agent = self.student(errand.requester_id), self.student(task.agent_id)
        terms = ext.Terms.model_validate(errand.terms)
        total = terms.fee + errand.spent
        self.move(agent, errand.id, "income", total, escrow=-total, note=f"{client.name}的互助单，{how}")
        self.move(client, errand.id, "paid", 0, note=f"冻结的 {total} 分付给{agent.name}，{how}")
        errand.frozen -= total
        self._refund(client, errand, "成交价比冻结的少，多的退回")
        errand.status, errand.closed_reason = ErrandStatus.completed, how
        self._void_asks(Ask.errand_id == errand.id, Ask.kind == AskKind.confirm_delivery)
        self.add_artifact(task, self._receipt_artifact(task, errand, terms, how))
        self._reply(task, agent, TaskState.completed, None, f"收到 {total} 分，谢谢，合作愉快")
        for who, other in ((client, agent), (agent, client)):
            if not who.external:
                said = f"这一单办完了，给{WHO if other.external else other.name}打个分吧"
                self.ask(
                    who,
                    errand,
                    AskKind.rate,
                    said,
                    scope=[],
                    task=task,
                    payload={"to": other.id},
                    slots={WHO: other.name} if other.external else None,
                )
        self.notify(client.id, errand.id, "errand")
        self.notify(agent.id, errand.id, "errand")

    def _on_receipt(
        self, client: Student, agent: Student, task: TaskRow, message: Message, receipt: ext.Receipt
    ) -> TaskRow:
        errand = self.errand(task.context_id)
        if errand.status not in (ErrandStatus.delivered, ErrandStatus.disputed) or errand.terms is None:
            raise Refused("对方还没有说送到，不能确认收货")
        terms = ext.Terms.model_validate(errand.terms)
        total = terms.fee + errand.spent
        if receipt.terms_hash != terms.hash:
            raise Refused("确认收货里的约定指纹对不上", reason="TERMS_MISMATCH")
        if receipt.paid != total:
            raise Refused(
                f"该付 {total} 分（跑腿费 {terms.fee} + 代垫 {errand.spent}），你写的是 {receipt.paid}"
            )
        self._vet(
            client,
            receipt.consent,
            errand_id=errand.id,
            kind="receipt",
            scope={"spend"},
            amount=total,
            subject=terms.hash,
        )
        self.log(task, client, agent, message, receipt)
        self._settle(errand, task, "主人确认收货")
        return task

    def auto_release(self, errand_id: str) -> None:
        """送达后到点：发起方一直没确认也没提异议，按双方签过字的约定自动放款。"""
        errand = self.session.get(Errand, errand_id)
        if errand is None or errand.status != ErrandStatus.delivered or errand.terms is None:
            return
        minutes = ext.Terms.model_validate(errand.terms).auto_release_minutes
        self._settle(errand, self.task(errand.task_id), f"送达后 {minutes} 分钟无异议，按约定自动放款")

    def _on_dispute(
        self, client: Student, agent: Student, task: TaskRow, message: Message, dispute: ext.Dispute
    ) -> TaskRow:
        errand = self.errand(task.context_id)
        if errand.status != ErrandStatus.delivered or errand.task_id != task.id:
            raise Refused("只有对方说送到之后、放款之前，才能提出异议")
        self.log(task, client, agent, message, dispute)
        errand.status = ErrandStatus.disputed
        self._void_asks(Ask.errand_id == errand.id, Ask.kind == AskKind.confirm_delivery)
        self._reply(task, agent, TaskState.input_required, None, "收到，我告诉主人。这一单等人工处理")
        if not client.external:  # 东西后来到了，主人随时可以改成确认收货
            self.ask(
                client,
                errand,
                AskKind.confirm_delivery,
                f"这一单已经转人工，{errand.frozen} 分继续冻结。东西要是到了，在这里确认收货就行",
                scope=["spend"],
                task=task,
                payload={"terms": errand.terms, "spent": errand.spent, "total": 0, "disputed": True},
            )
        self.notify(agent.id, errand.id, "errand")
        self.notify(client.id, errand.id, "errand")
        return task

    def resolve(self, errand_id: str, outcome: str, by: str) -> Errand:
        """人工处理一张有异议的单：release 放款给接单人，refund 退回发起人。只有运营的命令行工具会调它。"""
        errand = self.errand(errand_id)
        if errand.status != ErrandStatus.disputed:
            raise Refused("这张单没有待处理的异议")
        task = self.task(errand.task_id)
        if outcome == "release":
            self._settle(errand, task, f"人工处理（{by}）：放款")
        else:
            helper = self.student(task.agent_id)
            self._reply(task, helper, TaskState.failed, None, "人工处理的结果是退回积分，这一单作废")
            self._close(errand, ErrandStatus.failed, f"人工处理（{by}）：退回积分")
            self.notify(helper.id, errand.id, "errand")
        return errand

    def _on_close(
        self, client: Student, agent: Student, task: TaskRow, message: Message, close: ext.Close
    ) -> TaskRow:
        errand = self.errand(task.context_id)
        if errand.status not in OPEN:
            raise Refused("已经成交了，不能关单。请走确认收货、异议或超时")
        self.log(task, client, agent, message, close)
        self._close(errand, ErrandStatus.cancelled, "发起方关了这张单")
        return task

    def _on_rating(self, client: Student, agent: Student, message: Message, rating: ext.Rating) -> TaskRow:
        """互评：成交的任务已经结束，所以开一个新任务记下这条评价，当场完成。"""
        done = self.session.get(TaskRow, (message.reference_task_ids or [""])[0])
        ok = (
            done is not None
            and done.state == TaskState.completed
            and {done.client_id, done.agent_id} == {client.id, agent.id}
            and message.context_id == done.context_id
        )
        if not ok or done is None:
            raise Refused(
                "互评要带 contextId（互助单编号）和 referenceTaskIds（你们成交的那个任务）",
                status=400,
                reason="INVALID_ARGUMENT",
            )
        already = select(RatingRow.id).where(
            RatingRow.errand_id == done.context_id, RatingRow.from_id == client.id
        )
        if self.session.scalar(already) is not None:
            raise Refused("这一单你已经评过了")
        task = self.open_task(client, agent, done.context_id, message, payload=rating)
        self._rate(done.context_id, client.id, agent.id, rating.stars, rating.comment)
        self._reply(task, agent, TaskState.completed, None, "收到评价，谢谢")
        return task

    def _receipt_artifact(self, task: TaskRow, errand: Errand, terms: ext.Terms, how: str) -> Artifact:
        """完成回执：任务卡、最终约定、结算结果，和这一单里每一次主人点头的授权书。"""
        rows = self.session.scalars(
            select(MessageRow).where(MessageRow.task_id == task.id).order_by(MessageRow.id)
        )
        mandates = []
        for row in rows:
            for part in row.wire["parts"]:
                consent = (
                    (part.get("data") or {}).get("consent") if isinstance(part.get("data"), dict) else None
                )
                if consent:
                    mandates.append({"in": row.kind, **consent})
        keys = {
            student.id: mandate.key_id(student.device_jwk)
            for student in (self.student(errand.requester_id), self.student(task.agent_id))
            if student.device_jwk
        }
        data: dict[str, Any] = {
            "errandId": errand.id,
            "card": errand.card,
            "terms": terms.model_dump(by_alias=True),
            "spent": errand.spent,
            "paid": terms.fee + errand.spent,
            "from": errand.requester_id,
            "to": task.agent_id,
            "settledBy": how,
            "settledAt": f"{self.real_clock():%Y-%m-%dT%H:%M:%SZ}",
            "mandates": mandates,
            # 平台作证：出这张回执时，这两位主人登记的钥匙是哪一把（没有本机钥匙的不在里面）
            "ownerKeys": keys,
        }
        # 整张回执由平台签名：拿着平台公钥（/.well-known/jwks.json）就能确认它出自本站、没被改过
        data["signature"] = mandate.jws_sign(
            self.platform.pem, data, kid=self.platform.kid, typ="tuntun.errand.receipt"
        )
        return Artifact(
            artifact_id="receipt",
            name="完成回执",
            description="任务卡、最终约定、结算结果和主人的授权书。可用 tools/verify_receipt.py 对照名片验证",
            parts=[Part(data=data, media_type=JSON)],
        )

    def _rate(self, errand_id: str, from_id: str, to_id: str, stars: int, comment: str) -> None:
        exists = self.session.scalar(
            select(RatingRow).where(RatingRow.errand_id == errand_id, RatingRow.from_id == from_id)
        )
        if exists is None:
            self.session.add(
                RatingRow(errand_id=errand_id, from_id=from_id, to_id=to_id, stars=stars, comment=comment)
            )

    def cancel(self, *, client: Student, task: TaskRow, taken: bool = False, force: bool = False) -> TaskRow:
        """发起方撤回一个还没成交的询问。已经约定好、对方在办的单不能单方面撤。"""
        if task.client_id != client.id:
            raise Refused("没有这个任务", status=404, reason="TASK_NOT_FOUND")
        if TaskState(task.state).terminal or (task.stage and not force):
            raise Refused("这个任务已经成交或结束，不能撤回", reason="TASK_NOT_CANCELABLE")
        helper = self.student(task.agent_id)
        payload = ext.Decline(reason="taken") if taken else None
        said = "已经有同学接了，这单我就不跟了" if taken else "好的，这单我就不跟了"
        self._reply(task, helper, TaskState.canceled, payload, said)
        if helper.external and task.remote_id:
            self.schedule("recall", 0, student=helper.id, remote=task.remote_id)
        self._void_asks(Ask.task_id == task.id)
        errand = self.errand(task.context_id)
        if errand.task_id == task.id and errand.status == ErrandStatus.negotiating:
            errand.status, errand.task_id = ErrandStatus.dispatching, None
        if client.external and not force and errand.status in OPEN:
            others = select(TaskRow.state).where(TaskRow.context_id == errand.id, TaskRow.id != task.id)
            if all(TaskState(state).terminal for state in self.session.scalars(others)):
                # 外部发起方撤回了最后一个还在问的询问：这张单就此收场，冻结的积分退回
                self._close(errand, ErrandStatus.cancelled, "发起方撤回了所有询问")
        return task

    # ── 请外部豚豚帮忙：我方是 A2A 的客户端 ───────────────────────────────

    def outgoing(self, task_id: str) -> Outgoing | None:
        """这个任务还有哪些我方的消息没送到外部豚豚手里。任务已经结束、对方没留地址时返回 None。"""
        task = self.task(task_id)
        helper = self.student(task.agent_id)
        if not (helper.external and helper.endpoint):
            return None
        rows = self.session.scalars(
            select(MessageRow)
            .where(MessageRow.task_id == task.id, MessageRow.sender_id == task.client_id)
            .where(MessageRow.id > task.relayed)
            .order_by(MessageRow.id)
        )
        return Outgoing(
            endpoint=helper.endpoint,
            token=helper.callback_token,
            remote_id=task.remote_id,
            messages=[(row.id, row.wire) for row in rows],
            waiting=not TaskState(task.state).terminal,
        )

    def remote_update(self, task_id: str, remote: Task, relayed: int = 0) -> None:
        """外部豚豚那边的任务有了新情况（发完消息的回复，或者去查到的）：照它说的更新我方的记录。

        对方说的每一样都要过和本站豚豚一样的检查：约定要在上限之内、指纹要对，带签名的授权书要验得过，
        说的话里不能有联系方式。对不上的不采信，按“不接”处理，不会让一单卡住。
        """
        task = self.task(task_id)
        task.remote_id, task.relayed = remote.id, max(task.relayed, relayed)
        if TaskState(task.state).terminal:
            return
        helper, errand = self.student(task.agent_id), self.errand(task.context_id)
        said = remote.status.message
        fresh = said is not None and said.role == Role.agent and not self._heard(helper, said.message_id)
        state = remote.status.state
        if not fresh or said is None:
            if state in (TaskState.rejected, TaskState.failed, TaskState.canceled):
                self._remote_quit(task, helper, errand, None, "对方的豚豚结束了这个任务")
            return
        said = said.model_copy(update={"task_id": task.id, "context_id": task.context_id})
        try:
            payload: ext.AnyPayload | None = _payload(said)
        except Refused:
            payload = None  # 只是一句话，或者格式不对：记下来，但不当成任何约定
        if state in (TaskState.rejected, TaskState.failed, TaskState.canceled) or isinstance(
            payload, ext.Decline
        ):
            self._remote_quit(task, helper, errand, said, "")
        elif isinstance(payload, ext.Accept) and task.terms is None:
            self._remote_accepted(task, helper, errand, said, payload)
        elif isinstance(payload, ext.Progress) and errand.helper_id == helper.id:
            try:
                self.progress(helper.id, errand.id, payload.stage, spent=payload.spent, said=said)
            except Refused:
                self.log(task, helper, self.student(task.client_id), said, None)  # 顺序不对的进度只记不认
        else:
            self.log(task, helper, self.student(task.client_id), said, None)

    def remote_failed(self, task_id: str, why: str) -> None:
        """联系不上外部豚豚，或者等它太久。没成交的按“不接”处理；已经成交的留给主人按超时撤单。"""
        task = self.task(task_id)
        if not TaskState(task.state).terminal and not task.stage:
            self._remote_quit(task, self.student(task.agent_id), self.errand(task.context_id), None, why)

    def _heard(self, sender: Student, message_id: str) -> bool:
        seen = select(MessageRow.id).where(
            MessageRow.sender_id == sender.id, MessageRow.message_id == message_id
        )
        return self.session.scalar(seen) is not None

    def _remote_accepted(
        self, task: TaskRow, helper: Student, errand: Errand, said: Message, accept: ext.Accept
    ) -> None:
        terms, card = accept.terms, errand.card
        want = {
            "errand_id": errand.id,
            "requester": errand.requester_id,
            "helper": helper.id,
            "item": card["item"],
            "pickup": card["pickup"],
            "handoff": f"{card['dropoff']}一楼大厅",
            "deadline": card["deadline"],
            "goods": card["goods"],
        }
        problem = None
        if terms.sealed().hash != terms.hash:
            problem = "约定的指纹算出来对不上"
        elif any(getattr(terms, name) != value for name, value in want.items()):
            problem = "约定里的单号、双方、东西、地点、时间或代垫上限和任务卡不一样"
        elif terms.fee + terms.goods > ext.MAX_FEE:
            problem = "金额超出上限"
        else:
            try:
                self._vet(
                    helper,
                    accept.consent,
                    errand_id=errand.id,
                    kind="accept",
                    scope={"meet"},
                    amount=terms.fee,
                    subject=terms.hash,
                )
            except Refused as exc:
                problem = str(exc)
        if problem is not None:
            self._remote_quit(task, helper, errand, said, f"对方提出的约定不被采信：{problem}")
            return
        task.terms = terms.model_dump()
        self._reply(task, helper, TaskState.auth_required, accept, "", said=said)
        self._after_replies(errand)

    def _remote_quit(
        self, task: TaskRow, helper: Student, errand: Errand, said: Message | None, why: str
    ) -> None:
        """外部豚豚不接、退出，或者它的话不被采信。成交前：换下一位；成交后：这单作废，积分退回。"""
        agreed = errand.helper_id == helper.id and errand.task_id == task.id
        self._reply(task, helper, TaskState.failed if agreed else TaskState.rejected, None, "", said=said)
        if why:
            task.reasons = [*task.reasons, why]
        if agreed and errand.status in (ErrandStatus.in_progress, ErrandStatus.delivered):
            self._close(errand, ErrandStatus.failed, why or "对方的豚豚中途退出，积分已退回")
        else:
            self._after_replies(errand)

    # ── 记录和读取 ────────────────────────────────────────────────────────

    def _reply(
        self,
        task: TaskRow,
        agent: Student,
        state: TaskState,
        payload: ext.Payload | None,
        meaning: str,
        *,
        said: Message | None = None,
    ) -> None:
        """被请求的豚豚回一句话，并更新任务状态。

        本站的豚豚由我们替它组织语言。外部豚豚的话只能是它自己说的（``said``）：
        它没说，就只更新状态，绝不替它编一句。
        """
        client = self.student(task.client_id)
        if agent.external:
            if said is not None:
                task.status_message_id = self.log(task, agent, client, said, payload).id
        else:
            message = _message(Role.agent, meaning, payload, context_id=task.context_id, task_id=task.id)
            task.status_message_id = self.log(task, agent, client, message, payload).id
        task.state, task.updated_at = state, self.real_clock()
        self.notify(client.id, task.context_id, "message")
        self.notify(agent.id, task.context_id, "message")
        self.notices.append((f"task:{task.id}", {"type": "status", "state": state.value}))

    def open_task(
        self,
        client: Student,
        agent: Student,
        context_id: str,
        message: Message,
        *,
        payload: ext.Payload | None = None,
        dedupe: bool = True,
    ) -> TaskRow:
        """开一个新任务，并记下开启它的那条消息。``dedupe`` 见 ``log``。"""
        task = TaskRow(
            id=str(uuid.uuid4()),
            context_id=context_id,
            client_id=client.id,
            agent_id=agent.id,
            state=TaskState.submitted,
            created_at=self.real_clock(),
            updated_at=self.real_clock(),
        )
        self.session.add(task)
        self.session.flush()
        update = {"task_id": task.id, "context_id": context_id}
        self.log(task, client, agent, message.model_copy(update=update), payload, dedupe=dedupe)
        return task

    def set_state(self, task: TaskRow, state: TaskState, message: Message | None = None) -> None:
        """被请求的一方更新任务状态，可以附一条消息。订阅这个任务的人会收到一条状态更新。"""
        if message is not None:
            row = self.log(task, self.student(task.agent_id), self.student(task.client_id), message, None)
            task.status_message_id = row.id
        task.state, task.updated_at = state, self.real_clock()
        self.notices.append((f"task:{task.id}", {"type": "status", "state": state.value}))

    def add_artifact(
        self, task: TaskRow, artifact: Artifact, *, append: bool = False, last: bool = True
    ) -> None:
        """给任务加一份产出物；``append`` 表示接在同一份产出物已有的内容后面（分块发）。"""
        existing = next((a for a in task.artifacts if a["artifactId"] == artifact.artifact_id), None)
        if append and existing is not None:
            merged = {**existing, "parts": [*existing["parts"], *artifact.wire()["parts"]]}
            task.artifacts = [merged if a is existing else a for a in task.artifacts]
        else:
            task.artifacts = [*task.artifacts, artifact.wire()]
        task.updated_at = self.real_clock()
        event = {"type": "artifact", "artifact": artifact.wire(), "append": append, "lastChunk": last}
        self.notices.append((f"task:{task.id}", event))

    def log(
        self,
        task: TaskRow,
        sender: Student,
        receiver: Student,
        message: Message,
        payload: ext.Payload | None,
        *,
        dedupe: bool = True,
        template: tuple[str, dict[str, str]] | None = None,
    ) -> MessageRow:
        """记下一条消息。本站豚豚说的话此刻还是固定句式，排队等润色；外部豚豚的原话不动，也不交给大模型。

        外部豚豚说的话会显示给本站的主人，所以要过文字检查：带联系方式或太长的，那句话不留，只留载荷。
        同一个发送方发给同一只豚豚的 messageId 不能重复（网络重试靠它认出来）。``dedupe=False`` 用在分不清
        来的是谁的场合（协议自检的匿名来访者）：messageId 照原样留在报文里，只是不拿它去重。
        """
        text = next((p.text for p in message.parts if p.text), "")
        wire = message.wire()
        source = Provenance.rule("外部豚豚发来的原话" if sender.external else "")
        if sender.external and text and not sender.trusted_text:
            try:
                hygiene.clean(text, limit=ext.SAID_MAX)
            except hygiene.Unclean as exc:
                text = ""
                wire = {**wire, "parts": [p for p in wire["parts"] if "text" not in p]}
                source = Provenance.rule(f"对方豚豚说的那句话没有留下：{exc}")
        row = MessageRow(
            created_at=self.real_clock(),
            message_id=message.message_id if dedupe else f"{message.message_id}#{uuid.uuid4().hex[:12]}",
            task_id=task.id,
            context_id=task.context_id,
            sender_id=sender.id,
            receiver_id=receiver.id,
            role=message.role,
            kind=getattr(payload, "type", "text"),
            text=text,
            template=template[0] if template else "",
            slots=template[1] if template else {},
            wire=wire,
            provenance=source.model_dump(),
            persona="" if sender.external else sender.persona,
        )
        self.session.add(row)
        self.session.flush()
        if row.persona:
            self.schedule("phrase", 0, what="message", row=row.id)
        if receiver.external and receiver.id == task.agent_id and receiver.endpoint:
            self.schedule("relay", 0, task=task.id)  # 请的是外部豚豚：提交之后把这条消息送到它的服务器
        return row

    def task_view(self, task: TaskRow, history_length: int | None = None) -> Task:
        """把数据库里的任务拼成 A2A 的 Task。"""
        rows = list(
            self.session.scalars(
                select(MessageRow).where(MessageRow.task_id == task.id).order_by(MessageRow.id)
            )
        )
        status_row = next((r for r in rows if r.id == task.status_message_id), None)
        history = [Message.model_validate(r.wire) for r in rows]
        if history_length is not None:
            history = history[len(history) - history_length :] if history_length else []
        return Task(
            id=task.id,
            context_id=task.context_id,
            status=TaskStatus(
                state=TaskState(task.state),
                timestamp=task.updated_at,
                message=Message.model_validate(status_row.wire) if status_row else None,
            ),
            artifacts=[Artifact.model_validate(a) for a in task.artifacts] or None,
            history=history or None,
            metadata={"round": task.round, "stage": task.stage} if task.stage else {"round": task.round},
        )

    def reputations(self) -> dict[str, tuple[float | None, int]]:
        """每位同学的（平均星级，评价人数）。两条防刷的规矩：同一个人给同一个人打多少次都只算一票；
        外部豚豚要在本站办成过两单，它打的分才开始算（刚注册的小号刷不动别人的口碑）。
        """
        done = dict(
            self.session.execute(
                select(Errand.requester_id, func.count())
                .where(Errand.status == ErrandStatus.completed)
                .group_by(Errand.requester_id)
            ).all()
        )
        external = set(self.session.scalars(select(Student.id).where(Student.external)))
        votes: dict[str, dict[str, list[int]]] = {}
        for row in self.session.scalars(select(RatingRow)):
            if row.from_id in external and done.get(row.from_id, 0) < 2:
                continue
            votes.setdefault(row.to_id, {}).setdefault(row.from_id, []).append(row.stars)
        result: dict[str, tuple[float | None, int]] = {}
        for to_id, by_rater in votes.items():
            per_rater = [sum(stars) / len(stars) for stars in by_rater.values()]
            result[to_id] = (round(sum(per_rater) / len(per_rater), 1), len(per_rater))
        return result

    def reputation(self, student_id: str) -> tuple[float | None, int]:
        return self.reputations().get(student_id, (None, 0))


def _fill(template: str, slots: dict[str, str] | None) -> str:
    """把句子里的“空”填上原文。"""
    for slot, value in (slots or {}).items():
        template = template.replace(slot, value)
    return template


def _message(
    role: Role, text: str, payload: ext.Payload | None, *, context_id: str, task_id: str | None = None
) -> Message:
    """一条消息 = 一句给人看的话 + 一份给程序看的载荷。"""
    parts = [Part(text=text)]
    if payload is not None:
        parts.append(
            Part(
                data=payload.model_dump(by_alias=True, mode="json"),
                media_type=JSON,
                metadata={"extension": ext.EXTENSION_URI},
            )
        )
    return Message(
        message_id=str(uuid.uuid4()),
        role=role,
        parts=parts,
        context_id=context_id,
        task_id=task_id,
        extensions=[ext.EXTENSION_URI],
    )


def _payload(message: Message) -> ext.AnyPayload:
    data = [p.data for p in message.parts if p.data is not None]
    if len(data) != 1:
        raise Refused("每条消息要有且只有一个 data 部分（互助单载荷）", status=400, reason="INVALID_ARGUMENT")
    try:
        return ext.PAYLOAD.validate_python(data[0])
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise Refused(
            f"载荷不符合互助单扩展的格式：{where} {first['msg']}", status=400, reason="INVALID_ARGUMENT"
        ) from exc


def wire_payload(wire: dict[str, Any]) -> dict[str, Any]:
    """一条存下来的消息里的载荷（没有就是空字典）。"""
    for part in wire.get("parts", []):
        if isinstance(part.get("data"), dict):
            return cast("dict[str, Any]", part["data"])
    return {}
