"""Deterministic bilingual retrieval engine for the Ba Gong House concierge (#32).

Pipeline for one guest message:
  1. redact ID-like numbers (passport / 身份证 / 通行证) -- before anything is stored
  2. language detection (CJK ratio) + normalisation (NFKC, lower case, typo map, fuzzy English words)
  3. urgent fast path (fire / medical / police) -> emergency numbers + urgent ticket
  4. intent scoring = weighted keyword/synonym hits + BM25 over paraphrased example questions
     (Chinese: char 1-2 grams, English: stemmed words), both languages' keywords considered
  5. confidence threshold: low confidence or a hand-off intent (price, availability, refund,
     complaint, repairs, illness, "human") -> answer says so and the desk gets a ticket
  6. answer in the question's language, with sources; ad-law wording filter on the way out
"""
from __future__ import annotations

import difflib
import math
import re
import unicodedata
from collections import Counter

import kb

CONF_THRESHOLD = 1.0      # below this the assistant does not guess
MARGIN_MIN = 0.15         # top-1 must beat top-2 by this much (relative), else still answer but flag

# ---------------------------------------------------------------- redaction
_ID_PATTERNS = [
    re.compile(r"(?<![0-9A-Za-z])\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx](?![0-9A-Za-z])"),  # 18-digit 身份证
    re.compile(r"(?<![0-9A-Za-z])\d{17}[0-9Xx](?![0-9A-Za-z])"),            # any 18-char ID shape
    re.compile(r"(?<![0-9A-Za-z])\d{15}(?![0-9A-Za-z])"),                    # old 15-digit 身份证
    re.compile(r"(?<![0-9A-Za-z])[A-Za-z]{1,2}\d{7,9}(?![0-9A-Za-z])"),      # passport / 港澳通行证 E12345678, EA1234567
    re.compile(r"(?<![0-9A-Za-z])\d{2}[A-Za-z]\d{6,7}(?![0-9A-Za-z])"),      # some foreign passports 12AB34567-like
]
_ID_CONTEXT = re.compile(
    r"((?:护照|身份证|证件|通行证|passport|identity\s*card|id\s*card|id\s*number|id\s*no\.?|\bid\b)"
    r"\s*(?:号码|号|no\.?|number|num|#)?\s*(?:是|为|:|：|is|=)?\s*)([A-Za-z0-9][A-Za-z0-9\- ]{4,22}[A-Za-z0-9])",
    re.IGNORECASE)
REDACT_TOKEN = {"zh": "［证件号已隐藏］", "en": "[ID number removed]"}


def redact(text: str, lang: str = "zh") -> tuple[str, int]:
    """Replace anything that looks like an ID / passport number. Returns (clean_text, n_redacted)."""
    tok = REDACT_TOKEN.get(lang, REDACT_TOKEN["zh"])
    n = 0

    def ctx(m):
        nonlocal n
        val = m.group(2)
        if sum(ch.isdigit() for ch in val) >= 5:      # a room number is 3-4 digits: leave it
            n += 1
            return m.group(1) + tok
        return m.group(0)

    out = _ID_CONTEXT.sub(ctx, text)
    for pat in _ID_PATTERNS:
        out, k = pat.subn(tok, out)
        n += k
    return out, n


# ---------------------------------------------------------------- ad-law filter
_BANNED_ZH = {"最好": "很好", "最佳": "适宜", "最优": "优质", "最强": "很强", "最低价": "优惠价", "最便宜": "实惠",
              "最先进": "先进", "最美": "很美", "顶级": "高品质", "第一": "", "极致": "", "百分百": "", "100%": "",
              "绝对": "", "首选": "推荐", "唯一": "", "全网": ""}
_BANNED_EN = {r"\bbest\b": "great", r"\bfinest\b": "fine", r"\btop-rated\b": "well-rated", r"\bnumber one\b": "",
              r"\bno\.\s?1\b": "", r"#1\b": "", r"\bworld-class\b": "excellent", r"\babsolutely\b": "",
              r"\bguaranteed\b": "", r"100%": ""}


def ad_safe(text: str) -> str:
    for k, v in _BANNED_ZH.items():
        text = text.replace(k, v)
    for k, v in _BANNED_EN.items():
        text = re.sub(k, v, text, flags=re.IGNORECASE)
    return re.sub(r"  +", " ", text)


def ad_violations(text: str) -> list[str]:
    hits = [k for k in _BANNED_ZH if k in text]
    hits += [k for k in _BANNED_EN if re.search(k, text, re.IGNORECASE)]
    return hits


# ---------------------------------------------------------------- language & normalisation
_CJK = re.compile(r"[\u4e00-\u9fff]")
_TYPO_ZH = {"早歺": "早餐", "早参": "早餐", "退方": "退房", "入往": "入住", "如住": "入住", "密吗": "密码",
            "地跌": "地铁", "行里": "行李", "机常": "机场", "无限网": "无线网", "无限": "无线", "寄放": "寄存",
            "停车厂": "停车场", "历吏": "历史", "巴工房子": "巴公房子", "八公房子": "巴公房子", "巴公房": "巴公房子",
            "汉口火车站": "汉口站", "武汉火车站": "武汉站", "武昌火车站": "武昌站", "wifi": "wifi", "歪佛": "wifi",
            "几点钟": "几点", "咋": "怎么", "啥": "什么", "哪儿": "哪里", "多久": "几点", "拿房": "入住",
            "check in": "入住", "checkout": "退房"}
_EN_FIX = {"wi fi": "wifi", "wi-fi": "wifi", "check-in": "check in", "checkin": "check in", "check-out": "check out",
           "checkout": "check out", "chek": "check", "cheking": "checking", "brekfast": "breakfast", "breakfest": "breakfast",
           "brakfast": "breakfast", "pasword": "password", "passwrd": "password", "lugage": "luggage", "luggages": "luggage",
           "airpot": "airport", "subay": "subway", "metor": "metro", "restaraunt": "restaurant", "histroy": "history",
           "u ": "you ", "ur ": "your ", "pls": "please", "plz": "please", "wat ": "what ", "wats ": "what is ", "whats ": "what is ",
           "cud": "could", "cn ": "can ", "rm ": "room ", "a/c": "aircon", "a c ": "aircon ", "ac ": "aircon ",
           "bagong": "ba gong", "ba-gong": "ba gong", "banov": "panov", "elevater": "elevator", "taxis": "taxi"}


def detect_lang(text: str) -> str:
    cjk = len(_CJK.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk and cjk * 3 >= latin * 0.5 else "en"


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    t = re.sub(r"[\s\u3000]+", " ", t)
    return t.strip()


def norm_zh(text: str) -> str:
    t = normalize(text)
    for k, v in _TYPO_ZH.items():
        t = t.replace(k, v)
    return re.sub(r"[，。！？、；：“”‘’（）《》,.!?;:()\"'~～…·\-]", " ", t)


_STOP_EN = set("a an the is are am be to of in on at for and or i me my we our you your it its do does did can could "
               "would will should there here what when where how which who please hi hello hey this that with any some "
               "get got have has from by about just im i'm need want like know tell".split())


# common words that look like KB words but are not typos of them
_PROTECT_EN = set("weather whether later water waiter football news stock owner boss style stole steal stolen "
                  "wallet phone time today tomorrow tonight morning night price rice nice place".split())


def stem(w: str) -> str:
    if len(w) > 5 and w.endswith("ing"):
        return w[:-3]
    if len(w) > 4 and w.endswith("ed"):
        return w[:-2]
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("sses", "xes", "ches", "shes")):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def norm_en(text: str) -> str:
    t = " " + normalize(text) + " "
    t = re.sub(r"[^a-z0-9#'/\- ]", " ", t)
    t = re.sub(r" +", " ", t)
    for k, v in _EN_FIX.items():
        t = t.replace(" " + k if not k.startswith(" ") else k, " " + v)
    return re.sub(r" +", " ", t).strip()


# ---------------------------------------------------------------- index
def _zh_tokens(t: str) -> list[str]:
    chars = [c for c in t if _CJK.match(c)]
    toks = list(chars) + ["".join(chars[i:i + 2]) for i in range(len(chars) - 1)]
    toks += [stem(w) for w in re.findall(r"[a-z]{2,}", t)]
    return toks


def _en_tokens(t: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[a-z0-9]+", t) if w not in _STOP_EN]


class Index:
    def __init__(self, faq):
        self.faq = faq
        self.by_id = {e["id"]: e for e in faq}
        self.docs = {"zh": {}, "en": {}}
        for e in faq:
            self.docs["zh"][e["id"]] = Counter(_zh_tokens(norm_zh(" ".join(e["qz"] + [k if isinstance(k, str) else k[0] for k in e["kz"]]))))
            self.docs["en"][e["id"]] = Counter(_en_tokens(norm_en(" ".join(e["qe"] + [k if isinstance(k, str) else k[0] for k in e["ke"]]))))
        self.stats = {}
        for lang in ("zh", "en"):
            docs = self.docs[lang]
            df = Counter()
            for c in docs.values():
                df.update(c.keys())
            n = len(docs)
            avg = sum(sum(c.values()) for c in docs.values()) / n
            self.stats[lang] = (df, n, avg)
        vocab = set()
        for c in self.docs["en"].values():
            vocab.update(c.keys())
        for e in faq:
            for k in e["ke"]:
                vocab.update(stem(w) for w in re.findall(r"[a-z]+", (k if isinstance(k, str) else k[0]).lower()))
        self.vocab_en = sorted(w for w in vocab if len(w) >= 3)

    def fix_en(self, t: str) -> str:
        """Fuzzy-correct unknown English words against the KB vocabulary (typo tolerance)."""
        out = []
        vs = set(self.vocab_en) | _PROTECT_EN
        for w in t.split(" "):
            sw = stem(w)
            if len(w) >= 4 and w not in _STOP_EN and sw not in vs and w not in vs:
                m = difflib.get_close_matches(sw, self.vocab_en, n=1, cutoff=0.82)
                if m:
                    w = m[0]
            out.append(w)
        return " ".join(out)

    def bm25(self, lang: str, q_tokens: list[str], k1=1.2, b=0.75) -> dict:
        df, n, avg = self.stats[lang]
        scores = {}
        for iid, c in self.docs[lang].items():
            dl = sum(c.values())
            s = 0.0
            for tkn in set(q_tokens):
                f = c.get(tkn, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - df[tkn] + 0.5) / (df[tkn] + 0.5))
                s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / avg))
            scores[iid] = s
        return scores


INDEX = Index(kb.FAQ)


def _find_all(hay: str, needle: str) -> list[tuple[int, int]]:
    out, i = [], hay.find(needle)
    while i >= 0:
        out.append((i, i + len(needle)))
        i = hay.find(needle, i + 1)
    return out


def _kw_spans(e: dict, zh_text: str, en_text: str) -> list[tuple[str, int, int, float, str]]:
    """All keyword hits of one entry as (channel, start, end, weight, keyword); each keyword counted once."""
    spans, seen = [], set()
    for k in e["kz"]:
        kw, w = (k, None) if isinstance(k, str) else k
        kwn = norm_zh(kw).strip()
        if not kwn or kwn in seen:
            continue
        found = _find_all(zh_text, kwn)
        if found:
            seen.add(kwn)
            ww = w if w is not None else 1.0 + 0.25 * max(0, len(kwn) - 2)
            spans.append(("zh", found[0][0], found[0][1], ww, kw))
    padded = " " + en_text + " "
    for k in e["ke"]:
        kw, w = (k, None) if isinstance(k, str) else k
        kwn = norm_en(kw)
        for form in dict.fromkeys([kwn, " ".join(stem(x) for x in kwn.split())]):
            if not form or form in seen:
                continue
            found = _find_all(padded, " " + form + " ")
            if found:
                seen.add(kwn)
                seen.add(form)
                ww = w if w is not None else 1.0 + 0.5 * (len(kwn.split()) - 1)
                spans.append(("en", found[0][0], found[0][1], ww, kw))
                break
    return spans


def _suppress(all_spans: dict) -> dict:
    """A keyword hit inside a longer hit of another entry does not count (提前入住 beats 入住, late check out beats check out)."""
    flat = [(iid, sp) for iid, sps in all_spans.items() for sp in sps]
    out = {}
    for iid, sps in all_spans.items():
        keep = []
        for sp in sps:
            ch, a, b = sp[0], sp[1], sp[2]
            covered = any(o_iid != iid and o[0] == ch and o[1] <= a and b <= o[2] and (o[2] - o[1]) > (b - a)
                          for o_iid, o in flat)
            if not covered:
                keep.append(sp)
        out[iid] = keep
    return out


def urgent_kind(text: str) -> str | None:
    t = normalize(text)
    for kind, d in kb.URGENT.items():
        if any(k in t for k in d["zh"]):
            return kind
        if any(re.search(r"\b" + re.escape(k) + r"\b", t) for k in d["en"]):
            return kind
    if re.search(r"\b(smell (of )?smoke|full of smoke|smoke (is )?coming|smoke alarm)\b", t):
        return "fire"
    return None


def classify(text: str) -> dict:
    lang = detect_lang(text)
    zh_text = norm_zh(text)
    en_text = INDEX.fix_en(norm_en(text))
    en_stemmed = " ".join(stem(w) for w in en_text.split())   # so plural / -ing forms match keywords
    q_tokens = _zh_tokens(zh_text) if lang == "zh" else _en_tokens(en_text)
    bm = INDEX.bm25(lang, q_tokens)
    spans = _suppress({e["id"]: _kw_spans(e, zh_text, en_text + " | " + en_stemmed) for e in kb.FAQ})
    ranked = []
    for e in kb.FAQ:
        sp = spans[e["id"]]
        kw = sum(x[3] for x in sp)
        raw = bm[e["id"]]
        s = kw + 1.5 * raw / (raw + 4.0)        # saturating, absolute (not relative to the best entry)
        ranked.append((s, e["id"], [x[4] for x in sp], kw))
    ranked.sort(key=lambda r: -r[0])
    top = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    return {"lang": lang, "intent": top[1], "score": round(top[0], 3), "second": round(second, 3),
            "hits": top[2], "kw": top[3],
            "top3": [{"intent": r[1], "score": round(r[0], 3)} for r in ranked[:3]]}


def _sources(ids: list[str]) -> list[dict]:
    out = []
    for s in ids:
        src = kb.SOURCES[s]
        out.append({"id": s, "name": src["name"], "url": src["url"],
                    "kind": "rules" if s == "rules" else ("estimate" if s == "estimate" else "public")})
    return out


MSG = {
    "low": {"zh": "这个问题我没有把握答准，不想给您错误信息。已为您转接前台，同事会尽快回复您。",
            "en": "I'm not confident I can answer that accurately, and I'd rather not guess. I've passed your question to the front desk — someone will reply shortly."},
    "urgent": {"fire": {"zh": "【紧急】如发现火情：请立即拨打 119，沿疏散指示走楼梯离开，不要乘电梯、不要返回取物。前台已收到紧急通知。",
                        "en": "EMERGENCY — if there's a fire, call 119 now, leave by the stairs following the exit signs, and don't go back for belongings. The front desk has been alerted."},
               "medical": {"zh": "【紧急】请立即拨打 120 急救电话，并尽量留在原地、保持电话畅通。前台已收到紧急通知，会马上赶到。",
                           "en": "EMERGENCY — please call 120 for an ambulance right away and stay where you are with your phone on. The front desk has been alerted and is on the way."},
               "police": {"zh": "【紧急】如人身安全受到威胁请立即拨打 110，并前往有人的公共区域。前台已收到紧急通知。",
                          "en": "EMERGENCY — if you feel unsafe, call 110 (police) now and move to a public area with people around. The front desk has been alerted."}},
    "redacted": {"zh": "提醒：为保护您的隐私，消息中疑似证件号码的内容已被自动隐藏，系统不会保存。证件只需入住时在前台当面出示，请不要在聊天里发送。",
                 "en": "For your privacy, something that looked like an ID or passport number was removed from your message and has not been stored. You only need to show your ID in person at the front desk — please don't send it here."},
}


def answer(text: str, lang_hint: str | None = None) -> dict:
    """Full pipeline. Never stores anything itself; callers store the returned `clean_text`."""
    lang = detect_lang(text) if text.strip() else (lang_hint or "zh")
    clean, n_red = redact(text, lang)
    out = {"lang": lang, "clean_text": clean, "redacted": n_red, "sources": [], "rules": False,
           "estimate": False, "handoff": False, "suggest_handoff": False, "urgent": None, "emergency": None}
    if n_red:
        out["warning"] = MSG["redacted"][lang]
    kind = urgent_kind(clean)
    if kind:
        out.update(intent="urgent_" + kind, confidence=9.9, urgent=kind, handoff=True,
                   answer=MSG["urgent"][kind][lang], emergency=kb.EMERGENCY_NUMBERS)
        return out
    c = classify(clean)
    out["lang"] = c["lang"]
    lang = c["lang"]
    out.update(intent=c["intent"], confidence=c["score"], top3=c["top3"], hits=c["hits"])
    if c["score"] < CONF_THRESHOLD or (c["kw"] == 0 and (c["score"] < 1.05 or c["score"] - c["second"] < 0.3)):
        out.update(intent="unknown", handoff=True, answer=MSG["low"][lang], guess=c["intent"])
        return out
    e = INDEX.by_id[c["intent"]]
    out["answer"] = ad_safe(e[lang])
    out["handoff"] = bool(e.get("handoff"))
    out["suggest_handoff"] = bool(e.get("suggest_handoff"))
    out["sources"] = _sources(e.get("src", []))
    out["rules"] = "rules" in e.get("src", [])
    out["estimate"] = "estimate" in e.get("src", [])
    out["category"] = e["cat"]
    return out


def polish(ans: dict) -> dict:
    """大模型住客助手：在全部 41 条已核实的住客问答里找依据，用前台口吻回答（中英自动）。

    紧急情况（急救、火警等）始终走规则，立即转人工并给出电话；大模型回答必须引用问答条目，
    数字/时间必须出现在引用条目里，含广告违规词即作废；找不到依据时转前台工单。失败退回规则答案。
    """
    try:
        from saig import llm
    except Exception:  # pragma: no cover
        return ans
    if not llm.enabled() or ans.get("urgent"):
        return {**ans, "by": "rule"}
    lang = ans["lang"]
    cards = [{"id": e["id"], "text": e[lang]} for e in kb.FAQ]
    g = llm.grounded_answer(ans["clean_text"], cards,
                            "You are the front-desk concierge of Ba Gong House (巴公房子), a heritage hotel in Wuhan. "
                            "Warm, concise, helpful. 你是武汉巴公房子酒店的前台住客助手。", lang, order="32",
                            history=ans.get("_history"),
                            extra_rules="涉及房价房态、退款投诉、报修、身体不适、要求人工的，提醒会转前台同事处理。不要索取证件号码。")
    if not g or ad_violations(g["text"]):
        return {**ans, "by": "rule"}
    if g["status"] == "no_record":
        if ans.get("intent") == "unknown":
            return {**ans, "answer": g["text"] + ("\n" + MSG["low"][lang] if MSG["low"][lang] not in g["text"] else ""),
                    "by": "llm", "model": g["model"]}
        return {**ans, "by": "rule"}
    es = [INDEX.by_id[i] for i in g["ids"] if i in INDEX.by_id]
    src = []
    for e in es:
        src += [x for x in e.get("src", []) if x not in src]
    return {**ans, "answer": g["text"], "intent": es[0]["id"], "category": es[0]["cat"],
            "handoff": any(e.get("handoff") for e in es), "suggest_handoff": any(e.get("suggest_handoff") for e in es),
            "sources": _sources(src), "rules": "rules" in src, "estimate": "estimate" in src,
            "polished": True, "by": "llm", "model": g["model"]}
