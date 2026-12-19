"""Convert the Youtu ReID baseline (OpenCV Zoo, Apache-2.0) from FP32 to FP16 so it fits in the repository.

Source: https://github.com/opencv/opencv_zoo/tree/main/models/person_reid_youtureid  (person_reid_youtu_2021nov.onnx)
python tools/export_reid.py /path/to/person_reid_youtu_2021nov.onnx     (needs: pip install onnx onnxconverter-common)
Input/output stay float32 (keep_io_types); FP16 vs FP32 output cosine is checked on random inputs.
"""
import sys
from pathlib import Path

import numpy as np
import onnx
import onnxruntime as ort
from onnxconverter_common import float16

OUT = Path(__file__).resolve().parents[1] / "models" / "reid" / "youtu_reid_fp16.onnx"


def main(src: str) -> None:
    model = float16.convert_float_to_float16(onnx.load(src), keep_io_types=True)
    onnx.save(model, OUT)
    x = np.random.RandomState(0).randn(4, 3, 256, 128).astype(np.float32)
    a, b = (ort.InferenceSession(str(p), providers=["CPUExecutionProvider"]) for p in (src, OUT))
    name = a.get_inputs()[0].name
    ea, eb = (s.run(None, {name: x})[0].reshape(4, -1) for s in (a, b))
    cos = [float(u @ v / np.linalg.norm(u) / np.linalg.norm(v)) for u, v in zip(ea, eb)]
    print(f"saved {OUT} ({OUT.stat().st_size / 1e6:.1f} MB), FP16 vs FP32 cosine min {min(cos):.6f}")


if __name__ == "__main__":
    main(sys.argv[1])
