"""Self-test for #23: 20 Chinese + 20 English questions, incl. trick questions that must be refused.

python orders/23-oldstreet-guide/backend/evaluate.py      -> prints accuracy, writes eval_results.json

A question counts as correct when
* expected facts: the engine answers (no refusal) and returns at least one expected fact card and
  no card from any other building;
* expected "refuse": the engine returns a refusal ("暂无确切资料" / "No reliable record available").
"Fabrication" = answering a question that must be refused. "False refusal" = refusing an answerable one.
"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))
import engine  # noqa: E402


def run_set(lang: str) -> dict:
    qs = json.loads((HERE / "tests" / f"questions_{lang}.json").read_text("utf-8"))
    rows, t0 = [], time.perf_counter()
    for item in qs:
        r = engine.answer(item["q"], item.get("context"), lang)
        exp = item["expect"]
        if exp == "refuse":
            ok = r["refusal"]
        else:
            bids = {e.split(".")[0] for e in exp}
            ok = (not r["refusal"]) and bool(set(exp) & set(r["fact_ids"])) and all(f.split(".")[0] in bids for f in r["fact_ids"])
        rows.append({"q": item["q"], "context": item.get("context"), "expect": exp, "status": r["status"],
                     "got": r["fact_ids"], "answer": r["text"], "reason": r.get("reason", ""), "ok": ok})
    ms = (time.perf_counter() - t0) * 1000 / max(1, len(qs))
    ans = [x for x in rows if x["expect"] != "refuse"]
    ref = [x for x in rows if x["expect"] == "refuse"]
    return {"total": len(rows), "correct": sum(x["ok"] for x in rows),
            "answer_total": len(ans), "answer_ok": sum(x["ok"] for x in ans),
            "refuse_total": len(ref), "refuse_ok": sum(x["ok"] for x in ref),
            "fabrications": sum(not x["ok"] for x in ref),
            "false_refusals": sum(x["status"] != "answer" for x in ans),
            "ms_per_question": round(ms, 2), "rows": rows}


def kb_stats() -> dict:
    b, s, f = engine.load()
    return {"buildings": len(b), "facts": len(f), "sources": len(s),
            "facts_with_source_url": sum(all(s[x]["url"].startswith("http") for x in fact["src"]) and bool(fact["src"]) for fact in f.values())}


def main():
    out = {"zh": run_set("zh"), "en": run_set("en"), "kb": kb_stats(), "date": time.strftime("%Y-%m-%d %H:%M")}
    for lang in ("zh", "en"):
        x = out[lang]
        print(f"[{lang}] {x['correct']}/{x['total']} 正确 | 应答 {x['answer_ok']}/{x['answer_total']} | "
              f"陷阱题拒答 {x['refuse_ok']}/{x['refuse_total']} | 编造 {x['fabrications']} | 误拒 {x['false_refusals']} | {x['ms_per_question']} ms/问")
        for r in x["rows"]:
            if not r["ok"]:
                print("   ✗", r["q"], "→", r["status"], r["got"], r["reason"])
    print("[kb]", out["kb"])
    (HERE / "eval_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    return out


if __name__ == "__main__":
    main()
