"""#21 老顾客复购助手 — starts the shared shop back office on http://127.0.0.1:8021/admin/members.

顾客扫码入会：http://<本机局域网IP>:8021/m/member （扫码点单页里也有入口）。
加 --demo 先载入 30 天模拟订单和 160 位模拟会员（后台可一键清除）。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "common"))

if "--demo" in sys.argv:
    from shop import demo
    print(demo.seed())

from shop.app import serve  # noqa: E402

serve("21", "/admin/members")
