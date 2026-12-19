"""#10 unified alert board: cameras on an offline schematic map, stats, review state machine and daily reports.

Everything reads the one local ledger (common/saig/db.py) that #01–#09 write into, so a running order app's
prompts show up here live. Nothing leaves the machine.
"""
from __future__ import annotations

import csv
import io
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from saig import db

ORDERS = {
    "01": "大客流", "02": "非机动车/禁行区", "03": "跌倒倒地", "04": "打架斗殴", "05": "人群聚集",
    "06": "管制刀具", "07": "跨摄像头溯源", "08": "遮面/超大包裹", "09": "一句话查图", "EXT": "外部接入/人工登记",
}
# Allowed review transitions. 待复核 -> 确认/误报; 确认 -> 已处置; 确认/误报 can be sent back (退回) with a reason.
TRANSITIONS = {
    "待复核": {"确认", "误报"},
    "确认": {"已处置", "待复核"},
    "误报": {"待复核"},
    "已处置": set(),
}
NEED_NOTE = {"已处置", "待复核"}  # disposal record / reason for sending back must be written down

# Fictional schematic of a riverside district (not real camera positions). x,y in a 1000x640 SVG.
DEFAULT_CAMERAS = [
    ("江滩一号门", "沿江大道·江滩入口", 742, 170, "01,05"),
    ("江滩亲水平台", "江滩公园中段", 820, 300, "01,03,05"),
    ("步行街北口", "步行街北端", 470, 150, "01,05,09"),
    ("步行街中段", "步行街中段", 500, 300, "02,04,06,09"),
    ("地铁站B口", "地铁站出入口", 300, 260, "01,06,08"),
    ("黎黄陂路口", "老街历史街区", 610, 420, "01,02,07"),
    ("广场东侧", "市民广场", 360, 470, "03,04,05"),
    ("社区南门", "老旧小区南门", 180, 520, "03,07,08"),
    ("轮渡码头", "轮渡候船厅", 900, 470, "01,06,07"),
    ("学校东路", "中学东侧路口", 220, 120, "02,07"),
]


def ensure_cameras() -> None:
    c = db.conn()
    have = {r["name"] for r in c.execute("SELECT name FROM cameras")}
    for name, loc, x, y, orders in DEFAULT_CAMERAS:
        if name not in have:
            c.execute("INSERT INTO cameras(name,location,x,y,orders) VALUES(?,?,?,?,?)", (name, loc, x, y, orders))
    c.commit()


def cameras() -> list[dict]:
    return [dict(r) for r in db.conn().execute("SELECT * FROM cameras ORDER BY rowid")]


def place_unknown_cameras(alerts: list[dict]) -> None:
    """An order app may report a camera name the board has not seen: park it in the map's free strip."""
    known = {c["name"] for c in cameras()}
    new = sorted({a["camera"] for a in alerts if a["camera"] and a["camera"] not in known})
    if not new:
        return
    c = db.conn()
    n = c.execute("SELECT COUNT(*) FROM cameras WHERE location='未标定点位'").fetchone()[0]
    for i, name in enumerate(new):
        k = n + i
        c.execute("INSERT OR IGNORE INTO cameras(name,location,x,y,orders) VALUES(?,?,?,?,?)",
                  (name, "未标定点位", 60 + (k % 8) * 110, 610, ""))
    c.commit()


def move_camera(name: str, x: float, y: float, location: str | None = None) -> None:
    c = db.conn()
    if location is not None:
        c.execute("UPDATE cameras SET x=?, y=?, location=? WHERE name=?", (x, y, location, name))
    else:
        c.execute("UPDATE cameras SET x=?, y=? WHERE name=?", (x, y, name))
    c.commit()


def act(alert_id: int, to: str, note: str, actor: str, device: str = "") -> dict:
    a = db.get_alert(alert_id)
    if not a:
        raise KeyError(alert_id)
    if to not in TRANSITIONS.get(a["status"], set()):
        raise ValueError(f"当前状态“{a['status']}”不能直接改为“{to}”")
    note = (note or "").strip()
    if to in NEED_NOTE and not note:
        raise ValueError("已处置需填写处置记录；退回需填写原因" if to == "已处置" else "退回需填写原因")
    if not (actor or "").strip():
        raise ValueError("请填写值班员姓名或工号")
    return db.review(alert_id, to, note, actor.strip()[:20], device)


def day_range(day: str | None) -> tuple[float, float, str]:
    d = datetime.strptime(day, "%Y-%m-%d") if day else datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return d.timestamp(), (d + timedelta(days=1)).timestamp(), d.strftime("%Y-%m-%d")


def fmt(ts: float | None, f: str = "%m-%d %H:%M:%S") -> str:
    return datetime.fromtimestamp(ts).strftime(f) if ts else ""


def report(day: str | None = None) -> dict:
    """Daily duty report for one calendar day: counts, review progress, false-positive rate, disposals, backlog."""
    t0, t1, label = day_range(day)
    rows = [a for a in db.list_alerts(100000, since=t0) if a["ts"] < t1]
    c = db.conn()
    live = {a["id"] for a in db.list_alerts(1000000)}  # demo rows that were cleared keep their log but leave the report
    acts = [dict(r) for r in c.execute("SELECT * FROM audit WHERE ts>=? AND ts<? AND action!='生成提示' ORDER BY ts",
                                       (t0, t1)) if r["alert_id"] in live]
    by_status = Counter(a["status"] for a in rows)
    by_order = defaultdict(Counter)
    by_cam = Counter()
    hourly = [0] * 24
    for a in rows:
        by_order[a["order_no"]][a["status"]] += 1
        by_order[a["order_no"]]["总数"] += 1
        by_cam[a["camera"]] += 1
        hourly[datetime.fromtimestamp(a["ts"]).hour] += 1
    # first review latency per alert
    first = {}
    for r in acts:
        if r["action"] == "复核" and r["alert_id"] not in first:
            first[r["alert_id"]] = r["ts"]
    lat = [first[a["id"]] - a["ts"] for a in rows if a["id"] in first and first[a["id"]] >= a["ts"]]
    reviewed = sum(by_status[s] for s in ("确认", "误报", "已处置"))
    orders = []
    for k in sorted(by_order):
        o = by_order[k]
        judged = o["确认"] + o["误报"] + o["已处置"]
        orders.append({"order": k, "name": ORDERS.get(k, k), "total": o["总数"], "pending": o["待复核"],
                       "confirmed": o["确认"] + o["已处置"], "false": o["误报"], "disposed": o["已处置"],
                       "false_rate": round(o["误报"] / judged, 3) if judged else None})
    disposals = [{"id": r["alert_id"], "time": fmt(r["ts"], "%H:%M"), "actor": r["actor"], "note": r["note"]}
                 for r in acts if r["action"] == "处置"]
    for d in disposals:
        a = db.get_alert(d["id"])
        d["title"], d["camera"], d["order"] = (a["title"], a["camera"], a["order_no"]) if a else ("", "", "")
    backlog = sorted([a for a in rows if a["status"] == "待复核"], key=lambda a: (-a["level"], a["ts"]))
    peak = max(range(24), key=lambda h: hourly[h]) if rows else None
    summary = []
    if rows:
        summary.append(f"{label} 共收到提示 {len(rows)} 条，已复核 {reviewed} 条（{reviewed * 100 // len(rows)}%），"
                       f"待复核 {by_status['待复核']} 条。")
        summary.append(f"确认 {by_status['确认'] + by_status['已处置']} 条，其中已处置 {by_status['已处置']} 条；"
                       f"误报 {by_status['误报']} 条。")
        if peak is not None:
            summary.append(f"提示最集中的时段是 {peak:02d}:00–{peak + 1:02d}:00（{hourly[peak]} 条），"
                           f"最多的点位是“{by_cam.most_common(1)[0][0]}”（{by_cam.most_common(1)[0][1]} 条）。")
        if lat:
            summary.append(f"从提示到首次复核的中位时长 {statistics.median(lat) / 60:.1f} 分钟。")
        hi_false = [o for o in orders if o["false_rate"] is not None and o["false_rate"] >= 0.3 and o["total"] >= 3]
        if hi_false:
            summary.append("误报偏高、建议调参或复查点位：" + "、".join(f"#{o['order']} {o['name']}" for o in hi_false) + "。")
        if backlog:
            summary.append(f"交班时仍有 {len(backlog)} 条待复核，请下一班优先处理高等级提示。")
    else:
        summary.append(f"{label} 没有收到提示。")
    return {"date": label, "generated": fmt(time.time(), "%Y-%m-%d %H:%M:%S"), "total": len(rows),
            "by_status": {s: by_status[s] for s in db.STATUSES}, "orders": orders,
            "cameras": [{"camera": k, "n": v} for k, v in by_cam.most_common()], "hourly": hourly,
            "median_review_min": round(statistics.median(lat) / 60, 1) if lat else None,
            "reviewed": reviewed, "actions": len(acts), "disposals": disposals,
            "backlog": [{"id": a["id"], "time": fmt(a["ts"], "%H:%M"), "order": a["order_no"], "camera": a["camera"],
                         "level": a["level"], "title": a["title"]} for a in backlog[:30]],
            "summary": summary, "demo": sum(a["demo"] for a in rows),
            "audit": db.verify_audit()}


def report_csv(day: str | None = None) -> str:
    t0, t1, label = day_range(day)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["编号", "时间", "题号", "类型", "摄像头", "等级", "内容", "状态", "复核人", "复核时间", "处置/备注", "演示数据"])
    for a in sorted((a for a in db.list_alerts(100000, since=t0) if a["ts"] < t1), key=lambda a: a["ts"]):
        w.writerow([a["id"], fmt(a["ts"], "%Y-%m-%d %H:%M:%S"), "#" + a["order_no"], a["kind"], a["camera"], a["level"],
                    a["title"], a["status"], a["reviewer"], fmt(a["reviewed_ts"], "%Y-%m-%d %H:%M:%S"), a["note"],
                    "是" if a["demo"] else ""])
    return "\ufeff" + buf.getvalue()


def report_md(day: str | None = None) -> str:
    r = report(day)
    L = [f"# 值班日报 {r['date']}", "", f"生成时间 {r['generated']}　·　辅助提示均经人工复核，系统不自动定性、不自动处置", ""]
    L += ["## 概况", ""] + [f"- {s}" for s in r["summary"]] + [""]
    L += ["## 分题统计", "", "| 题号 | 类型 | 总数 | 待复核 | 确认 | 已处置 | 误报 | 误报率 |", "|---|---|---|---|---|---|---|---|"]
    for o in r["orders"]:
        fr = "—" if o["false_rate"] is None else f"{o['false_rate'] * 100:.0f}%"
        L.append(f"| #{o['order']} | {o['name']} | {o['total']} | {o['pending']} | {o['confirmed']} | {o['disposed']} | "
                 f"{o['false']} | {fr} |")
    L += ["", "## 处置记录", ""]
    L += [f"- {d['time']} #{d['order']} {d['camera']}：{d['title']} —— {d['actor']}：{d['note']}" for d in r["disposals"]] or ["- 无"]
    L += ["", "## 交班待复核", ""]
    L += [f"- [{b['level']}级] {b['time']} #{b['order']} {b['camera']}：{b['title']}" for b in r["backlog"]] or ["- 无"]
    au = r["audit"]
    L += ["", f"记录完整性校验：{'通过' if au['ok'] else '未通过，第 ' + str(au.get('broken_at')) + ' 条起被改动'}（共 {au['rows']} 条操作记录）"]
    if r["demo"]:
        L.append(f"\n注：其中 {r['demo']} 条为演示数据。")
    return "\n".join(L) + "\n"


def report_xlsx(day: str | None = None) -> bytes:
    """Excel workbook: 概况 / 分题统计 / 明细 / 处置记录 sheets."""
    import openpyxl
    from openpyxl.styles import Font
    r = report(day)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "概况"
    ws.append([f"值班日报 {r['date']}"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([f"生成时间 {r['generated']}；辅助提示均经人工复核"])
    for s in r["summary"]:
        ws.append([s])
    ws.column_dimensions["A"].width = 90
    w2 = wb.create_sheet("分题统计")
    w2.append(["题号", "类型", "总数", "待复核", "确认", "已处置", "误报", "误报率"])
    for o in r["orders"]:
        w2.append(["#" + o["order"], o["name"], o["total"], o["pending"], o["confirmed"], o["disposed"], o["false"],
                   None if o["false_rate"] is None else round(o["false_rate"], 3)])
    w3 = wb.create_sheet("明细")
    import csv as _csv
    for row in _csv.reader(io.StringIO(report_csv(day).lstrip("\ufeff"))):
        w3.append(row)
    w4 = wb.create_sheet("处置记录")
    w4.append(["时间", "题号", "点位", "提示", "处置人", "处置记录"])
    for d in r["disposals"]:
        w4.append([d["time"], "#" + d["order"], d["camera"], d["title"], d["actor"], d["note"]])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()
