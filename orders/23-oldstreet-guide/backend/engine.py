"""#23 江岸老街故事讲解 — deterministic, cited question answering over hand-checked fact cards.

Every answer sentence is a fact card copied from kb/buildings.json, and every card carries the ids
of the public sources it was taken from (kb/sources.json). Nothing is generated. Whether to say
"暂无确切资料" is decided here, by rules over the question and the cards — never by a model:

* no building in the question and none selected                  -> need_building
* the question names a site outside the 10 covered buildings      -> out_of_scope
* the question asks for a kind of fact no card of that building has
  (designer, residents, ticket price, gossip / anecdotes ...)     -> no_record
* the question names a person or a year that no matching card mentions -> no_record
* no recognised intent and the best text-overlap score < MIN_SCORE  -> no_record
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
KB = HERE / "kb"
REFUSAL_ZH = "暂无确切资料"
REFUSAL_EN = "No reliable record available"
MIN_SCORE = 2.0  # free-text path: at least two shared informative bigrams / words with a card
MAX_FACTS = 4

# ---------------------------------------------------------------- intents
# topic -> trigger words. Order matters only for display. Topics no card ever carries
# (designer except Zhan, residents except two sites, ticket, anecdote) make refusals explicit.
INTENTS_ZH: dict[str, list[str]] = {
    "anecdote": ["八卦", "绯闻", "恋爱", "情人", "爱情", "感情", "恋情", "夫人", "妻子", "太太", "婚姻", "私事", "家事", "情感", "私生活", "传闻", "传说", "野史", "秘闻", "轶事", "趣事",
                 "闹鬼", "鬼", "妖", "邪", "风水", "外遇", "丑闻", "小道消息", "情史", "风流", "宝藏", "密道", "地道", "灵异"],
    "reason": ["为什么", "为何", "什么原因", "原因"],
    "speech": ["说了什么", "讲了什么", "讲话", "演讲", "原话", "说过什么"],
    "bio": ["去世", "逝世", "死于", "出生", "生于", "几岁", "生平"],
    "ticket": ["门票", "票价", "多少钱", "收费", "免费吗", "要钱"],
    "residents": ["谁住", "住过", "住着", "住在这", "住户", "房客", "居住", "生活过", "住了", "住在"],
    "designer": ["谁设计", "设计者", "设计师", "建筑师", "设计的", "哪家洋行设计", "设计"],
    "builder": ["谁建", "谁盖", "谁修", "建造者", "出资", "投资", "谁造", "谁出钱", "建造的", "盖的"],
    "built": ["哪年", "哪一年", "什么时候建", "何时建", "建成", "始建", "建于", "年代", "多少年", "多久了", "多少岁",
              "几年建", "什么时候盖", "更早", "哪个早", "哪个先", "哪个老", "最老", "什么年代", "历史有多久", "有多老", "建造时间", "什么时候修", "落成", "初建"],
    "address": ["地址", "在哪", "哪里", "位置", "哪条街", "怎么走", "门牌", "几号", "在什么地方", "位于"],
    "style": ["风格", "样式", "结构", "几层", "外观", "建筑特色", "长什么样", "什么式", "材料", "红砖", "特色"],
    "use": ["原来", "最初", "用途", "做什么用", "干什么的", "以前是", "当年是", "原先", "曾经是", "过去是", "做什么的", "是干嘛"],
    "event": ["发生", "事件", "会议", "开会", "大事", "意义", "成立", "停用", "停止使用", "关闭", "废弃", "选出", "批评", "搬走", "移驻", "搬到", "搬去", "迁到", "迁往", "迁去"],
    "protection": ["文保", "级别", "保护单位", "国保", "批次", "文物保护", "保护级别", "公布", "遗产", "名录", "优秀历史建筑"],
    "current": ["现在", "如今", "目前", "现状", "开放吗", "还在", "改成", "变成", "现为", "能进去", "能参观"],
    "visit": ["开放时间", "几点", "闭馆", "营业时间", "周几", "开门", "关门", "星期", "周一", "周二", "周三", "周四", "周五", "周六", "周日", "周末"],
    "size": ["面积", "多大", "平方米", "占地"],
    "intro": ["介绍", "历史", "讲讲", "讲解", "简介", "是什么", "什么地方", "故事", "说说", "了解一下", "讲一下", "来历"],
}
INTENTS_EN: dict[str, list[str]] = {
    "anecdote": ["gossip", "affair", "romance", "love", "wife", "lover", "girlfriend", "marriage", "mistress", "rumor", "rumour", "legend", "scandal", "ghost", "haunted",
                 "anecdote", "secret", "mistress", "treasure", "tunnel", "private life", "fun fact"],
    "reason": ["why", "what reason"],
    "speech": ["what did .* say", "speech", "said"],
    "bio": ["died", "die", "death", "passed away", "born", "birth"],
    "ticket": ["ticket", "price", "cost", "fee", "how much"],
    "residents": ["who lived", "lived here", "lived in", "live in", "resident", "tenant", "live here", "stayed here", "who stayed", "did .* live"],
    "designer": ["designed", "design", "architect"],
    "builder": ["who built", "built by", "funded", "builder", "paid for", "constructed by"],
    "built": ["older", "oldest", "earlier", "when was", "what year", "which year", "how old", "built in", "completed", "date", "age", "when built",
              "construction began"],
    "address": ["where", "address", "located", "location", "which street", "how do i get"],
    "style": ["style", "architecture", "architectural", "storey", "floors", "structure", "look like", "brick", "material"],
    "use": ["originally", "used for", "purpose", "original use", "what was it", "used to be", "function"],
    "event": ["happened", "event", "meeting", "significance", "founded", "established", "moved", "elected", "stop", "stopped", "closed", "out of use", "ceased", "move", "relocate", "relocated"],
    "protection": ["protect", "heritage", "listed", "listing", "protection level", "cultural relic", "batch"],
    "current": ["now", "today", "currently", "nowadays", "open to", "what is it now", "these days"],
    "visit": ["opening hours", "open hours", "what time", "closed on", "hours", "open on", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "weekend"],
    "size": ["area", "how big", "square", "size"],
    "intro": ["history", "tell me about", "introduce", "introduction", "overview", "what is", "story", "about this", "brief"],
}
# Some cards answer a second kind of question too.
EXTRA_TOPICS = {"zhan.designer": ["designer"], "zhan.life": ["residents", "bio"], "russochinese.soong": ["residents"],
                "bayi.size": ["size"], "orthodox.structure": ["style"]}
# When a question asks for X and no card covers X, show these verified neighbours below the refusal.
RELATED = {"designer": "builder", "residents": "use", "ticket": "current", "visit": "current"}
TOPIC_NAME = {"reason": "原因", "speech": "人物言论", "bio": "人物生卒", "address": "地址", "built": "建成年代", "builder": "建造者/出资者", "designer": "设计者", "style": "建筑风格与结构",
              "use": "原用途", "event": "历史事件", "protection": "文物保护级别", "current": "现状与开放", "visit": "开放时间",
              "size": "面积", "residents": "居住者", "ticket": "门票价格", "anecdote": "轶闻/传说/私人生活", "intro": "简介"}
TOPIC_NAME_EN = {"reason": "reasons / motives", "speech": "what people said", "bio": "births and deaths", "address": "address", "built": "date of construction", "builder": "builder / funder", "designer": "designer",
                 "style": "architecture", "use": "original use", "event": "historical events", "protection": "protection status",
                 "current": "current use", "visit": "opening hours", "size": "floor area", "residents": "residents",
                 "ticket": "ticket price", "anecdote": "anecdotes / legends / private lives", "intro": "overview"}

# Historical figures: if a question names one, at least one answer card must mention them.
PERSONS = {
    "毛泽东": ["mao zedong", "mao tse-tung", "chairman mao"], "孙中山": ["sun yat-sen", "sun yat sen", "sun zhongshan"],
    "蒋介石": ["chiang kai-shek", "chiang kai shek"], "黎元洪": ["li yuanhong"], "宋庆龄": ["soong ching ling", "song qingling", "soong"],
    "宋美龄": ["soong mei-ling", "song meiling"], "宋子文": ["t. v. soong", "song ziwen"], "詹天佑": ["zhan tianyou", "jeme tien yow"],
    "叶挺": ["ye ting"], "项英": ["xiang ying"], "瞿秋白": ["qu qiubai"], "陈独秀": ["chen duxiu"], "周恩来": ["zhou enlai"],
    "邓小平": ["deng xiaoping"], "刘少奇": ["liu shaoqi"], "李立三": ["li lisan"], "张之洞": ["zhang zhidong"],
    "鲍罗廷": ["borodin"], "汪精卫": ["wang jingwei"], "尼古拉": ["nicholas", "tsar"], "巴诺夫": ["banov"],
    "李大钊": ["li dazhao"], "董必武": ["dong biwu"], "朱德": ["zhu de"], "张学良": ["zhang xueliang"], "林徽因": ["lin huiyin"],
    "鲁迅": ["lu xun"], "胡适": ["hu shi"], "徐志摩": ["xu zhimo"], "冯玉祥": ["feng yuxiang"], "列宁": ["lenin"],
}
# Known sites that are NOT among the 10 covered buildings (to refuse instead of guessing a neighbour).
OUT_OF_SCOPE = {
    "zh": ["江汉关", "黄鹤楼", "古德寺", "汇丰银行", "横滨正金银行", "德国领事馆", "英国领事馆", "俄国领事馆", "法国领事馆",
           "美国领事馆", "日本领事馆", "领事馆", "天主堂", "天主教堂", "圣若瑟", "花旗银行", "新泰大楼", "中山公园", "长江大桥",
           "户部巷", "晴川阁", "归元寺", "国民政府旧址", "南洋大楼", "八路军", "中共中央机关", "京汉铁路总工会", "全国总工会",
           "电灯公司", "东方汇理", "汉口总商会", "华商总会", "武汉大学", "辛亥革命", "红楼", "江滩", "吉庆街", "中山大道",
           "黎黄陂路", "洞庭街", "鄱阳街", "胜利街", "沿江大道", "青岛路", "兰陵路", "汉口火车站", "大孚银行", "金城银行",
           "上海路", "基督教", "清真寺", "寺庙", "麦加利银行", "台湾银行", "盐业银行", "东正教墓地"],
    "en": ["jianghan customs", "customs house", "yellow crane", "guide temple", "gude temple", "hsbc", "yokohama specie",
           "consulate", "catholic", "cathedral", "citibank", "citi bank", "zhongshan park", "yangtze river bridge", "hubu alley",
           "national government", "eighth route", "eighth route army", "trade union", "electric light", "lihuangpi road",
           "dongting street", "poyang street", "shengli street", "yanjiang avenue", "hankou railway station", "mosque", "temple"],
}
YEAR_RE = re.compile(r"(1[5-9]\d\d|20\d\d)")
DEIXIS_ZH = ["这栋", "这座", "这里", "这儿", "这个楼", "这楼", "这幢", "该建筑", "这处", "此楼", "它"]
DEIXIS_EN = ["this building", "this place", "here", " it ", " it?", " its ", "this site", "this house"]
STOP_ZH = set("的了吗呢呀是在有和与及这那个栋座楼什么怎么为请问一下吧啊哪谁几多")
STOP_EN = set("the a an of in on at to is was were are be been it its this that what which who whom when where why how "
              "did does do and or for with from by as about there here me tell please you your i my can could".split())


@lru_cache(maxsize=1)
def load():
    buildings = json.loads((KB / "buildings.json").read_text("utf-8"))
    sources = {s["id"]: s for s in json.loads((KB / "sources.json").read_text("utf-8"))}
    facts = {}
    for b in buildings:
        for f in b["facts"]:
            f["building"] = b["id"]
            f["topics"] = [f["topic"]] + EXTRA_TOPICS.get(f["id"], [])
            facts[f["id"]] = f
    return buildings, sources, facts


def building(bid: str):
    return next((b for b in load()[0] if b["id"] == bid), None)


def is_english(q: str) -> bool:
    letters = sum(ch.isascii() and ch.isalpha() for ch in q)
    cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in q)
    return letters > 2 * cjk


def norm(q: str) -> str:
    q = q.translate({0xFF1F: "?", 0xFF0C: ",", 0x3002: ".", 0xFF01: "!", 0x3000: " "})
    q = "".join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in q)
    return " " + re.sub(r"\s+", " ", q.lower()).strip() + " "


def _spans(q: str, names: list[str], word: bool):
    out = []
    for n in names:
        if not n:
            continue
        pat = re.escape(n.lower())
        if word:
            pat = r"(?<![a-z])" + pat + r"(?![a-z])"
        for m in re.finditer(pat, q):
            out.append((m.start(), m.end(), n))
    return out


def find_buildings(q: str, en: bool):
    """Return (building ids, out-of-scope names, spans covered by building names)."""
    buildings = load()[0]
    cands = []  # (start, end, kind, id/name, is_person_alias)
    for b in buildings:
        names = b["aliases"] + [b["name"]] + (b["aliases_en"] + [b["name_en"]] if en else [])
        for s, e, n in _spans(q, names, word=en):
            person = n in PERSONS or n.lower() in {a for v in PERSONS.values() for a in v}
            cands.append((s, e, "b", b["id"], person))
    for s, e, n in _spans(q, OUT_OF_SCOPE["en" if en else "zh"], word=en):
        cands.append((s, e, "x", n, False))
    # longest match wins; overlapping shorter matches are dropped
    cands.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
    taken, chosen = [], []
    for c in cands:
        if any(not (c[1] <= t[0] or c[0] >= t[1]) for t in taken):
            continue
        taken.append(c)
        chosen.append(c)
    real = [c for c in chosen if c[2] == "b" and not c[4]]
    person_only = [c for c in chosen if c[2] == "b" and c[4]]
    use = real or person_only  # a person alias (e.g. 詹天佑) picks a building only if nothing else does
    ids = []
    for c in sorted(use, key=lambda c: c[0]):
        if c[3] not in ids:
            ids.append(c[3])
    oos = [c[3] for c in chosen if c[2] == "x"]
    spans = [(c[0], c[1]) for c in use]
    return ids, oos, spans


def intents(q: str, en: bool) -> list[str]:
    table = INTENTS_EN if en else INTENTS_ZH
    found = []
    for topic, words in table.items():
        for w in words:
            pat = w if ".*" in w else re.escape(w)
            hit = re.search(r"(?<![a-z])" + pat + r"(?![a-z])", q) if en else (w in q)
            if hit:
                found.append(topic)
                break
    # "谁住过" beats the generic "住"; "设计" questions are not "建成" questions, etc.
    if "residents" in found and "intro" in found:
        found.remove("intro")
    if "designer" in found and "builder" in found:
        found.remove("builder")
    if "event" in found and "address" in found and re.search(r"搬|迁|移驻|move|relocat", q):
        found.remove("address")  # "where did it move to" asks about an event, not the street address
    if "visit" in found and "current" in found:
        found.remove("current")
    if len(found) > 1 and "intro" in found:
        found.remove("intro")
    if "anecdote" in found:  # gossip-type questions are never answered with ordinary facts
        return ["anecdote"]
    if "bio" in found and "built" in found:
        found.remove("built")  # "詹天佑哪年去世" asks about a person, not the building's date
    return found


def persons_in(q: str, en: bool, spans) -> list[str]:
    masked = list(q)
    for s, e in spans:
        for i in range(s, e):
            masked[i] = " "
    m = "".join(masked)
    out = []
    for zh, ens in PERSONS.items():
        names = ens if en else [zh]
        if any((re.search(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])", m) if en else n in m) for n in names):
            out.append(zh)
    return out


def _bigrams(s: str):
    s = re.sub(r"[^\u4e00-\u9fff0-9a-z]", "", s.lower())
    return {s[i:i + 2] for i in range(len(s) - 1) if not (set(s[i:i + 2]) <= STOP_ZH)}


def _words(s: str):
    out = set()
    for w in re.findall(r"[a-z0-9]+", s.lower()):
        if w in STOP_EN or len(w) < 3:
            continue
        for suf in ("ing", "ed", "es", "s", "d"):
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                w = w[: -len(suf)]
                break
        out.add(w)
    return out


def score(q: str, fact: dict, en: bool, bnames: list[str]) -> float:
    if en:
        qs = _words(q) - set().union(*[_words(n) for n in bnames])
        return float(len(qs & _words(fact["en"])))
    qs = _bigrams(q) - set().union(*[_bigrams(n) for n in bnames])
    return float(len(qs & _bigrams(fact["zh"])))


def mentions(fact: dict, person: str, en: bool) -> bool:
    return person in fact["zh"] or any(n in fact["en"].lower() for n in PERSONS[person])


def answer(question: str, context: str | None = None, lang: str | None = None) -> dict:
    """Answer one question. Returns a dict with status in {answer, no_record, out_of_scope, need_building}."""
    buildings, sources, facts = load()
    q = norm(question or "")
    en = (lang == "en") if lang in ("en", "zh") else is_english(q)
    ids, oos, spans = find_buildings(q, en)
    deixis = any(d in q for d in (DEIXIS_EN if en else DEIXIS_ZH))
    used_context = False
    if not ids and oos:
        return _refuse("out_of_scope", en, [], [], f"“{oos[0]}”不在本讲解覆盖的10栋建筑内",
                       f"\"{oos[0]}\" is not one of the 10 buildings covered", question)
    if not ids and context and building(context):
        ids, used_context = [context], True
    if not ids:
        return {"status": "need_building", "refusal": True, "lang": "en" if en else "zh", "question": question,
                "text": "Please pick a building first, or name it in your question." if en else "请先选择一栋建筑，或在问题里说出建筑名称。",
                "sentences": [], "sources": [], "buildings": [], "checked": [], "fact_ids": []}
    ids = ids[:3]
    masked = "".join(" " if any(a <= i < b for a, b in spans) else ch for i, ch in enumerate(q))
    tops = intents(masked, en)  # building names (e.g. 八七"会议"纪念馆) must not trigger intents
    persons = persons_in(q, en, spans)
    years = YEAR_RE.findall(q)
    pool = [f for f in facts.values() if f["building"] in ids]
    bnames = [n for b in ids for n in (building(b)["aliases"] + building(b)["aliases_en"] + [building(b)["name"], building(b)["name_en"]])]

    rest = re.sub(r"[\s\W_]+", "", masked)
    if tops == ["intro"] or (not tops and spans and len(rest) <= 1) or (not tops and deixis and not persons and not years and max((score(q, f, en, bnames) for f in pool), default=0) < MIN_SCORE):
        chosen = [facts[i] for b in ids for i in building(b)["intro"]]
        return _ok(chosen, ids, en, question, used_context, note=None)

    for t in ("reason", "speech"):
        if t in tops:  # no card records motives or quotations: refuse, show the nearest verified facts
            rest = [x for x in tops if x not in ("reason", "speech")]
            rel = [f for f in pool if set(f["topics"]) & set(rest)] if rest else \
                [f for sc, f in sorted(((score(q, f, en, bnames), f) for f in pool), key=lambda x: -x[0]) if sc >= MIN_SCORE]
            for p in persons:
                rel = [f for f in rel if mentions(f, p, en)]
            return _refuse("no_record", en, ids, rel, f"已核对的公开资料中没有关于“{TOPIC_NAME[t]}”的记载",
                           f"the public sources checked say nothing about {TOPIC_NAME_EN[t]}", question)
    if tops:
        chosen = [f for f in pool if set(f["topics"]) & set(tops)]
        missing = [t for t in tops if not any(t in f["topics"] for f in pool)]
        if not chosen:
            t = missing[0] if missing else tops[0]
            related = [f for f in pool if RELATED.get(t) in f["topics"]]
            return _refuse("no_record", en, ids, related,
                           f"已核对的公开资料中没有关于“{TOPIC_NAME[t]}”的记载",
                           f"the public sources checked say nothing about its {TOPIC_NAME_EN[t]}", question)
    else:
        ranked = sorted(((score(q, f, en, bnames), f) for f in pool), key=lambda x: -x[0])
        if not ranked or ranked[0][0] < MIN_SCORE:
            return _refuse("no_record", en, ids, [], "问题与已核实的史实卡片都对不上",
                           "the question does not match any verified fact card", question)
        best = ranked[0][0]
        chosen = [f for s, f in ranked if s >= max(MIN_SCORE, best - 1)]

    for p in persons:  # a named person must appear in the cited facts
        hit = [f for f in chosen if mentions(f, p, en)]
        if not hit and not tops:
            hit = [f for f in pool if mentions(f, p, en)]
        if not hit:
            return _refuse("no_record", en, ids, [], f"已核对的公开资料中没有{p}与该建筑相关的记载",
                           f"the sources checked do not connect {PERSONS[p][0].title()} with this building", question)
        chosen = hit
    note = None
    for y in years:
        if not any(y in f["zh"] for f in chosen):
            if tops and set(tops) & {"built", "event", "protection", "current"}:
                note = (f"Note: the sources checked do not mention the year {y}; the verified record is shown above." if en
                        else f"注意：所列资料中没有“{y}年”的相关记载，以上为已核实的记录。")
            else:
                return _refuse("no_record", en, ids, [], f"已核对的公开资料中没有该建筑在{y}年的相关记载",
                               f"the sources checked have no record for this building in {y}", question)
    return _ok(chosen[:MAX_FACTS], ids, en, question, used_context, note)


def _cited(fs: list[dict], en: bool):
    order: list[str] = []
    sents = []
    for f in fs:
        for s in f["src"]:
            if s not in order:
                order.append(s)
        sents.append({"id": f["id"], "text": f["en" if en else "zh"], "src": f["src"]})
    return sents, order


def _ok(fs, ids, en, question, used_context, note):
    _, sources, _ = load()
    sents, order = _cited(fs, en)
    return {"status": "answer", "refusal": False, "lang": "en" if en else "zh", "question": question,
            "buildings": ids, "used_context": used_context, "sentences": sents, "note": note,
            "sources": [sources[s] for s in order], "fact_ids": [f["id"] for f in fs],
            "text": " ".join(s["text"] for s in sents)}


def _refuse(status, en, ids, related, why_zh, why_en, question):
    _, sources, facts = load()
    checked = []
    for b in ids:
        for f in facts.values():
            if f["building"] == b:
                checked += [s for s in f["src"] if s not in checked]
    if not ids:
        checked = ["S1", "S2"]
    rel, rel_order = _cited(related[:2], en)
    return {"status": status, "refusal": True, "lang": "en" if en else "zh", "question": question, "buildings": ids,
            "text": REFUSAL_EN if en else REFUSAL_ZH, "reason": why_en if en else why_zh, "sentences": [],
            "related": rel, "checked": [sources[s] for s in checked],
            "sources": [sources[s] for s in rel_order], "fact_ids": []}


def intro(bid: str, lang: str = "zh") -> dict:
    b = building(bid)
    if not b:
        return answer("", None, lang)
    return _ok([load()[2][i] for i in b["intro"]], [bid], lang == "en", b["name"], False, None)
