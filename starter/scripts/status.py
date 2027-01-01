"""记分表：按每题的 acceptance.toml 算出预计档位和得分。

    uv run python scripts/status.py            # 打印
    uv run python scripts/status.py --write    # 同时写 docs/战况.md，并刷新各题 README 的评委速览和验收表

每题给两个数：

- 乐观：把“自己测过”的条目也算上；
- 保守：只算在选手电脑上实跑过、或导师看过的条目，而且必须写了凭证（proof）。

汇报和选题一律看保守分。2026 年的教训：“154 项自测通过”不等于导师给分。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from _common import ROOT, Order, all_orders, read_toml, real_orders

STATUS_LABEL = {
    "todo": "还没做",
    "self_tested": "自己测过",
    "user_pc": "选手电脑实跑过",
    "mentor_seen": "导师看过",
}
PROVEN = ("user_pc", "mentor_seen")
REQUIRED = ("text", "points", "status", "expect")


@dataclass(frozen=True, slots=True)
class Rules:
    grades: dict[str, int]
    tiers: list[tuple[int, float, str]]  # (最低验收分, 系数, 名称)，从高到低

    @classmethod
    def load(cls) -> Rules:
        raw = read_toml(ROOT / "competition.toml")
        tiers = sorted(((t["min"], t["factor"], t["name"]) for t in raw["tiers"]), reverse=True)
        return cls(grades=dict(raw["grades"]), tiers=tiers)

    def tier(self, acceptance: int) -> tuple[float, str]:
        for minimum, factor, name in self.tiers:
            if acceptance >= minimum:
                return factor, name
        return 0.0, "不得分"


@dataclass(frozen=True, slots=True)
class Row:
    order: Order
    worth: int
    optimistic: int
    conservative: int
    mentor_seen: int
    total: int
    gaps: list[str]


def load_card(order: Order) -> dict[str, Any]:
    """读拆题卡片并检查写法；写错了就指出是哪个文件的哪一条。"""
    path = order.root / "acceptance.toml"
    if not path.is_file():
        return {}
    card = read_toml(path)
    for index, c in enumerate(card.get("criteria", []), 1):
        where = f"{path.relative_to(ROOT)} 第 {index} 条验收标准"
        if missing := [key for key in REQUIRED if key not in c]:
            sys.exit(f"{where}：缺少 {'、'.join(missing)}")
        if c["status"] not in STATUS_LABEL:
            sys.exit(f"{where}：status 只能是 {' / '.join(STATUS_LABEL)}，现在是 {c['status']!r}")
        if not 0 <= c["expect"] <= c["points"]:
            sys.exit(f"{where}：expect 要在 0 和 points 之间")
        if c["status"] in PROVEN and not c.get("proof"):
            sys.exit(
                f"{where}：status 是 {c['status']}，必须写 proof"
                "（什么时候、谁、在哪台电脑或哪个导师席、看到了什么）。没有凭证就退回 self_tested。"
            )
    return card


def evaluate(order: Order, rules: Rules) -> Row:
    card = load_card(order)
    criteria = card.get("criteria", [])
    problems = []
    if not criteria:
        problems.append("还没抄验收标准")
    elif sum(c["points"] for c in criteria) != 100:
        problems.append("各条分值加起来不是 100")
    if criteria and not all(c.get("evidence") and c.get("demo") for c in criteria):
        problems.append("有评分点没写证据或演示动作")
    for key, label in (("red_lines", "红线"), ("llm_role", "大模型做什么"), ("judge_route", "三分钟路线")):
        if not card.get(key):
            problems.append(f"拆题卡片没填{label}")
    done = [c for c in criteria if c["status"] != "todo"]
    return Row(
        order=order,
        worth=rules.grades.get(order.grade, 0),
        optimistic=sum(c["expect"] for c in done),
        conservative=sum(c["expect"] for c in done if c["status"] in PROVEN),
        mentor_seen=sum(1 for c in criteria if c["status"] == "mentor_seen"),
        total=len(criteria),
        gaps=problems + [c["gap"] for c in criteria if c.get("gap")],
    )


def cell(value: object) -> str:
    """表格单元格里的文字：竖线和换行会把 Markdown 表格弄坏。"""
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def scoreboard(rows: list[Row], rules: Rules) -> str:
    lines = [
        "| 题 | 等级 | 保守验收分 | 保守档位 | 保守得分 | 乐观得分 | 导师看过 | 还差什么 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    sum_safe = sum_hope = 0.0
    for r in sorted(rows, key=lambda r: r.order.slug):
        safe_factor, safe_tier = rules.tier(r.conservative)
        hope_factor, _ = rules.tier(r.optimistic)
        safe, hope = r.worth * safe_factor, r.worth * hope_factor
        sum_safe += safe
        sum_hope += hope
        lines.append(
            f"| #{r.order.number} {cell(r.order.title)} | {r.order.grade} {r.worth} | {r.conservative} "
            f"| {safe_tier} | {safe:g} | {hope:g} | {r.mentor_seen}/{r.total} 条 "
            f"| {cell('；'.join(r.gaps)) or '—'} |"
        )
    lines.append(f"| **合计** | | | | **{sum_safe:g}** | **{sum_hope:g}** | | |")
    return "\n".join(lines)


def overview(card: dict[str, Any]) -> str:
    """README 开头给评委看的：通用要求逐条达标情况（没做到的照实写）、三分钟路线、红线。"""
    lines = ["**评委速览**", "", "| 要求 | 达标 | 证据或说明 |", "|---|---|---|"]
    lines += [
        f"| {cell(r['name'])} | {'✅ 达标' if r['met'] else '❌ 未达标'} | {cell(r.get('evidence', ''))} |"
        for r in card.get("rules", [])
    ]
    lines += ["", "**三分钟路线**", ""]
    lines += [f"{i}. {step}" for i, step in enumerate(card.get("judge_route", []), 1)]
    if card.get("red_lines"):
        lines += ["", "**红线怎么守的**", ""]
        lines += [f"- {line}" for line in card["red_lines"]]
    return "\n".join(lines)


def acceptance_table(card: dict[str, Any]) -> str:
    rows = [
        "| 验收标准 | 分值 | 当场可核对的证据 | 怎么演示 | 现在到哪一步 |",
        "|---|---|---|---|---|",
    ]
    rows += [
        f"| {cell(c['text'])} | {c['points']} | {cell(c.get('evidence', ''))} | {cell(c.get('demo', ''))} "
        f"| {STATUS_LABEL[c['status']]} |"
        for c in card.get("criteria", [])
    ]
    return "\n".join(rows)


def refresh_readme(order: Order) -> None:
    """把拆题卡片写进这道题的 README：开头的评委速览，和验收对照表。"""
    readme = order.root / "README.md"
    card = load_card(order)
    if not readme.is_file() or not card:
        return
    text = readme.read_text(encoding="utf-8")
    for name, body in (("overview", overview(card)), ("acceptance", acceptance_table(card))):
        start, end = f"<!-- {name}:start -->\n", f"<!-- {name}:end -->"
        head, found, rest = text.partition(start)
        _, closed, tail = rest.partition(end)
        if found and closed:
            text = f"{head}{start}{body}\n{end}{tail}"
    readme.write_text(text, encoding="utf-8")


def write_all(rules: Rules, target: Path) -> None:
    orders = real_orders()
    table = scoreboard([evaluate(o, rules) for o in orders], rules) if orders else "还没有题。"
    target.write_text(f"# 战况\n\n由 scripts/status.py 生成，不要手改。\n\n{table}\n", encoding="utf-8")
    for order in all_orders():
        refresh_readme(order)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--write", action="store_true", help="写 docs/战况.md 并刷新各题 README")
    parser.add_argument("--all", action="store_true", help="把模板示例题 00-starter 也列出来")
    args = parser.parse_args()

    rules = Rules.load()
    orders = all_orders() if args.all else real_orders()
    if orders:
        print(scoreboard([evaluate(o, rules) for o in orders], rules))
    else:
        print("还没有题。用 scripts/new_order.py 建一道，或加 --all 看模板示例。")
    if args.write:
        target = ROOT / "docs" / "战况.md"
        write_all(rules, target)
        print(f"\n已写入 {target.relative_to(ROOT)}，并刷新了各题 README 的评委速览和验收对照表")


if __name__ == "__main__":
    main()
