"""#26 self-evaluation: run the planning agent on 200 random venues and briefs, and check every result.

For each run: all venue checks (inside walls, column clearance, exits clear, no overlaps, heights, seats >= guests,
first row >= 2 m) must pass; the quote is re-read from its own Excel export by #27's checker and must show 0 errors;
the floor-plan image drawn from the venue must be read back to the same size, columns and doors.
Run:  python orders/26-event-plan/backend/evaluate.py      -> eval_results.json
"""
import json
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from fengniao import planner, quote_check, venue, xlsx  # noqa: E402

TYPES = ["开幕式", "新品发布会", "行业论坛", "公司年会晚宴"]
COLORS = ["科技蓝", "中国红配金色", "绿色", "紫色", "橙色", ""]


def random_venue(rnd):
    W = rnd.randrange(14000, 40001, 500)
    D = rnd.randrange(12000, 30001, 500)
    H = rnd.choice([3800, 4200, 4500, 5000, 6000])
    main_wall = rnd.choice("NESW")
    L = W if main_wall in "NS" else D
    doors = [{"wall": main_wall, "offset": rnd.randrange(3000, L - 3000, 100), "width": rnd.choice([1800, 2000, 2400, 3000]), "main": True, "name": "主入口"}]
    for w in rnd.sample([wl for wl in "NESW" if wl != main_wall], rnd.randint(0, 2)):  # one exit per other wall
        L2 = W if w in "NS" else D
        doors.append({"wall": w, "offset": rnd.randrange(2000, L2 - 2000, 100), "width": 1500, "name": "安全出口"})
    cols = []
    if rnd.random() < 0.6:
        nx, ny = rnd.randint(1, 3), rnd.randint(1, 2)
        s = rnd.choice([400, 500, 600, 800])
        for i in range(nx):
            for j in range(ny):
                cols.append({"x": round(W * (i + 1) / (nx + 1)), "y": round(D * (j + 1) / (ny + 1)), "w": s, "h": s})
    return {"name": "随机场地", "width": W, "depth": D, "height": H, "doors": doors, "columns": cols}


def main(n=200, seed=26):
    rnd = random.Random(seed)
    rows, t_all = [], []
    for k in range(n):
        v = random_venue(rnd)
        area = v["width"] * v["depth"] / 1e6
        typ = rnd.choice(TYPES)
        # guests the room can reasonably hold: ~0.9 m²/人 theatre, ~1.6 m²/人 banquet, using 45% of the floor
        cap = int(area * 0.45 / (1.6 if "晚宴" in typ else 0.9))
        guests = max(20, min(400, rnd.randint(20, max(21, cap))))
        brief_text = f"{rnd.randint(1, 12)}月{rnd.randint(1, 28)}日办{typ}，{guests}人，{rnd.choice(COLORS)}，预算{rnd.randint(2, 20)}万"
        t0 = time.perf_counter()
        b = planner.parse_brief(brief_text)
        plan = planner.make_plan(v, b)
        ms = (time.perf_counter() - t0) * 1000
        t_all.append(ms)
        proj = {"venue": v, "brief": b, **plan}
        _, res = quote_check.run(xlsx.quote_xlsx(proj), "q.xlsx", quote_check.points_from_project(proj))
        q_err = res["counts"]["error"]
        try:
            det = venue.detect_plan(venue.png_bytes(venue.draw_plan(v)), v["width"])["venue"]
        except ValueError:
            det = {"width": 0, "depth": 0, "columns": [], "doors": []}
        det_ok = (abs(det["width"] - v["width"]) <= 100 and abs(det["depth"] - v["depth"]) <= 100
                  and len(det["columns"]) == len(v["columns"]) and len(det["doors"]) == len(v["doors"]))
        failed = [c["name"] for c in plan["checks"] if not c["ok"]]
        rows.append({"i": k, "room": f"{v['width'] / 1000:g}x{v['depth'] / 1000:g}m", "doors": len(v["doors"]), "columns": len(v["columns"]),
                     "type": b["type_name"], "guests": guests, "seats": plan["stats"]["seats"], "points": len(plan["points"]),
                     "checks_failed": failed, "warnings": plan["warnings"], "quote_errors": q_err, "plan_read_back": det_ok, "ms": round(ms, 1)})
    ok = [r for r in rows if not r["checks_failed"]]
    out = {
        "runs": n, "all_checks_pass": len(ok), "all_checks_pass_rate": round(len(ok) / n, 3),
        "fail_by_check": {}, "quote_zero_errors": sum(r["quote_errors"] == 0 for r in rows),
        "plan_image_read_back": sum(r["plan_read_back"] for r in rows),
        "ms_mean": round(sum(t_all) / n, 1), "ms_max": round(max(t_all), 1), "rows": rows,
    }
    for r in rows:
        for c in r["checks_failed"]:
            out["fail_by_check"][c] = out["fail_by_check"].get(c, 0) + 1
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print({k: v for k, v in out.items() if k != "rows"})
    return out


if __name__ == "__main__":
    main()
