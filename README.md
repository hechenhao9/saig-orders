# SAIG 比赛 34 单 · 可运行交付

每单一个目录 `orders/<题号>-<短名>/`，里面有可运行程序、一页说明（README.md）、5 张关键截图（screenshots/）和自测（tests/、evaluate.py）。

## 快速开始

- Windows：双击 `start.cmd`（默认 #01），或在命令行 `start.cmd 01`
- macOS / Linux：`./start.sh 01`
- Docker：`docker build -t saig . && docker run -p 8001:8001 saig 01`

首次会建虚拟环境并安装依赖（需联网一次），之后离线运行。普通 CPU 即可。

## 进度

| 题号 | 题目 | 状态 | 一页说明 | 关键数字 |
|---|---|---|---|---|
| 01 | 大客流风险识别与预警 | 可交付 | [README](orders/01-crowd/README.md) | ShanghaiTech B 留出盲测误差 7.4%，单张 ≤0.53 秒（CPU） |
| 02 | 车流统计与机动车、非机动车穿行 | 可交付 | [README](orders/02-traffic/README.md) | 中大目标三类准确率 87.3%，1 小时回放禁行区召回 90.9%、误报 0，单张 0.36 秒（CPU） |
| 03 | 晕倒、跌倒识别 | 可交付 | [README](orders/03-fall/README.md) | 盲测倒地召回 98.3%（178/181），坐蹲弯腰难例误报 0/76，倒地 10 秒提示 |
| 04–34 | — | 进行中 | — | — |

## 目录

```
common/saig/     公安题共用：检测、密度回归、区域与过线、热力图、摄像头/RTSP/视频接入、SQLite 提示台账
orders/          每单一个目录
models/          模型文件（SHA256SUMS 校验）
datasets/        公开数据集（COCO128；ShanghaiTech 由 tools/get_eval_data.py 下载到本机，不分发）
tools/           模型导出、数据下载、截图脚本
data/            运行时生成：提示台账 saig.db 和截图（不入库）
```

## 共同原则

- 公安题：只用公开数据集、AI 生成或拼贴的合成图片，不用真实监控图片；不做人脸识别和身份比对；所有结果只作提示，人工复核；本地离线运行。
- 每单 README 逐条对照验收标准给出实测数字和复跑方法。

许可：代码 AGPL-3.0（与所用 Ultralytics YOLO 一致）；各模型和数据的许可见各单 README。
