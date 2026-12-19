"""#17 扫码点单 — 启动陶仙居小店后台（http://127.0.0.1:8017/），默认打开后厨屏。

#17–#21 共用同一个后台和同一份数据（data/shop.db）。手机和电脑连同一个 Wi-Fi，扫桌上的二维码就能点单。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "common"))

from shop.app import serve  # noqa: E402

if __name__ == "__main__":
    serve("17", "/admin/kitchen")
