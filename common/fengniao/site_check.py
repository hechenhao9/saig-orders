"""#28 施工打卡: compare a worker's photo with the point's design, and keep every point's status.

Comparison, for points with a printed face (背景板、易拉宝、指引牌…):
1. quality: blur (variance of the Laplacian), too dark / too bright -> ask for a retake;
2. find the design in the photo: SIFT features + ratio test + RANSAC homography, with sanity checks on the
   projected outline (convex, not tiny, not wildly skewed). The same search runs against every other printed
   design of the project, so a wrong material is named, not just flagged;
3. align the photo onto the design and compare colour (median chroma difference in Lab, robust to lighting)
   and structure (correlation of the aligned grey images).
Points without a printed face (舞台、座椅、签到台…) only get the quality check: the photo is archived and
waits for the supervisor's confirmation. Nothing here leaves the machine.
"""
from __future__ import annotations

import functools
import io
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

from .fonts import font

# thresholds (tuned on the synthetic set in orders/28-site-checkin/backend/evaluate.py; see README)
BLUR_MIN = 70.0       # Laplacian variance of the photo scaled to 480px
DARK_MAX = 35.0       # mean grey below = too dark
BRIGHT_MIN = 235.0    # mean grey above = blown out
MIN_INLIERS = 14
COLOR_MAX = 14.0      # median chroma difference (Lab a*b*) allowed
STRUCT_MIN = 0.70     # correlation of aligned grey images (right design ≥0.95 on the eval set)

OK, COLOR_BAD, CONTENT_BAD, WRONG, RETAKE, ARCHIVE = "一致", "颜色不符", "画面不符", "装错物料", "请重拍", "已存档"
MISMATCH = {COLOR_BAD, CONTENT_BAD, WRONG}

STATUSES = ["已完成", "待确认", "不符待整改", "未开始", "缺项"]
DEFAULT_TEAMS = {"舞台区": "搭建一队", "观众区": "搭建二队", "通道": "搭建二队", "签到区": "物料组", "茶歇区": "物料组"}


# ---------------------------------------------------------------- image helpers
def load_photo(data: bytes, long_side: int = 1280) -> np.ndarray:
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im).convert("RGB")  # phones store rotation in EXIF
    s = long_side / max(im.size)
    if s < 1:
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)


def quality(bgr: np.ndarray) -> dict:
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    # measured at 480px so sensor noise averages out and only real blur lowers the score
    s = 480 / max(g.shape)
    small = cv2.resize(g, (max(8, round(g.shape[1] * s)), max(8, round(g.shape[0] * s))), interpolation=cv2.INTER_AREA)
    lap = float(cv2.Laplacian(small, cv2.CV_64F).var())
    mean = float(g.mean())
    problems = []
    if lap < BLUR_MIN:
        problems.append("照片模糊")
    if mean < DARK_MAX:
        problems.append("太暗")
    if mean > BRIGHT_MIN:
        problems.append("过曝")
    return {"sharpness": round(lap, 1), "brightness": round(mean, 1), "ok": not problems, "problems": problems}


_SIFT = None


def _sift():
    global _SIFT
    if _SIFT is None:
        _SIFT = cv2.SIFT_create(nfeatures=2500)
    return _SIFT


@functools.lru_cache(maxsize=64)
def ref_features(path: str, mtime: float, long_side: int = 720):
    """Features of one design draft (cached per file)."""
    im = cv2.imread(path, cv2.IMREAD_COLOR)
    if im is None:
        raise FileNotFoundError(path)
    s = long_side / max(im.shape[:2])
    im = cv2.resize(im, (max(8, round(im.shape[1] * s)), max(8, round(im.shape[0] * s))), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    kp, des = _sift().detectAndCompute(g, None)
    return im, [k.pt for k in kp], des


def _ref(path: Path):
    return ref_features(str(path), path.stat().st_mtime)


def photo_features(bgr: np.ndarray):
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    kp, des = _sift().detectAndCompute(g, None)
    return [k.pt for k in kp], des


_MATCHER = cv2.BFMatcher(cv2.NORM_L2)


def locate(ref, photo_kp, photo_des, photo_shape) -> dict:
    """Find one design in the photo. Returns inliers, homography (ref -> photo) and the outline."""
    rim, rkp, rdes = ref
    out = {"found": False, "inliers": 0, "good": 0}
    if rdes is None or photo_des is None or len(rkp) < 8 or len(photo_kp) < 8:
        return out
    pairs = _MATCHER.knnMatch(rdes, photo_des, k=2)
    good = [m for m, *n in pairs if n and m.distance < 0.75 * n[0].distance]
    out["good"] = len(good)
    if len(good) < 8:
        return out
    src = np.float32([rkp[m.queryIdx] for m in good]).reshape(-1, 1, 2)
    dst = np.float32([photo_kp[m.trainIdx] for m in good]).reshape(-1, 1, 2)
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 6.0)
    if H is None:
        return out
    inl = int(mask.sum())
    out["inliers"] = inl
    h, w = rim.shape[:2]
    quad = cv2.perspectiveTransform(np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2), H).reshape(-1, 2)
    out["quad"] = quad.tolist()
    out["H"] = H
    # sanity: convex, big enough, sides not collapsed, not mirrored
    ph, pw = photo_shape[:2]
    area = cv2.contourArea(quad.astype(np.float32))
    sides = [np.linalg.norm(quad[i] - quad[(i + 1) % 4]) for i in range(4)]
    e1, e2 = quad[1] - quad[0], quad[3] - quad[0]
    cross = float(e1[0] * e2[1] - e1[1] * e2[0])
    sane = (cv2.isContourConvex(quad.astype(np.float32).reshape(-1, 1, 2)) and area > 0.01 * pw * ph
            and min(sides) > 0.12 * max(sides) and cross > 0)
    # how much of the design falls inside the frame
    clip = np.clip(quad, [0, 0], [pw, ph])
    inside = cv2.contourArea(clip.astype(np.float32)) / max(area, 1)
    out["inside"] = round(float(inside), 2)
    out["sane"] = bool(sane)
    out["found"] = bool(sane and inl >= MIN_INLIERS and inl >= 0.25 * len(good))
    return out


def compare_aligned(ref, bgr, H) -> dict:
    """Warp the photo onto the design and measure colour and structure differences."""
    rim = ref[0]
    h, w = rim.shape[:2]
    Hinv = np.linalg.inv(H)
    warped = cv2.warpPerspective(bgr, Hinv, (w, h), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))
    valid = cv2.warpPerspective(np.full(bgr.shape[:2], 255, np.uint8), Hinv, (w, h)) > 0
    valid = cv2.erode(valid.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    if valid.sum() < 0.2 * w * h:
        return {"color_diff": None, "structure": None, "coverage": round(float(valid.mean()), 2)}
    k = max(3, (min(w, h) // 40) | 1)
    a = cv2.GaussianBlur(rim, (k, k), 0)
    b = cv2.GaussianBlur(warped, (k, k), 0)
    la = cv2.cvtColor(a, cv2.COLOR_BGR2LAB).astype(np.float32)
    lb = cv2.cvtColor(b, cv2.COLOR_BGR2LAB).astype(np.float32)
    # chroma only (a*, b*), after removing a global cast: lighting changes L, a wrong colour changes chroma
    da = la[..., 1:][valid]
    db = lb[..., 1:][valid]
    db = db - (np.median(db, axis=0) - np.median(da, axis=0)) * 0.5
    color = float(np.median(np.linalg.norm(da - db, axis=1)))
    ga = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)[valid]
    gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).astype(np.float32)[valid]
    ga, gb = ga - ga.mean(), gb - gb.mean()
    corr = float((ga * gb).sum() / (np.sqrt((ga ** 2).sum() * (gb ** 2).sum()) + 1e-6))
    return {"color_diff": round(color, 1), "structure": round(corr, 3), "coverage": round(float(valid.mean()), 2)}


def check_photo(bgr: np.ndarray, own: tuple | None, others: dict) -> dict:
    """Verdict for one photo.

    own: (label, ref_path) of this point's design or None for non-printed points;
    others: {label: ref_path} for the project's other printed designs.
    """
    t0 = time.perf_counter()
    q = quality(bgr)
    res = {"quality": q, "verdict": None, "message": "", "kind": "visual" if own else "archive"}

    def done(verdict, message):
        res.update(verdict=verdict, message=message)
        res["ms"] = round((time.perf_counter() - t0) * 1000)
        return res

    exposure = [x for x in q["problems"] if x != "照片模糊"]
    if exposure:
        return done(RETAKE, "、".join(exposure) + "，请换个角度或打开闪光灯重拍")
    if not own:
        if not q["ok"]:
            return done(RETAKE, "照片模糊，请拿稳手机重拍")
        return done(ARCHIVE, "照片已存档，等负责人确认（这类点位没有印刷画面，系统只检查照片质量）")
    kp, des = photo_features(bgr)
    own_label, own_path = own
    mine = locate(_ref(own_path), kp, des, bgr.shape)
    res["own"] = {k: v for k, v in mine.items() if k != "H"}
    best_other, best = None, {"inliers": 0, "found": False}
    for label, path in others.items():
        if Path(path) == Path(own_path):
            continue
        r = locate(_ref(Path(path)), kp, des, bgr.shape)
        if r["found"] and r["inliers"] > best["inliers"]:
            best_other, best = label, r
    if best_other:
        res["other"] = {"label": best_other, **{k: v for k, v in best.items() if k != "H"}}
    wrong_msg = f"装错物料：照片里是「{best_other}」的画面，不是本点位的「{own_label}」"
    if mine["found"] and not (best_other and best["inliers"] > 1.8 * mine["inliers"]):
        # a design is found: blur did not stop the check, so it is not a reason to retake
        cmp = compare_aligned(_ref(own_path), bgr, mine["H"])
        res["compare"] = cmp
        res["quad"] = mine["quad"]
        if cmp["color_diff"] is None or mine["inside"] < 0.75:
            return done(RETAKE, "画面没拍全，请后退一步把整幅画面拍进来")
        if cmp["structure"] < STRUCT_MIN:
            if best_other:  # matched only the shared parts (same title): it is the other design
                res["quad"] = best["quad"]
                return done(WRONG, wrong_msg)
            return done(CONTENT_BAD, f"找到了相似画面，但内容和效果图对不上（相似度 {cmp['structure']:.2f}），可能版本不对、破损或被遮挡")
        if cmp["color_diff"] > COLOR_MAX:
            return done(COLOR_BAD, f"画面内容一致，但颜色偏差大（色差 {cmp['color_diff']:.0f}，允许 {COLOR_MAX:.0f}），请核对印刷文件")
        return done(OK, f"与效果图一致（匹配特征 {mine['inliers']} 个，相似度 {cmp['structure']:.2f}，色差 {cmp['color_diff']:.0f}）")
    if not q["ok"]:
        return done(RETAKE, "没找到效果图里的画面，而且照片偏模糊：请拿稳手机对准画面重拍")
    if best_other:
        res["quad"] = best["quad"]
        return done(WRONG, wrong_msg)
    return done(CONTENT_BAD, "照片里找不到与效果图一致的画面（可能未安装、装错或被遮挡），请核对后重拍")


def annotate(bgr: np.ndarray, res: dict) -> np.ndarray:
    """Draw the located outline on the photo (green = matches, red = mismatch)."""
    out = bgr.copy()
    if res.get("quad"):
        col = (60, 180, 60) if res["verdict"] == OK else (40, 40, 220)
        cv2.polylines(out, [np.int32(res["quad"]).reshape(-1, 1, 2)], True, col, max(3, out.shape[1] // 250))
    return out


def watermark(bgr: np.ndarray, lines: list[str]) -> Image.Image:
    im = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    g = ImageDraw.Draw(im, "RGBA")
    fs = max(14, im.width // 45)
    f = font(fs)
    h = int(fs * 1.5 * len(lines) + fs * 0.6)
    g.rectangle([0, im.height - h, im.width, im.height], fill=(0, 0, 0, 150))
    for i, ln in enumerate(lines):
        g.text((fs * 0.6, im.height - h + fs * 0.4 + i * fs * 1.5), ln, font=f, fill=(255, 255, 255))
    return im


def design_label(it: dict) -> str:
    """'易拉宝（YLB-01）': the material's catalogue name and its 物料编号."""
    from . import catalog

    c = catalog.by_kind().get(it["kind"])
    return f"{c['name'] if c else it['name']}（{it['item_no']}）"


# ---------------------------------------------------------------- statuses and progress
def site_cfg(p: dict) -> dict:
    s = p.setdefault("site", {})
    s.setdefault("teams", {})
    s.setdefault("overrides", {})
    s.setdefault("cutoff", None)
    s.setdefault("deadline", "")
    return s


def team_of(p: dict, zone: str) -> str:
    return site_cfg(p)["teams"].get(zone) or DEFAULT_TEAMS.get(zone, "搭建一队")


def missing_mode(p: dict, now: float | None = None) -> bool:
    s = site_cfg(p)
    if s.get("cutoff"):
        return True
    dl = s.get("deadline")
    if dl:
        try:
            t = time.mktime(time.strptime(dl[:16], "%Y-%m-%dT%H:%M"))
            return (now or time.time()) > t
        except ValueError:
            return False
    return False


def point_status(p: dict, code: str, now: float | None = None) -> dict:
    """Status of one point from its check-ins and the supervisor's decisions (latest wins)."""
    cks = [c for c in p.get("checkins", []) if c["code"] == code and c["verdict"] != RETAKE]
    last = max(cks, key=lambda c: c["ts"]) if cks else None
    ov = site_cfg(p)["overrides"].get(code)
    st, why, ts = "未开始", "", None
    if last:
        ts = last["ts"]
        if last["verdict"] == OK:
            st, why = "已完成", last["message"]
        elif last["verdict"] == ARCHIVE:
            st, why = "待确认", "已拍照，待负责人确认"
        else:
            st, why = "不符待整改", last["message"]
    if ov and (not last or ov["ts"] >= last["ts"]):
        if ov["action"] == "confirm":
            st, why = "已完成", "负责人确认" + (f"：{ov['note']}" if ov.get("note") else "")
        elif ov["action"] == "reject":
            st, why = "不符待整改", "负责人退回" + (f"：{ov['note']}" if ov.get("note") else "")
        ts = ov["ts"]
    if st == "未开始" and missing_mode(p, now):
        st, why = "缺项", "截止核对时仍未打卡"
    return {"status": st, "reason": why, "ts": ts, "last": last, "count": len(cks)}


def progress(p: dict, now: float | None = None) -> dict:
    from .planner import bbox

    pts = []
    for q in p.get("points", []):
        s = point_status(p, q["code"], now)
        last = s["last"] or {}
        b = bbox(q) if q.get("w") and q.get("d") else (q["x"] - 300, q["y"] - 300, q["x"] + 300, q["y"] + 300)
        pts.append({"code": q["code"], "name": q["name"], "zone": q.get("zone", ""), "team": team_of(p, q.get("zone", "")),
                    "kind": q["kind"], "layer": q.get("layer"), "printed": bool(q.get("face")),
                    "status": s["status"], "reason": s["reason"], "ts": s["ts"], "count": s["count"],
                    "worker": last.get("worker", ""), "photo": last.get("photo", ""), "verdict": last.get("verdict", ""),
                    "bbox": [round(v) for v in b]})
    total = len(pts)
    cnt = {k: sum(1 for x in pts if x["status"] == k) for k in STATUSES}
    by = {}
    for x in pts:
        k = (x["zone"], x["team"])
        g = by.setdefault(k, {"zone": x["zone"], "team": x["team"], "total": 0, **{s: 0 for s in STATUSES}})
        g["total"] += 1
        g[x["status"]] += 1
    groups = sorted(by.values(), key=lambda g: (g["team"], g["zone"]))
    for g in groups:
        g["rate"] = round(g["已完成"] / g["total"] * 100, 1) if g["total"] else 0
    return {"points": pts, "total": total, "counts": cnt, "rate": round(cnt["已完成"] / total * 100, 1) if total else 0,
            "groups": groups, "missing_mode": missing_mode(p, now), "deadline": site_cfg(p).get("deadline", ""),
            "cutoff": site_cfg(p).get("cutoff")}
