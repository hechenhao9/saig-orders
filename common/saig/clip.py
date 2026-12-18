"""CLIP ViT-B/32 image embeddings (INT8 ONNX, MIT weights from OpenAI) and zero-shot scores.

Text prompts are embedded at export time (tools/export_clip.py), so no tokenizer is needed here.
"""
from __future__ import annotations

import json
from functools import lru_cache

import numpy as np
from PIL import Image

from .vision import MODELS

MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


@lru_cache(maxsize=1)
def session():
    import onnxruntime as ort

    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(str(MODELS / "clip" / "clip_b32_image_int8.onnx"), so, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def texts() -> dict:
    d = json.loads((MODELS / "clip" / "text_prompts.json").read_text("utf-8"))
    d["emb"] = {k: np.array(v, np.float32) for k, v in d["emb"].items()}
    return d


def prep(img: Image.Image, pad: bool = True) -> np.ndarray:
    """pad=True letterboxes to a square (keeps a lying person whole) instead of CLIP's centre crop."""
    img = img.convert("RGB")
    if pad:
        s = max(img.size)
        sq = Image.new("RGB", (s, s), tuple(int(m * 255) for m in MEAN))
        sq.paste(img, ((s - img.width) // 2, (s - img.height) // 2))
        img = sq
    else:
        s = min(img.size)
        img = img.crop(((img.width - s) // 2, (img.height - s) // 2, (img.width + s) // 2, (img.height + s) // 2))
    a = np.asarray(img.resize((224, 224), Image.BICUBIC), np.float32) / 255.0
    return ((a - MEAN) / STD).transpose(2, 0, 1)


def embed(imgs: list[Image.Image], pad: bool = True) -> np.ndarray:
    if not imgs:
        return np.zeros((0, 512), np.float32)
    x = np.stack([prep(i, pad) for i in imgs])
    return session().run(None, {"pixel_values": x})[0]


def zero_shot(emb: np.ndarray, keys: list[str]) -> np.ndarray:
    """Softmax over the given prompt groups, per row of emb."""
    t = texts()
    T = np.stack([t["emb"][k] for k in keys])
    logits = t["logit_scale"] * emb @ T.T
    logits -= logits.max(1, keepdims=True)
    e = np.exp(logits)
    return e / e.sum(1, keepdims=True)
