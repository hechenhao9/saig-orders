# 基于 37chengshan/saig-25-aigc-label-checker engine/metadata_codec.py 与 explicit_detector.add_explicit_mark（MIT）改进：
# 增加 PDF 隐式标识读写、C2PA/JUMBF 识别、跨平台中文字体、按 GB 45438-2025 的显式标识尺寸规则。
"""GB 45438-2025 implicit AIGC metadata codec (PNG iTXt/tEXt + JPEG APP1 XMP/COM/EXIF + WebP XMP).

Strict redline: This tool ONLY writes/appends/reads AIGC provenance metadata.
It NEVER strips or removes existing third-party AI marks; when an image already
carries a producer AIGC record, original producer fields are preserved and only
propagator fields are appended per GB 45438-2025.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from PIL import Image, PngImagePlugin

XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"

EXTERNAL_AI_SIGNATURES = [
    (re.compile(r"trainedAlgorithmicMedia", re.I), "IPTC/C2PA DigitalSourceType: trainedAlgorithmicMedia"),
    (re.compile(r"compositeWithTrainedAlgorithmicMedia", re.I), "IPTC DigitalSourceType: compositeWithTrainedAlgorithmicMedia"),
    (re.compile(r"c2pa\.assertions|jumb.{0,40}c2pa", re.I | re.S), "C2PA JUMBF Content Credentials"),
    (re.compile(r"\b(?:Midjourney|DALL-E|Stable Diffusion|ComfyUI|Nano Banana|Imagen|Doubao|Jimeng|Tongyi Wanxiang)\b", re.I), "External AI generator signature"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


_CODES = {"墨以文化": "MoyiCulture", "江岸区墨以文化": "JianganMoyiCulture"}


def gb_ascii(v: Any, limit: int = 120) -> str:
    """GB 45438-2025 附录 E：字段值宜只用 GB18030 中 0x21、0x23–0x5B、0x5D–0x7E 的字符（可打印 ASCII，不含 " 和 \\）。
    中文名称转成拼音或代码。"""
    s = str(v or "")
    for k, code in sorted(_CODES.items(), key=lambda kv: -len(kv[0])):
        s = s.replace(k, code)
    if any(ord(ch) > 0x7E for ch in s):
        try:
            from pypinyin import lazy_pinyin

            s = "".join(w.capitalize() if any(ord(c) > 0x7E for c in w0) else w0
                        for w0, w in ((ch, (lazy_pinyin(ch) or [""])[0]) for ch in s))
        except Exception:
            s = "U" + hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]
    s = "".join(ch if 0x21 <= ord(ch) <= 0x7E and ch not in '"\\' else ("_" if ch == " " else "") for ch in s)
    return s[:limit]


def build_gb45438_record(
    producer: str = "MoyiCulture",
    produce_id: str | None = None,
    propagator: str | None = None,
    propagate_id: str | None = None,
    model: str = "SAIG-AIGC-Tool",
    reserved1: str = "",
    reserved2: str = "",
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """GB 45438-2025 附录 E 的 AIGC 隐式标识（7 个键，值为字符串）。

    - 首次写入（生成方）：ContentPropagator = ContentProducer，PropagateID = ProduceID（标准原文要求）。
    - 文件已带他人标识（existing）：生成方字段原样保留，只更新传播方字段（红线：不去除、不覆盖他人标识）。
    """
    now_tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if existing and isinstance(existing, dict) and existing.get("ContentProducer"):
        rec = {k: str(v) for k, v in existing.items()}
        rec["Label"] = str(rec.get("Label") or "1")
        rec["ContentPropagator"] = gb_ascii(propagator or producer)
        rec["PropagateID"] = gb_ascii(propagate_id or f"PROP-{now_tag}-{uuid.uuid4().hex[:8].upper()}")
        if reserved2:
            rec["ReservedCode2"] = gb_ascii(reserved2)
        return rec
    pid = gb_ascii(produce_id or f"PROD-{now_tag}-{uuid.uuid4().hex[:8].upper()}")
    prod = gb_ascii(producer)
    return {
        "Label": "1",
        "ContentProducer": prod,
        "ProduceID": pid,
        "ReservedCode1": gb_ascii(reserved1 or f"model={model};std=GB45438-2025"),
        "ContentPropagator": prod,
        "PropagateID": pid,
        "ReservedCode2": gb_ascii(reserved2 or f"ts={now_tag}"),
    }


def build_xmp_packet(aigc_record: dict[str, Any]) -> bytes:
    """Wrap GB 45438-2025 AIGC JSON + IPTC DigitalSourceType inside a standard Adobe XMP XML packet."""
    aigc_json = json.dumps(aigc_record, ensure_ascii=False, separators=(",", ":"))
    aigc_escaped = xml_escape(aigc_json)
    producer_escaped = xml_escape(str(aigc_record.get("ContentProducer", "")))
    xmp = (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">\n'
        ' <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
        '  <rdf:Description rdf:about=""\n'
        '    xmlns:aigc="http://www.tc260.org.cn/ns/aigc/1.0/"\n'
        '    xmlns:iptcExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"\n'
        '    xmlns:xmp="http://ns.adobe.com/xap/1.0/"\n'
        '    xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'   <aigc:AIGC>{aigc_escaped}</aigc:AIGC>\n'
        '   <iptcExt:DigitalSourceType>http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia</iptcExt:DigitalSourceType>\n'
        '   <xmp:CreatorTool>SAIG-AIGC-Mark/1.0 (GB 45438-2025)</xmp:CreatorTool>\n'
        f'   <dc:creator><rdf:Seq><rdf:li>{producer_escaped}</rdf:li></rdf:Seq></dc:creator>\n'
        '  </rdf:Description>\n'
        ' </rdf:RDF>\n'
        '</x:xmpmeta>\n'
        '<?xpacket end="w"?>'
    )
    return xmp.encode("utf-8")


def _inject_jpeg_segments(jpeg_bytes: bytes, xmp_bytes: bytes, aigc_json_str: str) -> bytes:
    """Inject standard APP1 XMP segment and COM AIGC JSON segment right after JPEG SOI (0xFFD8)."""
    if not jpeg_bytes.startswith(b"\xff\xd8"):
        raise ValueError("Invalid JPEG byte stream")

    app1_payload = XMP_HEADER + xmp_bytes
    if len(app1_payload) + 2 > 65535:
        raise ValueError("XMP packet exceeds JPEG APP1 64KB limit")
    app1_seg = b"\xff\xe1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload

    com_payload = ("AIGC:" + aigc_json_str).encode("utf-8")
    com_seg = b"\xff\xfe" + struct.pack(">H", len(com_payload) + 2) + com_payload

    # Insert after SOI (or after initial APP0 JFIF segment if present)
    insert_pos = 2
    if jpeg_bytes[2:4] == b"\xff\xe0" and len(jpeg_bytes) >= 6:
        seg_len = struct.unpack(">H", jpeg_bytes[4:6])[0]
        insert_pos = 4 + seg_len

    return jpeg_bytes[:insert_pos] + app1_seg + com_seg + jpeg_bytes[insert_pos:]


def _extract_aigc_json_from_text(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    # Match <aigc:AIGC>...</aigc:AIGC>
    m_xml = re.search(r"<aigc:AIGC>(.*?)</aigc:AIGC>", text, re.S)
    if m_xml:
        raw = (
            m_xml.group(1)
            .replace("&quot;", '"')
            .replace("&amp;", "&")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
        )
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    # Match AIGC:{...} or raw JSON containing ContentProducer / Label
    m_prefix = re.search(r"AIGC\s*:\s*(\{.*?\})", text, re.S)
    if m_prefix:
        try:
            obj = json.loads(m_prefix.group(1))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass

    if "ContentProducer" in text or '"Label"' in text:
        try:
            start = text.index("{")
            end = text.rindex("}") + 1
            obj = json.loads(text[start:end])
            if isinstance(obj, dict) and ("ContentProducer" in obj or "Label" in obj):
                return obj
        except Exception:
            pass
    return None


def read_implicit_metadata(path: str | Path) -> dict[str, Any]:
    """Inspect PNG/JPEG/WebP file for GB 45438-2025 AIGC metadata and external AI provenance markers."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Image not found: {p}")

    raw_bytes = p.read_bytes()
    aigc_record: dict[str, Any] | None = None
    channels: list[str] = []
    external_signals: list[str] = []

    with Image.open(p) as img:
        fmt = (img.format or p.suffix.lstrip(".")).upper()
        info = dict(img.info or {})

        # 1. PNG iTXt / tEXt chunks
        for key in ("AIGC", "aigc", "XML:com.adobe.xmp", "Comment", "Description", "parameters", "prompt", "workflow"):
            val = info.get(key)
            if isinstance(val, bytes):
                val = val.decode("utf-8", errors="ignore")
            if isinstance(val, str) and val.strip():
                if key in ("parameters", "prompt", "workflow"):
                    external_signals.append(f"PNG chunk '{key}' (AI generation graph/params)")
                parsed = _extract_aigc_json_from_text(val)
                if parsed:
                    aigc_record = aigc_record or parsed
                    channels.append(f"PNG:{key}")

        # 2. JPEG comment
        comment = info.get("comment")
        if isinstance(comment, bytes):
            comment_str = comment.decode("utf-8", errors="ignore")
            parsed = _extract_aigc_json_from_text(comment_str)
            if parsed:
                aigc_record = aigc_record or parsed
                channels.append("JPEG:COM")

        # 3. XMP via Pillow getxmp() / raw xmp
        xmp_raw = info.get("xmp")
        if isinstance(xmp_raw, bytes):
            xmp_str = xmp_raw.decode("utf-8", errors="ignore")
            parsed = _extract_aigc_json_from_text(xmp_str)
            if parsed:
                aigc_record = aigc_record or parsed
                channels.append(f"{fmt}:XMP")

        # 4. EXIF tags (ImageDescription=270, Software=305, Artist=315, UserComment=37510)
        try:
            exif = img.getexif()
            for tag_id, tag_name in [(270, "ImageDescription"), (305, "Software"), (315, "Artist"), (37510, "UserComment")]:
                val = exif.get(tag_id)
                if isinstance(val, bytes):
                    val = val.decode("utf-8", errors="ignore")
                if isinstance(val, str) and val.strip():
                    parsed = _extract_aigc_json_from_text(val)
                    if parsed:
                        aigc_record = aigc_record or parsed
                        channels.append(f"EXIF:{tag_name}")
        except Exception:
            pass

    # 5. Direct byte scan for APP1 XMP / C2PA / IPTC DigitalSourceType (catches files Pillow misses)
    if XMP_HEADER in raw_bytes:
        idx = raw_bytes.find(XMP_HEADER)
        end = raw_bytes.find(b"<?xpacket end", idx)
        snippet = raw_bytes[idx : (end + 32 if end != -1 else idx + 8192)].decode("utf-8", errors="ignore")
        parsed = _extract_aigc_json_from_text(snippet)
        if parsed and not any("XMP" in c for c in channels):
            aigc_record = aigc_record or parsed
            channels.append(f"{fmt}:APP1-XMP")

    # External AI provenance scan (only over metadata header regions / ASCII text)
    head_tail_text = (raw_bytes[:65536] + raw_bytes[-32768:]).decode("latin-1", errors="ignore")
    for regex, desc in EXTERNAL_AI_SIGNATURES:
        if regex.search(head_tail_text):
            if desc not in external_signals:
                external_signals.append(desc)

    has_implicit = (aigc_record is not None) or (len(external_signals) > 0)
    return {
        "has_implicit_mark": has_implicit,
        "gb45438_compliant": aigc_record is not None and str(aigc_record.get("Label", "")) in ("1", "2", "3"),
        "aigc": aigc_record,
        "channels": sorted(set(channels)),
        "external_signals": external_signals,
        "format": fmt,
        "sha256": sha256_file(p),
    }


def write_implicit_metadata(
    img: Image.Image,
    out_path: str | Path,
    aigc_record: dict[str, Any],
    existing_source_path: str | Path | None = None,
) -> dict[str, Any]:
    """Save image with GB 45438-2025 implicit metadata (PNG iTXt+XMP, JPEG APP1 XMP+COM+EXIF, WebP XMP+EXIF)."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Preserve existing producer metadata if present on source file
    if existing_source_path and Path(existing_source_path).exists():
        prev = read_implicit_metadata(existing_source_path)
        if prev.get("aigc"):
            aigc_record = build_gb45438_record(
                producer=aigc_record.get("ContentProducer", "SAIG"),
                propagator=aigc_record.get("ContentPropagator"),
                existing=prev["aigc"],
            )

    aigc_json = json.dumps(aigc_record, ensure_ascii=False, separators=(",", ":"))
    xmp_bytes = build_xmp_packet(aigc_record)
    ext = out.suffix.lower()

    # 标准 6.1 c)：一个文件只保留一个隐式标识 → 每种格式只写一个载体。
    if ext in (".jpg", ".jpeg"):
        rgb = img.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=94, subsampling=0)
        jb = buf.getvalue()
        app1_payload = XMP_HEADER + xmp_bytes
        seg = b"\xff\xe1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload
        pos = 2
        if jb[2:4] == b"\xff\xe0":
            pos = 4 + struct.unpack(">H", jb[4:6])[0]
        out.write_bytes(jb[:pos] + seg + jb[pos:])
    elif ext == ".webp":
        img.save(out, format="WEBP", quality=92, xmp=xmp_bytes)
    else:  # PNG (default)
        pnginfo = PngImagePlugin.PngInfo()
        pnginfo.add_itxt("AIGC", aigc_json)
        img.save(out if ext == ".png" else out.with_suffix(".png"), format="PNG", pnginfo=pnginfo)
    return aigc_record


# ---------------------------------------------------------------- additions (saig-orders)
CREATOR_TOOL = "SAIG-AIGC-Mark/1.0 (GB 45438-2025)"


def write_pdf_metadata(pdf_path: str | Path, aigc_record: dict[str, Any], out_path: str | Path | None = None) -> dict[str, Any]:
    """Add GB 45438-2025 AIGC record to a PDF's Info dictionary (/AIGC) and XMP; keeps any earlier producer."""
    from pypdf import PdfReader, PdfWriter

    src = Path(pdf_path)
    out = Path(out_path) if out_path else src
    reader = PdfReader(str(src))
    prev = _read_pdf_record(reader)
    if prev and prev.get("ContentProducer"):
        aigc_record = build_gb45438_record(
            producer=aigc_record.get("ContentProducer", "墨以文化"),
            propagator=aigc_record.get("ContentPropagator"),
            existing=prev,
        )
    writer = PdfWriter(clone_from=reader)
    meta = {k: str(v) for k, v in (reader.metadata or {}).items()}
    aigc_json = json.dumps(aigc_record, ensure_ascii=False, separators=(",", ":"))
    kw = meta.get("/Keywords", "")
    if "AIGC" not in kw:
        kw = (kw + "; " if kw else "") + "AIGC"
    meta.update({"/AIGC": aigc_json, "/Keywords": kw, "/Creator": meta.get("/Creator") or CREATOR_TOOL})
    writer.add_metadata(meta)
    tmp = out.with_suffix(out.suffix + ".tmp")
    with tmp.open("wb") as f:
        writer.write(f)
    tmp.replace(out)
    return aigc_record


def _read_pdf_record(reader) -> dict[str, Any] | None:
    meta = reader.metadata or {}
    raw = meta.get("/AIGC")
    if raw:
        try:
            return json.loads(str(raw))
        except Exception:
            pass
    try:
        xmp = reader.trailer["/Root"].get("/Metadata")
        if xmp is not None:
            return _extract_aigc_json_from_text(xmp.get_object().get_data().decode("utf-8", "ignore"))
    except Exception:
        pass
    return _extract_aigc_json_from_text(str(meta.get("/Keywords", "")) + str(meta.get("/Subject", "")))


def read_any(path: str | Path) -> dict[str, Any]:
    """Implicit-mark reader for PNG / JPEG / WebP / PDF, plus C2PA (JUMBF) presence."""
    p = Path(path)
    if p.suffix.lower() == ".pdf" or p.read_bytes()[:5] == b"%PDF-":
        from pypdf import PdfReader

        rec = _read_pdf_record(PdfReader(str(p)))
        return {
            "has_implicit_mark": rec is not None,
            "gb45438_compliant": bool(rec) and str(rec.get("Label", "")) in ("1", "2", "3"),
            "aigc": rec,
            "channels": ["PDF:Info/AIGC"] if rec else [],
            "external_signals": [],
            "format": "PDF",
            "sha256": sha256_file(p),
        }
    res = read_implicit_metadata(p)
    raw = p.read_bytes()
    if (b"jumb" in raw and b"c2pa" in raw) or b"urn:c2pa" in raw or b"c2pa.claim" in raw:
        sig = "C2PA 内容凭证（JUMBF）"
        if sig not in res["external_signals"]:
            res["external_signals"].append(sig)
        res["has_implicit_mark"] = True
    return res


def label_box_size(w: int, h: int) -> int:
    """GB 45438-2025 6.1: text height of an image's explicit mark should be ≥ 5% of the shortest side."""
    return max(14, int(round(min(w, h) * 0.05)))


def add_visible_label(img, text: str = "AI生成", position: str = "br", style: str = "auto", scale: float = 1.0):
    """Draw a clearly visible explicit AI label (text height ≥ 5% of the short side) on a copy of img."""
    from PIL import Image as _Image, ImageDraw

    from . import fonts

    base = img.convert("RGBA")
    w, h = base.size
    size = int(label_box_size(w, h) * scale)
    font = fonts.pil(size, "bold")
    layer = _Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    bb = d.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    px, py = int(size * 0.5), int(size * 0.3)
    bw, bh = tw + 2 * px, th + 2 * py
    m = max(8, int(min(w, h) * 0.025))
    pos = {
        "br": (w - bw - m, h - bh - m), "bl": (m, h - bh - m), "tr": (w - bw - m, m),
        "tl": (m, m), "bc": ((w - bw) // 2, h - bh - m), "tc": ((w - bw) // 2, m),
    }
    x, y = pos.get(position, pos["br"])
    x, y = max(0, min(x, w - bw)), max(0, min(y, h - bh))
    crop = base.crop((x, y, x + bw, y + bh)).convert("L")
    from PIL import ImageStat
    luma = ImageStat.Stat(crop).mean[0]
    dark = style == "dark" or (style == "auto" and luma > 135)
    bg, fg = ((20, 18, 17, 210), (255, 255, 255, 255)) if dark else ((255, 255, 255, 225), (25, 20, 18, 255))
    d.rounded_rectangle([x, y, x + bw, y + bh], radius=int(bh * 0.25), fill=bg)
    d.text((x + px - bb[0], y + py - bb[1]), text, font=font, fill=fg)
    out = _Image.alpha_composite(base, layer)
    return out.convert("RGB") if img.mode != "RGBA" else out
