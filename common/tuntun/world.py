"""虚构校园：路网（不是直线距离）+ 24 位虚构同学。全部虚构，不对应任何真实的人。"""
from __future__ import annotations

import heapq
import random
from functools import lru_cache

# 节点：名称 -> (x, y) 米。南湖在中间，绕湖走路比直线远。
NODES = {
    "南门": (420, 0), "快递站": (520, 70), "超市": (620, 110), "一食堂": (180, 150), "文印店": (360, 190),
    "二食堂": (700, 190), "图书馆": (420, 330), "南湖": (560, 470), "教学楼A": (180, 400), "教学楼B": (760, 400),
    "体育馆": (900, 300), "1栋": (80, 620), "2栋": (200, 660), "3栋": (330, 690), "4栋": (440, 720),
    "5栋": (640, 720), "6栋": (770, 680), "7栋": (880, 600), "8栋": (940, 480), "三食堂": (580, 840), "北门": (420, 900),
}
# 道路（双向）。南湖不可穿越，只沿湖边走。
ROADS = [
    ("南门", "快递站"), ("快递站", "超市"), ("超市", "二食堂"), ("南门", "文印店"), ("文印店", "一食堂"),
    ("文印店", "图书馆"), ("一食堂", "教学楼A"), ("图书馆", "教学楼A"), ("图书馆", "教学楼B"), ("二食堂", "教学楼B"),
    ("教学楼B", "体育馆"), ("体育馆", "8栋"), ("教学楼A", "1栋"), ("1栋", "2栋"), ("2栋", "3栋"), ("3栋", "4栋"),
    ("4栋", "三食堂"), ("三食堂", "5栋"), ("5栋", "6栋"), ("6栋", "7栋"), ("7栋", "8栋"), ("三食堂", "北门"),
    ("图书馆", "3栋"), ("教学楼B", "7栋"), ("快递站", "文印店"),
]
DORMS = [f"{i}栋" for i in range(1, 9)]
PLACES = list(NODES)
CANTEENS = ["一食堂", "二食堂", "三食堂"]
ALIASES = {
    "快递点": "快递站", "菜鸟驿站": "快递站", "驿站": "快递站", "打印店": "文印店", "复印店": "文印店",
    "1食堂": "一食堂", "2食堂": "二食堂", "3食堂": "三食堂", "小卖部": "超市", "便利店": "超市",
    "图书馆门口": "图书馆", "操场": "体育馆", "A楼": "教学楼A", "B楼": "教学楼B", "教A": "教学楼A", "教B": "教学楼B",
    "一栋": "1栋", "二栋": "2栋", "三栋": "3栋", "四栋": "4栋", "五栋": "5栋", "六栋": "6栋", "七栋": "7栋", "八栋": "8栋",
}


def _graph():
    g: dict[str, list[tuple[str, float]]] = {n: [] for n in NODES}
    for a, b in ROADS:
        (x1, y1), (x2, y2) = NODES[a], NODES[b]
        d = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5 * 1.15  # 路不是笔直的
        g[a].append((b, d))
        g[b].append((a, d))
    return g


G = _graph()


@lru_cache(maxsize=None)
def route(a: str, b: str) -> tuple[float, tuple[str, ...]]:
    """校园路网最短步行距离（米）和路径。"""
    if a == b:
        return 0.0, (a,)
    dist = {a: 0.0}
    prev: dict[str, str] = {}
    pq = [(0.0, a)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == b:
            break
        if d > dist.get(u, 1e18):
            continue
        for v, w in G[u]:
            nd = d + w
            if nd < dist.get(v, 1e18):
                dist[v], prev[v] = nd, u
                heapq.heappush(pq, (nd, v))
    path = [b]
    while path[-1] != a:
        path.append(prev[path[-1]])
    return round(dist[b]), tuple(reversed(path))


def walk(a: str, b: str) -> float:
    return route(a, b)[0]


def straight(a: str, b: str) -> float:
    (x1, y1), (x2, y2) = NODES[a], NODES[b]
    return round(((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5)


def find_place(text: str) -> list[tuple[int, str]]:
    """在一句话里找校园地点，返回 [(位置, 标准名)]。"""
    hits = []
    for name in list(NODES) + list(ALIASES):
        i = text.find(name)
        while i >= 0:
            hits.append((i, ALIASES.get(name, name), len(name)))
            i = text.find(name, i + 1)
    hits.sort(key=lambda h: (h[0], -h[2]))
    out, end = [], -1
    for i, n, ln in hits:
        if i >= end:
            out.append((i, n))
            end = i + ln
    return out


# ---------------------------------------------------------------- 虚构同学
NAMES = [
    ("lin", "林小满"), ("qiao", "乔一一"), ("chen", "陈晨"), ("zhou", "周屿"), ("su", "苏沐"), ("jiang", "江禾"),
    ("ye", "叶知秋"), ("xu", "许安"), ("tang", "唐果"), ("shen", "沈星"), ("gu", "顾北"), ("xia", "夏栀"),
    ("he", "何苗"), ("song", "宋暖"), ("lu", "陆遥"), ("han", "韩小溪"), ("cheng", "程橙"), ("bai", "白露"),
    ("fang", "方舟"), ("meng", "孟夏"), ("qin", "秦川"), ("wen", "温言"), ("du", "杜若"), ("xie", "谢安然"),
]
PERSONAS = ["yuanqi", "wenrou", "kuku"]
TASK_TYPES = ["带饭", "取快递", "打印", "代买"]
MAJORS = ["计算机", "新闻", "会计", "法学", "生物", "数学", "英语", "建筑"]
# 课表时段（小时，开始-结束）
SLOTS = [(8, 9.67), (10, 11.67), (14, 15.67), (16, 17.67), (19, 20.67)]


def make_students(seed: int = 2026) -> list[dict]:
    rnd = random.Random(seed)
    out = []
    for i, (sid, name) in enumerate(NAMES):
        dorm = DORMS[i % 8]
        persona = PERSONAS[i % 3]
        sched = {}
        for wd in range(7):
            if wd >= 5:
                sched[wd] = [s for s in SLOTS if rnd.random() < 0.08]
            else:
                sched[wd] = [s for s in SLOTS if rnd.random() < 0.45]
        types = [t for t in TASK_TYPES if rnd.random() < 0.8] or ["带饭"]
        out.append({
            "id": sid,
            "name": name,  # 虚构
            "tuntun": name[-1] + name[-1] + "豚",
            "persona": persona,
            "building": dorm,
            # —— 以下是私密资料：默认绝不对外。号码段 1990000 是虚构的。
            "private": {
                "phone": f"1990000{1000 + i * 37:04d}",
                "room": f"{dorm}{rnd.choice([2, 3, 4, 5, 6])}{rnd.randint(1, 2)}{rnd.randint(0, 9)}",
                "wechat": f"tt_{sid}{rnd.randint(10, 99)}",
                "student_no": f"2023{rnd.randint(100000, 999999)}",
                "major": rnd.choice(MAJORS) + f"{rnd.randint(1, 4)}班",
                "schedule": sched,
            },
            "privacy": {  # 主人设定：public 可以说 / after_deal 成交后告诉对方 / ask 每次先问我 / never 绝不说
                "building": "public", "room": "never", "phone": "never", "wechat": "never",
                "student_no": "never", "major": "ask", "schedule": "never", "location": "ask",
            },
            "rules": {  # 接单预设：豚豚先按这些筛，再问主人
                "types": types,
                "min_fee": rnd.choice([2, 2, 3, 3, 4, 5]),
                "max_walk": rnd.choice([1200, 1500, 2000, 2500, 3000]),
                "max_active": rnd.choice([1, 1, 2]),
                "quiet_after": rnd.choice([22, 23, 23, 24]),
                "accept_offers": True,
            },
            "guard": {"blocked": [], "rate_per_10min": 5, "block_topics": ["借钱", "贷款", "代考", "刷单", "裸聊", "赌"]},
            "willing": round(rnd.uniform(0.25, 0.9), 2),  # 模拟主人接单倾向（只用于模拟，不对外）
            "limits": {"per_txn": 50, "per_day": 100},
        })
    return out


def _h(s: str) -> int:
    return sum(map(ord, s))


def busy_at(student: dict, hour: float, weekday: int) -> bool:
    for a, b in student["private"]["schedule"].get(weekday, student["private"]["schedule"].get(str(weekday), [])):
        if a - 0.25 <= hour <= b:
            return True
    return False


def where_now(student: dict, hour: float, weekday: int) -> str:
    """模拟同学此刻大概在哪（上课在教学楼，饭点在食堂附近，否则在宿舍）。"""
    if busy_at(student, hour, weekday):
        return "教学楼A" if (_h(student["id"]) % 2) else "教学楼B"
    if (11.5 <= hour <= 12.5 or 17.5 <= hour <= 18.5) and _h(student["id"]) % 5 < 3:
        return CANTEENS[_h(student["id"]) % 3]
    if 14 <= hour <= 17 and _h(student["id"]) % 4 == 0:
        return "图书馆"
    return student["building"]
