"""#09 用一句话查抓拍图片: Chinese query -> structured conditions (time, camera, colour of clothes/bag/vehicle)
fused with Chinese-CLIP similarity over the whole frame AND each detected person/vehicle crop.

Index per image: full-frame embedding, crop embeddings, and per-object attributes (upper/lower colour for people,
bag type + colour attached to the same person, vehicle type + colour). No faces are analysed or stored.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta

import numpy as np
from PIL import Image

from saig import cnclip, vision

DET_MODEL = "yolo11m.pt"
PERSON, BICYCLE, CAR, MOTO, BUS, TRUCK, BACKPACK, UMBRELLA, HANDBAG, SUITCASE = 0, 1, 2, 3, 5, 7, 24, 25, 26, 28
VEH = {BICYCLE: "自行车", CAR: "汽车", MOTO: "摩托/电动车", BUS: "公交车", TRUCK: "货车"}
BAGS = {BACKPACK: "双肩包", HANDBAG: "手提包", SUITCASE: "行李箱", UMBRELLA: "伞"}
KEEP = [PERSON, *VEH, *BAGS]

# ---------------------------------------------------------------- colours
COLORS = ["红", "橙", "黄", "绿", "青", "蓝", "紫", "粉", "棕", "黑", "白", "灰"]
COLOR_WORDS = {
    "红": ["大红", "深红", "酒红", "红"], "橙": ["橙", "橘"], "黄": ["黄"], "绿": ["墨绿", "军绿", "绿"],
    "青": ["青"], "蓝": ["深蓝", "藏青", "天蓝", "浅蓝", "蓝"], "紫": ["紫"], "粉": ["粉"],
    "棕": ["棕", "咖啡", "褐", "卡其", "驼"], "黑": ["黑"], "白": ["白", "米白"], "灰": ["灰", "银"],
}
SIMILAR = {("青", "蓝"), ("青", "绿"), ("橙", "红"), ("橙", "黄"), ("粉", "红"), ("粉", "紫"), ("棕", "橙"), ("灰", "白"),
           ("灰", "黑"), ("紫", "蓝"), ("棕", "黑")}


def pixel_colors(arr: np.ndarray) -> np.ndarray:
    """Name every RGB pixel (N,3 uint8) -> index into COLORS."""
    a = arr.astype(np.float32) / 255
    mx, mn = a.max(1), a.min(1)
    v, s = mx, np.where(mx > 0, (mx - mn) / (mx + 1e-6), 0)
    r, g, b = a[:, 0], a[:, 1], a[:, 2]
    d = mx - mn + 1e-6
    h = np.where(mx == r, (g - b) / d % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) * 60
    out = np.full(len(a), COLORS.index("灰"))
    # "coloured" needs real chroma, not just a high ratio: dark navy / forest green stay blue / green,
    # while near-black fabric (tiny channel differences) does not turn into a colour
    chrom = (s > 0.25) & (v > 0.10) & (d > 0.06)
    hue_idx = np.select([h < 12, h < 38, h < 68, h < 160, h < 195, h < 255, h < 290, h < 335],
                        [0, 1, 2, 3, 4, 5, 6, 7], 0)
    names = np.array([COLORS.index(c) for c in ["红", "橙", "黄", "绿", "青", "蓝", "紫", "粉"]])
    out = np.where(chrom, names[hue_idx], out)
    # brown: dark/desaturated orange-red
    brown = chrom & (hue_idx <= 1) & (v < 0.6) & (s < 0.75)
    out = np.where(brown, COLORS.index("棕"), out)
    pink = chrom & (hue_idx == 0) & (s < 0.5) & (v > 0.6)
    out = np.where(pink, COLORS.index("粉"), out)
    out = np.where(~chrom & (v < 0.33), COLORS.index("黑"), out)
    out = np.where(~chrom & (v > 0.78) & (s < 0.15), COLORS.index("白"), out)
    return out


def color_hist(img: Image.Image, box) -> list[float]:
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    if x2 - x1 < 3 or y2 - y1 < 3:
        return [0.0] * len(COLORS)
    a = np.asarray(img.crop((x1, y1, x2, y2)).convert("RGB").resize((24, 24), Image.BILINEAR)).reshape(-1, 3)
    c = np.bincount(pixel_colors(a), minlength=len(COLORS)).astype(float)
    return list(np.round(c / c.sum(), 3))


def top_colors(hist, k: int = 2) -> list[str]:
    o = np.argsort(hist)[::-1]
    return [COLORS[i] for i in o[:k] if hist[i] >= 0.15]


def color_score(hist, want: str) -> float:
    """How well a region matches a colour word, 0..1.

    The named colour itself saturates at a 40 % share of the region; look-alike colours (grey/white, navy/black …,
    which swap under street lighting) can add at most 0.3, so "all black" never passes for "grey"."""
    if not hist:
        return 0.0
    own = hist[COLORS.index(want)]
    near = sum(hist[COLORS.index(o)] for o in COLORS if (want, o) in SIMILAR or (o, want) in SIMILAR)
    return float(min(1.0, min(1.0, own / 0.4) + 0.3 * min(1.0, near / 0.4)))


# ---------------------------------------------------------------- index one image
def _iou_in(inner, outer) -> float:
    x1, y1 = max(inner[0], outer[0]), max(inner[1], outer[1])
    x2, y2 = min(inner[2], outer[2]), min(inner[3], outer[3])
    a = max(1e-6, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return max(0, x2 - x1) * max(0, y2 - y1) / a


def person_regions(box) -> tuple[list[float], list[float]]:
    """Upper-garment and lower-garment patches inside a person box (centre strip: avoids arms, bags, background)."""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return ([x1 + 0.22 * w, y1 + 0.2 * h, x2 - 0.22 * w, y1 + 0.52 * h],
            [x1 + 0.25 * w, y1 + 0.58 * h, x2 - 0.25 * w, y1 + 0.88 * h])


def garment_embeddings(img: Image.Image, box) -> np.ndarray:
    """Chinese-CLIP vectors of the upper half and the lower half of one person: row 0 上身, row 1 下身.

    Whole-picture and whole-person vectors mostly carry the scene and the colours; the two halves are what tell a
    毛衣 from a 羽绒服 or 短裤 from 西裤 (search re-ranks its best candidates with them).
    """
    x1, y1, x2, y2 = box
    h = y2 - y1
    crops = [img.crop([int(v) for v in (x1, y1, x2, y1 + 0.55 * h)]), img.crop([int(v) for v in (x1, y1 + 0.45 * h, x2, y2)])]
    return cnclip.embed_images(crops).astype(np.float32)


def garment_texts(cond: dict) -> dict[int, np.ndarray]:
    """Text vectors for the garment phrases of a parsed query, keyed by garment_embeddings() row."""
    p = cond.get("person") or {}
    want = [(0, f"穿{p['upper_text']}的上半身")] if p.get("upper_text") else []
    want += [(1, f"穿{p['lower_text']}的下半身")] if p.get("lower_text") else []
    if not want:
        return {}
    T = cnclip.embed_texts([t for _, t in want])
    return {k: T[j] for j, (k, _) in enumerate(want)}


def recolor(img: Image.Image, objs: list[dict]) -> list[dict]:
    """Recompute every colour histogram from stored boxes (after the colour rules change; no detector, no CLIP)."""
    for o in objs:
        if o["kind"] == "人":
            up, lo = person_regions(o["box"])
            o["upper"], o["lower"] = color_hist(img, up), color_hist(img, lo)
        else:
            x1, y1, x2, y2 = o["box"]
            w, h = x2 - x1, y2 - y1
            o["body"] = color_hist(img, [x1 + 0.15 * w, y1 + 0.25 * h, x2 - 0.15 * w, y2 - 0.25 * h] if o["kind"] in VEH.values() else o["box"])
        for b in o.get("bags", []):
            b["hist"] = color_hist(img, b["box"])
    return objs


def analyze(img: Image.Image, max_crops: int = 5) -> dict:
    """Detect people/vehicles/bags, attribute colours, embed full frame + main crops. ~0.3–0.6 s on a CPU."""
    t0 = time.perf_counter()
    img = img.convert("RGB")
    W, H = img.size
    dets, _ = vision.detect(img, classes=KEEP, conf=0.25, imgsz=640, model=DET_MODEL)
    people = [d for d in dets if d["cls"] == PERSON and (d["box"][3] - d["box"][1]) > H * 0.06]
    bags = [d for d in dets if d["cls"] in BAGS]
    vehs = [d for d in dets if d["cls"] in VEH]
    objs = []
    for p in people:
        x1, y1, x2, y2 = p["box"]
        w, h = x2 - x1, y2 - y1
        up, lo = person_regions(p["box"])
        grow = [x1 - 0.25 * w, y1, x2 + 0.25 * w, y2]
        mine = []
        for b in bags:
            if _iou_in(b["box"], grow) > 0.5:
                mine.append({"type": BAGS[b["cls"]], "conf": b["conf"], "box": b["box"], "hist": color_hist(img, b["box"])})
        objs.append({"kind": "人", "box": p["box"], "conf": p["conf"], "upper": color_hist(img, up),
                     "lower": color_hist(img, lo), "bags": mine})
    for v in vehs:
        x1, y1, x2, y2 = v["box"]
        w, h = x2 - x1, y2 - y1
        objs.append({"kind": VEH[v["cls"]], "box": v["box"], "conf": v["conf"],
                     "body": color_hist(img, [x1 + 0.15 * w, y1 + 0.25 * h, x2 - 0.15 * w, y2 - 0.25 * h]), "bags": []})
    for b in bags:  # free-standing bags/umbrellas still searchable
        if not any(b["box"] == m["box"] for o in objs for m in o["bags"]):
            objs.append({"kind": BAGS[b["cls"]], "box": b["box"], "conf": b["conf"], "body": color_hist(img, b["box"]),
                         "bags": []})
    # embed the frame + largest people/vehicles (small people in wide views are invisible to a 224 px full frame)
    order = sorted(range(len(objs)), key=lambda i: -((objs[i]["box"][2] - objs[i]["box"][0]) * (objs[i]["box"][3] - objs[i]["box"][1])))
    crops, crop_of = [], []
    for i in order[:max_crops]:
        x1, y1, x2, y2 = objs[i]["box"]
        if (x2 - x1) * (y2 - y1) < W * H * 0.004:
            continue
        m = 0.08
        crops.append(img.crop((max(0, x1 - m * (x2 - x1)), max(0, y1 - m * (y2 - y1)), min(W, x2 + m * (x2 - x1)),
                               min(H, y2 + m * (y2 - y1)))))
        crop_of.append(i)
    E = cnclip.embed_images([img] + crops)
    for j, i in enumerate(crop_of):
        objs[i]["emb_row"] = j + 1
    return {"w": W, "h": H, "objects": objs, "emb": E, "ms": round((time.perf_counter() - t0) * 1000)}


# ---------------------------------------------------------------- query parsing
CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
UPPER = ["外套", "上衣", "衣服", "夹克", "T恤", "t恤", "衬衫", "衬衣", "卫衣", "羽绒服", "大衣", "风衣", "雨衣", "背心", "马甲",
         "毛衣", "西装", "短袖", "长袖", "冲锋衣", "棉袄", "连衣裙", "裙子", "衣"]
LOWER = ["裤子", "牛仔裤", "短裤", "长裤", "半身裙", "短裙", "裤"]
BAG_WORDS = [("双肩包", "双肩包"), ("背包", "双肩包"), ("书包", "双肩包"), ("行李箱", "行李箱"), ("拉杆箱", "行李箱"),
             ("箱子", "行李箱"), ("手提包", "手提包"), ("挎包", "手提包"), ("单肩包", "手提包"), ("手提袋", "手提包"),
             ("包", "手提包"), ("雨伞", "伞"), ("伞", "伞")]
VEH_WORDS = [("自行车", "自行车"), ("单车", "自行车"), ("电动车", "摩托/电动车"), ("电瓶车", "摩托/电动车"),
             ("摩托", "摩托/电动车"), ("外卖", "摩托/电动车"), ("公交", "公交车"), ("大巴", "公交车"), ("货车", "货车"),
             ("卡车", "货车"), ("轿车", "汽车"), ("汽车", "汽车"), ("小车", "汽车"), ("出租车", "汽车"), ("车", "汽车")]


def _num(s: str) -> int:
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if s.startswith("十"):
        return 10 + CN_NUM.get(s[1:], 0)
    if "十" in s:
        a, b = s.split("十")
        return CN_NUM.get(a, 0) * 10 + (CN_NUM.get(b, 0) if b else 0)
    return CN_NUM.get(s, 0)


def _hour(period: str, h: int, half: bool, minute: int = 0) -> float:
    if period in ("下午", "晚上", "傍晚", "夜里", "晚") and h < 12:
        h += 12
    if period == "中午" and h < 6:
        h += 12
    return h + (0.5 if half else minute / 60)


TIME_RE = re.compile(r"(上午|早上|早晨|中午|下午|傍晚|晚上|夜里|凌晨)?\s*([0-9]{1,2}|[一二两三四五六七八九十]{1,3})\s*(?:点|时|:|：)"
                     r"\s*(半|[0-9]{1,2}(?:分)?)?")


def parse(q: str, cameras: list[str] | None = None, now: datetime | None = None) -> dict:
    """Split a duty officer's sentence into hard filters (time window, camera) and soft attribute conditions."""
    now = now or datetime.now()
    rest = q
    cond: dict = {"text": q, "day": None, "hours": None, "camera": None, "person": {}, "vehicle": None, "bag": None,
                  "notes": []}
    # day
    for w, off in (("前天", 2), ("昨天", 1), ("昨日", 1), ("今天", 0), ("今日", 0)):
        if w in rest:
            cond["day"] = (now - timedelta(days=off)).strftime("%Y-%m-%d")
            rest = rest.replace(w, " ")
            break
    # times
    ts = []
    for m in TIME_RE.finditer(rest):
        period, h, extra = m.group(1) or "", _num(m.group(2)), m.group(3) or ""
        half = extra == "半"
        minute = int(extra.rstrip("分")) if extra[:1].isdigit() else 0
        ts.append((m.start(), m.end(), _hour(period, h, half, minute), period))
    if ts:
        # carry the period ("下午3点到5点" -> both afternoon)
        if len(ts) >= 2 and not ts[1][3] and ts[0][3]:
            ts[1] = (ts[1][0], ts[1][1], _hour(ts[0][3], int(ts[1][2]) % 24, ts[1][2] % 1 == 0.5), ts[0][3])
        if not ts[0][3] and 1 <= ts[0][2] <= 6.5:  # "三点" on a duty shift almost always means 15:00
            ts = [(a, b, h + 12 if not p and h <= 6.5 else h, p) for a, b, h, p in ts]
            cond["notes"].append("未写上午/下午，按下午理解")
        tail = rest[ts[-1][1]:ts[-1][1] + 3]
        head = rest[max(0, ts[0][0] - 2):ts[0][0]]
        if len(ts) >= 2:
            lo, hi = sorted([ts[0][2], ts[1][2]])
        elif re.match(r"\s*(以后|之后|后|起|开始|以来)", tail):
            lo, hi = ts[0][2], 24
        elif re.match(r"\s*(以前|之前|前)", tail) or head.endswith("在") is False and re.search(r"(到|至)$", head):
            lo, hi = 0, ts[0][2]
        elif re.match(r"\s*(左右|前后|上下)", tail):
            lo, hi = ts[0][2] - 0.5, ts[0][2] + 0.5
        else:
            lo, hi = ts[0][2], ts[0][2] + 1  # "3点" = within that hour
        cond["hours"] = [round(max(0, lo), 2), round(min(24, hi), 2)]
        rest = rest[:ts[0][0]] + " " + re.sub(r"^\s*(以后|之后|以前|之前|以来|之间|左右|前后|上下|开始|后|前|起)", "",
                                              rest[ts[-1][1]:])
    else:
        for w, (lo, hi) in (("凌晨", (0, 6)), ("上午", (6, 12)), ("早上", (6, 10)), ("中午", (11, 14)), ("下午", (12, 18)),
                            ("傍晚", (17, 19.5)), ("晚上", (18, 24)), ("夜里", (20, 24)), ("夜间", (20, 24))):
            if w in rest:
                cond["hours"] = [lo, hi]
                rest = rest.replace(w, " ")
                break
    # camera
    m = re.search(r"([0-9]+|[一二三四五六七八九十]+)\s*号\s*(摄像头|摄像机|机位|点位|探头|口)?", rest)
    if m and (m.group(2) or "摄像" in rest):
        cond["camera"] = f"{_num(m.group(1))}号"
        rest = rest.replace(m.group(0), " ")
    for c in sorted(cameras or [], key=len, reverse=True):
        if c and c in rest:
            cond["camera"] = c
            rest = rest.replace(c, " ")
            break

    def color_before(noun_pos: int) -> str | None:
        seg = re.split(r"[背拿提拉拎挎穿戴推骑撑打、，,。 和与及]", rest[max(0, noun_pos - 6):noun_pos])[-1]
        best, key = None, (-1, 0)
        for c, ws in COLOR_WORDS.items():
            for w in ws:
                i = seg.rfind(w)
                # the colour word closest to the noun wins; on a tie the longer word ("藏青" over "青")
                if i >= 0 and (i + len(w), len(w)) > key:
                    best, key = c, (i + len(w), len(w))
        return best

    def find(words):
        for w, v in words:
            i = rest.find(w)
            if i >= 0:
                return i, w, v
        return None

    f = find(BAG_WORDS)
    if f:
        i, w, v = f
        cond["bag"] = {"type": v, "color": color_before(i), "word": w}
    f = find(VEH_WORDS)
    if f and not re.search(r"(骑|推)", rest[max(0, f[0] - 3):f[0]]) or (f and f[2] == "汽车"):
        i, w, v = f
        cond["vehicle"] = {"type": v, "color": color_before(i), "word": w}
    elif f:  # 骑自行车的人: a person condition plus the vehicle must be present
        i, w, v = f
        cond["vehicle"] = {"type": v, "color": color_before(i), "word": w, "ridden": True}
    def phrase(noun_pos: int, noun: str) -> str:
        """The garment as the officer wrote it, colour included: "藏青色毛衣"; used for the garment re-ranking."""
        seg = re.split(r"[背拿提拉拎挎穿戴推骑撑打、，,。 和与及着]", rest[max(0, noun_pos - 6):noun_pos])[-1]
        for g in UPPER + LOWER:  # "蓝色衬衫黑裤子": the trousers' phrase starts after the shirt
            if g in seg:
                seg = seg[seg.rfind(g) + len(g):]
        return seg + noun

    for w in UPPER:
        i = rest.find(w)
        if i >= 0:
            c = color_before(i)
            if c:
                cond["person"]["upper"] = c
            if w not in ("衣服", "衣"):
                cond["person"]["upper_text"] = phrase(i, w)
            if w in ("连衣裙", "裙子"):
                cond["person"]["dress"] = True
            break
    for w in LOWER:
        i = rest.find(w)
        if i >= 0:
            c = color_before(i)
            if c:
                cond["person"]["lower"] = c
            if len(phrase(i, w)) > len(w) or w not in ("裤子", "裤"):
                cond["person"]["lower_text"] = phrase(i, w)
            break
    if not cond["person"].get("upper"):
        m = re.search(r"穿\s*(?:着)?\s*(" + "|".join(w for ws in COLOR_WORDS.values() for w in ws) + r")", rest)
        if m:
            cond["person"]["upper"] = next(c for c, ws in COLOR_WORDS.items() if m.group(1) in ws)
    if re.search(r"(人|男|女|孩|老人|行人|路人|小伙|姑娘|穿)", rest) or cond["person"] or (cond["bag"] and cond["bag"]["type"] != "伞"):
        cond["want_person"] = True
    # what CLIP sees: the sentence without the time/camera words
    cond["clip_text"] = re.sub(r"\s+", "", rest) or q
    return cond


def describe(cond: dict) -> list[str]:
    out = []
    if cond.get("day"):
        out.append("日期 " + cond["day"])
    if cond.get("hours"):
        a, b = cond["hours"]
        f = lambda h: f"{int(h):02d}:{int(round((h % 1) * 60)):02d}"  # noqa: E731
        out.append(f"时间 {f(a)}–{f(b)}")
    if cond.get("camera"):
        out.append("摄像头 " + cond["camera"])
    p = cond.get("person", {})
    if p.get("upper"):
        out.append(f"上衣{p['upper']}色")
    if p.get("lower"):
        out.append(f"下装{p['lower']}色")
    if cond.get("bag"):
        out.append((cond["bag"]["color"] + "色" if cond["bag"]["color"] else "") + cond["bag"]["type"])
    if cond.get("vehicle"):
        out.append((cond["vehicle"]["color"] + "色" if cond["vehicle"]["color"] else "") + cond["vehicle"]["type"])
    return out


# ---------------------------------------------------------------- scoring
def attr_score(objs: list[dict], cond: dict) -> tuple[float, int | None, list[str]]:
    """Best single object satisfying the conditions jointly (same person wears the coat AND carries the bag)."""
    p, bag, veh = cond.get("person", {}), cond.get("bag"), cond.get("vehicle")
    n_cond = len([k for k in ("upper", "lower") if p.get(k)]) + (1 if bag else 0) + (1 if veh else 0)
    if not n_cond:
        return 0.0, None, []
    best, bi, why = 0.0, None, []
    # passers-by cut off at the frame edge are small boxes: they must not outvote the person the picture is about
    h_max = max((o["box"][3] - o["box"][1] for o in objs if o["kind"] == "人"), default=1.0)
    for i, o in enumerate(objs):
        if o["kind"] == "人" and (p or bag):
            parts, w = [], []
            if p.get("upper"):
                s = color_score(o["upper"], p["upper"])
                parts.append(s)
                w.append(f"上衣{p['upper']} {'✓' if s >= 0.6 else '?'}")
            if p.get("lower"):
                s = color_score(o["lower"], p["lower"])
                parts.append(s)
                w.append(f"下装{p['lower']} {'✓' if s >= 0.6 else '?'}")
            if bag:
                bs = 0.0
                for b in o["bags"]:
                    t = 1.0 if b["type"] == bag["type"] else (0.6 if bag["word"] == "包" and b["type"] != "伞" else 0.0)
                    if t and bag["color"]:
                        t *= 0.35 + 0.65 * color_score(b["hist"], bag["color"])
                    bs = max(bs, t)
                parts.append(bs)
                w.append(f"{bag['type']} {'✓' if bs >= 0.6 else ('?' if bs else '✗')}")
            if veh:
                vs = max((color_score(v.get("body"), veh["color"]) if veh["color"] else 1.0
                          for v in objs if v["kind"] == veh["type"]), default=0.0)
                parts.append(vs)
                w.append(f"{veh['type']} {'✓' if vs >= 0.6 else '✗'}")
            s = float(np.mean(parts)) if parts else 0.0
        elif veh and o["kind"] == veh["type"] and not p and not bag:
            s = color_score(o.get("body"), veh["color"]) if veh["color"] else 1.0
            w = [f"{veh['type']}{(veh['color'] or '')} {'✓' if s >= 0.6 else '?'}"]
        else:
            continue
        s *= min(1.0, 0.6 + o["conf"])
        if o["kind"] == "人":
            s *= min(1.0, (o["box"][3] - o["box"][1]) / (0.6 * h_max))
        if s > best:
            best, bi, why = s, i, w
    return best, bi, why


def in_hours(ts: float, hours, day: str | None) -> bool:
    d = datetime.fromtimestamp(ts)
    if day and d.strftime("%Y-%m-%d") != day:
        return False
    if hours:
        h = d.hour + d.minute / 60 + d.second / 3600
        return hours[0] <= h <= hours[1]
    return True


# ---------------- optional: large-model sentence understanding (text only, images never leave the machine) ----------------
LLM_PROMPT = """你是公安视频图片检索的“问句理解”助手。把值班民警的一句话拆成 JSON，只输出 JSON：
{"day": "今天/昨天/前天/null", "hours": [开始小时, 结束小时] 或 null（24 小时制，可带小数，如 15.5）,
 "camera": "摄像头名称或 N号，或 null", "upper": 上衣颜色, "lower": 下装颜色,
 "bag": {"type": "双肩包/手提包/行李箱/伞", "color": 颜色} 或 null,
 "vehicle": {"type": "自行车/汽车/摩托/电动车/公交车/货车", "color": 颜色, "ridden": true/false} 或 null,
 "want_person": true/false, "visual": "去掉时间、地点后的外观描述（给图像模型用的简短中文）"}
颜色只能是：红 橙 黄 绿 青 蓝 紫 粉 棕 黑 白 灰，没有就写 null。没提到的字段写 null，不要猜。
不得输出任何人的身份、姓名或推测身份。"""


def _norm_color(c):
    return c if c in COLORS else None


def llm_refine(q: str, cond: dict, cameras: list[str] | None = None, now: datetime | None = None) -> dict:
    """Ask the configured large model to read the sentence; merge only validated fields into the rule parse.

    Rule results win where both exist (they are exact); the model fills gaps such as unusual wording
    ("穿得一身黑", "傍晚五点多", "拖着箱子的"). Returns cond with cond["ai"] describing what happened."""
    from saig import llm
    now = now or datetime.now()
    if not llm.enabled():
        cond["ai"] = {"used": False, "why": "未配置大模型，使用本地规则理解"}
        return cond
    msg = [{"role": "system", "content": LLM_PROMPT},
           {"role": "user", "content": f"已知摄像头：{'、'.join(cameras or []) or '无'}。现在是 {now:%Y-%m-%d %H:%M}。问句：{q}"}]
    t0 = time.perf_counter()
    r = llm.chat_json(msg, order="09", purpose="问句理解", max_tokens=300, timeout=12)
    if not isinstance(r, dict):
        cond["ai"] = {"used": False, "why": "大模型无响应，已用本地规则理解"}
        return cond
    filled = []
    day = {"今天": 0, "昨天": 1, "前天": 2}.get(r.get("day") or "")
    if day is not None and not cond.get("day"):
        cond["day"] = (now - timedelta(days=day)).strftime("%Y-%m-%d"); filled.append("日期")
    h = r.get("hours")
    if not cond.get("hours") and isinstance(h, list) and len(h) == 2:
        try:
            lo, hi = sorted(float(v) for v in h)
            if 0 <= lo < hi <= 24:
                cond["hours"] = [lo, hi]; filled.append("时间")
        except (TypeError, ValueError):
            pass
    cam = r.get("camera")
    if cam and not cond.get("camera") and (cam in (cameras or []) or re.fullmatch(r"\d+号", str(cam))):
        cond["camera"] = cam; filled.append("摄像头")
    for k in ("upper", "lower"):
        c = _norm_color(r.get(k))
        if c and not cond["person"].get(k):
            cond["person"][k] = c; filled.append("上衣" if k == "upper" else "下装")
    b = r.get("bag")
    if isinstance(b, dict) and not cond.get("bag") and b.get("type") in BAGS.values():
        cond["bag"] = {"type": b["type"], "color": _norm_color(b.get("color")), "word": b["type"]}; filled.append("包")
    v = r.get("vehicle")
    vt = {"摩托": "摩托/电动车", "电动车": "摩托/电动车"}.get((v or {}).get("type") if isinstance(v, dict) else None,
                                                     (v or {}).get("type") if isinstance(v, dict) else None)
    if vt in VEH.values() and not cond.get("vehicle"):
        cond["vehicle"] = {"type": vt, "color": _norm_color(v.get("color")), "word": vt, **({"ridden": True} if v.get("ridden") else {})}
        filled.append("车辆")
    if r.get("want_person") and not cond.get("want_person"):
        cond["want_person"] = True
    vis = r.get("visual")
    if isinstance(vis, str) and 1 < len(vis) <= 40:
        cond["clip_text"] = vis
    cond["ai"] = {"used": True, "filled": filled, "ms": round((time.perf_counter() - t0) * 1000),
                  "why": f"大模型补充了：{'、'.join(filled)}" if filled else "大模型理解与本地规则一致"}
    return cond
