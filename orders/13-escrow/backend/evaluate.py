"""自测：#11–#16 共用一个引擎，这里一次跑完六题的指标，结果写到各题目录的 eval_results.json（约 1 分钟）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))

from tuntun.evaluate import main  # noqa: E402

if __name__ == "__main__":
    main()
