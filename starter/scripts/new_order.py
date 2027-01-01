"""从模板建一道新题。

    uv run python scripts/new_order.py 07 trace "跨镜头找人" --mentor "T01 公安视觉" --grade S

会生成 orders/07-trace/（前端、后端、拆题卡片、README），并更新部署文件。
模板里的“工单”示例代码原样带过去，作为可以直接改的起点；scripts/audit.py 会一直提醒，
直到示例代码被换成这道题自己的。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _common import ORDERS, ROOT, TEMPLATE, Order, all_orders, read_toml

SKIP = shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.tsbuildinfo")
TEXT_SUFFIXES = {".py", ".md", ".json", ".toml"}

CARD = """\
# 拆题卡片 + 验收记分卡。先填完这张再写代码；每一栏的写法见 orders/00-starter/acceptance.toml。
# 原则：评分点就是演示脚本；先想红线，再想功能。

red_lines = []      # 碰了就是 0 分的事 → 我们怎么保证不碰
llm_role = ""       # 大模型在这题里做什么
judge_route = []    # 评委三分钟路线，一步一句

# 通用要求：没做到就写 false 并说明。
{rules}
# 验收标准：text 抄手册原文，分值加起来应为 100。
# [[criteria]]
# text = ""
# points = 25
# evidence = ""      # 导师能当场核对的证据：看到什么就算做到了
# demo = ""          # 当面怎么演示：点哪里、看到什么
# status = "todo"    # todo / self_tested / user_pc / mentor_seen
# proof = ""         # status 是 user_pc 或 mentor_seen 时必填：什么时候、谁、看到了什么
# expect = 0
# gap = ""

# [[mentor_notes]]
# at = ""
# text = ""
"""


def toml_str(value: str) -> str:
    """TOML 基本字符串的转义规则和 JSON 相同：标题里有引号、反斜杠也不会写坏文件。"""
    return json.dumps(value, ensure_ascii=False)


def order_toml(number: str, title: str, mentor: str, grade: str, port: int) -> str:
    return (
        "# 一道题的基本信息。后端、前端、脚本、部署文件都从这里读。\n"
        f"number = {toml_str(number)}\n"
        f"title = {toml_str(title)}\n"
        f"mentor = {toml_str(mentor)}\n"
        f"grade = {toml_str(grade)}\n"
        f"port = {port}\n"
        '# smoke_path = "api/xxx"   # 上线冒烟时额外访问的一个业务接口\n'
    )


def blank_rules() -> str:
    """通用要求沿用模板里的条目，但新题一律从“未达标”开始，做到一条改一条。"""
    names = [r["name"] for r in read_toml(TEMPLATE / "acceptance.toml").get("rules", [])]
    return "".join(f'[[rules]]\nname = {toml_str(n)}\nmet = false\nevidence = ""\n\n' for n in names)


def build(target: Path, template: Order, number: str, slug: str, title: str, mentor: str, grade: str) -> int:
    """在 target（临时目录）里生成新题，返回端口。"""
    port = template.port + int(number)
    shutil.copytree(template.root, target, ignore=SKIP)
    (target / "backend" / template.package).rename(target / "backend" / f"order{number}")
    replacements = {
        template.package: f"order{number}",  # Python 包名
        f"order-{template.slug}": f"order-{slug}",  # 前端包名
        f"#{template.number} {template.title}": f"#{number} {title}",
        f"dev.py {template.number}": f"dev.py {number}",
        template.slug: slug,
        str(template.port): str(port),
    }
    for path in target.rglob("*"):
        if path.is_file() and path.suffix in TEXT_SUFFIXES:
            text = original = path.read_text(encoding="utf-8")
            for old, new in replacements.items():
                text = text.replace(old, new)
            if text != original:
                path.write_text(text, encoding="utf-8")
    (target / "order.toml").write_text(order_toml(number, title, mentor, grade, port), encoding="utf-8")
    (target / "acceptance.toml").write_text(CARD.format(rules=blank_rules()), encoding="utf-8")
    Order.load(target)  # 立刻读回来验一遍
    return port


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("number", help="题号，如 07")
    parser.add_argument("name", help="英文短名，小写字母、数字、短横线，如 trace")
    parser.add_argument("title", help="中文标题")
    parser.add_argument("--mentor", default="", help="导师席")
    parser.add_argument("--grade", default="B", choices=["S", "A", "B", "C"])
    args = parser.parse_args()

    if not re.fullmatch(r"\d{2}", args.number) or args.number == "00":
        sys.exit("题号要两位数字，且不能是 00（00 是模板）")
    if not re.fullmatch(r"[a-z][a-z0-9-]*", args.name):
        sys.exit("短名只能用小写字母、数字、短横线，并以字母开头")
    if any(o.number == args.number for o in all_orders()):
        sys.exit(f"题号 {args.number} 已经有了")

    slug = f"{args.number}-{args.name}"
    template = Order.load(TEMPLATE)
    # 先在临时目录里做完整，成功了再挪进 orders/：中途出错不会留下半个目录拖垮其它脚本
    with tempfile.TemporaryDirectory(dir=ORDERS, prefix=".new-") as tmp:
        staged = Path(tmp) / slug
        port = build(staged, template, args.number, slug, args.title, args.mentor, args.grade)
        staged.rename(ORDERS / slug)

    for script in (["gen_deploy.py"], ["status.py", "--write"]):  # 部署文件、README 里的评委速览
        subprocess.run([sys.executable, str(ROOT / "scripts" / script[0]), *script[1:]], check=True)
    print(f"\n已生成 orders/{slug}/，端口 {port}。接下来：")
    print("  1. 填拆题卡片 acceptance.toml：验收标准、证据、演示动作、红线、三分钟路线")
    print("  2. npm install（登记新前端）")
    print(f"  3. uv run python scripts/dev.py {args.number}")


if __name__ == "__main__":
    main()
