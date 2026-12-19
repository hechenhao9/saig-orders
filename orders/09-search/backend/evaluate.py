"""#09 self-test.

A. COCO-CN (human-written Chinese captions, AIMClab-RUC, research use): every caption whose image is in our COCO
   val2017 shard is a query; the whole 2476-image shard is the gallery. Recall@1/5/10, full-frame Chinese-CLIP.
B. Duty-officer style on Pedestrian-1K (Simuletic, CC BY-NC 4.0; 996 synthetic CCTV images of 200 people with
   clothing/bag attributes): 40 Chinese sentences built from the attributes ("穿红色卫衣、黑色牛仔裤、背黑色双肩包的人"),
   answer = every image whose labelled attributes all match. Top-1 / Top-5 hit / Top-5 precision, with and without
   the structured conditions (CLIP only), and seconds per query.
python orders/09-search/backend/evaluate.py [A|B]
"""
import io
import json
import re
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))
from saig import cnclip  # noqa: E402

CN = ROOT / "datasets/eval/coco-cn/imageid.human-written-caption.txt"
OUT = HERE / "eval_results.json"


N_PEOPLE = int(os.environ.get("EVAL09_PEOPLE", 100))   # Pedestrian-1K people in the part-B gallery (5 views each)
N_COCO = int(os.environ.get("EVAL09_COCO", 1000))       # COCO images in the part-A gallery (COCO-CN 1k protocol)


def part_a() -> dict:
    import pyarrow.parquet as pq
    from PIL import Image
    cache = ROOT / "datasets/eval/coco-cn/emb_val0.npz"
    if cache.exists():
        d = np.load(cache)
        ids, E = d["ids"], d["E"]
    else:
        pf = pq.ParquetFile(ROOT / "datasets/eval/coco_val_0.parquet")
        ids, E = [], []
        for rg in range(pf.num_row_groups):
            rows = pf.read_row_group(rg, columns=["image_id", "image"]).to_pylist()
            rows = rows[:max(0, N_COCO - len(ids))]
            for k in range(0, len(rows), 16):
                ch = rows[k:k + 16]
                E.append(cnclip.embed_images([Image.open(io.BytesIO(r["image"]["bytes"])) for r in ch]))
                ids += [r["image_id"] for r in ch]
            print("embedded", len(ids), flush=True)
        ids, E = np.array(ids), np.concatenate(E)
        np.savez(cache, ids=ids, E=E)
    pos = {int(i): k for k, i in enumerate(ids)}
    Q = []
    for ln in CN.read_text("utf-8").splitlines():
        k, cap = ln.split("\t", 1)
        iid = int(k.split("_")[-1].split("#")[0])
        if iid in pos:
            Q.append((cap.strip(), pos[iid]))
    T = np.concatenate([cnclip.embed_texts([q for q, _ in Q[i:i + 64]]) for i in range(0, len(Q), 64)])
    S = T @ E.T
    rank = np.array([(S[i] > S[i, g]).sum() for i, (_, g) in enumerate(Q)])
    return {"name": "COCO-CN 人工中文描述检索（整图语义）", "gallery": int(len(ids)), "queries": len(Q),
            "R@1": round(float((rank < 1).mean()), 3), "R@5": round(float((rank < 5).mean()), 3),
            "R@10": round(float((rank < 10).mean()), 3),
            "note": "COCO-CN（Li et al. 2019）人工撰写中文描述；图库为 COCO val2017 中前 1000 张；仅整图语义，不含时间/颜色条件"}


TOPC = {"white": "白色", "forest green": "墨绿色", "bright red": "红色", "black": "黑色", "yellow": "黄色", "navy blue": "藏青色",
        "grey": "灰色"}
TOPT = {"knit sweater": "毛衣", "tank top": "背心", "hoodie": "卫衣", "t-shirt": "T恤", "puffer jacket": "羽绒服",
        "leather jacket": "皮夹克"}
BOTC = {"khaki": "卡其色", "dark grey": "深灰色", "black": "黑色", "blue": "蓝色", "white": "白色"}
BOTT = {"sweatpants": "运动裤", "leggings": "紧身裤", "denim jeans": "牛仔裤", "cargo pants": "工装裤", "formal trousers": "西裤",
        "shorts": "短裤"}
ACC = {"a brown leather handbag": "拿棕色手提包", "a black backpack": "背黑色双肩包", "a colorful umbrella": "拿彩色雨伞"}


FRESH_SEEDS = (7, 2026)


def make_queries(rows, n=40, seed=19):
    """Duty-officer sentences from Pedestrian-1K attributes; answer = every image whose attributes all match."""
    import random
    rnd = random.Random(seed)
    qs, seen = [], set()
    while len(qs) < n:
        a = rnd.choice(rows)["attributes"]
        use = rnd.choice([("top", "bottom"), ("top", "acc"), ("top", "bottom", "acc"), ("bottom", "acc"), ("top",)])
        if "acc" in use and a["accessory"] not in ACC:
            continue
        parts, keys = [], []
        if "top" in use:
            parts.append(f"穿{TOPC[a['top_color']]}{TOPT[a['top_type']]}")
            keys += [("top_color", a["top_color"]), ("top_type", a["top_type"])]
        if "bottom" in use:
            parts.append(f"{BOTC[a['bottom_color']]}{BOTT[a['bottom_type']]}")
            keys += [("bottom_color", a["bottom_color"]), ("bottom_type", a["bottom_type"])]
        if "acc" in use:
            parts.append(ACC[a["accessory"]])
            keys.append(("accessory", a["accessory"]))
        q = "、".join(parts) + "的人"
        if q in seen:
            continue
        seen.add(q)
        ans = [r["image"] for r in rows if all(r["attributes"].get(k) == v for k, v in keys)]
        loose = [(k, v) for k, v in keys if not k.endswith("_type")]  # colour + accessory only, garment cut ignored
        qs.append({"q": q, "answers": ans,
                   "answers_loose": [r["image"] for r in rows if all(r["attributes"].get(k) == v for k, v in loose)]})
    return qs


def part_b() -> dict:
    """Pedestrian-1K (Simuletic CC BY-NC, 996 synthetic CCTV images): 40 generated descriptions, answers by attributes."""
    import gallery
    d = ROOT / "datasets/eval/ped1k"
    rows = [json.loads(ln) for ln in (d / "metadata.jsonl").read_text("utf-8").splitlines() if ln.strip()]
    rows = [r for r in rows if (ROOT / "datasets/eval/ped1k" / r["image"]).exists()]
    rows = [r for r in rows if int(re.match(r"ped_(\d+)_", r["image"]).group(1)) <= N_PEOPLE]
    qs = make_queries(rows)
    tmp = ROOT / "datasets/eval/ped1k/_gallery09"  # kept: re-runs skip indexing (same images -> same sha)
    G = gallery.Gallery(tmp)
    day0 = datetime(2026, 12, 19, 8).timestamp()
    t0 = time.perf_counter()
    for k, r in enumerate(rows):
        from PIL import Image
        im = Image.open(d / r["image"]).convert("RGB")
        im.thumbnail((768, 768))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=90)
        G.add(b.getvalue(), r["image"], f"{k % 6 + 1}号摄像头", day0 + k * 40, "评测")
    index_s = time.perf_counter() - t0
    G.backfill_garments()  # no-op for pictures imported by this version
    name_of = {int(i): G.row(int(i))["name"] for i in G.ids}
    out = {}
    for mode in ("fused", "clip_only"):
        rows_out, hit1, hit5, hit5_loose, prec = [], 0, 0, 0, []
        for q in qs:
            t = time.perf_counter()
            r = G.search(q["q"], 5, use_parse=(mode == "fused"))
            dt = time.perf_counter() - t
            got = [name_of[x["id"]] for x in r["results"]]
            ok = set(q["answers"])
            hit1 += bool(got[:1] and got[0] in ok)
            hit5 += any(g in ok for g in got[:5])
            hit5_loose += any(g in set(q["answers_loose"]) for g in got[:5])
            prec.append(sum(g in ok for g in got[:5]) / 5)
            rows_out.append({"q": q["q"], "answers": len(ok), "top5_correct": sum(g in ok for g in got[:5]),
                             "conditions": r["conditions"], "s": round(dt, 2)})
        out[mode] = {"top1": f"{hit1}/{len(qs)}", "top5_hit": f"{hit5}/{len(qs)}",
                     "top5_hit_colour_only": f"{hit5_loose}/{len(qs)}", "top5_precision": round(float(np.mean(prec)), 3),
                     "query_s_max": max(x["s"] for x in rows_out), "rows": rows_out if mode == "fused" else None}
    # the rerank weight was chosen on the 40 sentences above, so two fresh sets (other random seeds) are reported too
    fresh = {}
    for seed in FRESH_SEEDS:
        qf = make_queries(rows, seed=seed)
        got = [[name_of[x["id"]] for x in G.search(q["q"], 5)["results"]] for q in qf]
        fresh[f"seed_{seed}"] = {"top1": f"{sum(g[0] in set(q['answers']) for g, q in zip(got, qf))}/{len(qf)}",
                                 "top5_hit": f"{sum(any(x in set(q['answers']) for x in g) for g, q in zip(got, qf))}/{len(qf)}"}
    out["fresh_queries"] = fresh
    return {"name": "值班式描述：Pedestrian-1K 合成 CCTV 图库（前 100 人、约 500 张），40 句按属性生成的中文描述，答案按标注属性自动判定",
            "gallery": len(rows), "queries": len(qs), "index_s_per_image": round(index_s / len(rows), 2), **out}


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "AB"
    res = json.loads(OUT.read_text("utf-8")) if OUT.exists() else {}
    res["generated"] = time.strftime("%Y-%m-%d %H:%M")
    res["hardware"] = "x86_64 CPU 4 线程，无 GPU"
    res["model"] = "Chinese-CLIP ViT-B/16（OFA-Sys，MIT）INT8 ONNX + YOLO11m（AGPL-3.0）"
    if "A" in which:
        res["coco_cn"] = part_a()
        print(json.dumps(res["coco_cn"], ensure_ascii=False))
    if "B" in which:
        res["duty"] = part_b()
        print(json.dumps({k: (v if k != "fused" else {a: b for a, b in v.items() if a != "rows"}) for k, v in res["duty"].items()}, ensure_ascii=False))
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
