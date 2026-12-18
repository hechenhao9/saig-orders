"""作品登记表（SQLite）：每件作品的素材来源、许可、AI 工具、显式/隐式标识状态；可导出 CSV / Excel。"""
from __future__ import annotations

import csv
import io
import sqlite3
import threading
import time
from pathlib import Path

FIELDS = [  # key, 中文表头
    ("work_id", "作品编号"), ("title", "作品名称"), ("file_name", "文件名"), ("sha256", "SHA-256"),
    ("ai_generated", "是否 AI 生成"), ("ai_tool", "AI 工具 / 模型"), ("source_type", "素材来源类型"),
    ("source_detail", "素材来源说明 / 链接"), ("license", "许可 / 授权"), ("author", "作者 / 权利人"),
    ("explicit_mark", "显式标识"), ("implicit_mark", "隐式标识"), ("producer", "隐式标识·生成方"),
    ("produce_id", "隐式标识·内容编号"), ("status", "自查结论"), ("note", "备注"), ("created", "登记时间"),
]
SOURCE_TYPES = ["AI 生成", "自己拍摄 / 绘制", "公有领域", "已获授权", "AI 生成 + 自有素材", "来源不明（待补）"]
_lock = threading.Lock()


class Registry:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._c() as c:
            c.execute("CREATE TABLE IF NOT EXISTS works(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                      + ", ".join(f"{k} TEXT" for k, _ in FIELDS) + ")")

    def _c(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def add(self, rec: dict) -> dict:
        rec = {k: str(rec.get(k, "") if rec.get(k) is not None else "") for k, _ in FIELDS}
        rec["created"] = rec["created"] or time.strftime("%Y-%m-%d %H:%M:%S")
        rec["status"] = rec["status"] or judge(rec)
        with _lock, self._c() as c:
            n = c.execute("SELECT COUNT(*) FROM works").fetchone()[0] + 1
            rec["work_id"] = rec["work_id"] or f"MY25-{time.strftime('%Y%m%d')}-{n:04d}"
            c.execute(f"INSERT INTO works({','.join(k for k, _ in FIELDS)}) VALUES ({','.join('?' * len(FIELDS))})",
                      [rec[k] for k, _ in FIELDS])
        return rec

    def update(self, work_id: str, rec: dict) -> dict | None:
        cur = self.get(work_id)
        if not cur:
            return None
        cur.update({k: str(v) for k, v in rec.items() if k in dict(FIELDS) and k not in ("work_id", "created", "sha256")})
        cur["status"] = judge(cur)
        with _lock, self._c() as c:
            c.execute(f"UPDATE works SET {','.join(f'{k}=?' for k, _ in FIELDS)} WHERE work_id=?",
                      [cur[k] for k, _ in FIELDS] + [work_id])
        return cur

    def get(self, work_id: str) -> dict | None:
        with self._c() as c:
            r = c.execute("SELECT * FROM works WHERE work_id=?", (work_id,)).fetchone()
        return {k: r[k] for k, _ in FIELDS} if r else None

    def all(self) -> list[dict]:
        with self._c() as c:
            return [{k: r[k] for k, _ in FIELDS} for r in c.execute("SELECT * FROM works ORDER BY id DESC")]

    def csv_bytes(self) -> bytes:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([z for _, z in FIELDS])
        for r in self.all():
            w.writerow([r[k] for k, _ in FIELDS])
        return ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM：Excel 直接打开不乱码

    def xlsx_bytes(self) -> bytes:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill

        wb = Workbook()
        ws = wb.active
        ws.title = "作品登记表"
        ws.append([z for _, z in FIELDS])
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="7A2E22")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for r in self.all():
            ws.append([r[k] for k, _ in FIELDS])
        widths = [20, 22, 22, 18, 10, 18, 16, 36, 18, 16, 22, 12, 16, 26, 22, 20, 19]
        for i, wdt in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = wdt
        ws.freeze_panes = "B2"
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()


def judge(r: dict) -> str:
    probs = []
    ai = str(r.get("ai_generated", "")).startswith("是")
    if ai and not str(r.get("explicit_mark", "")).startswith("有"):
        probs.append("缺显式标识")
    if ai and not str(r.get("implicit_mark", "")).startswith("有"):
        probs.append("缺隐式标识")
    if not r.get("source_type") or "不明" in r.get("source_type", ""):
        probs.append("素材来源待补")
    if not r.get("license"):
        probs.append("许可待补")
    return "可以发布" if not probs else "需整改：" + "、".join(probs)
