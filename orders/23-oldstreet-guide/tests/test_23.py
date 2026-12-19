"""Acceptance self-checks for #23 (run: python -m pytest orders/23-oldstreet-guide/tests -q)."""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

import engine  # noqa: E402
import evaluate  # noqa: E402

BUILDINGS, SOURCES, FACTS = engine.load()


# ---------- 知识库：10 栋、每条史实都有出处 ----------
def test_ten_buildings_each_with_facts():
    assert len(BUILDINGS) == 10
    assert all(len(b["facts"]) >= 3 for b in BUILDINGS)
    assert all(set(b["intro"]) <= {f["id"] for f in b["facts"]} for b in BUILDINGS)


def test_every_fact_has_a_resolvable_source_with_url():
    for f in FACTS.values():
        assert f["src"], f["id"]
        for sid in f["src"]:
            s = SOURCES[sid]
            assert s["url"].startswith("http") and s["publisher"] and s["title"] and s["accessed"] == "2026-12-18", (f["id"], sid)
        assert f["zh"].strip() and f["en"].strip(), f["id"]


def test_every_source_is_used_and_no_encyclopedia_or_blog():
    used = {s for f in FACTS.values() for s in f["src"]}
    assert used == set(SOURCES)
    for s in SOURCES.values():
        assert not any(bad in s["url"] for bad in ("baike", "wikipedia", "blog", "ctrip", "mafengwo", "douban", "360doc"))


# ---------- 自测题：中英文各 20 问，≥19 ----------
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_selftest_accuracy(lang):
    r = evaluate.run_set(lang)
    assert r["total"] == 20
    assert r["correct"] >= 19, [x for x in r["rows"] if not x["ok"]]
    assert r["fabrications"] == 0


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_holdout_questions(lang):
    qs = json.loads((HERE / "tests" / f"holdout_{lang}.json").read_text("utf-8"))
    for it in qs:
        r = engine.answer(it["q"], it.get("context"), lang)
        if it["expect"] == "refuse":
            assert r["refusal"], it["q"]
        else:
            assert not r["refusal"] and set(it["expect"]) & set(r["fact_ids"]), (it["q"], r["fact_ids"])


# ---------- 回答只由史实卡片组成，每句带出处 ----------
def test_answer_sentences_are_verbatim_cards_with_citations():
    for q in ["巴公房子哪年建成？", "八七会议会址在哪里", "Tell me about the Hankou Orthodox Church", "詹天佑故居现在是什么"]:
        r = engine.answer(q)
        assert r["status"] == "answer"
        for s in r["sentences"]:
            card = FACTS[s["id"]]
            assert s["text"] in (card["zh"], card["en"])
            assert s["src"] == card["src"] and s["src"]
        assert {x["id"] for x in r["sources"]} == {sid for s in r["sentences"] for sid in s["src"]}


# ---------- 拒答由代码规则决定（不经过任何模型） ----------
@pytest.mark.parametrize("q,ctx,status", [
    ("巴公房子是谁设计的？", None, "no_record"),          # 没有设计者卡片
    ("1850年谁住在这里？", "bagong", "no_record"),        # 年份/居住者无记载
    ("巴公房子有什么八卦？", None, "no_record"),          # 轶闻私事一律拒答
    ("孙中山来过巴公房子吗", None, "no_record"),          # 资料未提及此人
    ("江汉关是哪年建的", None, "out_of_scope"),          # 不在 10 栋之内
    ("上海路天主教堂什么时候建的", None, "out_of_scope"),  # 不能把“教堂”误配到东正教堂
    ("Who was the architect of the Jingming Building?", None, "no_record"),
    ("Did Mao Zedong stay at the August 7th Meeting site?", None, "no_record"),
])
def test_refusal_is_rule_based(q, ctx, status, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    r = engine.answer(q, ctx)
    assert r["refusal"] and r["status"] == status
    assert r["text"] in (engine.REFUSAL_ZH, engine.REFUSAL_EN)
    assert r["sentences"] == [] and r["checked"]


def test_engine_has_no_model_or_network_dependency():
    src = (HERE / "backend" / "engine.py").read_text("utf-8")
    for bad in ("openai", "requests", "urllib", "http.client", "transformers", "anthropic"):
        assert f"import {bad}" not in src and f"from {bad}" not in src


def test_context_building_used_for_deixis():
    r = engine.answer("这栋楼是谁设计的？", "zhan")
    assert r["status"] == "answer" and r["fact_ids"] == ["zhan.designer"] and r["used_context"]
    assert engine.answer("这栋楼是谁设计的？")["status"] == "need_building"


def test_conflicting_records_are_shown_side_by_side():
    r = engine.answer("景明大楼哪年建的")
    assert "1921" in r["text"] and "1917" in r["text"]


# ---------- Web 接口 ----------
def test_api_routes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import app as app_mod

    monkeypatch.setattr(app_mod, "DB", tmp_path / "gaps.sqlite")
    c = TestClient(app_mod.app)
    assert c.get("/health").json()["buildings"] == 10
    assert c.get("/").status_code == 200 and c.get("/b/bagong").status_code == 200 and c.get("/b/nope").status_code == 404
    r = c.post("/api/ask", json={"q": "这里闹过鬼吗", "building": "orthodox"}).json()
    assert r["refusal"]
    gaps = c.get("/api/gaps").json()
    assert gaps and gaps[0]["question"] == "这里闹过鬼吗"
    assert "暂无" not in c.post("/api/ask", json={"q": "巴公房子哪年建成", "lang": "zh"}).json()["text"]
    csv_text = c.get("/api/sources.csv").text
    assert csv_text.count("\n") >= len(FACTS) + 1
    assert "S1" in c.get("/api/sources.md").text
    assert c.get("/qr.svg", params={"url": "http://192.168.1.5:8023/b/bagong"}).text.lstrip().startswith("<svg")
    assert len(c.get("/api/plates").json()["plates"]) == 10
