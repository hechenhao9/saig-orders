"""#20 鱼籽炸酱面门店海报和图文 — 小店后台（http://127.0.0.1:8020/admin/posters）。

与 #17–#21 共用 data/shop.db：菜单改价后点「重新出图」，海报、菜单、小红书图里的价格同时更新。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "common"))

from shop.app import serve  # noqa: E402

if __name__ == "__main__":
    serve("20", "/admin/posters")
