"""提交前自查，和自动检查（.github/workflows/ci.yml）跑的是同一套。

uv run python scripts/check.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys

from _common import ROOT, load_orders


def run(title: str, *cmd: str) -> bool:
    print(f"\n== {title}", flush=True)
    return subprocess.run(cmd, cwd=ROOT, check=False).returncode == 0


def main() -> None:
    py = sys.executable
    npm = shutil.which("npm") or "npm"
    steps: list[tuple[str, tuple[str, ...]]] = [
        ("代码格式", (py, "-m", "ruff", "format", "--check", ".")),
        ("代码规范", (py, "-m", "ruff", "check", ".")),
        ("类型检查（共用后端）", (py, "-m", "mypy")),
        ("部署文件是否最新", (py, "scripts/gen_deploy.py", "--check")),
        ("假 AI 和写死演示的痕迹", (py, "scripts/audit.py")),
        ("测试：共用后端", (py, "-m", "pytest", "packages/kit")),
        # 每题单独起一个进程：各题后端的包名都叫 app，放在一个进程里会互相覆盖
        *((f"测试：{o.slug}", (py, "-m", "pytest", f"orders/{o.slug}/backend")) for o in load_orders()),
        ("前端：类型检查", (npm, "run", "typecheck")),
        ("前端：代码规范", (npm, "run", "lint")),
        ("前端：测试", (npm, "test")),
    ]
    failed = [title for title, cmd in steps if not run(title, *cmd)]
    if failed:
        sys.exit("\n没通过：" + "、".join(failed))
    print("\n全部通过")


if __name__ == "__main__":
    main()
