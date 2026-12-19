"""生成 #24 的一套完整样例（虚构报名者）：python orders/24-event-planner/backend/make_samples.py

走一遍真实流程（同一套 Store / notify / render 代码，只是用独立的临时数据库和“拨快的时钟”）：
发布活动 → 24 人报名（名额 20，4 人候补）→ 3 人取消、自动递补 → T-1天 / T-2小时提醒到点发送 → 现场签到 → 匿名反馈 → 一页小结
→ 到期自动删除报名个人信息。输出到 samples/。
"""
import csv
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "common"), str(HERE / "backend")]

from common.moyi import aigc  # noqa: E402
from ep24 import notify, planner, render  # noqa: E402
from ep24.store import Store, cst_ts, fmt, offset_label  # noqa: E402

OUT = HERE / "samples"
SIGNUP = "http://192.168.1.100:8024/s/1"  # 示例局域网地址；实际运行时海报二维码用本机真实地址
SURN = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐"
STATUS = {"sent": "已发送", "queued": "待发（未配置邮件）", "skipped": "已跳过", "pending": "待到点", "failed": "失败"}
NEEDS = {3: "轮椅 / 行动不便", 11: "听力不便（需要文字讲稿）"}


def main():
    random.seed(24)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    tmp = Path(tempfile.mkdtemp())
    st = Store(tmp / "sample.db")
    plan = planner.generate({})
    e = st.create_event(plan)
    eid = e["id"]
    notify.BASE_URL = SIGNUP.rsplit("/s/", 1)[0]
    log = []

    # 24 人报名（12-19 至 12-30 之间），其中 3 人填了邮箱
    regs = []
    for i in range(24):
        day = 19 + i * 12 // 24
        ts = cst_ts("2026-12-%02d" % day, "%02d:%02d" % (9 + i % 12, (i * 7) % 60))
        r = st.register(eid, f"{SURN[i]}{'女士' if i % 2 else '先生'}", f"1390000{i:04d}", f"demo{i}@example.com" if i in (0, 5, 21) else "",
                        NEEDS.get(i, ""), True, now=ts)
        regs.append(r)
        notify.dispatch(st, ts, eid, simulated=True)
    log.append(f"报名 24 人：正式 {sum(r['status'] == 'confirmed' for r in regs)}，候补 {sum(r['status'] == 'waitlist' for r in regs)}")

    # 3 人在个人页一键取消（2 个正式 + 1 个候补）
    for i, day in ((4, "2027-01-03"), (9, "2027-01-06"), (22, "2027-01-07")):
        ts = cst_ts(day, "20:15")
        out = st.cancel(eid, regs[i]["token"], now=ts)
        notify.dispatch(st, ts, eid, simulated=True)
        log.append(f"{day} {regs[i]['code']} 取消" + (f" → 候补 {out['promoted']} 自动转正" if out["promoted"] else "（候补，不触发递补）"))

    # 提醒到点（T-1天、T-2小时）
    for lab, ts in (("T-1天", cst_ts("2027-01-08", "14:00")), ("T-2小时", cst_ts("2027-01-09", "12:00"))):
        done = notify.dispatch(st, ts, eid, simulated=True)
        log.append(f"{fmt(ts)} {lab} 提醒：站内信 {sum(o['channel'] == '站内信' and o['status'] == 'sent' for o in done)} 条，"
                   f"邮件待发 {sum(o['status'] == 'queued' for o in done)} 条（未配置 SMTP）")

    # 现场签到：20 个正式名额到 18 人，扫码 / 输码；开场后 1 位候补现场递补并签到
    conf = [r for r in st.regs(eid) if r["status"] == "confirmed"]
    absent = {conf[6]["code"], conf[15]["code"]}
    t0 = cst_ts("2027-01-09", "13:32")
    n = 0
    for r in conf:
        if r["code"] in absent:
            continue
        st.checkin(eid, f"SAIG24:{eid}:{r['code']}" if n % 4 else r["code"], now=t0 + n * 75)
        n += 1
    wi = st.walk_in_promote(eid, now=cst_ts("2027-01-09", "14:10"))
    st.checkin(eid, wi["code"], now=cst_ts("2027-01-09", "14:11"))
    log.append(f"签到 {n + 1} 人（含现场递补 {wi['code']}），2 人未到")

    # 反馈邀请到点 + 匿名反馈
    end = st.event(eid)["end_ts"]
    notify.dispatch(st, end + 3600, eid, simulated=True)
    fb = [(5, ["讲解精彩", "手作好玩"], "拓印很有意思，孩子也喜欢"), (5, ["组织有序", "手作好玩"], ""), (4, ["想多听历史", "讲解太短"], "每站能再多讲几分钟就好了"),
          (5, ["讲解精彩"], "讲解都带出处，很靠谱"), (4, ["站太久累"], "冬天站着有点冷"), (5, ["手作好玩", "时间合适"], ""), (4, ["讲解太短"], ""),
          (5, ["组织有序"], "签到很快"), (3, ["路线太长"], "腿脚不太好，后半程有点累"), (5, ["讲解精彩", "想多听历史"], "希望办下一期"),
          (4, ["手作好玩"], ""), (5, ["时间合适", "组织有序"], ""), (4, ["讲解精彩"], ""), (5, ["手作好玩"], "")]
    attended = [r for r in st.regs(eid) if r["checkin_ts"]]
    with st._c() as c:
        tok = {r["id"]: c.execute("SELECT token FROM regs WHERE id=?", (r["id"],)).fetchone()[0] for r in attended}
    for (rating, tags, text), r in zip(fb, attended):
        st.add_feedback(eid, tok[r["id"]], rating, tags, text, now=end + 7200)
    log.append(f"匿名反馈 {len(fb)} 份")

    # ---------------- 输出
    E = st.event(eid)
    (OUT / "01_策划案.md").write_text(planner.to_markdown(plan), "utf-8")
    render.plan_pdf(plan, OUT / "01_策划案.pdf")
    render.budget_xlsx(plan, OUT / "02_预算表.xlsx")
    c = plan["copy"]
    copy_md = ["<!-- AIGC: Label=1; ContentProducer=江岸区墨以文化·活动助手; 标准=GB 45438-2025 -->", "# 宣传文案（AI 辅助生成，已过广告法极限词检查）", "",
               f"## 公众号：{c['wechat_title']}", "", c["wechat"], "", "## 朋友圈", "", c["moments"], "", f"## 小红书：{c['xhs_title']}", "", c["xhs"], "",
               "## 社区群通知", "", c["notice"], "", "## 极限词检查结果", ""]
    copy_md += [f"- {k}：{'未发现' if not v else '、'.join(h['word'] for h in v)}" for k, v in c["check"].items()]
    (OUT / "03_宣传文案.md").write_text("\n".join(copy_md) + "\n", "utf-8")
    render.poster(plan, SIGNUP, OUT / "04_海报_A4_300dpi.png", OUT / "04_海报_A4.pdf", OUT / "04_海报_A3.pdf", OUT / "04_海报_手机版.png")
    (OUT / "05_日历提醒.ics").write_text(notify.ics(E, regs[0]["code"]), "utf-8")
    with open(OUT / "05_发件记录.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["计划时间", "实际处理时间", "类型", "渠道", "状态", "签到码", "说明"])
        for o in sorted(st.outbox(eid), key=lambda o: (o["due_ts"], o["id"])):
            w.writerow([fmt(o["due_ts"]), fmt(o["sent_ts"]), o["label"], o["channel"], STATUS.get(o["status"], o["status"]), o["code"], o["note"] or ""])
    s = st.stats(eid)
    plan["_offset_labels"] = [offset_label(x) for x in E["offsets"]]
    s["suggestions"] = render.suggestions(s, plan)
    render.summary_png(E, s, OUT / "06_一页小结.png", OUT / "06_一页小结.pdf")

    # 到期自动删除（活动结束 7 天后）
    purge_at = end + E["purge_days"] * 86400 + 60
    assert st.purge_expired(purge_at) == [eid]
    with st._c() as cc:
        left = cc.execute("SELECT COUNT(*) FROM regs WHERE event_id=?", (eid,)).fetchone()[0]
    log.append(f"{fmt(purge_at)} 到期自动删除报名个人信息：剩余报名记录 {left} 条")
    with open(OUT / "07_审计日志.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["序号", "操作者", "操作", "详情"])
        for a in reversed(st.audit_log(eid, 1000)):
            w.writerow([a["id"], a["actor"], a["action"], a["detail"]])

    checks = {}
    for p in sorted(OUT.iterdir()):
        if p.suffix in (".png", ".pdf"):
            checks[p.name] = "GB45438" in json.dumps(aigc.read_any(p), ensure_ascii=False)
    import cv2

    img = cv2.imread(str(OUT / "04_海报_手机版.png"))
    qr_txt = cv2.QRCodeDetector().detectAndDecode(img)[0]
    stats_keep = {k: v for k, v in s.items() if k not in ("comments",)}
    (OUT / "样例运行记录.json").write_text(json.dumps({"流程": log, "统计": stats_keep, "隐式标识检查": checks, "海报二维码解码": qr_txt,
                                                  "预算合计": plan["budget"]["total"]}, ensure_ascii=False, indent=2), "utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n".join(log))
    print("二维码：", qr_txt, "  隐式标识：", checks)


if __name__ == "__main__":
    main()
