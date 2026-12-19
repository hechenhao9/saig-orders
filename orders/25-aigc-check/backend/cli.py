"""#25 命令行：批量自查 / 加标识 / 读隐式标识，方便其他程序调用。

  python orders/25-aigc-check/backend/cli.py inspect 图片或文件夹 [...] [--csv 报告.csv]
  python orders/25-aigc-check/backend/cli.py mark 原图 成品 [--text AI生成] [--pos br] [--producer 墨以文化] [--tool 模型名]
  python orders/25-aigc-check/backend/cli.py read 文件

没有“去除标识”的命令；传 --strip / remove 会被拒绝（退出码 42）。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE / "backend"))

EXTS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a in ("--strip", "--remove", "strip", "remove", "clean") for a in argv):
        print("拒绝：本工具不提供去除或覆盖标识的功能（《人工智能生成合成内容标识办法》第十条）。", file=sys.stderr)
        return 42
    ap = argparse.ArgumentParser(description="AIGC 作品标识自查")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("inspect")
    a.add_argument("paths", nargs="+")
    a.add_argument("--csv")
    m = sub.add_parser("mark")
    m.add_argument("src")
    m.add_argument("dst")
    m.add_argument("--text", default="AI生成")
    m.add_argument("--pos", default="br")
    m.add_argument("--producer", default="墨以文化")
    m.add_argument("--tool", default="")
    r = sub.add_parser("read")
    r.add_argument("path")
    args = ap.parse_args(argv)

    import engine
    from common.moyi import aigc
    from PIL import Image, ImageOps

    if args.cmd == "read":
        print(json.dumps(aigc.read_any(args.path), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "inspect":
        files = []
        for p in map(Path, args.paths):
            files += sorted(x for x in p.rglob("*") if x.suffix.lower() in EXTS) if p.is_dir() else [p]
        rows = []
        for f in files:
            if f.suffix.lower() == ".pdf":
                import pypdfium2 as pdfium

                doc = pdfium.PdfDocument(str(f))
                im = doc[0].render(scale=200 / 72).to_pil()
                doc.close()
            else:
                im = ImageOps.exif_transpose(Image.open(f))
            det = engine.detect_explicit(im)
            comp = engine.explicit_compliance(det)
            imp = aigc.read_any(f)
            row = {"文件": str(f), "显式标识": det["verdict"], "识别文字": det["hits"][0]["text"] if det["hits"] else "",
                   "国标核对": comp["summary"], "隐式标识": "有" if imp["has_implicit_mark"] else "无",
                   "生成方": (imp.get("aigc") or {}).get("ContentProducer", ""), "耗时ms": det["ms"]}
            rows.append(row)
            print(f"{row['显式标识']:<2} {row['隐式标识']:<2} {f.name}  {row['识别文字']}  {row['国标核对']}")
        if args.csv and rows:
            with open(args.csv, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
        return 0
    # mark
    src = Path(args.src)
    imp = aigc.read_any(src)
    if imp.get("external_signals"):
        print("拒绝：文件带有他人的隐式信息（" + "、".join(imp["external_signals"]) + "），重新保存会丢失。", file=sys.stderr)
        return 43
    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    det = engine.detect_explicit(im)
    if det["verdict"] != "有" or not engine.explicit_compliance(det)["ok"]:
        im = aigc.add_visible_label(im, args.text, args.pos)
    rec = aigc.write_implicit_metadata(im, args.dst, aigc.build_gb45438_record(producer=args.producer, model=args.tool or "unknown"),
                                       existing_source_path=src)
    back = aigc.read_any(args.dst)
    print(json.dumps({"written": rec, "readback": back.get("aigc"), "channels": back.get("channels"),
                      "readback_ok": back.get("aigc") == rec}, ensure_ascii=False, indent=1))
    return 0 if back.get("aigc") == rec else 1


if __name__ == "__main__":
    sys.exit(main())
