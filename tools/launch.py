"""启动菜单：python tools/launch.py [题号] [lan]。Windows 免安装包里的「启动.cmd」调用它。"""
import os
import re
import runpy
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def entry(d):
    """每题后端入口：orders/<题>/backend/app.py。"""
    return next((p for p in (d / "backend" / "app.py", d / "app.py") if p.exists()), None)


ORDERS = sorted(d for d in (ROOT / "orders").iterdir() if entry(d))
# 这些题的服务启动时自己会打开浏览器，其余由菜单打开
SELF_OPEN = ("01", "02", "03", "04", "05", "06", "07", "08", "09", "10", "11", "12", "13", "14", "15", "16",
             "17", "18", "19", "20", "21", "26", "27", "28", "29")


def title(d):
    t = (d / "README.md").read_text("utf-8").splitlines()[0] if (d / "README.md").exists() else d.name
    return re.sub(r"\s*·\s*一页说明\s*$", "", re.sub(r"^#\s+", "", t))


def url_of(d):
    m = re.search(r"http://127\.0\.0\.1:\d+/?[^\s`)）]*", (d / "README.md").read_text("utf-8")) if (d / "README.md").exists() else None
    return m.group(0) if m else None


args = sys.argv[1:]
if not args:
    print("SAIG 比赛 · 选择要演示的订单\n")
    for d in ORDERS:
        print("  " + title(d))
    num = input("\n输入题号（例如 17），回车：").strip()
    lan = input("要让同一 Wi-Fi 的手机扫码进入吗？(y/N)：").strip().lower() == "y"
else:
    num, lan = args[0], len(args) > 1 and args[1].lower() == "lan"
num = num.lstrip("#").zfill(2)
match = [d for d in ORDERS if d.name.startswith(num + "-")]
if not match:
    sys.exit(f"没有找到 #{num}")
if lan:
    os.environ["SAIG_HOST"] = "0.0.0.0"
d = match[0]
print(f"\n正在启动 {title(d)} …（关闭此窗口或按 Ctrl+C 结束）")
u = url_of(d)
if u and num not in SELF_OPEN:
    threading.Thread(target=lambda: (time.sleep(3), webbrowser.open(u)), daemon=True).start()
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
sys.argv = [str(entry(d))]
runpy.run_path(str(entry(d)), run_name="__main__")
