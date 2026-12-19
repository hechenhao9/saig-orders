"""SQLite persistence (data/34/shifts.db) + demo seed + the domain operations the API calls."""
from __future__ import annotations

import hashlib
import json
import os
import random
import secrets
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from . import data, payroll, solver
from .data import ACCOMMODATIONS, MODULE_BY_ID, MODULES, SAFETY, STATION_NAME, STATIONS

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_DB = ROOT / "data" / "34" / "shifts.db"
MANAGER_PIN = "8888"
DEMO_PIN = "1234"

SCHEMA = """
CREATE TABLE IF NOT EXISTS employees(id INTEGER PRIMARY KEY, name TEXT, pin_hash TEXT, wage_cents INTEGER,
  max_week INTEGER, max_day INTEGER, avail TEXT, prefer TEXT, acc TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS stations(id TEXT PRIMARY KEY, name TEXT, robots INTEGER, module TEXT);
CREATE TABLE IF NOT EXISTS demand(day INTEGER, station TEXT, hour INTEGER, need INTEGER, PRIMARY KEY(day, station, hour));
CREATE TABLE IF NOT EXISTS training(id INTEGER PRIMARY KEY, emp INTEGER, module TEXT, started_at TEXT, finished_at TEXT,
  score INTEGER, total INTEGER, passed INTEGER);
CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY, week TEXT, emp INTEGER, day INTEGER, station TEXT,
  start_h INTEGER, end_h INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS punches(id INTEGER PRIMARY KEY, emp INTEGER, ts TEXT, kind TEXT, created_by TEXT,
  created_at TEXT, deleted INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, punch_id INTEGER, emp INTEGER, action TEXT, old TEXT, new TEXT,
  by TEXT, at TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS approvals(emp INTEGER, day TEXT, by TEXT, at TEXT, note TEXT, PRIMARY KEY(emp, day));
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, role TEXT, emp INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


def now() -> datetime:
    v = os.environ.get("SAIG34_NOW")
    return datetime.strptime(v, "%Y-%m-%d %H:%M") if v else datetime.now().replace(microsecond=0)


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def pin_hash(pin: str, salt: str = "saig34") -> str:
    return hashlib.sha256(f"{salt}:{pin}".encode()).hexdigest()


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or os.environ.get("SAIG34_DB") or DEFAULT_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        if not self.q1("SELECT 1 FROM employees LIMIT 1"):
            self.seed()

    # ---------------------------------------------------------------- helpers
    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def q1(self, sql, args=()):
        r = self.q(sql, args)
        return r[0] if r else None

    def x(self, sql, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur.lastrowid

    # ---------------------------------------------------------------- seed
    def seed(self):
        rng = random.Random(34)
        today = now()
        for s in STATIONS:
            self.x("INSERT INTO stations VALUES(?,?,?,?)", (s["id"], s["name"], s["robots"], s["module"]))
        need = data.default_demand()
        with self.lock:
            self.db.executemany("INSERT INTO demand VALUES(?,?,?,?)",
                                [(d, st, h, n) for d, row in need.items() for st, hs in row.items() for h, n in hs.items()])
            self.db.commit()
        this_week = monday(today.date())
        prev_week = this_week - timedelta(days=7)
        long_ago = datetime.combine(prev_week - timedelta(days=30), datetime.min.time())
        for i, (name, wage, mw, md, av, trained, prefer, acc) in enumerate(data.EMPLOYEES, 1):
            self.x("INSERT INTO employees(id,name,pin_hash,wage_cents,max_week,max_day,avail,prefer,acc) VALUES(?,?,?,?,?,?,?,?,?)",
                   (i, name, pin_hash(DEMO_PIN), wage, mw, md, json.dumps({str(d): av[d] for d in range(7)}),
                    json.dumps(prefer), json.dumps(acc)))
            pending = data.PENDING_TRAINING.get(name, [])
            mods = [SAFETY] + [STATIONS[[s["id"] for s in STATIONS].index(st)]["module"] for st in trained if st not in pending]
            for j, m in enumerate(mods):
                # two people finished a module during last week's pay period, so training pay shows up
                recent = (i in (3, 4, 9) and j == len(mods) - 1)
                st = (datetime.combine(prev_week + timedelta(days=1), datetime.min.time()) + timedelta(hours=7, minutes=10 * i)) if recent \
                    else long_ago + timedelta(days=i % 9, hours=9 + j)
                mins = MODULE_BY_ID[m]["minutes"] + (rng.randint(-6, 8))
                self.x("INSERT INTO training(emp,module,started_at,finished_at,score,total,passed) VALUES(?,?,?,?,?,?,1)",
                       (i, m, fmt(st), fmt(st + timedelta(minutes=mins)), 3, 3))
        for wk in (prev_week, this_week, this_week + timedelta(days=7)):
            self.auto_schedule(wk.isoformat())
        self._seed_punches(rng, prev_week, today)
        self.x("INSERT OR REPLACE INTO meta VALUES('seeded_at', ?)", (fmt(today),))

    def _seed_punches(self, rng, prev_week, today):
        weeks = [prev_week.isoformat(), (prev_week + timedelta(days=7)).isoformat()]
        shifts = [s for w in weeks for s in self.shifts(w)]
        by_day = {}
        for s in shifts:
            by_day.setdefault((s["emp"], s["date"]), []).append(s)
        n = 0
        for (eid, d), lst in sorted(by_day.items()):
            day0 = datetime.strptime(d, "%Y-%m-%d")
            first = min(x["start_h"] for x in lst)
            last = max(x["end_h"] for x in lst)
            if day0 + timedelta(hours=last) > today - timedelta(hours=1):
                continue
            n += 1
            if n == 17:          # one scheduled shift with no punches -> shows as “未打卡” for the manager
                continue
            r = rng.random()
            st = day0 + timedelta(hours=first, minutes=rng.randint(-4, 2), seconds=rng.randint(0, 59))
            en = day0 + timedelta(hours=last, minutes=rng.randint(0, 3), seconds=rng.randint(0, 59))
            if r < 0.10:
                st = day0 + timedelta(hours=first, minutes=rng.randint(6, 14), seconds=rng.randint(0, 59))
            elif r < 0.15:
                en = day0 + timedelta(hours=last, minutes=-rng.randint(10, 20))
            elif r < 0.21:
                en = day0 + timedelta(hours=last, minutes=rng.randint(20, 40))
                if r < 0.18:
                    self.x("INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?)",
                           (eid, d, "店长", fmt(en + timedelta(hours=1)), "晚高峰顾客多，留下帮忙收尾"))
            self.add_punch(eid, st, "start", "本人")
            runs = solver.runs_of({h for x in lst for h in range(x["start_h"], x["end_h"])})
            for a, b in zip(runs, runs[1:]):  # split shift: break for the gap
                self.add_punch(eid, day0 + timedelta(hours=a[1], minutes=rng.randint(0, 2)), "break_start", "本人")
                self.add_punch(eid, day0 + timedelta(hours=b[0], minutes=-rng.randint(0, 2)), "break_end", "本人")
            if last - first >= 3 and len(runs) == 1:
                bs = day0 + timedelta(hours=first + (last - first) // 2, minutes=rng.randint(0, 20))
                self.add_punch(eid, bs, "break_start", "本人")
                self.add_punch(eid, bs + timedelta(minutes=rng.randint(10, 15), seconds=rng.randint(0, 59)), "break_end", "本人")
            pid = self.add_punch(eid, en, "end", "本人")
            if n == 5:   # a corrected punch with an audit trail
                wrong = en + timedelta(hours=2, minutes=17)
                self.x("UPDATE punches SET ts=? WHERE id=?", (fmt(wrong), pid))
                self.correct_punch(pid, fmt(en), "店长", "本人反馈网络中断，结束上岗晚打了 2 小时，按机器人操控日志更正")

    # ---------------------------------------------------------------- employees
    def employees(self, with_private=True):
        rows = self.q("SELECT * FROM employees WHERE active=1 ORDER BY id")
        quals = self.qualifications()
        out = []
        for r in rows:
            acc = json.loads(r["acc"])
            e = {"id": r["id"], "name": r["name"], "wage_cents": r["wage_cents"], "max_week": r["max_week"],
                 "max_day": r["max_day"], "avail": {int(k): v for k, v in json.loads(r["avail"]).items()},
                 "prefer": json.loads(r["prefer"]), "acc": acc,
                 "max_cont": 2 if "short_block" in acc else 4, "rest": 2 if "long_rest" in acc else 1,
                 "qualified": sorted(quals.get(r["id"], set()))}
            out.append(e)
        return out

    def employee(self, eid):
        return next((e for e in self.employees() if e["id"] == eid), None)

    def solver_emps(self):
        return [{**e, "qualified": set(e["qualified"])} for e in self.employees()]

    def update_employee(self, eid, body):
        e = self.employee(eid)
        if not e:
            raise KeyError(eid)
        errs = []
        wage = int(body.get("wage_cents", e["wage_cents"]))
        mw = int(body.get("max_week", e["max_week"]))
        md = int(body.get("max_day", e["max_day"]))
        if not (1000 <= wage <= 20000):
            errs.append("时薪需在 10.00–200.00 元之间")
        if not (0 <= mw <= 44):
            errs.append("每周上限需在 0–44 小时之间")
        if not (0 <= md <= 8):
            errs.append("每天上限需在 0–8 小时之间")
        avail = body.get("avail", e["avail"])
        clean = {}
        for d in range(7):
            spans = avail.get(str(d), avail.get(d, [])) or []
            spans = sorted([int(a), int(b)] for a, b in spans)
            for a, b in spans:
                if not (data.OPEN_H <= a < b <= data.CLOSE_H):
                    errs.append(f"{data.DAYS[d]} 时段 {a}:00–{b}:00 需在营业时间 08:00–20:00 内")
            for x, y in zip(spans, spans[1:]):
                if y[0] < x[1]:
                    errs.append(f"{data.DAYS[d]} 时段有重叠")
            clean[str(d)] = solver.runs_of({h for a, b in spans for h in range(a, b)})
        acc = [a for a in body.get("acc", e["acc"]) if a in ACCOMMODATIONS]
        prefer = [p for p in body.get("prefer", e["prefer"]) if p in STATION_NAME]
        name = (body.get("name") or e["name"]).strip()[:20]
        if errs:
            raise ValueError("；".join(errs))
        self.x("UPDATE employees SET name=?,wage_cents=?,max_week=?,max_day=?,avail=?,prefer=?,acc=? WHERE id=?",
               (name, wage, mw, md, json.dumps(clean), json.dumps(prefer), json.dumps(acc), eid))
        return self.employee(eid)

    def set_prefs(self, eid, prefs):
        e = self.employee(eid)
        acc = [a for a in e["acc"] if a not in ("voice", "large", "contrast")]
        acc += [k for k in ("voice", "large", "contrast") if prefs.get(k)]
        self.x("UPDATE employees SET acc=? WHERE id=?", (json.dumps(acc), eid))

    # ---------------------------------------------------------------- training
    def qualifications(self):
        rows = self.q("SELECT emp, module FROM training WHERE passed=1")
        done = {}
        for r in rows:
            done.setdefault(r["emp"], set()).add(r["module"])
        out = {}
        for eid, mods in done.items():
            if SAFETY in mods:
                out[eid] = {s["id"] for s in STATIONS if s["module"] in mods}
        return out

    def training_records(self, eid=None):
        sql = "SELECT * FROM training" + (" WHERE emp=?" if eid else "") + " ORDER BY COALESCE(finished_at, started_at)"
        return self.q(sql, (eid,) if eid else ())

    def training_start(self, eid, mid):
        if mid not in MODULE_BY_ID:
            raise KeyError(mid)
        ts = now()
        tid = self.x("INSERT INTO training(emp,module,started_at,passed) VALUES(?,?,?,0)", (eid, mid, fmt(ts)))
        return {"id": tid, "started_at": fmt(ts)}

    def training_submit(self, eid, mid, answers, tid=None):
        m = MODULE_BY_ID[mid]
        score = sum(1 for i, q in enumerate(m["quiz"]) if i < len(answers) and answers[i] == q["answer"])
        passed = score == len(m["quiz"])
        ts = now()
        row = self.q1("SELECT * FROM training WHERE id=? AND emp=? AND module=?", (tid, eid, mid)) if tid else None
        if row is None:
            row = self.q1("SELECT * FROM training WHERE emp=? AND module=? AND finished_at IS NULL ORDER BY id DESC", (eid, mid))
        if row is None:
            tid = self.x("INSERT INTO training(emp,module,started_at,passed) VALUES(?,?,?,0)", (eid, mid, fmt(ts)))
        else:
            tid = row["id"]
        self.x("UPDATE training SET finished_at=?, score=?, total=?, passed=? WHERE id=?", (fmt(ts), score, len(m["quiz"]), int(passed), tid))
        wrong = [i for i, q in enumerate(m["quiz"]) if i >= len(answers) or answers[i] != q["answer"]]
        return {"score": score, "total": len(m["quiz"]), "passed": passed, "finished_at": fmt(ts), "wrong": wrong,
                "qualified": sorted(self.qualifications().get(eid, set()))}

    # ---------------------------------------------------------------- demand / stations
    def robots(self):
        return {r["id"]: r["robots"] for r in self.q("SELECT * FROM stations")}

    def need(self):
        need = {d: {s["id"]: {h: 0 for h in range(data.OPEN_H, data.CLOSE_H)} for s in STATIONS} for d in range(7)}
        for r in self.q("SELECT * FROM demand"):
            need[r["day"]][r["station"]][r["hour"]] = r["need"]
        return need

    def set_demand(self, need, robots=None):
        if robots:
            for st, n in robots.items():
                if st in STATION_NAME and 0 <= int(n) <= 10:
                    self.x("UPDATE stations SET robots=? WHERE id=?", (int(n), st))
        rows = []
        for d, row in need.items():
            for st, hs in row.items():
                for h, n in hs.items():
                    if st in STATION_NAME and 0 <= int(d) < 7 and data.OPEN_H <= int(h) < data.CLOSE_H:
                        rows.append((int(d), st, int(h), max(0, min(10, int(n)))))
        with self.lock:
            self.db.executemany("INSERT OR REPLACE INTO demand VALUES(?,?,?,?)", rows)
            self.db.commit()

    # ---------------------------------------------------------------- schedule
    def shifts(self, week, eid=None):
        sql = "SELECT * FROM shifts WHERE week=?" + (" AND emp=?" if eid else "") + " ORDER BY day, start_h, emp"
        rows = self.q(sql, (week, eid) if eid else (week,))
        names = {e["id"]: e["name"] for e in self.employees()}
        w0 = date.fromisoformat(week)
        for r in rows:
            r["date"] = (w0 + timedelta(days=r["day"])).isoformat()
            r["station_name"] = STATION_NAME[r["station"]]
            r["name"] = names.get(r["emp"], "?")
        return rows

    @staticmethod
    def _plain(rows):
        return [{"emp": r["emp"], "day": r["day"], "station": r["station"], "start": r["start_h"], "end": r["end_h"],
                 "source": r.get("source", "auto"), "id": r.get("id")} for r in rows]

    def auto_schedule(self, week, keep_manual=True):
        fixed = [s for s in self._plain(self.shifts(week)) if s["source"] == "manual"] if keep_manual else []
        res = solver.solve(self.solver_emps(), self.need(), self.robots(), fixed=fixed)
        with self.lock:
            self.db.execute("DELETE FROM shifts WHERE week=?", (week,))
            self.db.executemany("INSERT INTO shifts(week,emp,day,station,start_h,end_h,source) VALUES(?,?,?,?,?,?,?)",
                                [(week, s["emp"], s["day"], s["station"], s["start"], s["end"], s.get("source", "auto")) for s in res["shifts"]])
            self.db.commit()
        return res

    def schedule_report(self, week):
        emps = self.solver_emps()
        rows = self.shifts(week)
        plain = self._plain(rows)
        robots = self.robots()
        need = self.need()
        viol, hours_checked = solver.check(plain, emps, robots)
        cov = solver.coverage(plain, emps, need, robots)
        ratios = [cov["hours"][e["id"]] / e["max_week"] for e in emps if e["max_week"]]
        mean = sum(ratios) / len(ratios)
        std = (sum((r - mean) ** 2 for r in ratios) / len(ratios)) ** 0.5
        pref_hits = sum(r["end_h"] - r["start_h"] for r in rows if r["station"] in next(e for e in emps if e["id"] == r["emp"])["prefer"])
        total_h = sum(r["end_h"] - r["start_h"] for r in rows)
        return {"week": week, "shifts": rows, "violations": [{k: v for k, v in x.items() if k != "shift"} for x in viol],
                "hours_checked": hours_checked, "coverage": cov,
                "stats": {"shift_count": len(rows), "assigned_hours": total_h, "need_hours": cov["need_hours"],
                          "covered_hours": cov["covered_hours"], "coverage_pct": round(100 * cov["covered_hours"] / max(1, cov["need_hours"]), 1),
                          "load_mean_pct": round(100 * mean, 1), "load_std_pct": round(100 * std, 1),
                          "load_min_pct": round(100 * min(ratios), 1), "load_max_pct": round(100 * max(ratios), 1),
                          "pref_pct": round(100 * pref_hits / max(1, total_h), 1), "gaps": len(cov["gaps"])},
                "robots": robots}

    def check_shift(self, week, sh, exclude_id=None):
        rows = [r for r in self._plain(self.shifts(week)) if r["id"] != exclude_id]
        cand = {"emp": int(sh["emp"]), "day": int(sh["day"]), "station": sh["station"], "start": int(sh["start"]), "end": int(sh["end"])}
        viol, _ = solver.check(rows + [cand], self.solver_emps(), self.robots())
        return [v["msg"] for v in viol if v.get("emp") in (cand["emp"], None) and (v.get("day") in (cand["day"], None))]

    def save_shift(self, week, sh, sid=None):
        problems = self.check_shift(week, sh, exclude_id=sid)
        if problems:
            raise ValueError("；".join(problems))
        vals = (int(sh["emp"]), int(sh["day"]), sh["station"], int(sh["start"]), int(sh["end"]))
        if sid:
            self.x("UPDATE shifts SET emp=?,day=?,station=?,start_h=?,end_h=?,source='manual' WHERE id=? AND week=?", vals + (sid, week))
            return sid
        return self.x("INSERT INTO shifts(week,emp,day,station,start_h,end_h,source) VALUES(?,?,?,?,?,?,'manual')", (week,) + vals)

    def delete_shift(self, sid):
        self.x("DELETE FROM shifts WHERE id=?", (sid,))

    def candidates_for(self, week, sid):
        """For the manual-adjust dialog: every person and whether they could take shift `sid` (with reason)."""
        rows = self.shifts(week)
        sh = next((r for r in rows if r["id"] == sid), None)
        if not sh:
            raise KeyError(sid)
        out = []
        for e in self.employees():
            probs = self.check_shift(week, {"emp": e["id"], "day": sh["day"], "station": sh["station"], "start": sh["start_h"], "end": sh["end_h"]}, exclude_id=sid)
            out.append({"id": e["id"], "name": e["name"], "ok": not probs, "why": probs[0] if probs else ""})
        return out

    # ---------------------------------------------------------------- punches
    def add_punch(self, eid, ts: datetime, kind, by):
        return self.x("INSERT INTO punches(emp,ts,kind,created_by,created_at) VALUES(?,?,?,?,?)", (eid, fmt(ts), kind, by, fmt(now())))

    def punches(self, eid, start: date, end: date):
        rows = self.q("SELECT * FROM punches WHERE emp=? AND deleted=0 AND ts>=? AND ts<? ORDER BY ts, id",
                      (eid, start.isoformat(), (end + timedelta(days=1)).isoformat()))
        for r in rows:
            r["dt"] = payroll.parse_ts(r["ts"])
        return rows

    def duty_state(self, eid):
        t = now()
        rows = self.punches(eid, t.date() - timedelta(days=1), t.date())
        sess, _ = payroll.build_sessions([{"id": r["id"], "ts": r["dt"], "kind": r["kind"]} for r in rows])
        cur = sess[-1] if sess and sess[-1]["end"] is None else None
        if not cur:
            return {"state": "off", "since": None, "worked_sec": 0}
        on_break = bool(cur["breaks"] and cur["breaks"][-1][1] is None)
        brk = sum(((e or t) - s).total_seconds() for s, e in cur["breaks"])
        return {"state": "break" if on_break else "on", "since": fmt(cur["start"]),
                "break_since": fmt(cur["breaks"][-1][0]) if on_break else None,
                "worked_sec": int((t - cur["start"]).total_seconds() - brk), "break_sec": int(brk)}

    def punch(self, eid, action):
        st = self.duty_state(eid)["state"]
        allowed = {"start": ("off", "start"), "break": ("on", "break_start"), "resume": ("break", "break_end"),
                   "end": (("on", "break"), "end")}
        if action not in allowed:
            raise ValueError("未知操作")
        need, kind = allowed[action]
        if st not in (need if isinstance(need, tuple) else (need,)):
            msg = {"off": "现在还没有开始上岗", "on": "现在正在上岗", "break": "现在正在休息"}[st]
            raise ValueError(msg)
        t = now()
        self.add_punch(eid, t, kind, "本人")
        return {"kind": kind, "ts": fmt(t), "state": self.duty_state(eid), "hint": self._shift_hint(eid, t, kind)}

    def _shift_hint(self, eid, t, kind):
        wins = self.windows(eid, t.date())
        if not wins:
            return "今天没有排班，这次上岗记为排班外时长，需店长确认后计薪。" if kind == "start" else ""
        first, last = min(w[0] for w in wins), max(w[1] for w in wins)
        if kind == "start":
            diff = int((t - first).total_seconds() // 60)
            if diff < -payroll.LATE_GRACE_MIN:
                return f"比排班早 {-diff} 分钟，计薪从 {first:%H:%M} 开始。"
            if diff > payroll.LATE_GRACE_MIN:
                return f"比排班晚 {diff} 分钟，按实际时间计薪。"
            return f"今天排班 {first:%H:%M}–{last:%H:%M}，准时。"
        if kind == "end":
            diff = int((t - last).total_seconds() // 60)
            if diff > 0:
                return f"超过排班结束 {diff} 分钟，排班外时长需店长确认。"
            if diff < -payroll.LATE_GRACE_MIN:
                return f"比排班结束早 {-diff} 分钟。"
        return ""

    def windows(self, eid, d: date):
        wk = monday(d).isoformat()
        rows = [r for r in self.shifts(wk, eid) if r["date"] == d.isoformat()]
        base = datetime.combine(d, datetime.min.time())
        return [(base + timedelta(hours=r["start_h"]), base + timedelta(hours=r["end_h"])) for r in rows]

    def correct_punch(self, pid, new_ts, by, reason):
        p = self.q1("SELECT * FROM punches WHERE id=?", (pid,))
        if not p:
            raise KeyError(pid)
        if not reason or len(reason.strip()) < 2:
            raise ValueError("请填写更正原因")
        payroll.parse_ts(new_ts)
        self.x("UPDATE punches SET ts=? WHERE id=?", (new_ts, pid))
        self.x("INSERT INTO audit(punch_id,emp,action,old,new,by,at,reason) VALUES(?,?,?,?,?,?,?,?)",
               (pid, p["emp"], "更正时间", p["ts"], new_ts, by, fmt(now()), reason.strip()))

    def add_manual_punch(self, eid, ts, kind, by, reason):
        if kind not in payroll.KIND_NAME:
            raise ValueError("未知打卡类型")
        if not reason or len(reason.strip()) < 2:
            raise ValueError("请填写补录原因")
        pid = self.add_punch(eid, payroll.parse_ts(ts), kind, by)
        self.x("INSERT INTO audit(punch_id,emp,action,old,new,by,at,reason) VALUES(?,?,?,?,?,?,?,?)",
               (pid, eid, "补录" + payroll.KIND_NAME[kind], "", ts, by, fmt(now()), reason.strip()))
        return pid

    def delete_punch(self, pid, by, reason):
        p = self.q1("SELECT * FROM punches WHERE id=?", (pid,))
        if not p:
            raise KeyError(pid)
        if not reason or len(reason.strip()) < 2:
            raise ValueError("请填写作废原因")
        self.x("UPDATE punches SET deleted=1 WHERE id=?", (pid,))
        self.x("INSERT INTO audit(punch_id,emp,action,old,new,by,at,reason) VALUES(?,?,?,?,?,?,?,?)",
               (pid, p["emp"], "作废", p["ts"], "", by, fmt(now()), reason.strip()))

    def audit(self, eid=None):
        return self.q("SELECT * FROM audit" + (" WHERE emp=?" if eid else "") + " ORDER BY id DESC", (eid,) if eid else ())

    def approve(self, eid, day, ok, by, note=""):
        if ok:
            self.x("INSERT OR REPLACE INTO approvals VALUES(?,?,?,?,?)", (eid, day, by, fmt(now()), note))
        else:
            self.x("DELETE FROM approvals WHERE emp=? AND day=?", (eid, day))
        self.x("INSERT INTO audit(punch_id,emp,action,old,new,by,at,reason) VALUES(?,?,?,?,?,?,?,?)",
               (None, eid, "确认排班外时长" if ok else "撤销确认", "", day, by, fmt(now()), note or ("确认" if ok else "撤销")))

    # ---------------------------------------------------------------- settlement
    def settlement(self, eid, start: date, end: date):
        e = self.employee(eid)
        rows = self.punches(eid, start, end)
        sess, anomalies = payroll.build_sessions([{"id": r["id"], "ts": r["dt"], "kind": r["kind"]} for r in rows])
        approved = {r["day"] for r in self.q("SELECT day FROM approvals WHERE emp=?", (eid,))}
        pays = []
        for s in sess:
            d = s["start"].date()
            sp = payroll.session_pay(s, self.windows(eid, d), d.isoformat() in approved)
            sp["punch_ids"] = s["punch_ids"]
            sp["breaks"] = [(fmt(a), fmt(b) if b else None) for a, b in s["breaks"]]
            pays.append(sp)
        trn = []
        for t in self.training_records(eid):
            if t["passed"] and t["finished_at"] and start.isoformat() <= t["finished_at"][:10] <= end.isoformat():
                first_pass = self.q1("SELECT id FROM training WHERE emp=? AND module=? AND passed=1 ORDER BY finished_at, id", (eid, t["module"]))
                if first_pass["id"] != t["id"]:
                    continue
                used = int((payroll.parse_ts(t["finished_at"]) - payroll.parse_ts(t["started_at"])).total_seconds() // 60)
                cap = MODULE_BY_ID[t["module"]]["minutes"]
                trn.append({"module": t["module"], "title": MODULE_BY_ID[t["module"]]["title"], "used_min": used,
                            "cap_min": cap, "paid_min": max(0, min(used, cap)), "finished_at": t["finished_at"]})
        tot = payroll.settle(e["wage_cents"], pays, trn)
        # scheduled shifts without any punch that day
        punched_days = {p["date"] for p in pays}
        missing = []
        wk = monday(start)
        while wk <= end:
            for r in self.shifts(wk.isoformat(), eid):
                if start.isoformat() <= r["date"] <= end.isoformat() and r["date"] not in punched_days \
                        and datetime.fromisoformat(r["date"]) + timedelta(hours=r["end_h"]) < now():
                    missing.append(f"{r['date']} {r['start_h']:02d}:00–{r['end_h']:02d}:00 {r['station_name']} 未打卡")
            wk += timedelta(days=7)
        sched_min = 0
        wk = monday(start)
        while wk <= end:
            sched_min += sum((r["end_h"] - r["start_h"]) * 60 for r in self.shifts(wk.isoformat(), eid) if start.isoformat() <= r["date"] <= end.isoformat())
            wk += timedelta(days=7)
        flags = [f for p in pays for f in p["flags"]]
        return {"emp": eid, "name": e["name"], "wage_cents": e["wage_cents"], "wage": payroll.yuan(e["wage_cents"]),
                "start": start.isoformat(), "end": end.isoformat(), "scheduled_min": sched_min,
                "sessions": [{**{k: v for k, v in p.items() if k not in ("start", "end", "windows")},
                              "start": fmt(p["start"]), "end": fmt(p["end"]) if p["end"] else None,
                              "windows": [f"{a:%H:%M}–{b:%H:%M}" for a, b in p["windows"]]} for p in pays],
                "training": trn, "anomalies": [a["msg"] for a in anomalies], "missing": missing,
                "late_count": sum(1 for f in flags if f.startswith("迟到")),
                "early_leave_count": sum(1 for f in flags if f.startswith("早退")),
                **tot}

    def settlement_all(self, start: date, end: date):
        rows = [self.settlement(e["id"], start, end) for e in self.employees()]
        total = sum(r["amount_cents"] for r in rows)
        return {"start": start.isoformat(), "end": end.isoformat(), "rows": rows, "total_cents": total,
                "total": payroll.yuan(total), "rules": payroll.__doc__.strip().splitlines()[3:]}

    # ---------------------------------------------------------------- auth
    def login(self, who, pin):
        if who == "manager":
            if pin != MANAGER_PIN:
                return None
            role, eid = "manager", None
        else:
            r = self.q1("SELECT * FROM employees WHERE id=? AND active=1", (int(who),))
            if not r or r["pin_hash"] != pin_hash(str(pin)):
                return None
            role, eid = "employee", r["id"]
        tok = secrets.token_urlsafe(18)
        self.x("INSERT INTO sessions VALUES(?,?,?,?)", (tok, role, eid, fmt(now())))
        return {"token": tok, "role": role, "emp": eid}

    def session(self, tok):
        return self.q1("SELECT * FROM sessions WHERE token=?", (tok or "",))
