"""仿真：让 24 位虚构同学在一天里发 200 张互助单，量一量撮合做得怎么样。

    uv run python orders/11-errand/tools/simulate.py

所有主人都由“模拟主人”按各自的作息和底线回答（没有随机决定），发单的人、时间、地点、出价用固定随机种子抽。
结果写到 docs/实测-仿真.json。它回答的问题是：分轮、每轮三人的问法，比在群里喊一声打扰多少人、成不成。
"""

from __future__ import annotations

import json
import random
import statistics
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from order11 import agent, mandate  # noqa: E402
from order11.engine import STAGES, Engine  # noqa: E402
from order11.models import Ask, Base, Errand, ErrandStatus, MessageRow, Student, TaskRow  # noqa: E402
from order11.schemas import AskAnswer, Card  # noqa: E402
from order11.world import DORMS, PICKUPS, seed_students, walk_minutes  # noqa: E402
from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from saigkit.llm import Provenance  # noqa: E402

ERRANDS = 200
ITEM = {"带饭": "一份饭", "取快递": "快递", "代买": "一瓶水", "其他": "一本书"}


def main() -> int:
    rng = random.Random(2027)
    db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(db)
    session = Session(db)
    seed_students(session)
    session.commit()
    students = list(session.scalars(select(Student).order_by(Student.id)))
    minted = sum(s.points for s in students)
    clock = {"now": datetime(2027, 1, 2, tzinfo=UTC)}
    asked_per, rounds, per_hour, detours, countered = [], [], Counter(), [], 0
    outcomes: Counter[str] = Counter()

    for _ in range(ERRANDS):
        hour, minute = (
            rng.choice([7, 8, 11, 11, 12, 12, 12, 13, 17, 17, 18, 18, 19, 21, 22]),
            rng.randrange(0, 50),
        )
        clock["now"] = datetime(2027, 1, 2, (hour - 8) % 24, minute, tzinfo=UTC)  # 校园时间 = UTC+8
        owner = rng.choice(students)
        pickup = rng.choice(PICKUPS[:5])
        dropoff = owner.dorm if rng.random() < 0.8 else rng.choice(DORMS)
        fee = max(1, min(50, agent.suggest_fee(pickup, dropoff) + rng.choice([-2, -1, 0, 0, 0, 1, 2])))
        if owner.points < fee:
            outcomes["余额不够，没发"] += 1
            continue
        deadline_minutes = min(23 * 60 + 55, hour * 60 + minute + rng.choice([25, 35, 45, 60]))
        card = Card(
            item="东西",
            pickup=pickup,
            dropoff=dropoff,
            deadline=f"{deadline_minutes // 60:02d}:{deadline_minutes % 60:02d}",
            fee=fee,
        )
        engine = Engine(session, clock=lambda: clock["now"])
        errand = engine.open_errand(owner, card, text="仿真", guessed=[], provenance=Provenance.rule())
        first = session.scalar(select(Ask).where(Ask.errand_id == errand.id))
        assert first is not None
        engine.answer(first.id, AskAnswer(decision="approve", spend=True, meet=True), by="simulated")
        if errand.status == ErrandStatus.in_progress:
            for stage in STAGES:
                engine.progress(errand.helper_id or "", errand.id, stage)
        session.commit()
        asked = (
            session.scalar(select(func.count()).select_from(TaskRow).where(TaskRow.context_id == errand.id))
            or 0
        )
        asked_per.append(asked)
        outcomes[{"completed": "办成", "failed": "没人接，积分退回"}.get(errand.status, errand.status)] += 1
        per_hour[(hour, errand.status == ErrandStatus.completed)] += 1
        if errand.status == ErrandStatus.completed and errand.terms and errand.helper_id:
            rounds.append(errand.round)
            helper = session.get(Student, errand.helper_id)
            assert helper is not None
            detours.append(walk_minutes(helper.dorm, pickup) + walk_minutes(pickup, dropoff))
            countered += errand.terms["fee"] != fee

    # 事后审计：账目、授权书
    wallets = session.scalar(select(func.sum(Student.points))) or 0
    frozen = session.scalar(select(func.sum(Errand.frozen))) or 0
    mandates = bad = 0
    for row in session.scalars(select(MessageRow)):
        for part in row.wire["parts"]:
            consent = (part.get("data") or {}).get("consent") if isinstance(part.get("data"), dict) else None
            if consent:
                mandates += 1
                bad += not mandate.verify(consent["jwk"], consent["signingInput"], consent["signature"])
    done = outcomes["办成"]
    sent = sum(v for k, v in outcomes.items() if k != "余额不够，没发")
    result = {
        "errands_sent": sent,
        "outcomes": dict(outcomes),
        "completion_rate": round(done / sent, 3),
        "completion_rate_by_hour": {
            f"{h:02d}点": f"{per_hour[(h, True)]}/{per_hour[(h, True)] + per_hour[(h, False)]}"
            for h in sorted({h for h, _ in per_hour})
        },
        "people_asked_per_errand": {
            "mean": round(statistics.mean(asked_per), 2),
            "median": statistics.median(asked_per),
            "p90": sorted(asked_per)[int(len(asked_per) * 0.9)],
            "max": max(asked_per),
            "if_broadcast_to_everyone": len(students) - 1,
        },
        "rounds_to_deal": {
            "mean": round(statistics.mean(rounds), 2),
            "first_round": sum(r == 1 for r in rounds),
        },
        "helper_walk_minutes": {"mean": round(statistics.mean(detours), 1), "max": max(detours)},
        "deals_with_counter_offer": countered,
        "messages_total": session.scalar(select(func.count()).select_from(MessageRow)) or 0,
        "audit": {
            "points_minted": minted,
            "points_in_wallets_plus_frozen": wallets + frozen,
            "ledger_balanced": wallets + frozen == minted,
            "mandates_checked": mandates,
            "mandates_invalid": bad,
            "min_balance": session.scalar(select(func.min(Student.points))),
        },
    }
    out = ROOT / "docs" / "实测-仿真.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["audit"]["ledger_balanced"] and bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
