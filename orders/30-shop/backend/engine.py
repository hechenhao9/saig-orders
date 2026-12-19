"""#30 一句话开店 —— 离线引擎：三句话解析、广告法用语过滤、商品描述模板、店铺小助手问答。

全部规则化、可复现，不依赖大模型。店铺小助手只用店主自己给的数据回答，查不到就如实说"没有提供"。
同一套问答规则在 frontend/agent.js 里有 JS 版本（导出的静态网页离线使用），tests 里做一致性检查。
"""
from __future__ import annotations

import re
import time

# ---------------------------------------------------------------- 广告法用语过滤
# (正则, 原因, 建议)  —— 命中的分句整句不上店铺页，拦截记录给店主看。
AD_RULES: list[tuple[str, str, str]] = [
    (r"最[\u4e00-\u9fa5]{0,3}", "绝对化用语「最…」（《广告法》第九条）", "改成具体事实，例如原料产地、做法、规格"),
    (r"第一|NO\.?1|No\.?1|首选|首家|首个", "绝对化用语「第一 / 首选」（《广告法》第九条）", "删去排名类说法，写清你做了几年、怎么做"),
    (r"顶级|极品|极致|至尊|王牌|巅峰|殿堂级|国家级|世界级|全球|全国领先|全网|全城|全武汉", "绝对化或无法证明的等级用语（《广告法》第九条）", "删去等级用语，写清材料和规格"),
    (r"绝对|百分百|100\s*%|百分之百|万能|永久|永不|零风险|无副作用|保证|包好|包治|包退包换无忧|稳赚", "无法兑现的承诺或绝对化用语（《广告法》第九、二十八条）", "改成可以兑现的说法，例如「不满意当场可换」"),
    (r"唯一|独一无二|独家|仅此一家|史无前例", "无法核实的唯一性说法（《广告法》第九条）", "改成「每个图案手绘，图案各不相同」这类可核实的描述"),
    (r"纯天然|无污染|零添加|无任何添加|有机", "需要认证或检测才能说的用语（《广告法》第二十八条）", "如有检测或认证再写，或改成「原料是××」"),
    (r"治疗|治愈|根治|疗效|药效|包治|治病|祛病|防癌|抗癌|降血压|降血糖|降血脂|减肥|瘦身|延年益寿|提高免疫|安神助眠|助眠|治失眠|养生功效",
     "普通商品不得宣称医疗或保健功效（《广告法》第十七条）", "删去功效说法"),
    (r"防辐射|净化空气|吸甲醛|除甲醛|辟邪|招财|转运|开光", "无法核实的功能说法（《广告法》第二十八条）", "删去功能说法，可写养护方法、尺寸"),
    (r"正宗|祖传秘方|秘制|特供|御用", "需要证明的来源说法（《广告法》第二十八条）", "写清具体做法或做了多少年"),
]
_AD_RE = [(re.compile(p, re.I), why, sug) for p, why, sug in AD_RULES]
# 「最」后面跟这些的是客观时间/数量描述，不算夸大（例如“最晚9点收摊”“最多带两份”）
_ZUI_OK = re.compile(r"最(晚|早|近|多|少|后|初|先|低消费|低起送|迟)")


def ad_check(text: str) -> list[dict]:
    """返回命中的违规词列表 [{term, why, suggest}]。"""
    hits, seen = [], set()
    for rx, why, sug in _AD_RE:
        for m in rx.finditer(text or ""):
            term = m.group(0)
            if term.startswith("最") and _ZUI_OK.match(text, m.start()):
                continue
            if term.startswith("最"):
                term = text[m.start():m.start() + 3].rstrip("，。,.!！")
            if term in seen:
                continue
            seen.add(term)
            hits.append({"term": term, "why": why, "suggest": sug})
    return hits


def ad_clean(text: str, field: str = "") -> tuple[str, list[dict]]:
    """按分句过滤：含违规用语的分句整句去掉。返回 (干净文本, 拦截记录)。"""
    if not text:
        return "", []
    parts = re.split(r"(?<=[，,。；;！!？?])", text)
    kept, catches = [], []
    for p in parts:
        hits = ad_check(p)
        if hits:
            catches.append({"field": field, "sentence": p.strip("，,。；;！! "), "terms": [h["term"] for h in hits],
                            "why": hits[0]["why"], "suggest": hits[0]["suggest"]})
        else:
            kept.append(p)
    out = "".join(kept).strip("，,；; ")
    if out and out[-1] not in "。！？!?":
        out = out.rstrip("，,；;") + "。"
    return out, catches


# ---------------------------------------------------------------- 数字与时间
CN_DIG = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def cn2num(s: str) -> int | None:
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in CN_DIG:
            cur = CN_DIG[ch]
        elif ch == "十":
            total += (cur or 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur or 1) * 100
            cur = 0
        else:
            return None
    return total + cur


def normalize(text: str) -> str:
    t = (text or "").strip()
    t = t.replace("：", ":").replace("（", "(").replace("）", ")").replace("～", "~").replace("—", "-")
    t = re.sub(r"[“”\"『』]", lambda m: "「" if m.group(0) in "“『" else "」", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"(元|块|块钱)(一|每)块", r"\1每块", t)
    # 五块五 -> 5.5块 ; 十八块 -> 18块 ; 两点半 -> 2点半
    t = re.sub(r"([一二两三四五六七八九十百]+|\d+)(块|元)([一二三四五六七八九])(?=[一每，,。；;、\s]|$)",
               lambda m: f"{cn2num(m.group(1))}.{CN_DIG[m.group(3)]}元", t)
    t = re.sub(r"([零一二两三四五六七八九十百]+)(?=(块|元|点|毛|公里|岁))", lambda m: str(cn2num(m.group(1))), t)
    t = re.sub(r"(\d+)块钱", r"\1元", t)
    t = re.sub(r"(\d+)块(?=[一每]?[杯碗份个盆条对件只袋盒斤串瓶束张副枚根支罐包把顶双套次位片])", r"\1元", t)
    t = re.sub(r"(\d+)块(?![一二三四五六七八九\d钱])", r"\1元", t)
    t = t.replace("¥", "").replace("￥", "")
    return t


WEEK = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7, "七": 7, "末": 0}
WEEK_NAME = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}


def parse_days(t: str) -> list[int] | None:
    days: set[int] = set()
    if re.search(r"每天|天天|每日|全年无休|一周七天", t):
        days = set(range(1, 8))
    if re.search(r"工作日", t):
        days |= {1, 2, 3, 4, 5}
    if re.search(r"(周|星期|礼拜)末|双休", t):
        days |= {6, 7}
    for m in re.finditer(r"(?:周|星期|礼拜)([一二三四五六日天七])\s*(?:到|至|-|~)\s*(?:周|星期|礼拜)?([一二三四五六日天七])", t):
        a, b = WEEK[m.group(1)], WEEK[m.group(2)]
        if a and b and a <= b:
            days |= set(range(a, b + 1))
    for m in re.finditer(r"(?:周|星期|礼拜)([一二三四五六日天七、和及]+)", t):
        for ch in m.group(1):
            if ch in WEEK and WEEK[ch]:
                days.add(WEEK[ch])
    for m in re.finditer(r"(?:除了?|除去)(?:周|星期|礼拜)([一二三四五六日天七])", t):
        if not days:
            days = set(range(1, 8))
        days.discard(WEEK[m.group(1)])
    return sorted(days) if days else None


def days_text(days: list[int] | None) -> str:
    if not days:
        return ""
    if days == list(range(1, 8)):
        return "每天"
    if days == [6, 7]:
        return "周六、周日"
    if len(days) >= 3 and days == list(range(days[0], days[-1] + 1)):
        return f"{WEEK_NAME[days[0]]}至{WEEK_NAME[days[-1]]}"
    return "、".join(WEEK_NAME[d] for d in days)


_PERIOD = r"(凌晨|早上|早晨|清早|上午|中午|下午|傍晚|晚上|夜里|夜晚|晚)?"
_TIME_RANGE = re.compile(_PERIOD + r"\s*(\d{1,2})(?:点|:|时)(半|\d{1,2}分?)?\s*(?:到|至|-|~|一直到)\s*" + _PERIOD +
                         r"\s*(\d{1,2})(?:点|:|时)(半|\d{1,2}分?)?")


def _hm(period: str | None, h: int, mm: str | None) -> tuple[int, int]:
    minute = 30 if mm == "半" else int(re.sub(r"\D", "", mm)) if mm and re.sub(r"\D", "", mm) else 0
    if period in ("下午", "傍晚", "晚上", "夜里", "夜晚", "晚") and h < 12:
        h += 12
    if period == "中午" and h < 6:
        h += 12
    return h, minute


def parse_time_range(t: str) -> tuple[str, str] | None:
    m = _TIME_RANGE.search(t)
    if not m:
        return None
    p1, h1, m1, p2, h2, m2 = m.groups()
    a = _hm(p1, int(h1), m1)
    b = _hm(p2 or (p1 if p1 not in ("早上", "上午", "清早", "早晨", "凌晨") else None), int(h2), m2)
    if b[0] < a[0] and b[0] < 12:
        b = (b[0] + 12, b[1])
    if b[0] > 24 or a[0] > 24:
        return None
    return f"{a[0]:02d}:{a[1]:02d}", f"{b[0]:02d}:{b[1]:02d}"


# ---------------------------------------------------------------- 类目与主题
CATEGORIES = {
    # key: (中文名, 关键词, 品类词)
    "coffee": ("咖啡饮品", r"咖啡|拿铁|冷萃|手冲|美式|澳白|浓缩|挂耳", "咖啡饮品"),
    "tea": ("茶饮", r"奶茶|柠檬茶|果茶|茶饮|凉茶|酸梅汤|豆浆|鲜榨", "饮品"),
    "bakery": ("烘焙甜点", r"面包|蛋糕|曲奇|饼干|甜品|蛋挞|司康|可颂|布丁|麻薯|吐司|小贝|贝果|欧包", "烘焙点心"),
    "food": ("武汉小吃", r"热干面|欢喜坨|豆皮|蛋酒|面窝|烧麦|糊汤粉|鸭脖|小吃|早点|烧烤|烤肠|烤串|玉米|煎饺|汤包|米酒|糍粑|粉|面(?!包)", "小吃"),
    "jewelry": ("手作饰品", r"银饰|银戒|戒指|耳钉|耳环|手链|项链|吊坠|饰品|胸针|发夹|S925|银", "饰品"),
    "plant": ("植物花艺", r"多肉|植物|仙人掌|绿植|鲜花|花束|盆栽|苔藓|花艺|种子", "植物"),
    "craft": ("手绘古着", r"帆布|古着|衬衫|T恤|卫衣|手绘|钥匙扣|明信片|贴纸|帽子|包|布艺|编织|陶|蜡烛|香薰|手工皂|皂", "手作杂货"),
}
CAT_ORDER = ["coffee", "jewelry", "plant", "bakery", "food", "tea", "craft"]


def classify(text: str) -> str:
    best, score = "other", 0
    for key in CAT_ORDER:
        n = len(re.findall(CATEGORIES[key][1], text))
        if n > score:
            best, score = key, n
    return best


def cat_label(cat: str) -> str:
    return CATEGORIES.get(cat, ("市集小摊",))[0]


ICON_RULES = [
    ("cactus", r"仙人掌|仙人球"), ("plant", r"多肉|植物|绿植|盆栽|苔藓|花(?!生)"), ("pot", r"盆|陶|罐"),
    ("cup", r"咖啡|拿铁|冷萃|手冲|美式|茶|饮|豆浆|汤(?!包)|酸梅|水$|汁$|气泡"), ("bowl", r"面|粉|粥|蛋酒|米酒|糊"),
    ("ball", r"坨|丸|团|汤圆|麻薯"), ("cookie", r"曲奇|饼|面包|蛋糕|挞|司康|可颂|窝"),
    ("plate", r"豆皮|拼盘|烧麦|饺"), ("ring", r"戒"), ("earring", r"耳"), ("chain", r"链|吊坠|项"),
    ("bag", r"包|袋"), ("shirt", r"衬衫|T恤|衣|裙|古着|卫衣"), ("tag", r"钥匙扣|挂件|贴纸|明信片|徽章"),
    ("tool", r"刻字|服务|定制|维修|加工"),
]


def icon_for(name: str) -> str:
    for icon, rx in ICON_RULES:
        if re.search(rx, name):
            return icon
    return "box"


# ---------------------------------------------------------------- 三句话解析
UNITS = "杯碗份个盆条对件块只袋盒斤两串瓶束张副枚根支罐包把顶双套次位片幅本盏卷桶"
_PRICE = re.compile(
    r"(?P<p>\d+(?:\.\d+)?)(?:\s*(?:到|至|-|~)\s*(?P<p2>\d+(?:\.\d+)?))?\s*(?P<cur>元|rmb|RMB)?"
    r"(?:\s*(?:(?P<qty>\d+|[一二两三四五六七八九十]|每|/)\s*(?P<unit>[" + UNITS + r"]))?)")
_NAME_PREFIX = re.compile(r"^(?:[，,、；;:。\s]|另外|还有|还卖|也卖|以及|而且|和|跟|与|及|我们?(?:家|这里|摊上|摊位)?(?:主要|也|还)?(?:卖|做|有)?|主要卖|主要做|主要|卖的?是?|卖|有|做|是|就是|然后|其中|比如|包括|售卖|出售|现做的?|招牌的?是?)+")
_NAME_SUFFIX = re.compile(r"(?:的?(?:价格|售价|单价|价钱)?(?:是|为|要|卖|只要|仅|才|都是|统一|一律)?|:|每|一|单)+$")
_SHOP_NAME = re.compile(r"(?:店名|摊名|摊位名|店铺名|名字|招牌|摊子|小摊|摊位|店|摊)?(?:叫做?|名叫|就叫|叫作|是)\s*「([^」]{2,14})」|「([^」]{2,14})」|(?:店名|摊名|摊子名|摊位名|名字)(?:叫做?|是|:)?\s*([^\s，,。；;、]{2,12})|(?:我的?|我们的?)(?:摊|店|摊位|小摊)(?:子)?叫做?\s*([^\s，,。；;、]{2,12})")
_OWNER = re.compile(r"我(?:是|叫)\s*([\u4e00-\u9fa5A-Za-z]{1,5}?)(?:[，,。；;!！]|$)")
_WECHAT = re.compile(r"(?:微信号?|vx|VX|wx|WX|v信|威信|WeChat|wechat)\s*(?:号码|号)?\s*(?:是|为|:|：)?\s*([A-Za-z][A-Za-z0-9_-]{5,19})")
_PHONE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
_FEATURE_WORDS = ["手工", "手作", "手打", "手绘", "手冲", "现做", "现磨", "现煮", "现炸", "现场", "自己磨", "自己养", "自己种",
                  "自家", "定制", "刻字", "S925", "本地", "可做不辣", "不辣", "素食", "原创", "二手", "古着", "旧物改造"]


def _split_clauses(t: str) -> list[str]:
    return [c.strip() for c in re.split(r"[，,。；;！!？?\n]", t) if c.strip()]


def _clean_name(raw: str) -> str:
    n = raw.strip()
    n = re.sub(r"^.*?(?:叫做?|名叫)「[^」]*」", "", n)
    n = _NAME_PREFIX.sub("", n)
    n = _NAME_SUFFIX.sub("", n)
    n = re.sub(r"[「」()（）\s:]", "", n)
    n = re.sub(r"^(?:还|也|另|再)?(?:卖|有|做)", "", n)
    return n[:16]


def _free_contains(text: str) -> tuple[list[str], list[str], list[str]]:
    """从备注里提取：不含什么、含什么、可选项。"""
    free, has, opts = [], [], []
    for m in re.finditer(r"(?:不含|不加|没有|无|不放|去)([\u4e00-\u9fa5]{1,4}?)(?=[，,、和及与)\s]|$|的|，|。)", text):
        w = m.group(1).rstrip("的")
        if w and w not in free:
            free.append(w)
    for m in re.finditer(r"(?<![不没无])(?:含有?|加了?|放了?|用的?是?|里面有|原料是?|主料是?)([\u4e00-\u9fa5、和及与]{1,16})", text):
        for w in re.split(r"[、和及与]", m.group(1)):
            w = re.sub(r"(做的|的|等)$", "", w)
            if w and w not in has and len(w) <= 6:
                has.append(w)
    for m in re.finditer(r"是([\u4e00-\u9fa5]{1,4})做的", text):
        if m.group(1) not in has:
            has.append(m.group(1))
    for m in re.finditer(r"可(?:以)?(?:做|选|换)成?([\u4e00-\u9fa5]{1,6}?)的?(?=[，,。]|$)", text):
        opts.append(m.group(1))
    return free, has, opts


def _parse_products(sentence: str) -> list[dict]:
    t = normalize(sentence)
    notes: dict[str, str] = {}

    def keep(m):
        k = f"§{len(notes)}§"
        notes[k] = m.group(1)
        return k
    t = re.sub(r"\(([^)]*)\)", keep, t)
    t = re.sub(r"「[^」]*」", "", t)          # 店名不当商品
    products: list[dict] = []
    for chunk in re.split(r"[，,；;。、\n]|(?<=[" + UNITS + r"])(?:和|还有)", t):
        if not chunk.strip():
            continue
        found = list(_PRICE.finditer(chunk))
        found = [m for m in found if m.group("cur") or m.group("unit") or (m.end() == len(chunk.rstrip()) and m.start() > 0)]
        if not found:
            continue
        m = found[0]
        name_raw = chunk[:m.start()]
        note_keys = re.findall(r"§\d+§", chunk)
        name_raw = re.sub(r"§\d+§", "", name_raw)
        tail = re.sub(r"§\d+§", "", chunk[m.end():])
        # 「18元一杯的手冲咖啡」型：价格在前
        if not _clean_name(name_raw) and re.match(r"^的?([\u4e00-\u9fa5A-Za-z]{2,12})", tail):
            name_raw = re.match(r"^的?([\u4e00-\u9fa5A-Za-z]{2,12})", tail).group(1)
            tail = ""
        names = [x for x in re.split(r"和|跟|与|、|及", _clean_name(name_raw)) if x] if re.search(r"都|统一|一律|同价", chunk) else [_clean_name(name_raw)]
        price = float(m.group("p"))
        price2 = float(m.group("p2")) if m.group("p2") else None
        qty, unit = m.group("qty"), m.group("unit") or ""
        if qty and qty not in ("每", "/", "一", "1"):
            unit = f"{cn2num(qty) if not qty.isdigit() else qty}{unit}"
        note = "；".join(notes[k] for k in note_keys)
        extra = tail.strip(" ，,")
        if extra and not re.fullmatch(r"(钱|左右|起|一份|一个)?", extra):
            note = (note + "；" if note else "") + extra
        for nm in names:
            if not nm or len(nm) < 2 or re.fullmatch(r"\d+", nm):
                continue
            products.append({"name": nm, "price": price if price % 1 else int(price),
                             "price_max": (price2 if price2 % 1 else int(price2)) if price2 else None,
                             "unit": unit or "份", "note": note})
    return products


def parse(sentences: list[str] | str) -> dict:
    """三句话（或一段话）→ 店铺草稿。"""
    if isinstance(sentences, str):
        sentences = [sentences]
    sentences = [s for s in (x.strip() for x in sentences) if s]
    full = normalize("。".join(sentences))
    clauses = _split_clauses(full)

    # 商品：优先第一句，如果第一句没找到价格就全文找
    products = _parse_products(sentences[0]) if sentences else []
    for s in sentences[1:]:
        if not products or (re.search(r"\d+\s*元", normalize(s)) and not re.search(r"满\d+元|免.?配送|公里", normalize(s))):
            for p in _parse_products(s):
                if not any(p["name"] == q["name"] for q in products):
                    products.append(p)
    seen = set()
    products = [p for p in products if not (p["name"] in seen or seen.add(p["name"]))]

    # 店名、店主称呼
    name = ""
    for m in _SHOP_NAME.finditer(full):
        name = next(g for g in m.groups() if g).strip("「」")
        break
    owner = ""
    m = _OWNER.search(full)
    if m and not re.match(r"在|做|从|一个|本地", m.group(1)):
        owner = m.group(1)
    cat = classify(full)

    # 位置
    location = ""
    place = r"路|街|巷|广场|公园|门口|旁边|对面|拐角|路口|市集|角|下|边|前|口|区|站|场"
    m = re.search(r"在([^，,。；;]{2,30}?)(?:出摊|摆摊|摆|开摊|营业|等你|见)", full)
    if m:
        location = m.group(1)
    else:
        cands = [c for c in clauses if re.search(place, c) and not re.search(r"\d+\s*元", c) and not _WECHAT.search(c)]
        cands.sort(key=lambda c: (not re.search(r"在[^，,]*(" + place + ")", c), not re.search(r"\d+点", c)))
        for c in cands:
            location = re.sub(r"^.*?在", "", c) if "在" in c else c
            break
        if not location:
            m = re.search(r"在([^，,。；;]{2,30}?)(?:卖|做)", full)
            location = m.group(1) if m else ""
    location = re.sub(r"^(每周[^在]*|每天|周末|下午|上午|晚上)", "", location).strip()
    location = re.sub(_TIME_RANGE, "", location).strip()

    # 时间
    days = None
    tr = None
    for c in clauses:
        if not tr:
            tr = parse_time_range(c)
            if tr:
                days = parse_days(c) or days
        if days is None:
            days = parse_days(c)
    if days is None:
        days = parse_days(full)
    time_note = ""
    m = re.search(r"(下雨|雨天|刮风|天气不好)[^，,。；;]*", full)
    if m:
        time_note = m.group(0)

    # 联系方式
    wechat = (_WECHAT.search(full) or [None, ""])[1] if _WECHAT.search(full) else ""
    phone = (_PHONE.search(full).group(1)) if _PHONE.search(full) else ""

    # 付款
    payment: dict[str, bool] = {}
    for c in clauses:
        if not re.search(r"付|支付|收|扫码|结账|买单|转账|都行|都可以|都能", c) or re.search(r"微信号|加微信|微信:", c):
            continue
        methods = {"微信": r"微信", "支付宝": r"支付宝", "现金": r"现金", "银行卡": r"银行卡|刷卡"}
        only = re.search(r"只(收|能|支持|用)|仅(收|支持)", c)
        for k, rx in methods.items():
            mm = re.search(rx, c)
            if not mm:
                if only:
                    payment.setdefault(k, False)
                continue
            before = c[max(0, mm.start() - 4):mm.start()]
            payment[k] = not re.search(r"不|没|无法|暂不", before)
        if re.search(r"扫码", c) and not payment:
            payment["微信"] = payment["支付宝"] = True

    # 外送 / 预订 / 优惠
    delivery, delivery_note = None, ""
    for c in clauses:
        if re.search(r"附送|赠送|送你|免费送|送一|送个|送张|送卡", c):
            continue
        if re.search(r"不(?:能|可以|提供|支持|做)?(?:送|外送|配送|送外卖|做外卖|邮寄|寄|快递)|没有外卖|没法送|只能自提|只自提", c):
            delivery, delivery_note = False, c
        elif re.search(r"同城|上门|外卖|配送|外送|快递|邮寄|闪送|可以送|能送|包邮|送货|跑腿", c):
            if delivery is None:
                delivery = True
            delivery_note = (delivery_note + "；" if delivery_note and delivery else "") + c if delivery else delivery_note
    reservation, reservation_note = None, ""
    for c in clauses:
        if re.search(r"不(?:接受|支持|能|可以|做|接)?(?:预订|预定|定制|预约|提前订|留货)", c):
            reservation, reservation_note = False, c
        elif re.search(r"预订|预定|定制|预约|提前订|留货|提前说|提前跟我说|提前联系", c):
            reservation, reservation_note = True, c
    promo = "；".join(c for c in clauses if re.search(r"优惠|打折|折扣|\d折|满\d+|第二(杯|份|个)|半价|买.送|免配送费|会员", c))

    # 店主的话（第三句为主，过滤夸大用语）
    story_raw = sentences[2] if len(sentences) >= 3 else (sentences[-1] if len(sentences) == 2 else "")
    story, catches = ad_clean(normalize(story_raw), "店主故事")
    # 商品名和备注也要过滤
    for p in products:
        for fld in ("name", "note"):
            if p.get(fld) and ad_check(p[fld]):
                clean, cs = ad_clean(p[fld], f"商品「{p['name']}」")
                catches += cs
                if fld == "name":
                    for h in ad_check(p["name"]):
                        p["name"] = p["name"].replace(h["term"], "")
                else:
                    p["note"] = clean.rstrip("。")
    # 其它句子里的夸大分句也报给店主
    for s in sentences[:2]:
        for c in _split_clauses(normalize(s)):
            hs = ad_check(c)
            if hs and not any(c in x["sentence"] or x["sentence"] in c for x in catches):
                catches.append({"field": "其它", "sentence": c, "terms": [h["term"] for h in hs], "why": hs[0]["why"],
                                "suggest": hs[0]["suggest"]})

    # 干净的分句（供小助手引用店主原话）
    facts = [c for c in _split_clauses(full) if not ad_check(c)]

    enrich_products(products, facts, cat)

    features = [w for w in _FEATURE_WORDS if w in story or any(w in f for f in facts)]
    features = [w for w in features if not any(w != o and w in o for o in features)][:6]
    signature = ""
    m = re.search(r"招牌(?:是|菜是|产品是)?「?([\u4e00-\u9fa5]{2,8})", full)
    if m:
        signature = m.group(1)
    draft = {
        "name": name or default_name(cat, location),
        "owner": owner,
        "category": cat,
        "category_label": cat_label(cat),
        "products": products,
        "location": location,
        "days": days,
        "days_text": days_text(days),
        "time_start": tr[0] if tr else "",
        "time_end": tr[1] if tr else "",
        "time_note": time_note,
        "wechat": wechat,
        "phone": phone,
        "payment": payment,
        "delivery": delivery,
        "delivery_note": delivery_note,
        "reservation": reservation,
        "reservation_note": reservation_note,
        "promo": promo,
        "story": story,
        "features": features,
        "signature": signature,
        "facts": facts,
        "sentences": sentences,
        "ad_catches": catches,
    }
    draft["tagline"] = tagline(draft)
    draft["missing"] = missing_fields(draft)
    return draft


def enrich_products(products: list[dict], facts: list[str], cat: str, keep_desc: bool = False) -> None:
    """商品的配料 / 可选项 / 图标 / 描述：来自商品备注 + 其它句子里以商品名开头的分句。"""
    for p in products:
        p_facts = [p["note"]] if p.get("note") else []
        core = p["name"]
        subj = [core] + [core[-k:] for k in (3, 2) if len(core) > k]
        for c in facts:
            if any(c.startswith(x) for x in subj) and not re.search(r"\d+\s*元", c):
                p_facts.append(c)
        joined = "；".join(dict.fromkeys(p_facts))
        free, has, opts = _free_contains(joined)
        p["free_of"], p["contains"], p["options"] = free, has, opts
        p["facts"] = list(dict.fromkeys(p_facts))
        p["icon"] = icon_for(p["name"])
        if not (keep_desc and p.get("desc_custom") and p.get("desc") and not ad_check(p["desc"])):
            p["desc"] = describe(p, cat)


def finalize(shop: dict) -> tuple[dict, list[dict]]:
    """店主确认 / 编辑后再过一遍：过滤夸大用语、补全派生字段。返回 (shop, 本次拦截)。"""
    catches: list[dict] = []
    shop = dict(shop)
    for h in ad_check(shop.get("name", "")):
        catches.append({"field": "店名", "sentence": shop["name"], "terms": [h["term"]], "why": h["why"], "suggest": h["suggest"]})
        shop["name"] = shop["name"].replace(h["term"], "")
    shop["name"] = (shop.get("name") or "").strip() or default_name(shop.get("category", "other"), shop.get("location", ""))
    story, cs = ad_clean(shop.get("story", ""), "店主故事")
    shop["story"], catches = story, catches + cs
    prods = []
    for p in shop.get("products", []):
        p = dict(p)
        for h in ad_check(p.get("name", "")):
            catches.append({"field": "商品名", "sentence": p["name"], "terms": [h["term"]], "why": h["why"], "suggest": h["suggest"]})
            p["name"] = p["name"].replace(h["term"], "")
        p["name"] = (p.get("name") or "").strip()
        if not p["name"]:
            continue
        for fld in ("note", "desc"):
            if p.get(fld):
                clean, cs = ad_clean(p[fld], f"商品「{p['name']}」")
                p[fld] = clean.rstrip("。") if fld == "note" else clean
                catches += cs
        try:
            p["price"] = float(p.get("price") or 0)
            p["price"] = int(p["price"]) if p["price"] % 1 == 0 else p["price"]
            pm = p.get("price_max")
            p["price_max"] = (int(float(pm)) if float(pm) % 1 == 0 else float(pm)) if pm not in (None, "", 0, "0") else None
        except (TypeError, ValueError):
            p["price"], p["price_max"] = 0, None
        p["unit"] = (p.get("unit") or "份").strip()[:4]
        prods.append(p)
    shop["products"] = prods
    shop["facts"] = [f for f in shop.get("facts", []) if not ad_check(f)]
    if shop.get("story"):
        for c in _split_clauses(shop["story"]):
            if c not in shop["facts"]:
                shop["facts"].append(c)
    cat = shop.get("category") or classify(" ".join(p["name"] for p in prods))
    shop["category"], shop["category_label"] = cat, cat_label(cat)
    enrich_products(prods, shop["facts"], cat, keep_desc=True)
    if isinstance(shop.get("days"), list):
        shop["days"] = sorted({int(d) for d in shop["days"] if str(d).isdigit() and 1 <= int(d) <= 7}) or None
    shop["days_text"] = days_text(shop.get("days"))
    shop["tagline"] = tagline(shop)
    shop["missing"] = missing_fields(shop)
    return shop, catches


def default_name(cat: str, location: str) -> str:
    place = "黎黄陂路" if not location or "黎黄陂" in location else location[:6]
    label = cat_label(cat)
    return f"{place}·{label}" if label.endswith("小摊") else f"{place}·{label}小摊"


def missing_fields(d: dict) -> list[str]:
    miss = []
    if not d["products"]:
        miss.append("商品和价格（例：手冲咖啡18元一杯）")
    if not d["location"]:
        miss.append("出摊地点（例：在黎黄陂路某某路口出摊）")
    if not d["time_start"] and not d["days"]:
        miss.append("出摊时间（例：周六周日下午2点到晚上9点）")
    if not d["wechat"] and not d["phone"]:
        miss.append("联系方式（例：微信号 abc123）")
    if not d["payment"]:
        miss.append("付款方式（可选：能不能微信、支付宝、现金）")
    return miss


def describe(p: dict, cat: str) -> str:
    """商品描述模板：只用店主给出的信息，不加形容词；店主没说就只写品类和“以实物为准”。"""
    word = CATEGORIES.get(cat, ("", "", "商品"))[2]
    if p.get("facts"):
        text = "；".join(f.rstrip("。") for f in p["facts"][:2]) + "。"
    else:
        text = f"{word}，按{p.get('unit') or '份'}售卖，以出摊现场实物为准。"
    clean, _ = ad_clean(text)
    return clean


def tagline(d: dict) -> str:
    bits = [d["category_label"]]
    if d.get("days_text"):
        bits.append(d["days_text"] + "出摊")
    if d.get("time_start"):
        bits.append(f"{d['time_start']}–{d['time_end']}")
    return " · ".join(bits)


def public_view(shop: dict) -> dict:
    """给顾客看的字段（不含原始三句话和拦截记录）。"""
    hide = {"sentences", "ad_catches", "missing"}
    return {k: v for k, v in shop.items() if k not in hide}


# ---------------------------------------------------------------- 店铺小助手
UNKNOWN = "店主没有提供这项信息，我不能乱说。可以点「留言给店主」，店主看到会回复你。"

_STOP = set("的了吗呢吧啊呀么嘛请问你们这个那个有没有是不是可以能不能一下多少怎么什么哪里哪个几")


def match_products(q: str, products: list[dict]) -> list[dict]:
    """在问题里找商品（全名、去掉修饰后的核心词、或两字以上重合）。"""
    hits = []
    for p in products:
        n = p["name"]
        score = 0.0
        if n in q:
            score = 10 + len(n)
        else:
            # 核心词：名字后 2~4 个字（手冲咖啡 -> 咖啡；手打银戒指 -> 戒指）
            for k in (4, 3, 2):
                if len(n) >= k and n[-k:] in q:
                    score = max(score, k + 1)
                    break
            for k in (3, 2):
                if len(n) >= k and n[:k] in q and n[:k] not in ("手工", "手作", "现做", "桌面", "小盆"):
                    score = max(score, k)
                    break
        if score:
            hits.append((score, p))
    hits.sort(key=lambda x: -x[0])
    if not hits:
        return []
    top = hits[0][0]
    return [p for s, p in hits if s == top or s >= 10]


def fmt_price(p: dict) -> str:
    if p.get("price_max"):
        return f"{p['price']}–{p['price_max']} 元/{p['unit']}"
    return f"{p['price']} 元/{p['unit']}"


def _plist(products: list[dict], n: int = 8) -> str:
    return "、".join(f"{p['name']} {fmt_price(p)}" for p in products[:n])


def _hours(shop: dict) -> str:
    s = ""
    if shop.get("days_text"):
        s += shop["days_text"]
    if shop.get("time_start"):
        s += f" {shop['time_start']}–{shop['time_end']}"
    return s.strip()


INTENTS = [
    ("greet", r"^(你好|您好|hi|hello|在吗|老板好|哈喽)[!！。？?]*$"),
    ("pay", r"付款|支付|付钱|微信付|支付宝|现金|刷卡|扫码|转账|怎么付|能付|收不收|收.{0,2}(微信|支付宝|现金)|结账|买单"),
    ("delivery", r"外卖|外送|配送|送货|送到|能送|可以送|快递|邮寄|寄吗|包邮|同城|闪送|上门|送不送"),
    ("reserve", r"预订|预定|预约|定制|提前订|留一|留个|留货|订一|订做|帮我留"),
    ("promo", r"优惠|打折|折扣|便宜点|便宜一点|砍价|讲价|满减|会员|活动|送不送(东西|小礼物)"),
    ("compare", r"哪个(更)?(便宜|贵|实惠)|(便宜|贵)的?是哪|最(便宜|贵|实惠)|价格(最)?(低|高)|最低价|最高价|多少钱以内|\d+元?以[内下]"),
    ("free_of", r"里有|里面|不含|没有[\u4e00-\u9fa5]{1,3}的|不加|过敏|乳糖|素食|吃素|忌口|不辣|无糖|没糖|含不含|有没有[\u4e00-\u9fa5]{1,3}(成分|过敏)|含[\u4e00-\u9fa5]{1,3}吗|是素的|放了|用的什么|什么做的|材料|原料|配料|成分|材质|是什么银|什么豆"),
    ("hours", r"几点|什么时候|啥时候|时间|营业|出摊|开门|收摊|周[一二三四五六日天末]|星期|今天|明天|礼拜|哪天|下雨"),
    ("where", r"在哪|哪里|地址|位置|怎么走|怎么找|摊位在|地点|地方|定位|导航"),
    ("contact", r"微信号|加微信|微信(是|多少)|联系|电话|手机号|怎么找到店主|店主是谁|vx|wx"),
    ("story", r"故事|店主.{0,4}(介绍|是谁|什么人)|你们家.{0,3}(特色|特点)|特色|有什么特别|介绍一下|了解一下|做了多久|多少年"),
    ("recommend", r"推荐|招牌|必点|值得买|买什么好|选哪个"),
    ("menu", r"卖不卖|有没有卖|有卖|卖吗|卖不|^有没有[\u4e00-\u9fa5]{2,5}[吗呢？?]?$|卖什么|有什么|有啥|菜单|价目|商品|都有|有哪些|卖啥|产品|东西|价格表"),
    ("price", r"多少钱|价格|几块|几元|贵不贵|贵吗|怎么卖|单价|售价|啥价|什么价"),
]


def classify_intent(q: str) -> str:
    for name, rx in INTENTS:
        if re.search(rx, q, re.I):
            return name
    return "other"


def _day_of(q: str) -> int | None:
    m = re.search(r"(?:周|星期|礼拜)([一二三四五六日天七])", q)
    if m:
        return WEEK[m.group(1)]
    return None


def answer(shop: dict, question: str) -> dict:
    """返回 {answer, intent, grounded: [依据字段], unknown: bool}。只用 shop 里的数据。"""
    q = normalize(question).strip()
    products = shop.get("products") or []
    intent = classify_intent(q)
    hit = match_products(q, products)
    # 有商品名 + 价格词 → 价格；有商品名 + 有没有 → 有
    if hit and intent in ("other", "menu", "recommend") and re.search(r"有没有|有吗|卖不卖|卖吗|还有|多少|价|钱", q):
        intent = "price"
    if hit and intent == "free_of" and re.search(r"多少钱|价格|几块|怎么卖", q):
        intent = "price"

    def out(text, grounded, unknown=False):
        return {"answer": text, "intent": intent, "grounded": grounded, "unknown": unknown}

    # 店主原话里的主语（如「豆子是云南保山的」）被问到时，直接引用原话
    if not hit and intent in ("where", "other", "free_of", "story"):
        for f in shop.get("facts", []):
            mm = re.match(r"([\u4e00-\u9fa5A-Za-z0-9]{2,4}?)(?:是|都是|用的是|来自|产自)", f)
            if mm and mm.group(1) in q and mm.group(1) not in ("我们", "我", "每件", "每个", "每盆", "每杯"):
                return {"answer": f"店主原话：「{f}」。", "intent": intent, "grounded": ["facts"], "unknown": False}
    if intent == "free_of" and re.search(r"材质|什么银|什么料|用料|原料|材料|什么做的", q):
        for f in sorted(shop.get("facts", []), key=lambda f: not re.search(r"料|材|S925", f)):
            if re.search(r"料|材|S925|银", f) and "「" not in f and not re.search(r"\d+\s*元", f):
                return {"answer": f"店主原话：「{f}」。", "intent": intent, "grounded": ["facts"], "unknown": False}

    def unknown():
        quote = _quote(shop, q)
        if quote:
            return {"answer": f"店主原话：「{quote}」。更多细节店主没有提供，可以留言问店主。", "intent": intent,
                    "grounded": ["facts"], "unknown": False}
        return out(UNKNOWN, [], True)

    if intent == "greet":
        return out(f"你好，这里是「{shop['name']}」的店铺小助手。可以问我卖什么、多少钱、几点出摊、在哪里、能不能微信付。", ["name"])

    if intent == "price":
        if hit:
            lines = []
            for p in hit[:3]:
                lines.append(f"{p['name']}：{fmt_price(p)}")
            return out("；".join(lines) + "。", ["products"])
        # 问了一个不在列表里的东西的价格
        ask = _asked_item(q)
        if ask and _productish(ask):
            return out(f"店里的商品列表里没有「{ask}」。目前在售：{_plist(products)}。", ["products"])
        return out(f"目前在售：{_plist(products)}。", ["products"])

    if intent == "menu":
        ask = _asked_item(q)
        if ask and not hit and re.search(r"有没有|有吗|卖不卖|卖吗|有卖", q):
            if not _productish(ask):
                return unknown()
            return out(f"店里的商品列表里没有「{ask}」。目前在售：{_plist(products)}。", ["products"])
        if not products:
            return unknown()
        return out(f"「{shop['name']}」目前在售 {len(products)} 样：{_plist(products)}。", ["products"])

    if intent == "compare":
        if not products:
            return unknown()
        cands = hit if len(hit) >= 2 else products
        m = re.search(r"(\d+)\s*元?以[内下]", q)
        if m:
            lim = float(m.group(1))
            ok = [p for p in products if p["price"] <= lim]
            if not ok:
                return out(f"{m.group(1)} 元以内的商品没有。目前价格从 {min(p['price'] for p in products)} 元起。", ["products"])
            return out(f"{m.group(1)} 元以内的有：{_plist(ok)}。", ["products"])
        asc = sorted(cands, key=lambda p: p["price"])
        if re.search(r"贵|高", q) and not re.search(r"便宜|实惠|低", q):
            p = asc[-1]
            return out(f"价格高的是{p['name']}，{fmt_price(p)}。按价格从高到低：{_plist(asc[::-1])}。", ["products"])
        p = asc[0]
        return out(f"价格低的是{p['name']}，{fmt_price(p)}。按价格从低到高：{_plist(asc)}。", ["products"])

    if intent == "free_of":
        rest = q
        for p in hit:
            rest = rest.replace(p["name"], "")
        m = (re.search(r"(?:不含|不加|不放)([\u4e00-\u9fa5]{1,3}?)(?:的|吗|成分|过敏|呢|？|\?|$)", rest)
             or re.search(r"(?:含不含|没有)([\u4e00-\u9fa5]{1,3}?)(?:的|吗|成分|过敏|呢|？|\?|$)", rest)
             or re.search(r"(?:含有?|有没有|对|放了|加了|放|加|里有|里面有|有)([\u4e00-\u9fa5]{1,3}?)(?:的|吗|成分|过敏|呢|没|不|？|\?|$)", rest))
        if m and re.fullmatch(r"什么|啥|哪些|没有|什|料", m.group(1)):
            m = None
        item = m.group(1) if m else ("奶" if re.search(r"乳糖|牛奶|奶制品", q) else "辣" if "辣" in q else "糖" if "糖" in q else "")
        item = item.lstrip("不")
        item = {"牛奶": "奶", "乳制品": "奶", "乳糖": "奶", "奶制品": "奶"}.get(item, item)
        scope = hit or products
        if item:
            yes = [p for p in scope if any(item in f or f in item for f in p.get("free_of", []))
                   or any(item in o and re.search(r"不|无|去", o) for o in p.get("options", []))]
            has = [p for p in scope if any(item in c or c in item for c in p.get("contains", []))]
            if hit and len(hit) == 1:
                p = hit[0]
                if p in yes:
                    return out(f"{p['name']}：店主写明「{'；'.join(p['facts'][:2])}」。", ["products.free_of"])
                if p in has:
                    return out(f"{p['name']}含{item}（店主写明：「{'；'.join(p['facts'][:2])}」）。", ["products.contains"])
                if p.get("facts"):
                    return out(f"关于{p['name']}，店主只写了：「{'；'.join(p['facts'][:2])}」，没有提供是否含{item}的信息，建议留言问店主。", ["products.facts"], True)
                return out(f"店主没有提供{p['name']}的成分或用料信息，我不能乱说。可以点「留言给店主」问清楚。", [], True)
            if yes:
                label = "不辣" if item == "辣" else f"不含{item}"
                return out(f"{label}的，店主写明的有：" + "；".join(f"{p['name']}（{'；'.join(p['facts'][:1])}）" for p in yes) + "。", ["products.free_of"])
            if has:
                return out(f"店主写明含{item}的有：{'、'.join(p['name'] for p in has)}。其它商品店主没有提供配料信息。", ["products.contains"], True)
            return out(f"店主没有提供商品是否含{item}的信息，我不能乱说。可以点「留言给店主」问清楚。", [], True)
        if hit and hit[0].get("facts"):
            return out(f"{hit[0]['name']}：店主写明「{'；'.join(hit[0]['facts'][:2])}」。", ["products.facts"])
        if hit:
            return out(f"店主没有提供{hit[0]['name']}的成分或用料信息，我不能乱说。可以点「留言给店主」问清楚。", [], True)
        return unknown()

    if intent == "hours":
        h = _hours(shop)
        if not h:
            return unknown()
        if "下雨" in q or "天气" in q:
            if shop.get("time_note"):
                return out(f"店主说：{shop['time_note']}。平时出摊时间：{h}。", ["time_note"])
            return out(f"店主没有提供下雨天是否出摊的信息。平时出摊时间：{h}，出发前可以留言问店主。", ["days"], True)
        d = _day_of(q)
        if re.search(r"收摊|几点(结束|关|走)", q) and shop.get("time_end"):
            pre = ""
            if d is not None and shop.get("days"):
                pre = f"{WEEK_NAME[d]}{'出摊' if d in shop['days'] else '不出摊'}。"
            return out(f"{pre}收摊时间是 {shop['time_end']}（{h}）。", ["time_end"])
        if d is None and re.search(r"周末", q):
            d = 6
        if d is not None and shop.get("days"):
            on = d in shop["days"]
            word = WEEK_NAME[d] if not re.search(r"周末", q) else "周末"
            if re.search(r"周末", q):
                on = 6 in shop["days"] or 7 in shop["days"]
            return out(f"{word}{'出摊' if on else '不出摊'}。出摊时间：{h}。", ["days"])
        if re.search(r"收摊|几点(结束|关|走)", q) and shop.get("time_end"):
            return out(f"收摊时间是 {shop['time_end']}（{h}）。", ["time_end"])
        return out(f"出摊时间：{h}" + (f"，地点：{shop['location']}" if shop.get("location") else "") + "。", ["days", "time"])

    if intent == "where":
        if not shop.get("location"):
            return unknown()
        return out(f"摊位在{shop['location']}" + (f"，出摊时间 {_hours(shop)}" if _hours(shop) else "") + "。", ["location"])

    if intent == "pay":
        pay = shop.get("payment") or {}
        if not pay:
            return unknown()
        for k, rx in (("微信", r"微信"), ("支付宝", r"支付宝"), ("现金", r"现金"), ("银行卡", r"银行卡|刷卡")):
            if re.search(rx, q):
                if k in pay:
                    ok_list = "、".join(x for x, v in pay.items() if v)
                    return out(f"{'可以' if pay[k] else '不支持'}{k}付款。店主写的付款方式：{ok_list}。", ["payment"])
                ok_list = "、".join(x for x, v in pay.items() if v)
                return out(f"店主没有说能不能用{k}，写明可以用的是：{ok_list}。", ["payment"], True)
        return out("付款方式：" + "、".join(x for x, v in pay.items() if v) + "。", ["payment"])

    if intent == "delivery":
        if shop.get("delivery") is None:
            return unknown()
        if shop["delivery"]:
            return out(f"可以送。店主说：{shop.get('delivery_note') or '可以配送'}。", ["delivery"])
        return out(f"不送，需要到摊位购买（店主说：{shop.get('delivery_note')}）。摊位在{shop.get('location') or '店主未写明'}。", ["delivery"])

    if intent == "reserve":
        if shop.get("reservation") is None:
            return unknown()
        if shop["reservation"]:
            c = f"，微信 {shop['wechat']}" if shop.get("wechat") else ""
            return out(f"可以。店主说：{shop.get('reservation_note')}{c}。", ["reservation"])
        return out(f"不接受预订（店主说：{shop.get('reservation_note')}），出摊时现场购买。", ["reservation"])

    if intent == "promo":
        if shop.get("promo"):
            return out(f"店主写的优惠：{shop['promo']}。其它优惠店主没有提供。", ["promo"])
        return out("店主没有提供优惠或议价信息，价格按标价。可以留言问店主。", [], True)

    if intent == "contact":
        if shop.get("wechat"):
            return out(f"店主微信：{shop['wechat']}（虚构示例）。也可以点「留言给店主」。", ["wechat"])
        if shop.get("phone"):
            return out(f"店主电话：{shop['phone']}。", ["phone"])
        return unknown()

    if intent == "story":
        if shop.get("story"):
            return out(f"店主说：{shop['story']}", ["story"])
        return unknown()

    if intent == "recommend":
        if shop.get("signature"):
            sp = match_products(shop["signature"], products)
            extra = f"，{fmt_price(sp[0])}" if sp else ""
            return out(f"店主写的招牌是{shop['signature']}{extra}。全部商品：{_plist(products)}。", ["signature"])
        return out(f"店主没有指定推荐款，我不替店主推荐。目前在售：{_plist(products)}。", ["products"])

    # other
    if hit:
        p = hit[0]
        extra = f"店主写明：「{'；'.join(p['facts'][:2])}」。" if p.get("facts") else ""
        if extra:
            return out(f"{p['name']}：{fmt_price(p)}。{extra}其它情况店主没有提供。", ["products"])
        return out(f"{p['name']}：{fmt_price(p)}。你问的这一点店主没有提供，可以留言问店主。", ["products"], True)
    return unknown()


def _asked_item(q: str) -> str:
    m = re.search(r"(?:有没有|有|卖不卖|卖|还有|想买|买)([\u4e00-\u9fa5A-Za-z]{2,8}?)(?:吗|呢|卖|吧|？|\?|$|多少|的价格|怎么)", q)
    if not m:
        return ""
    w = m.group(1)
    if re.fullmatch(r"什么|啥|哪些|东西|商品|的|没有|多少|优惠|活动", w):
        return ""
    return w


def _productish(w: str) -> bool:
    if any(re.search(CATEGORIES[k][1], w) for k in CATEGORIES):
        return True
    return bool(re.search(r"(茶|奶|酒|饮|汁|水|面|粉|饭|饼|糕|包|衣|衫|裤|帽|鞋|戒|链|钉|环|花|草|盆|杯|糖|果|糕|球|扣|子|萝|兰|竹|菊|植|肉|酱|蛋|豆)$", w))


def _quote(shop: dict, q: str) -> str:
    """问题和店主某句原话（已过滤）重合足够多时，原样引用；不编造。"""
    chars = {ch for ch in q if "\u4e00" <= ch <= "\u9fa5" and ch not in _STOP and ch not in "店主老板摊位家问吃买卖要会好用"}
    bigrams = {q[i:i + 2] for i in range(len(q) - 1) if not (set(q[i:i + 2]) & _STOP)}
    best, score = "", 0
    for f in shop.get("facts", []):
        if re.search(r"\d+\s*元", f) and not re.search(r"满\d+元", f):
            continue
        s = sum(1 for ch in chars if ch in f) + 2 * sum(1 for b in bigrams if b in f)
        if s > score:
            best, score = f, s
    return best if score >= 3 else ""


def build_seconds_text(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60} 分 {sec % 60} 秒"


def now() -> float:
    return time.time()
