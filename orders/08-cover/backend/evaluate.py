"""#08 self-test on samples/manifest.json: leave-one-out.

The probes are few-shot, so every sample picture is judged by probes trained on all the *other* pictures
(leave-one-out); the shipped cover_model.json (trained on all of them) is only used for the persistence and speed parts.
Recall: a 全脸遮挡 / 超大件包裹 image counts as found when that kind is raised for some person.
False positives: an image of normal dress (汉服、cosplay、帽子口罩、墨镜、头盔、普通背包/行李箱、COCO 戴帽子/墨镜/头盔的真实照片、
Pedestrian-1K 行人) counts as a false positive when *any* kind is raised.
Persistence: each positive image is fed as two frames 5 s apart (second frame shifted) -> must be confirmed; the same
image 45 s apart, and a different person's image 5 s later, must stay candidates.
python orders/08-cover/backend/evaluate.py  (after train_probe.py)
"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
import engine  # noqa: E402
import probe  # noqa: E402
import train_probe  # noqa: E402

POS = (engine.KIND_COVER, engine.KIND_BIG)


def main():
    man = json.loads((HERE / "samples/manifest.json").read_text("utf-8"))["images"]
    engine.warmup()
    per = defaultdict(lambda: [0, 0])
    found = npos = fp = nneg = 0
    ms, res = [], {}
    curve = defaultdict(lambda: [0, 0, 0, 0])  # thr -> found, npos, fp, nneg
    feats = train_probe.sample_features(man)
    rows = train_probe.rows(feats)
    for k, x in enumerate(man):
        r = engine.decide(feats[k], model=probe.train(rows, leave_out=k))
        res[x["file"]] = r
        kinds = {k for p in r["people"] for k in p["kinds"]}
        if x["truth"] in POS:
            ok = x["truth"] in kinds
            found += ok
            npos += 1
            per[x["truth"]][0] += ok
            per[x["truth"]][1] += 1
        else:
            bad = bool(kinds)
            fp += bad
            nneg += 1
            per[x["truth"]][0] += bad
            per[x["truth"]][1] += 1
        for t in (0.4, 0.5, 0.6, 0.7):
            def raised(kind):
                key = "cover_p" if kind == engine.KIND_COVER else "big_p"
                return any(p[key] >= t for p in r["people"])
            c = curve[t]
            if x["truth"] in POS:
                c[0] += raised(x["truth"])
                c[1] += 1
            else:
                c[2] += raised(engine.KIND_COVER) or raised(engine.KIND_BIG)
                c[3] += 1
    # persistence
    ok2 = n2 = stay = nstay = 0
    pos_files = [x for x in man if x["truth"] in POS]
    for k, x in enumerate(pos_files):
        img = Image.open(HERE / "samples" / x["file"]).convert("RGB")
        r1 = engine.analyze(img)
        ms.append(r1["ms"])
        cand = [p for p in r1["people"] if x["truth"] in p["kinds"]]
        if not cand:
            continue
        prev = [{"ts": 0.0, "kind": x["truth"], "hist": p["hist"]} for p in cand]
        dx = int(img.width * 0.02)
        r2 = engine.analyze(img.crop((dx, 0, img.width, img.height)).resize(img.size))
        p2 = [p for p in r2["people"] if x["truth"] in p["kinds"]]
        n2 += 1
        ok2 += any(engine.match_previous(p, x["truth"], 5.0, prev) for p in p2)
        nstay += 1  # 45 s later = not "持续" within the window
        stay += not any(engine.match_previous(p, x["truth"], 45.0, prev) for p in p2)
        other = pos_files[(k + 1) % len(pos_files)]
        if other["file"] != x["file"] and other["truth"] == x["truth"]:
            ro = engine.decide(feats[man.index(other)])
            po = [p for p in ro["people"] if x["truth"] in p["kinds"]]
            if po:
                nstay += 1
                stay += not any(engine.match_previous(p, x["truth"], 5.0, prev) for p in po)
    out = {
        "generated": time.strftime("%Y-%m-%d %H:%M"), "hardware": "x86_64 CPU 4 线程，无 GPU", "cfg": engine.DEFAULT_CFG,
        "pipeline": "YOLO11s-pose 人与头部 → 中文 CLIP 头部/全身/整图向量 → 两个小样本线性探针（留一法评测）→ 连续两帧 + 衣着颜色确认",
        "data": "SD-Turbo 生成测试图（每张标“AI生成”）；COCO val2017 戴帽子/墨镜/头盔真实照片；Pedestrian-1K 合成 CCTV 行人",
        "summary": {"recall": f"{found}/{npos} = {found / max(1, npos):.1%}", "fp": f"{fp}/{nneg} = {fp / max(1, nneg):.1%}"},
        "per_label": {k: f"{a}/{b}" + ("（识别）" if k in POS else "（误报）") for k, (a, b) in per.items()},
        "curve": [{"threshold": t, "recall": f"{c[0]}/{c[1]}", "fp": f"{c[2]}/{c[3]}"} for t, c in sorted(curve.items())],
        "persistence": f"相隔 5 秒的第二帧确认 {ok2}/{n2}；相隔 45 秒或换了一个人仍为候选 {stay}/{nstay}",
        "speed_images": len(ms), "speed_ms": round(float(np.mean(ms))), "speed_ms_max": round(float(np.max(ms))),
        "note": "留一法：每张图都由没见过它的探针判定；样本只有几十张且正样本均为 AI 生成图，与真实现场有差距，见 README 已知局限",
    }
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
