"""#25 AIGC 作品标识和版权自查工具 — 本机网页 http://127.0.0.1:8025/"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

from common.moyi import aigc  # noqa: E402
from common.saig.server import make_app, run  # noqa: E402

import engine  # noqa: E402
import video  # noqa: E402
from registry import FIELDS, SOURCE_TYPES, Registry  # noqa: E402

SAVES = HERE / "saves"
UP, OUT, THUMB = SAVES / "uploads", SAVES / "out", SAVES / "thumbs"
CACHE = SAVES / "inspect_cache"
for d in (UP, OUT, THUMB):
    d.mkdir(parents=True, exist_ok=True)
REG = Registry(SAVES / "registry.db")
CHECKS = SAVES / "checks.db"
_lock = threading.Lock()
EXTS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"} | video.VIDEO_EXTS

app = make_app(HERE, "#25 AIGC 作品标识和版权自查工具")
if (HERE / "testset").exists():
    from fastapi.staticfiles import StaticFiles

    app.mount("/testset", StaticFiles(directory=HERE / "testset"), name="testset")


def _cdb():
    c = sqlite3.connect(CHECKS)
    c.execute("CREATE TABLE IF NOT EXISTS checks(id INTEGER PRIMARY KEY, batch TEXT, ts TEXT, file_id TEXT, name TEXT, "
              "explicit TEXT, explicit_text TEXT, compliance TEXT, implicit TEXT, producer TEXT, c2pa TEXT, conclusion TEXT, ms INTEGER)")
    return c


def _store(data: bytes, name: str, folder: Path = UP) -> tuple[str, Path]:
    ext = Path(name).suffix.lower()
    if ext not in EXTS:
        raise HTTPException(400, f"不支持的格式 {ext or '(无扩展名)'}：请上传 PNG / JPEG / WebP / PDF 或 MP4 / MOV / WebM / MKV 视频")
    fid = hashlib.sha256(data).hexdigest()[:16] + (".jpg" if ext == ".jpeg" else ext)
    p = folder / fid
    if not p.exists():
        p.write_bytes(data)
    return fid, p


def _thumb(p: Path) -> str:
    t = THUMB / (p.stem + ".jpg")
    if not t.exists():
        if p.suffix == ".pdf":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(str(p))
            im = pdf[0].render(scale=1.2).to_pil()
            pdf.close()
        else:
            im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
        im.thumbnail((900, 900))
        im.save(t, "JPEG", quality=85)
    return f"/api/thumb/{t.name}"


def _image_of(p: Path) -> Image.Image:
    if p.suffix == ".pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(p))
        im = pdf[0].render(scale=200 / 72).to_pil()
        pdf.close()
        return im
    return ImageOps.exif_transpose(Image.open(p)).convert("RGB")


def inspect_video(p: Path, name: str, fid: str) -> dict:
    t0 = time.perf_counter()
    r = video.inspect(p, engine)
    THUMB.mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(r["frames"]):
        im = f.pop("_img")
        if i == 0:
            im.thumbnail((900, 900))
            im.save(THUMB / (Path(fid).stem + ".jpg"), "JPEG", quality=85)
    imp = r["implicit"]
    return {"file_id": fid, "name": name, "thumb": f"/api/thumb/{Path(fid).stem}.jpg", "format": "视频 " + p.suffix.lstrip(".").upper(),
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "is_video": True, "video": r["video"], "frames": r["frames"],
            "frames_with_mark": r["frames_with_mark"],
            "explicit": {"verdict": r["explicit"]["verdict"], "size": [r["video"]["width"], r["video"]["height"]],
                         "hits": [{"text": f["text"], "region": f"{f['label']}（{f['t']} 秒）"} for f in r["frames"] if f["verdict"] == "有"][:1],
                         "suspects": [{"text": f["text"]} for f in r["frames"] if f["text"]][:1]},
            "compliance": {**r["compliance"], "items": [
                {"rule": "起始画面（前 1 秒）有显著提示（GB 45438 5.3）", "ok": r["start_compliant"], "detail": ""}] + [
                {"rule": f"{f['label']} {f['t']} 秒", "ok": f["verdict"] == "有", "detail": f["text"] or "未见标识"} for f in r["frames"]]},
            "implicit": {**imp, "c2pa": bool(imp["external_signals"])}, "conclusion": r["conclusion"],
            "ms": round((time.perf_counter() - t0) * 1000)}


def inspect_path(p: Path, name: str, fid: str) -> dict:
    if p.suffix.lower() in video.VIDEO_EXTS:
        return inspect_video(p, name, fid)
    t0 = time.perf_counter()
    det = engine.detect_explicit(_image_of(p))
    if p.suffix == ".pdf":  # 像素坐标按渲染图计算，缩略图同比例
        pass
    comp = engine.explicit_compliance(det)
    imp = aigc.read_any(p)
    c2pa = any("C2PA" in s for s in imp.get("external_signals", []))
    gaps = []
    if det["verdict"] != "有":
        gaps.append("缺显式标识" if det["verdict"] == "无" else "显式标识存疑（请人工确认）")
    elif not comp["ok"]:
        gaps.append("显式标识不规范")
    if not imp["has_implicit_mark"]:
        gaps.append("缺隐式标识")
    any_ai = det["verdict"] == "有" or imp["has_implicit_mark"]
    if not gaps:
        concl = "双标识齐全，可以发布"
    elif not any_ai and det["verdict"] == "无":
        concl = "未发现任何 AI 标识：如果是 AI 生成的，发布前必须补加；如果不是 AI 生成，可以发布"
    else:
        concl = "需整改：" + "、".join(gaps)
    return {
        "file_id": fid, "name": name, "thumb": _thumb(p), "format": imp.get("format"), "sha256": imp.get("sha256"),
        "explicit": det, "compliance": comp, "implicit": {**imp, "c2pa": c2pa}, "conclusion": concl,
        "ms": round((time.perf_counter() - t0) * 1000),
    }


# 结果缓存的版本号：识别相关的代码有任何改动，旧缓存自动失效
_REV = hashlib.sha256(b"".join(Path(m.__file__).read_bytes() for m in (engine, aigc, video))).hexdigest()[:10]


def inspect_cached(p: Path, name: str, fid: str) -> dict:
    """同一个文件不重复识别。fid 由文件内容的 SHA-256 得来，所以内容相同、识别代码没变时直接取上次的完整结果，
    并在结果里标明 cached；内容或代码任何一个变了都会重新识别。"""
    f = CACHE / f"{fid}.{_REV}.json"
    if f.exists():
        try:
            r = json.loads(f.read_text("utf-8"))
            _thumb(p)                                   # 缩略图被清理过就补上
            return {**r, "name": name, "cached": True}
        except (OSError, ValueError):
            pass                                        # 缓存读不出来就当没有，重新识别
    r = inspect_path(p, name, fid)
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = CACHE / f"{fid}.{_REV}.{threading.get_ident()}.part"
        tmp.write_text(json.dumps(r, ensure_ascii=False), "utf-8")
        tmp.replace(f)                                  # 写完再改名，不会留下半截缓存
    except (OSError, TypeError, ValueError):
        pass
    return r


@app.get("/health")
def health():
    return {"ok": True, "order": "25", "ocr": "RapidOCR (ONNX)", "registry_rows": len(REG.all())}


@app.get("/api/thumb/{name}")
def thumb(name: str):
    p = THUMB / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/file/{fid}")
def get_file(fid: str, dl: str = ""):
    for d in (OUT, UP):
        p = d / Path(fid).name
        if p.exists():
            return FileResponse(p, filename=dl or p.name)
    raise HTTPException(404)


@app.post("/api/inspect")
async def api_inspect(file: UploadFile = File(...), batch: str = Form("")):
    data = await file.read()
    if not data:
        raise HTTPException(400, "空文件")
    fid, p = _store(data, file.filename or "upload.png")
    # 文字识别要 1–3 秒，放到线程池里跑：识别期间页面、缩略图和其他请求照常响应
    r = await run_in_threadpool(inspect_cached, p, file.filename or fid, fid)
    hit = r["explicit"]["hits"][0]["ocr"] if r["explicit"]["hits"] else ""
    with _lock, _cdb() as c:
        c.execute("INSERT INTO checks(batch, ts, file_id, name, explicit, explicit_text, compliance, implicit, producer, c2pa, conclusion, ms)"
                  " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (batch or time.strftime("%Y%m%d"), time.strftime("%Y-%m-%d %H:%M:%S"), fid, r["name"], r["explicit"]["verdict"], hit,
                   r["compliance"]["summary"], "有" if r["implicit"]["has_implicit_mark"] else "无",
                   (r["implicit"].get("aigc") or {}).get("ContentProducer", ""), "有" if r["implicit"]["c2pa"] else "无", r["conclusion"], r["ms"]))
    return r


@app.post("/api/ai_review/{fid}")
def ai_review(fid: str):
    """看图大模型的第二意见：画面里有没有可见的 AI 标识、标识是否醒目，以及可能的版权风险（他人 Logo、明星肖像、
    其他平台水印、名画/影视截图）。结论仍以 OCR 和元数据检查为准，大模型意见供人工复核参考。"""
    import io as _io

    from common.saig import llm
    from PIL import Image
    if not llm.vision_enabled():
        raise HTTPException(400, "没有配置看图模型（右下角 AI 面板里配置）")
    src = next((d / Path(fid).name for d in (UP, THUMB) if (d / Path(fid).name).exists()), None)
    if src is None or src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(400, "只支持图片（视频请看抽帧结果）")
    im = Image.open(src).convert("RGB")
    im.thumbnail((1280, 1280))
    buf = _io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    out = llm.vision("你是 AIGC 内容合规审核员，依据《人工智能生成合成内容标识办法》检查这张图。只输出 JSON："
                     '{"visible_label": "画面上看到的 AI 标识文字，没有写无", "label_ok": "醒目/不够醒目/无", '
                     '"looks_ai": "像/不像/不确定", "copyright_risks": "可能的版权或肖像风险（他人Logo、明星、其他平台水印、名作截图），没有写无", '
                     '"advice": "给发布者的一句话建议，40字内"}', buf.getvalue(), "image/jpeg", order="25", purpose="看图合规复核")
    data = llm.parse_json(out)
    if not isinstance(data, dict):
        if not out:
            raise HTTPException(502, "看图模型没有响应：" + llm.status()["last_error"][:100])
        data = {"advice": out[:120]}
    return {"model": llm.status()["vision_model"], **{k: str(v)[:160] for k, v in data.items()}}


@app.get("/api/checks.csv")
def checks_csv(batch: str = ""):
    with _cdb() as c:
        q = "SELECT ts,name,explicit,explicit_text,compliance,implicit,producer,c2pa,conclusion,ms FROM checks"
        rows = c.execute(q + (" WHERE batch=?" if batch else "") + " ORDER BY id", (batch,) if batch else ()).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["检查时间", "文件", "显式标识", "识别到的文字", "显式标识合规", "隐式标识", "隐式·生成方", "C2PA", "结论", "耗时ms"])
    w.writerows(rows)
    return Response(("\ufeff" + buf.getvalue()).encode("utf-8"), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''%E8%87%AA%E6%9F%A5%E6%8A%A5%E5%91%8A.csv"})


@app.post("/api/mark")
def api_mark(file_id: str = Form(...), text: str = Form("AI生成"), position: str = Form("br"), producer: str = Form("墨以文化"),
             ai_tool: str = Form(""), out_format: str = Form("same")):
    src = UP / Path(file_id).name
    if not src.exists():
        raise HTTPException(404, "请先上传图片")
    if not engine.match_text(text) or not engine._AI.search(text) or not engine._GEN.search(text):
        raise HTTPException(400, "显式标识文字须同时包含“人工智能”或“AI”，以及“生成”或“合成”（GB 45438-2025 第 5.2 条）")
    before = inspect_cached(src, file_id, file_id)
    ext_sig = before["implicit"].get("external_signals") or []
    if ext_sig:  # 红线：重新保存会丢掉别人的内容凭证 / 生成参数 → 拒绝处理，原文件不动
        raise HTTPException(409, "该文件带有他人的隐式信息（" + "、".join(ext_sig) + "），重新保存会丢失这些信息。"
                            "本工具不去除、不覆盖他人标识，因此拒绝处理；请保留原文件发布。")
    ext = src.suffix if out_format == "same" else "." + out_format.strip(".").lower()
    if src.suffix == ".pdf":
        raise HTTPException(400, "PDF 请用命令行 cli.py mark（只写隐式标识，显式标识请在设计稿中加）")
    if src.suffix.lower() in video.VIDEO_EXTS:
        need_burn = not before["compliance"]["ok"]
        rec = aigc.build_gb45438_record(producer=producer, model=ai_tool or "unknown")
        name = Path(file_id).stem + "_已加标识" + (".mp4" if src.suffix.lower() in (".mp4", ".mov", ".m4v") else src.suffix.lower())
        outp = OUT / name
        OUT.mkdir(parents=True, exist_ok=True)
        try:
            video.mark(src, outp, rec, text, position, burn=need_burn)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, str(e)) from e
        after = inspect_path(outp, name, name)
        return {"output": name, "download": f"/api/file/{name}?dl={name}", "added_visible": need_burn, "kept_original_producer": False,
                "record_written": rec, "readback": after["implicit"].get("aigc"), "readback_channels": after["implicit"].get("channels"),
                "readback_ok": after["implicit"].get("aigc") == rec, "after": after}
    img = _image_of(src)
    added_visible = False
    if before["explicit"]["verdict"] != "有" or not before["compliance"]["ok"]:
        img = aigc.add_visible_label(img, text, position)
        added_visible = True
    rec = aigc.build_gb45438_record(producer=producer, model=ai_tool or "unknown")
    name = Path(file_id).stem + "_已加标识" + ext
    outp = OUT / name
    final = aigc.write_implicit_metadata(img, outp, rec, existing_source_path=src)  # 原有生成方字段原样保留
    after = inspect_path(outp, name, name)
    kept = bool(before["implicit"].get("aigc")) and (before["implicit"]["aigc"].get("ContentProducer") == final.get("ContentProducer"))
    return {"output": name, "download": f"/api/file/{name}?dl={name}", "added_visible": added_visible, "kept_original_producer": kept,
            "record_written": final, "readback": after["implicit"].get("aigc"), "readback_channels": after["implicit"].get("channels"),
            "readback_ok": after["implicit"].get("aigc") == final, "after": after}


@app.get("/api/registry")
def reg_list():
    return {"fields": FIELDS, "source_types": SOURCE_TYPES, "rows": REG.all()}


@app.post("/api/registry")
def reg_add(body: dict):
    if not str(body.get("title", "")).strip():
        raise HTTPException(400, "请填写作品名称")
    return REG.add(body)


@app.put("/api/registry/{wid}")
def reg_update(wid: str, body: dict):
    r = REG.update(wid, body)
    if not r:
        raise HTTPException(404)
    return r


@app.get("/api/registry.csv")
def reg_csv():
    return Response(REG.csv_bytes(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''%E4%BD%9C%E5%93%81%E7%99%BB%E8%AE%B0%E8%A1%A8.csv"})


@app.get("/api/registry.xlsx")
def reg_xlsx():
    return Response(REG.xlsx_bytes(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename*=UTF-8''%E4%BD%9C%E5%93%81%E7%99%BB%E8%AE%B0%E8%A1%A8.xlsx"})


@app.get("/api/testset")
def testset():
    own = HERE / "testset" / "own40"
    man = json.loads((own / "manifest.json").read_text("utf-8")) if (own / "manifest.json").exists() else []
    return [{"url": f"/testset/own40/{m['file']}", "file": m["file"]} for m in man]


if __name__ == "__main__":
    threading.Thread(target=engine._ocr, daemon=True).start()  # 预热 OCR 模型
    run(app, 8025)
