"""#33 Mark印时间胶囊：写给十年后的自己。

服务器只做三件事：保存“本人确认后”浏览器加密好的密文；给卡片生成短链接 / 二维码 / NDEF 字节；
本人用口令派生出的凭证开关“公开”和删除。信的明文从不经过服务器（可选的大模型润色除外，需本人点按钮）。
"""

import base64
import hashlib
import hmac
import io
import os
import re
import secrets
import socket
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE / "backend"))

from fastapi import HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, Response  # noqa: E402
from pydantic import BaseModel, ConfigDict, Field  # noqa: E402

from saig import llm  # noqa: E402
from saig.server import make_app, run  # noqa: E402

import capsule_core as core  # noqa: E402

DATA = Path(os.environ.get("SAIG33_DATA", HERE.parents[1] / "data" / "33"))
PORT = 8033
app = make_app(HERE, "#33 Mark印时间胶囊")

ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,16}$")
B64_RE = re.compile(r"^[A-Za-z0-9+/=]+$")
MAX_CT = 4_000_000  # base64 chars (photo up to ~1 MB after resize, plus the letter)


def db() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA / "capsules.db")
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS capsules(
            id TEXT PRIMARY KEY, created_at REAL NOT NULL, open_date TEXT NOT NULL,
            cover_scene TEXT, cover_season TEXT, cover_mood TEXT, cover_seed INTEGER,
            ct TEXT NOT NULL, iv TEXT NOT NULL, salt TEXT NOT NULL, iter INTEGER NOT NULL,
            auth_hash TEXT NOT NULL, has_photo INTEGER NOT NULL DEFAULT 0,
            is_public INTEGER NOT NULL DEFAULT 0, public_text TEXT, public_at REAL)"""
    )
    return con


class Cover(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scene: str = Field(pattern="^(jiang|sea|hill)$")
    season: str = Field(pattern="^(spring|summer|autumn|winter)$")
    mood: str = Field(pattern="^(day|dusk|night)$")
    seed: int = Field(ge=0, le=10**9)


class NewCapsule(BaseModel):
    """Only ciphertext + KDF parameters. extra="forbid": a plaintext field is rejected (422)."""
    model_config = ConfigDict(extra="forbid")
    confirmed_by_owner: bool
    ct: str = Field(min_length=24, max_length=MAX_CT)
    iv: str = Field(min_length=16, max_length=24)
    salt: str = Field(min_length=20, max_length=32)
    iter: int = Field(ge=100_000, le=2_000_000)
    auth: str = Field(pattern="^[0-9a-f]{64}$")
    open_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    cover: Cover
    has_photo: bool = False


class OwnerAuth(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auth: str = Field(pattern="^[0-9a-f]{64}$")


class PublicSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auth: str = Field(pattern="^[0-9a-f]{64}$")
    public: bool
    consent: bool = False
    text: str | None = Field(default=None, max_length=5000)


class PolishReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=3000)


def _auth_hash(auth: str) -> str:
    return hashlib.sha256(bytes.fromhex(auth)).hexdigest()


_FAILS: dict[str, list[float]] = {}


def _check_owner(con, cid: str, auth: str) -> sqlite3.Row:
    row = con.execute("SELECT * FROM capsules WHERE id=?", (cid,)).fetchone()
    if not row:
        raise HTTPException(404, "胶囊不存在或已删除")
    now = time.time()
    fails = [t for t in _FAILS.get(cid, []) if now - t < 600]
    if len(fails) >= 10:
        raise HTTPException(429, "口令错误次数过多，请 10 分钟后再试")
    if not hmac.compare_digest(row["auth_hash"], _auth_hash(auth)):
        fails.append(now)
        _FAILS[cid] = fails
        raise HTTPException(403, "口令不对")
    _FAILS.pop(cid, None)
    return row


def _lan_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip if not ip.startswith("127.") else None
    except OSError:
        return None


def base_url(request: Request) -> tuple[str, str | None]:
    """URL written to the card. SAIG33_PUBLIC_BASE (e.g. https://mark.example.cn) wins; else the Host header.
    Returns (base, warning)."""
    env = os.environ.get("SAIG33_PUBLIC_BASE")
    if env:
        return env.rstrip("/"), None
    host = request.headers.get("host", f"127.0.0.1:{PORT}")
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    if host.split(":")[0] in ("127.0.0.1", "localhost"):
        ip = _lan_ip()
        bound_all = os.environ.get("SAIG_HOST") == "0.0.0.0"
        if ip and bound_all:
            return f"http://{ip}:{PORT}", None
        return f"{scheme}://{host}", "当前是本机地址，手机打不开。请用 SAIG_HOST=0.0.0.0 启动后从局域网地址打开，或设置 SAIG33_PUBLIC_BASE 为正式域名后再写卡。"
    return f"{scheme}://{host}", None


@app.get("/api/info")
def info(request: Request):
    base, warn = base_url(request)
    with db() as con:
        n = con.execute("SELECT COUNT(*) FROM capsules").fetchone()[0]
    return {"llm": llm.status(), "base": base, "warning": warn, "server_capsules": n, "today": date.today().isoformat()}


@app.get("/api/stats")
def stats():
    with db() as con:
        n = con.execute("SELECT COUNT(*) FROM capsules").fetchone()[0]
        pub = con.execute("SELECT COUNT(*) FROM capsules WHERE is_public=1").fetchone()[0]
    return {"capsules": n, "public": pub}


@app.post("/api/capsules")
def create(body: NewCapsule, request: Request):
    if not body.confirmed_by_owner:
        raise HTTPException(400, "需要本人确认后才能保存")
    for f in (body.ct, body.iv, body.salt):
        if not B64_RE.match(f):
            raise HTTPException(400, "密文格式不对")
    try:
        od = date.fromisoformat(body.open_date)
    except ValueError:
        raise HTTPException(400, "开启日期不对")
    if od <= date.today():
        raise HTTPException(400, "开启日必须在今天之后")
    if len(base64.b64decode(body.iv)) != 12 or len(base64.b64decode(body.salt)) != 16:
        raise HTTPException(400, "加密参数不对")
    cid = secrets.token_urlsafe(6)  # 8 chars, 48 bits
    with db() as con:
        con.execute(
            "INSERT INTO capsules(id,created_at,open_date,cover_scene,cover_season,cover_mood,cover_seed,ct,iv,salt,iter,auth_hash,has_photo)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, time.time(), body.open_date, body.cover.scene, body.cover.season, body.cover.mood, body.cover.seed,
             body.ct, body.iv, body.salt, body.iter, _auth_hash(body.auth), int(body.has_photo)),
        )
    base, warn = base_url(request)
    return {"id": cid, "url": f"{base}/c/{cid}", "warning": warn}


def _public_view(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "open_date": row["open_date"], "created": date.fromtimestamp(row["created_at"]).isoformat(),
        "cover": {"scene": row["cover_scene"], "season": row["cover_season"], "mood": row["cover_mood"], "seed": row["cover_seed"]},
        "box": {"ct": row["ct"], "iv": row["iv"], "salt": row["salt"], "iter": row["iter"]},
        "has_photo": bool(row["has_photo"]),
        "public": bool(row["is_public"]), "public_text": row["public_text"] if row["is_public"] else None,
    }


@app.get("/api/c/{cid}")
def get_capsule(cid: str):
    if not ID_RE.match(cid):
        raise HTTPException(404)
    with db() as con:
        row = con.execute("SELECT * FROM capsules WHERE id=?", (cid,)).fetchone()
    if not row:
        raise HTTPException(404, "胶囊不存在或已删除")
    return _public_view(row)


@app.post("/api/c/{cid}/public")
def set_public(cid: str, body: PublicSwitch):
    with db() as con:
        _check_owner(con, cid, body.auth)
        if body.public:
            if not body.consent:
                raise HTTPException(400, "公开需要本人单独同意")
            if not body.text or not body.text.strip():
                raise HTTPException(400, "缺少要公开的内容")
            con.execute("UPDATE capsules SET is_public=1, public_text=?, public_at=? WHERE id=?", (body.text.strip(), time.time(), cid))
        else:  # revoke: plaintext copy is erased, back to ciphertext only
            con.execute("UPDATE capsules SET is_public=0, public_text=NULL, public_at=NULL WHERE id=?", (cid,))
    return {"ok": True, "public": body.public}


@app.post("/api/c/{cid}/delete")
def delete(cid: str, body: OwnerAuth):
    with db() as con:
        _check_owner(con, cid, body.auth)
        con.execute("DELETE FROM capsules WHERE id=?", (cid,))
    return {"ok": True}


@app.get("/api/c/{cid}/qr.svg")
def qr_svg(cid: str, request: Request):
    import segno

    base, _ = base_url(request)
    buf = io.BytesIO()
    segno.make(f"{base}/c/{cid}", error="m").save(buf, kind="svg", scale=6, border=2, dark="#1f2937", xmldecl=False)
    return Response(buf.getvalue(), media_type="image/svg+xml")


@app.get("/api/c/{cid}/ndef")
def ndef(cid: str, request: Request):
    base, warn = base_url(request)
    url = f"{base}/c/{cid}"
    msg = core.ndef_uri_message(url)
    tlv = core.ndef_tlv(msg)
    return {"url": url, "ndef_hex": msg.hex(" ").upper(), "tlv_hex": tlv.hex(" ").upper(), "bytes": len(tlv),
            "fits": {"NTAG213 (144B)": len(tlv) <= 144, "NTAG215 (504B)": len(tlv) <= 504}, "warning": warn}


@app.post("/api/polish")
def polish(body: PolishReq):
    """Optional: only when a model is configured AND the owner presses the button. The result is accepted only if it
    adds no new content characters (core.no_new_content); otherwise it is rejected and the original stays."""
    if not llm.enabled():
        return {"ok": False, "reason": "未配置大模型，使用离线引擎"}
    out = llm.chat([
        {"role": "system", "content": "你是文字校对。只能调整语序、标点和极少量虚词，让句子更通顺；不得新增任何事实、情感、形容词或名词；不要用'最''第一'等极限词。只输出改后的正文。"},
        {"role": "user", "content": body.text},
    ], temperature=0.2)
    if not out:
        return {"ok": False, "reason": "大模型没有响应，保留原文"}
    chk = core.no_new_content(body.text, out)
    if not chk["ok"]:
        return {"ok": False, "reason": "润色稿加了你没说过的字：" + "".join(chk["new_chars"][:12]) + "，已拒绝", "rejected": out}
    return {"ok": True, "text": out, "model": llm.status()["model"]}


@app.post("/api/cover/ai")
def cover_ai(body: dict):
    """大模型画信封插画：只把「场景 / 季节 / 心情」三个选项发给模型，信的正文不出本机。图片带 AI 生成标识。"""
    import base64

    if not llm.image_enabled():
        return {"ok": False, "reason": "未配置画图模型，继续用程序生成插画"}
    pick = {k: str(body.get(k, ""))[:20] for k in ("scene", "season", "mood")}
    prompt = (f"温暖的手绘水彩插画，适合做写给十年后自己的信的封面。场景：{pick['scene']}，季节：{pick['season']}，"
              f"情绪：{pick['mood']}。武汉老街氛围，柔和光线，留白，无文字，无人脸特写。")
    png = llm.image_labeled(prompt, order="33", purpose="信封插画", max_side=640)
    if not png:
        return {"ok": False, "reason": "画图模型没有响应，继续用程序生成插画"}
    return {"ok": True, "data_url": "data:image/png;base64," + base64.b64encode(png).decode(),
            "model": llm.status()["image_model"]}


@app.get("/c/{cid}")
def card_page(cid: str):
    return FileResponse(HERE / "frontend" / "card.html")


if __name__ == "__main__":
    run(app, PORT)
