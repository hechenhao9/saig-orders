"""一句话改方案（#26）：先预览改动和金额差，确认后才落地，可以撤销。

支持的说法（可以一句话里说好几件事，用逗号隔开）：
- 人数 / 座位：「改成120人」「保持120个座位」「加20个座位」「少10个人」
- 预算：「总预算控制在15000以内」「预算8万」——超了按 #26 的精简顺序自动去掉可选物料
- 增减需求：「加茶歇」「不要红毯」「去掉吊旗」「加直播位」
- 点位数量：「增加两个易拉宝」「去掉一个X展架」
- 移动点位：「舞台往后移动一米」「签到台放到入口左边」「拍照墙往右挪 1.5 米」
  前 / 后按舞台方向（后 = 靠舞台那面墙），左 / 右按观众面向舞台时的左右
- 主色 / 风格 / 标题 / 日期：「主色改成中国红」「风格换成国潮」「标题改成「…」」「日期改成12月20日」
规则全在代码里，不联网也能用；听不懂的部分会原样告诉用户，不会瞎改。
"""
from __future__ import annotations

import copy
import re

from . import catalog, planner

CN = {"零": 0, "一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}

# 说法 → 点位 kind（顺序：长词在前）
ITEMS = [
    ("主背景板", "backdrop"), ("背景板", "backdrop"), ("主背景", "backdrop"), ("舞台", "stage"), ("讲台", "podium"),
    ("签到台", "desk"), ("签到桌", "desk"), ("签名墙", "signwall"), ("拍照墙", "signwall"), ("打卡墙", "signwall"),
    ("茶歇台", "tea"), ("茶歇", "tea"), ("易拉宝", "rollup"), ("X展架", "xbanner"), ("x展架", "xbanner"), ("展架", "xbanner"),
    ("路引", "roadguide"), ("指引牌", "guide"), ("音响", "speaker"), ("灯光架", "light"), ("灯光", "light"),
    ("红毯", "carpet"), ("吊旗", "flag"), ("地贴", "floor"), ("直播位", "livestream"), ("直播", "livestream"),
]
# 这些是“要不要”的需求，增删时重新排布整场
NEED_OF = {"tea": "tea", "carpet": "carpet", "flag": "flags", "roadguide": "roadguide", "livestream": "livestream",
           "signwall": "photowall", "desk": "signin"}
ADD = r"(?:加|增加|添加|再加|多加|补|新增|要)"
DEL = r"(?:去掉|删掉|删除|不要|取消|拿掉|撤掉|减少|少)"


def num(s: str | None, default: float = 1) -> float:
    if not s:
        return default
    s = s.strip()
    try:
        return float(s)
    except ValueError:
        pass
    if s in CN:
        return CN[s]
    if s.startswith("十"):
        return 10 + CN.get(s[1:], 0)
    if "十" in s:
        a, _, b = s.partition("十")
        return CN.get(a, 1) * 10 + CN.get(b, 0)
    if s.endswith("半") and s[:-1] in CN:
        return CN[s[:-1]] + 0.5
    return default


NUM = r"(\d+(?:\.\d+)?|[零一两二三四五六七八九十半]+)"


def _item(clause: str):
    for word, kind in ITEMS:
        if word in clause:
            return word, kind
    return None, None


def parse(text: str, project: dict) -> dict:
    """把一句话拆成操作。返回 {brief: 对需求的改动, moves, adds, dels, notes(人话), unknown(没听懂的分句)}。"""
    brief: dict = {}
    moves, adds, dels, notes, unknown = [], [], [], [], []
    b0 = project["brief"]
    clauses = [c.strip() for c in re.split(r"[，,；;。\n]|并且|然后|同时|另外", text or "") if c.strip()]
    for c in clauses:
        hit = False
        # 预算
        m = re.search(r"预算\D{0,8}?" + NUM + r"\s*(万|w|W|千|k|K|元)?", c)
        if m:
            unit = (m.group(2) or "元").lower()
            v = num(m.group(1), 0) * (1000000 if unit in ("万", "w") else 100000 if unit in ("千", "k") else 100)
            if v > 0:
                brief["budget_fen"] = int(v)
                notes.append(f"预算设为 {v / 100:,.0f} 元，超了自动按顺序精简可选物料")
                hit = True
        # 人数 / 座位
        m = re.search(r"(?:加|增加|多)\s*" + NUM + r"\s*(?:个|张|位)?\s*(?:座位|座|人|位来宾|个人)", c)
        m2 = re.search(r"(?:减|减少|少)\s*" + NUM + r"\s*(?:个|张|位)?\s*(?:座位|座|人|个人)", c)
        m3 = re.search(NUM + r"\s*(?:个|张|位)?\s*(?:座位|座|人|位来宾|名来宾|位嘉宾)", c)
        if m and "预算" not in c:
            g = int(b0["guests"] + num(m.group(1), 0))
        elif m2 and "预算" not in c:
            g = int(b0["guests"] - num(m2.group(1), 0))
        elif m3 and "预算" not in c and not any(w in c for w in ("易拉宝", "展架", "指引牌", "路引")):
            g = int(num(m3.group(1), 0))
        else:
            g = None
        if g:
            if g < 10 or g > 2000:
                unknown.append(c + "（人数要在 10–2000 之间）")
            else:
                brief["guests"] = g
                notes.append(f"来宾 / 座位 {b0['guests']} → {g}")
            hit = True
        # 主色 / 风格 / 标题 / 日期
        pb = planner.parse_brief(c)
        if pb.get("color_names") and pb["raw"] and any(w in c for w in ("色", "颜色", "主色", "配色")):
            brief["colors"] = pb["colors"]
            notes.append("主色改为 " + "、".join(pb["color_names"]))
            hit = True
        if "风格" in c and pb.get("style") and pb["style"] in c:
            brief["style"] = pb["style"]
            notes.append(f"风格改为 {pb['style']}")
            hit = True
        if "标题" in c:
            m = re.search(r"[「“\"《『]([^」”\"》』]{2,40})[」”\"》』]", c)
            if m:
                brief["title"] = m.group(1)
                notes.append(f"主视觉标题改为「{m.group(1)}」")
                hit = True
        if re.search(r"\d{1,2}\s*月\s*\d{1,2}", c) and pb.get("date"):
            brief["date"] = pb["date"]
            notes.append(f"日期改为 {pb['date']}")
            hit = True
        # 点位
        word, kind = _item(c)
        if kind and not (kind == "stage" and "人" in c and "移" not in c and "挪" not in c):
            mv = re.search(r"(?:往|向|朝)?\s*(前|后|左|右)\s*(?:边|面)?\s*(?:移动|移|挪动|挪|放|推|调)?\s*" + NUM + r"?\s*(米|m|厘米|cm|公分)?", c)
            place = re.search(r"(?:放到|放在|移到|挪到|搬到)\s*(?:主)?入口\s*(?:的)?\s*(左|右)", c)
            nadd = re.search(ADD + r"\s*" + NUM + r"?\s*(?:个|张|块|组|套)?\s*" + re.escape(word), c)
            ndel = re.search(DEL + r"\s*" + NUM + r"?\s*(?:个|张|块|组|套)?\s*" + re.escape(word), c)
            if place:
                moves.append({"kind": kind, "word": word, "to_entrance": place.group(1)})
                notes.append(f"{word}放到主入口{place.group(1)}边")
                hit = True
            elif mv and any(w in c for w in ("移", "挪", "往", "向", "朝", "推", "调")):
                dist = num(mv.group(2), 1)
                unit = mv.group(3) or "米"
                mm = dist * (10 if unit in ("厘米", "cm", "公分") else 1000)
                moves.append({"kind": kind, "word": word, "dir": mv.group(1), "mm": int(mm)})
                notes.append(f"{word}往{mv.group(1)}移 {mm / 1000:g} 米")
                hit = True
            elif ndel:
                n = ndel.group(1)
                if n is None and kind in NEED_OF:
                    brief.setdefault("needs_del", []).append(NEED_OF[kind])
                    notes.append(f"不要{word}")
                else:
                    dels.append({"kind": kind, "word": word, "n": int(num(n, 1)) if n else 999})
                    notes.append(f"去掉{('' if not n else str(int(num(n, 1))) + ' 个')}{word}".replace("去掉1 个", "去掉 1 个"))
                hit = True
            elif nadd:
                n = nadd.group(1)
                if n is None and kind in NEED_OF:
                    brief.setdefault("needs_add", []).append(NEED_OF[kind])
                    notes.append(f"加上{word}")
                else:
                    adds.append({"kind": kind, "word": word, "n": int(num(n, 1))})
                    notes.append(f"增加 {int(num(n, 1))} 个{word}")
                hit = True
        if not hit and not re.fullmatch(r"(保持|其他|其余).{0,10}(不变|照旧)", c):
            unknown.append(c)
    return {"brief": brief, "moves": moves, "adds": adds, "dels": dels, "notes": notes, "unknown": unknown}


def _frame(p: dict) -> planner.Frame:
    return planner.Frame(p["venue"], p["stats"]["stage_wall"])


def _delta(f: planner.Frame, du: float, dv: float, at=(0.0, 0.0)) -> tuple[float, float]:
    x0, y0 = f.to_room(*at)
    x1, y1 = f.to_room(at[0] + du, at[1] + dv)
    return x1 - x0, y1 - y0


def _next_code(points: list[dict], letter: str) -> str:
    n = max([int(q["code"][1:]) for q in points if q["code"][:1] == letter and q["code"][1:].isdigit()] + [0])
    return f"{letter}{n + 1:02d}"


def apply(project: dict, ops: dict, prices: dict | None = None) -> dict:
    """在副本上执行操作，返回新项目（不保存）。"""
    prices = prices or catalog.load_prices()
    p = copy.deepcopy({k: v for k, v in project.items() if k != "history"})
    bo = ops["brief"]
    if bo:
        b = dict(p["brief"])
        for k in ("guests", "budget_fen", "colors", "style", "title", "date"):
            if k in bo:
                b[k] = bo[k]
        needs = set(b.get("needs") or [])
        needs |= set(bo.get("needs_add", []))
        needs -= set(bo.get("needs_del", []))
        b["needs"] = sorted(needs)
        raw_dels = set(bo.get("needs_del", []))
        b = planner.complete_brief(b)
        b["needs"] = sorted(set(b["needs"]) - raw_dels)  # 用户明确说不要的，类型默认也不加回来
        over = b.get("budget_fen") and "budget_fen" in bo
        plan = planner.slim_to_budget(p["venue"], b, prices)[0] if over else planner.make_plan(p["venue"], b, prices)
        # 用户说不要的需求：类型默认也可能放了，这里再兜底拿掉对应点位
        drop_kinds = {k for k, n in NEED_OF.items() if n in raw_dels and k != "desk"}
        if drop_kinds:
            plan["points"] = [q for q in plan["points"] if q["kind"] not in drop_kinds]
        p.update(plan)
        p["brief"] = b
    f = _frame(p)
    pts = p["points"]
    for mv in ops["moves"]:
        group = [q for q in pts if q["kind"] == mv["kind"] or (mv["kind"] == "stage" and q.get("layer") == "onstage")]
        if not group:
            continue
        if "to_entrance" in mv:
            main = next((d for d in p["venue"]["doors"] if d.get("main")), p["venue"]["doors"][0])
            du_door, dv_door = f.door_u(main)
            side = -1 if mv["to_entrance"] == "左" else 1
            tu, tv = du_door + side * (main["width"] / 2 + 1800), dv_door - 2600
            cu, cv = f.to_local(group[0]["x"], group[0]["y"])
            dx, dy = _delta(f, tu - cu, tv - cv, (cu, cv))
        else:
            du, dv = {"前": (0, 1), "后": (0, -1), "左": (-1, 0), "右": (1, 0)}[mv["dir"]]
            dx, dy = _delta(f, du * mv["mm"], dv * mv["mm"])
        for q in group:
            q["x"], q["y"] = round(q["x"] + dx), round(q["y"] + dy)
        # 不让东西被推出墙外：整组往回收到墙内，并告诉用户实际挪了多少
        W, Dp = p["venue"]["width"], p["venue"]["depth"]
        bbs = [planner.bbox(q) for q in group if q.get("layer") in ("floor", "flat", "onstage")]
        if bbs:
            cx = max(0, -min(b[0] for b in bbs)) - max(0, max(b[2] for b in bbs) - W)
            cy = max(0, -min(b[1] for b in bbs)) - max(0, max(b[3] for b in bbs) - Dp)
            if cx or cy:
                for q in group:
                    q["x"], q["y"] = round(q["x"] + cx), round(q["y"] + cy)
                real = ((dx + cx) ** 2 + (dy + cy) ** 2) ** 0.5
                p.setdefault("_adjust_notes", []).append(
                    f"{mv['word']}已经靠墙，实际只挪了 {real / 1000:.2f} 米" if real >= 10 else f"{mv['word']}已经靠墙，没法再往{mv.get('dir', '')}挪")
    for a in ops["adds"]:
        same = [q for q in pts if q["kind"] == a["kind"]]
        if not same:
            continue
        for i in range(a["n"]):
            src = same[-1]
            q = copy.deepcopy(src)
            q["code"] = _next_code(pts, src["code"][:1])
            dx, dy = _delta(f, (i + 1) * (max(src["w"], src["d"]) + 400), 0)
            q["x"], q["y"] = round(src["x"] + dx), round(src["y"] + dy)
            pts.append(q)
    for d in ops["dels"]:
        idx = [i for i, q in enumerate(pts) if q["kind"] == d["kind"]][::-1][: d["n"]]
        for i in idx:
            pts.pop(i)
    planner.recompute(p, prices)
    return p


def summary(p: dict) -> dict:
    return {"points": len(p["points"]), "seats": p["stats"].get("seats"), "guests": p["stats"].get("guests"),
            "total_fen": p["quote"]["total_fen"], "checks_ok": sum(c["ok"] for c in p["checks"]),
            "checks_n": len(p["checks"]), "budget_fen": p["brief"].get("budget_fen")}


def diff(a: dict, b: dict, replanned: bool = False) -> dict:
    """按名称数个数比增减（重新排布后编号会变，按编号比没有意义）；没重排时再按编号列出挪动的点位。"""
    from collections import Counter

    def base(n):
        return re.sub(r"[（(][左右东西南北中\d]+[)）]$", "", n)
    ca, cb = Counter(base(q["name"]) for q in a["points"]), Counter(base(q["name"]) for q in b["points"])
    added = [f"{n} ×{cb[n] - ca[n]}" for n in cb if cb[n] > ca[n]]
    removed = [f"{n} ×{ca[n] - cb[n]}" for n in ca if ca[n] > cb[n]]
    ka = {q["code"]: q for q in a["points"]}
    moved = [] if replanned else [f"{q['code']} {q['name']}" for q in b["points"] if q["code"] in ka
                                  and (ka[q["code"]]["x"], ka[q["code"]]["y"]) != (q["x"], q["y"])]
    return {"added": added, "removed": removed, "moved": moved,
            "failed_checks": [c["name"] + "：" + c.get("detail", "") for c in b["checks"] if not c["ok"]]}


def preview(project: dict, text: str) -> tuple[dict, dict]:
    ops = parse(text, project)
    new = apply(project, ops)
    before, after = summary(project), summary(new)
    notes = ops["notes"] + new.pop("_adjust_notes", [])
    if "budget_fen" in ops["brief"]:
        notes += [a for a in new.get("budget_advice", []) if a.startswith(("已精简", "精简后"))]
    if ops["brief"]:
        notes.append("改了人数 / 预算 / 需求 / 主色，整场按新条件重新排布（之前手动挪过的位置会重排）")
    return new, {"ops": notes, "unknown": ops["unknown"], "before": before, "after": after,
                 "delta_fen": after["total_fen"] - before["total_fen"], "diff": diff(project, new, bool(ops["brief"])),
                 "changed": bool(ops["notes"])}


def ai_rewrite(text: str) -> str | None:
    """把客户随口说的改法，用大模型翻译成上面文档里支持的标准说法（逗号分隔）。翻译不了返回 None。"""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from saig import llm  # noqa: PLC0415

    if not llm.enabled():
        return None
    out = llm.chat([
        {"role": "system", "content": "你把活动布置客户的修改意见，改写成系统能执行的标准说法。可用说法如下：\n"
                                      + (__doc__ or "") + "\n只输出改写后的一句话，多件事用逗号隔开；"
                                      "数字必须来自原话；原话里没法对应的部分直接省略；一件都对应不上就输出：无"},
        {"role": "user", "content": text[:300]}], temperature=0.1, max_tokens=150, order="26", purpose="改方案")
    if not out or out.strip() in ("无", "无。"):
        return None
    out = out.strip().strip("「」\"'")
    if not llm.numbers_supported(out, text):
        return None
    return out[:200]
