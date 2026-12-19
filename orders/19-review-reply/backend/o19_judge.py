"""一次给一批评价下结论：规则引擎 + 点评模型 + 合议层；星级（有的话）和食品安全词做最后把关。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))
import o19_classify as C  # noqa: E402
import o19_head as Hd  # noqa: E402
import o19_model as M  # noqa: E402

ORDER = ["差评", "中评", "好评"]


def judge(texts: list[str], stars: list[int | None] | None = None, use_model: bool = True) -> list[dict]:
    stars = stars or [None] * len(texts)
    m = M.get(download=False) if use_model else None
    head = Hd.get() if m else None
    if m:
        emb, probs = m.embed(texts)
        P = head.proba(texts, emb) if head is not None and len(texts) else None
    else:
        probs, P = [None] * len(texts), None
    out = []
    for i, t in enumerate(texts):
        p = None if probs[i] is None else float(probs[i])
        if P is None:
            r = C.fuse(t, stars[i], p)
            r["engine"] = "规则+模型" if p is not None else "规则"
        else:
            rr = C.rules(t, stars[i])
            hp = P[i]
            label = Hd.LABELS[int(hp.argmax())]
            conf = float(hp.max())
            why = list(rr["why"]) + [f"模型正面概率 {p:.2f}", f"合议：好 {hp[0]:.2f} / 中 {hp[1]:.2f} / 差 {hp[2]:.2f}"]
            review = conf < 0.6
            if rr["label"] != label and rr["conf"] >= 0.85:
                review = True
                why.append(f"规则判{rr['label']}，合议判{label}")
            if C.urgent(t) and label != "差评":
                label, review = "差评", True
                why.append("提到食品安全问题，按差评优先处理")
            if stars[i]:
                s = "好评" if stars[i] >= 4 else "中评" if stars[i] == 3 else "差评"
                gap = abs(ORDER.index(s) - ORDER.index(label))
                if gap == 2:
                    review = True
                    why.append(f"星级 {stars[i]} 与文字相反")
                elif stars[i] <= 2 and label == "中评":
                    label = "差评"
                    why.append(f"给了 {stars[i]} 星，按差评处理")
            r = {"label": label, "conf": round(conf, 2), "why": why, "review": review, "aspects": C.aspects(t),
                 "urgent": C.urgent(t), "engine": "规则+模型+合议"}
        r["p_pos"] = None if p is None else round(p, 3)
        out.append(r)
    return out
