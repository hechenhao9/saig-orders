"""#27 实测：导师随机改 5 处，看能找出几处（python orders/27-quote-check/backend/evaluate.py → eval_results.json）。

对两个示例项目（SAIG 主会场开幕式、滨江多功能厅答谢会）的报价单，各做 200 次：每次从 15 种“导师式改错”里
随机抽 5 种、随机挑行改掉，再交给核算器（对照项目物料清单）。命中 = 在被改的那一行 / 那一个合计格上报出对应类型的错误。
另测：原始报价单（无错）的误报数、外部版式样例表（6 处已知错）的检出。
"""
import collections
import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))

from fengniao import quote_check as qc, store, xlsx  # noqa: E402

N = 200


def main():
    store.ensure_samples()
    out = {"trials_per_project": N, "errors_per_trial": 5, "mutations": qc.MUT_NAMES, "projects": {}}
    all_found = all_inj = all_ok4 = all_5 = 0
    per_mut = collections.Counter()
    per_mut_hit = collections.Counter()
    times = []
    for pid in ("demo-saig-hall", "demo-riverside-hall"):
        p = store.load(pid)
        pts = qc.points_from_project(p)
        _, clean = qc.run(xlsx.quote_xlsx(p), "clean.xlsx", pts)
        found = inj = ok4 = five = 0
        for seed in range(N):
            q, key = qc.inject(p["quote"], 5, seed=seed)
            t0 = time.perf_counter()
            _, res = qc.run(qc.quote_bytes(q, "考题"), "exam.xlsx", pts)
            times.append(time.perf_counter() - t0)
            hits = qc.found(key, res)
            found += sum(hits)
            inj += len(key)
            ok4 += sum(hits) >= 4
            five += sum(hits) == len(key)
            for k, h in zip(key, hits):
                per_mut[k["mutation"]] += 1
                per_mut_hit[k["mutation"]] += h
        out["projects"][pid] = {"name": p["name"], "lines": len(p["quote"]["lines"]), "clean_errors": clean["counts"]["error"],
                                "clean_warnings": clean["counts"]["warn"], "injected": inj, "found": found,
                                "found_rate": round(found / inj, 4), "trials_ge4_of5": round(ok4 / N, 4), "trials_5_of5": round(five / N, 4)}
        all_found += found
        all_inj += inj
        all_ok4 += ok4
        all_5 += five
    out["overall"] = {"injected": all_inj, "found": all_found, "found_rate": round(all_found / all_inj, 4),
                      "trials_ge4_of5": round(all_ok4 / (2 * N), 4), "trials_5_of5": round(all_5 / (2 * N), 4),
                      "median_ms": round(statistics.median(times) * 1000, 1), "max_ms": round(max(times) * 1000, 1)}
    out["per_mutation"] = {m: {"name": qc.MUT_NAMES[m], "n": per_mut[m], "found": per_mut_hit[m],
                               "rate": round(per_mut_hit[m] / per_mut[m], 4) if per_mut[m] else None} for m in qc.MUTATIONS}
    s = HERE / "samples" / "外部版式报价单_含错.xlsx"
    if s.exists():
        p = store.load("demo-saig-hall")
        _, res = qc.run(s.read_bytes(), s.name, qc.points_from_project(p))
        types = {i["type"] for i in res["issues"] if i["severity"] == "error"}
        expect = {"易拉宝合价": "AMOUNT", "地贴规格": "AMOUNT", "会议椅单价": "PRICE", "漏项茶歇台": "MISSING", "税率13%": "TAX_RATE", "大写": "DAXIE"}
        out["external_sample"] = {"file": s.name, "known_errors": len(expect), "found_types": sorted(types),
                                  "found": sum(1 for t in expect.values() if t in types)}
        c = HERE / "samples" / "外部版式报价单.csv"
        _, res = qc.run(c.read_bytes(), c.name, qc.points_from_project(p))
        out["external_csv_clean_errors"] = res["counts"]["error"]
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    print(json.dumps(out["overall"], ensure_ascii=False), json.dumps(out["projects"], ensure_ascii=False))
    for m, v in out["per_mutation"].items():
        print(f"  {v['name']}: {v['found']}/{v['n']}")
    print(out.get("external_sample"), "csv clean errors:", out.get("external_csv_clean_errors"))


if __name__ == "__main__":
    main()
