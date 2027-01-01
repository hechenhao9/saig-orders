"""开发时一条命令同时起一道题的后端和前端，改代码自动刷新。Windows、macOS、Linux 通用。

    uv run python scripts/dev.py 07

打开终端里 Vite 打印的地址（同一 Wi-Fi 下手机也能打开）。后端只监听本机，由前端代理过去。
按 Ctrl+C 一起停。
"""

from __future__ import annotations

import shutil
import subprocess
import sys

from _common import ROOT, find_order


def stop(proc: subprocess.Popen[bytes]) -> None:
    """连同子进程一起结束。

    Windows 上 npm 是个 cmd 外壳、uvicorn --reload 另有工作进程，只结束外层的话端口会一直被占着。
    """
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True, check=False)
    else:
        proc.terminate()
    proc.wait()


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    order = find_order(sys.argv[1])
    npm = shutil.which("npm")
    if npm is None:
        sys.exit("找不到 npm，请先安装 Node.js 22 或更新的版本")

    backend = subprocess.Popen([sys.executable, "-m", "saigkit.run", order.slug, "--reload"], cwd=ROOT)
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
        stop(frontend)
        stop(backend)


if __name__ == "__main__":
    main()
