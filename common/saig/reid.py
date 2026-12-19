"""Person appearance embedding (Tencent Youtu ReID baseline via OpenCV Zoo, Apache-2.0) on onnxruntime.

The published FP32 weights (107 MB) are stored as FP16 (53 MB, tools/export_reid.py); outputs match FP32 to
cosine 0.999998. The INT8 file from the model zoo is NOT used: on the 4-camera test gallery it collapsed
(same-person rank-1 28 % vs 100 % for FP32/FP16).

The head (top 16 % of the box) is painted over before embedding, so matches come from clothes, bags and body
shape only, never from the face.
"""
from __future__ import annotations

import threading
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw

from .vision import ROOT

MODEL = ROOT / "models" / "reid" / "youtu_reid_fp16.onnx"
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)
HEAD = 0.16
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _sess():
    import onnxruntime as ort
    return ort.InferenceSession(str(MODEL), providers=["CPUExecutionProvider"])


def mask_head(crop: Image.Image, frac: float = HEAD) -> Image.Image:
    c = crop.convert("RGB").copy()
    if frac > 0:
        h = int(c.height * frac)
        ImageDraw.Draw(c).rectangle([0, 0, c.width, h], fill=(124, 116, 104))
    return c


def prep(crop: Image.Image, head: float = HEAD) -> np.ndarray:
    a = np.asarray(mask_head(crop, head).resize((128, 256), Image.BILINEAR), np.float32) / 255
    return ((a - MEAN) / STD).transpose(2, 0, 1)


def embed(crops: list[Image.Image], head: float = HEAD, flip: bool = False, batch: int = 32) -> np.ndarray:
    """L2-normalised 768-d vectors; `flip` averages with the mirrored crop (standard ReID test-time trick)."""
    out = []
    for i in range(0, len(crops), batch):
        x = np.stack([prep(c, head) for c in crops[i:i + batch]])
        with _lock:
            name = _sess().get_inputs()[0].name
            e = _sess().run(None, {name: x})[0].reshape(len(x), -1)
            e = e / np.linalg.norm(e, axis=1, keepdims=True)
            if flip:
                f = _sess().run(None, {name: x[:, :, :, ::-1].copy()})[0].reshape(len(x), -1)
                e = e + f / np.linalg.norm(f, axis=1, keepdims=True)
        out.append(e / np.linalg.norm(e, axis=1, keepdims=True))
    return np.concatenate(out) if out else np.zeros((0, 768), np.float32)
