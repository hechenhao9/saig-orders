"""Rebuild models/density/dm_*_int8.onnx from the official DM-Count checkpoints (MIT).

1) Put DM-Count_{SHA,SHB,QNRF}.pth (mirror: github.com/tersekmatija/lwcc_weights releases v0.1) in ./weights/
2) Put 12+ calibration images in ./calib/ (we used 24 ShanghaiTech test images NOT used in the 30-image eval).
3) python tools/export_density.py
"""
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static
from onnxruntime.quantization.shape_inference import quant_pre_process
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "common"))
from saig.density import prep  # noqa: E402

CFG = [64, 64, "M", 128, 128, "M", 256, 256, 256, 256, "M", 512, 512, 512, 512, "M", 512, 512, 512, 512]


class DMCount(nn.Module):
    def __init__(self):
        super().__init__()
        layers, c = [], 3
        for v in CFG:
            if v == "M":
                layers.append(nn.MaxPool2d(2, 2))
            else:
                layers += [nn.Conv2d(c, v, 3, padding=1), nn.ReLU(inplace=True)]
                c = v
        self.features = nn.Sequential(*layers)
        self.reg_layer = nn.Sequential(nn.Conv2d(512, 256, 3, padding=1), nn.ReLU(inplace=True),
                                       nn.Conv2d(256, 128, 3, padding=1), nn.ReLU(inplace=True))
        self.density_layer = nn.Sequential(nn.Conv2d(128, 1, 1), nn.ReLU())

    def forward(self, x):
        x = self.features(x)
        x = nn.functional.interpolate(x, scale_factor=2, mode="bilinear", align_corners=True)
        return self.density_layer(self.reg_layer(x))


class Reader(CalibrationDataReader):
    def __init__(self, files):
        self.it = iter([{"x": prep(Image.open(f).convert("RGB"), 768)[0]} for f in files])

    def get_next(self):
        return next(self.it, None)


if __name__ == "__main__":
    out = ROOT / "models" / "density"
    out.mkdir(parents=True, exist_ok=True)
    calib = sorted(Path("calib").glob("*.*"))
    for w in ["SHA", "SHB", "QNRF"]:
        m = DMCount()
        sd = torch.load(f"weights/DM-Count_{w}.pth", map_location="cpu", weights_only=True)
        m.load_state_dict(sd["model"])
        m.eval()
        torch.onnx.export(m, torch.randn(1, 3, 768, 1024), f"dm_{w}.onnx", input_names=["x"], output_names=["d"],
                          dynamic_axes={"x": {2: "h", 3: "w"}, "d": {2: "h8", 3: "w8"}}, opset_version=17, dynamo=False)
        quant_pre_process(f"dm_{w}.onnx", f"dm_{w}_pre.onnx")
        quantize_static(f"dm_{w}_pre.onnx", str(out / f"dm_{w}_int8.onnx"), Reader(calib), quant_format=QuantFormat.QDQ,
                        activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8, per_channel=True)
        print("written", out / f"dm_{w}_int8.onnx")
