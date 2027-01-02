"""仿真：一天里 24 位同学发 200 张互助单，比较“每轮问几个人”和“按不按顺路排”。

    uv run python orders/11-errand/tools/simulate.py            # 五种做法各跑一遍，约两三分钟
    uv run python orders/11-errand/tools/simulate.py --errands 40 --arms 每轮3人

它走的是产品本身：同一个应用、同一张任务表、同一套页面接口。24 位同学每人一把自己的钥匙（服务器没有
私钥），每一次同意都在“手机”上签名。时间是拨着走的，不真等。

和上一版的区别（上一版被评审指出是循环论证）：
- 同学接不接，不再等于公开作息。公开写着有空的时段，真有空的概率是 75%；写着在忙的时段是 25%。
  排序只看得到公开作息，所以它会排错。
- 单子按时间轴并发到来（饭点扎堆），接单的人手上有单时不会再被问，主人回话要时间，也会不回。
- 接了单的人有 3% 会爽约，路上时间有波动，食堂饭点要排队。
- 对照组不是“群发给所有人”这一个稻草人，而是每轮问 1、2、3 人和一次全问，再加一组“每轮 3 人但乱序”。
- 五组用同一批随机数（同一位同学在同一单上的反应时间、接不接，各组相同），差别只来自做法本身。

没有建模的：主人此刻真实的位置和本来要去哪（都假设从宿舍出发）、同学之间的熟人关系、恶意行为。
行为参数（75% / 25%、3% 爽约、反应时间的分布）是作者定的假设，不是从真实校园量出来的。
结果写到 docs/实测-仿真.json。
"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import os
import statistics
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from order11 import agent, mandate, matching  # noqa: E402
from order11.engine import OVERDUE_GRACE, Engine, Refused  # noqa: E402
from order11.models import Ask, Errand, Ledger, MessageRow, Student  # noqa: E402
from order11.schemas import Card  # noqa: E402
from order11.testing import Phone, ScriptedLLM  # noqa: E402
from order11.world import DORMS, PICKUPS, category_of, walk_minutes  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

from saigkit import Settings  # noqa: E402
from saigkit.llm import Provenance  # noqa: E402

SEED = 2027
DAY_START = "07:00"
HOURS = [7, 8, 11, 11, 12, 12, 12, 13, 17, 17, 18, 18, 19, 21, 22]  # 发单集中在饭点
TRULY_FREE = {True: 0.75, False: 0.25}  # 公开作息写着有空 / 在忙时，真有空的概率
NO_SHOW = 0.03  # 接了单却没去的比例
DISPUTE = 0.02  # 送达后发起方提异议的比例
STEP = 5.0  # 每隔几秒看一眼有没有新待办（主人的反应时间因此有 0–5 秒的粒度）


def chance(*key: object) -> float:
    """[0, 1) 里的一个数，只由 key 决定：五种做法在同一件事上抽到同一个数。"""
    digest = hashlib.sha256(json.dumps([SEED, *key], ensure_ascii=False).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def lognormal(median: float, sigma: float, *key: object) -> float:
    u, v = max(chance(*key, "u"), 1e-12), chance(*key, "v")
    return median * math.exp(sigma * math.sqrt(-2 * math.log(u)) * math.cos(2 * math.pi * v))


@dataclass(frozen=True)
class Arm:
    name: str
    round_size: int
    rounds: int
    shuffle: bool = False  # 不按顺路和作息排，乱序问


ARMS = [
    Arm("每轮1人", 1, 12),
    Arm("每轮2人", 2, 6),
    Arm("每轮3人", 3, 4),  # 产品用的做法
    Arm("一次全问", 23, 1),
    Arm("每轮3人但乱序", 3, 4, shuffle=True),
]


@dataclass
class Arrival:
    at: float  # 开始后第几秒
    index: int
    owner: str
    card: Card


@dataclass
class Track:
    """仿真自己记的一张单：什么时候发的、什么时候成交、谁接的。"""

    index: int
    posted: float
    status: str = "awaiting_owner"
    deal_at: float | None = None
    helper: str | None = None
    on_time: bool | None = None
    asked: int = 0


@dataclass
class Campus:
    arm: Arm
    arrivals: list[Arrival]
    http: Any = None
    rt: Any = None
    phones: dict[str, Phone] = field(default_factory=dict)
    people: dict[str, dict[str, Any]] = field(default_factory=dict)
    queue: list[tuple[float, int, Callable[[], None]]] = field(default_factory=list)
    tracks: dict[str, Track] = field(default_factory=dict)
    seen_asks: int = 0
    counts: Counter[str] = field(default_factory=Counter)
    _seq: int = 0
    _start: Any = None

    # ── 时间 ──────────────────────────────────────────────────────────────

    def now(self) -> float:
        return float((self.rt.real_clock() - self._start).total_seconds())

    def at(self, when: float, what: Callable[[], None]) -> None:
        self._seq += 1
        heapq.heappush(self.queue, (when, self._seq, what))

    def advance(self, until: float) -> None:
        """把时间拨到 until：途中排好的事（超时、自动放款……）由产品自己的任务表照常做掉。"""
        remaining = until - self.now()
        if remaining > 0:
            self.rt.run_until_idle(remaining)
        gap = until - self.now()
        if gap > 0:
            self.rt.skew += timedelta(seconds=gap)
        self.rt.drain()

    # ── 搭场景 ────────────────────────────────────────────────────────────

    def open(self) -> None:
        from order11.wiring import build

        os.environ.update(ERRAND_MANUAL_JOBS="1", ERRAND_PACE="1")
        matching.ROUND_SIZE, matching.MAX_ROUNDS = self.arm.round_size, self.arm.rounds
        app = build(settings=Settings(_env_file=None), llm=ScriptedLLM(), database_url="sqlite://")
        self.http = TestClient(app)
        self.http.__enter__()
        self.rt = app.state.runtime
        self.rt.set_clock(DAY_START)
        self._start = self.rt.real_clock()
        students = self.rt.read(
            lambda e: [
                {
                    "id": s.id,
                    "dorm": s.dorm,
                    "free_hours": list(s.free_hours),
                    "min_fee": s.min_fee,
                    "points": s.points,
                }
                for s in e.session.scalars(select(Student).order_by(Student.id))
            ]
        )
        for row in students:
            self.people[row["id"]] = row
            self.phones[row["id"]] = Phone.claim(self.http, row["id"], with_key=True)

    def close(self) -> None:
        self.http.__exit__(None, None, None)

    # ── 主循环 ────────────────────────────────────────────────────────────

    def run(self) -> None:
        for arrival in self.arrivals:
            self.at(arrival.at, lambda arrival=arrival: self.post(arrival))
        end = max(a.at for a in self.arrivals) + 3 * 3600
        while self.queue and self.queue[0][0] <= end:
            target = min(self.queue[0][0], self.now() + STEP)
            self.advance(target)
            while self.queue and self.queue[0][0] <= self.now():
                heapq.heappop(self.queue)[2]()
            self.observe()
        self.advance(end)
        self.observe()

    def post(self, arrival: Arrival) -> None:
        def write(engine: Engine) -> str:
            owner = engine.student(arrival.owner)
            return engine.open_errand(
                owner, arrival.card, text="仿真", guessed=[], provenance=Provenance.rule()
            ).id

        try:
            errand_id = self.rt.run(write)
        except Refused:
            self.counts["没发出去（余额不够等）"] += 1
            return
        self.tracks[errand_id] = Track(index=arrival.index, posted=self.now())

    def observe(self) -> None:
        """看一眼：有没有新待办要安排主人回话，哪张单的状态变了。"""
        asks, errands = self.rt.read(
            lambda e: (
                [
                    (a.id, a.student_id, a.errand_id, str(a.kind), dict(a.payload))
                    for a in e.session.scalars(select(Ask).where(Ask.id > self.seen_asks).order_by(Ask.id))
                ],
                [(x.id, str(x.status), x.helper_id) for x in e.session.scalars(select(Errand))],
            )
        )
        for ask_id, student, errand_id, kind, payload in asks:
            self.seen_asks = ask_id
            if errand_id in self.tracks:
                self.on_ask(ask_id, student, self.tracks[errand_id], errand_id, kind, payload)
        for errand_id, status, helper in errands:
            track = self.tracks.get(errand_id)
            if track is None or track.status == status:
                continue
            track.status = status
            if status == "in_progress" and track.deal_at is None:
                track.deal_at, track.helper = self.now(), helper
                self.start_walking(errand_id, track, helper)

    # ── 主人怎么回话 ──────────────────────────────────────────────────────

    def on_ask(
        self, ask_id: int, student: str, track: Track, errand_id: str, kind: str, payload: dict[str, Any]
    ) -> None:
        key = (student, track.index, kind)
        phone = self.phones[student]
        if kind == "confirm_card":
            self.at(self.now() + 5, lambda: self.reply(phone, ask_id, kind, {"decision": "approve"}))
        elif kind == "accept_offer":
            track.asked += 1
            self.counts["被问到的人次"] += 1
            delay = lognormal(25, 0.9, *key)
            hour = self.rt.clock().astimezone(matching_tz()).hour
            person = self.people[student]
            free = chance(student, hour, "free") < TRULY_FREE[hour in person["free_hours"]]
            if not free:
                if chance(*key, "ignore") < 0.6:
                    return  # 没看手机：90 秒后这条待办自己作废
                self.at(self.now() + delay, lambda: self.reply(phone, ask_id, kind, {"decision": "decline"}))
                return
            fee = payload["offer"]["fee"]
            body: dict[str, Any] = {"decision": "approve"}
            if fee < person["min_fee"]:
                body = {"decision": "counter", "fee": min(50, person["min_fee"] + 1)}
            self.at(self.now() + delay, lambda: self.reply(phone, ask_id, kind, body))
        elif kind == "confirm_terms":
            body = {"decision": "approve" if payload.get("extra", 0) <= matching.NEGOTIABLE else "decline"}
            self.at(self.now() + lognormal(20, 0.7, *key), lambda: self.reply(phone, ask_id, kind, body))
        elif kind == "confirm_delivery":
            if payload.get("disputed"):
                return
            if chance(*key, "dispute") < DISPUTE:
                body = {"decision": "decline", "dispute": "wrong_item"}
                outcome = "release" if chance(*key, "ruling") < 0.5 else "refund"
                self.at(self.now() + 1800, lambda: self.rule(errand_id, outcome))
            else:
                body = {"decision": "approve"}
            self.at(self.now() + lognormal(120, 0.8, *key), lambda: self.reply(phone, ask_id, kind, body))
        elif kind == "rate":
            stars = 5 if track.on_time else 3
            if chance(*key, "picky") < 0.2:
                stars -= 1
            body = {"decision": "approve", "stars": stars}
            self.at(self.now() + 60, lambda: self.reply(phone, ask_id, kind, body))

    def reply(self, phone: Phone, ask_id: int, kind: str, body: dict[str, Any]) -> None:
        """在“手机”上回答：要同意就先取授权原文、用自己的钥匙签名，再交上去。"""
        body = {"spend": True, "meet": True, **body}
        if body["decision"] != "decline" and kind != "rate":
            got = self.http.post(f"/api/asks/{ask_id}/challenge", json=body, headers=phone.auth)
            if got.status_code != 200:
                self.missed(kind, body)
                return
            text = got.json()["signing_input"]
            body = {**body, "signing_input": text, "signature": mandate.sign(phone.key, text)}
            self.counts["主人亲手签的同意"] += 1
        done = self.http.post(f"/api/asks/{ask_id}/answer", json=body, headers=phone.auth)
        if done.status_code != 200:
            self.missed(kind, body)
            if kind == "confirm_card":  # 多半是余额不够冻结：主人看到提示后放弃这一单
                self.counts["余额不够，没发出去"] += 1
                self.http.post(f"/api/asks/{ask_id}/answer", json={"decision": "decline"}, headers=phone.auth)

    def missed(self, kind: str, body: dict[str, Any]) -> None:
        """回话时这条待办已经不在了（超时，或者别人先接了）。"""
        if kind == "accept_offer" and body["decision"] != "decline":
            self.counts["想接但来晚了"] += 1

    def rule(self, errand_id: str, outcome: str) -> None:
        try:
            self.rt.run(lambda e: e.resolve(errand_id, outcome, by="仿真里的运营"))
            self.counts["异议经人工处理"] += 1
        except Refused:
            pass  # 发起方后来自己确认了收货

    # ── 接单的人去办 ──────────────────────────────────────────────────────

    def start_walking(self, errand_id: str, track: Track, helper: str | None) -> None:
        if helper is None:
            return
        card = self.arrivals[track.index].card
        owner = self.arrivals[track.index].owner
        key = (helper, track.index, "walk")
        due = self.rt.read(lambda e: e.errand(errand_id).due_at)
        due = due if due.tzinfo else due.replace(tzinfo=self.rt.clock().tzinfo)
        if chance(*key, "no-show") < NO_SHOW:
            self.counts["接了单没去"] += 1
            late = (due - self.rt.clock()).total_seconds() + (OVERDUE_GRACE + 1) * 60
            self.at(self.now() + late, lambda: self.give_up(owner, errand_id))
            return
        phone = self.phones[helper]
        there = walk_minutes(self.people[helper]["dorm"], card.pickup) * 60 * lognormal(1, 0.3, *key, 1)
        queueing = 0.0
        if category_of(card.pickup) == "带饭":
            hour = self.rt.clock().astimezone(matching_tz()).hour
            queueing = chance(*key, "queue") * (360 if hour in (11, 12, 17, 18) else 90)
        back = walk_minutes(card.pickup, card.dropoff) * 60 * lognormal(1, 0.3, *key, 2)
        start = self.now() + 30 + 150 * chance(*key, "start")
        spent = round(card.goods * (0.8 + 0.2 * chance(*key, "spent")))

        def step(stage: str, **extra: int) -> None:
            self.http.post(
                f"/api/errands/{errand_id}/progress", json={"stage": stage, **extra}, headers=phone.auth
            )

        def deliver() -> None:
            track.on_time = self.rt.clock() <= due
            step("delivered", spent=spent)

        self.at(start + there + queueing, lambda: step("picked_up"))
        self.at(start + there + queueing + 30, lambda: step("on_the_way"))
        self.at(start + there + queueing + 30 + back, deliver)

    def give_up(self, owner: str, errand_id: str) -> None:
        self.http.post(f"/api/errands/{errand_id}/cancel", headers=self.phones[owner].auth)

    # ── 算账 ──────────────────────────────────────────────────────────────

    def audit(self) -> dict[str, Any]:
        """事后核对。授权书用仿真自己手里的公钥来验（服务器从来没有这些私钥），不是用授权书自带的公钥。"""
        mine = {student: mandate.public_jwk(phone.key) for student, phone in self.phones.items()}

        def read(engine: Engine) -> dict[str, Any]:
            session = engine.session
            device = witnessed = bad = 0
            for row in session.scalars(select(MessageRow)):
                for part in row.wire["parts"]:
                    data = part.get("data")
                    consent = data.get("consent") if isinstance(data, dict) else None
                    if not consent:
                        continue
                    if consent.get("custody") != "device":
                        witnessed += 1
                        continue
                    device += 1
                    key = mine.get(consent["owner"])
                    good = key is not None and mandate.verify(
                        key, consent["signingInput"], consent["signature"]
                    )
                    bad += not good
            wallets = session.scalar(select(func.sum(Student.points))) or 0
            frozen = session.scalar(select(func.sum(Errand.frozen))) or 0
            minted = session.scalar(select(func.sum(Ledger.amount)).where(Ledger.kind == "mint")) or 0
            return {
                "授权书_主人自己钥匙签的": device,
                "授权书_验不过的": bad,
                "授权书_平台代为见证的": witnessed,
                "发放的积分": minted,
                "钱包加冻结": wallets + frozen,
                "流水求和": session.scalar(select(func.sum(Ledger.amount))) or 0,
                "账平": wallets + frozen
                == minted
                == (session.scalar(select(func.sum(Ledger.amount))) or 0) + frozen,
                "最低余额": session.scalar(select(func.min(Student.points))),
            }

        result: dict[str, Any] = self.rt.read(read)
        return result

    def report(self) -> dict[str, Any]:
        tracks = list(self.tracks.values())
        deals = [t for t in tracks if t.deal_at is not None]
        done = [t for t in tracks if t.status == "completed"]
        waits = sorted(t.deal_at - t.posted for t in deals if t.deal_at is not None)
        why = Counter(
            self.rt.read(lambda e: [reason(x.closed_reason) for x in e.session.scalars(select(Errand))])
        )
        why.pop("", None)
        per_helper = Counter(t.helper for t in deals)
        outcomes = Counter(t.status for t in tracks)
        return {
            "做法": self.arm.name,
            "每轮问几人": self.arm.round_size,
            "最多几轮": self.arm.rounds,
            "发出的单": len(tracks),
            "成交率": ratio(len(deals), len(tracks)),
            "办成率": ratio(len(done), len(tracks)),
            "结局": dict(outcomes),
            "发单到成交_秒": {"中位数": pct(waits, 0.5), "九成以内": pct(waits, 0.9)},
            "没办成的原因": dict(why),
            "成交后约定时间内送达率": ratio(sum(bool(t.on_time) for t in deals), len(deals)),
            "每单打扰了几位主人": round(statistics.mean(t.asked for t in tracks), 2) if tracks else 0,
            "被问到的人次": self.counts["被问到的人次"],
            "想接但来晚了_人次": self.counts["想接但来晚了"],
            "接了单没去": self.counts["接了单没去"],
            "余额不够没发出去": self.counts["余额不够，没发出去"],
            "异议经人工处理": self.counts["异议经人工处理"],
            "接单集中度": {
                "接过单的人数": len(per_helper),
                "最忙三人占比": ratio(sum(n for _, n in per_helper.most_common(3)), len(deals)),
                "基尼系数": gini([per_helper.get(s, 0) for s in self.people]),
            },
            "核对": self.audit(),
        }


def matching_tz() -> Any:
    from order11.engine import CAMPUS_TZ

    return CAMPUS_TZ


def reason(closed: str) -> str:
    """把结束原因归成几类（办成的不算）。"""
    if not closed or "放款" in closed or "确认收货" in closed:
        return ""
    for key, label in (
        ("还没成交", "到点还没成交"),
        ("没有送到", "接了单没送到"),
        ("人工处理", "异议后判退回"),
        ("没有同意", "主人没确认"),
        ("没人能接", "问遍了没人接"),
    ):
        if key in closed:
            return label
    return closed[:20]


def ratio(part: int, whole: int) -> float:
    return round(part / whole, 3) if whole else 0.0


def pct(values: list[float], q: float) -> int | None:
    return round(values[min(len(values) - 1, int(len(values) * q))]) if values else None


def gini(values: list[int]) -> float:
    ordered, total = sorted(values), sum(values)
    if not total:
        return 0.0
    weighted = sum((i + 1) * v for i, v in enumerate(ordered))
    return round(2 * weighted / (len(ordered) * total) - (len(ordered) + 1) / len(ordered), 3)


def plan(count: int, students: list[tuple[str, str]]) -> list[Arrival]:
    """这一天的单：谁、几点、要什么。五种做法用同一份。"""
    arrivals = []
    base = int(DAY_START[:2]) * 3600
    for i in range(count):
        hour = HOURS[int(chance(i, "hour") * len(HOURS))]
        at = hour * 3600 + chance(i, "second") * 3000 - base
        owner, dorm = students[int(chance(i, "owner") * len(students))]
        pickup = PICKUPS[int(chance(i, "pickup") * min(5, len(PICKUPS)))]
        dropoff = dorm if chance(i, "home") < 0.8 else DORMS[int(chance(i, "dorm") * len(DORMS))]
        fee = agent.suggest_fee(pickup, dropoff) + [-2, -1, 0, 0, 0, 1, 2][int(chance(i, "fee") * 7)]
        minutes = (base + at) / 60 + [25, 35, 45, 60][int(chance(i, "deadline") * 4)]
        minutes = min(23 * 60 + 55, minutes)
        buying = category_of(pickup) in ("带饭", "代买")
        arrivals.append(
            Arrival(
                at=at,
                index=i,
                owner=owner,
                card=Card(
                    item="一份饭" if category_of(pickup) == "带饭" else "东西",
                    pickup=pickup,
                    dropoff=dropoff,
                    deadline=f"{int(minutes // 60):02d}:{int(minutes % 60):02d}",
                    fee=max(1, min(50, fee)),
                    goods=[0, 12, 15, 20][int(chance(i, "goods") * 4)] if buying else 0,
                ),
            )
        )
    arrivals.sort(key=lambda a: a.at)
    for index, arrival in enumerate(arrivals):
        arrival.index = index
    return arrivals


def shuffled_rank(
    original: Callable[..., list[matching.Candidate]],
) -> Callable[..., list[matching.Candidate]]:
    def rank(
        students: Any, offer: Any, now: Any, exclude: Any, stars: Any = None
    ) -> list[matching.Candidate]:
        ranked = original(students, offer, now, exclude, stars)
        return sorted(ranked, key=lambda c: chance(c.student.id, offer.pickup, offer.deadline, "shuffle"))

    return rank


def main() -> int:
    parser = argparse.ArgumentParser(description="仿真一天的校园互助，比较几种问人的做法")
    parser.add_argument("--errands", type=int, default=200)
    parser.add_argument("--arms", nargs="*", default=[arm.name for arm in ARMS])
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "实测-仿真.json")
    args = parser.parse_args()

    defaults = (matching.ROUND_SIZE, matching.MAX_ROUNDS, matching.rank)
    results = []
    roster: list[tuple[str, str]] = []
    for arm in ARMS:
        if arm.name not in args.arms:
            continue
        matching.rank = shuffled_rank(defaults[2]) if arm.shuffle else defaults[2]  # type: ignore[assignment]
        campus = Campus(arm=arm, arrivals=[])
        campus.open()
        try:
            roster = roster or [(p["id"], p["dorm"]) for p in campus.people.values()]
            campus.arrivals = plan(args.errands, roster)
            campus.run()
            results.append(campus.report())
        finally:
            campus.close()
            matching.ROUND_SIZE, matching.MAX_ROUNDS, matching.rank = defaults  # type: ignore[assignment]
        print(json.dumps(results[-1], ensure_ascii=False), file=sys.stderr)
    output = {
        "说明": (
            f"同一批 {args.errands} 张单、同一批随机数，几种问人的做法各跑一遍。"
            "行为参数是作者定的假设，见 tools/simulate.py 开头。"
        ),
        "假设": {
            "公开作息有空时真有空的概率": TRULY_FREE[True],
            "公开作息在忙时真有空的概率": TRULY_FREE[False],
            "接了单没去的比例": NO_SHOW,
            "送达后提异议的比例": DISPUTE,
            "主人回话时间": "对数正态，中位数 25 秒；90 秒不回按没看到",
            "没有建模": "主人此刻的真实位置和去向、熟人关系、恶意行为",
        },
        "结果": results,
    }
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))
    clean = all(r["核对"]["账平"] and r["核对"]["授权书_验不过的"] == 0 for r in results)
    return 0 if clean and results else 1


if __name__ == "__main__":
    sys.exit(main())
