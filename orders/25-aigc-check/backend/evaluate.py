"""#25 显式标识识别自测：python orders/25-aigc-check/backend/evaluate.py

- own40：本仓库 make_testset.py 生成的 40 张（20 正 / 20 负，含迷惑文字和只有隐式标识的图），真值见 manifest.json
- external_37chengshan：37chengshan/saig-25-aigc-label-checker 自带的 20 张测试图（MIT），按文件名 pos_/neg_ 判真值
结果写入 eval_results.json。“疑似”按“无”计（它不会被当成已加标识放行，但也不算误报）。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE / "backend"))
import engine  # noqa: E402
from common.moyi import aigc  # noqa: E402


def run_set(name: str, items: list[tuple[Path, bool, bool | None]]):
    rows, ok = [], 0
    for path, truth, implicit_truth in items:
        r = engine.detect_explicit(path)
        imp = aigc.read_any(path)["has_implicit_mark"]
        pred = r["verdict"] == "有"
        good = pred == truth
        ok += good
        rows.append({"file": path.name, "truth": truth, "verdict": r["verdict"], "correct": good, "ms": r["ms"],
                     "hit": (r["hits"][0]["text"] + "@" + r["hits"][0]["region"]) if r["hits"] else "",
                     "implicit_read": imp, "implicit_truth": implicit_truth})
    n = len(items)
    tp = sum(1 for x in rows if x["truth"] and x["verdict"] == "有")
    fp = sum(1 for x in rows if not x["truth"] and x["verdict"] == "有")
    summ = {"set": name, "n": n, "correct": ok, "accuracy": round(ok / n, 4), "recall": round(tp / max(1, sum(x["truth"] for x in rows)), 4),
            "false_positive": fp, "avg_ms": round(sum(x["ms"] for x in rows) / n), "max_ms": max(x["ms"] for x in rows),
            "implicit_agree": sum(1 for x in rows if x["implicit_truth"] is None or x["implicit_read"] == x["implicit_truth"])}
    return summ, rows


def main():
    t = time.time()
    own = HERE / "testset" / "own40"
    man = json.loads((own / "manifest.json").read_text("utf-8"))
    s1, r1 = run_set("own40", [(own / m["file"], m["explicit"], m["implicit"]) for m in man])
    ext = HERE / "testset" / "external_37chengshan"
    files = sorted(p for p in ext.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
    s2, r2 = run_set("external_37chengshan", [(p, p.name.startswith("pos_"), None) for p in files])
    for s in (s1, s2):
        print(f"[{s['set']}] {s['correct']}/{s['n']} 正确  召回 {s['recall']:.0%}  误报 {s['false_positive']}  平均 {s['avg_ms']} ms  最长 {s['max_ms']} ms")
    for r in r1 + r2:
        if not r["correct"]:
            print("  错:", r)
    (HERE / "eval_results.json").write_text(json.dumps({"summary": [s1, s2], "own40": r1, "external_37chengshan": r2,
                                                       "seconds": round(time.time() - t, 1)}, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
