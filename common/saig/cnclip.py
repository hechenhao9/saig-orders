"""Chinese-CLIP ViT-B/16 (OFA-Sys, MIT) on onnxruntime INT8: Chinese text <-> image embeddings, no torch needed.

Models: models/cnclip/{image_int8.onnx,text_int8.onnx,vocab.txt} made by tools/export_cnclip.py.
"""
from __future__ import annotations

import threading
from functools import lru_cache

import numpy as np
from PIL import Image

from .vision import ROOT

DIR = ROOT / "models" / "cnclip"
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _sess(kind: str):
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(str(DIR / f"{kind}_int8.onnx"), o, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=1)
def _tok():
    from tokenizers import BertWordPieceTokenizer
    t = BertWordPieceTokenizer(str(DIR / "vocab.txt"), lowercase=True)
    t.enable_truncation(52)
    return t


def prep(img: Image.Image, pad: bool = True) -> np.ndarray:
    img = img.convert("RGB")
    if pad:  # keep the whole frame (people at the edges matter in CCTV views)
        s = max(img.size)
        bg = Image.new("RGB", (s, s), (124, 116, 104))
        bg.paste(img, ((s - img.width) // 2, (s - img.height) // 2))
        img = bg
    else:
        s = min(img.size)
        img = img.crop(((img.width - s) // 2, (img.height - s) // 2, (img.width + s) // 2, (img.height + s) // 2))
    a = (np.asarray(img.resize((224, 224), Image.BICUBIC), np.float32) / 255 - MEAN) / STD
    return a.transpose(2, 0, 1)


def embed_images(imgs: list[Image.Image], pad: bool = True, batch: int = 8) -> np.ndarray:
    out = []
    for i in range(0, len(imgs), batch):
        x = np.stack([prep(im, pad) for im in imgs[i:i + batch]])
        with _lock:
            out.append(_sess("image").run(None, {"pixel_values": x})[0])
    return np.concatenate(out) if out else np.zeros((0, 512), np.float32)


def embed_texts(texts: list[str]) -> np.ndarray:
    enc = _tok().encode_batch(texts)
    L = max(len(e.ids) for e in enc)
    ids = np.zeros((len(enc), L), np.int64)
    mask = np.zeros((len(enc), L), np.int64)
    for i, e in enumerate(enc):
        ids[i, :len(e.ids)] = e.ids
        mask[i, :len(e.ids)] = 1
    with _lock:
        return _sess("text").run(None, {"input_ids": ids, "attention_mask": mask})[0]
