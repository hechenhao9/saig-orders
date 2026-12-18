"""Cross-platform CJK font lookup (Windows / macOS / Linux) for Pillow and ReportLab."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

ROOT = Path(__file__).resolve().parents[2]
WIN = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"

# (path, ttc index). TrueType outlines only, so ReportLab can embed them too.
_SANS = [
    (ROOT / "fonts" / "sans.ttf", 0),
    (WIN / "msyh.ttc", 0), (WIN / "msyh.ttf", 0), (WIN / "simhei.ttf", 0),
    (Path("/System/Library/Fonts/STHeiti Medium.ttc"), 0),
    (Path("/System/Library/Fonts/Hiragino Sans GB.ttc"), 0),
    (Path("/Library/Fonts/Arial Unicode.ttf"), 0),
    (Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"), 0),
    (Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"), 0),
    (Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"), 0),
    (Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"), 0),
]
_SERIF = [
    (ROOT / "fonts" / "serif.ttf", 0),
    (WIN / "simsun.ttc", 0), (WIN / "STSONG.TTF", 0), (WIN / "simfang.ttf", 0),
    (Path("/System/Library/Fonts/Supplemental/Songti.ttc"), 0),
    (Path("/System/Library/Fonts/STHeiti Light.ttc"), 0),
]
_BOLD = [
    (ROOT / "fonts" / "bold.ttf", 0),
    (WIN / "msyhbd.ttc", 0), (WIN / "msyhbd.ttf", 0), (WIN / "simhei.ttf", 0),
]


@lru_cache(None)
def find(style: str = "sans") -> tuple[str, int] | None:
    env = os.environ.get("SAIG_FONT")
    if env and Path(env).exists():
        return env, 0
    order = {"serif": _SERIF + _SANS, "bold": _BOLD + _SANS}.get(style, _SANS)
    for p, i in order:
        if p.exists():
            return str(p), i
    return None


def pil(size: int, style: str = "sans"):
    f = find(style)
    if f:
        try:
            return ImageFont.truetype(f[0], size=size, index=f[1])
        except Exception:
            pass
    return ImageFont.load_default(size=size)


@lru_cache(None)
def reportlab(style: str = "sans") -> str:
    """Register a CJK TTF with ReportLab and return its font name (falls back to built-in CID font)."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for p, i in ({"serif": _SERIF, "bold": _BOLD}.get(style, []) + _SANS):
        if not p.exists():
            continue
        name = f"CJK-{style}-{p.stem}"
        try:
            pdfmetrics.registerFont(TTFont(name, str(p), subfontIndex=i))
            return name
        except Exception:
            continue
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"
