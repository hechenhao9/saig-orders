"""Chinese-CLIP ViT-B/16 (OFA-Sys, MIT) on onnxruntime INT8: Chinese text <-> image embeddings, no torch needed.

Models: models/cnclip/{image_int8.onnx,text_int8.onnx,vocab.txt} made by tools/export_cnclip.py.
"""
from __future__ import annotations

import threading
import unicodedata
from functools import lru_cache
from pathlib import Path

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


class _WordPiece:
    """Pure-Python BERT WordPiece (lower-case, accents stripped, CJK characters split one by one).

    Fallback for machines where the `tokenizers` wheel is not installed; tests check it gives the same ids.
    """

    def __init__(self, vocab_file: Path, max_len: int = 52):
        self.vocab = {w: i for i, w in enumerate(vocab_file.read_text("utf-8").split("\n"))}  # not splitlines(): some entries are U+2028 / U+0085
        self.max_len = max_len

    @staticmethod
    def _is_cjk(ch: str) -> bool:
        c = ord(ch)
        return (0x4E00 <= c <= 0x9FFF or 0x3400 <= c <= 0x4DBF or 0x20000 <= c <= 0x2A6DF or 0x2A700 <= c <= 0x2B73F
                or 0x2B740 <= c <= 0x2B81F or 0x2B820 <= c <= 0x2CEAF or 0xF900 <= c <= 0xFAFF or 0x2F800 <= c <= 0x2FA1F)

    @staticmethod
    def _is_punct(ch: str) -> bool:
        c = ord(ch)
        return 33 <= c <= 47 or 58 <= c <= 64 or 91 <= c <= 96 or 123 <= c <= 126 or unicodedata.category(ch).startswith("P")

    def _words(self, text: str) -> list[str]:
        text = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
        words, cur = [], ""
        for ch in text:
            if ch in "\x00\ufffd" or (unicodedata.category(ch).startswith("C") and ch not in "\t\n\r"):
                continue
            if ch.isspace() or self._is_cjk(ch) or self._is_punct(ch):
                if cur:
                    words.append(cur)
                    cur = ""
                if not ch.isspace():
                    words.append(ch)
            else:
                cur += ch
        return words + ([cur] if cur else [])

    def _pieces(self, word: str) -> list[int]:
        if len(word) > 100:
            return [self.vocab["[UNK]"]]
        out, start = [], 0
        while start < len(word):
            end = len(word)
            while end > start:
                piece = ("##" if start else "") + word[start:end]
                if piece in self.vocab:
                    break
                end -= 1
            if end == start:
                return [self.vocab["[UNK]"]]
            out.append(self.vocab[piece])
            start = end
        return out

    def ids(self, text: str) -> list[int]:
        body = [i for w in self._words(text) for i in self._pieces(w)][:self.max_len - 2]
        return [self.vocab["[CLS]"], *body, self.vocab["[SEP]"]]


@lru_cache(maxsize=1)
def _tok():
    """text -> token ids. Uses the fast `tokenizers` package when present, the pure-Python WordPiece otherwise."""
    try:
        from tokenizers import BertWordPieceTokenizer
    except ImportError:
        return _WordPiece(DIR / "vocab.txt").ids
    t = BertWordPieceTokenizer(str(DIR / "vocab.txt"), lowercase=True)
    t.enable_truncation(52)
    return lambda text: t.encode(text).ids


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
    enc = [_tok()(t) for t in texts]
    L = max(len(e) for e in enc)
    ids = np.zeros((len(enc), L), np.int64)
    mask = np.zeros((len(enc), L), np.int64)
    for i, e in enumerate(enc):
        ids[i, :len(e)] = e
        mask[i, :len(e)] = 1
    with _lock:
        return _sess("text").run(None, {"input_ids": ids, "attention_mask": mask})[0]
