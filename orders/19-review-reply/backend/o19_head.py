"""合议层：把"规则引擎的判断和计数"与"点评模型的句向量"拼起来，用一个很小的三分类器（逻辑回归）给出好 / 中 / 差。

只用开发集训练（data/dev_set.jsonl 和 data/test_set.jsonl —— 后者第一轮测完后已转为开发集，README 里写明），
冻结的盲测集 data/test3_set.jsonl 从不参与训练或调参。训练好的权重 data/head.npz 只有几十 KB，随仓库发布。
python orders/19-review-reply/backend/o19_head.py   # 重新训练（交叉验证选正则强度）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))
import o19_classify as C  # noqa: E402

LABELS = ["好评", "中评", "差评"]
HEAD = HERE / "data" / "head.npz"
TRAIN = ["dev_set.jsonl", "test_set.jsonl"]
VALID = ["test2_set.jsonl"]


def rule_features(text: str) -> np.ndarray:
    r = C.rules(text)
    tot, after = C._LAST.get("tot", {}), C._LAST.get("after", {})
    keys = ["pos", "neg", "strong", "mild", "mid"]
    f = [r["label"] == lab for lab in LABELS] + [r["conf"], "反讽句式" in r["why"], C.urgent(text),
                                                bool(C._LAST.get("concession"))]
    f += [np.log1p(tot.get(k, 0)) for k in keys] + [np.log1p(after.get(k, 0)) for k in keys]
    f += [min(len(text), 60) / 30]
    return np.array(f, dtype=np.float32)


RULE_SCALE = 1.0


def features(texts: list[str], emb: np.ndarray, scale: float | None = None) -> np.ndarray:
    rf = np.stack([rule_features(t) for t in texts])
    return np.concatenate([emb, rf * (RULE_SCALE if scale is None else scale)], axis=1)


def _fit(X, y, lam, iters=600, lr=0.5):
    n, d = X.shape
    W = np.zeros((d, 3), np.float64)
    b = np.zeros(3)
    Y = np.eye(3)[y]
    for _ in range(iters):
        z = X @ W + b
        z -= z.max(1, keepdims=True)
        P = np.exp(z)
        P /= P.sum(1, keepdims=True)
        G = P - Y
        W -= lr * (X.T @ G / n + lam * W)
        b -= lr * G.mean(0)
    return W, b


def _norm(X, mu=None, sd=None):
    if mu is None:
        mu, sd = X.mean(0), X.std(0) + 1e-6
    return (X - mu) / sd, mu, sd


class Head:
    def __init__(self, path: Path = HEAD):
        z = np.load(path)
        self.W, self.b, self.mu, self.sd = z["W"], z["b"], z["mu"], z["sd"]
        self.scale = float(z["scale"]) if "scale" in z.files else 1.0

    def proba(self, texts: list[str], emb: np.ndarray) -> np.ndarray:
        X = (features(texts, emb, self.scale) - self.mu) / self.sd
        z = X @ self.W + self.b
        z -= z.max(1, keepdims=True)
        P = np.exp(z)
        return P / P.sum(1, keepdims=True)


_head = None


def get():
    global _head
    if _head is None and HEAD.exists():
        _head = Head()
    return _head


def _load(files):
    rows = []
    for f in files:
        rows += [json.loads(line) for line in (HERE / "data" / f).read_text("utf-8").splitlines() if line.strip()]
    return [r["text"] for r in rows], np.array([LABELS.index(r["label"]) for r in rows])


def train():
    """Pick the rule-feature weight and regularisation on a held-out validation set (test2, never used for rules
    tuning after its first measurement), then refit on all development data. test3 stays untouched."""
    import o19_model as M
    m = M.get(download=True)
    tr_t, tr_y = _load(TRAIN)
    va_t, va_y = _load(VALID)
    tr_e, _ = m.embed(tr_t)
    va_e, _ = m.embed(va_t)
    best = None
    for scale in [0.0, 0.3, 1.0, 3.0]:
        Xtr, mu, sd = _norm(features(tr_t, tr_e, scale).astype(np.float64))
        Xva = (features(va_t, va_e, scale) - mu) / sd
        for lam in [0.003, 0.01, 0.03, 0.1]:
            W, b = _fit(Xtr, tr_y, lam)
            acc = ((Xva @ W + b).argmax(1) == va_y).mean()
            print(f"规则权重 {scale}  正则 {lam}: 验证集准确率 {acc:.3f}")
            if best is None or acc > best[2]:
                best = (scale, lam, acc)
    scale, lam, acc = best
    all_t, all_y = tr_t + va_t, np.concatenate([tr_y, va_y])
    all_e = np.concatenate([tr_e, va_e])
    X, mu, sd = _norm(features(all_t, all_e, scale).astype(np.float64))
    W, b = _fit(X, all_y, lam)
    np.savez(HEAD, W=W.astype(np.float32), b=b.astype(np.float32), mu=mu.astype(np.float32), sd=sd.astype(np.float32),
             lam=lam, scale=scale, n=len(all_y), valid_acc=acc)
    print(f"选 规则权重={scale} 正则={lam}（验证 {acc:.3f}），用全部 {len(all_y)} 条开发数据重训，已保存 {HEAD.name}")


if __name__ == "__main__":
    train()
