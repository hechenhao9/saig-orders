#!/usr/bin/env bash
# 在 Linux/macOS 上打 Windows x64 免安装包（不需要 Windows）：
#   bash tools/build_windows.sh [输出目录]
# 产出：SAIG-orders-Windows-x64-完整版.zip（34 单全部，含公安题 torch）和 -轻量版.zip（#11–#34，不含 torch）。
# 依赖：uv（pip install uv）、curl、zip、git。Python 运行时取自 NuGet 官方 python 包（与 python.org 安装版同源）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$ROOT/dist}"
PYV=3.12.10
WORK="$OUT/work"; mkdir -p "$WORK"
cd "$WORK"
[ -f python.nupkg ] || curl -sSL -o python.nupkg "https://api.nuget.org/v3-flatcontainer/python/$PYV/python.$PYV.nupkg"
build() {  # $1=名称 $2=requirements 文件
  local name="$1" req="$2" dir="$WORK/$1/SAIG-orders"
  rm -rf "$WORK/$1"; mkdir -p "$dir"
  (cd "$ROOT" && git archive HEAD) | tar -x -C "$dir"
  unzip -q python.nupkg 'tools/*' -d "$WORK/$1/py" && mv "$WORK/$1/py/tools" "$dir/runtime" && rm -rf "$WORK/$1/py"
  uv pip install -q --target "$dir/runtime/Lib/site-packages" --python-platform x86_64-pc-windows-msvc \
     --python-version 3.12 --only-binary :all: -r "$req"
  # 首次启动才下载的模型提前放进包里，现场不用联网
  [ -d "$ROOT/models/asr-paraformer-zh" ] && cp -r "$ROOT/models/asr-paraformer-zh" "$dir/models/"
  [ -d "$ROOT/data/models/review-roberta" ] && mkdir -p "$dir/data/models" && cp -r "$ROOT/data/models/review-roberta" "$dir/data/models/"
  cp "$ROOT/tools/WINDOWS-README.txt" "$dir/使用说明.txt"
  if [ "${LITE:-0}" = 1 ]; then  # 轻量版只放 #11–#34：去掉公安题代码、模型和数据集
    rm -rf "$dir"/orders/0[1-9]-* "$dir"/orders/10-* "$dir"/datasets "$dir"/models/yolo* "$dir"/models/density "$dir"/models/clip "$dir"/models/asr-paraformer-zh-small "$dir"/models/SHA256SUMS
  fi
  (cd "$WORK/$1" && sha256sum -b SAIG-orders/runtime/python.exe > /dev/null && rm -f "$OUT/SAIG-orders-Windows-x64-$1.zip" && zip -qr -9 "$OUT/SAIG-orders-Windows-x64-$1.zip" SAIG-orders)
}
build 完整版 "$ROOT/requirements.txt"
grep -vE '^(ultralytics|torch|torchvision)' "$ROOT/requirements.txt" > "$WORK/req-lite.txt"
LITE=1 build 轻量版 "$WORK/req-lite.txt"
rm -rf "$WORK/完整版" "$WORK/轻量版"
cd "$OUT" && sha256sum SAIG-orders-Windows-x64-*.zip > SHA256SUMS.txt && cat SHA256SUMS.txt && ls -la
