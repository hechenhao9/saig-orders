"""从模板建一道新题。

    uv run python scripts/new_order.py 07 trace "跨镜头找人" --mentor "T01 公安视觉" --grade S

会生成 orders/07-trace/（前端、后端、验收记分卡、README），并更新部署文件。
模板里的“工单”示例代码原样带过去，作为可以直接改的起点。
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys

from _common import ORDERS, ROOT, TEMPLATE, load_orders, read_toml

SKIP = shutil.ignore_patterns("node_modules", "dist", "__pycache__", "*.tsbuildinfo")

ACCEPTANCE = """\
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
# expect = 0
# gap = ""

# [[mentor_notes]]
# at = ""
# text = ""
"""


def blank_rules() -> str:
    """通用要求沿用模板里的条目，但新题一律从“未达标”开始，做到一条改一条。"""
    names = [r["name"] for r in read_toml(TEMPLATE / "acceptance.toml").get("rules", [])]
    return "".join(f'[[rules]]\nname = "{name}"\nmet = false\nevidence = ""\n\n' for name in names)


def replace_in(path, replacements: dict[str, str]) -> None:
    text = path.read_text(encoding="utf-8")
    for old, new in replacements.items():
        if old not in text:
            sys.exit(f"模板变了：{path.relative_to(ROOT)} 里找不到 {old!r}，请同步修改 new_order.py")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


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
    if any(o.number == args.number for o in load_orders()):
        sys.exit(f"题号 {args.number} 已经有了")

    slug = f"{args.number}-{args.name}"
    target = ORDERS / slug
    template = read_toml(TEMPLATE / "order.toml")
    old_title, old_port = template["title"], str(template["port"])
    port = str(int(old_port) + int(args.number))

    shutil.copytree(TEMPLATE, target, ignore=SKIP)
    (target / "order.toml").write_text(
        f'number = "{args.number}"\ntitle = "{args.title}"\nmentor = "{args.mentor}"\n'
        f'grade = "{args.grade}"\nport = {port}\n',
        encoding="utf-8",
    )
    (target / "acceptance.toml").write_text(ACCEPTANCE.format(rules=blank_rules()), encoding="utf-8")
    frontend = target / "frontend"
    replace_in(frontend / "package.json", {"order-00-starter": f"order-{slug}"})
    replace_in(frontend / "index.html", {f"#00 {old_title}": f"#{args.number} {args.title}"})
    replace_in(
        frontend / "src" / "main.tsx",
        {f'number="00" title="{old_title}"': f'number="{args.number}" title="{args.title}"'},
    )
    replace_in(frontend / "vite.config.ts", {f"orderConfig({old_port})": f"orderConfig({port})"})
    replace_in(
        target / "README.md",
        {f"#00 {old_title}": f"#{args.number} {args.title}", "00-starter": slug, old_port: port},
    )

    for script in (["gen_deploy.py"], ["status.py", "--write"]):  # 部署文件、README 里的评委速览
        subprocess.run([sys.executable, str(ROOT / "scripts" / script[0]), *script[1:]], check=True)
    print(f"\n已生成 orders/{slug}/，端口 {port}。接下来：")
    print("  1. 填拆题卡片 acceptance.toml：验收标准、证据、演示动作、红线、三分钟路线")
    print("  2. npm install（登记新前端）")
    print(f"  3. uv run python scripts/dev.py {args.number}")


if __name__ == "__main__":
    main()
