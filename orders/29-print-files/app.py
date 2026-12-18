"""#29 设计稿一键出印刷文件 — 蜂鸟活动工作台（与 #26–#29 共用同一份项目数据）。运行：python run.py 29  →  http://127.0.0.1:8029/print"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "common"))

from fengniao.server import create_app, run  # noqa: E402

app = create_app("print", 8029)

if __name__ == "__main__":
    run("print", 8029)
