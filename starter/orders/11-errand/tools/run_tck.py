"""用 A2A 官方一致性测试套件（a2a-tck）检查豚豚的对外接口，结果写到 docs/实测-一致性.json。

    uv run python orders/11-errand/tools/run_tck.py            # 自动下载套件（固定在下面这个版本）
    uv run python orders/11-errand/tools/run_tck.py --kit 路径   # 用已经下载好的套件

做的事：临时起一份本题的服务（打开“协议自检豚豚”，数据放临时目录，不碰正常数据），
让官方套件对着它把 HTTP+JSON 和 JSON-RPC 两种调法都测一遍，再把套件自己出的报告摘成一份小结。
套件要求 Python 3.15，由 uv 自动准备；需要能访问 GitHub 和 PyPI。

没测的部分不算通过，小结里逐项列出：gRPC 调法（没做）、推送通知和扩展名片（声明了不支持）、
名片签名和 TLS（套件标为要人工核对）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
KIT_REPO = "https://github.com/a2aproject/a2a-tck.git"
KIT_COMMIT = "5e6f37c2d38eb3d7684686243c34d365c83df49b"  # 2026-11-18，内附 A2A 1.0.1 规范
TRANSPORTS = "http_json,jsonrpc"
OUT = ROOT / "docs" / "实测-一致性.json"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _fetch_kit(into: Path) -> Path:
    kit = into / "a2a-tck"
    subprocess.run(["git", "clone", "--quiet", KIT_REPO, str(kit)], check=True)
    subprocess.run(["git", "-C", str(kit), "checkout", "--quiet", KIT_COMMIT], check=True)
    return kit


def _kit_python(kit: Path) -> Path:
    """套件自己的 Python 环境（3.15）。没有就现建一个。"""
    python = kit / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        subprocess.run(["uv", "venv", "--quiet", "--python", "3.15", str(kit / ".venv")], check=True)
        subprocess.run(
            ["uv", "pip", "install", "--quiet", "--python", str(python), "-e", str(kit)], check=True
        )
    return python


def _serve(port: int, data: Path) -> subprocess.Popen[bytes]:
    env = {**os.environ, "ERRAND_CONFORMANCE": "1", "DATA_DIR": str(data)}
    cmd = [sys.executable, "-m", "uvicorn", "order11.main:app", "--port", str(port), "--log-level", "warning"]
    server = subprocess.Popen(cmd, cwd=ROOT / "backend", env=env)
    card = f"http://127.0.0.1:{port}/a2a/tck/.well-known/agent-card.json"
    for _ in range(100):
        try:
            with urlopen(card, timeout=1):
                return server
        except OSError:
            time.sleep(0.2)
    server.terminate()
    raise SystemExit("服务没起来，先确认 uv run python -m saigkit.run 11 能正常启动")


def _summary(report: dict[str, Any], kit: Path) -> dict[str, Any]:
    rows = report["per_requirement"]
    by_status: dict[str, list[str]] = {}
    for rid, row in sorted(rows.items()):
        by_status.setdefault(row["status"], []).append(rid)
    transports = {
        name: counts
        for name, counts in report["per_transport"].items()
        if counts["passed"] or counts["failed"]
    }
    return {
        "套件": {"仓库": KIT_REPO, "版本": KIT_COMMIT, "规范": _spec_version(kit)},
        "测的调法": TRANSPORTS.split(","),
        "各调法": transports,
        "按要求统计": {status: len(ids) for status, ids in by_status.items()},
        "没通过的要求": {rid: rows[rid]["errors"] for rid in by_status.get("FAIL", [])},
        "没测的要求": {status: ids for status, ids in by_status.items() if status not in ("PASS", "FAIL")},
        "套件给的总分": report["summary"]["overall_compatibility"],
        "总分说明": "总分把没做的 gRPC 调法和声明不支持的能力也算进分母，所以不是 100%",
        "时间": report["summary"]["timestamp"],
    }


def _run(command: list[str], kit: Path) -> tuple[int, dict[str, int]]:
    """跑套件，原样转出它的输出，并记下 pytest 最后那行“多少通过、多少跳过、多少失败”。"""
    counts: dict[str, int] = {}
    with subprocess.Popen(
        command, cwd=kit, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as run:
        assert run.stdout is not None
        for line in run.stdout:
            sys.stdout.write(line)
            tallies = re.findall(r"(\d+) (passed|failed|skipped|error)", line)
            found = {word: int(n) for n, word in tallies}
            if "passed" in found and " in " in line:
                counts = {"passed": 0, "failed": 0, "skipped": 0, **found}
    counts["total"] = sum(counts.get(key, 0) for key in ("passed", "failed", "skipped", "error"))
    return run.returncode, counts


def _spec_version(kit: Path) -> str:
    version = json.loads((kit / "specification" / "version.json").read_text(encoding="utf8"))
    return f"{version['branch']}（{version['commitHash'][:12]}）"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kit", type=Path, help="已经下载好的 a2a-tck 目录")
    args = parser.parse_args()
    if shutil.which("uv") is None:
        raise SystemExit("需要 uv（套件要 Python 3.15，由 uv 准备）")

    with tempfile.TemporaryDirectory() as tmp:
        kit = args.kit or _fetch_kit(Path(tmp))
        port = _free_port()
        server = _serve(port, Path(tmp) / "data")
        try:
            target = ["--sut-host", f"http://127.0.0.1:{port}/a2a/tck", "--transport", TRANSPORTS]
            run = [str(_kit_python(kit)), "run_tck.py", *target]
            code, functions = _run(run, kit)
        finally:
            server.terminate()
            server.wait(10)
        report = json.loads((kit / "reports" / "compatibility.json").read_text(encoding="utf8"))
        summary = _summary(report, kit)
        summary["口径"] = (
            "三种数法，数的不是同一样东西，不要相加或混用："
            "“测试函数”是套件里 pytest 测试函数的个数（含没做的 gRPC 那一批，全部跳过）；"
            "“各调法”是套件自己按调法给的小结（同一条要求在两种调法下各算一次）；"
            "“按要求统计”是规范里的要求条目，一条要求只算一次。"
        )
        summary["测试函数"] = functions

    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(f"\n{summary['各调法']}\n小结写到了 {OUT}")
    return code


if __name__ == "__main__":
    sys.exit(main())
