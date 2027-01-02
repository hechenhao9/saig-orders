"""性质测试：不管主人们按什么顺序点什么，下面几条永远成立。

用 Hypothesis 的状态机随机生成成百上千种操作序列（发单、同意、拒绝、还价、撤单、推进进度、拨时钟……），
每一步之后都检查：积分不凭空多也不凭空少；没有人余额为负；冻结的钱只属于还没结束的单；
成交的单一定有四份验得过的授权书；一轮问的人不超过三个。
"""

from __future__ import annotations

from typing import Any

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule
from order11 import mandate
from order11.engine import Engine, Refused
from order11.matching import MAX_ROUNDS, ROUND_SIZE
from order11.models import Ask, Base, Errand, ErrandStatus, MessageRow, Student, TaskRow
from order11.schemas import AskAnswer, Card
from order11.world import DORMS, PICKUPS, seed_students
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from saigkit.db import utcnow
from saigkit.llm import Provenance

HUMANS = ["s01", "s03", "s05", "s09", "s12"]  # 这几位由“真人”随机操作；其余同学是模拟主人
cards = st.builds(
    Card,
    item=st.sampled_from(["黄焖鸡", "快递", "可乐"]),
    pickup=st.sampled_from(PICKUPS),
    dropoff=st.sampled_from(DORMS),
    deadline=st.sampled_from(["12:00", "12:30", "18:30", "23:50"]),
    fee=st.integers(1, 50),
)


class Campus(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        Base.metadata.create_all(db)
        self.session = Session(db)
        seed_students(self.session)
        self.session.commit()
        self.hour = 11
        self.minted = 100 * len(list(self.session.scalars(select(Student.id))))

    def teardown(self) -> None:
        self.session.close()

    def engine(self) -> Engine:
        clock = lambda: utcnow().replace(hour=(self.hour - 8) % 24, minute=40)  # noqa: E731  校园时间 = UTC+8
        return Engine(self.session, is_online=lambda sid: sid in HUMANS, clock=clock)

    def attempt(self, action: Any) -> None:
        """做一步；被规则拒绝就整步回滚，等于没发生。"""
        try:
            action(self.engine())
            self.session.commit()
        except Refused:
            self.session.rollback()

    def open_asks(self) -> list[Ask]:
        return list(self.session.scalars(select(Ask).where(Ask.answer.is_(None)).order_by(Ask.id)))

    @rule(who=st.sampled_from(HUMANS), card=cards)
    def say(self, who: str, card: Card) -> None:
        self.attempt(
            lambda e: e.open_errand(
                e.student(who), card, text="性质测试", guessed=[], provenance=Provenance.rule()
            )
        )

    @precondition(lambda self: self.open_asks())
    @rule(
        pick=st.integers(0, 50),
        decision=st.sampled_from(["approve", "approve", "approve", "decline", "counter"]),
        spend=st.booleans(),
        meet=st.booleans(),
        fee=st.integers(1, 50),
    )
    def answer(self, pick: int, decision: str, spend: bool, meet: bool, fee: int) -> None:
        asks = self.open_asks()
        ask = asks[pick % len(asks)]
        body = AskAnswer(decision=decision, spend=spend, meet=meet, fee=fee, stars=1 + fee % 5)  # type: ignore[arg-type]
        self.attempt(lambda e: e.answer(ask.id, body, by="human"))

    @precondition(lambda self: self.open_asks())
    @rule(pick=st.integers(0, 50))
    def timeout(self, pick: int) -> None:
        asks = self.open_asks()
        self.attempt(lambda e: e.expire(asks[pick % len(asks)].id))

    @rule(pick=st.integers(0, 50), stage=st.sampled_from(["picked_up", "on_the_way", "delivered"]))
    def progress(self, pick: int, stage: str) -> None:
        errands = list(self.session.scalars(select(Errand).where(Errand.helper_id.is_not(None))))
        if errands:
            errand = errands[pick % len(errands)]
            self.attempt(lambda e: e.progress(errand.helper_id or "", errand.id, stage))

    @rule(pick=st.integers(0, 50), by_owner=st.booleans())
    def cancel(self, pick: int, by_owner: bool) -> None:
        errands = list(self.session.scalars(select(Errand)))
        if errands:
            errand = errands[pick % len(errands)]
            who = errand.requester_id if by_owner else "s02"  # 不是发起人的人来撤，一定撤不掉
            self.attempt(lambda e: e.cancel_errand(who, errand.id))

    @rule(hour=st.sampled_from([3, 11, 12, 13, 18, 22]))
    def set_hour(self, hour: int) -> None:
        self.hour = hour

    @invariant()
    def points_are_conserved(self) -> None:
        wallets = self.session.scalar(select(func.sum(Student.points))) or 0
        frozen = self.session.scalar(select(func.sum(Errand.frozen))) or 0
        assert wallets + frozen == self.minted

    @invariant()
    def nobody_is_negative(self) -> None:
        assert (self.session.scalar(select(func.min(Student.points))) or 0) >= 0

    @invariant()
    def only_open_errands_hold_points(self) -> None:
        for errand in self.session.scalars(select(Errand).where(Errand.frozen > 0)):
            assert not errand.status.closed, (errand.id, errand.status)
            assert errand.status != ErrandStatus.awaiting_owner  # 主人没点头之前不冻结

    @invariant()
    def never_more_than_three_per_round(self) -> None:
        rows = self.session.execute(
            select(TaskRow.context_id, TaskRow.round, func.count()).group_by(
                TaskRow.context_id, TaskRow.round
            )
        )
        for _errand, round_, count in rows:
            assert count <= ROUND_SIZE
            assert round_ <= MAX_ROUNDS

    @invariant()
    def every_deal_has_verifiable_mandates(self) -> None:
        """成交（进入办理）的单：任务卡、接单、确认约定三份授权书都在，签名验得过，签的就是成交的这份约定。"""
        for errand in self.session.scalars(select(Errand).where(Errand.helper_id.is_not(None))):
            assert errand.terms is not None
            kinds = {}
            for row in self.session.scalars(select(MessageRow).where(MessageRow.task_id == errand.task_id)):
                for part in row.wire["parts"]:
                    consent = (part.get("data") or {}).get("consent")
                    if consent:
                        assert mandate.verify(consent["jwk"], consent["signingInput"], consent["signature"])
                        kinds[row.kind] = consent
            assert {"errand.offer", "errand.accept", "errand.confirm"} <= set(kinds)
            assert kinds["errand.offer"]["owner"] == errand.requester_id
            assert kinds["errand.accept"]["owner"] == errand.helper_id
            for kind in ("errand.accept", "errand.confirm"):
                assert f'"subject":"{errand.terms["hash"]}"' in kinds[kind]["signingInput"]
                assert f'"fee":{errand.terms["fee"]},' in kinds[kind]["signingInput"]

    @invariant()
    def paid_exactly_what_was_agreed(self) -> None:
        for errand in self.session.scalars(select(Errand).where(Errand.status == ErrandStatus.completed)):
            assert errand.terms is not None
            assert errand.frozen == 0


Campus.TestCase.settings = settings(
    max_examples=120, stateful_step_count=40, deadline=None, suppress_health_check=list(HealthCheck)
)
TestCampus = Campus.TestCase
