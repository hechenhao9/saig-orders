"""Find a Chinese-capable font on Windows, macOS or Linux (nothing is bundled)."""
from __future__ import annotations

import functools
import os
from pathlib import Path

from PIL import ImageFont

CANDIDATES = [
    # (path, index) — regular weight first
    ("C:/Windows/Fonts/msyh.ttc", 0), ("C:/Windows/Fonts/msyh.ttf", 0), ("C:/Windows/Fonts/simhei.ttf", 0),
    ("C:/Windows/Fonts/simsun.ttc", 0),
    ("/System/Library/Fonts/STHeiti Medium.ttc", 0), ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
    ("/Library/Fonts/Arial Unicode.ttf", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0), ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 2),
    ("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", 2),
]
BOLD = [("C:/Windows/Fonts/msyhbd.ttc", 0), ("C:/Windows/Fonts/msyhbd.ttf", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 2)]


@functools.lru_cache(maxsize=4)
def font_path(bold: bool = False) -> tuple[str, int] | None:
    env = os.environ.get("SAIG_FONT")
    if env and Path(env).exists():
        return env, 0
    for p, i in (BOLD if bold else []) + CANDIDATES:
        if Path(p).exists():
            return p, i
    return None


@functools.lru_cache(maxsize=256)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    fp = font_path(bold)
    if fp:
        return ImageFont.truetype(fp[0], int(size), index=fp[1])
    return ImageFont.load_default(size=int(size))


def text_w(draw, text, f) -> float:
    b = draw.textbbox((0, 0), text, font=f)
    return b[2] - b[0]


def fit(draw, text: str, max_w: float, start: int, bold=False, min_size=8):
    """Largest font size (<= start) whose rendering of `text` fits max_w."""
    s = int(start)
    while s > min_size and text_w(draw, text, font(s, bold)) > max_w:
        s = int(s * 0.92)
    return font(s, bold)
