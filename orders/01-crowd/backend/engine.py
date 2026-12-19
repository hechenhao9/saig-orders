"""#01 大客流风险识别与预警 — counting, density, heat map, 4-level alert, 10-minute trend."""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from saig import density, vision  # noqa: E402

LEVELS = [("blue", "蓝色·正常"), ("yellow", "黄色·注意"), ("orange", "橙色·预警"), ("red", "红色·紧急")]

DEFAULT_CFG = {
    "zone": [],            # polygon in image pixels; empty = whole image
    "line": [],            # entrance line [[x,y],[x,y]]; "in" = moving to the left side of A->B
    "zone_area_m2": 120.0,  # real-world area of the zone (manual calibration)
    "thresholds": [0.5, 1.0, 2.0],  # persons/m2 for yellow / orange / red
    "conf": 0.20,
    "mode": "auto",        # auto | sparse (detector) | medium (DM-Count SHB) | dense (DM-Count SHA+QNRF)
    "metric": "density",   # density: persons/m2 thresholds ; count: persons thresholds
    "count_thresholds": [30, 60, 100],
}

MODES = {"sparse": "稀疏·逐人检测（YOLO11s）", "medium": "中等密度·密度回归（DM-Count SHB 为主）",
         "dense": "高密度·密度回归（DM-Count SHA+QNRF 融合）"}


def density_auto(n_det: int, img):
    """Decide sparse / medium / dense and return (mode, density map or None, routing notes).

    Rules were tuned on 30 ShanghaiTech A + 30 B test images (seed 2026, first half) and are
    reported on a different held-out 30 + 30 (second half), see evaluate.py.
      1. SHB (street-level model) first. If the detector finds >= 70% of that, the scene is sparse:
         every person is visible, so the detector count is used and boxes are drawn.
      2. Otherwise compare with QNRF@768. If SHB >= 90% of QNRF the scene is street-level medium:
         0.7*SHB + 0.3*QNRF.  If SHB is clearly lower, the crowd is dense/high-angle: (SHA + QNRF)/2.
    """
    b_map, b, _ = density.estimate(img, "SHB", 1024)
    if b < 3 or n_det >= 0.7 * b:
        return "sparse", None, {"SHB": round(b, 1)}
    q_map, q, _ = density.estimate(img, "QNRF", 768)
    q_r = _resample(q_map, b_map.shape)
    if b >= 0.9 * q:
        return "medium", 0.7 * b_map + 0.3 * q_r, {"SHB": round(b, 1), "QNRF": round(q, 1)}
    a_map, a, _ = density.estimate(img, "SHA", 1024)
    return "dense", (a_map + _resample(q_map, a_map.shape)) / 2, {"SHB": round(b, 1), "QNRF": round(q, 1), "SHA": round(a, 1)}


def _resample(m: np.ndarray, shape) -> np.ndarray:
    """Resize a density map to `shape` keeping its total count."""
    if m.shape == tuple(shape):
        return m
    r = np.asarray(Image.fromarray(m.astype(np.float32)).resize((shape[1], shape[0]), Image.BILINEAR))
    return r * (m.sum() / max(float(r.sum()), 1e-6))


def density_fixed(mode: str, img):
    if mode == "medium":
        b_map, _, _ = density.estimate(img, "SHB", 1024)
        q_map, _, _ = density.estimate(img, "QNRF", 768)
        return 0.7 * b_map + 0.3 * _resample(q_map, b_map.shape)
    a_map, _, _ = density.estimate(img, "SHA", 1024)
    q_map, _, _ = density.estimate(img, "QNRF", 768)
    return (a_map + _resample(q_map, a_map.shape)) / 2


def zone_mask(zone, size, shape):
    """Boolean mask of the zone polygon at density-map resolution."""
    h, w = shape
    if not zone or len(zone) < 3:
        return np.ones(shape, bool)
    sx, sy = w / size[0], h / size[1]
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).polygon([(x * sx, y * sy) for x, y in zone], fill=1)
    return np.asarray(m, bool)


def level_of(density: float, th) -> int:
    lv = 0
    for i, t in enumerate(th):
        if density >= t:
            lv = i + 1
    return lv


def analyze(img: Image.Image, cfg: dict) -> dict:
    c = {**DEFAULT_CFG, **(cfg or {})}
    t0 = time.perf_counter()
    # fixed density modes skip the detector (no per-person boxes needed) to stay well under 1 s
    dets = [] if c["mode"] in ("medium", "dense") else vision.detect(img, classes=[0], conf=float(c["conf"]))[0]
    zone = c["zone"] if len(c["zone"]) >= 3 else []
    feet = [vision.foot(d["box"]) for d in dets]
    inside = [vision.point_in_poly(p, zone) for p in feet]
    mode, notes, dmap = c["mode"], {}, None
    if mode == "auto":
        mode, dmap, notes = density_auto(len(dets), img)
    elif mode in ("medium", "dense"):
        dmap = density_fixed(mode, img)
    if mode == "sparse":
        total, n_zone = len(dets), sum(inside)
        grid = vision.heatmap([p for p, i in zip(feet, inside) if i], img.size)
    else:
        mask = zone_mask(zone, img.size, dmap.shape)
        total, n_zone = float(dmap.sum()), float(dmap[mask].sum())
        # wide blur (sigma ~ 8% of the image width): shows where the crowd is, never pin-points a person
        g = vision.gaussian_blur((dmap * mask).astype(np.float32), sigma=max(2.0, dmap.shape[1] * 0.08))
        grid = g / g.max() if g.max() > 0 else g
    ms = (time.perf_counter() - t0) * 1000
    area = float(c["zone_area_m2"]) or 1.0
    dens = n_zone / area
    lv = level_of(dens if c["metric"] == "density" else n_zone,
                  c["thresholds"] if c["metric"] == "density" else c["count_thresholds"])
    over = vision.colorize(grid).resize(img.size, Image.BILINEAR)
    over.putalpha(over.getchannel("A").point(lambda v: int(v * float(c.get("heat_alpha", 1.0)))))
    vis = img.convert("RGBA")
    vis.alpha_composite(over)
    vis = vis.convert("RGB")
    d = ImageDraw.Draw(vis)
    if mode == "sparse":
        for det, ins in zip(dets, inside):
            d.rectangle(det["box"], outline=(0, 230, 120) if ins else (160, 160, 160), width=2)
    if zone:
        col = {0: (47, 111, 222), 1: (232, 181, 0), 2: (240, 122, 26), 3: (217, 48, 37)}[lv]
        d.line([tuple(p) for p in zone] + [tuple(zone[0])], fill=col, width=max(3, img.width // 300))
    return {
        "total": round(total), "total_exact": round(total, 1), "in_zone": round(n_zone), "in_zone_exact": round(n_zone, 1),
        "density": round(dens, 3), "level": lv, "level_name": LEVELS[lv][1], "level_key": LEVELS[lv][0],
        "mode": mode, "mode_name": MODES[mode], "routing": notes, "detected": len(dets),
        "ms": round(ms, 1), "boxes": [d["box"] + [int(i)] for d, i in zip(dets, inside)],
        "image": vision.to_data_url(vis), "size": img.size,
        "note": "只统计人数，不做人脸识别、不输出身份；结果只作提示，须人工复核。",
    }


def sequence(frames: list[tuple[Image.Image, float]], cfg: dict) -> dict:
    """frames: (image, minutes since start). Returns per-frame stats, in/out counts and 10-min trend."""
    c = {**DEFAULT_CFG, **(cfg or {})}
    line = c["line"] if len(c["line"]) == 2 else None
    tr = vision.CentroidTracker(max_dist=float(c.get("track_px", 160)))
    lc = vision.LineCounter(line) if line else None
    rows = []
    for img, t in frames:
        r = analyze(img, c)
        feet = [vision.foot(b[:4]) for b in r["boxes"]]
        tracked = tr.update(feet)
        if lc:
            lc.update(tracked)
        rows.append({"t": t, "total": r["total"], "in_zone": r["in_zone"], "in_zone_exact": r["in_zone_exact"],
                     "density": r["density"], "mode": r["mode"],
                     "level": r["level"], "ms": r["ms"], "image": r["image"]})
    ths = count_thresholds(c)
    trend = forecast([(r["t"], r["in_zone_exact"]) for r in rows], horizon=10.0, thresholds_count=ths)
    if trend:
        trend["level"] = level_of(trend["value"], ths)
        trend["level_name"] = LEVELS[trend["level"]][1]
    return {"frames": rows, "entered": lc.entered if lc else 0, "left": lc.left if lc else 0, "trend": trend,
            "counting_note": "进出人数基于检测框脚点跟踪 + 过线迟滞判定；人挤人、被遮挡时会少计，适合出入口通道。"}


def forecast(series, horizon: float = 10.0, window: float = 5.0, thresholds_count=None) -> dict | None:
    """Least-squares line on the last `window` minutes, extrapolated `horizon` minutes ahead.

    Gives a 95% prediction interval from the residuals and, when the count is rising, the minutes
    until each alert threshold (given as head counts) is reached. Needs >= 4 points spanning >= 1
    minute; otherwise returns None and the UI says there is too little data to forecast.
    """
    if not series:
        return None
    t_last = series[-1][0]
    pts = [p for p in series if p[0] >= t_last - window]
    if len(pts) < 4 or pts[-1][0] - pts[0][0] < 1.0:
        return None
    t = np.array([p[0] for p in pts], dtype=float)
    y = np.array([p[1] for p in pts], dtype=float)
    k, b = np.polyfit(t, y, 1)
    t_end = t[-1] + horizon
    value = max(0.0, k * t_end + b)
    resid = y - (k * t + b)
    n = len(t)
    s = float(np.sqrt((resid ** 2).sum() / max(1, n - 2)))
    sxx = float(((t - t.mean()) ** 2).sum()) or 1e-9
    half = 1.96 * s * float(np.sqrt(1 + 1 / n + (t_end - t.mean()) ** 2 / sxx))
    now = float(k * t[-1] + b)
    eta = []
    for i, th in enumerate(thresholds_count or []):
        if now >= th:
            eta.append({"level": i + 1, "minutes": 0})
        elif k > 1e-6:
            eta.append({"level": i + 1, "minutes": round((th - now) / k, 1)})
    return {"slope_per_10min": round(float(k) * 10, 1), "at": round(float(t_end), 1), "value": round(float(value), 1),
            "low": round(max(0.0, value - half), 1), "high": round(value + half, 1),
            "line": [[round(float(t[0]), 2), round(float(k * t[0] + b), 2)], [round(float(t_end), 2), round(float(value), 2)]],
            "band": [[round(float(t_end), 2), round(max(0.0, value - half), 2)], [round(float(t_end), 2), round(value + half, 2)]],
            "eta": eta, "points": n,
            "method": f"最近 {window:g} 分钟 {n} 个点最小二乘直线外推，95% 预测区间（不是深度预测模型）"}


def count_thresholds(cfg) -> list[float]:
    """Alert thresholds expressed as head counts in the zone (for trend ETA and the chart)."""
    if cfg.get("metric") == "count":
        return [float(v) for v in cfg["count_thresholds"]]
    area = float(cfg.get("zone_area_m2") or 1)
    return [float(v) * area for v in cfg["thresholds"]]


def validate(cfg: dict) -> list[str]:
    errs = []
    for key, label in (("thresholds", "密度阈值"), ("count_thresholds", "人数阈值")):
        v = cfg.get(key) or []
        if len(v) != 3 or any(x <= 0 for x in v) or not (v[0] < v[1] < v[2]):
            errs.append(f"{label}需要 3 个递增的正数（黄 < 橙 < 红）")
    if float(cfg.get("zone_area_m2") or 0) <= 0:
        errs.append("区域面积必须大于 0")
    return errs


def warmup():
    """Load every model once so the first real image is fast."""
    try:  # torch imports these lazily on some first calls (~1 s); pay that at start-up instead
        import torch._dynamo  # noqa: F401
        import torch.distributed.tensor  # noqa: F401
    except Exception:
        pass
    blank = Image.new("RGB", (640, 480), (128, 128, 128))
    vision.detect(blank, classes=[0])
    for w in ("SHA", "SHB", "QNRF"):
        for ls in (768, 1024):
            for im in (blank, blank.transpose(Image.Transpose.ROTATE_90)):
                density.estimate(im, w, ls)
    # one full pass per mode so every code path (drawing, heat map, encoders) is warm
    rnd = Image.fromarray(np.random.default_rng(0).integers(0, 255, (768, 1024, 3), dtype=np.uint8))
    for m in ("sparse", "medium", "dense"):
        analyze(rnd, {"mode": m})
