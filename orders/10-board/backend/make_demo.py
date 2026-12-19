"""Fill the shared ledger with a believable day of DEMO prompts so the board can be shown without live cameras.

Snapshots are taken from each order's own public-dataset samples (see each order's README for licences) and are
stamped "演示数据". Every row is flagged demo=1 so the board, report and CSV can filter them out.
Usage:  python orders/10-board/backend/make_demo.py [--n 60] [--clear-demo]
"""
import argparse
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE / "backend"))

from PIL import Image, ImageDraw  # noqa: E402
from saig import db  # noqa: E402
from saig.vision import font  # noqa: E402

import board  # noqa: E402

# order, kind, level, title template, sample glob, cameras
KINDS = [
    ("01", "大客流", 2, "较拥挤：区域内 {n} 人，密度 {d} 人/㎡", "01-crowd/samples/seq/*.jpg", ["江滩一号门", "步行街北口", "轮渡码头", "地铁站B口"]),
    ("01", "大客流", 3, "拥挤：区域内 {n} 人，10 分钟后预计继续上升", "01-crowd/samples/coco/*.jpg", ["江滩亲水平台", "步行街北口"]),
    ("02", "非机动车高速穿行人群", 2, "非机动车高速穿行人群：自行车，约 {k} km/h，周边 {p} 人", "02-traffic/samples/coco/*.jpg", ["步行街中段", "黎黄陂路口"]),
    ("02", "驶入禁行区", 2, "驶入禁行区：轿车（步行街禁行区），停留 {s} 秒", "02-traffic/samples/coco/*.jpg", ["步行街中段", "学校东路", "黎黄陂路口"]),
    ("03", "疑似倒地", 3, "疑似有人倒地，已持续 {s} 秒", "03-fall/samples/images/sim_laying*.jpg", ["广场东侧", "社区南门", "江滩亲水平台"]),
    ("05", "围聚", 2, "围聚：{n} 人在同一处停留 {m} 分钟", "05-gathering/samples/coco/*.jpg", ["广场东侧", "江滩一号门"]),
    ("05", "人数突增", 3, "人数突增：近 1 分钟平均 {n} 人，基线 {b} 人", "05-gathering/samples/coco/*.jpg", ["江滩一号门", "地铁站B口", "轮渡码头"]),
    ("04", "疑似打架", 3, "疑似肢体冲突，持续约 {s} 秒（前后各 5 张）", "04-fight/samples/*/*.jpg", ["步行街中段", "广场东侧"]),
    ("06", "疑似持刀", 3, "疑似手持刀具，置信度 {c}%", "06-blade/samples/*/*.jpg", ["地铁站B口", "步行街中段", "轮渡码头"]),
    ("08", "遮面/超大包裹", 1, "疑似全脸遮挡并持续停留 {s} 秒", "08-cover/samples/*/*.jpg", ["地铁站B口", "社区南门"]),
]
REVIEW = {
    "确认": ["已调看现场，情况属实", "核实属实，已通知巡逻组", "画面清晰，确认"],
    "误报": ["画面中为正常排队", "广告牌人像，误报", "家长抱小孩，非异常", "光线变化导致误判"],
    "已处置": ["巡逻组 5 分钟到场疏导，人群已散开", "已联系 120，伤者送医", "已劝离车辆，恢复通行", "已到场处置，双方调解离开"],
}
OFFICERS = ["张警官", "李辅警", "王值班", "陈警官"]


def stamp(path: Path, order: str) -> Image.Image:
    im = Image.open(path).convert("RGB")
    im.thumbnail((960, 960))
    d = ImageDraw.Draw(im)
    f = font(18)
    d.rectangle([0, im.height - 28, im.width, im.height], fill=(17, 24, 39))
    d.text((8, im.height - 26), f"演示数据 · #{order} · 公开数据集样例 · 辅助提示待人工复核", fill=(255, 255, 255), font=f)
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=60)
    ap.add_argument("--seed", type=int, default=10)
    ap.add_argument("--clear-demo", action="store_true", help="hide earlier demo rows (they stay in the audit log)")
    a = ap.parse_args()
    rnd = random.Random(a.seed)
    board.ensure_cameras()
    if a.clear_demo:
        c = db.conn()
        c.execute("DELETE FROM alerts WHERE demo=1")
        c.commit()
    kinds = [(k, sorted((ROOT / "orders").glob(k[4]))) for k in KINDS]
    kinds = [(k, imgs) for k, imgs in kinds if imgs]
    now = time.time()
    made = 0
    for i in range(a.n):
        (order, kind, lv, tpl, _g, cams), imgs = rnd.choice(kinds)
        # more prompts in the afternoon/evening peak, newest ones still pending
        ago = rnd.betavariate(1.3, 2.2) * 23.5 * 3600
        ts = now - ago
        title = tpl.format(n=rnd.randint(60, 240), d=round(rnd.uniform(1.8, 3.6), 1), k=rnd.randint(18, 32),
                           p=rnd.randint(4, 15), s=rnd.randint(12, 90), m=rnd.randint(2, 6), b=rnd.randint(20, 60),
                           c=rnd.randint(62, 93))
        snap = db.save_snapshot(stamp(rnd.choice(imgs), order), f"demo{order}")
        aid = db.add_alert(order, kind, rnd.choice(cams), lv, title,
                           {"note": "演示数据：图片来自本题公开数据集样例，时间和点位为模拟"}, [snap], demo=True, ts=ts)
        made += 1
        if ago < 2.5 * 3600 or rnd.random() < 0.08:
            continue  # recent ones are left for the duty officer
        who = rnd.choice(OFFICERS)
        t1 = ts + rnd.uniform(1, 12) * 60
        to = "误报" if rnd.random() < 0.22 else "确认"
        db.review(aid, to, rnd.choice(REVIEW[to]), who, rnd.choice(["电脑", "手机"]), t1)
        if to == "确认" and rnd.random() < 0.75:
            db.review(aid, "已处置", rnd.choice(REVIEW["已处置"]), who, rnd.choice(["电脑", "手机"]),
                      t1 + rnd.uniform(3, 25) * 60)
    print(f"已生成 {made} 条演示提示（demo=1），涉及题号：{sorted({k[0][0] for k in kinds})}")


if __name__ == "__main__":
    main()
