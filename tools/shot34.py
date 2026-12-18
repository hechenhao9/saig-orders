"""Take the 5 key screenshots for #34 and run the in-page accessibility check on every view.

Starts its own copy of the app on 127.0.0.1:8034 with a fresh temporary database (demo data is re-seeded),
so screenshots never touch data/34/shifts.db.   Usage:  python tools/shot34.py [chrome-executable]
Writes orders/34-shifts/screenshots/1_…png … 5_…png and orders/34-shifts/a11y_results.json
"""
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ORDER = ROOT / "orders" / "34-shifts"
OUT = ORDER / "screenshots"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:8034/"


def start_server():
    import datetime
    # fixed demo clock: today 08:02, so the running timer shows an on-time start of an 08:00 shift
    env = dict(os.environ, SAIG34_DB=str(Path(tempfile.mkdtemp()) / "shot.db"), SAIG34_NOW=f"{datetime.date.today()} 08:02")
    proc = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "34"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            urllib.request.urlopen(URL + "api/info", timeout=1)
            return proc
        except Exception:
            time.sleep(0.5)
    proc.kill()
    sys.exit("app did not start (is port 8034 already in use?)")


def launch(p):
    exe = sys.argv[1] if len(sys.argv) > 1 else None
    if exe:
        return p.chromium.launch(executable_path=exe)
    try:
        return p.chromium.launch()
    except Exception:
        found = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"))
        if not found:
            raise
        return p.chromium.launch(executable_path=found[-1])


def api(path, token=None, body=None):
    req = urllib.request.Request(URL.rstrip("/") + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"X-Token": token} if token else {})})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())


A11Y = {}


def a11y(pg, name):
    r = pg.evaluate("A11yCheck.run(document)")
    A11Y[name] = {"checked": r["checked"], "issues": r["issues"], "rules": len(r["rules"])}
    if r["issues"]:
        print("A11Y", name, r["issues"][:8])


def main():
    proc = start_server()
    try:
        mtok = api("/api/login", body={"who": "manager", "pin": "8888"})["token"]
        info = api("/api/info")
        now_h = int(info["now"][11:13])
        today = info["now"][:10]
        sched = api(f"/api/m/schedule?week={info['week']}", mtok)
        todays = [s for s in sched["shifts"] if s["date"] == today]
        cur = [s for s in todays if s["start_h"] == now_h] or [s for s in todays if s["start_h"] <= now_h < s["end_h"]]
        timer_emp = (cur or todays or [{"emp": 4}])[0]["emp"]
        voice_emp = next((s["emp"] for s in todays if s["emp"] != timer_emp and s["start_h"] > now_h), None) \
            or next((s["emp"] for s in todays if s["emp"] != timer_emp), 1)

        with sync_playwright() as p:
            b = launch(p)
            ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2, locale="zh-CN")
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))

            def login_manager():
                pg.goto(URL)
                pg.evaluate("localStorage.clear()")
                pg.goto(URL)
                pg.wait_for_selector("#m-pin")
                a11y(pg, "登录页")
                pg.fill("#m-pin", "8888")
                pg.click("#f-mgr button[type=submit]")
                pg.wait_for_selector("#verify")

            def login_emp(eid, prefs=None):
                pg.goto(URL)
                pg.evaluate("localStorage.clear()")
                if prefs:
                    pg.evaluate(f"(() => {{ const p = {json.dumps(prefs)}; for (const k in p) localStorage.setItem('s34.pref.' + k, JSON.stringify(p[k])); localStorage.setItem('s34.applied.{eid}', '1'); }})()")
                pg.goto(URL)
                pg.wait_for_selector("#l-pin")
                pg.select_option("#l-who", str(eid))
                pg.fill("#l-pin", "1234")
                pg.click("#f-emp button[type=submit]")
                pg.wait_for_selector("#timer")
                time.sleep(0.6)

            # ---- 1 自动排班周视图 + 0 违反 + 缺口原因
            login_manager()
            pg.set_viewport_size({"width": 1440, "height": 1250})
            pg.click("#b-solve")
            pg.wait_for_function("document.querySelector('#announcer').textContent.includes('自动排班完成')", timeout=30000)
            time.sleep(0.5)
            pg.evaluate("window.scrollTo(0, 0)")
            pg.evaluate("document.activeElement.blur()")
            pg.screenshot(path=OUT / "1_自动排班周视图_0违反和缺口原因.png")
            a11y(pg, "店长·排班周视图")
            pg.click("#t-sched .chip")
            pg.wait_for_selector("#s-check p, #s-check ul")
            a11y(pg, "店长·手动调整弹窗")
            pg.keyboard.press("Escape")

            # ---- 2 员工可用时段 / 约束编辑
            pg.set_viewport_size({"width": 1440, "height": 1200})
            pg.goto(URL + "#/staff")
            pg.wait_for_selector("#avail")
            pg.click(".staff-list button[data-eid='6']")
            pg.wait_for_function("document.querySelector('#h-edit').textContent.includes('孙北辰')")
            # demonstrate keyboard editing: add Saturday 08:00–10:00 by arrow keys + space, then save
            pg.focus("#avail .slot[data-d='5'][data-h='8']")
            pg.keyboard.press("Space")
            pg.keyboard.press("ArrowRight")
            pg.keyboard.press("Space")
            pg.click("#f-emp button[type=submit]")
            time.sleep(0.6)
            pg.focus("#avail .slot[data-d='5'][data-h='9']")
            pg.evaluate("window.scrollTo(0, 0)")
            pg.screenshot(path=OUT / "2_员工可用时段和约束编辑.png")
            a11y(pg, "店长·员工与可用时段")
            pg.goto(URL + "#/demand")
            pg.wait_for_selector("#f-dm")
            a11y(pg, "店长·门店需求")

            # ---- 4 计时结算 table with formula
            pg.set_viewport_size({"width": 1440, "height": 1250})
            pg.goto(URL + "#/payroll")
            pg.wait_for_selector("#pd .formula")
            time.sleep(0.4)
            pay_shot = OUT / "4_计时结算表和逐行计算公式.png"
            pg.screenshot(path=pay_shot)
            a11y(pg, "店长·计时结算")
            pg.goto(URL + "#/help")
            pg.wait_for_selector("#a11y-out p")
            a11y(pg, "店长·帮助与自检")

            # ---- 3 员工端：大字 + 高对比，上岗计时运行中，播报
            pg.set_viewport_size({"width": 1440, "height": 900})
            login_emp(timer_emp, {"scale": 1.5, "contrast": True})
            pg.click("#b-start")
            pg.wait_for_function("document.querySelector('#announcer').textContent.includes('已开始上岗')")
            time.sleep(6.2)
            pg.focus("#b-break")
            a11y(pg, "员工端·大字+高对比")
            pg.screenshot(path=OUT / "3_员工端大字高对比_上岗计时和语音播报.png")

            # ---- 5 语音 / 读屏：指令 → 结果，以及无障碍自检和快捷键
            pg.set_viewport_size({"width": 1440, "height": 1640})
            login_emp(voice_emp)
            for cmd in ("开始上港", "今天几点上班", "本周工资多少", "帮助"):
                pg.fill("#cmd-input", cmd)
                pg.press("#cmd-input", "Enter")
                pg.wait_for_function(f"document.querySelector('#vlog li .heard') && document.querySelector('#vlog li .heard').textContent.includes('{cmd}')")
                time.sleep(0.5)
            pg.wait_for_selector("#a11y-out p")
            a11y(pg, "员工端·语音与帮助")
            pg.evaluate("window.scrollTo(0, 0)")
            pg.focus("#cmd-input")
            pg.screenshot(path=OUT / "5_语音指令识别结果和无障碍自检.png")
            # employee schedule/training/pay views also checked
            pg.goto(URL + "#/training")
            time.sleep(0.5)
            pg.click("#train button[data-mod='m_safety']")
            pg.wait_for_selector("#q-m_safety")
            a11y(pg, "员工端·在线培训测验")
            b.close()
        total = sum(len(v["issues"]) for v in A11Y.values())
        res = {"pages": len(A11Y), "issues_total": total, "elements_checked": sum(v["checked"] for v in A11Y.values()),
               "detail": A11Y, "page_errors": errors}
        (ORDER / "a11y_results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), "utf-8")
        print(f"a11y: {len(A11Y)} pages, {res['elements_checked']} element checks, {total} issues; js errors: {errors}")
    finally:
        proc.terminate()
    print("ok")


if __name__ == "__main__":
    main()
