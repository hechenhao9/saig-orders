"""#25 AIGC 标识自查引擎：显式标识检测（跨平台离线 OCR）+ 隐式标识读写（common/moyi/aigc.py）。

显式标识的匹配规则基于 37chengshan/saig-25-aigc-label-checker engine/explicit_detector.py（MIT，见 LICENSE-37chengshan-MIT.txt）改进：
原作依赖 macOS Apple Vision，Windows / Linux 上退回 tesseract（多数电脑没装）；这里改用 RapidOCR（ONNX，pip 安装即带模型，
Windows / macOS / Linux 一致），并加入整图 + 四角放大 + 上下条带的多区域扫描、“疑似”分级和逐区域证据。
"""
from __future__ import annotations

import os
import re
import threading
import time
from functools import lru_cache
from typing import Any

import numpy as np
from PIL import Image, ImageOps

# ------------------------------------------------------------------ 规则
_A = r"A\s*[I1l|丨]"
PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"(?:由\s*)?{_A}\s*(?:生\s*成|合\s*成|作\s*图|绘\s*图|绘\s*制|创\s*作|辅\s*助|参\s*与|制\s*作)", re.I), "AI 生成/合成"),
    (re.compile(r"人\s*工\s*智\s*能\s*(?:生\s*成|合\s*成|创\s*作|辅\s*助)", re.I), "人工智能生成/合成"),
    (re.compile(rf"{_A}\s*G\s*C", re.I), "AIGC"),
    (re.compile(r"(?:豆\s*包|即\s*梦|通\s*义|万\s*相|文\s*心|一\s*格|可\s*灵|海\s*螺|智\s*谱|混\s*元|元\s*宝|星\s*火|天\s*工|秒\s*画)\s*(?:A\s*[I1l|]|生\s*成|绘\s*画|创\s*作)", re.I), "国内生成平台角标"),
    (re.compile(rf"(?:{_A}[\s\-]*(?:Generated|Generation|Synthesi[sz]ed|Created|Made|Art(?:work)?\b)|Generated\s+(?:by|with|using)\s+{_A}|Made\s+(?:by|with)\s+{_A}|Created\s+(?:by|with)\s+{_A}|Synthetic\s+(?:Media|Image|Content))", re.I), "英文 AI 生成标识"),
    (re.compile(r"\b(?:Midjourney|DALL[\-\s·]?E|Stable\s*Diffusion|Imagen|Firefly|Nano\s*Banana|Flux)\b", re.I), "国外生成平台署名"),
    (re.compile(rf"本\s*(?:图|作\s*品|内\s*容|画\s*面)\s*(?:由|为|系)\s*(?:{_A}|人\s*工\s*智\s*能)", re.I), "“本图由 AI”声明"),
    (re.compile(r"生\s*成\s*合\s*成\s*内\s*容|深\s*度\s*合\s*成", re.I), "生成合成/深度合成声明"),
]
# 只有 “AI” 两个字母、出现在角落的小字：可能是标识，也可能是别的意思 → 疑似，交人工
SUSPECT = re.compile(rf"(?<![A-Za-z]){_A}(?![A-Za-z])")


def match_text(text: str) -> list[dict[str, str]]:
    hits = []
    for rx, rule in PATTERNS:
        m = rx.search(text)
        if m:
            hits.append({"text": m.group(0), "rule": rule})
    return hits


# ------------------------------------------------------------------ OCR
_LOCK = threading.Lock()


def _ocr_threads() -> int:
    """推理线程数，默认最多 4 个，可用环境变量 SAIG25_OCR_THREADS 改。

    onnxruntime 默认把所有核都占上。这里识别的都是几十万像素的角落小图，线程多了大半时间花在互相等待上：
    在一台 16 线程、大小核混合的笔记本上实测，默认线程数比 4 线程慢约一倍，两种设置的结论相同。
    """
    raw = os.environ.get("SAIG25_OCR_THREADS", "")
    want = int(raw) if raw.isdecimal() and int(raw) > 0 else 4
    return min(want, os.cpu_count() or 1)


@lru_cache(None)
def _ocr():
    from rapidocr_onnxruntime import RapidOCR

    # 1.4 版按这两个参数建推理会话；1.2 版没有线程设置，多余的参数会被忽略
    return RapidOCR(intra_op_num_threads=_ocr_threads(), inter_op_num_threads=1)


# 文字检测的输入尺度。RapidOCR 默认把短边不足 736 的图放大到 736 再检测：角落小图被放大近 2 倍、
# 上下两条窄长条带被放大 5 倍多，一张没有标识的图 7 个区域要算 1300 万像素，其中条带占六成。
# 初筛改用较小的尺度（文字在检测输入里仍有 35 像素以上，足够检出），只有初筛读到标识的那个区域
# 再按默认尺度重读一遍，用来量文字高度，所以合规判定和原来逐像素一致。
DET_SIDE_FULL = 736
DET_SIDE_FAST = {"corner": 384, "strip": 256}


def _det_knobs(o) -> list[Any]:
    """找出“检测前把短边放大到多少”这个设置挂在哪些对象上。RapidOCR 换过内部结构，两种都认：

    - 1.4 版：检测器叫 text_det，每次识别前按它自己的 limit_side_len 现建预处理（limit_type 为 min 时才用这个值）
    - 1.2 版：检测器叫 text_detector，设置在 preprocess_op 列表里的缩放算子上

    都找不到（以后又改了结构）就返回空列表：按库的默认尺度跑，结论不受影响，只是慢。
    """
    knobs: list[Any] = []
    for det in (getattr(o, "text_det", None), getattr(o, "text_detector", None)):
        if det is None:
            continue
        if getattr(det, "limit_type", None) == "min" and hasattr(det, "limit_side_len") and callable(getattr(det, "get_preprocess", None)):
            knobs.append(det)
        ops = getattr(det, "preprocess_op", None)
        if isinstance(ops, (list, tuple)):
            knobs += [op for op in ops if hasattr(op, "limit_side_len")]
    return knobs


def _set_det_side(o, side: int) -> bool:
    """调整检测前的缩放下限，返回是否调得动。"""
    knobs = _det_knobs(o)
    for k in knobs:
        k.limit_side_len = side
    return bool(knobs)


def ocr(img: Image.Image, det_side: int = DET_SIDE_FULL) -> list[dict[str, Any]]:
    arr = np.asarray(img.convert("RGB"))[:, :, ::-1].copy()
    with _LOCK:
        o = _ocr()
        _set_det_side(o, det_side)
        res, _ = o(arr)
    out = []
    for box, text, conf in res or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        out.append({"text": str(text), "conf": float(conf), "box": [min(xs), min(ys), max(xs), max(ys)]})
    return out


def _fast_side(name: str) -> int:
    if name == "整图":
        return DET_SIDE_FULL
    return DET_SIDE_FAST["strip" if "条带" in name else "corner"]


def _regions(img: Image.Image) -> list[tuple[str, tuple[int, int, int, int], float]]:
    """(name, crop box in original px, scale). Corners first: that is where marks usually sit."""
    w, h = img.size
    cw, ch = int(w * 0.42), int(h * 0.26)
    regs = [
        ("右下角", (w - cw, h - ch, w, h)), ("左下角", (0, h - ch, cw, h)),
        ("右上角", (w - cw, 0, w, ch)), ("左上角", (0, 0, cw, ch)),
        ("底部条带", (0, int(h * 0.82), w, h)), ("顶部条带", (0, 0, w, int(h * 0.18))),
    ]
    out = []
    for name, b in regs:
        bw, bh = b[2] - b[0], b[3] - b[1]
        s = 1.0
        if max(bw, bh) < 900:
            s = min(3.0, 900 / max(1, max(bw, bh)))
        elif max(bw, bh) > 1600:
            s = 1600 / max(bw, bh)
        out.append((name, b, s))
    full_s = min(1.0, 1600 / max(w, h))
    out.append(("整图", (0, 0, w, h), full_s))
    return out


def detect_explicit(path_or_img, thorough: bool = False) -> dict[str, Any]:
    """Find a visible AI label. Returns verdict 有 / 疑似 / 无 with evidence (region, text, box in original px)."""
    t0 = time.perf_counter()
    img = path_or_img if isinstance(path_or_img, Image.Image) else Image.open(path_or_img)
    img = ImageOps.exif_transpose(img).convert("RGB")
    w, h = img.size
    hits, suspects, texts, scanned = [], [], [], []
    can_tune = bool(_det_knobs(_ocr()))

    def read(crop, name, b, s, side):
        """识别一个区域，返回 (命中的标识, 疑似文字, 读到的各行)。坐标换算回原图像素。"""
        items = ocr(crop, side)
        lines = [it["text"] for it in items]
        joined = " ".join(lines)
        r_hits, r_sus = [], []
        for it in items + ([{"text": joined, "conf": 0.0, "box": None}] if len(items) > 1 else []):
            box = None
            if it["box"]:
                x0, y0, x1, y1 = it["box"]
                box = [round(b[0] + x0 / s), round(b[1] + y0 / s), round(b[0] + x1 / s), round(b[1] + y1 / s)]
            for m in match_text(it["text"]):
                r_hits.append({**m, "region": name, "ocr": it["text"], "conf": round(it["conf"], 3), "box": box})
            if not match_text(it["text"]) and SUSPECT.search(it["text"]) and it["box"] and len(it["text"]) <= 12:
                r_sus.append({"text": it["text"], "region": name, "conf": round(it["conf"], 3), "box": box})
        return r_hits, r_sus, lines

    for name, b, s in _regions(img):
        crop = img.crop(b)
        if s != 1.0:
            crop = crop.resize((max(1, int(crop.width * s)), max(1, int(crop.height * s))), Image.LANCZOS)
        scanned.append(name)
        side = _fast_side(name) if can_tune else DET_SIDE_FULL
        r_hits, r_sus, lines = read(crop, name, b, s, side)
        if r_hits and side != DET_SIDE_FULL:        # 初筛读到了标识：按默认尺度重读这一个区域，用它量字高
            full = read(crop, name, b, s, DET_SIDE_FULL)
            if full[0]:
                r_hits, r_sus, lines = full
        hits += r_hits
        suspects += r_sus
        for ln in lines:
            if ln not in texts:
                texts.append(ln)
        if hits and not thorough:
            break
    verdict = "有" if hits else ("疑似" if suspects else "无")
    return {
        "verdict": verdict,
        "has_explicit_mark": bool(hits),
        "hits": hits[:6],
        "suspects": suspects[:6],
        "ocr_texts": texts[:20],
        "regions_scanned": scanned,
        "size": [w, h],
        "ms": round((time.perf_counter() - t0) * 1000),
        "engine": "RapidOCR (ONNX, 本机离线)",
    }


def label_size_ok(hit_box, size) -> bool | None:
    """GB 45438-2025 6.1 建议：图片显式标识文字高度不低于画面最短边的 5%。"""
    if not hit_box:
        return None
    return (hit_box[3] - hit_box[1]) >= 0.05 * min(size) * 0.8  # OCR 框略小于字高，留 20% 余量


# ------------------------------------------------------------------ 合规判断（GB 45438-2025 第 5.2 条，图片显式标识）
_AI = re.compile(rf"{_A}|人\s*工\s*智\s*能", re.I)
_GEN = re.compile(r"生\s*成|合\s*成")


def explicit_compliance(det: dict) -> dict[str, Any]:
    """逐条对照：①含“人工智能/AI” ②含“生成/合成” ③位于边或角 ④字高 ≥ 最短边 5%。"""
    if not det["hits"]:
        return {"ok": False, "items": [], "summary": "未发现显式标识"}
    w, h = det["size"]
    best = None
    for hit in det["hits"]:
        t = hit["ocr"]
        box = hit.get("box")
        c1, c2 = bool(_AI.search(t)), bool(_GEN.search(t))
        if box:
            x0, y0, x1, y1 = box
            edge = min(x0, y0, w - x1, h - y1) <= 0.12 * min(w, h)
            tall = (y1 - y0) >= 0.05 * min(w, h) * 0.8  # OCR 框比字高略小，留 20% 余量
        else:
            edge = tall = None
        score = c1 + c2 + bool(edge) + bool(tall)
        if best is None or score > best[0]:
            best = (score, t, c1, c2, edge, tall, box)
    _, t, c1, c2, edge, tall, box = best
    items = [
        {"rule": "含“人工智能”或“AI”", "ok": c1},
        {"rule": "含“生成”或“合成”", "ok": c2},
        {"rule": "位于图片的边或角", "ok": edge},
        {"rule": "文字高度 ≥ 最短边的 5%", "ok": tall,
         "detail": f"约 {round((box[3] - box[1]) / min(w, h) * 100, 1)}%" if box else "未定位"},
    ]
    ok = all(i["ok"] for i in items)
    bad = [i["rule"] for i in items if not i["ok"]]
    return {"ok": ok, "items": items, "text": t,
            "summary": "符合国标显式标识要求" if ok else "有标识但不规范：" + "；".join(bad)}
