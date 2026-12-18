"""#12 启动豚豚互助（#11–#16 共用一个服务），并打开本题页面 http://127.0.0.1:8611/privacy"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))

from tuntun.server import serve  # noqa: E402

if __name__ == "__main__":
    serve("/privacy")
