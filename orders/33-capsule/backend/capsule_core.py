"""Pure helpers for #33: NDEF URL record bytes, the 'no new content' check for optional LLM polishing,
and a finder for Node (used only by tests / evaluate.py to run the shared frontend/composer.js)."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

# NFC Forum URI Record Type Definition, abbreviation table (subset that matters for web links)
URI_PREFIXES = [(0x02, "https://www."), (0x01, "http://www."), (0x04, "https://"), (0x03, "http://")]


def ndef_uri_record(url: str, mb: bool = True, me: bool = True) -> bytes:
    """One well-known (TNF=1) 'U' record, short-record form when payload < 256 bytes."""
    code, rest = 0x00, url
    for c, p in URI_PREFIXES:
        if url.startswith(p):
            code, rest = c, url[len(p):]
            break
    payload = bytes([code]) + rest.encode("utf-8")
    header = (0x80 if mb else 0) | (0x40 if me else 0) | 0x01  # TNF well-known
    if len(payload) < 256:
        return bytes([header | 0x10, 0x01, len(payload)]) + b"U" + payload
    return bytes([header, 0x01]) + len(payload).to_bytes(4, "big") + b"U" + payload


def ndef_uri_message(url: str) -> bytes:
    return ndef_uri_record(url)


def ndef_tlv(message: bytes) -> bytes:
    """Type 2 tag memory layout (NTAG21x): 0x03 NDEF TLV + length + message + 0xFE terminator."""
    n = len(message)
    ln = bytes([n]) if n < 255 else bytes([0xFF]) + n.to_bytes(2, "big")
    return b"\x03" + ln + message + b"\xFE"


# characters an editor may add without adding meaning: particles, conjunctions, pronouns, punctuation
FUNCTION_CHARS = set("的了着过和与及也都还就在是我你他她它们这那个些很更又而且但并呢吗吧啊呀嘛么之其以把被让给对从向于为所得地可能会要再才只已经然后因此如果虽即便")
BANNED = re.compile(r"最(?!近|后|初)|第一|顶级|100%|绝对|首选|唯一|极致|万能|国家级")


def _content(s: str) -> list[str]:
    return [ch for ch in s if ch.isalnum()]


def no_new_content(src: str, out: str, max_growth: float = 1.15) -> dict:
    """A polished text passes only if every content character it uses already appears in the user's text
    (function characters excepted), it is not much longer, and has no ad-law superlatives the source lacked."""
    have = set(_content(src))
    new = sorted({ch for ch in _content(out) if ch not in have and ch not in FUNCTION_CHARS})
    too_long = len(_content(out)) > max_growth * max(1, len(_content(src)))
    banned = bool(BANNED.search(out)) and not BANNED.search(src)
    return {"ok": not new and not too_long and not banned, "new_chars": new, "too_long": too_long, "banned": banned}


def find_node() -> str | None:
    """Node runs the very same composer.js the browser runs. Falls back to the Node bundled with Playwright."""
    p = os.environ.get("NODE") or shutil.which("node") or shutil.which("nodejs")
    if p:
        return p
    try:
        import playwright  # noqa: PLC0415

        for cand in (Path(playwright.__file__).parent / "driver").glob("node*"):
            if cand.is_file():
                return str(cand)
    except Exception:
        pass
    return None
