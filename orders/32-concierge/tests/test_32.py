"""pytest for #32: retrieval accuracy, language, hand-off flow, ID redaction, sources, ad-law wording."""
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
os.environ["CONCIERGE_DB"] = str(Path(tempfile.mkdtemp()) / "test.db")
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as appmod  # noqa: E402
import engine  # noqa: E402
import evaluate  # noqa: E402
import kb  # noqa: E402

client = TestClient(appmod.app)
QS = json.loads((HERE / "eval_questions.json").read_text("utf-8"))


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_twenty_questions_accuracy(lang):
    ok = sum(engine.answer(it["q"])["intent"] == it["expected"] for it in QS[lang])
    assert ok >= 19, f"{lang}: {ok}/20"


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_answers_in_question_language(lang):
    for it in QS[lang]:
        a = engine.answer(it["q"])
        assert a["lang"] == lang
        has_cjk = bool(engine._CJK.search(a["answer"]))
        if lang == "en":
            # English answers may quote a Chinese address for the taxi driver, nothing else
            assert not has_cjk or a["intent"] == "address", it["q"]
        else:
            assert has_cjk


def test_kb_examples_all_hit_their_own_intent():
    for e in kb.FAQ:
        for q in e["qz"] + e["qe"]:
            assert engine.answer(q)["intent"] == e["id"], q


def test_out_of_scope_goes_to_human():
    for q in ["今天天气怎么样", "what's the weather tomorrow", "who won the football"]:
        a = engine.answer(q)
        assert a["intent"] == "unknown" and a["handoff"]


@pytest.mark.parametrize("q", ["今晚还有空房吗", "How much is a suite tonight?", "我要投诉", "I'd like a refund"])
def test_realtime_and_money_questions_hand_off(q):
    assert engine.answer(q)["handoff"]


@pytest.mark.parametrize("text,secret", [
    ("我的护照号是E12345678", "E12345678"), ("身份证420102199001011234", "420102199001011234"),
    ("passport no: 123456789", "123456789"), ("My passport is EA1234567", "EA1234567"),
    ("通行证 C12345678", "C12345678"), ("ID 11010519491231002X", "11010519491231002X"),
])
def test_id_numbers_redacted(text, secret):
    clean, n = engine.redact(text)
    assert n >= 1 and secret not in clean


def test_room_and_phone_not_redacted():
    clean, n = engine.redact("房间 1208 空调坏了 电话 13800001111")
    assert n == 0 and "1208" in clean


def test_id_never_reaches_database():
    r = client.post("/api/chat", json={"text": "my passport number is G7654321, what time is breakfast?"}).json()
    assert r["answer"]["warning"] and r["answer"]["intent"] == "breakfast"
    raw = Path(os.environ["CONCIERGE_DB"]).read_bytes()
    assert b"G7654321" not in raw
    h = client.post("/api/handoff", json={"sid": r["sid"], "room": "E12345678", "note": "ID 420102199001011234"}).json()
    assert h["ticket"]["room"] == "" and h["warning"]
    raw = Path(os.environ["CONCIERGE_DB"]).read_bytes()
    assert b"420102199001011234" not in raw and b"E12345678" not in raw


def test_handoff_flow_end_to_end():
    res = evaluate.run_handoff_flow(TestClient(appmod.app))
    bad = [s["step"] for s in res["steps"] if not s["ok"]]
    assert not bad, bad


def test_desk_requires_pin():
    c = TestClient(appmod.app)
    assert c.get("/api/desk/tickets").status_code == 401
    assert c.post("/api/desk/login", json={"pin": "0000"}).status_code == 401


def test_urgent_fast_path():
    for q, kind in [("房间着火了", "fire"), ("my friend collapsed and is unconscious", "medical"), ("someone stole my wallet", "police")]:
        a = engine.answer(q)
        assert a["urgent"] == kind and {e["num"] for e in a["emergency"]} == {"110", "119", "120"}
    assert engine.answer("Can I smoke in my room?")["intent"] == "smoking"     # "smoke" alone is not a fire


def test_history_lines_all_cited_with_url():
    for h in kb.HISTORY:
        for zh, en, src in h["lines"]:
            assert kb.SOURCES[src]["url"].startswith("https://"), zh
    for e in kb.FAQ:
        if e["cat"] == "history":
            assert any(kb.SOURCES[s]["url"] for s in e["src"]), e["id"]


def test_rules_answers_are_labelled_self_drafted():
    a = engine.answer("几点可以入住")
    assert a["rules"] and any(s["name"].startswith("示例住宿须知（自拟") for s in a["sources"])


def test_no_superlatives_in_any_answer():
    for e in kb.FAQ:
        assert not engine.ad_violations(e["zh"]) and not engine.ad_violations(e["en"]), e["id"]
    for h in kb.HISTORY:
        for zh, en, _ in h["lines"]:
            assert not engine.ad_violations(zh) and not engine.ad_violations(en)
    assert "最好" not in engine.ad_safe("这是最好的酒店")


def test_selftest_endpoint_and_qr():
    r = client.get("/api/selftest").json()
    assert r["qa"]["zh"]["correct"] >= 19 and r["qa"]["en"]["correct"] >= 19
    assert r["handoff"]["passed"] == r["handoff"]["n"]
    q = client.get("/api/qr?target=desk").json()
    assert q["svg"].startswith("<svg") and q["url"].endswith("/desk")
