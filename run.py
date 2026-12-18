"""Start one order's local app:  python run.py 01   (opens http://127.0.0.1:80xx/)."""
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if len(sys.argv) < 2:
    print("用法: python run.py <题号>   例如 python run.py 01")
    for d in sorted((ROOT / "orders").iterdir()):
        if (d / "app.py").exists():
            print("  ", d.name)
    sys.exit(1)
num = sys.argv[1].zfill(2)
match = [d for d in (ROOT / "orders").iterdir() if d.name.startswith(num + "-")]
if not match:
    sys.exit(f"没有找到 #{num}")
sys.argv = [str(match[0] / "app.py")] + sys.argv[2:]
runpy.run_path(str(match[0] / "app.py"), run_name="__main__")
