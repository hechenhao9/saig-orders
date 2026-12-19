"""生成测试录音：用 sherpa-onnx 的中文语音合成（vits-zh-hf-fanchen-C，187 种不同人声）把 samples/cases.json 里的句子念出来。

这是合成声音，不是真人录音；用来回归测试"录音 → 识别 → 拆账"整条链路。现场验收请导师直接对着麦克风说。
模型下载：https://huggingface.co/csukuangfj/vits-zh-hf-fanchen-C
用法：python o18_make_samples.py /path/to/vits-zh-hf-fanchen-C
"""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parents[1]
d = sys.argv[1].rstrip("/") + "/" if len(sys.argv) > 1 else "/tmp/dl/fan/"
import sherpa_onnx  # noqa: E402

cfg = sherpa_onnx.OfflineTtsConfig(
    model=sherpa_onnx.OfflineTtsModelConfig(vits=sherpa_onnx.OfflineTtsVitsModelConfig(
        model=d + "vits-zh-hf-fanchen-C.onnx", lexicon=d + "lexicon.txt", tokens=d + "tokens.txt", dict_dir=d + "dict"),
        num_threads=4),
    rule_fsts=f"{d}date.fst,{d}phone.fst,{d}number.fst")
tts = sherpa_onnx.OfflineTts(cfg)
cases = json.loads((HERE / "samples" / "cases.json").read_text("utf-8"))
rng = np.random.default_rng(18)
speeds = [0.9, 1.0, 1.1]
for i, c in enumerate(cases):
    speed, sid = speeds[i % 3], (i * 37 + 5) % tts.num_speakers  # a different voice for every sentence
    a = tts.generate(c["text"], sid=sid, speed=speed)
    x = np.asarray(a.samples, dtype=np.float32)
    # mild background noise (about 25 dB SNR) like a quiet shop after closing
    p = np.mean(x ** 2) + 1e-9
    x = x + rng.normal(0, np.sqrt(p / 10 ** 2.5), x.shape).astype(np.float32)
    x = np.concatenate([np.zeros(int(a.sample_rate * 0.3), np.float32), x, np.zeros(int(a.sample_rate * 0.4), np.float32)])
    out = HERE / "samples" / f"{i + 1:02d}.wav"
    sf.write(out, x, a.sample_rate, subtype="PCM_16")
    c["wav"], c["speed"], c["voice"] = out.name, speed, sid
(HERE / "samples" / "cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1), "utf-8")
print("生成", len(cases), "条")
