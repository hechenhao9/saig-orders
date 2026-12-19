"""配置并测试大模型（所有非公安题共用）。

    python tools/llm_setup.py            交互填写服务商和 Key，写入 llm.env，然后真调用一次
    python tools/llm_setup.py --test     只测试当前配置（文字、看图、画图各一次）

llm.env 已在 .gitignore 里，Key 不会进仓库；终端里输入 Key 不回显。
"""
from __future__ import annotations

import getpass
import struct
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "common"))
from saig import llm  # noqa: E402


def _png(w=64, h=64, rgb=(200, 30, 40)) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def test_all(image: bool = True) -> bool:
    s = llm.status()
    if not s["enabled"]:
        print("× 还没有配置大模型。运行：python tools/llm_setup.py")
        return False
    print(f"服务商：{s['provider_name']}　文字：{s['model']}　看图：{s['vision_model'] or '—'}　画图：{s['image_model'] or '—'}")
    r = llm.test()
    print(("✓ 文字模型在线，回复「%s」，%d ms" % (r["reply"], r["ms"])) if r["ok"] else f"× 文字模型失败：{r['error']}")
    ok = r["ok"]
    if llm.vision_enabled():
        t0 = time.time()
        v = llm.vision("这张图片主要是什么颜色？只回答颜色。", _png(), "image/png", order="--", purpose="看图测试")
        print(f"✓ 看图模型在线，回答「{v}」，{int((time.time() - t0) * 1000)} ms" if v else f"× 看图模型失败：{llm.status()['last_error']}")
    if image and llm.image_enabled():
        t0 = time.time()
        img = llm.image("一碗热干面的简笔插画，白色背景", order="--", purpose="画图测试")
        if img:
            out = ROOT / "data" / "ai_image_test.png"
            out.parent.mkdir(exist_ok=True)
            out.write_bytes(img)
            print(f"✓ 画图模型在线，{len(img) // 1024} KB，{int((time.time() - t0) * 1000)} ms，已存 {out}")
        else:
            print(f"× 画图模型失败：{llm.status()['last_error']}")
    return ok


def main():
    if "--test" in sys.argv:
        sys.exit(0 if test_all("--no-image" not in sys.argv) else 1)
    keys = list(llm.PROVIDERS)
    print("选择服务商（直接回车 = 1 比赛方接口）：")
    for i, k in enumerate(keys, 1):
        print(f"  {i}. {llm.PROVIDERS[k]['name']}  {llm.PROVIDERS[k]['signup']}")
    c = input("> ").strip() or "1"
    prov = keys[int(c) - 1] if c.isdigit() and 1 <= int(c) <= len(keys) else "saig"
    key = getpass.getpass("粘贴 API Key（不显示，回车确认）：").strip()
    p = llm.PROVIDERS[prov]
    model = input(f"文字模型（回车用 {p['model'] or '必填'}）：").strip()
    base = input("接口地址（回车用推荐）：").strip() if prov in ("custom", "doubao") else ""
    llm.save_config(prov, key, model, base)
    print(f"已写入 {llm.ENV_FILE}（不会提交到 GitHub）\n")
    test_all()
    input("\n按回车关闭")


if __name__ == "__main__":
    main()
