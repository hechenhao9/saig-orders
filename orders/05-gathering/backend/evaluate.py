"""Self-test for #05 异常聚集识别. Writes eval_results.json.

1-hour synthetic replay (one still every 10 s = 360 stills, Friday 16:00–17:00) built from COCO val2017
person crops with exact ground truth (see replay.py): 突增 / 围聚 events that must alarm, and
pass-through crowds, short stops, a slow tour group, a waiting group in the whitelist zone and a
gathering + surge inside the whitelist period that must NOT alarm.

The detector runs once per still (timed); the rule logic is then scored on the cached boxes for:
  main      the default settings with the whitelist zone + periods  (headline numbers)
  no_white  the same with every whitelist removed (shows the whitelist is what keeps those quiet)
  sweep     dwell / min_people variants (false alarms vs recall trade-off)
  seeds     two more independently generated hours (robustness)
Usage: python orders/05-gathering/backend/evaluate.py [--quick]   (--quick: main seed only)
"""
import json
import platform
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

import engine  # noqa: E402
import replay  # noqa: E402

CACHE = Path("/tmp/saig05_cache")


def detections(seed: int):
    frames, gt = replay.build_timeline(seed=seed, minutes=60, step_s=10)
    CACHE.mkdir(exist_ok=True)
    p = CACHE / f"dets_{seed}.json"
    if "--cached" in sys.argv and p.exists():
        log = json.loads(p.read_text())
    else:
        log = replay.run_detections(frames)
        p.write_text(json.dumps(log))
    return frames, gt, log


def count_err(log):
    """Detected head count vs pasted people (occlusion makes the detector undercount crowds)."""
    errs = [abs(len(f["dets"]) - f["truth_n"]) / max(1, f["truth_n"]) for f in log]
    return round(100 * statistics.mean(errs), 1)


def slim(s: dict) -> dict:
    return {k: v for k, v in s.items() if k != "alert_list"}


def main():
    from saig import vision
    from PIL import Image

    vision.detect(Image.new("RGB", (1280, 720)), classes=[0])  # warm-up
    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "hardware": f"{platform.machine()} CPU，{__import__('os').cpu_count()} 线程，无 GPU",
           "model": f"{engine.DEFAULT_CFG['model']} @960, conf {engine.DEFAULT_CFG['conf']}",
           "replay": {"minutes": 60, "step_s": 10, "stills": 360, "start": "2026-12-18（周五）16:00",
                      "whitelist_zone": "公交站候车区", "whitelist_periods": replay.PERIODS, "holidays": replay.HOLIDAYS}}
    keys = ("eps_m", "min_people", "dwell_s", "surge_add", "surge_ratio", "slope_min", "recent_s", "base_s", "confirm", "cooldown_s")
    out["defaults"] = {k: engine.DEFAULT_CFG[k] for k in keys}
    frames, gt, log = detections(7)
    ms = [f["ms"] for f in log]
    main_s = replay.score(log, gt, replay.CFG)
    out["main"] = main_s
    out["timing"] = {"detector_ms_mean": round(statistics.mean(ms)), "detector_ms_max": round(max(ms)),
                     "detector_ms_p95": round(sorted(ms)[int(0.95 * len(ms))])}
    out["count_error_pct"] = count_err(log)
    out["gt_events"] = [{"kind": e["kind"], "start_clock": time.strftime("%H:%M:%S", time.localtime(replay.T0 + e["start"])),
                         "dur_s": e["dur"], "people": e["n"], "should_alarm": e["expect"], "why_not": e["why"]} for e in gt]
    out["distractors"] = "8 组路过人群（6–9 人结伴走过）、1 个慢速游览团（0.35 m/s）、3 次约 40 秒的短暂停留、3 名慢速闲逛者、7→12 人缓慢变化的背景人流"
    out["no_white"] = slim(replay.score(log, gt, {"zones": [], "periods": [], "holidays": []}))
    out["sweep"] = []
    for dwell in (60, 90, 180):
        for mp in (5, 6, 8):
            s = replay.score(log, gt, {**replay.CFG, "dwell_s": dwell, "min_people": mp})
            out["sweep"].append({"dwell_s": dwell, "min_people": mp, "围聚召回": s["围聚"]["recall_pct"],
                                 "突增召回": s["人数突增"]["recall_pct"], "误报每小时": s["false_alarms_per_hour"]})
    # time the full per-still path (detector + rules + drawing) on a few stills
    st = engine.GatherState(replay.CFG)
    full = []
    for fr in frames[100:130]:
        img = replay.render_frame(fr["agents"])
        t = time.perf_counter()
        st.step(img, replay.T0 + fr["t"])
        full.append((time.perf_counter() - t) * 1000)
    out["timing"]["full_step_ms_mean"] = round(statistics.mean(full))
    out["timing"]["full_step_ms_max"] = round(max(full))
    print("main", json.dumps(slim(main_s), ensure_ascii=False))
    if "--quick" not in sys.argv:
        out["seeds"] = []
        for seed in (11, 23):
            _f, g2, l2 = detections(seed)
            s = replay.score(l2, g2, replay.CFG)
            out["seeds"].append({"seed": seed, **slim(s)})
            print("seed", seed, json.dumps(slim(s), ensure_ascii=False))
        allr = [out["main"]] + out["seeds"]
        tot = lambda k, f: sum(r[k][f] for r in allr)  # noqa: E731
        out["three_hours"] = {"hours": 3, "false_alarms": sum(r["false_alarms"] for r in allr),
                              "false_alarms_per_hour": round(sum(r["false_alarms"] for r in allr) / 3, 2),
                              "surge_recall": f"{tot('人数突增', 'detected')}/{tot('人数突增', 'events')}",
                              "gather_recall": f"{tot('围聚', 'detected')}/{tot('围聚', 'events')}",
                              "whitelist_alarmed": sum(w["alarmed"] for r in allr for w in r["whitelist"]),
                              "whitelist_events": sum(len(r["whitelist"]) for r in allr)}
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("main", "seeds", "gt_events")}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
