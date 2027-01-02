"""找谁帮忙：给每位同学打分并说出理由。全部是确定的计算，不经过大模型，主人和评委都能核对。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from order11.errand import Offer
from order11.models import Student
from order11.world import category_of, walk_minutes

ROUND_SIZE = 3  # 每轮最多问几个人，不群发打扰
MAX_ROUNDS = 4
NEGOTIABLE = 3  # 出价比对方底线低这么多以内，豚豚会去问主人要不要还价


@dataclass(frozen=True, slots=True)
class Candidate:
    student: Public
    score: float
    reasons: list[str]


def route_minutes(student: Student, offer: Offer) -> int:
    """从他的宿舍出发，去取东西，再送到交接点，一共走几分钟。"""
    return walk_minutes(student.dorm, offer.pickup) + walk_minutes(offer.pickup, offer.dropoff)


def due_at(deadline: str, now: datetime) -> datetime:
    """任务卡上只写几点几分。它指的是 ``now`` 之后的下一个这个时刻：23:50 说“零点十分前”是二十分钟后。"""
    hour, minute = map(int, deadline.split(":"))
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return due if due > now else due + timedelta(days=1)


def minutes_left(due: datetime, now: datetime) -> int:
    return int((due - now).total_seconds() // 60)


def rule_check(
    student: Student, offer: Offer, now: datetime, due: datetime, *, owner_present: bool = False
) -> str | None:
    """豚豚按主人预设的规则先筛一遍。返回被哪一条挡下（见 ``BLOCKS``）；None 表示规则允许，可以去问主人。

    挡下的原因只记在本站、给这位主人自己看，不会告诉来问的人（对外不接只有一种说法，见 errand.Decline）。
    “通常有空的钟点”这一条：主人此刻就在线上（有真人认领）时不拦，问一声；没人认领的虚构同学按作息办。
    """
    category = category_of(offer.pickup)
    if category not in student.accepts:
        return "category"
    detour = route_minutes(student, offer)
    if detour > student.max_walk:
        return "walk"
    if offer.fee < student.min_fee - NEGOTIABLE:
        return "price"
    if detour > minutes_left(due, now):
        return "late"
    if not owner_present and now.hour not in student.free_hours:
        return "hours"
    return None


# 规矩挡下的几种情况，给主人自己看的说法
BLOCKS = {
    "category": "这类事你没开放",
    "walk": "要走的路超过你设的上限",
    "price": "跑腿费比你的底线低太多",
    "late": "来回的时间赶不上对方要的钟点",
    "hours": "这个钟点你不接单",
}


@dataclass(frozen=True, slots=True)
class Public:
    """排候选人时能看到的一位同学：只有他愿意公开的信息。类型上就拿不到底价、最远距离和接哪类事。"""

    id: str
    dorm: str
    free_hours: tuple[int, ...]
    reachable: bool  # 本站的同学，或者留了 A2A 地址的外部豚豚

    @classmethod
    def of(cls, student: Student) -> Public:
        return cls(
            id=student.id,
            dorm=student.dorm,
            free_hours=tuple(student.free_hours),
            reachable=not student.external or bool(student.endpoint),
        )


def rank(
    students: list[Public],
    offer: Offer,
    now: datetime,
    exclude: set[str],
    stars: dict[str, float | None] | None = None,
) -> list[Candidate]:
    """按“顺路程度、通常有没有空、口碑”排序。只排不筛：筛是对方豚豚的事，我们看不到别人的底线。

    用到的都是对方愿意公开的信息（住哪栋楼、通常什么时段有空、历史评价）；
    对方的最低跑腿费、最多走多远、接哪类事是私下的规则，``Public`` 里根本没有这几项。
    几项的分量：多走一分钟扣 4 分；这个时段通常有空加 20；同楼加 15；口碑每高一星加 10（4 星为零点）。
    """
    candidates = []
    for student in students:
        if student.id in exclude or not student.reachable:
            continue
        detour = walk_minutes(student.dorm, offer.pickup) + walk_minutes(offer.pickup, offer.dropoff)
        free = now.hour in student.free_hours
        same_dorm = student.dorm == offer.dropoff
        score: float = 100 - detour * 4 + (20 if free else 0) + (15 if same_dorm else 0)
        reasons = [f"来回约 {detour} 分钟"]
        if same_dorm:
            reasons.append(f"和你同在{student.dorm}")
        reasons.append("这个时段通常有空" if free else "这个时段通常在忙")
        star = (stars or {}).get(student.id)
        if star is not None:
            score += (star - 4) * 10  # 4 星不加不减，5 星加 10，3 星减 10
            reasons.append(f"历史评价 {star} 星")
        candidates.append(Candidate(student, score, reasons))
    return sorted(candidates, key=lambda c: (-c.score, c.student.id))
