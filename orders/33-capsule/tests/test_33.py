"""#33 时间胶囊：确认前零记录、服务器只有密文、原话保留、公开默认关闭、NDEF 字节。"""
import base64
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import capsule_core as core  # noqa: E402

NODE = core.find_node()
needs_node = pytest.mark.skipif(not NODE, reason="需要 Node 运行浏览器同一份 composer.js / sealcrypto.js")
SAMPLES = json.loads((HERE / "samples" / "conversations.json").read_text("utf-8"))
PASS = "测试口令-2036"
LETTER = "十年后的我：\n我上班，挺忙的，在意身体。我跑完了半马。\n你还在跑步吗？"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SAIG33_DATA", str(tmp_path))
    spec = importlib.util.spec_from_file_location("app33", HERE / "backend" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._FAILS.clear()
    return mod, TestClient(mod.app), tmp_path


def rows(tmp):
    p = tmp / "capsules.db"
    if not p.exists():
        return []
    con = sqlite3.connect(p)
    con.row_factory = sqlite3.Row
    return [dict(r) for r in con.execute("SELECT * FROM capsules")]


def seal(text=LETTER, passphrase=PASS, iters=100_000):
    """Same format the browser produces (PBKDF2-SHA256 → 512 bits; AES-256-GCM)."""
    aesgcm = pytest.importorskip("cryptography.hazmat.primitives.ciphers.aead")
    salt, iv = os.urandom(16), os.urandom(12)
    bits = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), salt, iters, 64)
    ct = aesgcm.AESGCM(bits[:32]).encrypt(iv, json.dumps({"v": 1, "letter": text}, ensure_ascii=False).encode(), None)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return {"ct": b(ct), "iv": b(iv), "salt": b(salt), "iter": iters, "auth": bits[32:].hex()}


def new_body(**kw):
    body = dict(seal(), confirmed_by_owner=True, open_date=f"{date.today().year + 10}-12-18",
                cover={"scene": "jiang", "season": "winter", "mood": "day", "seed": 7})
    body.update(kw)
    return body


# ---------------- 红线：确认前零记录 ----------------
def test_nothing_stored_before_owner_confirms(env):
    mod, c, tmp = env
    for url in ["/", "/static/app.js", "/static/composer.js", "/api/info", "/api/stats"]:
        assert c.get(url).status_code == 200
    assert c.get("/api/stats").json()["capsules"] == 0
    r = c.post("/api/capsules", json=new_body(confirmed_by_owner=False))
    assert r.status_code == 400 and "本人确认" in r.json()["detail"]
    assert rows(tmp) == []
    # the chat / letter / cover steps have no server endpoint at all: the page script never posts before sealing
    js = (HERE / "frontend" / "app.js").read_text("utf-8")
    posts = re.findall(r'fetch\("(/api/[^"`]+)"\s*,\s*\{\s*method: "POST"', js)
    assert set(posts) == {"/api/polish", "/api/capsules"}


def test_plaintext_fields_are_rejected(env):
    _, c, tmp = env
    for extra in ({"letter": LETTER}, {"text": LETTER}, {"answers": {"now": "上班"}}):
        assert c.post("/api/capsules", json=new_body(**extra)).status_code == 422
    assert rows(tmp) == []


def test_server_only_holds_ciphertext(env):
    _, c, tmp = env
    body = new_body()
    r = c.post("/api/capsules", json=body)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    [row] = rows(tmp)
    text_cols = {k for k, v in row.items() if isinstance(v, str)}
    assert text_cols <= {"id", "open_date", "cover_scene", "cover_season", "cover_mood", "ct", "iv", "salt", "auth_hash"}
    assert row["public_text"] is None and row["is_public"] == 0
    dump = json.dumps(row, ensure_ascii=False)
    for frag in ("上班", "半马", "跑步", PASS):
        assert frag not in dump
    assert row["auth_hash"] != body["auth"]  # only a hash of the owner token
    assert "上班" not in base64.b64decode(row["ct"]).decode("utf-8", "ignore")
    got = c.get(f"/api/c/{cid}").json()
    assert got["public"] is False and got["public_text"] is None
    assert "上班" not in json.dumps(got, ensure_ascii=False)
    # and the owner can still decrypt it with the passphrase (format check)
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    bits = hashlib.pbkdf2_hmac("sha256", PASS.encode(), base64.b64decode(got["box"]["salt"]), got["box"]["iter"], 64)
    pt = AESGCM(bits[:32]).decrypt(base64.b64decode(got["box"]["iv"]), base64.b64decode(got["box"]["ct"]), None)
    assert json.loads(pt)["letter"] == LETTER


def test_open_date_must_be_future(env):
    _, c, _ = env
    assert c.post("/api/capsules", json=new_body(open_date=date.today().isoformat())).status_code == 400


# ---------------- 公开：默认关闭，本人单独同意，可撤回 ----------------
def test_public_default_off_needs_consent_and_revocable(env):
    _, c, tmp = env
    body = new_body()
    cid = c.post("/api/capsules", json=body).json()["id"]
    assert c.get(f"/api/c/{cid}").json()["public"] is False
    wrong = hashlib.sha256(b"x").hexdigest()
    assert c.post(f"/api/c/{cid}/public", json={"auth": wrong, "public": True, "consent": True, "text": LETTER}).status_code == 403
    assert c.post(f"/api/c/{cid}/public", json={"auth": body["auth"], "public": True, "text": LETTER}).status_code == 400
    assert c.post(f"/api/c/{cid}/public", json={"auth": body["auth"], "public": True, "consent": True, "text": LETTER}).status_code == 200
    assert c.get(f"/api/c/{cid}").json()["public_text"] == LETTER
    assert c.post(f"/api/c/{cid}/public", json={"auth": body["auth"], "public": False}).status_code == 200
    got = c.get(f"/api/c/{cid}").json()
    assert got["public"] is False and got["public_text"] is None
    assert rows(tmp)[0]["public_text"] is None  # plaintext copy erased on revoke


def test_delete_needs_passphrase_and_rate_limit(env):
    _, c, tmp = env
    body = new_body()
    cid = c.post("/api/capsules", json=body).json()["id"]
    wrong = hashlib.sha256(b"y").hexdigest()
    for _ in range(10):
        assert c.post(f"/api/c/{cid}/delete", json={"auth": wrong}).status_code == 403
    assert c.post(f"/api/c/{cid}/delete", json={"auth": body["auth"]}).status_code == 429


def test_delete_by_owner(env):
    mod, c, tmp = env
    body = new_body()
    cid = c.post("/api/capsules", json=body).json()["id"]
    assert c.post(f"/api/c/{cid}/delete", json={"auth": body["auth"]}).status_code == 200
    assert rows(tmp) == [] and c.get(f"/api/c/{cid}").status_code == 404
    assert c.get(f"/c/{cid}").status_code == 200  # card page still loads and shows "已删除/不存在"


# ---------------- NFC ----------------
def test_ndef_record_bytes():
    # NFC Forum URI RTD example: https://www.example.com → D1 01 0C 55 02 "example.com"
    assert core.ndef_uri_record("https://www.example.com") == bytes.fromhex("D1010C5502") + b"example.com"
    msg = core.ndef_uri_record("http://192.168.1.20:8033/c/AbCd1234")
    assert msg[:4] == bytes([0xD1, 0x01, len("192.168.1.20:8033/c/AbCd1234") + 1, 0x55]) and msg[4] == 0x03
    assert core.ndef_tlv(msg) == b"\x03" + bytes([len(msg)]) + msg + b"\xFE"
    assert core.ndef_uri_record("https://mark.example.cn/c/x")[4] == 0x04


def test_ndef_endpoint_and_qr(env):
    _, c, _ = env
    cid = c.post("/api/capsules", json=new_body()).json()["id"]
    nd = c.get(f"/api/c/{cid}/ndef").json()
    assert nd["url"].endswith(f"/c/{cid}") and nd["ndef_hex"].startswith("D1 01") and nd["fits"]["NTAG213 (144B)"]
    q = c.get(f"/api/c/{cid}/qr.svg")
    assert q.status_code == 200 and "<svg" in q.text


# ---------------- 文字是用户自己的意思 ----------------
def run_node(script, stdin=None):
    out = subprocess.run([NODE, str(HERE / "tests" / script)], input=stdin, capture_output=True, text=True, timeout=120, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_samples_retention_and_meaning_preserved():
    res = run_node("compose_check.js", json.dumps(SAMPLES, ensure_ascii=False))
    assert len(res) == 5
    for r in res:
        assert r["stats"]["retention"] >= 0.85, (r["id"], r["stats"])
        assert r["ad_safe"]
        for s in r["sections"]:
            # every word the user said (minus fillers like 嗯/那个) is in the letter, in order, nothing dropped
            assert s["cleaned"] == s["from_letter"], (r["id"], s)
            assert all(g in r["glue_lexicon"] for g in s["glue"])  # added words only from the fixed glue list
            assert all(a == ["我", "你"] for a in s["adj"])  # the only rewrite: 我→你 when addressing the future self
            assert s["key"] in ("ask", "keep") or not s["adj"]
            for f in s["removed"]:
                assert re.fullmatch(r"(嗯+|呃+|额+|唔+|啊+|哎+|那个|就是说|然后呢|然后|怎么说呢|其实吧|你知道吧|反正吧)[，,、\s…\.]*", f), f


@needs_node
def test_person_shift_and_no_invention():
    conv = [{"id": "x", "answers": {"ask": "我想问问十年后的我，还能不能骑车，外孙女是不是比我高了", "keep": "希望我还保留好奇心", "thanks": "爸妈"}}]
    [r] = run_node("compose_check.js", json.dumps(conv, ensure_ascii=False))
    assert "十年后的你" in r["body"] and "比我高" in r["body"]  # only the future self becomes 你
    assert "希望你还保留好奇心" in r["body"] and "谢谢爸妈" in r["body"]


@needs_node
def test_js_crypto_matches_webcrypto():
    r = run_node("crypto_check.js")
    for k, v in r.items():
        if k != "js_pbkdf2_ms":
            assert v is True, k


def test_polish_guard_rejects_new_content():
    src = "我在上班，挺忙的。你还在跑步吗？"
    assert core.no_new_content(src, "我在上班，挺忙的。你还在跑步吗？")["ok"]
    assert core.no_new_content(src, "我在上班，也挺忙的。你还在跑步吗？")["ok"]  # function word only
    bad = core.no_new_content(src, "我在上班，挺忙但很幸福。你还在坚持跑步吗？")
    assert not bad["ok"] and "幸" in bad["new_chars"]
    assert not core.no_new_content(src, "我在上班，最忙的。你还在跑步吗？")["ok"]


def test_polish_disabled_without_llm(env, monkeypatch):
    _, c, tmp = env
    monkeypatch.delenv("SAIG_LLM_BASE_URL", raising=False)
    r = c.post("/api/polish", json={"text": "我在上班"}).json()
    assert r["ok"] is False and rows(tmp) == []


def test_no_superlatives_in_ui_copy():
    for p in (HERE / "frontend").glob("*.*"):
        if p.suffix not in (".html", ".js"):
            continue
        for line in p.read_text("utf-8").splitlines():
            if "BANNED" in line:
                continue
            assert not core.BANNED.search(line), (p.name, line)
