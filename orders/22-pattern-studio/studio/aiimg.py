"""Optional AI reference image via an OpenAI-compatible endpoint (off unless the env vars are set).

  IMAGE_API_BASE   e.g. https://api.example.com        (same variable names as 37chengshan's version)
  IMAGE_API_KEY    bearer key
  IMAGE_MODEL      default gpt-image-1

The returned picture is never printed as a raster: it goes through the photo vectoriser (studio/photo.py) like an
uploaded photo, every derived design carries a printed “AI生成” mark, and PNG/PDF outputs get GB 45438-2025 implicit
metadata. Prompts ask for decorative motifs only — never a likeness of a real historic building.
"""
from __future__ import annotations

import base64
import io
import json
import os
import urllib.request

from PIL import Image


def _llm():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "common"))
    from saig import llm  # noqa: PLC0415
    return llm


def config() -> dict:
    """优先用仓库统一的大模型配置（llm.env，默认比赛方画图模型）；旧的 IMAGE_API_* 环境变量仍可用。"""
    llm = _llm()
    if llm.image_enabled():
        return {"base": "llm.env", "key": "", "model": llm.config()["image"], "unified": True}
    return {"base": (os.environ.get("IMAGE_API_BASE") or "").strip().rstrip("/"),
            "key": (os.environ.get("IMAGE_API_KEY") or "").strip(),
            "model": (os.environ.get("IMAGE_MODEL") or "gpt-image-1").strip()}


def available() -> bool:
    c = config()
    return bool(c.get("unified") or (c["base"] and c["key"]))


def prompt_for(theme: dict) -> str:
    motifs = {"arch": "round-headed arch windows", "brick": "red brick bond", "tea": "tea leaves",
              "dome": "a single onion-dome silhouette", "gate": "a heavy factory gate", "rail": "railway tracks",
              "date": "art-deco numerals"}
    m = ", ".join(motifs[k] for k in theme.get("motifs", []) if k in motifs) or "arch windows, brick"
    return (f"Flat decorative print pattern for cultural souvenirs, inspired by old-street motifs of Hankou: {m}. "
            "Bold shapes, 3-4 flat colours, high contrast, risograph feel. Decorative motifs only: do NOT depict "
            "any specific real building or facade, no text, no letters, no watermark, no people.")


def generate(prompt: str, timeout: float = 120.0) -> Image.Image:
    c = config()
    if c.get("unified"):
        raw = _llm().image(prompt, order="22", purpose="文创图案参考图", timeout=timeout)
        if not raw:
            raise RuntimeError(_llm().status()["last_error"][:120] or "画图模型没有响应")
        return Image.open(io.BytesIO(raw)).convert("RGB")
    if not (c["base"] and c["key"]):
        raise RuntimeError("未配置 IMAGE_API_BASE / IMAGE_API_KEY，AI 生图不可用（其余功能离线可用）")
    url = c["base"] + ("/images/generations" if c["base"].endswith("/v1") else "/v1/images/generations")
    body = json.dumps({"model": c["model"], "prompt": prompt, "size": "1024x1024", "n": 1}).encode()
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {c['key']}",
                                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    item = (d.get("data") or [{}])[0]
    if item.get("b64_json"):
        raw = base64.b64decode(item["b64_json"])
    elif item.get("url"):
        with urllib.request.urlopen(item["url"], timeout=timeout) as r:
            raw = r.read()
    else:
        raise RuntimeError("AI 接口返回中没有图片")
    return Image.open(io.BytesIO(raw)).convert("RGB")
