"""接收用户上传的图片：校验、摆正、缩小，再交给看图模型或存库。

不信任浏览器报的文件类型，用 Pillow 真的解码一遍；手机原图动辄 5–10MB，直接发给模型又慢又贵，
统一缩到长边 1568 像素以内的 JPEG（多数看图模型超过这个尺寸也会自己缩小）。
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_SIDE = 1568
MAX_PIXELS = 50_000_000  # 防“解压炸弹”：文件很小、解开后几亿像素的图


@dataclass(frozen=True, slots=True)
class Photo:
    data: bytes
    mime: str
    width: int
    height: int

    def for_llm(self) -> tuple[bytes, str]:
        """配合 ``saigkit.llm.user(文字, photo.for_llm())`` 使用。"""
        return self.data, self.mime


def read_photo(upload: UploadFile, *, max_bytes: int = MAX_UPLOAD_BYTES, max_side: int = MAX_SIDE) -> Photo:
    """读出一张上传的图片。不是图片、太大、解不开，都用同一种报错形状告诉前端。"""
    raw = upload.file.read(max_bytes + 1)
    if not raw:
        raise HTTPException(422, "没有收到图片")
    if len(raw) > max_bytes:
        raise HTTPException(413, f"图片太大了，请不要超过 {max_bytes // 1024 // 1024}MB")
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise HTTPException(413, "图片尺寸太大了")
            image = ImageOps.exif_transpose(opened)  # 手机竖拍的照片靠 EXIF 标记方向，先摆正
            image.thumbnail((max_side, max_side))
            if image.mode not in ("RGB", "L"):
                flat = Image.new("RGB", image.size, "white")  # 透明底铺成白色
                rgba = image.convert("RGBA")
                flat.paste(rgba, mask=rgba.getchannel("A"))
                image = flat
            out = io.BytesIO()
            image.save(out, "JPEG", quality=85, optimize=True)  # 重新编码，顺带去掉位置等 EXIF 信息
            return Photo(data=out.getvalue(), mime="image/jpeg", width=image.width, height=image.height)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "这个文件不是能识别的图片，请换一张 JPG 或 PNG") from exc
