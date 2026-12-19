"""Acceptance self-checks for #01 (run: python -m pytest orders/01-crowd/tests -q)."""
import json
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1] / "common"))
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
from PIL import Image  # noqa: E402
from saig import vision  # noqa: E402


# ---------- 四级预警：阈值边界与配置校验 ----------
@pytest.mark.parametrize("d,lv", [(0.0, 0), (0.49, 0), (0.5, 1), (0.99, 1), (1.0, 2), (1.99, 2), (2.0, 3), (9, 3)])
def test_level_boundaries(d, lv):
    assert engine.level_of(d, [0.5, 1.0, 2.0]) == lv


def test_validate_rejects_non_increasing_thresholds():
    bad = {**engine.DEFAULT_CFG, "thresholds": [1.0, 0.5, 2.0]}
    assert engine.validate(bad)
    assert not engine.validate(engine.DEFAULT_CFG)
    assert engine.validate({**engine.DEFAULT_CFG, "zone_area_m2": 0})


def test_count_thresholds_follow_metric():
    c = {**engine.DEFAULT_CFG, "zone_area_m2": 100}
    assert engine.count_thresholds(c) == [50.0, 100.0, 200.0]
    assert engine.count_thresholds({**c, "metric": "count", "count_thresholds": [10, 20, 30]}) == [10, 20, 30]


# ---------- 趋势：数据不足不预测；上升时给区间和触达时间 ----------
def test_forecast_needs_enough_data():
    assert engine.forecast([(0, 10), (0.5, 12)]) is None
    assert engine.forecast([(0, 1), (0.1, 2), (0.2, 3), (0.3, 4)]) is None  # span < 1 minute


def test_forecast_rising_gives_interval_and_eta():
    s = [(t, 10 + 2 * t) for t in range(6)]  # +2 people / minute
    f = engine.forecast(s, 10, thresholds_count=[25, 40, 60])
    assert abs(f["value"] - 40) < 0.5
    assert f["low"] <= f["value"] <= f["high"]
    eta = {e["level"]: e["minutes"] for e in f["eta"]}
    assert eta[1] == pytest.approx(2.5, abs=0.1)
    assert eta[2] == pytest.approx(10, abs=0.1)


def test_forecast_flat_has_no_eta():
    f = engine.forecast([(t, 20) for t in range(6)], 10, thresholds_count=[30, 40, 50])
    assert f["eta"] == [] and f["value"] == pytest.approx(20)


# ---------- 出入口：折返、抖动 ----------
LINE = [[100, 200], [100, 0]]  # vertical line, "in" = right side (x > 100)


def run_counter(path):
    lc = vision.LineCounter(LINE, margin=10)
    for p in path:
        lc.update([(1, p, None)])
    return lc.entered, lc.left


def test_line_simple_entry():
    assert run_counter([(60, 100), (90, 100), (130, 100)]) == (1, 0)


def test_line_u_turn_counts_in_and_out():
    assert run_counter([(60, 100), (140, 100), (60, 100)]) == (1, 1)


def test_line_jitter_on_line_not_counted():
    assert run_counter([(60, 100), (95, 100), (105, 100), (96, 100), (104, 100), (60, 100)]) == (0, 0)


def test_line_outside_segment_ignored():
    assert run_counter([(60, 400), (140, 400)]) == (0, 0)


# ---------- 计数准确率与耗时（公开数据集图片） ----------
@pytest.fixture(scope="module")
def warm():
    engine.warmup()


def test_sparse_counts_and_speed(warm):
    m = json.loads((HERE / "samples" / "manifest.json").read_text("utf-8"))
    pred = truth = 0
    for item in m["coco"]:
        r = engine.analyze(Image.open(HERE / "samples" / item["file"]), {"mode": "sparse"})
        pred, truth = pred + r["total"], truth + item["persons_labelled"]
        assert r["ms"] < 1000
    assert abs(pred - truth) / truth <= 0.15  # summed over the 8 demo photos


def test_dense_sample_within_10pct_and_under_1s(warm):
    m = json.loads((HERE / "samples" / "manifest.json").read_text("utf-8"))
    extra = {e["file"]: e for e in m.get("extra", [])}
    if "sht/A_IMG_11.jpg" not in extra or not (HERE / "samples" / "sht/A_IMG_11.jpg").exists():
        pytest.skip("run tools/get_eval_data.py + make_samples.py for dense samples")
    t = time.perf_counter()
    r = engine.analyze(Image.open(HERE / "samples" / "sht/A_IMG_11.jpg"), {"mode": "dense"})
    assert (time.perf_counter() - t) < 1.0
    assert abs(r["total_exact"] - 1068) / 1068 <= 0.10


def test_zone_counts_only_inside(warm):
    img = Image.open(HERE / "samples" / "sht/B_IMG_18.jpg") if (HERE / "samples/sht/B_IMG_18.jpg").exists() \
        else Image.open(HERE / "samples" / json.loads((HERE / "samples/manifest.json").read_text("utf-8"))["coco"][0]["file"])
    full = engine.analyze(img, {"mode": "auto"})
    w, h = img.size
    half = engine.analyze(img, {"mode": full["mode"], "zone": [[0, 0], [w // 2, 0], [w // 2, h], [0, h]]})
    assert half["in_zone_exact"] < full["in_zone_exact"]


def test_result_never_contains_identity_fields(warm):
    m = json.loads((HERE / "samples" / "manifest.json").read_text("utf-8"))
    r = engine.analyze(Image.open(HERE / "samples" / m["coco"][0]["file"]), {})
    text = json.dumps({k: v for k, v in r.items() if k != "image"}, ensure_ascii=False)
    for word in ("face_", "identity", "person_id", "embedding", "身份证"):
        assert word not in text


# ---------- 样例清单：只列出本机存在的图片 ----------
def test_manifest_lists_only_sample_images_that_exist(tmp_path, monkeypatch):
    """公开数据集样例没下载时，清单里不出现它们，页面不会请求不存在的缩略图。"""
    import app as appmod

    (tmp_path / "coco").mkdir()
    Image.new("RGB", (8, 8)).save(tmp_path / "coco" / "a.jpg")
    (tmp_path / "manifest.json").write_text(json.dumps({
        "coco": [{"file": "coco/a.jpg", "persons_labelled": 3}, {"file": "coco/missing.jpg", "persons_labelled": 1}],
        "extra": [{"file": "sht/B_IMG_1.jpg", "count": 64, "source": "ShanghaiTech B"}],
        "sequence": {"frames": []}, "license": "x",
    }), "utf-8")
    monkeypatch.setattr(appmod, "SAMPLES", tmp_path)
    m = appmod.manifest()
    assert [c["file"] for c in m["coco"]] == ["coco/a.jpg"]
    assert m["extra"] == []
    assert m["sequence"] == {"frames": []} and "defaults" in m  # 其余字段原样返回


# ---------- 接口：页面用到的每个地址后端都有 ----------
def test_api_validate_gates_the_re_evaluation():
    """页面改阈值、面积或画区域后先请求 /api/validate，拿到空的 errors 才重新研判。"""
    from fastapi.testclient import TestClient

    import app as appmod
    c = TestClient(appmod.app)
    assert c.post("/api/validate", json={"metric": "count", "count_thresholds": [5, 10, 20]}).json() == {"errors": []}
    bad = c.post("/api/validate", json={"count_thresholds": [20, 10, 5]}).json()["errors"]
    assert bad and "人数阈值" in bad[0] and "count_thresholds" not in bad[0]   # 提示用中文叫法
    assert c.post("/api/validate", json={"zone_area_m2": 0}).json()["errors"]


def test_every_api_the_page_calls_has_a_route():
    """页面里写到的 /api/... 地址逐个对照后端路由表：少一个，页面上对应的操作就没有反应。"""
    import re

    import app as appmod
    routes = [re.compile("^" + re.sub(r"\\\{[^}]*\\\}", "[^/]+", re.escape(r.path)) + "$")
              for r in appmod.app.routes if getattr(r, "methods", None)]
    page = (HERE / "frontend" / "index.html").read_text("utf-8")
    called = {m.group(2).split("?")[0] for m in re.finditer(r"""(['"`])(/api/[^'"`]*)\1""", page)}
    assert "/api/validate" in called and "/api/analyze" in called
    for path in sorted(called):
        sample = re.sub(r"\$\{[^}]*\}", "x", path) + ("x" if path.endswith("/") else "")
        assert any(r.match(sample) for r in routes), f"页面调用了 {path}，后端没有这个路由"

