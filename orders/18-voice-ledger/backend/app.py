"""#18 店主语音记账和备料建议 — 启动小店后台并打开记账页（http://127.0.0.1:8018/admin/ledger）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))

from shop.app import serve  # noqa: E402

if __name__ == "__main__":
    serve("18", "/admin/ledger")
