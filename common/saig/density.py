"""Crowd density regression for dense scenes (DM-Count, VGG-19 backbone, MIT licence).

Weights: DM-Count official checkpoints trained on ShanghaiTech A / B and UCF-QNRF.
Output is a density map; its sum is the head count. No faces, no identities.
Shipped as INT8 ONNX (static QDQ quantisation, see tools/export_density.py) and run with
ONNX Runtime on CPU: about 0.3 s for a 1024x768 image on 4 cores.
"""
from __future__ import annotations

import time
from functools import lru_cache

import numpy as np
from PIL import Image

from .vision import MODELS

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


@lru_cache(maxsize=3)
def session(weights: str = "SHB"):
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(str(MODELS / "density" / f"dm_{weights}_int8.onnx"), so,
                                providers=["CPUExecutionProvider"])


def prep(img: Image.Image, long_side: int) -> tuple[np.ndarray, tuple[int, int]]:
    """Letterbox into a fixed long_side x (3/4 long_side) canvas so ONNX Runtime keeps one plan per shape."""
    W, H = (long_side, long_side * 3 // 4) if img.width >= img.height else (long_side * 3 // 4, long_side)
    W, H = W // 16 * 16, H // 16 * 16
    s = min(W / img.width, H / img.height)
    w, h = max(16, int(img.width * s)), max(16, int(img.height * s))
    arr = np.zeros((H, W, 3), np.float32)
    arr[:h, :w] = (np.asarray(img.convert("RGB").resize((w, h), Image.BILINEAR), dtype=np.float32) / 255 - MEAN) / STD
    return arr.transpose(2, 0, 1)[None], (w, h)


def estimate(img: Image.Image, weights: str = "SHB", long_side: int = 1024) -> tuple[np.ndarray, float, float]:
    """Return (density map at 1/8 of the resized image, count, ms)."""
    x, (w, h) = prep(img, long_side)
    t0 = time.perf_counter()
    d = session(weights).run(None, {"x": x})[0][0, 0]
    d = d[: max(1, h // 8), : max(1, w // 8)]  # drop the padding
    ms = (time.perf_counter() - t0) * 1000
    return d, float(d.sum()), ms
