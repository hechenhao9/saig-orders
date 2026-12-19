"""One generation job: theme (typed / own photo / optional AI) → 3 sets × 3 products → print PDFs, previews, mockups,
素材来源表 (CSV + XLSX), 印厂规格单, SVG sources and a one-click proof pack (ZIP); recorded in SQLite."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import time
import zipfile
from pathlib import Path

from . import mockups, motifs, photo, prepress, themes
from .vec import to_svg

HERE = Path(__file__).resolve().parent
ORDER = HERE.parents[1]
DATA = ORDER / "data"
JOBS = DATA / "jobs"
DB = DATA / "jobs.sqlite"

SOURCE_COLS = ["编号", "素材名称", "类型", "来源/出处", "许可", "作者/权利人", "SHA256", "日期", "AI生成", "用于"]
REQUIRED = ["编号", "素材名称", "类型", "来源/出处", "许可", "作者/权利人", "SHA256", "日期", "AI生成"]


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    return sha256_bytes(Path(p).read_bytes())


# ---------------------------------------------------------------- font licence
def font_row(date: str) -> dict:
    from moyi import fonts

    f = fonts.find("print")
    path = Path(f[0]) if f else None
    name = path.name if path else "ReportLab STSong-Light（CID，未嵌入字形）"
    low = name.lower()
    if "wqy" in low:
        lic, author = "GPL-2.0（附字体嵌入例外，可嵌入印刷文件）", "文泉驿项目"
    elif "noto" in low or "sourcehan" in low:
        lic, author = "SIL OFL-1.1（可商用，可嵌入印刷文件；许可全文 fonts/OFL.txt）", "Google / Adobe"
    elif "droid" in low:
        lic, author = "Apache-2.0（可商用）", "Google"
    elif "msyh" in low or "simhei" in low or "simsun" in low or "pingfang" in low or "heiti" in low or "hiragino" in low:
        lic, author = "⚠ 系统字体，商用印刷需另购授权（建议改用开源字体，设 SAIG_FONT）", "字体厂商"
    else:
        lic, author = "⚠ 未识别，请人工确认商用授权", "未知"
    return {"素材名称": f"中文字体 {name}", "类型": "字体", "来源/出处": str(path) if path else "ReportLab 内置",
            "许可": lic, "作者/权利人": author, "SHA256": sha256_file(path) if path else "-", "日期": date, "AI生成": "否",
            "用于": "全部 9 个印刷稿（子集嵌入）"}


# ---------------------------------------------------------------- db
def _db():
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("""create table if not exists jobs(id text primary key, ts real, theme text, mode text, ai int,
                   n_pdf int, all_passed int, total_bytes int, summary text)""")
    return con


def history(limit=30) -> list[dict]:
    con = _db()
    rows = con.execute("select id, ts, theme, mode, ai, n_pdf, all_passed, total_bytes from jobs order by ts desc limit ?", (limit,)).fetchall()
    con.close()
    return [{"id": r[0], "time": time.strftime("%m-%d %H:%M", time.localtime(r[1])), "theme": r[2], "mode": r[3], "ai": bool(r[4]),
             "n_pdf": r[5], "all_passed": bool(r[6]), "total_bytes": r[7]} for r in rows]


def load(job_id: str) -> dict:
    p = JOBS / Path(job_id).name / "job.json"
    return json.loads(p.read_text("utf-8"))


# ---------------------------------------------------------------- main
def run(theme_text: str, mode: str = "theme", photo_bytes: bytes | None = None, photo_name: str = "",
        photo_author: str = "", photo_date: str = "", ai: bool = False, ai_image=None, ai_prompt: str = "",
        ai_model: str = "") -> dict:
    """mode: theme (procedural) | photo (own photo) | ai (AI reference image, labelled)."""
    t0 = time.time()
    th = themes.resolve(theme_text)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    jid = f"{stamp}-{sha256_bytes((theme_text + mode + str(t0)).encode())[:6]}"
    jdir = JOBS / jid
    for sub in ("pdf", "preview", "mockup", "svg", "src"):
        (jdir / sub).mkdir(parents=True, exist_ok=True)
    today = time.strftime("%Y-%m-%d")
    is_ai = mode == "ai"

    src_rows: list[dict] = []
    img = None
    if mode == "photo":
        if not photo_bytes:
            raise ValueError("请先上传照片")
        from PIL import Image

        from moyi.aigc import read_any

        ext = Path(photo_name or "photo.jpg").suffix.lower() or ".jpg"
        sp = jdir / "src" / f"自有照片{ext}"
        sp.write_bytes(photo_bytes)
        meta = read_any(sp)
        if meta.get("has_implicit_mark"):  # the "photo" carries AI marks → treat as AI, label it
            is_ai = True
        img = photo.load(Image.open(io.BytesIO(photo_bytes)))
        src_rows.append({"素材名称": f"上传照片 {photo_name or sp.name}", "类型": "照片（自摄/自有）",
                         "来源/出处": "用户上传，并勾选声明“本人拍摄或拥有著作权”", "许可": "自有版权（授权本次文创使用）",
                         "作者/权利人": photo_author or "上传者（未填姓名）", "SHA256": sha256_bytes(photo_bytes),
                         "日期": photo_date or today, "AI生成": "是（文件内检测到 AI 标识）" if is_ai else "否", "用于": "P1/P2/P3 三套图案的描摹底稿"})
    elif mode == "ai":
        from moyi.aigc import add_visible_label, build_gb45438_record, write_implicit_metadata

        if ai_image is None:
            raise ValueError("AI 生图未返回图片")
        rec = build_gb45438_record(producer="墨以文化", model=ai_model or "OpenAI兼容生图接口", reserved1=f"order=22;job={jid}")
        sp = jdir / "src" / "AI参考图（已标识）.png"
        write_implicit_metadata(add_visible_label(ai_image, "AI生成").convert("RGB"), sp, rec)
        img = photo.load(ai_image)
        src_rows.append({"素材名称": "AI 生成参考图", "类型": "图片（AI 生成）", "来源/出处": f"模型 {ai_model}；提示词：{ai_prompt}",
                         "许可": "依生图服务条款；仅作纹样描摹参考", "作者/权利人": "墨以文化（使用 AI 工具生成）",
                         "SHA256": sha256_file(sp), "日期": today, "AI生成": "是（显式“AI生成”+ 隐式元数据）", "用于": "P1/P2/P3 三套图案的描摹底稿"})

    sets = photo.SETS if img is not None else motifs.SETS
    origin = {"theme": "程序原创矢量纹样（离线）", "photo": "自有照片矢量化", "ai": "AI 生成参考图矢量化（AI生成）"}[mode]
    if is_ai and mode == "photo":
        origin = "上传照片矢量化（检测到 AI 标识，按 AI生成 处理）"
    code = (th["id"].split("-")[-1][:6]).upper()
    results = []
    for si, st in enumerate(sets):
        set_out = {"key": st["key"], "name": st["name"], "desc": st["desc"], "products": []}
        for spec in prepress.PRODUCTS:
            if img is not None:
                art = photo.build(st["key"], img, th, spec.width_mm, spec.height_mm, spec.bleed_mm, ai=is_ai)
            else:
                art = motifs.build(st["key"], th, spec.width_mm, spec.height_mm, spec.bleed_mm)
            mid = f"MY22-{code}-{st['key']}-{spec.code}"
            fname = prepress.pdf_filename(mid, th["name"], spec)
            pdf = jdir / "pdf" / fname
            prepress.build_pdf(art, spec, pdf, material_id=mid, title=th["name"], set_name=st["name"],
                               origin_label=origin, palette=th["palette"], ai=is_ai)
            v = prepress.verify_pdf(pdf, spec, expect_ai=is_ai)
            svg = jdir / "svg" / f"{mid}.svg"
            svg.write_text(to_svg(art), "utf-8")
            prev = prepress.render_png(pdf, dpi=150, crop="trim")
            sheet = prepress.render_png(pdf, dpi=110)
            mock = mockups.RENDER[spec.key](prev)
            pp, mp, sp_ = jdir / "preview" / f"{mid}.png", jdir / "mockup" / f"{mid}_样机.jpg", jdir / "preview" / f"{mid}_整版.png"
            if is_ai:
                from moyi.aigc import add_visible_label, build_gb45438_record, write_implicit_metadata

                rec = build_gb45438_record(producer="墨以文化", model="SAIG-22+外部AI生图", reserved1=f"order=22;id={mid}")
                write_implicit_metadata(prev, pp, rec)
                write_implicit_metadata(sheet, sp_, rec)
                write_implicit_metadata(add_visible_label(mock, "AI生成"), mp, rec)
            else:
                prev.save(pp)
                sheet.save(sp_)
                mock.save(mp, quality=88)
            set_out["products"].append({"key": spec.key, "name": spec.name, "material_id": mid, "pdf": fname,
                                        "preview": pp.name, "sheet": sp_.name, "mockup": mp.name, "svg": svg.name,
                                        "verify": v, "sha256": sha256_file(pdf)})
        # one design asset row per set (sha of its postcard SVG = the master artwork)
        master = jdir / "svg" / set_out["products"][0]["svg"]
        src_rows.append({"素材名称": f"{st['key']} {st['name']}（矢量母版）", "类型": "矢量图形（程序生成）" if img is None else "矢量图形（由上行底稿描摹）",
                         "来源/出处": "本工具 studio/motifs.py 参数化绘制，无外部图片" if img is None else "本工具 studio/photo.py OpenCV 轮廓描摹",
                         "许可": "墨以文化自有（代码 MIT）", "作者/权利人": "墨以文化", "SHA256": sha256_file(master), "日期": today,
                         "AI生成": "是（底稿为 AI 生成）" if is_ai else "否", "用于": f"{st['name']}：明信片 / 帆布袋 / 冰箱贴"})
        results.append(set_out)

    for f in th["facts"]:
        for s in f["sources"]:
            src_rows.append({"素材名称": f"史实文字 {f['id']}", "类型": "文字（史实引用）", "来源/出处": f"{s['publisher']}《{s['title']}》 {s['url']}",
                             "许可": "事实性信息，注明出处引用", "作者/权利人": s["publisher"], "SHA256": sha256_bytes(f["zh"].encode("utf-8")),
                             "日期": today, "AI生成": "否", "用于": f"印在图案上：“{f['zh']}”"})
    src_rows.append(font_row(today))
    src_rows.append({"素材名称": "配色方案 " + " ".join(th["palette"].values()), "类型": "配色", "来源/出处": "本工具预设（studio/themes.py）",
                     "许可": "墨以文化自有", "作者/权利人": "墨以文化", "SHA256": sha256_bytes(json.dumps(th["palette"]).encode()),
                     "日期": today, "AI生成": "否", "用于": "全部图案"})
    src_rows.append({"素材名称": "印前代码（出血/裁切线/校验思路）", "类型": "软件", "来源/出处": "github.com/37chengshan/saig-22-laojie-pattern-studio（改编）",
                     "许可": "MIT（随包附许可全文）", "作者/权利人": "37chengshan", "SHA256": sha256_file(ORDER / "LICENSE-37chengshan-MIT.txt"),
                     "日期": today, "AI生成": "否", "用于": "生成工具本身，不出现在图案上"})
    for i, r in enumerate(src_rows, 1):
        r["编号"] = f"S{i:02d}"

    pdfs = [p for s in results for p in s["products"]]
    job = {"id": jid, "theme": th["name"], "theme_known": th["known"], "note": th["note"], "mode": mode, "ai": is_ai,
           "origin": origin, "palette": th["palette"], "facts": th["facts"], "sets": results, "sources": src_rows,
           "source_check": check_sources(src_rows), "all_passed": all(p["verify"]["all_passed"] for p in pdfs),
           "total_pdf_bytes": sum(p["verify"]["bytes"] for p in pdfs), "seconds": 0.0, "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    _write_tables(jdir, job)
    job["seconds"] = round(time.time() - t0, 1)
    (jdir / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=1), "utf-8")
    build_zip(jdir, job)
    job["zip_bytes"] = (jdir / zip_name(job)).stat().st_size
    (jdir / "job.json").write_text(json.dumps(job, ensure_ascii=False, indent=1), "utf-8")
    con = _db()
    con.execute("insert or replace into jobs values(?,?,?,?,?,?,?,?,?)",
                (jid, t0, th["name"], mode, int(is_ai), len(pdfs), int(job["all_passed"]), job["total_pdf_bytes"], ""))
    con.commit()
    con.close()
    return job


def check_sources(rows: list[dict]) -> dict:
    missing = [(r.get("编号", "?"), k) for r in rows for k in REQUIRED if not str(r.get(k, "")).strip()]
    warn = [r["编号"] for r in rows if "⚠" in r.get("许可", "")]
    return {"rows": len(rows), "missing": missing, "complete": not missing, "warnings": warn}


# ---------------------------------------------------------------- tables / spec sheet / zip
def spec_rows(job) -> list[list]:
    out = [["物料编号", "产品", "成品尺寸(mm)", "出血(mm)", "文件尺寸含出血(mm)", "材质", "工艺", "数量", "备注", "文件"]]
    for s in job["sets"]:
        for p in s["products"]:
            sp = prepress.PRODUCT_BY_KEY[p["key"]]
            out.append([p["material_id"], f"{sp.name}（{s['name']}）", f"{sp.width_mm:g}×{sp.height_mm:g}", f"{sp.bleed_mm:g}",
                        f"{sp.width_mm + 2 * sp.bleed_mm:g}×{sp.height_mm + 2 * sp.bleed_mm:g}", sp.material, sp.craft, sp.qty, sp.note, p["pdf"]])
    return out


def _write_tables(jdir: Path, job: dict):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    rows = job["sources"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=SOURCE_COLS)
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in SOURCE_COLS})
    (jdir / "素材来源表.csv").write_text("\ufeff" + buf.getvalue(), "utf-8")

    wb = Workbook()
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="9A3B2E")

    def sheet(ws, data, widths):
        for r in data:
            ws.append(r)
        for c in ws[1]:
            c.font, c.fill = head, fill
        for i, wd in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = wd
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "素材来源表"
    sheet(ws, [SOURCE_COLS] + [[r.get(k, "") for k in SOURCE_COLS] for r in rows], [7, 28, 16, 46, 26, 18, 30, 12, 14, 34])
    ws2 = wb.create_sheet("输出文件")
    outs = [["物料编号", "文件", "字节", "SHA256", "AI生成", "印前校验"]]
    for s in job["sets"]:
        for p in s["products"]:
            outs.append([p["material_id"], p["pdf"], p["verify"]["bytes"], p["sha256"], "是" if job["ai"] else "否",
                         "通过" if p["verify"]["all_passed"] else "未通过：" + "、".join(k for k, v in p["verify"]["checks"].items() if not v)])
    sheet(ws2, outs, [22, 60, 10, 66, 8, 16])
    ws3 = wb.create_sheet("印厂规格单")
    sheet(ws3, spec_rows(job), [22, 26, 14, 9, 18, 34, 36, 8, 40, 60])
    wb.save(jdir / "素材来源表.xlsx")
    _spec_pdf(jdir / "印厂规格单.pdf", job)


def _spec_pdf(path: Path, job: dict):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from moyi import fonts

    fn = fonts.reportlab("print")
    st = ParagraphStyle("c", fontName=fn, fontSize=7.5, leading=10)
    h1 = ParagraphStyle("h", fontName=fn, fontSize=15, leading=20)
    body = ParagraphStyle("b", fontName=fn, fontSize=9, leading=13)
    doc = SimpleDocTemplate(str(path), pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm,
                            bottomMargin=12 * mm, title="印厂规格单", author="墨以文化")
    data = [[Paragraph(str(c), st) for c in r[:9]] for r in spec_rows(job)]
    t = Table(data, colWidths=[30 * mm, 30 * mm, 20 * mm, 12 * mm, 24 * mm, 38 * mm, 42 * mm, 12 * mm, 60 * mm], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F1E4D2")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    notes = [
        f"主题：{job['theme']}　　来源：{job['origin']}　　生成：{job['created']}　　任务号：{job['id']}",
        "文件：每个 PDF 一页，1:1；TrimBox = 成品尺寸，BleedBox = 成品 + 出血；裁切线、套准标、色条与文字说明都在出血以外，不会印到成品上。",
        "颜色：图案为 CMYK 矢量，未嵌 ICC，请按贵厂设备出数码样确认色彩后再批量印刷。字体已子集嵌入。",
        "冰箱贴：模切线为专色 CutContour（洋红显示、叠印、不出墨），R4 mm 圆角。帆布袋：印面 240×280 mm，上沿距袋口约 70 mm 居中。",
        "AI 生成内容：" + ("本批图案底稿由 AI 生成，图面已印“AI生成”字样，PDF 内含 GB 45438-2025 隐式标识，请勿去除。" if job["ai"] else "本批图案无 AI 生成内容。"),
    ]
    story = [Paragraph("印厂规格单 · 墨以文化 江岸老街文创", h1), Spacer(1, 4 * mm)] + [Paragraph(n, body) for n in notes] + [Spacer(1, 4 * mm), t]
    doc.build(story)


def zip_name(job) -> str:
    return f"打样包_{job['theme']}_{job['id']}.zip"


README_TXT = """墨以文化 · 江岸老街文创图案 一键打样包
====================================
主题：{theme}　任务号：{id}　生成时间：{created}
来源：{origin}

目录
  印刷稿/       9 个印刷 PDF（3 套图案 × 明信片 / 帆布袋 / 冰箱贴），矢量，CMYK，带出血与裁切线
  预览/         每个 PDF 的成品尺寸预览 PNG 与整版（含裁切线）预览
  样机/         明信片、帆布袋、冰箱贴效果图（示意，非实拍）
  矢量源文件/   SVG 母版，可在 Illustrator / Inkscape 中继续编辑
  素材来源表.csv / 素材来源表.xlsx（含“输出文件”“印厂规格单”两个工作表）
  印厂规格单.pdf  尺寸、出血、材质、工艺、数量
  印前校验报告.json  每个 PDF 的 Trim/Bleed Box、出血、裁切线位置、字体嵌入、位图 DPI、AIGC 标识校验结果
  LICENSE-37chengshan-MIT.txt  本工具部分印前代码改编自该 MIT 项目

尺寸
  明信片  148×100 mm，四周出血 3 mm（文件 154×106 mm）
  帆布袋  印面 240×280 mm，四周出血 5 mm（文件 250×290 mm）
  冰箱贴  70×50 mm，四周出血 3 mm（文件 76×56 mm），CutContour 专色模切线 R4

图上建筑元素均为“风格化纹样，非建筑测绘”；图上史实文字摘自经核实的知识库并在素材来源表注明出处。
印前校验：{passed}
{ai_note}
"""


def build_zip(jdir: Path, job: dict) -> Path:
    zp = jdir / zip_name(job)
    report = [{"material_id": p["material_id"], **{k: p["verify"][k] for k in ("file", "bytes", "trim_mm", "bleed_margins_mm", "media_mm",
                                                                               "vector_only", "min_raster_dpi", "fonts_embedded", "aigc", "checks", "all_passed")}}
              for s in job["sets"] for p in s["products"]]
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for s in job["sets"]:
            for p in s["products"]:
                z.write(jdir / "pdf" / p["pdf"], f"印刷稿/{p['pdf']}")
                z.write(jdir / "preview" / p["preview"], f"预览/{p['preview']}")
                z.write(jdir / "preview" / p["sheet"], f"预览/{p['sheet']}")
                z.write(jdir / "mockup" / p["mockup"], f"样机/{p['mockup']}")
                z.write(jdir / "svg" / p["svg"], f"矢量源文件/{p['svg']}")
        for f in (jdir / "src").iterdir():
            z.write(f, f"底稿/{f.name}")
        for n in ("素材来源表.csv", "素材来源表.xlsx", "印厂规格单.pdf"):
            z.write(jdir / n, n)
        z.writestr("印前校验报告.json", json.dumps(report, ensure_ascii=False, indent=1))
        z.write(ORDER / "LICENSE-37chengshan-MIT.txt", "LICENSE-37chengshan-MIT.txt")
        z.writestr("说明.txt", README_TXT.format(theme=job["theme"], id=job["id"], created=job["created"], origin=job["origin"],
                                               passed="9/9 通过" if job["all_passed"] else "有未通过项，详见校验报告",
                                               ai_note="AI 标识：本批底稿为 AI 生成，图面印“AI生成”，PDF/PNG 含隐式标识。" if job["ai"] else "本批不含 AI 生成内容。"))
    return zp
