"""Start one order's local app:  python run.py 01   (opens http://127.0.0.1:80xx/)."""
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def entry(d: Path):
    """每题后端入口：orders/<题>/backend/app.py（前端页面在 orders/<题>/frontend/）。"""
    for p in (d / "backend" / "app.py", d / "app.py"):
        if p.exists():
            return p
    return None

if len(sys.argv) < 2:
    print("用法: python run.py <题号>   例如 python run.py 01")
    for d in sorted((ROOT / "orders").iterdir()):
        if entry(d):
            print("  ", d.name)
    sys.exit(1)
num = sys.argv[1].zfill(2)
match = [d for d in (ROOT / "orders").iterdir() if d.name.startswith(num + "-")]
if not match:
    sys.exit(f"没有找到 #{num}")
app = entry(match[0])
sys.argv = [str(app)] + sys.argv[2:]
runpy.run_path(str(app), run_name="__main__")
