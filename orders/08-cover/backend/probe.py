"""Few-shot linear probe on Chinese-CLIP features for #08 (ridge regression to ±1, closed form, numpy only).

Two probes, one per kind:
- 全脸遮挡: [head crop, whole-person crop] of one person;
- 超大件包裹: [whole-person crop, whole picture].
Zero-shot text prompts alone confuse hats, hoods and ordinary backpacks with the two kinds (see README), so the
decision comes from these probes; the prompts are kept to explain in words what the picture looks like.
Weights live in cover_model.json (written by train_probe.py); without that file the engine falls back to zero-shot.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

LAMBDA = 0.1   # ridge strength
MARGIN = -0.2  # decision boundary on the ±1 regression output; below 0 on purpose: prefer a prompt, a person reviews it
SLOPE = 6.0    # maps the regression output to a 0–1 score with 0.5 at MARGIN
KINDS = {"全脸遮挡": ("head", "body"), "超大件包裹": ("body", "full")}


def unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v) + 1e-9)


def vector(kind: str, head: np.ndarray, body: np.ndarray, full: np.ndarray) -> np.ndarray:
    parts = {"head": head, "body": body, "full": full}
    return np.concatenate([unit(parts[k]) for k in KINDS[kind]])


def fit(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Ridge regression of labels (1 / 0) mapped to ±1; returns weights with the bias as the last element."""
    A = np.c_[X, np.ones(len(X))]
    return np.linalg.solve(A.T @ A + LAMBDA * np.eye(A.shape[1]), A.T @ (2.0 * y - 1.0))


def score(w: np.ndarray, x: np.ndarray) -> float:
    """0–1 score; 0.5 is the decision boundary."""
    s = float(x @ w[:-1] + w[-1])
    return float(1.0 / (1.0 + np.exp(-SLOPE * (s - MARGIN))))


def train(feats: list[dict], leave_out: int | None = None) -> dict[str, np.ndarray]:
    """feats: one item per sample picture: {"truth": label, "head": .., "body": .., "full": ..} (largest person)."""
    rows = [f for i, f in enumerate(feats) if i != leave_out]
    return {k: fit(np.stack([vector(k, f["head"], f["body"], f["full"]) for f in rows]),
                   np.array([float(f["truth"] == k) for f in rows])) for k in KINDS}


def save(model: dict[str, np.ndarray], path: Path, meta: dict) -> None:
    path.write_text(json.dumps({**meta, "weights": {k: [round(float(v), 5) for v in w] for k, w in model.items()}},
                               ensure_ascii=False), "utf-8")


def load(path: Path) -> dict[str, np.ndarray] | None:
    if not path.exists():
        return None
    return {k: np.asarray(w, np.float32) for k, w in json.loads(path.read_text("utf-8"))["weights"].items()}
