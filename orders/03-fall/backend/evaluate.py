"""#03 evaluation (python orders/03-fall/backend/evaluate.py; data: python tools/get_eval_data.py fall).

1) Still images, person level, threshold from engine.DEFAULT_CFG:
   - blind: DeZan val split (fall / sit / walk) and the 111-image Simuletic CCTV sample — never used in training;
   - COCO sit/squat/bend hard negatives (hand-labelled, 76 people): 5-fold cross-validation, because the
     shipped model also learns from them.
2) Timelines (one still per second, 25 s): each of 30 Simuletic lying people is pasted into a synthetic
   camera from t=6 s -> seconds until the alert; each DeZan val sitting / walking person stays in view for
   the whole 25 s -> must never alert.
"""
import json
import platform
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
from saig import synth  # noqa: E402

import engine  # noqa: E402
import train  # noqa: E402

E = train.E


def stills():
    X, rows = train.load_cache()
    th = engine.DEFAULT_CFG["threshold"]
    m = engine.model()
    P = np.array([m.prob(x) if r["detected"] else 0.0 for x, r in zip(X, rows)])
    out = {}
    for s in ("dezan_val", "simuletic"):
        idx = [i for i, r in enumerate(rows) if r["set"] == s]
        pos = [i for i in idx if rows[i]["label"] == "fall"]
        neg = [i for i in idx if rows[i]["label"] != "fall"]
        out[s] = {"fallen": len(pos), "caught": int(sum(P[i] >= th for i in pos)),
                  "not_fallen": len(neg), "false_alarms": int(sum(P[i] >= th for i in neg)),
                  "missed": [rows[i]["file"] for i in pos if P[i] < th]}
    sets = list(out.values())
    out["blind_recall_pct"] = round(100 * sum(v["caught"] for v in sets) / sum(v["fallen"] for v in sets), 1)
    out["blind_false_alarm_pct"] = round(100 * sum(v["false_alarms"] for v in sets) /
                                         max(1, sum(v["not_fallen"] for v in sets)), 1)
    # hard negatives: 5-fold CV (train on DeZan train + 4/5 of them, test on the rest)
    tr = [i for i, r in enumerate(rows) if r["set"] == "dezan_train" and r["detected"]]
    hn_all = [i for i, r in enumerate(rows) if r["set"] == "coco_hardneg"]
    hn = [i for i in hn_all if rows[i]["detected"]]
    perm = list(np.random.default_rng(0).permutation(hn))
    folds = [perm[k::5] for k in range(5)]
    fp, by = 0, {}
    for k in range(5):
        tri = tr + [i for j in range(5) if j != k for i in folds[j]]
        mk = train.fit(X[tri], [rows[i]["label"] == "fall" for i in tri])
        for i in folds[k]:
            hit = mk.prob(X[i]) >= th
            fp += hit
            by.setdefault(rows[i]["label"], [0, 0])
            by[rows[i]["label"]][0] += int(hit)
            by[rows[i]["label"]][1] += 1
    m0 = train.fit(X[tr], [rows[i]["label"] == "fall" for i in tr])
    out["hard_negatives_cv"] = {"people": len(hn_all), "false_alarms": int(fp),
                                "false_alarm_pct": round(100 * fp / len(hn_all), 1),
                                "by_kind": {k: f"{a}/{b}" for k, (a, b) in by.items()},
                                "without_hard_negative_training": int(sum(m0.prob(X[i]) >= th for i in hn))}
    return out


def crop_of(path: Path, lab: Path, cls: str | None, h: int):
    img = Image.open(path).convert("RGB")
    W, H = img.size
    for ln in lab.read_text().splitlines():
        v = ln.split()
        if v and (cls is None or v[0] == cls):
            cx, cy, w, hh = map(float, v[1:5])
            c = img.crop((int((cx - w / 2) * W), int((cy - hh / 2) * H), int((cx + w / 2) * W), int((cy + hh / 2) * H)))
            s = h / max(c.width, c.height) if cls == "0" else h / c.height
            return c.resize((max(1, int(c.width * s)), max(1, int(c.height * s)))), v[0]
    return None, None


def timeline(person: Image.Image, appear: int, seconds: int = 25, seed: int = 5):
    bg = synth.background(seed)
    for t in range(seconds):
        im = bg.copy()
        if t >= appear:
            im.paste(person, (640 - person.width // 2, 660 - person.height))
        yield im, t


def timelines(n_pos: int = 30):
    hold = engine.DEFAULT_CFG["hold_s"]
    lat, missed, ms = [], 0, []
    sim = sorted((E / "simuletic/images").glob("*.png"))[:n_pos]
    for p in sim:
        c, _ = crop_of(p, E / "simuletic/labels" / (p.stem + ".txt"), "0", 300)
        w = engine.Watch({})
        hit = None
        for im, t in timeline(c, 6):
            r = w.step(im, t)
            ms.append(r["ms"])
            if r["alerts"] and hit is None:
                hit = t
        if hit is None:
            missed += 1
        else:
            lat.append(hit - 6)
    false_alerts, negs = 0, 0
    for lab in sorted((E / "dezan/fall_dataset/labels/val").glob("not*.txt")):
        img = E / "dezan/fall_dataset/images/val" / (lab.stem + ".jpg")
        if not img.exists():
            continue
        c, k = crop_of(img, lab, None, 260)
        if c is None or k == "0":
            continue
        negs += 1
        w = engine.Watch({})
        false_alerts += any(w.step(im, t)["alerts"] for im, t in timeline(c, 0))
    return {"hold_s": hold, "fall_sequences": len(sim), "alerted": len(lat), "missed": missed,
            "seconds_to_alert_max": max(lat) if lat else None, "seconds_to_alert_mean": round(statistics.mean(lat), 1) if lat else None,
            "sit_walk_sequences_25s": negs, "false_alerts": false_alerts,
            "ms_mean": round(statistics.mean(ms)), "ms_max": round(max(ms))}


if __name__ == "__main__":
    engine.warmup()
    out = {"generated": time.strftime("%Y-%m-%d %H:%M"), "hardware": f"{platform.machine()} CPU，无 GPU",
           "threshold": engine.DEFAULT_CFG["threshold"]}
    out["stills"] = stills()
    print("stills", json.dumps(out["stills"], ensure_ascii=False))
    out["timelines"] = timelines()
    print("timelines", json.dumps(out["timelines"], ensure_ascii=False))
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
