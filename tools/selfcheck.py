"""赛前自检：运行环境、依赖、模型文件、端口、局域网地址、浏览器。用法：python tools/selfcheck.py"""
import importlib
import os
import shutil
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ok = True


def line(good, what, detail=""):
    global ok
    ok &= bool(good)
    print(("  [通过] " if good else "  [问题] ") + what + (f"：{detail}" if detail else ""))


print("SAIG 34 单 · 赛前自检\n")
print("1. Python")
line(sys.version_info >= (3, 10), "版本", sys.version.split()[0] + f"（{sys.executable}）")

print("2. 依赖")
groups = {
    "共用网页服务": ["fastapi", "uvicorn", "multipart", "qrcode", "segno", "PIL", "numpy"],
    "公安 #01–#10": ["cv2", "onnxruntime", "torch", "ultralytics"],
    "小店 #17–#21": ["sherpa_onnx", "soundfile", "pypinyin", "pikepdf", "httpx"],
    "文创/蜂鸟 #22–#29": ["openpyxl", "reportlab", "pypdf", "pypdfium2", "rapidocr_onnxruntime"],
}
POLICE = any((ROOT / "orders").glob("0[1-9]-*"))
if not POLICE:
    groups.pop("公安 #01–#10")
for g, mods in groups.items():
    miss = []
    for m in mods:
        try:
            importlib.import_module(m)
        except Exception:
            miss.append(m)
    line(not miss, g, "缺少 " + "、".join(miss) if miss else "齐全")

print("3. 模型文件")
try:
    if not POLICE:
        raise StopIteration
    sys.path.insert(0, str(ROOT / "tools"))
    from check_models import check
    bad = check()
    line(not bad, "公安题模型（SHA-256 校验）", "；".join(bad[:3]) if bad else "全部一致")
except StopIteration:
    line(True, "公安题模型", "轻量版不含公安题 #01–#10，跳过")
except Exception as e:
    line(False, "公安题模型", str(e))
asr = ROOT / "models" / "asr-paraformer-zh" / "model.int8.onnx"
line(True, "#18 语音识别", "大模型已就位" if asr.exists() else "用仓库自带小模型（可运行 orders/18-voice-ledger/backend/get_asr_large.py 换大模型）")
rv = ROOT / "data" / "models" / "review-roberta" / "weights.npz"
line(True, "#19 评价分类模型", "已就位" if rv.exists() else "首次启动会后台下载；没下载好时用本地规则，照样能用")

print("4. 端口（被占用的题目启动会失败）")
busy = []
for p in [8000 + n for n in range(1, 35)] + [8611]:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", p))
    except OSError:
        busy.append(p)
    finally:
        s.close()
line(not busy, "8001–8034、8611", "被占用：" + "、".join(map(str, busy)) if busy else "全部空闲")

print("5. 手机扫码用的局域网地址")
try:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect(("10.255.255.255", 1))
    ip = s.getsockname()[0]
    s.close()
except Exception:
    ip = "127.0.0.1"
line(ip != "127.0.0.1", "本机局域网 IP", ip + ("；手机和电脑连同一个 Wi-Fi，启动时选“手机扫码”" if ip != "127.0.0.1" else "；没连网，手机扫码用不了，电脑本机演示不受影响"))

print("6. 浏览器")
cands = [shutil.which(n) for n in ("msedge", "chrome", "chromium", "google-chrome")] + [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
b = next((c for c in cands if c and os.path.exists(c)), None)
line(b is not None, "Edge / Chrome", b or "没找到，PDF 导出会退回浏览器打印")

print("7. 数据目录可写")
try:
    (ROOT / "data").mkdir(exist_ok=True)
    t = ROOT / "data" / ".write_test"
    t.write_text("ok")
    t.unlink()
    line(True, str(ROOT / "data"))
except Exception as e:
    line(False, "data 目录", f"{e}（请把整个文件夹解压到可写位置，例如 C:\\SAIG）")

print("\n结论：" + ("全部通过，可以演示。" if ok else "有问题的项见上面 [问题]，其余题目不受影响。"))
