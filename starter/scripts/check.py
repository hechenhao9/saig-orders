"""提交前自查，和自动检查（.github/workflows/ci.yml 的 check 任务）跑的是同一套。

uv run python scripts/check.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from _common import ROOT, all_orders


def run(title: str, cmd: tuple[str, ...], env: dict[str, str] | None = None) -> bool:
    print(f"\n== {title}", flush=True)
    return subprocess.run(cmd, cwd=ROOT, check=False, env={**os.environ, **(env or {})}).returncode == 0


def main() -> None:
    py = sys.executable
    npm = shutil.which("npm") or "npm"
    steps: list[tuple[str, tuple[str, ...], dict[str, str] | None]] = [
        ("代码格式", (py, "-m", "ruff", "format", "--check", "."), None),
        ("代码规范", (py, "-m", "ruff", "check", "."), None),
        ("类型检查：共用后端和脚本", (py, "-m", "mypy"), None),
        *(
            # 每题的包在各自的 backend/ 下，逐题指给类型检查器
            (
                f"类型检查：{o.slug}",
                (py, "-m", "mypy", str(o.backend_dir / o.package)),
                {"MYPYPATH": os.pathsep.join([str(o.backend_dir), "packages/kit/src"])},
            )
            for o in all_orders()
        ),
        ("部署文件是否最新", (py, "scripts/gen_deploy.py", "--check"), None),
        ("假 AI、写死演示、模板残留的痕迹", (py, "scripts/audit.py"), None),
        ("后端测试", (py, "-m", "pytest"), None),
        ("前端：类型检查", (npm, "run", "typecheck"), None),
        ("前端：代码规范", (npm, "run", "lint"), None),
        ("前端：测试", (npm, "test"), None),
        ("前端：构建", (npm, "run", "build"), None),
    ]
    failed = [title for title, cmd, env in steps if not run(title, cmd, env)]
    if failed:
        sys.exit("\n没通过：" + "、".join(failed))
    print("\n全部通过")


if __name__ == "__main__":
    main()
