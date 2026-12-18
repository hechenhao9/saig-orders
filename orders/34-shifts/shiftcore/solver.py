"""Weekly shift solver (pure python, deterministic) + an independent checker + uncovered-slot explanations.

Model: the week is split into whole-hour slots (day 0..6, hour OPEN..CLOSE-1) per robot station.
A shift = one person, one station, one day, [start, end) whole hours, at least MIN_SHIFT_H long.

Hard constraints (enforced by solver, re-validated by `check`):
  H1 每个小时都在本人填写的可工作时段内          H2 只排已完成培训（取得资质）的岗位
  H3 同一时间只在一个岗位                        H4 每天不超过本人日上限，每周不超过本人周上限
  H5 连续上岗不超过本人的连续上限（默认 4 小时）  H6 同一天两段班之间至少休息本人要求的间隔
  H7 同一岗位同时在岗人数不超过机器人台数          H8 在营业时间内，班次至少 2 小时
  H9 跨天休息至少 11 小时
Soft goals: 覆盖需求最多 → 稀缺时段优先 → 工时占本人上限的比例尽量均衡 → 偏好岗位。
"""
from __future__ import annotations

import heapq
from collections import defaultdict

from .data import CLOSE_H, DAYS, MIN_OVERNIGHT_REST_H, MIN_SHIFT_H, OPEN_H, STATION_NAME


def hm(h: int) -> str:
    return f"{h:02d}:00"


def avail_hours(emp, d):
    out = set()
    for s, e in emp["avail"].get(d, []) or []:
        out.update(range(max(s, OPEN_H), min(e, CLOSE_H)))
    return out


def runs_of(hours):
    """Sorted set of hours -> list of contiguous [start, end)."""
    runs = []
    for h in sorted(hours):
        if runs and runs[-1][1] == h:
            runs[-1][1] = h + 1
        else:
            runs.append([h, h + 1])
    return runs


class State:
    """Incremental schedule state used by the solver."""

    def __init__(self, emps, need, robots):
        self.emps = {e["id"]: e for e in emps}
        self.need = need
        self.robots = robots
        self.cov = defaultdict(int)          # (d, st, h) -> assigned
        self.busy = defaultdict(dict)        # (emp, d) -> {h: station}
        self.week = defaultdict(int)         # emp -> hours
        self.shifts = []                     # dicts

    def unmet(self, d, st, h):
        return self.need.get(d, {}).get(st, {}).get(h, 0) - self.cov[(d, st, h)]

    def feasible(self, eid, d, st, s, e, ignore=None):
        """Can `eid` work station `st` on day d, [s, e)? `ignore` = a shift dict treated as removed."""
        emp = self.emps[eid]
        if st not in emp["qualified"]:
            return "qual"
        av = avail_hours(emp, d)
        if any(h not in av for h in range(s, e)):
            return "avail"
        busy = dict(self.busy[(eid, d)])
        wk = self.week[eid]
        if ignore is not None and ignore["emp"] == eid:
            wk -= ignore["end"] - ignore["start"]
            if ignore["day"] == d:
                for h in range(ignore["start"], ignore["end"]):
                    busy.pop(h, None)
        if any(h in busy for h in range(s, e)):
            return "busy"
        for h in range(s, e):
            c = self.cov[(d, st, h)] - (1 if ignore is not None and ignore["day"] == d and ignore["station"] == st
                                         and ignore["start"] <= h < ignore["end"] else 0)
            if c >= self.robots[st]:
                return "robots"
        if wk + (e - s) > emp["max_week"]:
            return "week"
        hours = set(busy) | set(range(s, e))
        if len(hours) > emp["max_day"]:
            return "day"
        rs = runs_of(hours)
        if any(b - a > emp["max_cont"] for a, b in rs):
            return "cont"
        if any(rs[i + 1][0] - rs[i][1] < emp["rest"] for i in range(len(rs) - 1)):
            return "rest"
        if not self._overnight_ok(eid, d, hours, ignore):
            return "overnight"
        return None

    def _overnight_ok(self, eid, d, hours, ignore=None):
        def day_hours(dd):
            hs = set(self.busy[(eid, dd)])
            if ignore is not None and ignore["emp"] == eid and ignore["day"] == dd:
                hs -= set(range(ignore["start"], ignore["end"]))
            return hs
        prev, nxt = day_hours(d - 1) if d > 0 else set(), day_hours(d + 1) if d < 6 else set()
        if prev and (24 - (max(prev) + 1)) + min(hours) < MIN_OVERNIGHT_REST_H:
            return False
        if nxt and (24 - (max(hours) + 1)) + min(nxt) < MIN_OVERNIGHT_REST_H:
            return False
        return True

    def add(self, eid, d, st, s, e, source="auto"):
        sh = {"emp": eid, "day": d, "station": st, "start": s, "end": e, "source": source}
        self.shifts.append(sh)
        self._apply(sh, +1)
        return sh

    def remove(self, sh):
        self.shifts.remove(sh)
        self._apply(sh, -1)

    def _apply(self, sh, sign):
        for h in range(sh["start"], sh["end"]):
            self.cov[(sh["day"], sh["station"], h)] += sign
            if sign > 0:
                self.busy[(sh["emp"], sh["day"])][h] = sh["station"]
            else:
                self.busy[(sh["emp"], sh["day"])].pop(h, None)
        self.week[sh["emp"]] += sign * (sh["end"] - sh["start"])


def _eligible_counts(emps, need):
    cnt = defaultdict(int)
    for e in emps:
        for d in range(7):
            av = avail_hours(e, d)
            for st in e["qualified"]:
                for h in av:
                    cnt[(d, st, h)] += 1
    return cnt


def solve(emps, need, robots, fixed=None, fairness_rounds=300):
    """Return dict(shifts=[...], stats=...). `fixed` = manual shifts that must be kept as-is."""
    S = State(emps, need, robots)
    for f in fixed or []:
        S.add(f["emp"], f["day"], f["station"], f["start"], f["end"], source=f.get("source", "manual"))
    elig = _eligible_counts(emps, need)

    def weight(d, st, h):  # scarce slots first
        return 1.0 + 2.0 / max(1, elig[(d, st, h)])

    def score(c):
        eid, d, st, s, e = c
        val = 0.0
        for h in range(s, e):
            if S.unmet(d, st, h) <= 0:
                return 0.0
            val += weight(d, st, h)
        emp = S.emps[eid]
        load = S.week[eid] / max(1, emp["max_week"])
        val *= 1.0 - 0.6 * load                       # fairness: lightly loaded people first
        if st in emp.get("prefer", []):
            val *= 1.05
        return val

    # ---- 1) lazy greedy over all candidate shifts (scores only decrease as the schedule fills)
    heap = []
    for emp in emps:
        for d in range(7):
            av = avail_hours(emp, d)
            for st in sorted(emp["qualified"]):
                for s in range(OPEN_H, CLOSE_H):
                    for L in range(MIN_SHIFT_H, emp["max_cont"] + 1):
                        e = s + L
                        if e > CLOSE_H or any(h not in av for h in range(s, e)):
                            continue
                        c = (emp["id"], d, st, s, e)
                        sc = score(c)
                        if sc > 0:
                            heap.append((-sc, c))
    heapq.heapify(heap)
    while heap:
        neg, c = heapq.heappop(heap)
        sc = score(c)
        if sc <= 0 or S.feasible(*c) is not None:
            continue
        if heap and sc < -heap[0][0] - 1e-9:
            heapq.heappush(heap, (-sc, c))
            continue
        S.add(*c)

    # ---- 2) repair: extend neighbouring shifts by one hour, or open a 2h shift that covers >=1 needed hour
    for _ in range(3):
        changed = False
        for (d, st, h) in _uncovered_keys(S):
            while S.unmet(d, st, h) > 0:
                if not (_try_extend(S, d, st, h) or _try_new(S, d, st, h)):
                    break
                changed = True
        if not changed:
            break

    # ---- 3) fairness local search: move whole shifts from the most loaded (by ratio) to the least loaded
    moves = 0
    for _ in range(fairness_rounds):
        if not _fair_move(S):
            break
        moves += 1
    for _ in range(3):   # ejection chains: hand one of p's shifts to q so that p can cover the gap
        changed = False
        for (d, st, h) in _uncovered_keys(S):
            while S.unmet(d, st, h) > 0 and (_try_extend(S, d, st, h) or _try_new(S, d, st, h) or _try_eject(S, d, st, h)):
                changed = True
        if not changed:
            break
    S.shifts = _merge_same_station(S.shifts)
    return {"shifts": S.shifts, "fair_moves": moves}


def _uncovered_keys(S):
    return [(d, st, h) for d in range(7) for st in S.robots for h in range(OPEN_H, CLOSE_H) if S.unmet(d, st, h) > 0]


def _try_extend(S, d, st, h):
    for sh in sorted(S.shifts, key=lambda x: S.week[x["emp"]] / S.emps[x["emp"]]["max_week"]):
        if sh["day"] != d or sh["station"] != st:
            continue
        if sh["end"] == h or sh["start"] == h + 1:
            ns, ne = (sh["start"], h + 1) if sh["end"] == h else (h, sh["end"])
            if S.feasible(sh["emp"], d, st, ns, ne, ignore=sh) is None:
                S.remove(sh)
                S.add(sh["emp"], d, st, ns, ne, sh["source"])
                return True
    return False


def _try_new(S, d, st, h, only=None):
    best = None
    for eid, emp in S.emps.items():
        if only is not None and eid != only:
            continue
        for s in (h, h - 1):
            for L in range(MIN_SHIFT_H, emp["max_cont"] + 1):
                ss, ee = s, s + L
                if ss < OPEN_H or ee > CLOSE_H or not (ss <= h < ee):
                    continue
                if S.feasible(eid, d, st, ss, ee) is None:
                    gain = sum(1 for x in range(ss, ee) if S.unmet(d, st, x) > 0)
                    waste = (ee - ss) - gain
                    key = (waste, -gain, S.week[eid] / emp["max_week"], eid)
                    if best is None or key < best[0]:
                        best = (key, (eid, d, st, ss, ee))
    if best and best[0][0] <= 1:
        S.add(*best[1])
        return True
    return False


def _try_eject(S, d, st, h):
    """Move one existing shift of person p to another person q, if that lets p open a shift covering (d, st, h)."""
    before = sum(max(0, S.unmet(*k)) for k in _uncovered_keys(S))
    for eid in sorted(S.emps):
        if st not in S.emps[eid]["qualified"] or h not in avail_hours(S.emps[eid], d):
            continue
        for sh in [x for x in S.shifts if x["emp"] == eid]:
            for q in sorted(S.emps):
                if q == eid or S.feasible(q, sh["day"], sh["station"], sh["start"], sh["end"], ignore=sh) is not None:
                    continue
                S.remove(sh)
                moved = S.add(q, sh["day"], sh["station"], sh["start"], sh["end"])
                if _try_extend_for(S, eid, d, st, h) or _try_new(S, d, st, h, only=eid):
                    if sum(max(0, S.unmet(*k)) for k in _uncovered_keys(S)) < before:
                        return True
                S.remove(moved)
                S.shifts.append(sh)
                S._apply(sh, +1)
                break
    return False


def _try_extend_for(S, eid, d, st, h):
    for sh in [x for x in S.shifts if x["emp"] == eid and x["day"] == d and x["station"] == st]:
        if sh["end"] == h or sh["start"] == h + 1:
            ns, ne = (sh["start"], h + 1) if sh["end"] == h else (h, sh["end"])
            if S.feasible(eid, d, st, ns, ne, ignore=sh) is None:
                S.remove(sh)
                S.add(eid, d, st, ns, ne, sh["source"])
                return True
    return False


def _fair_move(S):
    ratio = {eid: S.week[eid] / e["max_week"] for eid, e in S.emps.items()}

    def spread(r):
        m = sum(r.values()) / len(r)
        return sum((v - m) ** 2 for v in r.values())

    base = spread(ratio)
    for donor in sorted(ratio, key=lambda k: -ratio[k]):
        for sh in sorted([x for x in S.shifts if x["emp"] == donor and x["source"] == "auto"], key=lambda x: (x["day"], x["start"])):
            for taker in sorted(ratio, key=lambda k: ratio[k]):
                if taker == donor or ratio[taker] >= ratio[donor]:
                    break
                if S.feasible(taker, sh["day"], sh["station"], sh["start"], sh["end"], ignore=sh) is not None:
                    continue
                L = sh["end"] - sh["start"]
                r2 = dict(ratio)
                r2[donor] -= L / S.emps[donor]["max_week"]
                r2[taker] += L / S.emps[taker]["max_week"]
                if spread(r2) < base - 1e-9:
                    S.remove(sh)
                    S.add(taker, sh["day"], sh["station"], sh["start"], sh["end"])
                    return True
    return False


def _merge_same_station(shifts):
    """Two touching shifts of the same person & station on the same day become one row."""
    out = []
    for sh in sorted(shifts, key=lambda x: (x["emp"], x["day"], x["start"])):
        p = out[-1] if out else None
        if p and p["emp"] == sh["emp"] and p["day"] == sh["day"] and p["station"] == sh["station"] and p["end"] == sh["start"]:
            p["end"] = sh["end"]
        else:
            out.append(dict(sh))
    return out


# ------------------------------------------------------------------ independent checker
def check(shifts, emps, robots):
    """Re-validate every shift and every hour from scratch. Returns a list of violation dicts (empty = OK).
    Written separately from State so it does not share the solver's bookkeeping."""
    E = {e["id"]: e for e in emps}
    v = []

    def bad(sh, rule, msg):
        v.append({"rule": rule, "emp": sh.get("emp"), "day": sh.get("day"), "msg": msg, "shift": sh})

    per_day = defaultdict(list)
    cov = defaultdict(int)
    hours_checked = 0
    for sh in shifts:
        emp = E.get(sh["emp"])
        who = emp["name"] if emp else f"#{sh['emp']}"
        tag = f"{who} {DAYS[sh['day']]} {hm(sh['start'])}–{hm(sh['end'])} {STATION_NAME.get(sh['station'], sh['station'])}"
        if emp is None:
            bad(sh, "H0", f"{tag}：员工不存在")
            continue
        if not (OPEN_H <= sh["start"] < sh["end"] <= CLOSE_H):
            bad(sh, "H8", f"{tag}：超出营业时间")
        if sh["end"] - sh["start"] < MIN_SHIFT_H:
            bad(sh, "H8", f"{tag}：班次短于 {MIN_SHIFT_H} 小时")
        windows = emp["avail"].get(sh["day"], []) or []
        for h in range(sh["start"], sh["end"]):
            hours_checked += 1
            if not any(s <= h and h + 1 <= e for s, e in windows):
                bad(sh, "H1", f"{tag}：{hm(h)}–{hm(h + 1)} 不在本人可工作时段")
        if sh["station"] not in emp["qualified"]:
            bad(sh, "H2", f"{tag}：尚未完成该岗位培训")
        per_day[(sh["emp"], sh["day"])].append(sh)
        for h in range(sh["start"], sh["end"]):
            cov[(sh["day"], sh["station"], h)] += 1
    week = defaultdict(int)
    for (eid, d), lst in per_day.items():
        emp = E[eid]
        hs = []
        for sh in lst:
            hs.extend(range(sh["start"], sh["end"]))
        week[eid] += len(hs)
        name = f"{emp['name']} {DAYS[d]}"
        if len(hs) != len(set(hs)):
            bad(lst[0], "H3", f"{name}：同一时间排了两个岗位")
        if len(set(hs)) > emp["max_day"]:
            bad(lst[0], "H4", f"{name}：{len(set(hs))} 小时，超过日上限 {emp['max_day']} 小时")
        rs = runs_of(set(hs))
        for a, b in rs:
            if b - a > emp["max_cont"]:
                bad(lst[0], "H5", f"{name}：连续 {b - a} 小时，超过本人连续上限 {emp['max_cont']} 小时")
        for i in range(len(rs) - 1):
            if rs[i + 1][0] - rs[i][1] < emp["rest"]:
                bad(lst[0], "H6", f"{name}：两段班间隔 {rs[i + 1][0] - rs[i][1]} 小时，少于 {emp['rest']} 小时")
        nxt = per_day.get((eid, d + 1))
        if nxt:
            end_today = max(hs) + 1
            start_next = min(min(range(x["start"], x["end"])) for x in nxt)
            if 24 - end_today + start_next < MIN_OVERNIGHT_REST_H:
                bad(lst[0], "H9", f"{name}：跨天休息不足 {MIN_OVERNIGHT_REST_H} 小时")
    for eid, w in week.items():
        if w > E[eid]["max_week"]:
            v.append({"rule": "H4", "emp": eid, "day": None, "msg": f"{E[eid]['name']}：本周 {w} 小时，超过周上限 {E[eid]['max_week']} 小时", "shift": None})
    for (d, st, h), c in cov.items():
        if c > robots.get(st, 0):
            v.append({"rule": "H7", "emp": None, "day": d, "shift": None,
                      "msg": f"{DAYS[d]} {hm(h)} {STATION_NAME.get(st, st)}：{c} 人在岗，超过机器人 {robots.get(st, 0)} 台"})
    return v, hours_checked


# ------------------------------------------------------------------ coverage + reasons
REASON_TEXT = {
    "avail": "这一时段不在可工作时段",
    "qual": "未完成该岗位培训",
    "busy": "此时段已有班",
    "week": "本周已排到本人周上限",
    "day": "当天已排到本人日上限",
    "cont": "再排会超过本人连续上岗上限",
    "rest": "再排会少于本人要求的休息间隔",
    "overnight": "跨天休息不足",
    "robots": "机器人台数已满",
    "short": f"只能排 1 小时，不足最短班次 {MIN_SHIFT_H} 小时",
}
REASON_ORDER = ["avail", "qual", "busy", "week", "day", "cont", "rest", "overnight", "short"]


def coverage(shifts, emps, need, robots):
    S = State(emps, need, robots)
    for sh in shifts:
        S.add(sh["emp"], sh["day"], sh["station"], sh["start"], sh["end"], sh.get("source", "auto"))
    need_h = sum(n for d in need.values() for st in d.values() for n in st.values())
    covered = sum(min(S.cov[(d, st, h)], n) for d, dd in need.items() for st, row in dd.items() for h, n in row.items())
    gaps = []
    for d in range(7):
        for st in robots:
            for h in range(OPEN_H, CLOSE_H):
                miss = S.unmet(d, st, h)
                if miss <= 0:
                    continue
                if need[d][st][h] > robots[st]:
                    reason_counts = {"robots_need": need[d][st][h] - robots[st]}
                else:
                    reason_counts = defaultdict(int)
                    for eid in S.emps:
                        r = _why(S, eid, d, st, h)
                        reason_counts[r] += 1
                    reason_counts = dict(reason_counts)
                gaps.append({"day": d, "station": st, "hour": h, "missing": miss, "reasons": reason_counts})
    merged = []
    for g in gaps:
        p = merged[-1] if merged else None
        if p and p["day"] == g["day"] and p["station"] == g["station"] and p["end"] == g["hour"] \
                and p["missing"] == g["missing"] and p["reasons"] == g["reasons"]:
            p["end"] += 1
        else:
            merged.append({**{k: g[k] for k in ("day", "station", "missing", "reasons")}, "start": g["hour"], "end": g["hour"] + 1})
    for m in merged:
        m["text"] = explain(m, len(S.emps))
    hours = {eid: S.week[eid] for eid in S.emps}
    return {"need_hours": need_h, "covered_hours": covered, "gaps": merged, "hours": hours,
            "cov": {f"{d}|{st}|{h}": S.cov[(d, st, h)] for d in range(7) for st in robots for h in range(OPEN_H, CLOSE_H)}}


def _why(S, eid, d, st, h):
    r = S.feasible(eid, d, st, h, h + 1)
    if r is None:
        # one hour would fit; a 2h shift around it would not
        return "short"
    if r == "robots":
        return "busy"
    return r


def explain(g, n_people):
    head = f"{DAYS[g['day']]} {hm(g['start'])}–{hm(g['end'])} {STATION_NAME[g['station']]}缺 {g['missing']} 人："
    if "robots_need" in g["reasons"]:
        return head + f"需求人数超过机器人台数 {g['reasons']['robots_need']} 人，请调整需求或增加机器人。"
    parts = []
    for k in REASON_ORDER:
        n = g["reasons"].get(k, 0)
        if n:
            parts.append(f"{n} 人{REASON_TEXT[k]}")
    return head + f"{n_people} 位伙伴中，" + "，".join(parts) + "。"
