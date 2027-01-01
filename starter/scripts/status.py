"""记分表：按每题的 acceptance.toml 算出预计档位和得分。

    uv run python scripts/status.py            # 打印
    uv run python scripts/status.py --write    # 同时写 docs/战况.md，并刷新各题 README 的评委速览和验收表

每题给两个数：

- 乐观：把“自己测过”的条目也算上；
- 保守：只算在选手电脑上实跑过、或导师看过的条目。

汇报和选题一律看保守分。2026 年的教训：“154 项自测通过”不等于导师给分。
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from typing import Any

from _common import ROOT, OrderInfo, load_orders, read_toml

STATUSES = ("todo", "self_tested", "user_pc", "mentor_seen")
PROVEN = ("user_pc", "mentor_seen")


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
    order: OrderInfo
    worth: int
    optimistic: int
    conservative: int
    mentor_seen: int
    total: int
    gaps: list[str]


def evaluate(order: OrderInfo, rules: Rules) -> Row:
    path = order.root / "acceptance.toml"
    card = read_toml(path) if path.is_file() else {}
    criteria = card.get("criteria", [])
    problems = []
    if criteria and sum(c["points"] for c in criteria) != 100:
        problems.append("各条分值加起来不是 100")
    if criteria and not all(c.get("evidence") and c.get("demo") for c in criteria):
        problems.append("有评分点没写证据或演示动作")
    for key, label in (("red_lines", "红线"), ("llm_role", "大模型做什么"), ("judge_route", "三分钟路线")):
        if not card.get(key):
            problems.append(f"拆题卡片没填{label}")
    for c in criteria:
        if c["status"] not in STATUSES:
            sys.exit(f"{path}: status 只能是 {' / '.join(STATUSES)}，现在是 {c['status']!r}")
        if not 0 <= c["expect"] <= c["points"]:
            sys.exit(f"{path}: expect 要在 0 和 points 之间：{c['text']}")
    done = [c for c in criteria if c["status"] != "todo"]
    return Row(
        order=order,
        worth=rules.grades.get(order.grade, 0),
        optimistic=sum(c["expect"] for c in done),
        conservative=sum(c["expect"] for c in done if c["status"] in PROVEN),
        mentor_seen=sum(1 for c in criteria if c["status"] == "mentor_seen"),
        total=len(criteria),
        gaps=problems
        + [c["gap"] for c in criteria if c.get("gap")]
        + (["还没抄验收标准"] if not criteria else []),
    )


def render(rows: list[Row], rules: Rules) -> str:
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
        gaps = "；".join(r.gaps) or "—"
        lines.append(
            f"| #{r.order.number} {r.order.title} | {r.order.grade} {r.worth} | {r.conservative} "
            f"| {safe_tier} | {safe:g} | {hope:g} | {r.mentor_seen}/{r.total} 条 | {gaps} |"
        )
    lines.append(f"| **合计** | | | | **{sum_safe:g}** | **{sum_hope:g}** | | |")
    return "\n".join(lines)


STATUS_LABEL = {
    "todo": "还没做",
    "self_tested": "自己测过",
    "user_pc": "选手电脑实跑过",
    "mentor_seen": "导师看过",
}


def _block(name: str) -> re.Pattern[str]:
    return re.compile(rf"(<!-- {name}:start -->\n).*?(<!-- {name}:end -->)", re.DOTALL)


def overview(card: dict[str, Any]) -> str:
    """README 开头给评委看的两块：通用要求逐条达标情况（没做到的照实写）和三分钟路线。"""
    lines = ["**评委速览**", "", "| 要求 | 达标 | 证据或说明 |", "|---|---|---|"]
    lines += [
        f"| {r['name']} | {'✅ 达标' if r['met'] else '❌ 未达标'} | {r.get('evidence', '')} |"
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
        f"| {c['text']} | {c['points']} | {c.get('evidence', '')} | {c.get('demo', '')} "
        f"| {STATUS_LABEL[c['status']]} |"
        for c in card.get("criteria", [])
    ]
    return "\n".join(rows)


def refresh_readme(order: OrderInfo) -> None:
    """把拆题卡片写进这道题的 README：开头的评委速览，和验收对照表。"""
    readme, card_path = order.root / "README.md", order.root / "acceptance.toml"
    if not readme.is_file() or not card_path.is_file():
        return
    card = read_toml(card_path)
    text = readme.read_text(encoding="utf-8")
    for name, body in (("overview", overview(card)), ("acceptance", acceptance_table(card))):
        text = _block(name).sub(lambda m, body=body: f"{m.group(1)}{body}\n{m.group(2)}", text)
    readme.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--write", action="store_true", help="写到 docs/战况.md")
    parser.add_argument("--all", action="store_true", help="把模板示例题 00-starter 也算进去")
    args = parser.parse_args()

    rules = Rules.load()
    orders = load_orders(include_template=args.all)
    if not orders:
        sys.exit("还没有题。用 scripts/new_order.py 建一道，或加 --all 看模板示例。")
    table = render([evaluate(o, rules) for o in orders], rules)
    print(table)
    if args.write:
        target = ROOT / "docs" / "战况.md"
        target.write_text(f"# 战况\n\n由 scripts/status.py 生成，不要手改。\n\n{table}\n", encoding="utf-8")
        for order in load_orders():
            refresh_readme(order)
        print(f"\n已写入 {target.relative_to(ROOT)}，并刷新了各题 README 的评委速览和验收对照表")


if __name__ == "__main__":
    main()
