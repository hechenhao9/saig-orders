"""把一句口语记账（语音识别的结果或手打的字）拆成账目。

规则解析，不依赖任何云端服务：
- 中文数字：三十二、两百五、一千二、十八块五、五毛、3斤半、一万二
- 一句话里多笔账："卖了四十二碗鱼籽炸酱面每碗十八，进了二十斤猪肉花了四百六"
- 收入 / 支出判断：卖了、收了、进账 → 收入；进了、买了、花了、付了、交了、发工资 → 支出
- 菜名按拼音模糊匹配（识别常把 籽→子、碗→万），没说单价就取菜单价
- "每碗十八 / 十八一碗 / 单价" 是单价；"一共 / 总共 / 花了 / 合计" 是总额
- 今天 / 昨天 / 前天 / 12月17号
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from pypinyin import lazy_pinyin

DIGITS = {"零": 0, "〇": 0, "一": 1, "幺": 1, "二": 2, "两": 2, "俩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
          "八": 8, "九": 9}
UNITS_NUM = {"十": 10, "百": 100, "千": 1000}
NUM_CHARS = "零〇一幺二两俩三四五六七八九十百千万点0123456789.半"

QTY_UNITS = ["公斤", "千克", "斤", "克", "碗", "份", "个", "杯", "瓶", "袋", "箱", "包", "桶", "根", "盒", "件", "打",
             "板", "单", "笔", "张", "听", "罐", "把", "捆", "条", "块钱"]
MONEY_UNITS = ["块钱", "块", "元", "毛", "角"]
# what speech recognition writes right after a number instead of the unit we expect
UNIT_HOMOPHONES = {"倍": "杯", "北": "杯", "分": "份", "晚": "碗", "完": "碗", "玩": "碗", "快": "块", "园": "元", "圆": "元", "原": "元", "平": "瓶",
                   "枪": "箱", "相": "箱", "香": "箱", "代": "袋", "带": "袋", "跟": "根", "合": "盒", "和": "盒",
                   "被": "杯", "背": "杯", "杆": "根"}

INCOME_VERBS = ["卖了", "卖出", "卖掉", "售出", "出了", "收了", "收入", "进账", "营业额", "到账", "入账", "收到", "卖"]
EXPENSE_VERBS = ["进了", "进货", "买了", "采购", "花了", "付了", "交了", "支出", "给了", "发了", "开了", "补了", "订了",
                 "买", "进", "付"]
TOTAL_WORDS = ["一共", "总共", "合计", "总计", "共计", "花了", "付了", "共", "总价", "总额", "收了", "收入", "进账", "到账"]
UNIT_PRICE_WORDS = ["每", "单价", "一碗", "一份", "一斤", "一个", "一杯", "一瓶", "一箱", "一袋", "一根", "一板"]

# expense items → category; first match wins (longest names first)
EXPENSE_ITEMS = {
    "食材": ["鱼籽", "鱼子", "猪肉末", "肉末", "猪肉", "五花肉", "牛肉", "面条", "碱水面", "面粉", "黄瓜", "鸡蛋", "豆干",
           "豆腐干", "海带丝", "海带", "豆芽", "黄酱", "甜面酱", "豆瓣酱", "大酱", "酱油", "香醋", "醋", "食用油", "菜籽油",
           "油", "葱", "姜", "蒜", "辣椒", "香菇", "乌梅", "山楂", "酸梅汤料", "绿豆", "白糖", "冰糖", "豆奶", "盐", "味精",
           "鸡精", "花椒", "八角", "桂皮", "香料", "调料", "米", "蔬菜", "青菜"],
    "包材": ["打包盒", "餐盒", "一次性筷子", "筷子", "打包袋", "塑料袋", "袋子", "纸巾", "吸管", "杯子"],
    "房租": ["房租", "租金", "铺租"],
    "水电燃气": ["电费", "水费", "燃气费", "燃气", "煤气费", "煤气", "液化气", "水电费", "水电"],
    "人工": ["工资", "工钱", "提成", "奖金"],
    "平台费": ["平台费", "抽成", "推广费", "服务费"],
    "杂项": ["维修", "修理", "清洁", "洗洁精", "垃圾费", "卫生费", "物业费", "网费", "电话费"],
}
INCOME_ITEMS = {"外卖": "外卖平台进账", "美团": "外卖平台进账", "饿了么": "外卖平台进账", "现金": "现金收入",
                "微信": "微信收款", "支付宝": "支付宝收款", "包场": "包场收入", "团餐": "团餐收入", "营业额": "营业额"}
DEFAULT_UNIT = {"面条": "斤", "猪肉": "斤", "猪肉末": "斤", "肉末": "斤", "牛肉": "斤", "鱼籽": "斤", "鸡蛋": "个", "黄瓜": "根",
                "豆干": "斤", "海带丝": "斤", "豆芽": "斤", "香菇": "斤", "豆奶": "瓶", "绿豆": "斤", "黄酱": "斤"}
CANON = {"鱼子": "鱼籽", "肉末": "猪肉末", "豆腐干": "豆干", "海带": "海带丝", "碱水面": "面条", "煤气": "燃气",
         "煤气费": "燃气费", "工钱": "工资", "租金": "房租", "铺租": "房租", "餐盒": "打包盒", "水电": "水电费"}


# ---------------------------------------------------------------- numbers

def cn_to_num(s: str) -> float | None:
    """'三十二'→32, '两百五'→250, '一千二'→1200, '一万二'→12000, '十八点五'→18.5, '3斤半' handled by caller."""
    s = s.strip()
    if not s:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    if "点" in s:
        a, b = s.split("点", 1)
        ia = cn_to_num(a) if a else 0
        if ia is None or not b:
            return ia
        dec = "".join(str(DIGITS[c]) if c in DIGITS else (c if c.isdigit() else "") for c in b)
        return float(f"{int(ia)}.{dec}") if dec else ia
    if re.search(r"\d", s):  # mixed like 3千 / 1万2
        s = re.sub(r"\d", lambda m: "零一二三四五六七八九"[int(m.group())], s)
    total, section, num = 0, 0, 0
    last_unit = None
    for i, ch in enumerate(s):
        if ch in DIGITS:
            num = DIGITS[ch]
        elif ch in UNITS_NUM:
            u = UNITS_NUM[ch]
            if num == 0 and u == 10:
                num = 1
            section += num * u
            num = 0
            last_unit = u
        elif ch == "万":
            section += num
            total += section * 10000
            section, num = 0, 0
            last_unit = 10000
        else:
            return None
    # colloquial tail: 两百五 = 250, 一千二 = 1200, 一万二 = 12000, 三十 = 30
    if num and last_unit and last_unit >= 100 and s[-1] in DIGITS and (len(s) < 2 or s[-2] not in "零〇"):
        num *= last_unit // 10
    return float(total + section + num)


def _fmt(v: float) -> float | int:
    return int(v) if float(v).is_integer() else round(v, 2)


# ---------------------------------------------------------------- normalisation

def normalize(text: str) -> str:
    t = text.strip()
    t = t.translate(str.maketrans("０１２３４５６７８９，。；：！？、．", "0123456789,.;:!?,."))
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t)
    t = t.replace("块钱", "块").replace("人民币", "").replace("RMB", "")
    t = re.sub(r"\s+", "", t)
    # number homophones in front of a unit: 鸡蛋凉板 → 两板, 九欠 → 九千
    t = re.sub(r"(?<![0-9一二三四五六七八九十百千])[凉亮量俩](?=[板个斤箱袋碗份杯瓶根盒包])", "两", t)
    t = re.sub(r"([一二三四五六七八九两])[欠前钱](?![0-9一二三四五六七八九十])", lambda m: m.group(1) + "千", t)
    # 鸡蛋两板 is often heard as 鸡蛋两百 when a total follows: "鸡蛋两百一共三十六块"
    t = re.sub(r"(鸡蛋|蛋)([一二两三四五六七八九十]{1,2})[百摆拜败](?=一共|总共|共|花了|合计)", r"\1\2板", t)
    # unit homophones right after a number: 四十二晚 → 四十二碗, 十八快 → 十八块
    t = re.sub(f"([{NUM_CHARS}])([{''.join(UNIT_HOMOPHONES)}])",
               lambda m: m.group(1) + UNIT_HOMOPHONES[m.group(2)], t)
    return t


def _fix_wan(t: str, item_starts: set[str]) -> str:
    """'四十二万鱼籽面' → '四十二碗鱼籽面': 万 right after a small number and before an item is the bowl unit."""
    def rep(m):
        num, nxt = m.group(1), m.group(2)
        v = cn_to_num(num)
        if v is not None and v < 1000 and nxt not in NUM_CHARS + "块元" and (
                nxt in item_starts or nxt in "鱼牛素炸面儿双单套凉卤加酸绿豆小大"):
            return num + "碗" + nxt
        return m.group(0)
    return re.sub(f"([{NUM_CHARS.replace('万', '')}]+)万(.)", rep, t)


# ---------------------------------------------------------------- dates

def parse_date(t: str, today: date) -> tuple[date, str]:
    m = re.search(r"(\d{1,2}|[一二三四五六七八九十]+)月(\d{1,2}|[一二三四五六七八九十]+)[号日]", t)
    if m:
        mo, d = int(cn_to_num(m.group(1))), int(cn_to_num(m.group(2)))
        y = today.year if (mo, d) <= (today.month, today.day) else today.year - 1
        try:
            return date(y, mo, d), t.replace(m.group(0), "")
        except ValueError:
            pass
    m = re.search(r"(?<![月\d])(\d{1,2}|[一二三四五六七八九十]+)[号]", t)
    if m:
        d = int(cn_to_num(m.group(1)) or 0)
        if 1 <= d <= 31:
            mo, y = today.month, today.year
            if d > today.day:
                mo -= 1
                if mo == 0:
                    mo, y = 12, y - 1
            try:
                return date(y, mo, d), t.replace(m.group(0), "")
            except ValueError:
                pass
    for w, off in (("大前天", 3), ("前天", 2), ("昨天", 1), ("昨日", 1), ("今天", 0), ("今日", 0)):
        if w in t:
            return today - timedelta(days=off), t.replace(w, "")
    return today, t


# ---------------------------------------------------------------- item matching

def _py(s: str) -> str:
    return " ".join(lazy_pinyin(s))


class Matcher:
    """Find menu items / expense items in a phrase, tolerant to ASR homophones (pinyin match)."""

    def __init__(self, menu: list[dict]):
        self.names: list[tuple[str, str, str, dict | None]] = []  # (surface, canonical, kind, menu_row)
        for m in menu:
            self.names.append((m["name"], m["name"], "menu", m))
            for a in (m.get("aliases") or "").replace("，", ",").split(","):
                if a.strip():
                    self.names.append((a.strip(), m["name"], "menu", m))
        for cat, words in EXPENSE_ITEMS.items():
            for w in words:
                self.names.append((w, CANON.get(w, w), "exp:" + cat, None))
        for w, canon in INCOME_ITEMS.items():
            self.names.append((w, canon, "inc", None))
        # longest surface first so 双份鱼籽炸酱面 beats 鱼籽炸酱面 beats 炸酱面
        self.names.sort(key=lambda r: -len(r[0]))
        self.py = [(lazy_pinyin(n[0]), n) for n in self.names]
        self.starts = {n[0][0] for n in self.names}

    def find(self, phrase: str, only: str | None = None) -> list[tuple[int, int, tuple]]:
        """Return non-overlapping (start, end, name) matches.

        Longest names first; each name tries the exact text, then a pinyin match that tolerates what speech
        recognition gets wrong: same sound different character (鱼子/鱼籽), one near-sound syllable
        (茶酱面/炸酱面, 猪肉窝/猪肉末), or one dropped syllable in a long name (鱼炸酱面).
        only: "sell" → menu items and income words, "buy" → expense items, None → all."""
        def ok(kind):
            return only is None or (only == "sell" and kind in ("menu", "inc")) or (only == "buy" and kind.startswith("exp:"))
        taken = [False] * len(phrase)
        syl = lazy_pinyin(phrase)
        aligned = len(syl) == len(phrase)
        out = []

        def take(i, j, name):
            out.append((i, j, name))
            for k in range(i, j):
                taken[k] = True

        # 1) exact text for every name
        for pys, name in self.py:
            surface, canon, kind, row = name
            if not ok(kind):
                continue
            n = len(surface)
            start = 0
            while True:
                i = phrase.find(surface, start)
                if i < 0:
                    break
                if not any(taken[i:i + n]):
                    take(i, i + n, name)
                start = i + 1
        if not aligned:
            out.sort()
            return out

        def free_or_shorter(i, j):
            """The window is free, or covered only by exact matches of shorter names lying inside it."""
            inside = [m for m in out if m[0] < j and m[1] > i]
            return all(m[0] >= i and m[1] <= j and (m[1] - m[0]) < (j - i) for m in inside), inside

        # 2) near-sound pinyin, longest names first; may replace a shorter name found inside (炸酱面 in 儿童小分炸酱面)
        for pys, name in self.py:
            surface, canon, kind, row = name
            n = len(surface)
            if not ok(kind) or n < 2:
                continue
            budget = 0 if n == 2 else 0.5 if n <= 4 else 1.0
            windows = [(i, i + n, syl[i:i + n], 0) for i in range(0, len(phrase) - n + 1)]
            if n >= 5:  # one syllable dropped: 鱼炸酱面 → 鱼籽炸酱面
                windows += [(i, i + n - 1, syl[i:i + n - 1], 1) for i in range(0, len(phrase) - n + 2)]
            for i, j, w, dropped in windows:
                if phrase[i] in NUM_CHARS or phrase[j - 1] in NUM_CHARS:
                    continue  # item names never start or end with a spoken number
                good, inside = free_or_shorter(i, j)
                if not good or any(m[2] is name for m in inside):
                    continue
                lim = 0.5 if inside else budget  # overriding an exact shorter match needs a closer sound
                if (not dropped and _dist(w, pys) <= lim) or \
                        (dropped and any(w == pys[:k] + pys[k + 1:] for k in range(1, n))):
                    for m in inside:
                        out.remove(m)
                        for k in range(m[0], m[1]):
                            taken[k] = False
                    take(i, j, name)
        out.sort()
        return out


INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "r", "z", "c",
            "s", "y", "w")


def _split(sy: str) -> tuple[str, str]:
    for ini in INITIALS:
        if sy.startswith(ini):
            fin = sy[len(ini):]
            if ini in ("y", "j", "q", "x") and fin.startswith("u"):
                fin = "v" + fin[1:]  # 鱼 yu is ü, not u: 鱼 must not sound like 素
            return ini, fin
    return "", sy


def _dist(a: list[str], b: list[str]) -> float:
    d = 0.0
    for x, y in zip(a, b):
        if x == y:
            continue
        (ia, fa), (ib, fb) = _split(x), _split(y)
        d += 0.5 if fa == fb or (ia == ib and ia) else 1.0
    return d


# ---------------------------------------------------------------- segmentation

_VERB_RE = None


def _verb_re():
    global _VERB_RE
    if _VERB_RE is None:
        verbs = sorted(set(INCOME_VERBS + EXPENSE_VERBS), key=len, reverse=True)
        _VERB_RE = re.compile("|".join(map(re.escape, verbs)))
    return _VERB_RE


def segments(t: str) -> list[str]:
    parts = [p for p in re.split(r"[,.;!?，。；！？、]|还有|另外|然后|再就是|以及|加上(?=[进买付交花])", t) if p]
    out = []
    for p in parts:
        # split before each strong verb (卖了/进了/买了/付了/交了/收了…) that is not the start
        idx = [m.start() for m in re.finditer(
            r"卖了|卖出|售出|收了|进了|买了|采购|付了|交了|发了|给了|进账|到账|外卖|房租|电费|水费|燃气费|工资", p)]
        cuts = [0] + [i for i in idx if i > 0] + [len(p)]
        for a, b in zip(cuts, cuts[1:]):
            if p[a:b]:
                out.append(p[a:b])
    return out


def split_items(seg: str, matcher: "Matcher") -> list[str]:
    """'卖了十五个卤蛋二十杯酸梅汤' → ['卖了十五个卤蛋', '二十杯酸梅汤'];  '牛肉面十碗素面五碗' → two parts."""
    sell = matcher.find(seg, "sell")
    buy = matcher.find(seg, "buy")
    found = sell if len(sell) >= len(buy) else buy
    if found:
        # "进账八百五鸡蛋两板…": a finished amount right before an item starts a new entry
        m = re.search(f"(进账|到账|入账|收了|花了|付了|一共|总共|合计)[{NUM_CHARS}]+(块|元)?$", seg[:found[0][0]])
        if m and found[0][0] > 0:
            return [seg[:found[0][0]]] + split_items(seg[found[0][0]:], matcher)
    if len(found) < 2:
        return [seg]
    first_s = found[0][0]
    num_first = bool(re.search(f"[{NUM_CHARS}]+[{''.join(QTY_UNITS)}]?$", seg[:first_s])) and \
        bool(re.search(f"[{NUM_CHARS}]", seg[:first_s]))
    cuts = []
    for s_, e_, _ in found[1:]:
        if num_first:
            m = re.search(f"[{NUM_CHARS}]+(?:{'|'.join(QTY_UNITS)})?$", seg[:s_])
            cut = m.start() if m else s_
        else:
            cut = s_
        cuts.append(cut)
    parts, prev = [], 0
    for c in cuts:
        if c > prev:
            parts.append(seg[prev:c])
            prev = c
    parts.append(seg[prev:])
    return [p for p in parts if p]


# ---------------------------------------------------------------- one segment → partial entry

NUM_RE = re.compile(f"[{NUM_CHARS}]+")


def _numbers(seg: str):
    """Yield (start, end, value, unit, kind) for each number with its following unit."""
    for m in NUM_RE.finditer(seg):
        raw = m.group()
        if raw in ("点", "半", "十点") or raw.strip("点") == "":
            continue
        nxt = seg[m.end():m.end() + 1]
        if raw in ("一", "两") and nxt and nxt in "共下起些样直次般会定边":
            continue  # 一共 / 一下 / 一起 are words, not numbers
        rest = seg[m.end():]
        half = raw.endswith("半")
        core = raw[:-1] if half else raw
        v = cn_to_num(core.rstrip("点"))
        if v is None:
            continue
        unit, kind, end = "", "bare", m.end()
        for u in MONEY_UNITS:
            if rest.startswith(u):
                unit, kind, end = u, "money", m.end() + len(u)
                break
        else:
            for u in QTY_UNITS:
                if rest.startswith(u):
                    unit, kind, end = u, "qty", m.end() + len(u)
                    break
        if half:
            v += 0.5
        if kind == "money":
            if unit in ("毛", "角"):
                v = v / 10
            else:
                # 十八块五 / 十八块五毛 / 一块二
                mm = re.match(f"([{''.join(DIGITS)}0-9])(毛|角)?", seg[end:])
                if mm and not re.match(f"[{''.join(DIGITS)}0-9]+[{''.join(QTY_UNITS)}]", seg[end:]):
                    d = DIGITS.get(mm.group(1), None)
                    d = int(mm.group(1)) if d is None else d
                    v += d / 10
                    end += len(mm.group(0))
                elif seg[end:].startswith("半"):
                    v += 0.5
                    end += 1
        else:
            if rest[len(unit):].startswith("半") and kind == "qty":
                v += 0.5
                end += 1
        yield m.start(), end, v, unit, kind


def parse_segment(seg: str, matcher: Matcher, mode_hint: str | None) -> dict:
    e = {"raw": seg, "flags": [], "kind": None, "item": None, "category": None, "menu_id": None, "menu_price": None,
         "qty": None, "unit": "", "unit_price": None, "amount": None}
    if any(seg.startswith(v) or v in seg[:4] for v in ("卖了", "卖出", "卖掉", "售出", "出了")):
        e["kind"] = "收入"
    elif any(v in seg for v in ("收了", "收入", "进账", "营业额", "到账", "入账", "收到")):
        e["kind"] = "收入"
    elif any(v in seg for v in ("进了", "进货", "买了", "采购", "花了", "付了", "交了", "支出", "发了", "给了", "开了",
                                "补了", "订了")):
        e["kind"] = "支出"
    elif seg.startswith("卖"):
        e["kind"] = "收入"
    elif seg.startswith(("买", "进", "付")):
        e["kind"] = "支出"

    sell, buy = matcher.find(seg, "sell"), matcher.find(seg, "buy")
    # 牛肉 inside 牛肉炸酱面 is part of the dish name, not a purchase of beef
    buy = [b for b in buy if not any(s0 <= b[0] and b[1] <= s1 and (s1 - s0) > (b[1] - b[0]) and seg[s0:s1] == nm[0]
                                     for s0, s1, nm in sell)]
    sell = [x for x in sell if seg[x[0]:x[1]] == x[2][0] or not any(
        (b0 < x[1] and x[0] < b1) and (b1 - b0) >= (x[1] - x[0]) for b0, b1, _ in buy)]
    if e["kind"] is None and (sell or buy):
        # no verb: purchase units (斤/箱/板/袋…) or an ingredient-only word mean an expense
        unit_m = re.search(f"[{NUM_CHARS}]+(斤|公斤|千克|克|箱|板|袋|捆|桶|包|把)", seg)
        alias_only = buy and sell and buy[0][2][0] == sell[0][2][0] and sell[0][2][1] != sell[0][2][0]
        if buy and (unit_m or not sell or alias_only):
            e["kind"] = "支出"
        else:
            e["kind"] = "收入"
    if e["kind"] == "支出" and sell and not buy and re.match(r"^(买了|买)", seg):
        # 买 / 卖 differ only in tone and speech recognition mixes them up; nobody buys bowls of their own dish
        e["kind"] = "收入"
        e.setdefault("flags", []).append("听成了“买”，按菜单上的菜记为卖出，请核对")
    found = sell if e["kind"] == "收入" and sell else buy if e["kind"] == "支出" and buy else (sell or buy)
    item_span = None
    if found:
        s, en, (surface, canon, kind, row) = found[0]
        item_span = (s, en)
        e["item"] = canon
        if kind == "menu":
            e["menu_id"], e["menu_price"], e["category"] = row["id"], row["price"], "菜品销售"
            e["unit"] = row.get("unit") or "份"
            e["kind"] = e["kind"] or "收入"
        elif kind == "inc":
            e["category"] = "其他收入"
            e["kind"] = "收入"
        else:
            e["category"] = kind[4:]
            e["kind"] = e["kind"] or "支出"
            e["unit"] = DEFAULT_UNIT.get(canon, "")
    nums = list(_numbers(seg))
    money, qtys, bare = [], [], []
    for st, en, v, unit, kind in nums:
        if item_span and st >= item_span[0] and en <= item_span[1]:
            continue  # digits inside an item name
        if kind == "money":
            money.append((st, en, v))
        elif kind == "qty":
            qtys.append((st, en, v, unit))
        else:
            bare.append((st, en, v))
    if qtys:
        st, en, v, unit = qtys[0]
        e["qty"], e["unit"] = v, ("斤" if unit in ("公斤", "千克") and False else unit)
        if unit in ("公斤", "千克"):
            e["qty"], e["unit"] = v * 2, "斤"
        elif unit == "克":
            e["qty"], e["unit"] = round(v / 500, 3), "斤"

    def is_unit_price(st: int, en: int) -> bool:
        before = seg[max(0, st - 3):st]
        after = seg[en:en + 2]
        if any(w in before for w in ("每", "单价", "一碗", "一份", "一斤", "一个", "一杯", "一瓶")):
            return True
        if re.match(r"一[碗份斤个杯瓶箱袋根板盒]", after) or after.startswith("每"):
            return True
        return False

    def is_total(st: int) -> bool:
        before = seg[max(0, st - 3):st]
        return any(w in before for w in TOTAL_WORDS)

    cands = [(st, en, v, "money") for st, en, v in money] + [(st, en, v, "bare") for st, en, v in bare]
    cands.sort()
    for st, en, v, k in cands:
        if is_unit_price(st, en):
            e["unit_price"] = round(v * 100)
        elif is_total(st):
            e["amount"] = round(v * 100)
        elif k == "bare" and e["qty"] is None and not money and len(cands) >= 2 and st == cands[0][0]:
            # 鸡蛋三十 四十五 → first bare = qty
            e["qty"] = v
        elif e["amount"] is None and e["unit_price"] is None:
            # a lone price: decide unit price vs total by size against the menu price / qty
            if e["menu_price"] and e["qty"] and abs(v * 100 - e["menu_price"]) <= e["menu_price"] * 0.5 \
                    and v * 100 < e["menu_price"] * e["qty"] * 0.6:
                e["unit_price"] = round(v * 100)
            else:
                e["amount"] = round(v * 100)
        elif e["amount"] is None:
            e["amount"] = round(v * 100)
    # quantity with no unit for countable menu items: 卖了三十 鱼籽炸酱面 → handled above via bare
    if e["qty"] is None and e["menu_id"] and bare and e["amount"] is not None and e["unit_price"] is None:
        pass
    return e


def _finish(e: dict, notes: list[str]) -> dict:
    q = e.get("qty")
    if e["unit_price"] is None and e["menu_price"] and e["kind"] == "收入" and e["amount"] is None:
        e["unit_price"] = e["menu_price"]
        e.setdefault("flags", []).append("单价取自菜单")
    if e["amount"] is None and e["unit_price"] is not None and q:
        e["amount"] = round(e["unit_price"] * q)
    if e["unit_price"] is None and e["amount"] is not None and q:
        e["unit_price"] = round(e["amount"] / q)
    if q is None and e["unit_price"] and e["amount"]:
        e["qty"] = _fmt(e["amount"] / e["unit_price"])
    if e["qty"] is not None:
        e["qty"] = _fmt(e["qty"])
    if e["menu_price"] and e["unit_price"] and e["unit_price"] != e["menu_price"]:
        e.setdefault("flags", []).append(f"说的单价和菜单价 {e['menu_price'] / 100:g} 元不同")
    if not e["item"] and e["kind"] == "收入" and e["amount"] is not None:
        e["item"], e["category"] = "口述营业额", "其他收入"
        e.setdefault("flags", []).append("没说卖的是什么，记为当日营业额；如果已用扫码点单，注意别重复记")
    if not e["item"]:
        e.setdefault("flags", []).append("没听出是什么，请补上品名")
    if e["amount"] is None:
        e.setdefault("flags", []).append("没听出金额")
    if not e["kind"]:
        e["kind"] = "支出"
        e.setdefault("flags", []).append("没听出是收入还是支出，先按支出")
    e["category"] = e["category"] or ("其他收入" if e["kind"] == "收入" else "杂项")
    return e


def parse(text: str, menu: list[dict], today: date | None = None) -> dict:
    """Return {"date": "YYYY-MM-DD", "entries": [...], "text": normalized}."""
    today = today or date.today()
    matcher = Matcher(menu)
    t = normalize(text)
    t = _fix_wan(t, matcher.starts)
    d, t = parse_date(t, today)
    segs = []
    for clause in re.split(r"[,.;!?，。；！？、]", t):
        if not clause:
            continue
        found = matcher.find(clause)
        first_num = NUM_RE.search(clause)
        if found and len(found) >= 2 and first_num and found[0][0] < first_num.start() and \
                not any(clause.startswith(v) for v in ("进了", "买了", "卖了", "采购", "付了", "交了")):
            # item-first speech: "鱼籽炸酱面卖了五十碗，牛肉面卖了十二碗" → cut before each item
            cuts = [f[0] for f in found] + [len(clause)]
            if cuts[0] > 0:
                cuts[0] = 0
            segs += [clause[a:b] for a, b in zip(cuts, cuts[1:]) if clause[a:b]]
        else:
            segs += [p for s_ in segments(clause) for p in split_items(s_, matcher)]
    raw_entries = [parse_segment(s, matcher, None) for s in segs]
    # merge: a segment with only money/qty and no item belongs to the previous item ("…猪肉 花了四百六")
    merged: list[dict] = []
    for e in raw_entries:
        if merged and not e["item"]:
            p = merged[-1]
            if e["amount"] is not None and p["amount"] is None:
                p["amount"] = e["amount"]
                p["raw"] += e["raw"]
                if p["kind"] is None:
                    p["kind"] = e["kind"]
                if e["unit_price"] is not None and p["unit_price"] is None:
                    p["unit_price"] = e["unit_price"]
                continue
            if e["unit_price"] is not None and p["unit_price"] is None:
                p["unit_price"] = e["unit_price"]
                p["raw"] += e["raw"]
                continue
            if e["qty"] is not None and p["qty"] is None:
                p["qty"], p["unit"] = e["qty"], e["unit"] or p["unit"]
                p["raw"] += e["raw"]
                continue
            if e["amount"] is None and e["qty"] is None and e["unit_price"] is None:
                continue  # filler words
        if merged and e["item"] and not merged[-1]["item"] and merged[-1]["amount"] is None and merged[-1]["qty"] is None:
            # "进了" + "猪肉二十斤" split apart
            e["kind"] = e["kind"] or merged[-1]["kind"]
            merged[-1] = e
            continue
        # kind carries over: "卖了三十碗鱼籽面 十碗牛肉面"
        if e["kind"] is None and merged:
            e["kind"] = merged[-1]["kind"]
        merged.append(e)
    entries = [_finish(e, []) for e in merged if e["item"] or e["amount"] is not None]
    return {"date": d.isoformat(), "entries": entries, "text": t}
