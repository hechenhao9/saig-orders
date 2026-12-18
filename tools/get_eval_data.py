"""Download public crowd-counting test sets used by orders/01-crowd/evaluate.py.

ShanghaiTech (Zhang et al., CVPR 2016) is a research dataset; we only download it for local
self-testing and do not redistribute it. Mirror: Hugging Face dataset KTAEHWA/shanghaitech-crowd-counting.
"""
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datasets" / "eval"
BASE = "https://huggingface.co/datasets/KTAEHWA/shanghaitech-crowd-counting/resolve/main/data/"
FILES = {
    "shanghaitech_A_test.parquet": "part_A_test_data-00000-of-00001-c5e0a32674388d67.parquet",
    "shanghaitech_B_test.parquet": "part_B_test_data-00000-of-00001-5fa64741044e9db4.parquet",
}

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for local, remote in FILES.items():
        p = OUT / local
        if p.exists():
            print("已存在", p)
            continue
        print("下载", remote, "…")
        urllib.request.urlretrieve(BASE + remote, p)
        print("完成", p, p.stat().st_size // 1_000_000, "MB")
