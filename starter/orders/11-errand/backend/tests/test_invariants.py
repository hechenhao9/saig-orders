"""性质测试：不管主人们按什么顺序点什么、时间怎么过，下面几条永远成立。

用 Hypothesis 的状态机随机生成操作序列（发单、同意、拒绝、还价、撤单、推进进度、提异议、人工处理、
时间流逝、有人认领或交还……），每一步之后都检查：
账本对得上（钱包、担保、发放三个数各有来源）；没有人余额为负；冻结的钱只属于还没结束的单；
进入办理的单一定有验得过、且签的就是这一单这一步的授权书；一轮问的人不超过三个；
被真人认领的同学，没有任何一次“同意”是系统替他点的。

真人的钥匙由测试自己拿着（服务器只有公钥），每次同意都先取原文、自己签。检查授权书时用的是测试手里的
这把钥匙，不是授权书自带的那把：服务器要是自己造一把钥匙替真人签，这里验不过。

默认每次跑同一批序列（可复现）。想换一批：ERRAND_PROPERTY_SEED=random，或者给一个整数当种子；
ERRAND_PROPERTY_EXAMPLES 改跑多少组。
"""

from __future__ import annotations

import contextlib
import json
import os
from typing import Any

from fastapi.testclient import TestClient
from hypothesis import HealthCheck, settings
from hypothesis import seed as hypothesis_seed
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)
from order11 import mandate
from order11.engine import Engine, Refused
from order11.matching import MAX_ROUNDS, ROUND_SIZE
from order11.models import Ask, Errand, ErrandStatus, Ledger, MessageRow, Student, TaskRow
from order11.schemas import AskAnswer, Card
from order11.testing import ScriptedLLM
from order11.world import DORMS, PICKUPS
from sqlalchemy import func, select

from saigkit import Settings
from saigkit.llm import Provenance

REACHED: dict[str, int] = {}  # 所有随机序列加起来，每种状态被走到过多少次
HUMANS = ["s01", "s03", "s05", "s09", "s12"]  # 这几位由“真人”随机操作；其余同学是模拟主人
cards = st.builds(
    Card,
    item=st.sampled_from(["黄焖鸡", "快递", "可乐"]),
    pickup=st.sampled_from(PICKUPS),
    dropoff=st.sampled_from(DORMS),
    deadline=st.sampled_from(["12:00", "12:30", "18:30", "23:50", "00:20"]),
    fee=st.integers(1, 30),
    goods=st.sampled_from([0, 0, 5, 20]),
)


class Campus(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        from order11.wiring import build

        os.environ["ERRAND_MANUAL_JOBS"] = "1"
        os.environ["ERRAND_PACE"] = "1"
        app = build(settings=Settings(_env_file=None), llm=ScriptedLLM(), database_url="sqlite://")
        self.http = TestClient(app)
        self.http.__enter__()
        self.rt = app.state.runtime
        self.rt.set_clock("11:40")
        self.claimed: set[str] = set()
        self.keys: dict[str, str] = {}
        for student in HUMANS:
            self.claim(student)

    def teardown(self) -> None:
        self.http.__exit__(None, None, None)

    def attempt(self, action: Any) -> None:
        """做一步；被规则拒绝就整步回滚，等于没发生。"""
        with contextlib.suppress(Refused):
            self.rt.run(action)

    def read(self, fn: Any) -> Any:
        return self.rt.read(fn)

    def open_asks(self) -> list[tuple[int, str]]:
        found: list[tuple[int, str]] = self.read(
            lambda e: [
                (a.id, a.student_id)
                for a in e.session.scalars(select(Ask).where(Ask.answer.is_(None)).order_by(Ask.id))
            ]
        )
        return found

    def claim(self, student: str) -> None:
        key = mandate.new_private_key()

        def write(engine: Engine) -> None:
            engine.student(student).claim_hash = f"held-{student}"
            engine.student(student).device_jwk = mandate.public_jwk(key)

        self.rt.run(write)
        self.claimed.add(student)
        self.keys[student] = key  # 私钥只在测试手里

    def human_answers(self, ask_id: int, body: AskAnswer) -> None:
        """真人回答一条待办：要同意时先取授权原文，用自己手里的钥匙签了再交。"""

        def write(engine: Engine) -> None:
            ask = engine.session.get(Ask, ask_id)
            if ask is not None and body.decision != "decline" and ask.kind != "rate":
                text = engine.challenge(ask_id, body)
                signed = {"signing_input": text, "signature": mandate.sign(self.keys[ask.student_id], text)}
                engine.answer(ask_id, body.model_copy(update=signed), by="human")
            else:
                engine.answer(ask_id, body, by="human")

        self.attempt(write)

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
        dispute=st.sampled_from([None, "not_received", "wrong_item"]),
    )
    def answer(
        self, pick: int, decision: str, spend: bool, meet: bool, fee: int, dispute: str | None
    ) -> None:
        asks = [ask for ask in self.open_asks() if ask[1] in self.claimed]  # 真人只能答自己的
        if not asks:
            return
        ask_id = asks[pick % len(asks)][0]
        fields: dict[str, Any] = {
            "decision": decision,
            "spend": spend,
            "meet": meet,
            "fee": fee,
            "dispute": dispute,
        }
        self.human_answers(ask_id, AskAnswer(**fields, stars=1 + fee % 5))

    @precondition(lambda self: self.open_asks())
    @rule(pick=st.integers(0, 50), stars=st.integers(1, 5))
    def agree(self, pick: int, stars: int) -> None:
        """真人主人老老实实点同意（两项都勾）。单子要靠它才走得深。"""
        asks = [ask for ask in self.open_asks() if ask[1] in self.claimed]
        if asks:
            body = AskAnswer(decision="approve", spend=True, meet=True, stars=stars)
            self.human_answers(asks[pick % len(asks)][0], body)

    @rule(seconds=st.sampled_from([5, 12]), rounds=st.integers(1, 3), keep_delivery=st.booleans())
    def everyone_cooperates_for_a_while(self, seconds: int, rounds: int, keep_delivery: bool) -> None:
        """大家都配合的一小段：真人把手上的待办都点同意，再过几秒。随机乱点很难碰巧把一单走到送达，靠这一步走深。"""
        for _ in range(rounds):
            for ask_id, student in self.open_asks():
                kind = self.read(lambda e, ask_id=ask_id: e.session.get(Ask, ask_id).kind)
                if student in self.claimed and not (keep_delivery and kind == "confirm_delivery"):
                    self.human_answers(ask_id, AskAnswer(decision="approve", spend=True, meet=True, stars=5))
            self.rt.run_until_idle(seconds)

    @rule(reason=st.sampled_from(["not_received", "wrong_item", "other"]), seconds=st.sampled_from([5, 12]))
    def cooperate_then_dispute(self, reason: str, seconds: int) -> None:
        """大家配合到送达，发起方却说有问题。送达只停留很短一会儿，光靠乱点很难正好在这时提异议。"""
        self.everyone_cooperates_for_a_while(seconds, 3, True)
        self.dispute(0, reason)

    @rule(pick=st.integers(0, 50), reason=st.sampled_from(["not_received", "wrong_item", "other"]))
    def dispute(self, pick: int, reason: str) -> None:
        """发起方主人说“没收到 / 不对”。"""
        waiting = self.read(
            lambda e: [
                a.id
                for a in e.session.scalars(
                    select(Ask).where(Ask.answer.is_(None), Ask.kind == "confirm_delivery")
                )
                if a.student_id in self.claimed
            ]
        )
        if waiting:
            body = AskAnswer(**{"decision": "decline", "dispute": reason})
            self.human_answers(waiting[pick % len(waiting)], body)

    @rule(seconds=st.sampled_from([2, 10, 10, 40, 40, 120, 2000]))
    def time_passes(self, seconds: int) -> None:
        """时间往前走：模拟主人回答、跑腿、真人超时、自动放款、到期收场，都在这里发生。"""
        self.rt.run_until_idle(seconds)

    @rule(
        pick=st.integers(0, 50),
        stage=st.sampled_from(["picked_up", "on_the_way", "delivered"]),
        spent=st.integers(0, 25),
    )
    def progress(self, pick: int, stage: str, spent: int) -> None:
        errands = self.read(
            lambda e: [
                (x.id, x.helper_id)
                for x in e.session.scalars(select(Errand).where(Errand.helper_id.is_not(None)))
            ]
        )
        if errands:
            errand_id, helper = errands[pick % len(errands)]
            self.attempt(lambda e: e.progress(helper or "", errand_id, stage, spent=spent))

    @rule(pick=st.integers(0, 50), by_owner=st.booleans(), really=st.integers(0, 3))
    def cancel(self, pick: int, by_owner: bool, really: int) -> None:
        errands = self.read(lambda e: [(x.id, x.requester_id) for x in e.session.scalars(select(Errand))])
        if errands and really == 0:  # 撤单少一点，不然每张单都活不到成交
            errand_id, owner = errands[pick % len(errands)]
            who = owner if by_owner else "s02"  # 不是发起人的人来撤，一定撤不掉
            self.attempt(lambda e: e.cancel_errand(who, errand_id))

    @rule(pick=st.integers(0, 50), outcome=st.sampled_from(["release", "refund"]))
    def operator_resolves(self, pick: int, outcome: str) -> None:
        disputed = self.read(
            lambda e: list(e.session.scalars(select(Errand.id).where(Errand.status == ErrandStatus.disputed)))
        )
        if disputed:
            self.attempt(lambda e: e.resolve(disputed[pick % len(disputed)], outcome, "测试运营"))

    @rule(clock=st.sampled_from(["03:00", "11:40", "12:20", "18:00", "23:45"]))
    def set_clock(self, clock: str) -> None:
        busy = self.read(
            lambda e: e.session.scalar(
                select(func.count())
                .select_from(Errand)
                .where(Errand.status.not_in(["completed", "failed", "cancelled"]))
            )
        )
        if not busy:  # 和页面接口同一条规矩：有单在办不能拨
            self.rt.set_clock(clock)

    # ── 永远成立的几条 ────────────────────────────────────────────────────

    @invariant()
    def ledger_balances_from_three_independent_sources(self) -> None:
        def check(engine: Engine) -> None:
            s = engine.session
            wallets = s.scalar(select(func.sum(Student.points))) or 0
            frozen = s.scalar(select(func.sum(Errand.frozen))) or 0
            minted = s.scalar(select(func.sum(Ledger.amount)).where(Ledger.kind == "mint")) or 0
            moved = s.scalar(select(func.sum(Ledger.amount))) or 0
            escrow = s.scalar(select(func.sum(Ledger.escrow))) or 0
            assert wallets == moved  # 钱包里的每一分都有流水
            assert frozen == escrow  # 担保账户里的每一分都有流水
            assert wallets + frozen == minted  # 没有凭空多，也没有凭空少
            assert (s.scalar(select(func.min(Student.points))) or 0) >= 0
            for row in s.scalars(select(Ledger)):
                assert row.balance >= 0

        self.read(check)

    @invariant()
    def only_live_errands_hold_points(self) -> None:
        def check(engine: Engine) -> None:
            for status in engine.session.scalars(select(Errand.status).distinct()):
                REACHED[str(status)] = REACHED.get(str(status), 0) + 1
            for errand in engine.session.scalars(select(Errand).where(Errand.frozen > 0)):
                assert not errand.status.closed, (errand.id, errand.status)
                assert errand.status != ErrandStatus.awaiting_owner  # 主人没点头之前不冻结
            for errand in engine.session.scalars(
                select(Errand).where(Errand.status == ErrandStatus.completed)
            ):
                assert errand.frozen == 0
                assert errand.spent <= (errand.terms or {}).get("goods", 0)  # 代垫报销不超过约定的上限

        self.read(check)

    @invariant()
    def never_more_than_three_per_round(self) -> None:
        rows = self.read(
            lambda e: e.session.execute(
                select(TaskRow.context_id, TaskRow.round, func.count()).group_by(
                    TaskRow.context_id, TaskRow.round
                )
            ).all()
        )
        for _errand, round_, count in rows:
            assert count <= ROUND_SIZE
            assert round_ <= MAX_ROUNDS

    @invariant()
    def every_deal_has_mandates_bound_to_it(self) -> None:
        """进入办理的单：任务卡、接单、确认约定三份授权书都在，签名验得过，签的就是这一单、这一步、这份约定。"""

        def check(engine: Engine) -> None:
            for errand in engine.session.scalars(select(Errand).where(Errand.helper_id.is_not(None))):
                assert errand.terms is not None
                found = {}
                rows = engine.session.scalars(select(MessageRow).where(MessageRow.task_id == errand.task_id))
                for row in rows:
                    for part in row.wire["parts"]:
                        consent = (part.get("data") or {}).get("consent")
                        if consent:
                            owner = consent["owner"]
                            if owner in self.keys:
                                # 真人的授权书：必须是测试手里这把钥匙签的，不看它自带的公钥
                                assert consent["custody"] == "device", (row.kind, consent["custody"])
                                key = mandate.public_jwk(self.keys[owner])
                            else:
                                assert consent["custody"] == "simulated", (row.kind, consent["custody"])
                                key = engine.platform.jwk
                            assert mandate.verify(key, consent["signingInput"], consent["signature"])
                            found[row.kind] = (consent, json.loads(consent["signingInput"]))
                assert {"errand.offer", "errand.accept", "errand.confirm"} <= set(found)
                steps = {"errand.offer": "offer", "errand.accept": "accept", "errand.confirm": "confirm"}
                owners = {"errand.offer": errand.requester_id, "errand.accept": errand.helper_id,
                          "errand.confirm": errand.requester_id}  # fmt: skip
                for kind, step in steps.items():
                    consent, signed = found[kind]
                    assert (signed["owner"], signed["errandId"], signed["kind"]) == (
                        owners[kind],
                        errand.id,
                        step,
                    )
                    assert consent["owner"] == owners[kind]
                    if step != "offer":
                        assert signed["subject"] == errand.terms["hash"]
                assert found["errand.accept"][1]["amount"] == errand.terms["fee"]
                assert found["errand.confirm"][1]["amount"] == errand.terms["fee"] + errand.terms["goods"]

        self.read(check)

    @invariant()
    def the_system_never_says_yes_for_a_claimed_student(self) -> None:
        def check(engine: Engine) -> None:
            for ask in engine.session.scalars(select(Ask).where(Ask.answer.is_not(None))):
                if ask.student_id not in self.claimed or ask.answer is None:
                    continue
                if ask.answered_by in ("simulated", "timeout", "void"):
                    assert ask.answered_by != "simulated", ask.id  # 模拟主人从不替真人回答
                    assert ask.answer.get("decision") in ("decline", "void")  # 系统只会替他说“不”
                    assert "mandate" not in ask.answer

        self.read(check)


def _settings() -> settings:
    seed = os.environ.get("ERRAND_PROPERTY_SEED", "")
    return settings(
        max_examples=int(os.environ.get("ERRAND_PROPERTY_EXAMPLES", "60")),
        stateful_step_count=50,
        deadline=None,
        derandomize=not seed,  # 默认每次跑同一批序列：结果可复现
        database=None,
        suppress_health_check=list(HealthCheck),
    )


def test_random_operations_keep_every_invariant_and_reach_every_ending() -> None:
    """随机操作序列下几条性质始终成立；并且这些序列不是只在“发了单没人理”的浅水区打转：
    成交、送达、放款、异议、撤单、没人接，每一种结局都确实走到过。两件事放在一条测试里，单独跑哪一条都成立。"""
    REACHED.clear()
    seed = os.environ.get("ERRAND_PROPERTY_SEED", "")
    machine: Any = Campus
    if seed.lstrip("-").isdigit():
        machine = hypothesis_seed(int(seed))(Campus)
    run_state_machine_as_test(machine, settings=_settings())
    if seed:
        print(f"性质测试用的种子：{seed}；各状态走到的次数：{REACHED}")
        return  # 换了种子的一批序列不保证走到每种结局，只检查性质
    for ending in ("in_progress", "delivered", "completed", "cancelled", "failed", "disputed"):
        assert REACHED.get(ending, 0) > 0, f"{ending} 没走到：{sorted(REACHED.items())}"
