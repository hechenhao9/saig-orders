"""AI 生成内容标识：写入并读回隐式标识（元数据），按《人工智能生成合成内容标识办法》和 GB 45438-2025。

- PNG：iTXt 文本块 "AIGC"（JSON）+ XMP（XML:com.adobe.xmp，TC260:AIGC 属性）
- JPEG：EXIF ImageDescription / UserComment（JSON）+ XMP（APP1）
- PDF：文档信息 Keywords / Subject + XMP 元数据流（TC260:AIGC）
显式标识（看得见的「AI生成」角标和说明文字）在排版时加，见 o20_layout.py。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image
from PIL.PngImagePlugin import PngInfo

NS = "http://www.tc260.org.cn/ns/AIGC/1.0/"
PRODUCER = "陶仙居小店后台#20海报图文"


def meta(model: str, what: str, label: str = "1", propagator: str = "") -> dict:
    """GB 45438-2025 implicit-label fields. Label: 1 = 属于 AI 生成合成内容."""
    pid = hashlib.sha1(f"{what}{time.time()}".encode()).hexdigest()[:16]
    return {"Label": label, "ContentProducer": PRODUCER, "ProduceID": pid,
            "ReservedCode1": f"model={model};item={what}", "ContentPropagator": propagator, "PropagateID": "",
            "ReservedCode2": ""}


def xmp(m: dict) -> bytes:
    j = escape(json.dumps(m, ensure_ascii=False))
    desc = "AI生成" if m.get("Label") == "1" else "含AI生成内容"
    return ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description rdf:about="" xmlns:TC260="{NS}" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<TC260:AIGC>{j}</TC260:AIGC>'
            f'<dc:description><rdf:Alt><rdf:li xml:lang="x-default">{desc}</rdf:li></rdf:Alt></dc:description>'
            '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>').encode("utf-8")


def _from_xmp(data) -> dict | None:
    if not data:
        return None
    s = data.decode("utf-8", "ignore") if isinstance(data, (bytes, bytearray)) else str(data)
    mm = re.search(r"<TC260:AIGC>(.*?)</TC260:AIGC>", s, re.S)
    if not mm:
        return None
    from xml.sax.saxutils import unescape
    try:
        return json.loads(unescape(mm.group(1), {"&quot;": '"', "&apos;": "'"}))
    except ValueError:
        return None


def save_png(img: Image.Image, path: Path, m: dict | None, dpi: int | None = None) -> None:
    info = PngInfo()
    if m:
        info.add_itxt("AIGC", json.dumps(m, ensure_ascii=False))
        info.add_itxt("XML:com.adobe.xmp", xmp(m).decode("utf-8"))
    kw = {"pnginfo": info, "optimize": False, "compress_level": 6}
    if dpi:
        kw["dpi"] = (dpi, dpi)
    img.save(path, "PNG", **kw)


def save_jpeg(img: Image.Image, path: Path, m: dict | None, quality: int = 92, dpi: int | None = None) -> None:
    kw = {"quality": quality, "subsampling": 0 if quality >= 90 else 2}
    if m:
        ex = Image.Exif()
        js = json.dumps(m, ensure_ascii=False)
        ex[0x010E] = "AIGC " + json.dumps(m)              # ImageDescription (ASCII-safe JSON)
        ex.get_ifd(0x8769)[0x9286] = b"UNICODE\0" + js.encode("utf-16-be")  # UserComment (Exif IFD)
        kw["exif"] = ex.tobytes()
        kw["xmp"] = xmp(m)
    if dpi:
        kw["dpi"] = (dpi, dpi)
    img.convert("RGB" if img.mode not in ("RGB", "CMYK", "L") else img.mode).save(path, "JPEG", **kw)


def tag_pdf(path: Path, m: dict | None, title: str = "") -> None:
    import pikepdf
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        if title:
            pdf.docinfo["/Title"] = title
        pdf.docinfo["/Creator"] = PRODUCER
        if m:
            pdf.docinfo["/Keywords"] = "AIGC " + json.dumps(m, ensure_ascii=False)
            pdf.docinfo["/Subject"] = "含AI生成内容"
            pdf.Root.Metadata = pdf.make_stream(xmp(m), Type=pikepdf.Name.Metadata, Subtype=pikepdf.Name.XML)
        pdf.save(path)


def read(path: Path) -> dict:
    """Read back every implicit label a file carries. Returns {"fields": {...}, "where": [...]}."""
    path = Path(path)
    where, found = [], None
    suf = path.suffix.lower()
    try:
        if suf == ".png":
            im = Image.open(path)
            t = getattr(im, "text", {}) or {}
            if "AIGC" in t:
                found = json.loads(t["AIGC"])
                where.append("PNG iTXt")
            x = _from_xmp(t.get("XML:com.adobe.xmp"))
            if x:
                found = found or x
                where.append("PNG XMP")
        elif suf in (".jpg", ".jpeg"):
            im = Image.open(path)
            ex = im.getexif()
            d = ex.get(0x010E)
            if isinstance(d, str) and d.startswith("AIGC "):
                found = json.loads(d[5:])
                where.append("EXIF ImageDescription")
            sub = ex.get_ifd(0x8769)
            uc = sub.get(0x9286) if sub else None
            if uc:
                where.append("EXIF UserComment")
            x = _from_xmp(im.info.get("xmp"))
            if x:
                found = found or x
                where.append("JPEG XMP")
        elif suf == ".pdf":
            import pikepdf
            with pikepdf.open(path) as pdf:
                k = str(pdf.docinfo.get("/Keywords", ""))
                if k.startswith("AIGC "):
                    found = json.loads(k[5:])
                    where.append("PDF Keywords")
                if "/Metadata" in pdf.Root:
                    x = _from_xmp(pdf.Root.Metadata.read_bytes())
                    if x:
                        found = found or x
                        where.append("PDF XMP")
    except Exception as e:  # a broken file is reported, not raised
        return {"fields": None, "where": [], "error": str(e)}
    return {"fields": found, "where": where}
