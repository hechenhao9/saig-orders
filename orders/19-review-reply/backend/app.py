"""#19 外卖评价回复助手 —— 小店后台的一部分（与 #17 #18 #20 #21 共用 data/shop.db）。
python run.py 19   →  http://127.0.0.1:8019/admin/reviews
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "common"))

from shop.app import serve  # noqa: E402

if __name__ == "__main__":
    serve("19", "/admin/reviews")
