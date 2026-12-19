"""Tiny L2-regularised logistic regression in numpy (no scikit-learn needed), JSON-serialisable."""
from __future__ import annotations

import numpy as np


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
        return {"w": self.w.tolist(), "b": self.b, "mu": self.mu.tolist(), "sd": self.sd.tolist()}

    @classmethod
    def from_json(cls, d):
        return cls(np.array(d["w"]), d["b"], np.array(d["mu"]), np.array(d["sd"]))
