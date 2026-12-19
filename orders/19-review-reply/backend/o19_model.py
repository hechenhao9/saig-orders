"""第二位"评委"：在大众点评餐饮评价上训练的中文 RoBERTa 情感模型（uer/roberta-base-finetuned-dianping-chinese）。

运行只要 numpy：首次使用时从 Hugging Face 下载官方权重（约 400 MB，一次），不装 torch 也能把权重读出来，
转成 float16 存在 data/models/（约 200 MB），之后完全离线。模型只判断"正面 / 负面"（训练标签：1–3 星为负面，
4–5 星为正面），输出正面概率；好 / 中 / 差三分类由规则引擎和它合议。
下载失败或没装时返回 None，系统只用规则引擎，界面会注明。
"""
from __future__ import annotations

import io
import json
import os
import pickle
import threading
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
MDIR = Path(os.environ.get("SHOP_DATA", ROOT / "data")) / "models" / "review-roberta"
NAME_PATH = "uer/roberta-base-finetuned-dianping-chinese/resolve/main/"
# 国内网络连不上 huggingface.co 时自动换镜像；也可以用环境变量 HF_ENDPOINT 指定
MIRRORS = [os.environ.get("HF_ENDPOINT", "").rstrip("/"), "https://huggingface.co", "https://hf-mirror.com"]
REPO = MIRRORS[1] + "/" + NAME_PATH
NAME = "uer/roberta-base-finetuned-dianping-chinese"
_lock = threading.Lock()
_dl_lock = threading.Lock()      # 下载单独一把锁，不挡住只用规则引擎的请求
_model = None
_state = {"status": "未加载", "error": ""}


# ---------- read a PyTorch zip checkpoint without torch ----------

class _Storage:
    def __init__(self, key, dtype):
        self.key, self.dtype = key, dtype


def _rebuild(storage, offset, size, stride, *a):
    return ("T", storage, offset, tuple(size), tuple(stride))


class _Unpickler(pickle.Unpickler):
    def find_class(self, mod, name):
        if name == "_rebuild_tensor_v2":
            return _rebuild
        if mod == "collections" and name == "OrderedDict":
            import collections
            return collections.OrderedDict
        if mod.startswith("torch") and name.endswith("Storage"):
            return name
        if mod == "torch._utils" and name == "_rebuild_parameter":
            return lambda data, *a: data
        raise pickle.UnpicklingError(f"refuse {mod}.{name}")  # nothing else may be loaded

    def persistent_load(self, pid):
        _, stype, key, _loc, _n = pid
        dt = {"FloatStorage": np.float32, "HalfStorage": np.float16, "LongStorage": np.int64}[stype]
        return _Storage(key, dt)


def convert(bin_path: Path, out: Path) -> None:
    z = zipfile.ZipFile(bin_path)
    prefix = z.namelist()[0].split("/")[0]
    sd = _Unpickler(io.BytesIO(z.read(f"{prefix}/data.pkl"))).load()
    arrs = {}
    for k, v in sd.items():
        _, st, off, size, _stride = v
        buf = np.frombuffer(z.read(f"{prefix}/data/{st.key}"), dtype=st.dtype)
        n = int(np.prod(size)) if size else 1
        a = buf[off:off + n].reshape(size)
        arrs[k] = a.astype(np.float16) if a.dtype == np.float32 else a
    tmp = out.with_name(out.stem + ".part.npz")      # 先写临时文件再改名：别的请求不会读到写了一半的权重
    np.savez(tmp, **arrs)
    os.replace(tmp, out)


def ensure(download: bool = True) -> bool:
    w = MDIR / "weights.npz"
    if w.exists() and (MDIR / "vocab.txt").exists():
        return True
    if not download:
        return False
    MDIR.mkdir(parents=True, exist_ok=True)
    err = ""
    for base in [m for m in MIRRORS if m]:
        repo = base + "/" + NAME_PATH
        try:
            for f in ("vocab.txt", "config.json"):
                urllib.request.urlretrieve(repo + f, MDIR / f)
            tmp = MDIR / "pytorch_model.bin"
            _state["status"] = "下载中（约 400 MB，只需一次）"
            urllib.request.urlretrieve(repo + "pytorch_model.bin", tmp)
            convert(tmp, w)
            tmp.unlink()
            return True
        except Exception as e:
            err = f"{base}: {e}"
    _state.update(status="下载失败", error=err)
    return False


# ---------- tokenizer (BERT Chinese: one token per Han character) ----------

class Tok:
    def __init__(self, vocab: Path):
        self.v = {t: i for i, t in enumerate(vocab.read_text("utf-8").split("\n"))}
        self.unk = self.v["[UNK]"]

    def _wordpiece(self, w):
        out, s = [], 0
        while s < len(w):
            e, cur = len(w), None
            while s < e:
                sub = w[s:e] if s == 0 else "##" + w[s:e]
                if sub in self.v:
                    cur = sub
                    break
                e -= 1
            if cur is None:
                return [self.unk]
            out.append(self.v[cur])
            s = e
        return out

    def encode(self, text: str, max_len: int = 128) -> list[int]:
        ids, buf = [], ""
        for ch in text.lower():
            cp = ord(ch)
            cjk = 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF
            if ch.isspace() or cjk or not ch.isalnum():
                if buf:
                    ids += self._wordpiece(buf)
                    buf = ""
                if not ch.isspace():
                    ids.append(self.v.get(ch, self.unk))
            else:
                buf += ch
        if buf:
            ids += self._wordpiece(buf)
        return [self.v["[CLS]"]] + ids[:max_len - 2] + [self.v["[SEP]"]]


# ---------- BERT forward pass in numpy ----------

def _ln(x, g, b, eps=1e-12):
    m = x.mean(-1, keepdims=True)
    v = ((x - m) ** 2).mean(-1, keepdims=True)
    return (x - m) / np.sqrt(v + eps) * g + b


def _gelu(x):
    from math import sqrt
    return 0.5 * x * (1 + np.tanh(sqrt(2 / np.pi) * (x + 0.044715 * x ** 3)))


class Model:
    def __init__(self, d: Path):
        raw = np.load(d / "weights.npz")
        self.w = {k: (np.ascontiguousarray(raw[k].astype(np.float32).T) if raw[k].ndim == 2 and "embeddings" not in k
                      else raw[k].astype(np.float32)) for k in raw.files}
        self.tok = Tok(d / "vocab.txt")
        self.L = sum(1 for k in self.w if k.endswith("attention.self.query.weight"))

    def prob_positive(self, text: str) -> float:
        return self.batch([text])[0]

    def batch(self, texts: list[str], size: int = 32) -> list[float]:
        """Positive probability for many reviews at once (weights are read once per batch)."""
        return [float(p) for p in self.embed(texts, size)[1]]

    def embed(self, texts: list[str], size: int = 32):
        """(pooled sentence vectors [N,768], positive probabilities [N])."""
        vs, ps = [], []
        for k in range(0, len(texts), size):
            v, pr = self._batch(texts[k:k + size])
            vs.append(v)
            ps.append(pr)
        if not vs:
            return np.zeros((0, 768), np.float32), np.zeros(0, np.float32)
        return np.concatenate(vs), np.concatenate(ps)

    def _batch(self, texts: list[str]):
        w, p = self.w, "bert."
        seqs = [self.tok.encode(t) for t in texts]
        B, n = len(seqs), max(len(s) for s in seqs)
        ids = np.zeros((B, n), dtype=np.int64)
        mask = np.zeros((B, n), dtype=np.float32)
        for i, s in enumerate(seqs):
            ids[i, :len(s)] = s
            mask[i, :len(s)] = 1
        x = w[p + "embeddings.word_embeddings.weight"][ids] + w[p + "embeddings.position_embeddings.weight"][:n][None] \
            + w[p + "embeddings.token_type_embeddings.weight"][0]
        x = _ln(x, w[p + "embeddings.LayerNorm.weight"], w[p + "embeddings.LayerNorm.bias"])
        H, D = 12, x.shape[-1]
        dh = D // H
        bias = (1.0 - mask)[:, None, None, :] * -10000.0
        for i in range(self.L):
            q = f"{p}encoder.layer.{i}."
            lin = lambda t, name: (np.ascontiguousarray(t).reshape(-1, t.shape[-1]) @ w[q + name + ".weight"]  # noqa: E731
                                   + w[q + name + ".bias"]).reshape(t.shape[:-1] + (-1,))
            sp = lambda t: t.reshape(B, n, H, dh).transpose(0, 2, 1, 3)  # noqa: E731
            Q, K, V = sp(lin(x, "attention.self.query")), sp(lin(x, "attention.self.key")), sp(lin(x, "attention.self.value"))
            a = Q @ K.transpose(0, 1, 3, 2) / np.sqrt(dh) + bias
            a = np.exp(a - a.max(-1, keepdims=True))
            a /= a.sum(-1, keepdims=True)
            ctx = (a @ V).transpose(0, 2, 1, 3).reshape(B, n, D)
            x = _ln(x + lin(ctx, "attention.output.dense"), w[q + "attention.output.LayerNorm.weight"],
                    w[q + "attention.output.LayerNorm.bias"])
            h = _gelu(lin(x, "intermediate.dense"))
            x = _ln(x + lin(h, "output.dense"), w[q + "output.LayerNorm.weight"], w[q + "output.LayerNorm.bias"])
        pooled = np.tanh(x[:, 0] @ w[p + "pooler.dense.weight"] + w[p + "pooler.dense.bias"])
        logits = pooled @ w["classifier.weight"] + w["classifier.bias"]
        e = np.exp(logits - logits.max(-1, keepdims=True))
        return pooled, e[:, 1] / e.sum(-1)


def get(download: bool = False):
    """Return the loaded model, or None (rules only). download=True fetches it the first time."""
    global _model
    if os.environ.get("SHOP_REVIEW_MODEL") == "0":
        _state["status"] = "已关闭"
        return None
    if _model is not None:
        return _model
    if not ensure(False):
        # 权重还没到本机：页面请求（download=False）立即返回 None 走规则引擎，绝不等下载；
        # 只有后台线程 / 命令行（download=True）在这里下载，下载期间不占 _lock。
        if not download:
            if _state["status"] == "未加载":
                _state["status"] = "未下载（只用规则引擎）"
            return None
        with _dl_lock:
            if not ensure(True):
                return None
    with _lock:
        if _model is None:
            try:
                _model = Model(MDIR)
                _state.update(status="已加载", error="")
            except Exception as e:
                _state.update(status="加载失败", error=str(e))
    return _model


def state() -> dict:
    return {"name": NAME, **_state}


def import_local(bin_dir: Path) -> None:
    """Convert from a folder that already holds pytorch_model.bin + vocab.txt (offline install)."""
    MDIR.mkdir(parents=True, exist_ok=True)
    convert(bin_dir / "pytorch_model.bin", MDIR / "weights.npz")
    for f in ("vocab.txt", "config.json"):
        (MDIR / f).write_bytes((bin_dir / f).read_bytes())


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        import_local(Path(sys.argv[1]))
    m = get(download=True)
    print(state())
    if m:
        for t in ["鱼籽很足，下次还点", "太咸了，没法吃", "还行吧，一般"]:
            print(t, round(m.prob_positive(t), 3))
    _ = json
