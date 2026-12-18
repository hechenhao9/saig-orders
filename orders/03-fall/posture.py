"""Posture features from 17 COCO keypoints + box, and a small logistic model for 倒地 vs 站/走/坐/蹲."""
from __future__ import annotations

import math

import numpy as np

NOSE, LSH, RSH, LHIP, RHIP, LKNE, RKNE, LANK, RANK = 0, 5, 6, 11, 12, 13, 14, 15, 16
FEATS = ["aspect", "torso_tilt", "hip_ankle", "head_hip", "body_tilt", "spread", "kp_conf"]


def _mid(k, a, b, vmin=0.3):
    pa, pb = k[a], k[b]
    pts = [p for p in (pa, pb) if p[2] >= vmin]
    if not pts:
        return None
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def features(det: dict) -> list[float]:
    """Scale-free features. Angles in degrees from vertical (0 = upright, 90 = horizontal)."""
    x1, y1, x2, y2 = det["box"]
    w, h = max(1.0, x2 - x1), max(1.0, y2 - y1)
    k = det.get("kpts") or [[0, 0, 0]] * 17
    sh, hip = _mid(k, LSH, RSH), _mid(k, LHIP, RHIP)
    ank = _mid(k, LANK, RANK) or _mid(k, LKNE, RKNE)
    head = (k[NOSE][0], k[NOSE][1]) if k[NOSE][2] >= 0.3 else sh
    diag = math.hypot(w, h)

    def tilt(a, b):  # angle of segment a->b from vertical
        if not a or not b:
            return 45.0
        dx, dy = b[0] - a[0], b[1] - a[1]
        return math.degrees(math.atan2(abs(dx), abs(dy) + 1e-6))

    torso = tilt(hip, sh)
    body = tilt(ank, head)
    # vertical drop from hips to feet relative to body size: large when standing/sitting, ~0 when lying
    hip_ankle = ((ank[1] - hip[1]) / diag) if hip and ank else 0.2
    head_hip = ((hip[1] - head[1]) / diag) if hip and head else 0.2  # >0 when head above hips
    vis = [p for p in k if p[2] >= 0.3]
    if len(vis) >= 3:
        xs, ys = [p[0] for p in vis], [p[1] for p in vis]
        spread = math.log((max(xs) - min(xs) + 1) / (max(ys) - min(ys) + 1))
    else:
        spread = math.log(w / h)
    return [math.log(w / h), torso / 90, hip_ankle, head_hip, body / 90, spread,
            float(np.mean([p[2] for p in k]))]


class Logistic:
    def __init__(self, w=None, b=0.0, mu=None, sd=None):
        self.w, self.b, self.mu, self.sd = w, b, mu, sd

    def fit(self, X, y, l2=0.05, it=4000, lr=0.1):
        X = np.asarray(X, float)
        y = np.asarray(y, float)
        self.mu, self.sd = X.mean(0), X.std(0) + 1e-6
        Z = (X - self.mu) / self.sd
        w = np.zeros(Z.shape[1])
        b = 0.0
        for _ in range(it):
            p = 1 / (1 + np.exp(-(Z @ w + b)))
            g = p - y
            w -= lr * (Z.T @ g / len(y) + l2 * w)
            b -= lr * g.mean()
        self.w, self.b = w, b
        return self

    def prob(self, x):
        z = (np.asarray(x, float) - self.mu) / self.sd
        return float(1 / (1 + np.exp(-(z @ self.w + self.b))))

    def to_json(self):
        return {"feats": FEATS, "w": self.w.tolist(), "b": self.b, "mu": self.mu.tolist(), "sd": self.sd.tolist()}

    @classmethod
    def from_json(cls, d):
        return cls(np.array(d["w"]), d["b"], np.array(d["mu"]), np.array(d["sd"]))
