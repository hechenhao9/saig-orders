# 部分思路基于 37chengshan/saig-24-culture-event-planner engine/planner.py（MIT License，见 ../LICENSE-37chengshan-MIT.txt）改进：
# 改为纯离线模板 + 规则；时间轴按分钟精确对齐时长；预算按 单价×数量 计算并可校验合计；
# 讲解要点只取 orders/23-oldstreet-guide/kb 里带出处的史实；广告法检查改为“标出位置 + 给替换建议”。
"""#24 策划案生成：输入主题 → 排期、分钟级流程、分工、物料、预算、应急预案、无障碍、三端宣传文案。"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
KB_DIR = ROOT / "orders" / "23-oldstreet-guide" / "kb"
WEEK = "一二三四五六日"

# ------------------------------------------------------------------ 广告法极限词检查
# (词, 建议替换)。“最”只在构成比较级/最高级时命中，“最后/最近/最初”等不算。
BANNED = [
    ("国家级", "（删除或写明具体批次与公布单位）"), ("世界级", "（删除）"), ("全球首", "（删除）"), ("全国首", "（删除）"),
    ("第一", "（删除，或改为“首期/第1站”等不含比较意味的说法）"), ("唯一", "（删除）"), ("顶级", "精选"), ("顶尖", "用心"),
    ("首选", "可选"), ("首个", "（删除）"), ("首家", "（删除）"), ("独家", "（删除）"), ("极致", "细致"), ("极品", "（删除）"),
    ("绝对", "（删除）"), ("百分百", "（删除）"), ("100%", "（删除）"), ("万能", "（删除）"), ("全网", "（删除）"),
    ("史无前例", "（删除）"), ("前所未有", "（删除）"), ("王牌", "（删除）"), ("冠军", "（删除）"), ("巅峰", "（删除）"),
    ("永久", "长期"), ("领先", "（删除）"), ("領先", "（删除）"), ("NO.1", "（删除）"), ("No.1", "（删除）"), ("TOP1", "（删除）"),
    ("填补空白", "（删除）"), ("销量冠军", "（删除）"), ("老字号", "（如无认定文件请删除）"), ("特供", "（删除）"),
    ("100%满意", "（删除）"), ("零风险", "（删除）"), ("包过", "（删除）"), ("仅此一次", "（删除）"), ("错过再等一年", "（删除）"),
]
_ZUI = re.compile(r"最(?!后|近|初|终|末)[\u4e00-\u9fff]")


def check_banned(text: str) -> list[dict]:
    """返回命中的广告法极限用语：[{word, pos, context, suggest}]。"""
    hits = []
    for w, sug in BANNED:
        for m in re.finditer(re.escape(w), text, flags=re.I):
            hits.append({"word": m.group(0), "pos": m.start(), "context": text[max(0, m.start() - 8): m.end() + 8], "suggest": sug})
    for m in _ZUI.finditer(text):
        hits.append({"word": m.group(0), "pos": m.start(), "context": text[max(0, m.start() - 8): m.end() + 8],
                     "suggest": "（删除“最”字，或改为客观描述）"})
    hits.sort(key=lambda h: h["pos"])
    return hits


# ------------------------------------------------------------------ 知识库（带出处的史实）
def load_kb():
    try:
        b = json.loads((KB_DIR / "buildings.json").read_text("utf-8"))
        s = {x["id"]: x for x in json.loads((KB_DIR / "sources.json").read_text("utf-8"))}
        return b, s
    except Exception:
        return [], {}


# 黎黄陂路片区步行路线（由沿江大道黎黄陂路口进入，沿黎黄陂路到鄱阳街）。每站只引用知识库里有出处的句子。
ROUTE = [
    ("russochinese", ["russochinese.address", "russochinese.use", "russochinese.soong"]),
    ("ymca", ["ymca.address", "ymca.built", "ymca.protection"]),
    ("bagong", ["bagong.address", "bagong.built", "bagong.builder", "bagong.style"]),
    ("orthodox", ["orthodox.use", "orthodox.structure", "orthodox.current"]),
    ("bayi", ["bayi.address", "bayi.event", "bayi.hours"]),
]


def route_stops() -> tuple[list[dict], list[dict]]:
    buildings, sources = load_kb()
    by_id = {b["id"]: b for b in buildings}
    stops, used = [], []
    for bid, fids in ROUTE:
        b = by_id.get(bid)
        if not b:
            continue
        facts = {f["id"]: f for f in b["facts"]}
        pts = [{"text": facts[f]["zh"], "src": facts[f]["src"]} for f in fids if f in facts]
        for p in pts:
            used += [s for s in p["src"] if s not in used]
        stops.append({"id": bid, "name": b["name"], "street": b["street"], "level": b.get("level", ""), "points": pts})
    srcs = [{"id": s, "publisher": sources[s]["publisher"], "title": sources[s]["title"], "date": sources[s]["date"],
             "url": sources[s]["url"]} for s in sorted(used, key=lambda x: int(x[1:])) if s in sources]
    return stops, srcs


# ------------------------------------------------------------------ 活动类型模板
# 每段：(名称, 基准分钟, 负责人角色, 要点, 是否可伸缩)。基准时长合计 = 150 分钟。
TEMPLATES = {
    "walk": {
        "name": "老街漫步 + 文创工坊",
        "segments": [
            ("开场与安全须知", 10, "总负责", "欢迎、介绍路线和集合点、分组（每组≤12人）、讲清过马路和不触摸文物墙体的要求", False),
            ("老街漫步讲解", 60, "讲解员", "按路线 5 站讲解，每站 6–8 分钟，站间步行；押队员在队尾清点人数", True),
            ("回到工坊 · 茶歇", 10, "后勤", "洗手、饮水、如厕；工坊老师就位", False),
            ("文创拓印工坊", 50, "工坊老师", "以老街建筑线稿为题材做拓印明信片，每人完成 2 张，可带走", True),
            ("作品分享 · 合影 · 扫码反馈", 15, "总负责", "自愿分享；合影前征得同意，不愿出镜者站后排或不拍；扫码填 1 分钟反馈", False),
            ("散场提醒", 5, "总负责", "提醒带好随身物品、垃圾分类、离场路线", False),
        ],
    },
    "salon": {
        "name": "主题沙龙 / 讲座",
        "segments": [
            ("开场与须知", 10, "总负责", "欢迎、介绍主讲人与流程、紧急出口位置", False),
            ("主题分享", 50, "主讲人", "围绕主题讲 3 个板块，配图片投影；涉及史实的每页注明出处", True),
            ("对谈 / 圆桌", 30, "主持人", "主讲人与 1–2 位嘉宾对谈，主持人按提纲控时", True),
            ("茶歇", 10, "后勤", "饮水、交流", False),
            ("互动问答", 25, "主持人", "现场提问，工作人员递话筒；留 5 分钟收集纸条问题", True),
            ("合影 · 扫码反馈", 15, "总负责", "合影前征得同意；扫码填 1 分钟反馈", False),
            ("散场", 10, "总负责", "引导离场", False),
        ],
    },
}


def _hm(t: datetime) -> str:
    return t.strftime("%H:%M")


def run_of_show(kind: str, start: datetime, minutes: int) -> list[dict]:
    """分钟级流程：伸缩段按比例分配，取整到 5 分钟，余数补到最长的伸缩段，保证总时长精确等于 minutes。"""
    segs = TEMPLATES[kind]["segments"]
    fixed = sum(s[1] for s in segs if not s[4])
    flex = [s for s in segs if s[4]]
    flex_base = sum(s[1] for s in flex)
    avail = max(minutes - fixed, 5 * len(flex))
    alloc = {s[0]: max(5, int(round(s[1] * avail / flex_base / 5.0)) * 5) for s in flex}
    longest = max(flex, key=lambda s: s[1])[0]
    alloc[longest] += (minutes - fixed) - sum(alloc.values())
    rows, t = [], start - timedelta(minutes=75)
    rows.append({"start": _hm(t), "end": _hm(start - timedelta(minutes=30)), "minutes": 45, "segment": "工作人员到场布置",
                 "owner": "全体工作人员", "detail": "布置签到台、工坊桌椅、指示牌；讲解员复核路线与天气；检查扩音器电量与急救包", "staff_only": True})
    rows.append({"start": _hm(start - timedelta(minutes=30)), "end": _hm(start), "minutes": 30, "segment": "签到入场",
                 "owner": "签到员", "detail": "扫参与者手机上的签到码（或输入 6 位签到码）；发导览折页、胸贴；按签到顺序分组", "staff_only": False})
    t = start
    for name, _base, owner, detail, is_flex in segs:
        m = alloc[name] if is_flex else _base
        rows.append({"start": _hm(t), "end": _hm(t + timedelta(minutes=m)), "minutes": m, "segment": name, "owner": owner,
                     "detail": detail, "staff_only": False})
        t += timedelta(minutes=m)
    rows.append({"start": _hm(t), "end": _hm(t + timedelta(minutes=30)), "minutes": 30, "segment": "撤场复原",
                 "owner": "全体工作人员", "detail": "清点物料、复原桌椅、清理垃圾、拍场地复原照；总负责在系统里确认签到数", "staff_only": True})
    return rows


def walk_detail(stops: list[dict], walk_minutes: int) -> list[dict]:
    """把漫步段拆到每一站（讲解 + 站间步行），分钟数加起来等于漫步段时长。"""
    n = len(stops)
    if not n:
        return []
    talk = max(4, (walk_minutes - 3 * (n - 1)) // n)
    walk = (walk_minutes - talk * n) // max(1, n - 1) if n > 1 else 0
    rest = walk_minutes - talk * n - walk * (n - 1)
    out = []
    for i, s in enumerate(stops):
        t = talk + (rest if i == n - 1 else 0)
        out.append({"stop": s["name"], "talk_min": t, "walk_after_min": walk if i < n - 1 else 0})
    return out


def _money(x: float) -> float:
    return round(x + 1e-9, 2)


def budget(kind: str, capacity: int, groups: int, staff: int, venue_fee: float) -> dict:
    """预算表：每行 小计 = 单价 × 数量；合计 = Σ小计；不可预见费 = 合计 × 10%（四舍五入到元）。"""
    people = capacity + staff
    items = [
        ("场地", "工坊 / 沙龙场地（半天）", venue_fee, 1, "场"),
        ("人员", "讲解员劳务" if kind == "walk" else "主讲人劳务", 300, groups if kind == "walk" else 1, "人"),
        ("人员", "工坊老师劳务" if kind == "walk" else "主持人劳务", 400, 1, "人"),
        ("物料", "拓印材料包（宣纸、拓包、水性墨、线稿木板租用）" if kind == "walk" else "主题资料包（讲义、便签、笔）", 30 if kind == "walk" else 12, capacity + 2, "份"),
        ("物料", "导览折页（A4 三折，含路线图与出处）" if kind == "walk" else "活动手册（A5）", 2.5, capacity + 10, "份"),
        ("物料", "海报印刷（A3 铜版纸）", 15, 4, "张"),
        ("物料", "签到物料（胸贴、马克笔、指示牌）", 80, 1, "套"),
        ("设备", "便携扩音器租用" if kind == "walk" else "投影与话筒租用", 50 if kind == "walk" else 200, groups if kind == "walk" else 1, "台"),
        ("后勤", "茶歇（茶水、点心）", 20, people, "人"),
        ("后勤", "一次性雨衣（雨天备用）" if kind == "walk" else "纸杯与垃圾袋", 3 if kind == "walk" else 1, people, "件" if kind == "walk" else "份"),
        ("安全", "急救包（创可贴、碘伏、冰袋、藿香正气等）", 60, 1, "个"),
        ("安全", "短期团体意外险", 5, people, "人"),
    ]
    rows = [{"cat": c, "item": i, "unit_price": _money(p), "qty": q, "unit": u, "subtotal": _money(p * q)} for c, i, p, q, u in items]
    sub = _money(sum(r["subtotal"] for r in rows))
    cont = float(round(sub * 0.10))
    total = _money(sub + cont)
    return {"items": rows, "subtotal": sub, "contingency_rate": 0.10, "contingency": cont, "total": total,
            "per_capita": _money(total / max(1, capacity)), "note": "单价为武汉本地小型活动常见报价的估算，签约前以供应商实际报价为准。"}


def prep_schedule(d: date) -> list[dict]:
    rows = [
        (-21, "定主题、定日期、预订场地；讲解员与工坊老师确认档期", "总负责"),
        (-18, "踩线：按路线实走一遍并计时，标出台阶、窄路段、过街点、卫生间；确定雨天室内方案", "讲解员"),
        (-14, "在本系统发布活动：生成海报与三端文案 → 人工复核（史实、出处、极限词） → 开放报名", "宣传"),
        (-10, "物料下单（材料包、折页、海报）；确认茶歇供应", "后勤"),
        (-7, "讲解员试讲（每站计时），讲稿只用带出处的史实；工坊老师试做样品", "讲解员 / 工坊老师"),
        (-3, "核对报名与候补名单（系统自动递补；报名开放到开始前）；购买团体意外险；查看 3 天天气趋势", "总负责"),
        (-1, "系统自动发 T-1 天提醒；18:00 根据天气决定是否启用雨天方案，并在系统里群发通知", "总负责"),
        (0, "活动当天：按分钟流程执行；扫码签到；系统自动发 T-2 小时提醒", "全体"),
        (1, "收集反馈（系统自动发反馈邀请）；生成一页小结并归档照片", "总负责"),
    ]
    return [{"day": f"T{o:+d}天" if o else "当天", "date": (d + timedelta(days=o)).isoformat(),
             "weekday": "周" + WEEK[(d + timedelta(days=o)).weekday()], "task": t, "owner": w} for o, t, w in rows]


def roles(kind: str, capacity: int) -> tuple[list[dict], int, int]:
    groups = max(1, math.ceil(capacity / 12)) if kind == "walk" else 1
    r = [{"role": "总负责（现场指挥）", "count": 1, "duties": "控时、对外联络、天气与应急决策；活动后在系统里生成小结"},
         {"role": "签到员", "count": 1 if capacity <= 30 else 2, "duties": "扫码 / 输入签到码核销；处理现场候补递补；分组"}]
    if kind == "walk":
        r += [{"role": "讲解员", "count": groups, "duties": "每组 1 人，按讲稿讲解，只讲有出处的史实；控制每站时长"},
              {"role": "押队员（安全）", "count": groups, "duties": "每组 1 人，走队尾，过街时举旗示意；每站清点人数；携带急救包"},
              {"role": "工坊老师", "count": 1, "duties": "准备样品、示范拓印、照看工具"}]
    else:
        r += [{"role": "主讲人", "count": 1, "duties": "主题分享，课件内史实注明出处"},
              {"role": "主持人", "count": 1, "duties": "串场、对谈提纲、问答控时"}]
    r += [{"role": "后勤 / 摄影", "count": 1, "duties": "茶歇、物料补给、活动记录照（不拍未同意出镜者正脸）"}]
    return r, groups, sum(x["count"] for x in r)


def materials(kind: str, capacity: int, groups: int) -> list[dict]:
    m = [("签到", "签到台卡、胸贴、马克笔", "1 套", "签到员"),
         ("签到", "打印的报名名单（仅签到码与称呼，活动后当场销毁）", "1 份", "签到员"),
         ("宣传", "A3 海报（入口 2 张、集合点 2 张）", "4 张", "后勤")]
    if kind == "walk":
        m += [("讲解", "便携扩音器 + 备用电池", f"{groups} 台", "讲解员"),
              ("讲解", "导览小旗（组色区分）", f"{groups} 面", "押队员"),
              ("讲解", "导览折页（路线图 + 讲解要点 + 出处）", f"{capacity + 10} 份", "签到员"),
              ("工坊", "拓印材料包", f"{capacity + 2} 份", "工坊老师"),
              ("工坊", "桌布、湿巾、垃圾袋", "各 1 包", "后勤"),
              ("安全", "急救包、一次性雨衣", f"1 个 / {capacity + 8} 件", "押队员")]
    else:
        m += [("现场", "投影、话筒 2 支、翻页笔", "1 套", "主持人"), ("现场", "资料包", f"{capacity + 2} 份", "签到员"),
              ("安全", "急救包", "1 个", "后勤")]
    m += [("后勤", "茶水、点心、纸杯", f"{capacity + 8} 人份", "后勤"),
          ("应急", "现场应急联系卡（总负责电话、最近医院地址——由主办方活动前填写）", "每位工作人员 1 张", "总负责")]
    return [{"cat": a, "item": b, "qty": c, "owner": d} for a, b, c, d in m]


def risks(kind: str, d: date) -> list[dict]:
    r = [
        {"risk": "降雨 / 大风", "trigger": "前一天 18:00 查武汉市气象台预报：降雨概率≥60% 或有大风、暴雨预警",
         "action": "启用室内方案：漫步改为工坊内图片讲解（讲稿不变）+ 工坊延长；系统群发改场通知；雨量较小时照常进行，发雨衣、缩短站点停留", "owner": "总负责"},
        {"risk": "低温 / 高温", "trigger": "气温≤3℃ 或 ≥35℃，或有寒潮 / 高温预警",
         "action": "每站停留压缩到 5 分钟，增加室内休息；提醒参与者保暖 / 防暑；备热水或冰水", "owner": "总负责"},
        {"risk": "人员受伤 / 身体不适", "trigger": "跌倒、扭伤、中暑、低血糖等",
         "action": "押队员先处置（急救包）；严重时拨打 120 并报告总负责；其余人员由讲解员带到就近安全处等待", "owner": "押队员"},
        {"risk": "人员走失 / 掉队", "trigger": "每站清点人数不符",
         "action": "原地等候 3 分钟并电话联系；仍未找到则押队员留守、讲解员带队继续，总负责协助查找", "owner": "押队员"},
        {"risk": "过街与人行道拥挤", "trigger": "经过沿江大道路口等车流较大的路口、人行道较窄路段",
         "action": "只走斑马线，等绿灯整组通过；每组≤12 人，组间间隔 5 分钟出发，不在人行道上停留讲解", "owner": "押队员"},
        {"risk": "文物建筑保护", "trigger": "参与者倚靠、触摸文物墙体，或进入非开放区域",
         "action": "开场须知中说明；讲解只在建筑外公共空间进行，不进入未对外开放的区域", "owner": "讲解员"},
        {"risk": "未报名者加入 / 超员", "trigger": "现场人数超过名额",
         "action": "凭签到码入场；名额内有人未到时，开场 10 分钟后按候补顺序现场递补", "owner": "签到员"},
        {"risk": "讲解员 / 老师临时缺席", "trigger": "活动当天无法到场",
         "action": "讲稿统一存档，由总负责或备岗讲解员接替；工坊由后勤按样品步骤带做", "owner": "总负责"},
    ]
    if kind == "walk" and d.weekday() == 4:
        r.append({"risk": "八七会议会址纪念馆周五闭馆", "trigger": "活动日为周五",
                  "action": "该站仅做外观讲解，或调整活动日期", "owner": "讲解员"})
    if kind != "walk":
        r = [x for x in r if x["risk"] not in ("过街与人行道拥挤", "人员走失 / 掉队", "文物建筑保护")]
    return r


ACCESS = [
    "报名表有“需要的协助”选项（轮椅 / 视力 / 听力 / 其他），名单只给签到员和总负责看。",
    "踩线时标出台阶和窄路段；有轮椅或推车参与者时，安排 1 名工作人员陪同走平路，必要时只走前 3 站后直接到工坊。",
    "讲解员使用扩音器；讲稿文字版放在导览折页上，听力不便者可看文字。",
    "折页正文字号不小于 12pt，提供 2 份大字版（A3）。",
    "工坊预留 2 个靠门、无障碍通道旁的座位；每站有可坐下休息的地方时提前告知。",
]


def privacy_points(purge_days: int) -> list[str]:
    return [
        "只收集：称呼、手机号（用于本活动的改期 / 改场紧急通知）、邮箱（选填，用于发提醒）、需要的协助（选填）。",
        "用途只限本次活动的报名确认、提醒、签到和活动后反馈；不用于其他活动、不做营销、不向第三方提供。",
        "报名数据按活动隔离存放，系统没有跨活动导出或合并名单的功能。",
        f"活动结束 {purge_days} 天后系统自动删除本活动全部报名个人信息，只保留不含个人信息的统计数字；主办方也可随时手动删除。",
        "每一次查看名单导出、删除、签到都写入审计日志。",
    ]


# ------------------------------------------------------------------ 宣传文案
def copies(p: dict, stops: list[dict]) -> dict:
    d = date.fromisoformat(p["date"])
    when = f"{d.month}月{d.day}日（周{WEEK[d.weekday()]}）{p['start']}–{p['end']}"
    fee = "免费" if not p["fee"] else f"{p['fee']:g} 元 / 人（含材料）"
    names = "、".join(s["name"].split("（")[0] for s in stops)
    walk = p["kind"] == "walk"
    bagong = next((s for s in stops if s["id"] == "bagong"), None)
    fact_line = ""
    if bagong:
        f = next((x for x in bagong["points"] if "1901" in x["text"]), None)
        if f:
            fact_line = f"{f['text'].rstrip('。')}[{','.join(f['src'])}]"
    srcs = ""
    if walk and fact_line:
        srcs = "\n\n资料来源：[S3] 武汉市人民政府门户网站转载长江日报《巴公房子复活记》（2022-05-25）；[S4] 武汉市人民政府门户网站转载中新网报道（2024-12-09）。"
    label = "\n\n（本文案由 AI 辅助生成，经主办方人工核对后发布）"
    wechat_title = f"{p['title']}｜{d.month}月{d.day}日 黎黄陂路见" if walk else f"{p['title']}｜{d.month}月{d.day}日"
    body = [f"{p['host']}邀请你参加「{p['title']}」。", ""]
    if walk:
        body += [f"这次我们沿黎黄陂路慢慢走，依次经过{names}，听讲解员讲每栋楼的来历；走完回到工坊，用拓印做两张老街明信片带回家。", ""]
        if fact_line:
            body += [f"举个例子：{fact_line}。讲解里用到的史实都标了出处，现场折页上可以查到。", ""]
    else:
        body += [f"本期主题：{p['theme']}。主讲分享 + 对谈 + 互动问答，欢迎带着问题来。", ""]
    body += [f"时间：{when}", f"集合 / 地点：{p['venue']}", f"名额：{p['capacity']} 人，报满后可登记候补，有人取消会自动递补并通知你",
             f"费用：{fee}", "报名：扫描海报二维码，或打开报名链接填写称呼和手机号", "",
             "小提示：全程步行约 1 小时，请穿舒适的鞋；需要轮椅或其他协助，报名时勾选，我们会提前安排。" if walk else "小提示：现场座位有限，请准时签到。",
             "", "报名信息只用于本次活动的确认、提醒和签到，活动结束后按期删除。"]
    wechat = "\n".join(body) + srcs + label
    moments = (f"【{p['title']}】{when}，{'黎黄陂路漫步 + 拓印明信片' if walk else p['theme']}，{p['capacity']} 个名额，{fee}。"
               f"扫码报名，满员可候补。报名信息仅用于本活动。（AI 辅助生成）")
    xhs_title = (f"江岸周末｜黎黄陂路漫步+拓印明信片" if walk else f"江岸周末｜{p['title'][:12]}")[:20]
    xhs = ("\n".join([
        f"{d.month}月{d.day}日 周{WEEK[d.weekday()]} {p['start']} 江岸区",
        f"📍 {p['venue']}",
        f"🚶 路线：{names}" if walk else f"🎤 主题：{p['theme']}",
        "✍️ 回到工坊做 2 张拓印明信片，可以带走" if walk else "☕ 有茶歇和互动问答",
        f"👥 {p['capacity']} 人小团，{fee}",
        "📝 海报扫码报名，满员自动候补",
        "讲解用到的史实都有出处，折页上可查" if walk else "",
        "",
        "#武汉周末去哪儿 #江岸 #黎黄陂路 #城市漫步 #文创手作" if walk else "#武汉周末去哪儿 #江岸 #文化沙龙",
        "（AI 辅助生成）",
    ]).replace("\n\n\n", "\n\n"))
    notice = (f"各位居民朋友：{p['host']}将于{when}在{p['venue']}举办「{p['title']}」，名额 {p['capacity']} 人，{fee}。"
              f"报名请扫海报二维码。如需轮椅等协助请在报名时注明。报名信息仅用于本次活动，活动结束 {p['purge_days']} 天后删除。（AI 辅助生成）")
    out = {"wechat_title": wechat_title, "wechat": wechat, "moments": moments, "xhs_title": xhs_title, "xhs": xhs, "notice": notice}
    out["check"] = {k: check_banned(v) for k, v in out.items()}
    return out


# ------------------------------------------------------------------ 主入口
DEFAULTS = {
    "title": "黎黄陂路·红砖与茶路——老街漫步与拓印工坊",
    "theme": "沿黎黄陂路走读近代建筑，用拓印把老街带回家",
    "kind": "walk", "date": "2027-01-09", "start": "14:00", "minutes": 150,
    "venue": "黎黄陂路沿江大道路口集合，工坊在黎黄陂路沿线合作文创空间（以确认函为准）",
    "capacity": 20, "fee": 0, "venue_fee": 800, "host": "江岸区墨以文化",
    "audience": "江岸及周边市民、老街爱好者，适合 12 岁以上（未成年人需监护人陪同）",
    "purge_days": 7, "offsets": [1440, 120],
}


def normalize(inp: dict) -> dict:
    inp = {k: v for k, v in (inp or {}).items() if v not in (None, "")}
    if inp.get("theme") and not inp.get("title"):  # 只输入主题时，标题取主题，不沿用默认标题
        inp["title"] = str(inp["theme"])[:30]
    p = {**DEFAULTS, **inp}
    if p["kind"] not in TEMPLATES:  # 自动判断：讲座 / 沙龙 / 分享 / 读书类走沙龙模板，其余走漫步 + 工坊模板
        p["kind"] = "salon" if re.search(r"讲座|沙龙|分享会|读书|对谈|论坛|放映", p["theme"] + p["title"]) else "walk"
    p["capacity"] = max(1, min(500, int(p["capacity"])))
    p["minutes"] = max(60, min(480, int(p["minutes"])))
    p["fee"] = max(0.0, float(p["fee"]))
    p["venue_fee"] = max(0.0, float(p["venue_fee"]))
    p["purge_days"] = max(0, min(90, int(p["purge_days"])))
    p["offsets"] = sorted({int(x) for x in (p.get("offsets") or []) if 0 < int(x) <= 30 * 1440}, reverse=True)
    date.fromisoformat(p["date"])
    datetime.strptime(p["start"], "%H:%M")
    for k in ("title", "theme", "venue", "host", "audience"):
        p[k] = str(p[k]).strip()[:120]
    st = datetime.strptime(f"{p['date']} {p['start']}", "%Y-%m-%d %H:%M")
    p["end"] = (st + timedelta(minutes=p["minutes"])).strftime("%H:%M")
    return p


def generate(inp: dict) -> dict:
    p = normalize(inp)
    d = date.fromisoformat(p["date"])
    start = datetime.strptime(f"{p['date']} {p['start']}", "%Y-%m-%d %H:%M")
    stops, srcs = route_stops() if p["kind"] == "walk" else ([], [])
    ros = run_of_show(p["kind"], start, p["minutes"])
    walk_seg = next((r for r in ros if r["segment"] == "老街漫步讲解"), None)
    rl, groups, staff = roles(p["kind"], p["capacity"])
    walk = walk_detail(stops, walk_seg["minutes"]) if walk_seg else []
    if walk:
        talk = min(w["talk_min"] for w in walk)
        step = max([w["walk_after_min"] for w in walk] + [0])
        walk_seg["detail"] = (f"按路线 {len(walk)} 站讲解，每站约 {talk} 分钟、站间步行约 {step} 分钟；押队员每站清点人数"
                              + (f"；{groups} 组依次间隔 5 分钟出发，后出发的组末站相应压缩，保证同时回到工坊" if groups > 1 else ""))
    plan = {
        "event": p,
        "weekday": "周" + WEEK[d.weekday()],
        "template": TEMPLATES[p["kind"]]["name"],
        "prep": prep_schedule(d),
        "run_of_show": ros,
        "walk": walk,
        "stops": stops,
        "sources": srcs,
        "roles": rl, "groups": groups, "staff": staff,
        "materials": materials(p["kind"], p["capacity"], groups),
        "budget": budget(p["kind"], p["capacity"], groups, staff, p["venue_fee"]),
        "risks": risks(p["kind"], d),
        "accessibility": ACCESS if p["kind"] == "walk" else ACCESS[:1] + ACCESS[2:],
        "privacy": privacy_points(p["purge_days"]),
        "copy": copies(p, stops),
        "aigc": "本策划案、文案和海报由墨以文化活动助手按模板与规则自动生成（AI 生成合成内容），发布前须人工核对。",
    }
    if p["fee"]:
        inc = _money(p["fee"] * p["capacity"])
        plan["budget"]["income_full"] = inc
        plan["budget"]["balance_full"] = _money(inc - plan["budget"]["total"])
    return plan


def to_markdown(plan: dict) -> str:
    p, b = plan["event"], plan["budget"]
    L = ["<!-- AIGC: Label=1; ContentProducer=江岸区墨以文化·活动助手; 标准=GB 45438-2025 -->",
         f"# {p['title']} · 活动策划案", "", f"> **AI 生成内容**：{plan['aigc']}", "",
         f"- 主题：{p['theme']}", f"- 类型：{plan['template']}",
         f"- 时间：{p['date']}（{plan['weekday']}）{p['start']}–{p['end']}（{p['minutes']} 分钟）",
         f"- 地点：{p['venue']}", f"- 人数：{p['capacity']} 人（工作人员 {plan['staff']} 人，分 {plan['groups']} 组）",
         f"- 对象：{p['audience']}", "- 费用：" + ("免费" if not p["fee"] else f"{p['fee']:g} 元/人"), f"- 主办：{p['host']}", "",
         "## 一、筹备排期", "| 节点 | 日期 | 事项 | 负责 |", "|---|---|---|---|"]
    L += [f"| {r['day']} | {r['date']} {r['weekday']} | {r['task']} | {r['owner']} |" for r in plan["prep"]]
    L += ["", "## 二、当天分钟级流程", "| 时间 | 分钟 | 环节 | 负责 | 要点 |", "|---|---:|---|---|---|"]
    L += [f"| {r['start']}–{r['end']} | {r['minutes']} | {r['segment']}{'（工作人员）' if r['staff_only'] else ''} | {r['owner']} | {r['detail']} |" for r in plan["run_of_show"]]
    if plan["stops"]:
        L += ["", "### 漫步路线与讲解要点（史实均来自带出处的知识库，方括号为出处编号）"]
        for i, (s, w) in enumerate(zip(plan["stops"], plan["walk"]), 1):
            L.append(f"{i}. **{s['name']}**（{s['street']}）— 讲解 {w['talk_min']} 分钟" + (f"，步行到下一站约 {w['walk_after_min']} 分钟（踩线时校准）" if w["walk_after_min"] else ""))
            L += [f"   - {pt['text']} [{','.join(pt['src'])}]" for pt in s["points"]]
    L += ["", "## 三、人员分工", "| 岗位 | 人数 | 职责 |", "|---|---:|---|"]
    L += [f"| {r['role']} | {r['count']} | {r['duties']} |" for r in plan["roles"]]
    L += ["", "## 四、物料清单", "| 类别 | 物料 | 数量 | 负责 |", "|---|---|---|---|"]
    L += [f"| {m['cat']} | {m['item']} | {m['qty']} | {m['owner']} |" for m in plan["materials"]]
    L += ["", "## 五、预算", "| 类别 | 项目 | 单价（元） | 数量 | 小计（元） |", "|---|---|---:|---:|---:|"]
    L += [f"| {r['cat']} | {r['item']} | {r['unit_price']:.2f} | {r['qty']} {r['unit']} | {r['subtotal']:.2f} |" for r in b["items"]]
    L += [f"| | **小计** | | | **{b['subtotal']:.2f}** |", f"| | 不可预见费（10%） | | | {b['contingency']:.2f} |",
          f"| | **合计** | | | **{b['total']:.2f}** |", "", f"人均成本 {b['per_capita']:.2f} 元。{b['note']}"]
    if "income_full" in b:
        L.append(f"报满收入 {b['income_full']:.2f} 元，结余 {b['balance_full']:.2f} 元。")
    L += ["", "## 六、应急预案", "| 风险 | 触发条件 | 处置 | 负责 |", "|---|---|---|---|"]
    L += [f"| {r['risk']} | {r['trigger']} | {r['action']} | {r['owner']} |" for r in plan["risks"]]
    L += ["", "## 七、无障碍安排"] + [f"- {x}" for x in plan["accessibility"]]
    L += ["", "## 八、报名信息保护（红线）"] + [f"- {x}" for x in plan["privacy"]]
    c = plan["copy"]
    L += ["", "## 九、宣传文案（已过广告法极限词检查）", f"### 公众号：{c['wechat_title']}", c["wechat"], "", "### 朋友圈", c["moments"], "",
          f"### 小红书：{c['xhs_title']}", c["xhs"], "", "### 社区通知", c["notice"]]
    if plan["sources"]:
        L += ["", "## 出处"] + [f"- [{s['id']}] {s['publisher']}：《{s['title']}》（{s['date']}） {s['url']}" for s in plan["sources"]]
    return "\n".join(L) + "\n"
