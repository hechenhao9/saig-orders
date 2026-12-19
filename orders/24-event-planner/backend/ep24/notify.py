"""#24 发件：站内信（立即可见）/ 邮件（配置了 SMTP 才真发，否则标“待发”）/ .ics；后台定时器按时间点发送。"""
from __future__ import annotations

import os
import smtplib
import ssl
import threading
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr

from .store import Store, fmt

QUEUED_NOTE = "未配置邮件，已生成待发"
BASE_URL = ""  # 由 app.py 设置，用于邮件里的个人页 / 一键取消链接


def smtp_config() -> dict | None:
    host = os.environ.get("SAIG_SMTP_HOST", "").strip()
    if not host:
        return None
    return {"host": host, "port": int(os.environ.get("SAIG_SMTP_PORT", "465")), "user": os.environ.get("SAIG_SMTP_USER", ""),
            "password": os.environ.get("SAIG_SMTP_PASS", ""), "sender": os.environ.get("SAIG_SMTP_FROM", os.environ.get("SAIG_SMTP_USER", "")),
            "ssl": os.environ.get("SAIG_SMTP_SSL", "1" if os.environ.get("SAIG_SMTP_PORT", "465") == "465" else "0") == "1"}


def send_email(cfg: dict, to: str, subject: str, body: str, host_name: str = "江岸区墨以文化"):
    msg = EmailMessage()
    msg["From"] = formataddr((host_name, cfg["sender"]))
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body + "\n\n——\n本邮件仅用于你报名的这一场活动，活动结束后报名信息按期删除。")
    if cfg["ssl"]:
        with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=15) as s:
            if cfg["user"]:
                s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as s:
            s.ehlo()
            if s.has_extn("starttls"):
                s.starttls(context=ssl.create_default_context())
            if cfg["user"]:
                s.login(cfg["user"], cfg["password"])
            s.send_message(msg)


def dispatch(store: Store, now: float, eid: int | None = None, simulated: bool = False, mailer=None) -> list[dict]:
    """发送所有到点（due_ts <= now）的通知。取消 / 候补的人不会收到提醒。返回本次处理的明细。"""
    cfg = smtp_config()
    mailer = mailer or (lambda to, subj, body: send_email(cfg, to, subj, body))
    sent_at = time.time() if not simulated else now
    done = []
    for o in store.due(now, eid, include_queued=cfg is not None):
        if o["kind"] in ("reminder", "feedback", "broadcast") and o["reg_status"] != "confirmed":
            store.set_out(o["id"], "skipped", "报名者不在正式名单（已取消或仍在候补）", sent_at, simulated)
            done.append({**o, "status": "skipped"})
            continue
        if o["channel"] == "站内信":
            store.set_out(o["id"], "sent", "已送达个人页", sent_at, simulated)
            done.append({**o, "status": "sent"})
        elif o["channel"] == "邮件":
            if cfg is None:
                store.set_out(o["id"], "queued", QUEUED_NOTE, sent_at, simulated)
                done.append({**o, "status": "queued"})
            else:
                try:
                    links = ""
                    if BASE_URL and o.get("token"):
                        links = (f"\n\n个人页（签到二维码、全部通知）：{BASE_URL}/me/{o['event_id']}/{o['token']}"
                                 f"\n不能参加？一键取消：{BASE_URL}/c/{o['event_id']}/{o['token']}")
                    mailer(o["email"], o["subject"], o["body"] + links)
                    store.set_out(o["id"], "sent", f"已发到 {o['email'][:2]}***@{o['email'].split('@')[-1]}", sent_at, simulated)
                    done.append({**o, "status": "sent"})
                except Exception as ex:  # noqa: BLE001
                    store.set_out(o["id"], "failed", f"发送失败：{type(ex).__name__}", sent_at, simulated)
                    done.append({**o, "status": "failed"})
    return done


class Scheduler:
    """后台线程：每 interval 秒发一次到点通知，并删除过期活动的报名数据。"""

    def __init__(self, store: Store, interval: float = 15.0):
        self.store, self.interval = store, interval
        self.last_run = None
        self.runs = 0
        self._stop = threading.Event()
        self.thread = None

    def tick(self):
        now = time.time()
        dispatch(self.store, now)
        self.store.purge_expired(now)
        self.last_run = now
        self.runs += 1

    def start(self):
        if self.thread:
            return

        def loop():
            while not self._stop.is_set():
                try:
                    self.tick()
                except Exception as ex:  # noqa: BLE001
                    print("[#24 定时器]", ex)
                self._stop.wait(self.interval)

        self.thread = threading.Thread(target=loop, name="saig24-scheduler", daemon=True)
        self.thread.start()

    def stop(self):
        self._stop.set()


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics(event: dict, code: str = "", offsets: list[int] | None = None) -> str:
    """RFC 5545 日历文件：时间写成 UTC（Z），任何时区的日历都显示正确的北京时间；每个提醒偏移一个 VALARM。"""
    p = event["plan"]["event"]
    z = lambda ts: datetime.fromtimestamp(ts, timezone.utc).strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
    desc = f"主办：{p['host']}。" + (f"签到码 {code}。" if code else "") + "报名信息仅用于本次活动。"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SAIG//24 event planner//CN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             "BEGIN:VEVENT", f"UID:saig24-{event['id']}-{code or 'public'}@moyi.local", f"DTSTAMP:{z(time.time())}",
             f"DTSTART:{z(event['start_ts'])}", f"DTEND:{z(event['end_ts'])}", f"SUMMARY:{_esc(p['title'])}",
             f"LOCATION:{_esc(p['venue'])}", f"DESCRIPTION:{_esc(desc)}"]
    for off in (offsets if offsets is not None else event.get("offsets", [])):
        lines += ["BEGIN:VALARM", f"TRIGGER:-PT{int(off)}M", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(p['title'])} 即将开始", "END:VALARM"]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_fold(x) for x in lines) + "\r\n"


def _fold(line: str) -> str:
    """RFC 5545 3.1：每行不超过 75 字节，续行以空格开头（按 UTF-8 字符边界折行）。"""
    out, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not out else 74):
            out.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    out.append(cur.decode("utf-8"))
    return "\r\n ".join(out)


def describe(o: dict) -> str:
    return f"{fmt(o.get('sent_ts') or o['due_ts'])} {o['label']} {o['channel']} {o['status']}"
