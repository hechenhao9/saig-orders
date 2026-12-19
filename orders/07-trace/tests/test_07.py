"""#07: trajectory ordering, appearance-only similarity, store round trip, API search/export, head masking."""
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import store  # noqa: E402


def test_trajectory_time_order_and_merge():
    hits = [{"camera": "A3", "ts": 300, "sim": 0.7, "target": 3, "image": 3, "box": None},
            {"camera": "A1", "ts": 100, "sim": 0.8, "target": 1, "image": 1, "box": None},
            {"camera": "A1", "ts": 130, "sim": 0.9, "target": 2, "image": 2, "box": None},  # same stop, better
            {"camera": "A2", "ts": 200, "sim": 0.6, "target": 4, "image": 4, "box": None},
            {"camera": "A1", "ts": 600, "sim": 0.6, "target": 5, "image": 5, "box": None}]  # re-visit later
    t = engine.trajectory(hits)
    assert [s["camera"] for s in t] == ["A1", "A2", "A3", "A1"]
    assert t[0]["n"] == 2 and t[0]["image"] == 2
    assert all(a["ts"] <= b["ts"] for a, b in zip(t, t[1:]))


def test_similarity_prefers_same_colour_object():
    red = Image.new("RGB", (100, 100), (200, 30, 30))
    blue = Image.new("RGB", (100, 100), (30, 30, 200))
    hr, hb = engine.hsv_hist(red, [0, 0, 100, 100]), engine.hsv_hist(blue, [0, 0, 100, 100])
    e = np.ones((2, 4), np.float32) / 2
    q = {"kind": "行李箱", "emb": e[0], "hist": hr}
    s = engine.similarity(q, e, np.stack([hr, hb]))
    assert s[0] > s[1]


def _person_jpg(i: int) -> bytes:
    man = json.loads((HERE / "samples/gallery.json").read_text("utf-8"))
    return (HERE / "samples/gallery" / man[i]["file"]).read_bytes(), man[i]


def test_store_roundtrip_finds_same_person(tmp_path):
    S = store.Store(tmp_path)
    man = json.loads((HERE / "samples/gallery.json").read_text("utf-8"))
    pid = man[0]["person"]
    same = [m for m in man if m["person"] == pid][:3]
    others = [m for m in man if m["person"] not in (pid, None)][:6]
    ids = {}
    for k, m in enumerate(same + others):
        r = S.add((HERE / "samples/gallery" / m["file"]).read_bytes(), m["file"], m["camera"], 1000 + 60 * k)
        ids[r["id"]] = m
    assert S.add((HERE / "samples/gallery" / same[0]["file"]).read_bytes(), "dup", "x", 0)["dup"]
    q_img = next(i for i, m in ids.items() if m is same[0])
    tg = [int(t) for t in S.T["人"]["id"][S.T["人"]["image"] == q_img]]
    tid = max(tg, key=lambda t: (lambda b: (b[2] - b[0]) * (b[3] - b[1]))(S.target(t)["box"]))
    r = S.search({**S.target(tid), "target": tid}, per_cam=3, threshold=0.0)
    for m in same[1:]:
        iid = next(i for i, x in ids.items() if x is m)
        assert any(x["image"] == iid for x in r["cameras"][m["camera"]])
    assert all(a["ts"] <= b["ts"] for a, b in zip(r["trajectory"], r["trajectory"][1:]))


def test_api_search_export_and_privacy(tmp_path, monkeypatch):
    monkeypatch.setenv("SAIG07_DIR", str(tmp_path))
    from fastapi.testclient import TestClient

    import app as appmod
    c = TestClient(appmod.app)
    data, m = _person_jpg(0)
    r = c.post("/api/import", files=[("files", ("CAM-A1_20261219_101500.jpg", data, "image/jpeg"))],
               data={"camera": m["camera"]})
    assert r.status_code == 200
    for _ in range(600):
        if c.get("/api/stats").json().get("images"):
            break
        import time
        time.sleep(0.1)
    imgs = c.get("/api/images").json()
    assert imgs
    info = c.get(f"/api/image/{imgs[0]['id']}").json()
    assert "face" not in json.dumps(info, ensure_ascii=False).lower()
    tid = info["targets"][0]["id"]
    s = c.post("/api/search", json={"target": tid}).json()
    assert "trajectory" in s and s["query"]["target"] == tid
    z = c.post("/api/export", json={"trajectory": s["trajectory"]})
    assert z.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert any(n.endswith(".csv") for n in names) and any(n.endswith(".png") for n in names)
    # heads are pixelated in every served image, and ?blur=0 cannot switch that off
    iid = imgs[0]["id"]
    full = Image.open(appmod.S.path(iid)).convert("RGB")
    blur = Image.open(io.BytesIO(c.get(f"/img/{iid}").content))
    assert full.size == blur.size and full.tobytes() != blur.tobytes()
    assert c.get(f"/img/{iid}?blur=0").content == c.get(f"/img/{iid}").content


def test_head_height_grows_for_close_ups():
    import app as app07
    assert app07.head_height([0, 0, 100, 250]) == 75        # full body: 0.75 x width (30% of the height)
    assert app07.head_height([0, 0, 40, 250]) == 45         # slim full body: at least the top 18%
    assert app07.head_height([0, 0, 300, 320]) == 192       # close-up / half body: capped at 60%
