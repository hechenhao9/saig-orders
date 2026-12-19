"""真实启动每一题并记录运行日志：orders/<题>/logs/启动日志.log

用法：python tools/capture_logs.py            # 全部题
      python tools/capture_logs.py 17 26      # 指定题号

每题：用本机 Python 执行 `python run.py <题号>`，记录终端原样输出；等端口就绪后依次请求首页、/docs、/openapi.json
（统计接口数）和 /health（有的话），记录状态码和耗时；最后正常结束进程。日志里写明运行环境，便于复现。
"""
from __future__ import annotations

import json
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDERS = sorted(d for d in (ROOT / "orders").iterdir() if (d / "backend" / "app.py").exists() or (d / "app.py").exists())


def port_of(d: Path) -> int:
    num = int(d.name[:2])
    if 11 <= num <= 16:
        return 8611
    return 8000 + num


def up(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def get(url: str) -> tuple[int, float, bytes]:
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            body = r.read()
            return r.status, (time.perf_counter() - t) * 1000, body
    except urllib.error.HTTPError as e:
        return e.code, (time.perf_counter() - t) * 1000, b""
    except Exception as e:  # noqa: BLE001
        return 0, (time.perf_counter() - t) * 1000, str(e).encode()


def stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def capture(d: Path) -> str:
    num = d.name[:2]
    port = port_of(d)
    if up(port):
        return f"跳过 #{num}：端口 {port} 已被占用"
    lines: list[str] = []
    log = lambda s: lines.append(f"[{stamp()}] {s}")  # noqa: E731
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", SAIG_NO_BROWSER="1", TUNTUN_NO_BROWSER="1", BROWSER="none")
    cmd = [sys.executable, "run.py", num]
    lines += [f"# #{num} {d.name} 启动日志（tools/capture_logs.py 自动记录）",
              f"# 环境：{platform.system()} {platform.release()} · Python {platform.python_version()} · {platform.machine()}",
              f"# 目录：{ROOT.name}/   提交：{git_head()}", ""]
    log(f"$ python run.py {num}")
    t0 = time.perf_counter()
    p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    out: list[str] = []
    th = threading.Thread(target=lambda: [out.append(x.rstrip("\n")) for x in p.stdout], daemon=True)
    th.start()
    ready = False
    for _ in range(600):
        if up(port):
            ready = True
            break
        if p.poll() is not None:
            break
        time.sleep(0.2)
    time.sleep(0.8)
    for x in out:
        lines.append("  | " + re.sub(r"(\d+%\s*){6,}", "…下载进度略…", x))
    out.clear()
    if not ready:
        log(f"启动失败：进程退出码 {p.poll()}")
    else:
        log(f"端口 {port} 就绪，用时 {time.perf_counter() - t0:.1f} 秒")
        for path in ("/", "/docs", "/openapi.json", "/health"):
            code, ms, body = get(f"http://127.0.0.1:{port}{path}")
            extra = ""
            if path == "/openapi.json" and code == 200:
                try:
                    spec = json.loads(body)
                    extra = f" · {spec.get('info', {}).get('title', '')} · {len(spec.get('paths', {}))} 个接口路径"
                except ValueError:
                    pass
            if path == "/health" and code == 404:
                continue
            if path == "/" and code == 200:
                m = re.search(rb"<title>(.*?)</title>", body, re.S)
                extra = f" · 页面标题「{m.group(1).decode('utf-8', 'replace').strip()}」" if m else ""
            log(f"GET {path} → {code}（{ms:.0f} ms，{len(body)} 字节）{extra}")
    p.terminate()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
    th.join(2)
    for x in out:
        lines.append("  | " + x)
    log(f"进程已结束（退出码 {p.returncode}）")
    f = d / "logs" / "启动日志.log"
    f.parent.mkdir(exist_ok=True)
    f.write_text("\n".join(lines) + "\n", "utf-8")
    return f"#{num} {'OK' if ready else '失败'} → {f.relative_to(ROOT)}"


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return "?"


if __name__ == "__main__":
    want = {a.zfill(2) for a in sys.argv[1:]}
    for d in ORDERS:
        if want and d.name[:2] not in want:
            continue
        if 12 <= int(d.name[:2]) <= 16 and not want:
            pass  # #11–#16 同一服务，各题仍单独记录一次
        print(capture(d), flush=True)
