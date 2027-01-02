"""虚构的校园和 24 位虚构同学。没有任何真实学生信息：姓名是编的，没有学号、电话、照片。

距离按校园里的横平竖直走法估算（不是直线），每分钟走 75 米。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from order11.models import Student

WALK_SPEED = 75  # 米/分钟

# 地点：名字 → (东西向米数, 南北向米数, 这里能办什么事)
PLACES: dict[str, tuple[int, int, str]] = {
    "一食堂": (200, 300, "带饭"),
    "二食堂": (600, 350, "带饭"),
    "清真食堂": (420, 120, "带饭"),
    "菜鸟驿站": (380, 520, "取快递"),
    "校内超市": (520, 240, "代买"),
    "图书馆": (400, 380, "其他"),
    "东1舍": (760, 260, ""),
    "东2舍": (820, 330, ""),
    "东3舍": (760, 420, ""),
    "东4舍": (840, 480, ""),
    "西1舍": (60, 220, ""),
    "西2舍": (40, 340, ""),
    "西3舍": (100, 440, ""),
    "西4舍": (60, 540, ""),
}
DORMS = [name for name in PLACES if name.endswith("舍")]
PICKUPS = [name for name, (_, _, kind) in PLACES.items() if kind]
DROPOFFS = [*DORMS, "图书馆"]  # 可以送达的地点：宿舍楼和图书馆
CATEGORIES = ("带饭", "取快递", "代买", "其他")  # 主人可以开放给豚豚的几类事


def category_of(pickup: str) -> str:
    return PLACES.get(pickup, (0, 0, "其他"))[2] or "其他"


def walk_minutes(a: str, b: str) -> int:
    """从 a 走到 b 要几分钟；不认识的地点按校园中心算。"""
    ax, ay, _ = PLACES.get(a, (420, 330, ""))
    bx, by, _ = PLACES.get(b, (420, 330, ""))
    return max(1, round((abs(ax - bx) + abs(ay - by)) / WALK_SPEED))


@dataclass(frozen=True, slots=True)
class Seed:
    name: str
    dorm: str
    persona: str
    bio: str
    free: tuple[int, int]  # 哪个时段有空（整点，含头不含尾）
    min_fee: int
    max_walk: int
    accepts: tuple[str, ...]


ALL_DAY = (7, 23)
_S = Seed
SEEDS: list[Seed] = [
    _S("林小满", "东1舍", "warm", "大二，常去二食堂，乐于助人", ALL_DAY, 2, 12, ("带饭", "取快递", "代买")),
    _S("周屿", "东1舍", "brief", "大三，准备考研，图书馆常驻", (11, 14), 3, 8, ("带饭",)),
    _S("陈可乐", "东2舍", "playful", "大一，话多，跑得快", ALL_DAY, 2, 15, ("带饭", "取快递", "代买")),
    _S("许一诺", "东2舍", "brief", "大四，实习中，只有晚上在校", (18, 23), 4, 10, ("取快递", "代买")),
    _S("沈星河", "东3舍", "warm", "大二，校队的，下午训练", (7, 14), 2, 14, ("带饭", "代买")),
    _S("唐果", "东3舍", "playful", "大一，零食爱好者", ALL_DAY, 3, 10, ("带饭", "代买")),
    _S("顾北", "东4舍", "brief", "大三，骑车上课", ALL_DAY, 3, 18, ("取快递", "代买")),
    _S("夏栀", "东4舍", "warm", "大二，社团部长，中午开会", (16, 23), 2, 12, ("带饭", "取快递")),
    _S("江一帆", "西1舍", "playful", "大一，篮球场常客", ALL_DAY, 2, 14, ("带饭", "取快递", "代买")),
    _S("苏念", "西1舍", "warm", "大三，做家教，周中下午不在", (7, 13), 3, 10, ("带饭",)),
    _S("程野", "西2舍", "brief", "大四，毕设中", (11, 20), 5, 8, ("带饭", "代买")),
    _S("白鹿", "西2舍", "warm", "大二，常去一食堂", ALL_DAY, 2, 12, ("带饭", "取快递", "代买")),
    _S("叶舟", "西3舍", "playful", "大一，摄影社", (12, 22), 3, 12, ("取快递", "代买")),
    _S("宋晚", "西3舍", "warm", "大三，图书馆勤工助学", (7, 12), 2, 10, ("带饭", "其他")),
    _S("陆川", "西4舍", "brief", "大二，外卖重度用户", ALL_DAY, 4, 15, ("带饭", "取快递")),
    _S("温言", "西4舍", "warm", "大一，慢热但靠谱", ALL_DAY, 2, 10, ("带饭", "代买", "其他")),
    _S("韩笑", "东1舍", "playful", "大二，段子手", (10, 22), 2, 12, ("带饭", "取快递", "代买")),
    _S("秦朗", "东2舍", "brief", "大三，晨跑党，早睡", (7, 18), 3, 14, ("带饭", "取快递")),
    _S("方糖", "东3舍", "warm", "大一，清真食堂常客", ALL_DAY, 2, 12, ("带饭", "代买")),
    _S("孟夏", "东4舍", "playful", "大二，轮滑社", (12, 23), 3, 16, ("取快递", "代买", "其他")),
    _S("谢安", "西1舍", "brief", "大四，考公复习", (11, 13), 5, 6, ("带饭",)),
    _S("罗伊", "西2舍", "warm", "大二，志愿者", ALL_DAY, 1, 12, ("带饭", "取快递", "代买", "其他")),
    _S("姜茶", "西3舍", "playful", "大一，奶茶测评博主", (14, 23), 3, 12, ("带饭", "代买")),
    _S("岳澜", "西4舍", "brief", "大三，实验室常驻", (11, 14), 4, 10, ("带饭", "取快递")),
]


def seed_students(session: Session) -> list[Student]:
    """第一次启动时写入虚构同学，返回新写入的（已有数据就不动，返回空）。起始积分由调用方按流水发。"""
    if session.scalar(select(Student.id).limit(1)) is not None:
        return []
    students = [
        Student(
            id=f"s{index:02d}",
            name=seed.name,
            dorm=seed.dorm,
            persona=seed.persona,
            bio=seed.bio,
            free_hours=list(range(*seed.free)),
            min_fee=seed.min_fee,
            max_walk=seed.max_walk,
            accepts=list(seed.accepts),
        )
        for index, seed in enumerate(SEEDS, 1)
    ]
    session.add_all(students)
    return students


def seed_names() -> set[str]:
    """本站虚构同学的名字。外部豚豚登记时不能和他们重名。"""
    return {seed.name for seed in SEEDS}
