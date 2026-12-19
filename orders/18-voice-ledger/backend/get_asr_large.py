"""可选：下载更准的中文语音识别大模型（Paraformer-zh int8，243 MB），放到 models/asr-paraformer-zh/。

仓库自带的小模型（82 MB）已经能用；大模型在我们的 30 句测试里整句准确率从 86.7% 提到 93.3%，识别每句仍在 0.5 秒内。
下好以后重启程序就自动用大模型。国内网络访问 huggingface.co 不通时会自动换 hf-mirror.com 镜像。
用法：python orders/18-voice-ledger/backend/get_asr_large.py
"""
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEST = ROOT / "models" / "asr-paraformer-zh"
REPO = "csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14"
FILES = {"model.int8.onnx": 200_000_000, "tokens.txt": 10_000}   # 文件名 → 完整文件至少这么大（字节）
HOSTS = ["https://huggingface.co", "https://hf-mirror.com"]


def fetch(name: str) -> None:
    out = DEST / name
    least = FILES.get(name) or 1000
    if out.exists() and out.stat().st_size >= least:
        print("已存在", out)
        return
    if out.exists():                      # 上次连接中断留下的半截文件：删掉重下
        out.unlink()
    for h in HOSTS:
        url = f"{h}/{REPO}/resolve/main/{name}"
        try:
            print("下载", url)
            tmp = out.with_suffix(out.suffix + ".part")
            with urllib.request.urlopen(url, timeout=30) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
                    done += len(b)
                    if total:
                        print(f"\r  {done * 100 // total}%", end="", flush=True)
            # 连接中断时 read() 也会返回空，不能当成下完：字节数必须和 Content-Length 一致且达到完整大小
            if (total and done != total) or done < least:
                raise OSError(f"只下到 {done} 字节（应为 {total or '≥' + str(least)}），连接中断")
            tmp.replace(out)
            print()
            return
        except Exception as e:
            print("  不通：", e)
    sys.exit("下载失败，请检查网络后重试")


if __name__ == "__main__":
    DEST.mkdir(parents=True, exist_ok=True)
    for n in FILES:
        fetch(n)
    print("完成。重启程序后记账页会显示「Paraformer 中文大模型」。")
