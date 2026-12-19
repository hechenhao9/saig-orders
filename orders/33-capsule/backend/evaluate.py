"""#33 评测：5 段虚构对话 → 原话保留率、是否一字不漏、预计完成用时。写入 eval_results.json。

    python orders/33-capsule/backend/evaluate.py

成文用的是浏览器里同一份 frontend/composer.js（通过 Node 运行）。用时是按输入速度估算的：
读题 4 秒/题；打字 0.7 字/秒（手机拼音的常见速度），语音 3 字/秒 + 每次 3 秒起停；
看信并核对 25 秒、配图 10 秒、设口令并确认 25 秒。
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))
import capsule_core as core  # noqa: E402

SPEED = {"typing": 0.7, "voice": 3.0}
FIXED = {"读信核对": 25, "配图": 10, "设口令并确认": 25}


def main():
    node = core.find_node()
    if not node:
        sys.exit("需要 Node（或已安装 Playwright 自带的 Node）来运行 frontend/composer.js")
    convs = json.loads((HERE / "samples" / "conversations.json").read_text("utf-8"))
    out = subprocess.run([node, str(HERE / "tests" / "compose_check.js")], input=json.dumps(convs, ensure_ascii=False),
                         capture_output=True, text=True, encoding="utf-8", check=True)
    res = json.loads(out.stdout)
    rows = []
    for c, r in zip(convs, res):
        typed = sum(core_len(v) for v in list(c["answers"].values()) + list(c.get("follow", {}).values()))
        n_turns = 5 + len(c.get("follow", {}))
        est = {m: round(4 * n_turns + typed / SPEED[m] + (3 * n_turns if m == "voice" else 0) + sum(FIXED.values()))
               for m in SPEED}
        secs = est[c["input"]]
        rows.append({
            "id": c["id"], "who": c["who"], "input": c["input"], "user_chars": typed,
            "retention": round(r["stats"]["retention"], 4), "letter_user_chars": r["stats"]["userChars"],
            "glue_chars": r["stats"]["glueChars"], "person_adjust_chars": r["stats"]["adjChars"],
            "filler_chars_removed": r["removed_filler_chars"],
            "all_user_words_kept_in_order": all(s["cleaned"] == s["from_letter"] for s in r["sections"]),
            "est_seconds": secs, "within_3_min": secs <= 180, "est_seconds_typing": est["typing"], "est_seconds_voice": est["voice"], "compose_ms": round(r["compose_ms"], 2),
            "letter": r["letter"],
        })
    summary = {
        "conversations": len(rows),
        "retention_min": min(x["retention"] for x in rows),
        "retention_mean": round(sum(x["retention"] for x in rows) / len(rows), 4),
        "all_ge_85pct": all(x["retention"] >= 0.85 for x in rows),
        "all_words_kept": all(x["all_user_words_kept_in_order"] for x in rows),
        "est_seconds_max": max(x["est_seconds"] for x in rows),
        "within_3_min_as_answered": sum(x["within_3_min"] for x in rows),
        "within_3_min_if_voice": sum(x["est_seconds_voice"] <= 180 for x in rows),
        "within_3_min_if_typing": sum(x["est_seconds_typing"] <= 180 for x in rows),
        "time_model": {"read_per_question_s": 4, "chars_per_s": SPEED, "voice_overhead_s": 3, **FIXED},
    }
    (HERE / "eval_results.json").write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2), "utf-8")
    for x in rows:
        print(f'{x["id"]:8s} 保留率 {x["retention"]*100:5.1f}%  原话不漏 {x["all_user_words_kept_in_order"]}  预计 {x["est_seconds"]:3d}s（打字 {x["est_seconds_typing"]}s / 语音 {x["est_seconds_voice"]}s） 成文 {x["compose_ms"]}ms')
    print(json.dumps(summary, ensure_ascii=False))


def core_len(s):
    return sum(1 for ch in s or "" if ch.isalnum())


if __name__ == "__main__":
    main()
