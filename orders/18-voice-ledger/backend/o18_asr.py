"""本机离线语音识别：sherpa-onnx + Paraformer 中文小模型（models/asr-paraformer-zh-small）。

录音只在这台电脑上转成文字，不上传任何云端。模型第一次用到时才加载（约 1 秒）。
"""
from __future__ import annotations

import io
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
import os

# 默认用仓库自带的小模型（82 MB）；放了大模型（tools/get_asr_large.py 下载，243 MB）就自动用大模型
SMALL = ROOT / "models" / "asr-paraformer-zh-small"
LARGE = ROOT / "models" / "asr-paraformer-zh"
MODEL_DIR = Path(os.environ["SHOP_ASR_MODEL_DIR"]) if os.environ.get("SHOP_ASR_MODEL_DIR") else \
    (LARGE if (LARGE / "model.int8.onnx").exists() and (LARGE / "model.int8.onnx").stat().st_size > 200_000_000 else SMALL)
# 大模型完整文件 243 MB；小于 200 MB 说明下载中断过，不用它
_rec = None
_lock = threading.Lock()


def available() -> dict:
    ok = (MODEL_DIR / "model.int8.onnx").exists() and (MODEL_DIR / "tokens.txt").exists()
    try:
        import sherpa_onnx  # noqa: F401
        lib = True
    except ImportError:
        lib = False
    return {"model": ok, "lib": lib, "ok": ok and lib, "ffmpeg": bool(shutil.which("ffmpeg")),
            "name": "Paraformer 中文" + ("大模型" if MODEL_DIR.name == "asr-paraformer-zh" else "小模型")}


def _load(d: Path):
    import sherpa_onnx
    return sherpa_onnx.OfflineRecognizer.from_paraformer(
        paraformer=str(d / "model.int8.onnx"), tokens=str(d / "tokens.txt"), num_threads=2, decoding_method="greedy_search")


def recognizer():
    """加载识别模型。大模型文件损坏（下载中断）时删掉坏文件、退回仓库自带的小模型，录音照常能记账。"""
    global _rec, MODEL_DIR
    with _lock:
        if _rec is None:
            try:
                _rec = _load(MODEL_DIR)
            except Exception:
                if MODEL_DIR == SMALL or not (SMALL / "model.int8.onnx").exists():
                    raise
                bad = MODEL_DIR / "model.int8.onnx"
                if MODEL_DIR == LARGE and bad.exists():
                    bad.unlink()                      # 下次启动会重新下载完整文件
                MODEL_DIR = SMALL
                _rec = _load(SMALL)
        return _rec


def load_audio(data: bytes, filename: str = "") -> tuple[np.ndarray, int]:
    """WAV/FLAC/OGG via soundfile; anything else (m4a, mp3, webm, amr) via ffmpeg if installed."""
    import soundfile as sf
    try:
        x, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
        return x.mean(axis=1), sr
    except Exception:
        pass
    ff = shutil.which("ffmpeg")
    if not ff:
        raise ValueError("这种音频格式需要安装 ffmpeg；也可以直接在网页上点「按住说话」录音")
    p = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000",
                        "-f", "s16le", "pipe:1"], input=data, capture_output=True, timeout=60)
    if p.returncode != 0 or not p.stdout:
        raise ValueError("音频读不出来：" + p.stderr.decode("utf-8", "ignore")[:120])
    return np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768, 16000


def transcribe(samples: np.ndarray, sr: int) -> dict:
    if len(samples) < sr * 0.3:
        raise ValueError("录音太短了，按住按钮说完整一句再松开")
    if len(samples) > sr * 120:
        raise ValueError("一次最长说 2 分钟")
    rec = recognizer()
    t = time.time()
    s = rec.create_stream()
    # small silence pad helps the last word
    pad = np.zeros(int(sr * 0.3), dtype=np.float32)
    s.accept_waveform(sr, np.concatenate([samples.astype(np.float32), pad]))
    rec.decode_stream(s)
    return {"text": s.result.text.strip(), "seconds": round(time.time() - t, 2),
            "audio_seconds": round(len(samples) / sr, 1)}


def upgrade_in_background() -> None:
    """第一次启动时在后台下载大模型（243 MB，整句准确率 86.7% → 93.3%），下好后自动切换；下载失败就继续用小模型。"""
    if os.environ.get("SHOP_ASR_MODEL_DIR") or os.environ.get("SHOP_OFFLINE") == "1" or \
            (LARGE / "model.int8.onnx").exists():
        return

    def run():
        global MODEL_DIR, _rec
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("o18_get_large", Path(__file__).with_name("get_asr_large.py"))
            g = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(g)
            g.DEST.mkdir(parents=True, exist_ok=True)
            for name in ("tokens.txt", "model.int8.onnx"):  # 模型最后落地，存在即代表完整
                g.fetch(name)
            if (LARGE / "model.int8.onnx").exists() and (LARGE / "tokens.txt").exists():
                with _lock:
                    MODEL_DIR, _rec = LARGE, None
        except BaseException as e:  # 没网或被墙：继续用小模型
            print("  [#18] 大模型下载没成功，继续用小模型：", e)

    threading.Thread(target=run, daemon=True).start()
