"""Load an image from a JSON request: either {"sample": "rel/path.jpg"} or {"image": "data:...base64"}."""
from __future__ import annotations

import base64
import io
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, ImageOps


def load_image(item: dict, samples_dir: Path, max_side: int = 1600) -> Image.Image:
    if item.get("sample"):
        p = (samples_dir / item["sample"]).resolve()
        if samples_dir.resolve() not in p.parents or not p.exists():
            raise HTTPException(404, "sample not found")
        img = Image.open(p)
    elif item.get("image"):
        data = item["image"].split(",", 1)[-1]
        img = Image.open(io.BytesIO(base64.b64decode(data)))
    else:
        raise HTTPException(400, "need sample or image")
    img = ImageOps.exif_transpose(img).convert("RGB")
    if max(img.size) > max_side:
        s = max_side / max(img.size)
        img = img.resize((int(img.width * s), int(img.height * s)))
    return img
