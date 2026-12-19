"""#22 老街文创图案设计助手 — local web app (http://127.0.0.1:8022/).

Typed theme → 3 vector pattern sets offline; or your own photo → 3 traced sets; optional AI reference image (labelled).
Each set is placed on postcard / tote / fridge magnet as print-ready PDFs with bleed, verified, packed into a proof ZIP.
Builds on 37chengshan/saig-22-laojie-pattern-studio (MIT, see LICENSE-37chengshan-MIT.txt).
"""
import os
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from saig.server import make_app, run  # noqa: E402

from studio import aiimg, job, prepress, themes  # noqa: E402

app = make_app(HERE, "#22 老街文创图案设计助手")
LOCK = threading.Lock()  # one job at a time (ReportLab font registry, CPU)
MAX_UPLOAD = 25 * 1024 * 1024


@app.get("/health")
def health():
    from moyi import fonts

    f = fonts.find("print")
    return {"ok": bool(f), "order": "22", "font": f[0] if f else None, "ai_image_api": aiimg.available(),
            "kb_buildings": len(themes.kb()["buildings"])}


@app.get("/api/presets")
def presets():
    return {"presets": themes.preset_list(), "ai_available": aiimg.available(), "ai_model": aiimg.config()["model"],
            "products": [{"key": p.key, "name": p.name, "w": p.width_mm, "h": p.height_mm, "bleed": p.bleed_mm,
                          "material": p.material, "craft": p.craft, "qty": p.qty} for p in prepress.PRODUCTS],
            "font": job.font_row("")}


@app.get("/api/resolve")
def resolve(q: str = ""):
    th = themes.resolve(q)
    return {"name": th["name"], "known": th["known"], "note": th["note"], "facts": th["facts"], "palette": th["palette"]}


@app.post("/api/generate")
def generate(theme: str = Form("黎黄陂路"), mode: str = Form("theme"), declare: str = Form(""), author: str = Form(""),
             shot_date: str = Form(""), photo: UploadFile | None = File(None)):
    theme = (theme or "").strip()[:24] or "黎黄陂路"
    kw = {}
    if mode == "photo":
        if declare != "1":
            raise HTTPException(400, "请先勾选声明：照片为本人拍摄或本人拥有著作权（不得使用网络下载图片）")
        if photo is None:
            raise HTTPException(400, "请选择一张照片")
        data = photo.file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(400, "照片超过 25 MB")
        try:
            from PIL import Image
            import io

            Image.open(io.BytesIO(data)).verify()
        except Exception:
            raise HTTPException(400, "无法识别的图片文件")
        kw = {"photo_bytes": data, "photo_name": photo.filename or "photo.jpg", "photo_author": author.strip()[:40],
              "photo_date": shot_date.strip()[:20]}
    elif mode == "ai":
        if not aiimg.available():
            raise HTTPException(400, "未配置 AI 画图模型（右下角 AI 面板或 llm.env），请用“输入主题”或“上传自摄照片”")
        prompt = aiimg.prompt_for(themes.resolve(theme))
        try:
            img = aiimg.generate(prompt)
        except Exception as e:  # network / quota / format
            raise HTTPException(502, f"AI 生图失败：{e}")
        kw = {"ai_image": img, "ai_prompt": prompt, "ai_model": aiimg.config()["model"]}
    elif mode != "theme":
        raise HTTPException(400, "未知模式")
    with LOCK:
        try:
            return job.run(theme, mode=mode, **kw)
        except ValueError as e:
            raise HTTPException(400, str(e))


@app.get("/api/jobs")
def jobs():
    return job.history(40)


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    try:
        return job.load(jid)
    except FileNotFoundError:
        raise HTTPException(404, "没有这个任务")


@app.get("/files/{jid}/{sub}/{name}")
def files(jid: str, sub: str, name: str):
    if sub not in ("pdf", "preview", "mockup", "svg", "src", "root"):
        raise HTTPException(404)
    base = job.JOBS / Path(jid).name
    p = (base if sub == "root" else base / sub) / Path(name).name
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, filename=p.name if sub in ("pdf", "svg", "root") else None)


@app.get("/api/jobs/{jid}/zip")
def get_zip(jid: str):
    j = get_job(jid)
    p = job.JOBS / j["id"] / job.zip_name(j)
    return FileResponse(p, filename=p.name, media_type="application/zip")


if __name__ == "__main__":
    run(app, int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get("SAIG22_PORT", 8022)))
