"""视频 AIGC 标识自查与补加（GB 45438-2025 第 5 章视频要求）。

- 显式标识：标准要求在视频起始画面和播放周边适当位置有显著提示（可在末尾、中间加）。这里抽 起始 / 1 秒 /
  1/4 / 1/2 / 3/4 / 末尾 六帧做 OCR，起始画面（前 1 秒内）有合格标识才算「有」，并报告其余帧是否持续显示。
- 隐式标识：读视频文件元数据里的 AIGC 字段（MP4/MOV 的 comment / description / AIGC 标签，MKV/WebM 的 tags）。
- 补加：画面右下角持续叠加「AI生成」（字高 ≥ 短边 5%），并把 GB 45438 的 7 个键写进元数据；
  原视频带他人隐式标识时拒绝处理（红线：不去除、不覆盖他人标识）。
ffmpeg 用 imageio-ffmpeg 自带的二进制（Windows / macOS / Linux 都有），不需要另装。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
SAMPLES = [("起始画面", 0.0), ("第 1 秒", 1.0), ("1/4 处", 0.25), ("中间", 0.5), ("3/4 处", 0.75), ("末尾", 1.0)]


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise RuntimeError("没有 ffmpeg：pip install imageio-ffmpeg") from None
        return exe


def _run(args: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    kw = {"creationflags": 0x08000000} if hasattr(subprocess, "CREATE_NO_WINDOW") else {}
    return subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", *args], capture_output=True, timeout=timeout, **kw)


def probe(path: Path) -> dict:
    """时长、分辨率、帧率（从 ffmpeg -i 的输出里读）。"""
    err = _run(["-i", str(path)], 60).stderr.decode("utf-8", "replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", err)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    m = re.search(r"(\d+(?:\.\d+)?)\s*fps", err)
    return {"duration": round(dur, 2), "width": w, "height": h, "fps": float(m.group(1)) if m else None, "raw": err}


def frame_at(path: Path, t: float) -> Image.Image | None:
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "f.png"
        _run(["-ss", f"{max(0.0, t):.3f}", "-i", str(path), "-frames:v", "1", "-y", str(out)], 120)
        if out.exists():
            return Image.open(out).convert("RGB")
    return None


def read_meta(path: Path) -> dict:
    """视频元数据里的全部标签和 AIGC 隐式标识。"""
    from common.moyi import aigc

    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "meta.txt"
        _run(["-i", str(path), "-f", "ffmetadata", "-y", str(out)], 60)
        text = out.read_text("utf-8", "replace") if out.exists() else ""
    tags = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith((";", "[")):
            k, _, v = line.partition("=")
            tags[k.strip()] = v.replace("\\=", "=").replace("\\;", ";").replace("\\#", "#").strip()
    rec = None
    chan = []
    for k, v in tags.items():
        r = aigc._extract_aigc_json_from_text(v) if ("AIGC" in k.upper() or "ContentProducer" in v or "Label" in v) else None
        if r:
            rec = rec or r
            chan.append(f"视频元数据:{k}")
    ext = []
    blob = path.read_bytes()[: 8 * 1024 * 1024] + path.read_bytes()[-8 * 1024 * 1024:]
    if b"c2pa" in blob and (b"jumb" in blob or b"urn:c2pa" in blob):
        ext.append("C2PA 内容凭证（JUMBF）")
    return {"has_implicit_mark": rec is not None or bool(ext), "aigc": rec, "channels": chan, "tags": tags,
            "external_signals": ext, "gb45438_compliant": bool(rec) and str(rec.get("Label", "")) in ("1", "2", "3")}


def inspect(path: Path, engine) -> dict:
    """抽帧查显式标识 + 读元数据查隐式标识，给出结论。"""
    info = probe(path)
    dur = info["duration"] or 0
    frames = []
    seen = set()
    for label, pos in SAMPLES:
        t = pos if label in ("起始画面", "第 1 秒") else pos * dur
        if label == "末尾":
            t = max(0.0, dur - 0.2)
        t = min(t, max(0.0, dur - 0.05))
        key = round(t, 1)
        if key in seen:
            continue
        seen.add(key)
        im = frame_at(path, t)
        if im is None:
            continue
        det = engine.detect_explicit(im)
        comp = engine.explicit_compliance(det)
        frames.append({"label": label, "t": round(t, 2), "verdict": det["verdict"], "ok": comp["ok"],
                       "text": det["hits"][0]["ocr"] if det["hits"] else "", "compliance": comp["summary"], "_img": im})
    if not frames:
        raise ValueError("读不出视频画面（文件损坏或编码不支持）")
    start = [f for f in frames if f["t"] <= 1.0]
    start_ok = any(f["verdict"] == "有" for f in start)
    start_std = any(f["verdict"] == "有" and f["ok"] for f in start)
    n_has = sum(f["verdict"] == "有" for f in frames)
    meta = read_meta(path)
    gaps = []
    if not start_ok:
        gaps.append("起始画面缺显式标识")
    elif not start_std:
        gaps.append("起始画面的显式标识不规范")
    if not meta["has_implicit_mark"]:
        gaps.append("缺隐式标识（元数据）")
    any_ai = n_has > 0 or meta["has_implicit_mark"]
    if not gaps:
        concl = "双标识齐全，可以发布" + ("" if n_has == len(frames) else f"（显式标识只在 {n_has}/{len(frames)} 个抽样帧出现，建议全程显示）")
    elif not any_ai:
        concl = "未发现任何 AI 标识：如果是 AI 生成的视频，发布前必须补加；如果不是，可以发布"
    else:
        concl = "需整改：" + "、".join(gaps)
    return {"video": {k: info[k] for k in ("duration", "width", "height", "fps")},
            "frames": frames, "start_has_mark": start_ok, "start_compliant": start_std, "frames_with_mark": n_has,
            "implicit": meta, "conclusion": concl,
            "explicit": {"verdict": "有" if start_ok else ("存疑" if n_has else "无"),
                         "hits": [{"ocr": f["text"]} for f in frames if f["text"]][:1]},
            "compliance": {"ok": start_std, "summary": "起始画面有合格标识" if start_std else ("起始画面无标识" if not start_ok else "标识不规范")}}


def mark(src: Path, out: Path, record: dict, text: str = "AI生成", position: str = "br", burn: bool = True) -> dict:
    """叠加显式标识（整段视频持续显示）并写入隐式标识，音频原样复制。"""
    from common.moyi import aigc

    info = probe(src)
    if not info["width"]:
        raise ValueError("读不出视频分辨率")
    args = ["-i", str(src)]
    vf = []
    with tempfile.TemporaryDirectory() as td:
        if burn:
            # 用和图片同一套规则画标识（字高 ≥ 短边 5%），透明底 PNG 叠到视频上
            canvas = Image.new("RGB", (info["width"], info["height"]), (128, 128, 128))
            from PIL import ImageChops

            lab = aigc.add_visible_label(canvas, text, position).convert("RGB")
            mask = ImageChops.difference(lab, canvas).convert("L").point(lambda v: 255 if v else 0)
            ov = lab.convert("RGBA")
            ov.putalpha(mask)
            png = Path(td) / "label.png"
            ov.save(png)
            args += ["-i", str(png)]
            vf = ["-filter_complex", "[0:v][1:v]overlay=0:0:format=auto[v]", "-map", "[v]", "-map", "0:a?",
                  "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "copy"]
        else:
            vf = ["-map", "0", "-c", "copy"]
        js = json.dumps(record, ensure_ascii=True, separators=(",", ":"))
        meta = ["-metadata", f"comment=AIGC:{js}", "-metadata", f"description=AIGC:{js}"]
        if out.suffix.lower() in (".mp4", ".mov", ".m4v"):
            meta += ["-movflags", "+use_metadata_tags", "-metadata", f"AIGC={js}"]
        r = _run(args + vf + meta + ["-y", str(out)], 1800)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError("ffmpeg 处理失败：" + r.stderr.decode("utf-8", "replace")[-400:])
    return {"output": out.name, "burned": burn}
