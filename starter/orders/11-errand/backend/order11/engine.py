"""一张互助单从头到尾怎么走。所有“能不能”“该不该”都在这个文件里，由代码决定。

两只豚豚各管各的主人：
- 发起方的豚豚（client）：把任务卡发给候选人的豚豚，收到回复后决定下一步，需要主人拿主意时建一条待办；
- 被请求的豚豚（agent）：按主人预设的规则先筛，过了才问主人，主人答应了才回“接”。

它们之间只通过 A2A 消息往来（``receive`` 就是协议入口，HTTP 进来的外部豚豚和本站的豚豚走同一个函数）。
涉及花钱、见面的每一步，都必须有一条主人回答过并签了名的待办（Ask）作凭据，否则消息发不出去。

大模型不在这条路上：这里每句话先用固定句式写下“要表达的意思”，状态立刻往下走；
之后由 ``phrase`` 在后台按豚豚的性格润色（数字对不上就弃用），所以大模型慢或出错都不影响成交和记账。
"""

from __future__ import annotations

import json
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from order11 import agent as llm_agent
from order11 import errand as ext
from order11 import mandate, matching
from order11.a2a import JSON, Artifact, Message, Part, Role, Task, TaskState, TaskStatus
from order11.models import (
    Ask,
    AskKind,
    Errand,
    ErrandStatus,
    Ledger,
    MessageRow,
    RatingRow,
    Student,
    TaskRow,
)
from order11.schemas import AskAnswer, Card
from order11.world import PICKUPS, PLACES
from saigkit.db import utcnow
from saigkit.llm import LLM, Provenance

CAMPUS_TZ = ZoneInfo("Asia/Shanghai")
STAGES = {"picked_up": "东西取到了", "on_the_way": "在路上了", "delivered": "送到了"}
OVERDUE_GRACE = 15  # 过了约定时间这么多分钟还没送到，发起方可以撤单拿回积分
OPEN = (ErrandStatus.awaiting_owner, ErrandStatus.dispatching, ErrandStatus.negotiating)


class Refused(Exception):
    """这一步不允许。``status`` 是 HTTP 状态码，``reason`` 是 A2A 错误里的机器可读原因。"""

    def __init__(self, message: str, *, status: int = 409, reason: str = "FAILED_PRECONDITION") -> None:
        super().__init__(message)
        self.status = status
        self.reason = reason


def _nobody_online(_student_id: str) -> bool:
    return False


@dataclass(frozen=True)
class Outgoing:
    """要送给一只外部豚豚的东西。"""

    endpoint: str
    token: str  # 本站发给它的令牌。带上它，对方就能认出这个请求确实来自本站
    remote_id: str  # 这个任务在对方那边的编号；还没送过就是空的
    messages: list[tuple[int, dict[str, Any]]]  # （本站的消息序号，A2A 报文）
    waiting: bool  # 还在等对方回话（要不要接、进度如何）


@dataclass
class Engine:
    """一次请求（或一次后台处理）里用的引擎：带着数据库会话，攒下提交之后要做的事。"""

    session: Session
    is_online: Callable[[str], bool] = _nobody_online
    clock: Callable[[], datetime] = utcnow
    notices: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # 要推送给页面的通知
    timeouts: list[int] = field(default_factory=list)  # 新建的、要等真人回答的待办
    unphrased: list[tuple[str, int]] = field(default_factory=list)  # 等着润色的话：("message"|"ask", 编号)
    legwork: list[str] = field(default_factory=list)  # 成交了、接单人是模拟主人的单：后台替他走完进度
    outbound: list[str] = field(default_factory=list)  # 有消息要送给外部豚豚的任务（它们在别人的服务器上）
    # 要通知外部豚豚撤回的请求：（接口地址，令牌，对方的任务号）
    recalls: list[tuple[str, str, str]] = field(default_factory=list)
    think: list[int] = field(default_factory=list)  # 模拟主人要“想一会儿”再回答的待办
    yielded: list[int] = field(default_factory=list)  # 模拟主人先让一让真人、晚点再回答的待办
    later: list[tuple[float, Callable[[Engine], None]]] = field(default_factory=list)  # 过几秒再做的事
    defer_simulated: bool = False  # True：模拟主人过几秒再回答（真实运行）；False：当场回答（测试、仿真）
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

    def move(self, student: Student, errand_id: str, kind: str, amount: int) -> None:
        """记一笔积分流水。余额不够直接拒绝，不会出现负数。"""
        if student.points + amount < 0:
            raise Refused(f"{student.name}的积分不够（现有 {student.points}，需要 {-amount}）", status=422)
        student.points += amount
        self.session.add(
            Ledger(
                errand_id=errand_id, student_id=student.id, kind=kind, amount=amount, balance=student.points
            )
        )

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
        simulate: bool = True,
    ) -> Ask:
        """豚豚有事要问主人。主人在线就等他；没人登录的虚构同学由“模拟主人”按他的习惯回答。"""
        row = Ask(
            student_id=student.id,
            errand_id=errand.id,
            task_id=task.id if task else None,
            kind=kind,
            scope=scope,
            prompt=meaning,
            payload=payload or {},
            persona=student.persona,
            provenance=Provenance.rule().model_dump(),
        )
        self.session.add(row)
        self.session.flush()
        self.unphrased.append(("ask", row.id))
        self.notify(student.id, errand.id, "ask")
        if self.is_online(student.id):
            self.timeouts.append(row.id)
        elif simulate and not student.external:
            if self.defer_simulated:
                self.think.append(row.id)
            else:
                self.simulate(row.id)
        return row

    def simulate(self, ask_id: int, *, patient: bool = True) -> None:
        """模拟主人回答一条待办。等他“想”的这几秒里待办已经作废，或者真人上线接手了，就不替他答。

        同一单里还有在线的真人没回答时，模拟主人先让一让（``patient``）：真人在看卡片，
        不该被一个三秒钟就点头的模拟主人抢走。让过一次就不再让。
        """
        ask = self.session.get(Ask, ask_id)
        if ask is None or ask.answer is not None or self.is_online(ask.student_id):
            return
        if patient and ask.kind == "accept_offer" and self._humans_deciding(ask):
            self.yielded.append(ask_id)
            return
        self.answer(ask_id, _simulated_answer(ask, self.student(ask.student_id), self.now()), by="simulated")

    def _humans_deciding(self, ask: Ask) -> bool:
        """同一单里，有没有在线的真人还没回答要不要接。"""
        others = self.session.scalars(
            select(Ask).where(
                Ask.errand_id == ask.errand_id, Ask.kind == "accept_offer", Ask.answer.is_(None)
            )
        )
        return any(other.id != ask.id and self.is_online(other.student_id) for other in others)

    def _agreed(self, ask: Ask, errand: Errand, answer: AskAnswer) -> tuple[int, str]:
        """主人这次点头，同意的是多少钱、哪样东西（指纹）。授权书签的就是这两样。"""
        if ask.kind == AskKind.confirm_card:
            card = answer.card.model_dump() if answer.card else errand.card
            return card["fee"], mandate.fingerprint(card)
        if ask.kind == AskKind.accept_offer:
            terms = _terms_from(ext.Offer.model_validate(ask.payload["offer"]), answer)
            return terms.fee, terms.hash
        terms = ext.Terms.model_validate(ask.payload["terms"])
        return terms.fee, terms.hash

    def challenge(self, ask_id: int, answer: AskAnswer) -> str:
        """主人要同意时，手机先来拿这段原文，在本机签名后连同回答一起交回。"""
        ask = self.session.get(Ask, ask_id)
        if ask is None or ask.answer is not None:
            raise Refused("这条待办不存在或已经回答过了", status=404, reason="NOT_FOUND")
        return self._mandate_body(ask, self.errand(ask.errand_id), answer)

    def _mandate_body(self, ask: Ask, errand: Errand, answer: AskAnswer) -> str:
        fee, subject = self._agreed(ask, errand, answer)
        return mandate.body(
            owner=ask.student_id,
            ask_id=ask.id,
            errand_id=errand.id,
            kind=ask.kind,
            scope=ask.scope,
            decision=answer.decision,
            fee=fee,
            subject=subject,
            at=self.clock(),
        )

    def _sign_off(self, ask: Ask, errand: Errand, answer: AskAnswer, by: str) -> dict[str, Any]:
        """生成这次点头的授权书。主人登记过手机公钥的，必须是手机签的；否则由本站代管的钥匙代签并如实标注。"""
        owner = self.student(ask.student_id)
        expected = self._mandate_body(ask, errand, answer)
        if by == "human" and owner.device_jwk:
            ok = (
                answer.signature
                and mandate.same_except_time(answer.signing_input, expected, self.clock())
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
            custody, signing_input = "custodial", expected
            signature, jwk = (
                mandate.sign(owner.custodial_key, expected),
                mandate.public_jwk(owner.custodial_key),
            )
        return ext.OwnerConsent(
            owner=owner.id,
            scope=cast("list[ext.Scope]", ask.scope),
            ask_id=ask.id,
            custody=cast("ext.Custody", custody),
            signing_input=signing_input,
            signature=signature,
            jwk=jwk,
        ).model_dump()

    def consent(self, ask: Ask) -> ext.OwnerConsent:
        """取出一条待办的授权书。主人没同意过就拿不到，消息也就发不出去。"""
        stored = (ask.answer or {}).get("mandate")
        if stored is None:
            raise Refused("主人还没有同意，这条消息不能发")
        return ext.OwnerConsent.model_validate(stored)

    def _vet(self, client: Student, consent: ext.OwnerConsent, fee: int, subject: str) -> None:
        """检查外部豚豚带来的授权书。有签名就必须验得过、内容对得上；没有签名只能如实标成 declared。"""
        if not client.external:
            return
        if consent.owner != client.id:
            raise Refused("授权书上的主人不是你", status=403, reason="MANDATE_INVALID")
        if not consent.signature:
            if consent.custody != "declared":
                raise Refused("没有签名的授权只能标 declared", status=400, reason="MANDATE_INVALID")
            return
        try:
            signed = json.loads(consent.signing_input)
        except ValueError:
            signed = {}
        ok = (
            client.device_jwk is not None
            and consent.jwk == client.device_jwk
            and mandate.verify(client.device_jwk, consent.signing_input, consent.signature)
            and isinstance(signed, dict)
            and (signed.get("owner"), signed.get("fee"), signed.get("subject")) == (client.id, fee, subject)
        )
        if not ok:
            raise Refused(
                "授权书的签名验不过，或者签的金额、指纹和这条消息对不上",
                status=403,
                reason="MANDATE_INVALID",
            )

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
        ask.answer, ask.answered_by, ask.answered_at = record, by, self.clock()
        self.session.flush()
        if ask.kind == AskKind.confirm_card:
            self._card_confirmed(errand, ask, answer)
        elif ask.kind == AskKind.accept_offer:
            self._offer_answered(errand, ask, answer, by)
        elif ask.kind == AskKind.confirm_terms:
            self._terms_confirmed(errand, ask, answer)
        elif ask.kind == AskKind.confirm_delivery:
            self._delivery_confirmed(errand, ask, answer)
        elif approving and answer.stars:
            self._rate(errand.id, ask.student_id, ask.payload["to"], answer.stars, answer.comment)
        self.notify(ask.student_id, errand.id, "ask")
        self.notify(errand.requester_id, errand.id, "errand")
        return ask

    def expire(self, ask_id: int) -> None:
        """真人主人太久没回：按“不接 / 不同意”处理，让这一单继续往下走。确认收货和打分不过期。"""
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
                self.clock(),
            )
            self.notify(pending.student_id, pending.errand_id, "ask")

    # ── 发起方：一句话 → 任务卡 → 主人确认 → 一轮一轮地问 ─────────────────────

    def create_errand(self, requester_id: str, text: str, llm: LLM) -> Errand:
        """主人说了一句话：大模型整理成任务卡，然后走 ``open_errand``。"""
        owner = self.student(requester_id)
        card, guessed, provenance = llm_agent.parse_card(llm, owner, text, self.now())
        return self.open_errand(owner, card, text=text, guessed=guessed, provenance=provenance)

    def open_errand(
        self, owner: Student, card: Card, *, text: str, guessed: list[str], provenance: Provenance
    ) -> Errand:
        errand = Errand(
            id=f"E{secrets.token_hex(4)}",
            requester_id=owner.id,
            raw_text=text,
            card=card.model_dump(),
            guessed=guessed,
            provenance=provenance.model_dump(),
        )
        self.session.add(errand)
        self.session.flush()
        meaning = (
            f"我把你的话整理成了任务卡：从{card.pickup}带{card.item}到{card.dropoff}，{card.deadline}前，"
            f"跑腿费 {card.fee} 分。要冻结这 {card.fee} 分并且同意当面交接，我才去找人，可以吗"
        )
        self.ask(owner, errand, AskKind.confirm_card, meaning, scope=["spend", "meet"], simulate=False)
        return errand

    def _card_confirmed(self, errand: Errand, ask: Ask, answer: AskAnswer) -> None:
        owner = self.student(errand.requester_id)
        if answer.decision != "approve":
            self._close(errand, ErrandStatus.cancelled, "主人没有同意发出去")
            return
        if answer.card is not None:
            if answer.card.pickup not in PICKUPS or answer.card.dropoff not in PLACES:
                raise Refused("取的地点和送的地点要从校园地点里选", status=422, reason="INVALID_ARGUMENT")
            errand.card, errand.guessed = answer.card.model_dump(), []
        self.move(owner, errand.id, "freeze", -errand.card["fee"])
        errand.frozen = errand.card["fee"]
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

    def _next_round(self, errand: Errand) -> None:
        """再问一轮：挑还没问过的前三位。没人可问或轮数用完就收场，把积分退回去。"""
        offer = self._offer(errand)
        asked = set(self.session.scalars(select(TaskRow.agent_id).where(TaskRow.context_id == errand.id)))
        students = list(self.session.scalars(select(Student)))
        stars = {s.id: self.reputation(s.id)[0] for s in students}
        ranked = matching.rank(
            students, offer, self.now(), exclude=asked | {errand.requester_id}, stars=stars
        )
        if errand.round >= matching.MAX_ROUNDS or not ranked:
            self._close(errand, ErrandStatus.failed, f"问了 {len(asked)} 位同学，这会儿没人能接")
            return
        errand.round += 1
        me = self.student(errand.requester_id)
        meaning = (
            f"你好，我主人{me.name}想请人从{offer.pickup}带{offer.item}到{offer.dropoff}，"
            f"{offer.deadline}前送到，跑腿费 {offer.fee} 分，你主人方便吗"
        )
        self._fanning_out = True  # 这一轮的几位都问到了，再统一看回复
        try:
            for candidate in ranked[: matching.ROUND_SIZE]:
                message = _message(Role.user, meaning, offer, context_id=errand.id)
                self.receive(
                    client=me,
                    agent=candidate.student,
                    message=message,
                    reasons=candidate.reasons,
                    round_=errand.round,
                )
        finally:
            self._fanning_out = False
        self._after_replies(errand)

    def _after_replies(self, errand: Errand) -> None:
        """发起方的豚豚看一眼这一轮的回复：有人愿意接就去问主人；全都回绝了就再问一轮。"""
        if errand.status != ErrandStatus.dispatching or self._fanning_out:
            return
        if self.student(errand.requester_id).external:
            return  # 外部豚豚自己看任务状态、自己决定确认哪一个
        tasks = list(self.session.scalars(select(TaskRow).where(TaskRow.context_id == errand.id)))
        accepted = [t for t in tasks if t.terms is not None and t.state == TaskState.input_required]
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
        extra = max(terms.fee - errand.frozen, 0)
        money = f"对方想要 {terms.fee} 分，比你出的多 {extra} 分" if extra else f"跑腿费 {terms.fee} 分"
        meaning = (
            f"{helper.name}愿意接，{money}，{terms.deadline}前在{terms.handoff}交接。确认就按这一版约定办"
        )
        self.ask(
            owner,
            errand,
            AskKind.confirm_terms,
            meaning,
            scope=["spend", "meet"],
            task=task,
            payload={"terms": terms.model_dump(), "helper": helper.id, "extra": extra},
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
        if terms.fee > errand.frozen:  # 对方还了价：差额也要冻结，主人刚刚确认过
            self.move(owner, errand.id, "freeze", errand.frozen - terms.fee)
            errand.frozen = terms.fee
        payload = ext.Confirm(terms_version=terms.version, terms_hash=terms.hash, consent=self.consent(ask))
        meaning = f"我主人确认了：{terms.fee} 分，{terms.deadline}前在{terms.handoff}交接，麻烦你主人了"
        self.receive(
            client=owner,
            agent=helper,
            message=_message(Role.user, meaning, payload, context_id=errand.id, task_id=task.id),
        )

    def _delivery_confirmed(self, errand: Errand, ask: Ask, answer: AskAnswer) -> None:
        task = self.task(errand.task_id)
        owner, helper = self.student(errand.requester_id), self.student(task.agent_id)
        if answer.decision != "approve":
            # 主人说还没收到：积分继续冻结，不放款也不退；留一条新的待办，等东西真到了再点
            meaning = f"好的，{errand.frozen} 分先不放。等东西真的到手了，再来点确认收货"
            self.ask(
                owner,
                errand,
                AskKind.confirm_delivery,
                meaning,
                scope=["spend"],
                task=task,
                payload=ask.payload,
                simulate=False,
            )
            return
        terms = ext.Terms.model_validate(errand.terms)
        payload = ext.Receipt(terms_hash=terms.hash, consent=self.consent(ask))
        meaning = f"东西收到了，{terms.fee} 分跑腿费已经转给你主人，谢谢"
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
        if errand.frozen:
            self.move(owner, errand.id, "refund", errand.frozen)
            errand.frozen = 0
        errand.status, errand.closed_reason = status, reason
        self.notify(owner.id, errand.id, "errand")

    def cancel_errand(self, requester_id: str, errand_id: str) -> Errand:
        """发起方主人撤单。成交前随时可以；成交后只有对方超时没送到才行。积分原路退回。"""
        errand = self.errand(errand_id)
        if errand.requester_id != requester_id:
            raise Refused("没有这张互助单", status=404, reason="NOT_FOUND")
        if errand.status in OPEN:
            self._close(errand, ErrandStatus.cancelled, "主人撤回了这一单")
        elif errand.status == ErrandStatus.in_progress and errand.terms is not None:
            hour, minute = map(int, errand.terms["deadline"].split(":"))
            now = self.now()
            late = (now.hour * 60 + now.minute) - (hour * 60 + minute)
            if late < OVERDUE_GRACE:
                raise Refused(f"对方正在办。过了约定时间 {OVERDUE_GRACE} 分钟还没送到，才可以撤单退积分")
            task = self.task(errand.task_id)
            helper = self.student(task.agent_id)
            self._reply(
                task, helper, TaskState.failed, None, "超过约定时间没有送到，这单作废，积分退回给你主人"
            )
            self._close(errand, ErrandStatus.failed, f"超过约定时间 {late} 分钟没有送到")
            self.notify(helper.id, errand.id, "errand")
        else:
            raise Refused("这一单现在不能撤")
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
    ) -> TaskRow:
        """``agent`` 的豚豚收到 ``client`` 的豚豚发来的一条消息。返回这条消息所属的任务。"""
        payload = _payload(message)
        if message.role != Role.user:
            raise Refused("发给豚豚的消息 role 必须是 ROLE_USER", status=400, reason="INVALID_ARGUMENT")
        duplicate = self.session.scalar(
            select(MessageRow).where(
                MessageRow.sender_id == client.id, MessageRow.message_id == message.message_id
            )
        )
        if duplicate is not None:  # 网络重试发了两次：不重复办，直接返回原来的任务
            return self.task(duplicate.task_id)
        if isinstance(payload, ext.Offer):
            if message.task_id:
                raise Refused(
                    "errand.offer 用来开启新任务，不能带 taskId", status=400, reason="INVALID_ARGUMENT"
                )
            return self._on_offer(client, agent, message, payload, reasons or [], round_)
        task = self.task(message.task_id)
        if task.agent_id != agent.id or task.client_id != client.id:
            raise Refused("没有这个任务", status=404, reason="TASK_NOT_FOUND")
        if TaskState(task.state).terminal:
            if isinstance(payload, ext.Rating) and task.state == TaskState.completed:
                self.log(task, client, agent, message, payload)
                self._rate(task.context_id, client.id, agent.id, payload.stars, payload.comment)
                return task
            raise Refused("这个任务已经结束了，不能再发消息", reason="UNSUPPORTED_OPERATION")
        if isinstance(payload, ext.Confirm):
            return self._on_confirm(client, agent, task, message, payload)
        if isinstance(payload, ext.Receipt):
            return self._on_receipt(client, agent, task, message, payload)
        raise Refused(f"发起方现在不能发 {payload.type}", status=400, reason="INVALID_ARGUMENT")

    def _on_offer(
        self,
        client: Student,
        agent: Student,
        message: Message,
        offer: ext.Offer,
        reasons: list[str],
        round_: int,
    ) -> TaskRow:
        if client.id == agent.id:
            raise Refused("不能给自己发单", status=400, reason="INVALID_ARGUMENT")
        card = offer.model_dump(include={"item", "pickup", "dropoff", "deadline", "fee", "note"})
        errand = self.session.get(Errand, offer.errand_id)
        if errand is None:  # 外部豚豚发来的新单：替它建档，并先把它的跑腿费冻结住
            if not client.external:
                raise Refused("没有这张互助单", status=404, reason="NOT_FOUND")
            if offer.pickup not in PICKUPS or offer.dropoff not in PLACES or offer.fee < 1:
                raise Refused(
                    f"取的地点只能是 {'、'.join(PICKUPS)}，送的地点要是校园里的楼，跑腿费至少 1 分",
                    status=400,
                    reason="INVALID_ARGUMENT",
                )
            self._vet(client, offer.consent, offer.fee, mandate.fingerprint(card))
            errand = Errand(
                id=offer.errand_id,
                requester_id=client.id,
                raw_text="（外部豚豚通过 A2A 发来）",
                card=card,
                provenance=Provenance.rule("外部豚豚发来的任务卡").model_dump(),
                status=ErrandStatus.dispatching,
                round=1,
            )
            self.session.add(errand)
            self.session.flush()
            self.move(client, errand.id, "freeze", -offer.fee)
            errand.frozen = offer.fee
        elif errand.requester_id != client.id:
            raise Refused("这张互助单不是你发起的", status=403, reason="PERMISSION_DENIED")
        elif errand.status not in OPEN:
            raise Refused("这张互助单已经成交或结束了")
        elif errand.card != card:
            raise Refused("同一张互助单发给不同人的内容必须一样", status=400, reason="INVALID_ARGUMENT")
        already = self.session.scalar(
            select(TaskRow.id).where(TaskRow.context_id == errand.id, TaskRow.agent_id == agent.id)
        )
        if already is not None:
            raise Refused("这张互助单已经问过这位同学了")

        task = TaskRow(
            id=str(uuid.uuid4()),
            context_id=errand.id,
            client_id=client.id,
            agent_id=agent.id,
            state=TaskState.submitted,
            round=round_,
            reasons=reasons,
        )
        self.session.add(task)
        self.session.flush()
        self.log(task, client, agent, message.model_copy(update={"task_id": task.id}), offer)
        if agent.external:  # 对方的豚豚在别人的服务器上：规则筛选和问主人都是它自己的事
            return task

        if matching.rule_check(agent, offer, self.now()) is not None:
            # 只说“规则不允许”，不把主人的底线告诉对方
            self._reply(
                task, agent, TaskState.rejected, ext.Decline(reason="rule"), "我主人这会儿接不了这类单，抱歉"
            )
            return task
        self._reply(task, agent, TaskState.input_required, ext.Asking(), "规则上可以，我去问问主人，稍等")
        detour = matching.route_minutes(agent, offer)
        meaning = (
            f"{offer.requester}想请你从{offer.pickup}带{offer.item}到{offer.dropoff}，{offer.deadline}前，"
            f"来回大约 {detour} 分钟，跑腿费 {offer.fee} 分。接的话需要你去{offer.dropoff}当面交接"
        )
        self.ask(
            agent,
            errand,
            AskKind.accept_offer,
            meaning,
            scope=["meet"],
            task=task,
            payload={"offer": offer.model_dump(), "detour": detour},
        )
        return task

    def _offer_answered(self, errand: Errand, ask: Ask, answer: AskAnswer, by: str) -> None:
        task = self.task(ask.task_id)
        helper = self.student(task.agent_id)
        offer = ext.Offer.model_validate(ask.payload["offer"])
        if answer.decision == "decline":
            reason: ext.DeclineReason = "timeout" if by == "timeout" else "owner"
            said = "我主人一直没回，先不耽误你了" if by == "timeout" else "问过主人了，他这会儿不方便，抱歉"
            self._reply(task, helper, TaskState.rejected, ext.Decline(reason=reason), said)
        elif matching.minutes_left(offer, self.now()) < ask.payload["detour"]:
            self._reply(
                task,
                helper,
                TaskState.rejected,
                ext.Decline(reason="rule"),
                "主人回得晚了，现在去已经赶不上，抱歉",
            )
        else:
            terms = _terms_from(offer, answer)
            task.terms = terms.model_dump()
            price = f"不过想要 {terms.fee} 分" if terms.fee != offer.fee else f"{terms.fee} 分可以"
            said = f"我主人愿意接，{price}，{terms.deadline}前在{terms.handoff}交接，等你主人确认"
            self._reply(
                task,
                helper,
                TaskState.input_required,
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
        self._vet(client, confirm.consent, terms.fee, terms.hash)
        if terms.fee > errand.frozen:  # 只会发生在外部发起方：本站发起方在主人确认时已经补冻结
            self.move(client, errand.id, "freeze", errand.frozen - terms.fee)
            errand.frozen = terms.fee
        self.log(task, client, agent, message, confirm)
        errand.helper_id, errand.task_id, errand.terms = agent.id, task.id, terms.model_dump()
        errand.status = ErrandStatus.in_progress
        task.stage = "agreed"
        for other in self.session.scalars(select(TaskRow).where(TaskRow.context_id == errand.id)):
            if other.id != task.id and not TaskState(other.state).terminal:
                self.cancel(client=client, task=other, detail="已经有同学接了")
        self._reply(task, agent, TaskState.working, None, "约好了，我主人这就去办")
        if not agent.external and not self.is_online(agent.id):
            self.legwork.append(errand.id)
        self.notify(agent.id, errand.id, "errand")
        self.notify(client.id, errand.id, "errand")
        return task

    def progress(self, helper_id: str, errand_id: str, stage: str, *, said: Message | None = None) -> None:
        """接单的主人点了“取到了 / 在路上 / 送到了”。只能按顺序往前走。``said``：外部豚豚报进度的原话。"""
        errand = self.errand(errand_id)
        if errand.helper_id != helper_id or errand.status != ErrandStatus.in_progress:
            raise Refused("这一单现在不能更新进度")
        task = self.task(errand.task_id)
        order = ["agreed", *STAGES]
        if stage not in STAGES or order.index(stage) != order.index(task.stage) + 1:
            raise Refused(f"要先“{STAGES[order[order.index(task.stage) + 1]]}”")
        helper, owner = self.student(helper_id), self.student(errand.requester_id)
        task.stage = stage
        payload = ext.Progress(stage=cast("ext.Stage", stage))
        self.notify(owner.id, errand.id, "errand")
        if stage != "delivered":
            self._reply(task, helper, TaskState.working, payload, f"我主人说：{STAGES[stage]}", said=said)
            return
        errand.status = ErrandStatus.delivered
        self._reply(
            task, helper, TaskState.input_required, payload, "我主人说送到了，请你主人确认收货", said=said
        )
        if not owner.external:
            meaning = f"{helper.name}说东西送到了。确认收到的话，冻结的 {errand.frozen} 分就转给对方"
            self.ask(
                owner,
                errand,
                AskKind.confirm_delivery,
                meaning,
                scope=["spend"],
                task=task,
                payload={"terms": errand.terms},
            )

    def _on_receipt(
        self, client: Student, agent: Student, task: TaskRow, message: Message, receipt: ext.Receipt
    ) -> TaskRow:
        errand = self.errand(task.context_id)
        if errand.status != ErrandStatus.delivered or errand.terms is None:
            raise Refused("对方还没有说送到，不能确认收货")
        terms = ext.Terms.model_validate(errand.terms)
        if receipt.terms_hash != terms.hash:
            raise Refused("确认收货里的约定指纹对不上", reason="TERMS_MISMATCH")
        self._vet(client, receipt.consent, terms.fee, terms.hash)
        self.log(task, client, agent, message, receipt)
        self.move(agent, errand.id, "income", terms.fee)
        errand.frozen -= terms.fee
        if errand.frozen:  # 成交价比冻结的少：多的退回
            self.move(client, errand.id, "refund", errand.frozen)
            errand.frozen = 0
        errand.status = ErrandStatus.completed
        self._void_asks(Ask.errand_id == errand.id, Ask.kind == AskKind.confirm_delivery)
        self.add_artifact(task, self._receipt_artifact(task, errand, terms))
        self._reply(task, agent, TaskState.completed, None, f"收到 {terms.fee} 分，谢谢，合作愉快")
        for who, other in ((client, agent), (agent, client)):
            if not who.external:
                self.ask(
                    who,
                    errand,
                    AskKind.rate,
                    f"这一单办完了，给{other.name}打个分吧",
                    scope=[],
                    task=task,
                    payload={"to": other.id},
                )
        self.notify(client.id, errand.id, "errand")
        self.notify(agent.id, errand.id, "errand")
        return task

    def _receipt_artifact(self, task: TaskRow, errand: Errand, terms: ext.Terms) -> Artifact:
        """完成回执：最终约定、结算结果，和这一单里每一次主人点头的授权书。拿着它可以离线验证整单。"""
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
        data = {
            "errandId": errand.id,
            "terms": terms.model_dump(by_alias=True),
            "paid": terms.fee,
            "from": errand.requester_id,
            "to": task.agent_id,
            "mandates": mandates,
        }
        return Artifact(
            artifact_id="receipt",
            name="完成回执",
            description="最终约定、结算结果和四份主人授权书，可用 tools/verify_receipt.py 离线验证",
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

    def cancel(self, *, client: Student, task: TaskRow, detail: str = "", force: bool = False) -> TaskRow:
        """发起方撤回一个还没成交的询问。已经约定好、对方在办的单不能单方面撤。"""
        if task.client_id != client.id:
            raise Refused("没有这个任务", status=404, reason="TASK_NOT_FOUND")
        if TaskState(task.state).terminal or (task.stage and not force):
            raise Refused("这个任务已经成交或结束，不能撤回", reason="TASK_NOT_CANCELABLE")
        helper = self.student(task.agent_id)
        payload = ext.Decline(reason="taken", detail=detail) if detail else None
        self._reply(task, helper, TaskState.canceled, payload, "好的，这单我就不跟了")
        if helper.external and task.remote_id:
            self.recalls.append((helper.endpoint, helper.token or "", task.remote_id))
        self._void_asks(Ask.task_id == task.id)
        errand = self.errand(task.context_id)
        if errand.task_id == task.id and errand.status == ErrandStatus.negotiating:
            errand.status, errand.task_id = ErrandStatus.dispatching, None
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
            token=helper.token or "",
            remote_id=task.remote_id,
            messages=[(row.id, row.wire) for row in rows],
            waiting=TaskState(task.state) in (TaskState.submitted, TaskState.working),
        )

    def remote_update(self, task_id: str, remote: Task, relayed: int = 0) -> None:
        """外部豚豚那边的任务有了新情况（发完消息的回复，或者去查到的）：照它说的更新我方的记录。

        对方说的每一样都要过和本站豚豚一样的检查：约定要在上限之内、指纹要对，带签名的授权书要验得过。
        对不上的不采信，按“不接”处理，不会让一单卡住。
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
                self.progress(helper.id, errand.id, payload.stage, said=said)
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
        return (
            self.session.scalar(
                select(MessageRow.id).where(
                    MessageRow.sender_id == sender.id, MessageRow.message_id == message_id
                )
            )
            is not None
        )

    def _remote_accepted(
        self, task: TaskRow, helper: Student, errand: Errand, said: Message, accept: ext.Accept
    ) -> None:
        terms, card = accept.terms, errand.card
        problem = None
        if terms.sealed().hash != terms.hash:
            problem = "约定的指纹算出来对不上"
        elif (terms.item, terms.pickup) != (card["item"], card["pickup"]) or card[
            "dropoff"
        ] not in terms.handoff:
            problem = "约定里的东西或地点和任务卡不一样"
        elif not 1 <= terms.fee <= ext.MAX_FEE:
            problem = "跑腿费超出范围"
        else:
            try:
                self._vet(helper, accept.consent, terms.fee, terms.hash)
            except Refused as exc:
                problem = str(exc)
        if problem is not None:
            self._remote_quit(task, helper, errand, said, f"对方提出的约定不被采信：{problem}")
            return
        task.terms = terms.model_dump()
        self._reply(task, helper, TaskState.input_required, accept, "", said=said)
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
        task.state, task.updated_at = state, self.clock()
        self.notify(client.id, task.context_id, "message")
        self.notify(agent.id, task.context_id, "message")
        self.notices.append((f"task:{task.id}", {"type": "status", "state": state.value}))

    def open_task(
        self, client: Student, agent: Student, context_id: str, message: Message, *, dedupe: bool = True
    ) -> TaskRow:
        """开一个新任务，并记下开启它的那条消息。``dedupe`` 见 ``log``。"""
        task = TaskRow(
            id=str(uuid.uuid4()),
            context_id=context_id,
            client_id=client.id,
            agent_id=agent.id,
            state=TaskState.submitted,
        )
        self.session.add(task)
        self.session.flush()
        update = {"task_id": task.id, "context_id": context_id}
        self.log(task, client, agent, message.model_copy(update=update), None, dedupe=dedupe)
        return task

    def set_state(self, task: TaskRow, state: TaskState, message: Message | None = None) -> None:
        """被请求的一方更新任务状态，可以附一条消息。订阅这个任务的人会收到一条状态更新。"""
        if message is not None:
            row = self.log(task, self.student(task.agent_id), self.student(task.client_id), message, None)
            task.status_message_id = row.id
        task.state, task.updated_at = state, self.clock()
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
        task.updated_at = self.clock()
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
    ) -> MessageRow:
        """记下一条消息。本站豚豚说的话此刻还是固定句式，排队等润色；外部豚豚的原话不动。

        同一个发送方的 messageId 不能重复（网络重试靠它认出来）。``dedupe=False`` 用在分不清
        来的是谁的场合（协议自检的匿名来访者）：messageId 照原样留在报文里，只是不拿它去重。
        """
        text = next((p.text for p in message.parts if p.text), "")
        source = Provenance.rule("外部豚豚发来的原话" if sender.external else "")
        row = MessageRow(
            message_id=message.message_id if dedupe else f"{message.message_id}#{uuid.uuid4().hex[:12]}",
            task_id=task.id,
            context_id=task.context_id,
            sender_id=sender.id,
            receiver_id=receiver.id,
            role=message.role,
            kind=getattr(payload, "type", "text"),
            text=text,
            wire=message.wire(),
            provenance=source.model_dump(),
            persona="" if sender.external else sender.persona,
        )
        self.session.add(row)
        self.session.flush()
        if row.persona:
            self.unphrased.append(("message", row.id))
        if receiver.external and receiver.id == task.agent_id and task.id not in self.outbound:
            self.outbound.append(task.id)  # 请的是外部豚豚：提交之后由后台把这条消息送到它的服务器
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

    def reputation(self, student_id: str) -> tuple[float | None, int]:
        """（平均星级，评价数）。同一个人反复给同一个人打分只算一次，防两个人互相刷。"""
        per_rater = (
            select(func.avg(RatingRow.stars).label("stars"))
            .where(RatingRow.to_id == student_id)
            .group_by(RatingRow.from_id)
            .subquery()
        )
        stars, count = self.session.execute(select(func.avg(per_rater.c.stars), func.count())).one()
        return (round(float(stars), 1) if stars is not None else None), int(count)


def _terms_from(offer: ext.Offer, answer: AskAnswer) -> ext.Terms:
    """接单方主人答应之后的这一版约定。交接点只到楼栋大厅，不到寝室。"""
    fee = answer.fee if answer.decision == "counter" and answer.fee else offer.fee
    return ext.Terms(
        version=1,
        item=offer.item,
        pickup=offer.pickup,
        handoff=f"{offer.dropoff}一楼大厅",
        deadline=offer.deadline,
        fee=fee,
    ).sealed()


def _message(
    role: Role, text: str, payload: ext.Payload | None, *, context_id: str, task_id: str | None = None
) -> Message:
    """一条消息 = 一句给人看的话 + 一份给程序看的载荷。"""
    parts = [Part(text=text)]
    if payload is not None:
        parts.append(Part(data=payload.model_dump(by_alias=True, mode="json"), media_type=JSON))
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


def _simulated_answer(ask: Ask, student: Student, now: datetime) -> AskAnswer:
    """没人登录的虚构同学由“模拟主人”回答：完全按他的作息和底线来，没有随机数，页面上标明是模拟的。"""
    if ask.kind == AskKind.accept_offer:
        if now.hour not in student.free_hours:
            return AskAnswer(decision="decline")
        offered = ask.payload["offer"]["fee"]
        if offered >= student.min_fee:
            return AskAnswer(decision="approve", meet=True)
        return AskAnswer(decision="counter", fee=student.min_fee, meet=True)
    if ask.kind == AskKind.confirm_terms:
        affordable = ask.payload["extra"] <= min(matching.NEGOTIABLE, student.points)
        return AskAnswer(decision="approve" if affordable else "decline", spend=True, meet=True)
    if ask.kind == AskKind.rate:
        return AskAnswer(decision="approve", stars=5, comment="准时，靠谱")
    return AskAnswer(decision="approve", spend=True, meet=True)


def phrase(llm: LLM, session: Session, kind: str, row_id: int) -> str | None:
    """后台润色一句话：按性格说得像人，数字对不上就保留固定句式。返回要通知的互助单编号。

    ``session`` 只在读和写的两个瞬间用，调大模型的几秒钟里不占着数据库。
    """
    message = session.get(MessageRow, row_id) if kind == "message" else None
    ask = session.get(Ask, row_id) if kind == "ask" else None
    row = message or ask
    if row is None or not row.persona:
        return None
    meaning = message.text if message else ask.prompt if ask else ""
    persona = row.persona
    session.rollback()  # 结束只读事务，不占着数据库等大模型
    purpose = "豚豚说话" if kind == "message" else "问主人"
    text, provenance = llm_agent.speak(llm, persona, meaning, purpose=purpose)
    message = session.get(MessageRow, row_id) if kind == "message" else None
    ask = session.get(Ask, row_id) if kind == "ask" else None
    if message is not None:
        message.text = text
        message.wire = {
            **message.wire,
            "parts": [{**part, "text": text} if "text" in part else part for part in message.wire["parts"]],
        }
        message.persona, message.provenance = "", provenance.model_dump()
        errand_id = message.context_id
    elif ask is not None:
        ask.prompt = text
        ask.persona, ask.provenance = "", provenance.model_dump()
        errand_id = ask.errand_id
    else:
        return None
    session.commit()
    return errand_id
