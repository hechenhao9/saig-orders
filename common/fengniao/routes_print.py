"""#29 routes: size table + designs -> print PDFs, read back and verified. Files stay under data/fengniao/print/."""
from __future__ import annotations

import io
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image

from . import prepress

router = APIRouter(prefix="/api/print")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _job(jid: str) -> dict:
    try:
        return prepress.load_job(jid)
    except KeyError:
        raise HTTPException(404, "这批文件不存在或已清除") from None


def _row_view(job: dict, row: dict) -> dict:
    out = dict(row)
    try:
        px = prepress.expected_px(job, row)
    except Exception:  # noqa: BLE001
        px = None
    if px:
        out["analysis"] = prepress.analyse(row, px)
    else:
        out["analysis"] = None
        out["missing"] = "没有匹配到设计稿（文件名里写上物料编号即可自动匹配）"
    if job["source"] == "project":
        out["thumb"] = f"/api/projects/{job['pid']}/art/{row['item_no']}.png?px=360"
    elif row.get("design_file"):
        out["thumb"] = f"/api/print/jobs/{job['id']}/thumb/{row['design_file']}"
    res = job.get("results", {}).get(row["item_no"])
    if res and res.get("verify"):
        out["result"] = _result_view(job, res)
    return out


def _result_view(job: dict, res: dict) -> dict:
    f = res["pdf"]["file"]
    return {"ok": res["ok"], "file": f, "bytes": res["pdf"]["bytes"], "pages": res["pdf"]["pages"], "scale": res["pdf"]["scale"],
            "checks": res["verify"]["checks"], "dpi": res["verify"].get("dpi"), "trim_mm": res["verify"].get("trim_mm"),
            "bleed_mm": res["verify"].get("bleed_mm"), "ms": res.get("ms"),
            "pdf_url": f"/api/print/jobs/{job['id']}/pdf/{f}", "preview_url": f"/api/print/jobs/{job['id']}/preview/{f}.png"}


def _view(job: dict) -> dict:
    return {"job": job["id"], "source": job["source"], "pid": job.get("pid"), "title": job.get("title"),
            "rows": [_row_view(job, r) for r in job["rows"]], "errors": job.get("errors", []),
            "designs": job.get("designs", []), "unmatched": job.get("unmatched", [])}


@router.get("/template.xlsx")
def template():
    return Response(prepress.template_xlsx(), media_type=XLSX,
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''%E5%B0%BA%E5%AF%B8%E8%A1%A8%E6%A8%A1%E6%9D%BF.xlsx"})


@router.post("/from-project")
def from_project(body: dict):
    from . import store

    pid = body.get("pid") or ""
    try:
        p = store.load(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    job = prepress.new_job("project", pid)
    job["title"] = p.get("name")
    job["rows"] = prepress.project_rows(pid)
    prepress.save_job(job)
    return _view(job)


@router.post("/upload")
async def upload(table: UploadFile | None = File(None), designs: list[UploadFile] = File(default=[]), title: str = Form("")):
    job = prepress.new_job("upload")
    d = prepress.job_dir(job["id"]) / "designs"
    names = []
    for f in designs:
        name = Path(f.filename or "design").name
        data = await f.read()
        if not data:
            continue
        (d / name).write_bytes(data)
        names.append(name)
    job["designs"] = names
    rows, errors = [], []
    if table is not None and table.filename:
        try:
            raw = prepress.parse_table(await table.read(), table.filename)
        except ValueError as e:
            shutil.rmtree(prepress.job_dir(job["id"]), ignore_errors=True)
            raise HTTPException(400, str(e)) from e
        for r in raw:
            try:
                row = prepress.normalize_row(r)
            except ValueError as e:
                errors.append(str(e))
                continue
            row["design_file"] = prepress.match_design({**row, "design": r.get("design")}, names)
            rows.append(row)
    else:
        raise HTTPException(400, "请上传尺寸表（可先下载模板）")
    used = {r.get("design_file") for r in rows}
    job["unmatched"] = [n for n in names if n not in used and "背" not in n]
    job["rows"], job["errors"] = rows, errors
    job["title"] = title or (Path(table.filename).stem if table else job["id"])
    prepress.save_job(job)
    return _view(job)


@router.get("/jobs/{jid}")
def get_job(jid: str):
    return _view(_job(jid))


@router.put("/jobs/{jid}/rows")
def put_rows(jid: str, body: dict):
    """Inline edits from the size-table grid: re-validate, re-name and re-analyse."""
    job = _job(jid)
    rows, errors = [], []
    for r in body.get("rows", []):
        try:
            row = prepress.normalize_row(r)
        except ValueError as e:
            errors.append(str(e))
            continue
        for k in ("design_file", "point_name", "kind"):
            if r.get(k):
                row[k] = r[k]
        rows.append(row)
    if errors:
        raise HTTPException(400, "；".join(errors))
    job["rows"] = rows
    job["results"] = {}
    prepress.save_job(job)
    return _view(job)


@router.post("/jobs/{jid}/generate-one")
def generate_one(jid: str, body: dict):
    job = _job(jid)
    item = body.get("item_no")
    row = next((r for r in job["rows"] if r["item_no"] == item), None)
    if not row:
        raise HTTPException(404, "尺寸表里没有这个物料编号")
    try:
        res = prepress.generate_one(job, row, allow_low_dpi=bool(body.get("allow_low_dpi")))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"{item} 生成失败：{e}") from e
    prepress.save_job(job)
    if not res.get("verify"):
        return {"ok": False, "item_no": item, "error": res.get("error"), "analysis": res.get("info")}
    return {"ok": res["ok"], "item_no": item, "result": _result_view(job, res)}


@router.post("/jobs/{jid}/finish")
def finish(jid: str, body: dict):
    job = _job(jid)
    if not job.get("results"):
        raise HTTPException(400, "还没有生成任何文件")
    s = prepress.finish(job, body.get("elapsed"))
    s["report_url"] = f"/api/print/jobs/{jid}/report.html"
    s["csv_url"] = f"/api/print/jobs/{jid}/report.csv"
    s["zip_url"] = f"/api/print/jobs/{jid}/zip"
    s["bytes"] = sum(r["pdf"]["bytes"] for r in job["results"].values() if r.get("pdf"))
    return s


def _out(jid: str) -> Path:
    try:
        return prepress.job_dir(jid) / "out"
    except KeyError:
        raise HTTPException(404) from None


@router.get("/jobs/{jid}/pdf/{name}")
def pdf(jid: str, name: str):
    f = _out(jid) / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="application/pdf")


@router.get("/jobs/{jid}/preview/{name}.png")
def preview(jid: str, name: str, w: int = 520):
    f = _out(jid) / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    cache = f.with_name(f".{f.stem}_{min(max(w, 120), 2000)}.png")
    if not cache.exists() or cache.stat().st_mtime < f.stat().st_mtime:
        cache.write_bytes(prepress.preview_png(f, min(max(w, 120), 2000)))
    return FileResponse(cache, media_type="image/png")


@router.get("/jobs/{jid}/thumb/{name}")
def thumb(jid: str, name: str):
    f = prepress.job_dir(jid) / "designs" / Path(name).name
    if not f.exists():
        raise HTTPException(404)
    cache = f.parent / ".thumbs" / (f.name + ".png")
    if not cache.exists():
        cache.parent.mkdir(exist_ok=True)
        img = prepress.load_design(f) if f.suffix.lower() == ".pdf" else Image.open(f)
        img.thumbnail((360, 360))
        img.convert("RGB").save(cache, "PNG")
    return FileResponse(cache, media_type="image/png")


@router.get("/jobs/{jid}/report.html")
def report_html(jid: str):
    f = _out(jid) / "校验报告.html"
    if not f.exists():
        raise HTTPException(404, "先生成文件")
    return FileResponse(f, media_type="text/html; charset=utf-8")


@router.get("/jobs/{jid}/report.csv")
def report_csv(jid: str):
    f = _out(jid) / "校验报告.csv"
    if not f.exists():
        raise HTTPException(404, "先生成文件")
    return FileResponse(f, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''%E6%A0%A1%E9%AA%8C%E6%8A%A5%E5%91%8A.csv"})


@router.get("/jobs/{jid}/zip")
def zip_all(jid: str):
    f = prepress.job_dir(jid) / "印刷文件.zip"
    if not f.exists():
        raise HTTPException(404, "先生成文件")
    return FileResponse(f, media_type="application/zip",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{jid}_%E5%8D%B0%E5%88%B7%E6%96%87%E4%BB%B6.zip"})


@router.delete("/jobs/{jid}")
def delete_job(jid: str):
    """设计稿不外传: wipe the uploaded designs and generated PDFs of this batch from disk."""
    d = prepress.job_dir(jid)
    shutil.rmtree(d, ignore_errors=True)
    return {"ok": True, "deleted": jid, "at": time.time()}


_ = io
