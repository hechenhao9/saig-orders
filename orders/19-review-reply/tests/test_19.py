"""#19 自测：分类、回复不套话、顾客信息拦截、只有店主确认才发出、差评即时推送。"""
import ast
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common"))
sys.path.insert(0, str(HERE))
os.environ["SHOP_ONLY"] = "19"
os.environ.setdefault("SHOP_REVIEW_MODEL", "0")  # 规则引擎即可跑通流程；准确率由 evaluate.py 单独测

from fastapi.testclient import TestClient  # noqa: E402
from shop import db  # noqa: E402

TMP = tempfile.mkdtemp()
db.use(Path(TMP) / "shop.db")
from shop.app import create_app  # noqa: E402

import o19_reply as R  # noqa: E402

client = TestClient(create_app())
client.post("/api/auth/login", json={"password": "1234"})


def _items(f="全部"):
    return client.get("/api/admin/reviews", params={"f": f}).json()["items"]


def test_owner_only():
    c2 = TestClient(client.app)
    assert c2.get("/api/admin/reviews").status_code == 401


def test_demo_loaded_and_classified():
    client.post("/api/admin/reviews/demo", json={})
    rows = _items()
    assert len(rows) == 50
    labels = {r["label"] for r in rows}
    assert labels == {"好评", "中评", "差评"}


def test_draft_quotes_customer_and_avoids_boilerplate():
    r = next(x for x in _items() if "面全坨了" in x["text"])
    for tone in R.TONES:
        d = client.post(f"/api/admin/reviews/{r['id']}/draft", json={"tone": tone}).json()
        assert d["text"] and not any(b in d["text"] for b in R.BANNED if len(b) > 3)
    d = client.post(f"/api/admin/reviews/{r['id']}/draft", json={"tone": "亲切"}).json()
    assert "等了一个多小时" in d["text"] or "坨" in d["text"]


def test_customer_info_never_in_reply():
    r = next(x for x in _items() if "拉肚子" in x["text"])  # 顾客自己在评价里留了手机号
    d = client.post(f"/api/admin/reviews/{r['id']}/draft", json={"tone": "正式"}).json()
    assert "13812345678" not in d["text"]
    bad = d["text"] + " 您的电话13812345678已记下"
    res = client.post(f"/api/admin/reviews/{r['id']}/send", json={"confirm": True, "text": bad})
    assert res.status_code == 400 and "顾客信息" in res.json()["detail"]


def test_send_needs_explicit_confirmation():
    r = next(x for x in _items("待回复"))
    assert client.post(f"/api/admin/reviews/{r['id']}/send", json={"text": "好的"}).status_code == 400
    assert client.post(f"/api/admin/reviews/{r['id']}/send", json={"text": "好的", "confirm": "yes"}).status_code == 400
    d = client.post(f"/api/admin/reviews/{r['id']}/draft", json={}).json()
    ok = client.post(f"/api/admin/reviews/{r['id']}/send", json={"text": d["text"], "confirm": True}).json()
    assert ok["ok"]
    assert next(x for x in _items() if x["id"] == r["id"])["status"] == "已回复"


def test_no_other_code_path_marks_replied():
    """静态检查：只有 send() 这一个函数会把状态写成 已回复（示例数据加载除外）。"""
    src = (HERE / "backend" / "routes.py").read_text("utf-8")
    tree = ast.parse(src)
    writers = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        body = ast.get_source_segment(src, fn) or ""
        if "SET status='已回复'" in body:
            writers.append(fn.name)
    assert set(writers) <= {"send", "load_demo"}, writers


def test_bad_review_pushes_alert():
    q = db.subscribe()
    try:
        client.post("/api/admin/reviews/add", json={"text": "面里吃出一根头发，太恶心了", "stars": 1, "platform": "美团"})
        msgs = []
        while not q.empty():
            msgs.append(q.get_nowait())
        assert any(m["kind"] == "review_alert" for m in msgs)
    finally:
        db.unsubscribe(q)


def test_blind_test_set_untouched():
    import hashlib
    import evaluate
    for name, h in evaluate.SHA.items():
        assert hashlib.sha256((HERE / "data" / name).read_bytes()).hexdigest() == h
    res = json.loads((HERE / "eval_results.json").read_text("utf-8"))
    assert res["test_set"] == "test3_set.jsonl" and res["rules+model"]["accuracy"] >= 0.9


def test_platform_rule_violations_blocked():
    """诱导好评、返现、引导加微信、要求删评：检查报出，且后端拒绝发出。"""
    import o19_reply as R
    bad = ["加我微信 abc12345 给您退款", "好评返现 5 元", "麻烦您把差评删掉，我们送您一份面", "五星好评送卤蛋"]
    for t in bad:
        c = R.check(t + "，面里有头发的事我们已经查了后厨", {"text": "面里有头发", "nickname": ""})
        assert c["rules"] and not c["ok"], t
    ok = R.check("面里有头发这件事是我们的错，后厨已经全员戴帽，下次来店直接找老板", {"text": "面里有头发"})
    assert not ok["rules"]
