"""找谁帮忙：给每位同学打分并说出理由。全部是确定的计算，不经过大模型，主人和评委都能核对。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from order11.errand import Offer
from order11.models import Student
from order11.world import category_of, walk_minutes

ROUND_SIZE = 3  # 每轮最多问几个人，不群发打扰
MAX_ROUNDS = 4
NEGOTIABLE = 3  # 出价比对方底线低这么多以内，豚豚会去问主人要不要还价


@dataclass(frozen=True, slots=True)
class Candidate:
    student: Student
    score: float
    reasons: list[str]


def route_minutes(student: Student, offer: Offer) -> int:
    """从他的宿舍出发，去取东西，再送到交接点，一共走几分钟。"""
    return walk_minutes(student.dorm, offer.pickup) + walk_minutes(offer.pickup, offer.dropoff)


def minutes_left(offer: Offer, now: datetime) -> int:
    hour, minute = map(int, offer.deadline.split(":"))
    return (hour * 60 + minute) - (now.hour * 60 + now.minute)


def rule_check(student: Student, offer: Offer, now: datetime) -> str | None:
    """豚豚按主人预设的规则先筛一遍。返回不接的原因；None 表示规则允许，可以去问主人。"""
    category = category_of(offer.pickup)
    if category not in student.accepts:
        return f"主人没有开放“{category}”这类帮忙"
    detour = route_minutes(student, offer)
    if detour > student.max_walk:
        return f"来回要走 {detour} 分钟，超过主人设的 {student.max_walk} 分钟"
    if offer.fee < student.min_fee - NEGOTIABLE:
        return f"跑腿费 {offer.fee} 分，离主人设的底线 {student.min_fee} 分差太多"
    if detour > minutes_left(offer, now):
        return f"来回要 {detour} 分钟，赶不上 {offer.deadline}"
    return None


def rank(
    students: list[Student],
    offer: Offer,
    now: datetime,
    exclude: set[str],
    stars: dict[str, float | None] | None = None,
) -> list[Candidate]:
    """按“顺路程度、通常有没有空、口碑”排序。只排不筛：筛是对方豚豚的事，我们看不到别人的底线。

    用到的都是对方愿意公开的信息（住哪栋楼、通常什么时段有空、历史评价）；
    对方的最低跑腿费、最多走多远、接哪类事是私下的规则，这里读不到，也不该读。
    """
    candidates = []
    for student in students:
        if student.id in exclude or (student.external and not student.endpoint):
            continue
        detour = route_minutes(student, offer)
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
