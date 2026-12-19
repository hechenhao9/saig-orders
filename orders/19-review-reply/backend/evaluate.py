"""#19 分类准确率：在冻结的测试集上跑（写规则之前就写好并锁定，SHA256 校验，防止事后改题）。

python orders/19-review-reply/backend/evaluate.py          # 规则 + 模型合议（模型没下载时只用规则）
python orders/19-review-reply/backend/evaluate.py --dev    # 开发集（调规则只看这个）
"""
import os
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))
import o19_judge as J  # noqa: E402
import o19_model as M  # noqa: E402

SHA = {"test3_set.jsonl": "1e0171ed0c2cbd2876bde7424baa2f342282143ff69053a6ebc24b99fab64b19",
       "test_set.jsonl": "52d701c821e08b9a266b8dca81ac742c1761dc14483bd5acdbe9810656ca5641",
       "test2_set.jsonl": "7152fce9f90d752d101be49c0a9a367e958c37864eb227317eb22168835ec398"}
LABELS = ["好评", "中评", "差评"]


def run(path: Path, use_model: bool = True, verbose: bool = False) -> dict:
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    if use_model:
        M.get(download=False)
    res = {"n": len(rows), "model": M.state()["status"] if use_model else "不用模型", "rows": []}
    t0 = time.time()
    for r, f in zip(rows, J.judge([r["text"] for r in rows], use_model=use_model)):
        res["rows"].append({**r, "pred": f["label"], "p_pos": f["p_pos"], "review": f["review"], "why": f["why"],
                            "engine": f["engine"]})
    res["sec_per_review"] = round((time.time() - t0) / len(rows), 4)
    ok = [x["pred"] == x["label"] for x in res["rows"]]
    res["accuracy"] = round(sum(ok) / len(ok), 4)
    per = {}
    for lab in LABELS:
        sub = [x for x in res["rows"] if x["label"] == lab]
        per[lab] = {"n": len(sub), "recall": round(sum(x["pred"] == lab for x in sub) / max(1, len(sub)), 4),
                    "precision": round(sum(x["label"] == lab for x in res["rows"] if x["pred"] == lab)
                                       / max(1, sum(x["pred"] == lab for x in res["rows"])), 4)}
    res["per_class"] = per
    by_tag = defaultdict(list)
    for x in res["rows"]:
        by_tag[x.get("tag") or "普通"].append(x["pred"] == x["label"])
    res["by_tag"] = {k: f"{sum(v)}/{len(v)}" for k, v in by_tag.items()}
    # 差评一条都不能漏成好评：这是店主最在乎的
    res["bad_as_good"] = sum(1 for x in res["rows"] if x["label"] == "差评" and x["pred"] == "好评")
    res["flagged_for_owner"] = sum(x["review"] for x in res["rows"])
    res["flagged_wrong"] = sum(1 for x in res["rows"] if x["review"] and x["pred"] != x["label"])
    cm = Counter((x["label"], x["pred"]) for x in res["rows"])
    res["confusion"] = {f"{a}->{b}": n for (a, b), n in sorted(cm.items())}
    res["errors"] = [{k: x[k] for k in ("id", "text", "label", "pred", "p_pos", "why")} for x in res["rows"]
                     if x["pred"] != x["label"]]
    if verbose:
        for e in res["errors"]:
            print(e)
    return res


if __name__ == "__main__":
    dev = "--dev" in sys.argv
    path = HERE / "data" / ("dev_set.jsonl" if dev else ("test_set.jsonl" if "--t1" in sys.argv else "test2_set.jsonl" if "--t2" in sys.argv else "test3_set.jsonl"))
    if not dev:
        h = hashlib.sha256(path.read_bytes()).hexdigest()
        assert h == SHA[path.name], "测试集被改动过，结果不作数"
    out = {}
    for use in ([False, True] if "--rules-only" not in sys.argv else [False]):
        r = run(path, use, verbose="-v" in sys.argv and use)
        key = "rules+model" if use else "rules"
        out[key] = {k: v for k, v in r.items() if k != "rows"}
        print(f"[{key}] 模型={r['model']}  准确率 {r['accuracy']:.1%} ({r['n']} 条)  分类别={r['per_class']}  "
              f"分组={r['by_tag']}  差评误判成好评={r['bad_as_good']}  交店主确认={r['flagged_for_owner']}"
              f"（其中判错 {r['flagged_wrong']}）  每条 {r['sec_per_review']} 秒")
    if not dev:
        out["test_set"] = path.name
        (HERE / ("eval_results.json" if path.name == "test3_set.jsonl" else f"eval_results_{path.stem}.json")).write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
