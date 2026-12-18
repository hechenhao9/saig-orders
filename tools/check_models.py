"""Verify model files against models/SHA256SUMS before starting (catches broken downloads)."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check() -> list[str]:
    bad = []
    for line in (ROOT / "models" / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        p = ROOT / "models" / name.strip()
        if not p.exists():
            bad.append(f"缺少 {name}")
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        if h != digest:
            bad.append(f"校验不通过 {name}")
    return bad


if __name__ == "__main__":
    problems = check()
    if problems:
        print("模型文件有问题：", "；".join(problems))
        sys.exit(1)
    print("模型文件校验通过")
