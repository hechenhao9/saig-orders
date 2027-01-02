"""交付前自查的机器部分：扫出“假 AI”和写死演示的常见痕迹。

    uv run python scripts/audit.py            # 全部题
    uv run python scripts/audit.py 07         # 只查一题

也会提醒新题里还没换掉的模板示例代码。
机器只能查痕迹，查不出“说法和事实不符”。完整的四级清单在 docs/交付前自查.md，要人逐条过。
确认某一行没有问题时，在行尾写上  audit: ok（原因）  就不再报。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from _common import ROOT, Order, all_orders, find_order

WAIVER = "audit: ok"


@dataclass(frozen=True, slots=True)
class Check:
    level: str  # P0 冒充 AI / P1 主路径不走模型 / P2 演示专用写死
    what: str
    pattern: re.Pattern[str]
    suffixes: tuple[str, ...]


PY, WEB = (".py",), (".ts", ".tsx")
CHECKS = [
    Check("P0", "业务代码用了大模型替身 FakeLLM", re.compile(r"\bFakeLLM\b"), PY),
    Check(
        "P0", "手写了来源标注，应使用调用返回的 provenance", re.compile(r"Provenance\(\s*source=.model."), PY
    ),
    Check("P0", "前端写死了“AI 生成”字样，应使用 <SourceTag>", re.compile(r"AI ?生成|由 ?AI|智能生成"), WEB),
    Check("P2", "人为延迟（假装在思考）", re.compile(r"\b(time\.sleep|asyncio\.sleep)\("), PY),
    Check("P2", "人为延迟（假装在思考）", re.compile(r"\bsetTimeout\("), WEB),
    Check("P2", "固定随机数种子", re.compile(r"\b(random\.seed|np\.random\.seed|manual_seed)\("), PY),
    Check("P2", "演示专用分支", re.compile(r"\b(if|elif)\b.*\b(demo|mock|fake|judge)\w*", re.IGNORECASE), PY),
    Check("P2", "演示专用分支", re.compile(r"\bif\s*\(.*\b(demo|mock|fake)\w*", re.IGNORECASE), WEB),
    Check("P2", "前端直接写死了接口结果", re.compile(r"Promise\.resolve\(\s*[\[{]"), WEB),
]


def source_files(order_root: Path) -> list[Path]:
    folders = [order_root / "backend", order_root / "frontend" / "src"]
    return sorted(
        p
        for folder in folders
        if folder.is_dir()
        for p in folder.rglob("*")
        if p.suffix in (*PY, *WEB) and ".test." not in p.name and "tests" not in p.parts
    )


# 从模板带过来的示例代码。新题里还留着，说明这题的业务还没写，或者没删干净。
RESIDUE = re.compile(r"\bTicket\w*|工单|\bTRIAGE\b")


def residue(order: Order) -> list[str]:
    if order.is_template:
        return []
    hits = [
        path.relative_to(ROOT).as_posix()
        for path in source_files(order.root)
        if RESIDUE.search(path.read_text(encoding="utf-8"))
    ]
    if not hits:
        return []
    shown = "、".join(hits[:4]) + (f" 等 {len(hits)} 个文件" if len(hits) > 4 else "")
    return [f"  [提醒] 还留着模板的“工单”示例代码（不算没通过，换成这道题自己的业务后消失）：{shown}"]


def scan(order: Order) -> list[str]:
    order_root = order.root
    findings = residue(order)
    for path in source_files(order_root):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if WAIVER in line:
                continue
            findings += [
                f"  [{c.level}] {path.relative_to(ROOT)}:{number}  {c.what}\n         {line.strip()[:120]}"
                for c in CHECKS
                if path.suffix in c.suffixes and c.pattern.search(line)
            ]
    code = "".join(p.read_text(encoding="utf-8") for p in source_files(order_root) if p.suffix == ".py")
    if not re.search(r"\bllm\.(chat|stream|structured)\(", code):
        findings.append(f"  [P1] {order_root.relative_to(ROOT)}  后端没有任何大模型调用：主路径没走模型")
    return findings


def main() -> None:
    orders = [find_order(sys.argv[1])] if len(sys.argv) > 1 else all_orders()
    total = 0
    for order in orders:
        findings = scan(order)
        total += sum(1 for f in findings if "[提醒]" not in f)
        failed = any("[提醒]" not in f for f in findings)
        print(f"{'✗' if failed else '✓'} {order.slug}")
        print("\n".join(findings), end="\n" if findings else "")
    if total:
        sys.exit(f"\n共 {total} 处要看。修掉，或确认无误后在行尾标 {WAIVER}（原因）。")


if __name__ == "__main__":
    main()
