"""Export Chinese-CLIP ViT-B/16 (OFA-Sys, MIT) image and text towers to INT8 ONNX for #09.

python tools/export_cnclip.py <hf_dir: OFA-Sys/chinese-clip-vit-base-patch16>
  -> models/cnclip/image_int8.onnx, text_int8.onnx, vocab.txt   (runtime: onnxruntime + tokenizers, no torch)
"""
import shutil
import sys
from pathlib import Path

import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import ChineseCLIPModel

SRC = Path(sys.argv[1])
OUT = Path(__file__).resolve().parents[1] / "models" / "cnclip"
OUT.mkdir(parents=True, exist_ok=True)
m = ChineseCLIPModel.from_pretrained(SRC).eval().requires_grad_(False)


class Img(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.m = m

    def forward(self, pixel_values):
        o = m.vision_model(pixel_values=pixel_values)
        e = m.visual_projection(o.pooler_output)
        return e / e.norm(dim=-1, keepdim=True)


class Txt(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.m = m

    def forward(self, input_ids, attention_mask):
        o = m.text_model(input_ids=input_ids, attention_mask=attention_mask, token_type_ids=torch.zeros_like(input_ids))
        e = m.text_projection(o.last_hidden_state[:, 0, :])
        return e / e.norm(dim=-1, keepdim=True)


with torch.no_grad():
    torch.onnx.export(Img(), (torch.randn(1, 3, 224, 224),), OUT / "image_fp32.onnx", input_names=["pixel_values"],
                      output_names=["emb"], dynamic_axes={"pixel_values": {0: "n"}, "emb": {0: "n"}}, opset_version=17,
                      dynamo=False)
    ids = torch.ones(1, 52, dtype=torch.long)
    torch.onnx.export(Txt(), (ids, ids), OUT / "text_fp32.onnx", input_names=["input_ids", "attention_mask"],
                      output_names=["emb"], dynamic_axes={"input_ids": {0: "n", 1: "l"}, "attention_mask": {0: "n", 1: "l"},
                                                          "emb": {0: "n"}}, opset_version=17, dynamo=False)
for k in ("image", "text"):
    quantize_dynamic(OUT / f"{k}_fp32.onnx", OUT / f"{k}_int8.onnx", weight_type=QuantType.QInt8,
                     op_types_to_quantize=["MatMul", "Gemm", "Gather", "Conv"])  # Gather: word-embedding table -> int8, keeps file < 100 MB
    (OUT / f"{k}_fp32.onnx").unlink()
    for extra in OUT.glob(f"{k}_fp32.onnx*"):
        extra.unlink()
shutil.copy(SRC / "vocab.txt", OUT / "vocab.txt")
print("ok", [(p.name, p.stat().st_size >> 20) for p in OUT.iterdir()])

