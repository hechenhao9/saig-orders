"""脚本的测试：建新题、记分表、大模型自检。这些是开赛当天最先用到的，坏了要第一时间知道。"""

from __future__ import annotations

import tomllib
from pathlib import Path

import llm_check
import new_order
import pytest
import status
from _common import TEMPLATE, Order

from saigkit.llm import FakeLLM


def scaffold(tmp_path: Path, title: str = "跨镜头找人") -> Path:
    target = tmp_path / "07-trace"
    new_order.build(target, Order.load(TEMPLATE), "07", "07-trace", title, "T01 公安视觉", "S")
    return target


def test_new_order_renames_everything(tmp_path: Path) -> None:
    target = scaffold(tmp_path)
    order = Order.load(target)
    assert (order.number, order.package, order.grade) == ("07", "order07", "S")
    assert order.port == Order.load(TEMPLATE).port + 7
    assert (target / "backend" / "order07" / "main.py").is_file()
    leftovers = [
        p.relative_to(target).as_posix()
        for p in target.rglob("*")
        if p.is_file() and p.suffix in new_order.TEXT_SUFFIXES and "order00" in p.read_text(encoding="utf-8")
    ]
    assert leftovers == []
    readme = (target / "README.md").read_text(encoding="utf-8")
    assert "dev.py 07" in readme
    assert "00-starter" not in readme


def test_new_order_survives_quotes_in_title(tmp_path: Path) -> None:
    title = '探针 "带引号" 和 \\ 反斜杠'
    target = scaffold(tmp_path, title)
    assert Order.load(target).title == title
    card = tomllib.loads((target / "acceptance.toml").read_text(encoding="utf-8"))
    assert card["rules"]
    assert not any(rule["met"] for rule in card["rules"])


def write_card(root: Path, criterion: str) -> Order:
    target = scaffold(root)
    (target / "acceptance.toml").write_text(
        'red_lines = ["不做人脸识别"]\nllm_role = "看图"\njudge_route = ["上传", "看结果"]\n'
        f"[[criteria]]\n{criterion}\n",
        encoding="utf-8",
    )
    return Order.load(target)


def test_conservative_score_needs_proof(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(status, "ROOT", tmp_path)
    base = 'text = "标准"\npoints = 100\nevidence = "e"\ndemo = "d"\nexpect = 90\n'
    order = write_card(tmp_path, base + 'status = "user_pc"')
    with pytest.raises(SystemExit, match="proof"):
        status.load_card(order)

    order = write_card(
        tmp_path / "b", base + 'status = "user_pc"\nproof = "12-18 14:00 选手笔记本实跑，截图 3 张"'
    )
    rules = status.Rules(grades={"S": 100}, tiers=[(90, 1.0, "一档"), (75, 0.8, "二档")])
    row = status.evaluate(order, rules)
    assert (row.conservative, row.optimistic) == (90, 90)

    order = write_card(tmp_path / "c", base + 'status = "self_tested"')
    row = status.evaluate(order, rules)
    assert (row.conservative, row.optimistic) == (0, 90)  # 自己测过不算进保守分


def test_table_cells_escape_pipes() -> None:
    assert status.cell("a | b\nc") == "a \\| b c"


def test_llm_check_passes_with_working_model(capsys: pytest.CaptureFixture[str]) -> None:
    llm = FakeLLM()
    llm.script("自检-问答", "你好")
    llm.script("自检-结构化", '{"a": 17, "b": 25, "total": 42}')
    llm.script("自检-流式", "西湖在杭州，很美。")
    assert llm_check.check(llm) is True
    out = capsys.readouterr().out
    assert "total=42" in out
    assert "算错" not in out
