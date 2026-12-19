"""#28 evidence: how well the photo check tells "装好了" from "不符", on a synthetic photo set.

Photos are synthetic (程序合成): each design draft of the two demo projects is perspective-warped into a real
COCO photo as background, with random tilt (±25°), size, perspective, lighting, colour cast, blur, noise and
JPEG compression. Cases per design:
  positive   the right design                      -> expect 一致
  wrong      another point's design at this point  -> expect 装错物料 (and the right name)
  color      the right design with hue shifted      -> expect 颜色不符 (any mismatch counts as caught)
  blank      nothing installed (background only)    -> expect 画面不符
  blurry     the right design, badly out of focus   -> expect 请重拍 (一致 also counts: it was still verified)
Run: python orders/28-site-checkin/backend/evaluate.py  [--n 6]   -> eval_results.json
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))

from fengniao import art, site_check, store  # noqa: E402

BG = sorted((ROOT / "datasets" / "coco128" / "images" / "train2017").glob("*.jpg"))


def designs(pid: str) -> dict:
    p = store.load(pid)
    out = {}
    for it in art.print_items(p):
        if not it["points"]:
            continue  # badges / table cards have no point on the floor
        out[site_check.design_label(it)] = {"path": store.art_file(pid, it["item_no"], 1200), "item": it}
    return out


def background(rnd: random.Random) -> np.ndarray:
    im = cv2.imread(str(rnd.choice(BG)))
    return cv2.resize(im, (1280, 960), interpolation=cv2.INTER_LINEAR)


def hue_shift(img: np.ndarray, deg: int) -> np.ndarray:
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hsv[..., 0] = (hsv[..., 0].astype(int) + deg // 2) % 180
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def compose(design: np.ndarray | None, rnd: random.Random, blur: float | None = None) -> np.ndarray:
    bg = background(rnd).astype(np.float32)
    H, W = bg.shape[:2]
    if design is not None:
        h, w = design.shape[:2]
        frac = rnd.uniform(0.4, 0.75)
        s = frac * min(W / w, H / h)
        tw, th = w * s, h * s
        cx, cy = W / 2 + rnd.uniform(-0.12, 0.12) * W, H / 2 + rnd.uniform(-0.1, 0.1) * H
        a = np.radians(rnd.uniform(-25, 25))
        R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
        base = np.array([[-tw / 2, -th / 2], [tw / 2, -th / 2], [tw / 2, th / 2], [-tw / 2, th / 2]])
        jit = np.array([[rnd.uniform(-0.08, 0.08) * tw, rnd.uniform(-0.08, 0.08) * th] for _ in range(4)])
        dst = (base + jit) @ R.T + [cx, cy]
        M = cv2.getPerspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]), np.float32(dst))
        warped = cv2.warpPerspective(design, M, (W, H)).astype(np.float32)
        mask = cv2.warpPerspective(np.ones((h, w), np.float32), M, (W, H))[..., None]
        bg = bg * (1 - mask) + warped * mask
    # lighting: gamma, brightness gradient, colour cast
    gamma = rnd.uniform(0.75, 1.35)
    bg = 255 * (bg / 255) ** gamma
    grad = np.linspace(rnd.uniform(0.75, 1.0), rnd.uniform(1.0, 1.2), W, dtype=np.float32)[None, :, None]
    bg = bg * grad * np.array([rnd.uniform(0.9, 1.1) for _ in range(3)], np.float32)
    img = np.clip(bg, 0, 255).astype(np.uint8)
    sigma = blur if blur is not None else rnd.uniform(0, 1.2)
    if sigma > 0.1:
        img = cv2.GaussianBlur(img, (0, 0), sigma)
    img = np.clip(img.astype(np.float32) + np.random.default_rng(rnd.randint(0, 10**6)).normal(0, rnd.uniform(2, 7), img.shape), 0, 255).astype(np.uint8)
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, rnd.randint(60, 90)])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


def run(n: int = 6, seed: int = 28) -> dict:
    rnd = random.Random(seed)
    store.ensure_samples()
    cases = []
    for pid in ("demo-saig-hall", "demo-riverside-hall"):
        ds = designs(pid)
        refs = {k: v["path"] for k, v in ds.items()}
        labels = list(ds)
        for label in labels:
            own_img = cv2.imread(str(ds[label]["path"]))
            for i in range(n):
                other = rnd.choice([x for x in labels if x != label])
                specs = [("positive", own_img, None, site_check.OK), ("wrong", cv2.imread(str(ds[other]["path"])), None, site_check.WRONG),
                         ("color", hue_shift(own_img, rnd.choice([90, 120, 150, 180])), None, site_check.COLOR_BAD),
                         ("blank", None, None, site_check.CONTENT_BAD)]
                if i % 2 == 0:
                    specs.append(("blurry", own_img, rnd.uniform(5, 8), site_check.RETAKE))
                for kind, img, blur, expect in specs:
                    photo = compose(img, rnd, blur)
                    t = time.perf_counter()
                    r = site_check.check_photo(photo, (label, refs[label]), refs)
                    ms = (time.perf_counter() - t) * 1000
                    cases.append({"project": pid, "design": label, "case": kind, "other": other if kind == "wrong" else "",
                                  "expect": expect, "verdict": r["verdict"], "named": r.get("other", {}).get("label", ""),
                                  "inliers": r.get("own", {}).get("inliers"), "color_diff": r.get("compare", {}).get("color_diff"),
                                  "structure": r.get("compare", {}).get("structure"), "sharp": r["quality"]["sharpness"], "ms": round(ms)})
    return summarize(cases)


def summarize(cases: list[dict]) -> dict:
    def sel(k):
        return [c for c in cases if c["case"] == k]

    mism = site_check.MISMATCH
    pos, wrong, color, blank, blurry = sel("positive"), sel("wrong"), sel("color"), sel("blank"), sel("blurry")
    neg = wrong + color + blank
    res = {
        "photos": len(cases),
        "positive_ok_rate": round(sum(c["verdict"] == site_check.OK for c in pos) / len(pos), 3),
        "false_alarm_rate": round(sum(c["verdict"] in mism for c in pos) / len(pos), 3),
        "positive_retake_rate": round(sum(c["verdict"] == site_check.RETAKE for c in pos) / len(pos), 3),
        "mismatch_caught_rate": round(sum(c["verdict"] in mism for c in neg) / len(neg), 3),
        "wrong_caught_rate": round(sum(c["verdict"] in mism for c in wrong) / len(wrong), 3),
        "wrong_named_rate": round(sum(c["verdict"] == site_check.WRONG and c["named"] == c["other"] for c in wrong) / len(wrong), 3),
        "mismatch_passed_as_ok_rate": round(sum(c["verdict"] == site_check.OK for c in neg) / len(neg), 3),
        "mismatch_retake_rate": round(sum(c["verdict"] == site_check.RETAKE for c in neg) / len(neg), 3),
        "color_caught_rate": round(sum(c["verdict"] in mism for c in color) / len(color), 3),
        "blank_caught_rate": round(sum(c["verdict"] in mism for c in blank) / len(blank), 3),
        "blurry_retake_rate": round(sum(c["verdict"] == site_check.RETAKE for c in blurry) / len(blurry), 3) if blurry else None,
        "blurry_no_false_alarm_rate": round(sum(c["verdict"] in (site_check.RETAKE, site_check.OK) for c in blurry) / len(blurry), 3) if blurry else None,
        "overall_accuracy": round(sum(c["verdict"] == c["expect"] or (c["expect"] in mism and c["verdict"] in mism)
                                        or (c["case"] == "blurry" and c["verdict"] == site_check.OK) for c in cases) / len(cases), 3),
        "ms_mean": round(float(np.mean([c["ms"] for c in cases]))),
        "ms_p95": round(float(np.percentile([c["ms"] for c in cases], 95))),
        "thresholds": {"BLUR_MIN": site_check.BLUR_MIN, "MIN_INLIERS": site_check.MIN_INLIERS, "COLOR_MAX": site_check.COLOR_MAX,
                       "STRUCT_MIN": site_check.STRUCT_MIN},
        "note": "合成照片：设计稿透视贴入 COCO 实拍背景，随机倾斜±25°、大小、透视、光照、偏色、模糊、噪声、JPEG 压缩",
        "cases": cases,
    }
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=6)
    ap.add_argument("--seed", type=int, default=28)
    a = ap.parse_args()
    r = run(a.n, a.seed)
    (HERE / "eval_results.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps({k: v for k, v in r.items() if k != "cases"}, ensure_ascii=False, indent=1))
