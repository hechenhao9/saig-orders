"""Download the public evaluation data used by the evaluate.py scripts (kept local, never redistributed).

python tools/get_eval_data.py            # everything
python tools/get_eval_data.py crowd      # #01 ShanghaiTech A/B test (HF KTAEHWA/shanghaitech-crowd-counting)
python tools/get_eval_data.py coco       # #02 COCO val2017 shard (HF detection-datasets/coco)
python tools/get_eval_data.py fall       # #03 DeZan fall-detection (MIT) + Simuletic CCTV fall sample (CC BY 4.0)
"""
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "datasets" / "eval"
HF = "https://huggingface.co/datasets/"
FILES = {
    "crowd": {
        "shanghaitech_A_test.parquet": HF + "KTAEHWA/shanghaitech-crowd-counting/resolve/main/data/part_A_test_data-00000-of-00001-c5e0a32674388d67.parquet",
        "shanghaitech_B_test.parquet": HF + "KTAEHWA/shanghaitech-crowd-counting/resolve/main/data/part_B_test_data-00000-of-00001-5fa64741044e9db4.parquet",
    },
    "coco": {"coco_val_0.parquet": HF + "detection-datasets/coco/resolve/main/data/val-00000-of-00002-c4f2e391ee4aba11.parquet"},
}


def get(url: str, p: Path):
    if p.exists():
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    print("下载", url.rsplit("/", 1)[-1], "…")
    urllib.request.urlretrieve(url, p)


def fall():
    d = OUT / "fall"
    z = d / "dezan.zip"
    get(HF + "DeZan/fall-detection/resolve/main/fall%20detection%20dataset.zip", z)
    if not (d / "dezan/fall_dataset").exists():
        zipfile.ZipFile(z).extractall(d / "dezan")
    repo = "Simuletic/CCTV_Incident_Dataset_Fall_Lying_Down_Detection"
    info = json.load(urllib.request.urlopen(f"https://huggingface.co/api/datasets/{repo}"))
    for s in info["siblings"]:
        f = s["rfilename"]
        if f.startswith(("laying_dataset/images/", "laying_dataset/labels/")):
            get(f"{HF}{repo}/resolve/main/{f}", d / "simuletic" / f.split("/", 1)[1])


if __name__ == "__main__":
    want = sys.argv[1:] or ["crowd", "coco", "fall"]
    for k in want:
        if k == "fall":
            fall()
        else:
            for local, url in FILES[k].items():
                get(url, OUT / local)
        print("完成", k)
