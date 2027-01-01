"""开发时一条命令同时起一道题的后端和前端，改代码自动刷新。Windows、macOS、Linux 通用。

    uv run python scripts/dev.py 07

后端在 order.toml 里的端口，前端在 Vite 打印的地址（同一 Wi-Fi 下手机也能打开）。按 Ctrl+C 一起停。
"""

from __future__ import annotations

import shutil
import subprocess
import sys

from _common import ROOT, load_orders


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    key = sys.argv[1]
    order = next((o for o in load_orders() if key in (o.number, o.slug)), None)
    if order is None:
        sys.exit(f"没有这道题：{key}")
    npm = shutil.which("npm")
    if npm is None:
        sys.exit("找不到 npm，请先安装 Node.js 22 或更新的版本")

    backend = subprocess.Popen(
        [sys.executable, "-m", "saigkit.run", order.slug, "--reload", "--host", "0.0.0.0"], cwd=ROOT
    )
    frontend = subprocess.Popen([npm, "run", "dev", "--workspace", f"orders/{order.slug}/frontend"], cwd=ROOT)
    try:
        while backend.poll() is None and frontend.poll() is None:
            try:
                backend.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                continue
    except KeyboardInterrupt:
        pass
    finally:
        for proc in (frontend, backend):
            proc.terminate()
        for proc in (frontend, backend):
            proc.wait()


if __name__ == "__main__":
    main()
