"""页面朗读用的本机语音合成：GET /api/tts?text=…&speed=1.0 → WAV。

用 sherpa-onnx 跑 Matcha-TTS 中文女声（models/tts-zh-baker/，见该目录 README），本机 CPU 约 0.3 秒一句，不联网。
同一句话按内容哈希缓存在 data/tts_cache/。模型或依赖缺失时返回 503，前端（common/ui/voice.js）自动退回浏览器自带语音。
"""
from __future__ import annotations

import hashlib
import io
import re
import threading
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "models" / "tts-zh-baker"
CACHE = ROOT / "data" / "tts_cache"
MAX_CHARS = 600
_lock = threading.Lock()
_tts = None


def available() -> bool:
    return (MODEL / "model-steps-3.onnx").exists() and (MODEL / "vocos-22khz-univ.onnx").exists()


def _engine():
    global _tts
    if _tts is None:
        import sherpa_onnx

        m = str(MODEL) + "/"
        cfg = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                matcha=sherpa_onnx.OfflineTtsMatchaModelConfig(
                    acoustic_model=m + "model-steps-3.onnx", vocoder=m + "vocos-22khz-univ.onnx",
                    lexicon=m + "lexicon.txt", tokens=m + "tokens.txt"),
                num_threads=2, provider="cpu"),
            rule_fsts=f"{m}phone.fst,{m}date.fst,{m}number.fst", max_num_sentences=1)
        _tts = sherpa_onnx.OfflineTts(cfg)
    return _tts


def clean(text: str) -> str:
    """去掉表情、标记符号和多余空白，只留能念出来的内容。"""
    text = re.sub(r"<[^>]{0,80}>", " ", text or "")          # 页面传来的 HTML 标签不念
    text = re.sub(r"[#*_`<>|~^]+|https?://\S+", " ", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    return re.sub(r"\s+", " ", text).strip()[:MAX_CHARS]


def synth(text: str, speed: float = 1.0) -> bytes:
    """合成一段 16 位单声道 WAV。"""
    text = clean(text)
    if not text:
        raise ValueError("没有可朗读的文字")
    speed = min(1.6, max(0.6, float(speed)))
    key = hashlib.sha256(f"{speed:.2f}|{text}".encode()).hexdigest()[:24]
    f = CACHE / f"{key}.wav"
    if f.exists():
        return f.read_bytes()
    import numpy as np

    with _lock:  # 模型不是线程安全的，逐句合成
        audio = _engine().generate(text, sid=0, speed=speed)
    pcm = (np.clip(np.asarray(audio.samples), -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(audio.sample_rate)
        w.writeframes(pcm)
    data = buf.getvalue()
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data)
    return data


def add_tts(app) -> None:
    from fastapi import HTTPException
    from fastapi.responses import Response

    @app.get("/api/tts", summary="本机语音合成（页面朗读）")
    def tts(text: str, speed: float = 1.0):
        if not available():
            raise HTTPException(503, "语音模型未安装，页面改用浏览器自带语音")
        try:
            return Response(synth(text, speed), media_type="audio/wav", headers={"Cache-Control": "max-age=86400"})
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:  # noqa: BLE001  缺依赖或模型损坏：让前端退回浏览器语音
            raise HTTPException(503, f"语音合成不可用：{e}") from e

    @app.get("/api/tts/status", summary="语音合成是否可用")
    def tts_status():
        return {"neural": available(), "voice": "Matcha-TTS 中文女声（标贝）" if available() else "浏览器自带语音"}
