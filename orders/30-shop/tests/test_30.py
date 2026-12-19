"""#30 一句话开店：解析、夸大用语过滤、小助手、完整开店流程、分享与导出。"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
os.environ["SAIG30_DATA"] = tempfile.mkdtemp(prefix="saig30_")
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import evaluate  # noqa: E402


def load_app():
    spec = importlib.util.spec_from_file_location("app30", HERE / "backend" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


APP = load_app()
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(APP.app)
SAMPLES = json.loads((HERE / "samples" / "shops.json").read_text("utf-8"))


@pytest.mark.parametrize("sents,exp", evaluate.PARSE)
def test_parse_fields(sents, exp):
    assert evaluate.check_parse(engine.parse(sents), exp) == []


def test_ad_filter_blocks_and_allows():
    for bad in ["全武汉最好喝", "武汉第一", "100%纯天然", "能治疗失眠", "包治百病", "顶级品质", "绝对正宗", "防辐射"]:
        assert engine.ad_check(bad), bad
    for ok in ["最晚9点收摊", "豆子是云南保山的", "每杯现场手冲", "可以做不辣的"]:
        assert not engine.ad_check(ok), ok
    clean, catches = engine.ad_clean("每件手工打造，戴着能治疗失眠，保证永不褪色。")
    assert clean == "每件手工打造。" and len(catches) == 2


def test_public_pages_have_no_superlatives():
    for s in SAMPLES:
        shop = engine.public_view(engine.finalize(engine.parse(s["sentences"]))[0])
        text = json.dumps(shop, ensure_ascii=False)
        assert not engine.ad_check(text), (s["id"], engine.ad_check(text))
        assert "sentences" not in shop and "ad_catches" not in shop


def test_agent_accuracy_and_honesty():
    r = evaluate.main()
    assert r["qa_total"] >= 40 and r["qa_accuracy"] >= 0.95
    assert r["unanswerable_honest"] == r["unanswerable_total"] >= 8
    assert r["parse_all_fields_correct"] == r["parse_total"] == 15


def test_agent_never_invents():
    shop = engine.finalize(engine.parse(SAMPLES[1]["sentences"]))[0]  # 银饰，没说能不能邮寄
    for q in ["能邮寄吗", "会褪色吗", "戴着能治失眠吗", "有停车场吗", "可以开发票吗"]:
        a = engine.answer(shop, q)
        assert a["unknown"] and "没有提供" in a["answer"], (q, a)
        assert "治疗" not in a["answer"] and "永不" not in a["answer"]


@pytest.mark.skipif(not shutil.which("node"), reason="需要 node 做浏览器版一致性检查")
def test_js_agent_matches_python():
    shops = {s["id"]: engine.public_view(engine.finalize(engine.parse(s["sentences"]))[0]) for s in SAMPLES}
    js = evaluate.js_answers(shops, evaluate.QA)
    py = [engine.answer(shops[s], q)["answer"] for s, q, *_ in evaluate.QA]
    assert js == py


def test_full_owner_flow_under_ten_minutes():
    sents = ["我的摊叫「酸甜柠檬」，手打柠檬茶十五块一杯，柠檬气泡水12元一杯（不含糖）。",
             "周二到周日下午四点到晚上十点在黎黄陂路口的公交站旁边出摊，微信支付宝都可以，不送外卖，微信 lemon_abc12。",
             "柠檬是我每天早上去菜场挑的；全武汉最解渴，喝了能减肥！"]
    d = client.post("/api/parse", json={"sentences": sents}).json()
    assert d["name"] == "酸甜柠檬" and len(d["products"]) == 2 and len(d["ad_catches"]) == 2
    d["products"][0]["price"] = "16"            # 摊主在确认页改价格
    d["products"][1]["note"] = "不含糖，最好喝"  # 改备注时又写了夸大词 → 再次拦截
    r = client.post("/api/shops", json={"draft": d, "build_seconds": 95.3}).json()
    sid = r["id"]
    assert r["url"].endswith(f"/s/{sid}") and r["catches"]
    pub = client.get(f"/api/public/{sid}").json()
    assert pub["products"][0]["price"] == 16 and "最" not in json.dumps(pub, ensure_ascii=False)
    assert client.get(f"/s/{sid}").status_code == 200
    assert client.post(f"/api/public/{sid}/view").json()["views"] == 1
    a = client.post(f"/api/public/{sid}/ask", json={"q": "手打柠檬茶多少钱"}).json()
    assert "16" in a["answer"]
    a = client.post(f"/api/public/{sid}/ask", json={"q": "能刷卡吗"}).json()
    assert a["unknown"]
    client.post(f"/api/public/{sid}/message", json={"text": "能刷卡吗？", "name": "小王", "question": "能刷卡吗"})
    box = client.get(f"/api/inbox?shop={sid}").json()
    assert box["messages"][0]["text"] == "能刷卡吗？" and box["unknown_questions"][0]["q"] == "能刷卡吗"
    shops = {s["id"]: s for s in client.get("/api/shops").json()}
    assert shops[sid]["build_seconds"] == 95.3 < 600 and shops[sid]["open_messages"] == 1
    # 店主编辑：改名字，夸大词仍然被拦
    put = client.put(f"/api/shops/{sid}", json={"name": "第一酸甜柠檬"}).json()
    assert put["shop"]["name"] == "酸甜柠檬" and put["catches"]


def test_share_qr_poster_export():
    sid = "xiangkou-coffee"
    assert client.get(f"/api/shops/{sid}/qr.svg").text.startswith("<?xml")
    png = client.get(f"/api/shops/{sid}/poster.png").content
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image
    assert Image.open(io.BytesIO(png)).size == (1080, 1560)
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/shops/{sid}/export.zip").content))
    assert {"index.html", "poster.png", "使用说明.txt"} <= set(z.namelist())
    html = z.read("index.html").decode("utf-8")
    assert "window.STATIC_SHOP" in html and 'src="/static/' not in html and "ShopAgent" in html
    assert "最好喝" not in html and "<svg" in html


def test_static_export_agent_runs_offline():
    if not shutil.which("node"):
        pytest.skip("no node")
    html = client.get("/api/shops/bolu-zaodian/export.html").text
    data = html.split("window.STATIC_SHOP=", 1)[1].split(";window.STATIC_QR=", 1)[0]
    code = ("const A=require(process.argv[1]);const s=JSON.parse(process.argv[2]);"
            "console.log(A.answer(s,'热干面多少钱').answer)")
    out = subprocess.run(["node", "-e", code, str(HERE / "frontend" / "agent.js"), data], capture_output=True, text=True,
                         encoding="utf-8").stdout
    assert "8 元/碗" in out


def test_samples_rebuild_and_lan_url(monkeypatch):
    r = client.post("/api/samples/rebuild").json()
    assert len(r) == 5 and all(x["catches"] >= 1 for x in r)
    monkeypatch.setenv("SAIG_HOST", "0.0.0.0")
    url = client.get("/api/shops/amiao-silver", headers={"host": "127.0.0.1:8030"}).json()["url"]
    assert url.endswith(":8030/s/amiao-silver")


def test_llm_polish_cannot_change_facts(monkeypatch):
    shop = APP.store.get_shop("xiangkou-coffee")
    a = engine.answer(shop, "冷萃多少钱")
    monkeypatch.setattr(APP.llm, "enabled", lambda: True)
    # 价格编错（资料卡里没有 20）、或用极限词 → 作废，退回规则答案
    monkeypatch.setattr(APP.llm, "chat", lambda *a, **k: '{"status":"answer","text":"冷萃只要 20 元","ids":["products"]}')
    assert APP.polish(shop, "冷萃多少钱", a)["answer"] == a["answer"]
    monkeypatch.setattr(APP.llm, "chat", lambda *a, **k: '{"status":"answer","text":"冷萃 22 元，全城最好喝！","ids":["products"]}')
    assert APP.polish(shop, "冷萃多少钱", a)["answer"] == a["answer"]
    # 不引用资料卡 → 作废
    monkeypatch.setattr(APP.llm, "chat", lambda *a, **k: '{"status":"answer","text":"冷萃是 22 元一杯哦。","ids":[]}')
    assert APP.polish(shop, "冷萃多少钱", a)["answer"] == a["answer"]
    monkeypatch.setattr(APP.llm, "chat", lambda *a, **k: '{"status":"answer","text":"冷萃是 22 元一杯哦。","ids":["products"]}')
    r = APP.polish(shop, "冷萃多少钱", a)
    assert r["answer"] == "冷萃是 22 元一杯哦。" and r["by"] == "llm"


def test_question_log_matches_what_the_customer_saw(monkeypatch):
    """提问记录存的是顾客实际看到的回答：大模型判为“资料里没有”、改写、超时回退三种情况，库里和页面都一致。"""
    sid, q = "xiangkou-coffee", "能邮寄吗"
    rule = engine.answer(APP.store.get_shop(sid), q)
    assert rule["unknown"] is False          # 规则引擎按“不送外卖”答了；下面看大模型给出不同结论时库里记什么
    monkeypatch.setattr(APP.llm, "enabled", lambda: True)

    def ask():
        shown = client.post(f"/api/public/{sid}/ask", json={"q": q}).json()
        row = APP.store.db().execute("SELECT answer, unknown FROM questions WHERE shop_id=? AND q=? ORDER BY id DESC LIMIT 1", (sid, q)).fetchone()
        return shown, row["answer"], bool(row["unknown"])

    def unknown_list():
        return [u["q"] for u in APP.store.inbox(sid)["unknown_questions"]]

    # 大模型超时或失败：页面退回规则答案，库里也是规则答案
    monkeypatch.setattr(APP.llm, "chat", lambda *a, **k: None)
    shown, answer, unknown = ask()
    assert shown["by"] == "rule" and (shown["answer"], shown["unknown"]) == (rule["answer"], False)
    assert (answer, unknown) == (rule["answer"], False) and q not in unknown_list()

    # 大模型改写：页面显示改写后的话，库里存的也是这句
    monkeypatch.setattr(APP.llm, "chat", lambda *a, **k: '{"status":"answer","text":"不好意思，我们不送外卖，欢迎到摊位来买。","ids":["delivery"]}')
    shown, answer, unknown = ask()
    assert shown["by"] == "llm" and shown["answer"].startswith("不好意思") and shown["unknown"] is False
    assert (answer, unknown) == (shown["answer"], False)

    # 大模型判为“资料里没有”：页面显示不知道，库里也记为不知道，店主后台的待补充名单里能看到这个问题
    monkeypatch.setattr(APP.llm, "chat", lambda *a, **k: '{"status":"no_record","text":"暂时没有确切资料。","ids":[]}')
    shown, answer, unknown = ask()
    assert shown["answer"] == engine.UNKNOWN and shown["unknown"] is True
    assert (answer, unknown) == (engine.UNKNOWN, True) and q in unknown_list()
