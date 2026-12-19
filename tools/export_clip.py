"""Export OpenAI CLIP ViT-B/32 (MIT) image tower to INT8 ONNX + precompute text prompt embeddings.

python tools/export_clip.py <hf_clip_dir> [--text-only]   ->  models/clip/clip_b32_image_int8.onnx, models/clip/text_prompts.json
Prompts are embedded once here, so the runtime needs no tokenizer and no torch for CLIP.
"""
import json
import sys
from pathlib import Path

import torch
from transformers import CLIPModel, CLIPTokenizer

SRC = Path(sys.argv[1])
OUT = Path(__file__).resolve().parents[1] / "models" / "clip"
OUT.mkdir(parents=True, exist_ok=True)
PROMPTS = {
    # #03 posture
    "lying": ["a photo of a person lying on the ground", "a person who has fallen down on the floor",
              "a person collapsed on the street"],
    "sitting": ["a photo of a person sitting on a chair", "a person sitting on a bench", "a person sitting on the ground"],
    "squatting": ["a photo of a person squatting", "a person crouching to tie shoelaces", "a person kneeling down"],
    "standing": ["a photo of a person standing", "a photo of a person walking"],
    # #04 conflict
    "fighting": ["a photo of people fighting", "people punching each other", "a violent brawl between people",
                 "a person kicking another person"],
    "hugging": ["a photo of people hugging", "friends embracing each other"],
    "dancing": ["a photo of people dancing", "a street performance"],
    "playing": ["children playing together", "friends joking and playing around"],
    "normal": ["people walking on the street", "people talking to each other", "a normal crowd scene"],
    # #06 blades vs long objects (hand windows)
    "knife": ["a photo of a hand holding a knife", "a kitchen knife", "a dagger blade", "a person holding a machete",
              "a sharp knife in someone's hand"],
    "umbrella": ["a hand holding a folded umbrella", "a closed umbrella"],
    "stick": ["a selfie stick", "a walking stick", "a metal rod"],
    "bread": ["a long baguette bread"],
    "fan": ["a folding hand fan"],
    "ruler": ["a steel ruler", "a long ruler"],
    "phone": ["a hand holding a smartphone"],
    "bag": ["a hand holding a bag", "a shopping bag"],
    "bottle": ["a hand holding a bottle"],
    "empty_hand": ["an empty hand", "a person's hand", "a person's arm and jacket"],
}


class Img(torch.nn.Module):
    def __init__(self, m):
        super().__init__()
        self.v, self.p = m.vision_model, m.visual_projection

    def forward(self, x):
        e = self.p(self.v(pixel_values=x).pooler_output)
        return e / e.norm(dim=-1, keepdim=True)


m = CLIPModel.from_pretrained(SRC).eval()
tok = CLIPTokenizer.from_pretrained(SRC)
with torch.no_grad():
    texts = {}
    for k, ps in PROMPTS.items():
        t = m.text_projection(m.text_model(**tok(ps, padding=True, return_tensors="pt")).pooler_output)
        t = t / t.norm(dim=-1, keepdim=True)
        e = t.mean(0)
        texts[k] = (e / e.norm()).tolist()
    (OUT / "text_prompts.json").write_text(json.dumps({"prompts": PROMPTS, "emb": texts,
                                                       "logit_scale": float(m.logit_scale.exp())}), "utf-8")
    if "--text-only" in sys.argv:  # keep the shipped image model byte-identical
        print("prompts updated")
        sys.exit(0)
    fp32 = OUT / "clip_b32_image.onnx"
    torch.onnx.export(Img(m), torch.zeros(1, 3, 224, 224), str(fp32), input_names=["pixel_values"],
                      output_names=["emb"], dynamic_axes={"pixel_values": {0: "n"}, "emb": {0: "n"}}, opset_version=17,
                      dynamo=False)
from onnxruntime.quantization import QuantType, quantize_dynamic  # noqa: E402

quantize_dynamic(str(fp32), str(OUT / "clip_b32_image_int8.onnx"), weight_type=QuantType.QInt8)
fp32.unlink()
print("ok", (OUT / "clip_b32_image_int8.onnx").stat().st_size // 1_000_000, "MB")
