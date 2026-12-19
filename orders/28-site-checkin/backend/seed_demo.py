"""Fill the demo project with check-ins through the real API, for the 5-minute demo and the screenshots.

All photos are synthetic (程序合成：设计稿透视贴入 COCO 公开照片), never real site photos.
Run with the app running:  python orders/28-site-checkin/backend/seed_demo.py  [http://127.0.0.1:8028] [demo-saig-hall]
"""
import random
import sys
from pathlib import Path

import cv2
import httpx

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "backend"))
import evaluate as ev  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8028"
PID = sys.argv[2] if len(sys.argv) > 2 else "demo-saig-hall"
rnd = random.Random(2026)
# indoor / street COCO backgrounds look closer to an event venue than zebras and pizzas
ev.BG = [ev.BG[i] for i in (44, 33, 12, 17, 24, 58, 9, 19)]
c = httpx.Client(base_url=BASE, timeout=60)


def post(code, img, worker):
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    r = c.post(f"/api/site/{PID}/checkin", data={"code": code, "worker": worker}, files={"file": ("p.jpg", enc.tobytes(), "image/jpeg")})
    r.raise_for_status()
    d = r.json()
    print(code, worker, d["verdict"], d["message"][:60])
    return d


c.post(f"/api/site/{PID}/reset")
ds = ev.designs(PID)
by_code = {}
for label, v in ds.items():
    for code in v["item"]["points"]:
        by_code[code] = (label, cv2.imread(str(v["path"])))
state = c.get(f"/api/site/{PID}/state").json()
points = state["progress"]["points"]
workers = {"舞台区": "王师傅", "观众区": "李师傅", "通道": "李师傅", "签到区": "张师傅", "茶歇区": "张师傅"}
skip = set()
# leave the tail of each zone undone so the board shows real progress
for z in {p["zone"] for p in points}:
    zs = [p["code"] for p in points if p["zone"] == z]
    skip |= set(zs[-max(1, len(zs) // 4):])
rollups = [p["code"] for p in points if p["kind"] == "rollup"]
flags = [p["code"] for p in points if p["kind"] == "flag"]
WRONG_AT, COLOR_AT = rollups[-1], flags[0]   # one wrong material, one wrong-colour print
skip -= {WRONG_AT, COLOR_AT}
for p in points:
    code = p["code"]
    if code in skip:
        continue
    w = workers.get(p["zone"], "王师傅")
    if code in by_code:
        label, img = by_code[code]
        if code == WRONG_AT:
            other = next(v for k, v in by_code.items() if v[0] != label and "门型" in v[0])
            post(code, ev.compose(other[1], rnd), w)  # 装错物料: an X-banner put where a roll-up should be
            continue
        if code == COLOR_AT:
            post(code, ev.compose(ev.hue_shift(img, 150), rnd), w)  # wrong colour print
            continue
        post(code, ev.compose(img, rnd), w)
    else:
        post(code, ev.compose(None, rnd), w)  # stage / seats / desk: archived, waits for confirmation
# the supervisor confirms the stage and one seat block
for code in ("A01", "B01"):
    c.post(f"/api/site/{PID}/override", json={"code": code, "action": "confirm", "note": "现场看过，已验收"})
print(c.get(f"/api/site/{PID}/state").json()["progress"]["counts"])
