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


def knife():
    """#06: Simuletic CCTV knife (CC BY 4.0) + rifles-vs-umbrellas (CC BY-NC 4.0, umbrella images for local eval only)."""
    for repo, top, local in (("Simuletic/cctv-knife-detection-dataset", "Knife_Dataset/", "cctv-knife-d"),
                             ("Simuletic/CCTV_Weapon_Detection_Rifles_vs_Umbrellas", "Simuletic_Weapon_Umbrella_Dataset/", "CCTV_Weapon_")):
        info = json.load(urllib.request.urlopen(f"https://huggingface.co/api/datasets/{repo}"))
        for s in info["siblings"]:
            f = s["rfilename"]
            if f.startswith(top):
                get(f"{HF}{repo}/resolve/main/{f}", OUT / "knife" / local / f[len(top):])


def cococn():
    """COCO-CN human-written Chinese captions (AIMClab-RUC, research use) for #09 evaluate.py part A."""
    import tarfile
    d = OUT / "coco-cn"
    t = d / "coco-cn.tar.gz"
    get(HF + "AIMClab-RUC/COCO-CN/resolve/main/coco-cn-version1805v1.1.tar.gz", t)
    with tarfile.open(t) as tf:
        m = tf.getmember("coco-cn-version1805v1.1/imageid.human-written-caption.txt")
        (d / "imageid.human-written-caption.txt").write_bytes(tf.extractfile(m).read())


def ped1k():
    """Pedestrian-1K (Simuletic, CC BY-NC 4.0): 996 synthetic CCTV images, 200 people, attributes (#07 / #09)."""
    base = HF + "Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset/resolve/main/pedestrian_1k/"
    d = OUT / "ped1k"
    get(base + "metadata.jsonl", d / "metadata.jsonl")
    for ln in (d / "metadata.jsonl").read_text("utf-8").splitlines():
        if ln.strip():
            f = json.loads(ln)["image"]
            get(base + f, d / f)
            if (d / f).stat().st_size < 1000:  # one listed image is missing upstream ("Entry not found")
                (d / f).unlink()


def market():
    """Market-1501 (Zheng et al. 2015, research use only; not redistributed) for #07 evaluate.py part A."""
    get(HF + "aveocr/Market-1501-v15.09.15.zip/resolve/main/Market-1501-v15.09.15.zip", OUT / "market" / "market.zip")


if __name__ == "__main__":
    want = sys.argv[1:] or ["crowd", "coco", "fall"]
    for k in want:
        if k == "fall":
            fall()
        elif k in ("cococn", "ped1k", "market", "knife"):
            globals()[k]()
        else:
            for local, url in FILES[k].items():
                get(url, OUT / local)
        print("完成", k)
