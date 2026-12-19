"""#07 self-test.

B. Pedestrian-1K (Simuletic, CC BY-NC 4.0, synthetic high-angle CCTV): 200 people x up to 5 views; view k is
   treated as camera k. Order's own metric: query one person -> for every OTHER camera that saw them, is a correct
   image in that camera's top-3 (top-1)? Plus search time.
C. End to end on the demo gallery (samples/, 4 cameras A1-A4, 60 people walking routes + distractors): import every
   image through the real Store, query each person from their first sighting, check per-camera top-3 recall and that
   the automatic trajectory lists the cameras in the true time order.
Market-1501 and similar sets are real campus camera footage; the order forbids real surveillance images, so they are not used.
python orders/07-trace/backend/evaluate.py [B|C|BC] [--head 0.16]
"""
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
from saig import reid  # noqa: E402

OUT = HERE / "eval_results.json"
HEAD = float(sys.argv[sys.argv.index("--head") + 1]) if "--head" in sys.argv else reid.HEAD


def per_camera_recall(qe, qid, qcam, ge, gid, gcam, k=3, min_cams=1):
    """For each query: over the other cameras containing that person, share where a correct image is in top-k."""
    S = qe @ ge.T
    found, total, all_rate = 0, 0, []
    cams = np.unique(gcam)
    for i in range(len(qe)):
        hit = tot = 0
        for c in cams:
            if c == qcam[i]:
                continue
            m = gcam == c
            if not (gid[m] == qid[i]).any():
                continue
            order = np.argsort(-S[i, m])[:k]
            tot += 1
            hit += bool((gid[m][order] == qid[i]).any())
        if tot >= min_cams:
            found += hit
            total += tot
            all_rate.append(hit / tot)
    return found, total, float(np.mean(all_rate)) if all_rate else 0.0


def part_b() -> dict:
    d = ROOT / "datasets/eval/ped1k"
    rows = [json.loads(ln) for ln in (d / "metadata.jsonl").read_text("utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if (ROOT / "datasets/eval/ped1k" / r["image"]).exists()]
    import engine
    t0 = time.perf_counter()
    crops, pid, cam, ms = [], [], [], []
    for r in rows:
        m = re.match(r"ped_(\d+)_img(\d)\.png", r["image"])
        img = Image.open(d / r["image"]).convert("RGB")
        img.thumbnail((960, 960))
        t = time.perf_counter()
        ppl = [x for x in engine.detect(img) if x["kind"] == "人"]
        if not ppl:
            continue
        best = max(ppl, key=lambda x: (x["box"][2] - x["box"][0]) * (x["box"][3] - x["box"][1]))
        crops.append(img.crop([int(v) for v in best["box"]]))
        ms.append((time.perf_counter() - t) * 1000)
        pid.append(int(m.group(1)))
        cam.append(int(m.group(2)))
    E = reid.embed(crops, head=HEAD)
    index_s = time.perf_counter() - t0
    pid, cam = np.array(pid), np.array(cam)
    q = cam == 1
    t = time.perf_counter()
    f, tot, rate = per_camera_recall(E[q], pid[q], cam[q], E[~q], pid[~q], cam[~q], k=3)
    f1, tot1, _ = per_camera_recall(E[q], pid[q], cam[q], E[~q], pid[~q], cam[~q], k=1)
    q_ms = (time.perf_counter() - t) * 1000 / max(1, q.sum())
    return {"name": "Pedestrian-1K（合成高位 CCTV，200 人，每人最多 5 个视角=5 个机位）", "people": int(len(set(pid))),
            "images": int(len(pid)), "head_masked": HEAD, "per_camera_top1": f"{f1}/{tot1} = {f1 / tot1:.1%}",
            "per_camera_top3": f"{f}/{tot} = {f / tot:.1%}", "index_s_total": round(index_s, 1),
            "query_ms": round(q_ms, 1)}


def part_c() -> dict:
    import shutil
    import tempfile

    sys.path.insert(0, str(HERE))
    import store as st
    man = json.loads((HERE / "samples/gallery.json").read_text("utf-8"))
    import os
    keep = os.environ.get("EVAL07_DIR")  # optional: keep the index (e.g. to open it in the app afterwards)
    tmp = Path(keep) if keep else Path(tempfile.mkdtemp(prefix="trace07_"))
    S = st.Store(tmp)
    t0 = time.perf_counter()
    rec = {}
    for m in man:
        data = (HERE / "samples/gallery" / m["file"]).read_bytes()
        r = S.add(data, m["file"], m["camera"], 1797600000 + m["t"])
        rec[r["id"]] = m
    index_s = time.perf_counter() - t0
    people = {}
    for iid, m in rec.items():
        if m.get("person") is not None:
            people.setdefault(m["person"], []).append((m["t"], iid, m["camera"]))
    found = total = order_ok = n_traj = 0
    q_ms = []
    for pid, seen in people.items():
        seen.sort()
        if len(seen) < 2:
            continue
        _, qi, qcam = seen[0]
        tg = [t for t in S.T["人"]["id"][S.T["人"]["image"] == qi]]
        if not len(tg):
            continue
        # the largest person box in the query image = the person the officer clicks
        tid = max((int(t) for t in tg), key=lambda t: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(S.target(t)["box"]))
        tq = {**S.target(tid), "target": tid}
        t = time.perf_counter()
        r = S.search(tq, per_cam=3)
        q_ms.append((time.perf_counter() - t) * 1000)
        truth = {iid for _, iid, c in seen[1:]}
        for _, iid, cam in seen[1:]:
            total += 1
            found += any(x["image"] == iid for x in r["cameras"].get(cam, []))
        # trajectory over the correct hits only: are cameras in true time order?
        good = [x for x in r["trajectory"] if x.get("query") or x["image"] in truth]
        want = [c for _, _, c in seen]
        got = [x["camera"] for x in good]
        n_traj += 1
        order_ok += got == [c for c in want if c in got] and len(got) >= 2
    if not keep:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"name": "演示图库端到端（4 个机位，60 人按路线行走 + 干扰图，真实导入流程）", "images": len(man), "people": n_traj,
            "per_camera_top3": f"{found}/{total} = {found / max(1, total):.1%}",
            "trajectory_order_ok": f"{order_ok}/{n_traj}", "index_s_total": round(index_s, 1),
            "index_ms_per_image": round(index_s * 1000 / max(1, len(man))), "query_ms_mean": round(float(np.mean(q_ms)), 1)}


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "BC"
    res = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {}
    res["generated"] = time.strftime("%Y-%m-%d %H:%M")
    res["model"] = "优图 ReID 基线（OpenCV Zoo，Apache-2.0）FP16 ONNX；人头区域涂掉后再提取外观"
    key = "" if HEAD == reid.HEAD else f"_head{HEAD:.2f}"
    if "B" in which:
        sys.path.insert(0, str(HERE))
        res["ped1k" + key] = part_b()
        print(json.dumps(res["ped1k" + key], ensure_ascii=False))
    if "C" in which:
        res["demo_gallery" + key] = part_c()
        print(json.dumps(res["demo_gallery" + key], ensure_ascii=False))
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
