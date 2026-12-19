"""语音记账准确率：samples/ 里每条录音 → 本机识别 → 拆账，和标准答案逐笔比对。

一笔算对 = 收支类型、品名、数量（有的话）、金额全部正确；一句算对 = 这句里每一笔都对、没有多出来的账、日期对。
用法：python orders/18-voice-ledger/backend/evaluate.py      结果写入 eval_results.json
"""
import json
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

import soundfile as sf  # noqa: E402

from shop import db  # noqa: E402

import o18_asr as asr  # noqa: E402
import o18_parse as P  # noqa: E402


def same(e, x) -> bool:
    if e["kind"] != x["kind"] or e["item"] != x["item"]:
        return False
    if x["qty"] is not None and (e.get("qty") is None or abs(float(e["qty"]) - x["qty"]) > 1e-6):
        return False
    return e.get("amount") is not None and abs(e["amount"] - round(x["amount"] * 100)) <= 1


def seed_menu() -> list[dict]:
    """The test answers assume the sample menu prices, so score against it, not the owner's edited menu."""
    keys = ["name", "category", "price", "unit", "descr", "spicy", "veg", "signature", "allergens", "aliases"]
    return [{"id": i + 1, **dict(zip(keys, m))} for i, m in enumerate(db.MENU_SEED)]


def run(text_only: bool = False) -> dict:
    cases = json.loads((HERE / "samples" / "cases.json").read_text("utf-8"))
    menu = seed_menu()
    today = date(2026, 12, 18)
    rows, ok_sent, ok_ent, n_ent, asr_t = [], 0, 0, 0, []
    for c in cases:
        if text_only:
            text = c["text"]
        else:
            x, sr = sf.read(HERE / "samples" / c["wav"], dtype="float32")
            t = asr.transcribe(x, sr)
            text = t["text"]
            asr_t.append(t["seconds"])
        r = P.parse(text, menu, today)
        got = r["entries"]
        hit = [any(same(g, x) for g in got) for x in c["expect"]]
        date_ok = r["date"] == (today - timedelta(days=c.get("days_ago", 0))).isoformat()
        sent_ok = all(hit) and len(got) == len(c["expect"]) and date_ok
        ok_sent += sent_ok
        ok_ent += sum(hit)
        n_ent += len(c["expect"])
        rows.append({"wav": c.get("wav"), "say": c["text"], "heard": text, "ok": sent_ok, "date_ok": date_ok,
                     "voice": c.get("voice"), "speed": c.get("speed"),
                     "parsed": [{k: g.get(k) for k in ("kind", "item", "qty", "unit", "amount")} for g in got],
                     "expect": c["expect"]})
    res = {"mode": "文字直接解析" if text_only else "合成录音→本机识别→解析", "sentences": len(cases),
           "sentences_ok": ok_sent, "sentence_accuracy": round(ok_sent / len(cases) * 100, 1),
           "entries": n_ent, "entries_ok": ok_ent, "entry_accuracy": round(ok_ent / n_ent * 100, 1),
           "asr_seconds_avg": round(sum(asr_t) / len(asr_t), 2) if asr_t else None,
           "asr_seconds_max": max(asr_t) if asr_t else None,
           "first10_ok": sum(r["ok"] for r in rows[:10]), "rows": rows}
    return res


if __name__ == "__main__":
    out = {"time": time.strftime("%Y-%m-%d %H:%M"), "asr_model": asr.MODEL_DIR.name,
           "note": "测试录音由语音合成生成（30 种不同人声、语速 0.9–1.1、加轻微底噪），不是真人录音",
           "voice": run(False), "text": run(True)}
    for k in ("voice", "text"):
        r = out[k]
        print(f"{r['mode']}：{r['sentences_ok']}/{r['sentences']} 句全对（{r['sentence_accuracy']}%），"
              f"{r['entries_ok']}/{r['entries']} 笔对（{r['entry_accuracy']}%）")
    for row in out["voice"]["rows"]:
        if not row["ok"]:
            print("  ✗", row["say"], "→ 听成", row["heard"], "→", row["parsed"])
    name = "eval_results.json" if asr.MODEL_DIR.name == "asr-paraformer-zh-small" else "eval_results_large.json"
    print("模型：", asr.MODEL_DIR.name, "→", name)
    (HERE / name).write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
