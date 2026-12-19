"""#28 施工进度和现场验收打卡 — 蜂鸟活动工作台（与 #26–#29 共用同一份项目数据）。运行：python run.py 28  →  http://127.0.0.1:8028/site"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "common"))

from fengniao.server import create_app, run  # noqa: E402

app = create_app("site", 8028)

if __name__ == "__main__":
    run("site", 8028)
