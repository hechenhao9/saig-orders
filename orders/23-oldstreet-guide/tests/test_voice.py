"""讲解朗读声音：/api/tts 返回本机神经网络合成的 WAV；没有模型时返回 503，前端退回浏览器语音。"""
import importlib.util
import io
import sys
import wave
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("saig_ui_tts", ROOT / "common" / "ui" / "tts.py")
tts = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = tts
spec.loader.exec_module(tts)


def client() -> TestClient:
    app = FastAPI()
    tts.add_tts(app)
    return TestClient(app)


def test_clean_drops_markup_and_limits_length():
    assert "<" not in tts.clean("<b>欢迎</b>来到老街")
    assert len(tts.clean("讲" * 5000)) <= tts.MAX_CHARS


def test_status_names_the_voice_or_says_fallback():
    body = client().get("/api/tts/status").json()
    assert isinstance(body["neural"], bool)


def test_tts_returns_playable_wav_or_503():
    r = client().get("/api/tts", params={"text": "欢迎来到老街，这栋楼建于一九二八年。"})
    if not tts.available():
        assert r.status_code == 503          # 前端据此退回浏览器语音
        pytest.skip("本机没有语音模型或 sherpa-onnx")
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/")
    with wave.open(io.BytesIO(r.content)) as w:
        assert w.getnchannels() == 1 and w.getframerate() >= 16000
        assert w.getnframes() / w.getframerate() > 1.0      # 这句话至少 1 秒


def test_empty_text_is_rejected():
    assert client().get("/api/tts", params={"text": "  "}).status_code in (400, 422)
