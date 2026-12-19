# #01 大客流风险识别与预警 · 一页说明

**一句话**：给一张图片（或接入摄像头、视频、抓拍文件夹），本机离线数出划定区域里有多少人、算出每平方米多少人，按蓝 / 黄 / 橙 / 红四级给出提示，并预测未来 10 分钟的人数。全程不做人脸识别，所有结果只是提示，由值班人员复核。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录的 `start.cmd`（默认启动 #01），浏览器自动打开 `http://127.0.0.1:8001/` |
| macOS / Linux | `./start.sh 01` |
| Docker | `docker build -t saig . && docker run -p 8001:8001 saig 01` |

- 硬件：普通 CPU 即可（实测 4 线程 x86 CPU，无 GPU），内存 ≥ 4 GB。Python 3.10–3.13。
- 首次安装需联网一次装依赖；之后完全离线运行，不调用任何云端接口。
- 启动时会核对模型文件的 SHA256（`models/SHA256SUMS`），`/health` 可查看服务和模型状态。
- 生产模式：设环境变量 `SAIG_PRODUCTION=1`，演示图片全部停用，只处理真实上传或接入的画面。
- 手机同一 Wi-Fi 查看：设 `SAIG_HOST=0.0.0.0` 再启动，手机打开 `http://电脑IP:8001/`。

## 五分钟演示

1. 点示例图里标注 1068 人的那张（高密度），场景类型选「高密度」：系统约 1018 人，右侧「现场核对」输入 1068，误差 4.7%，耗时约 0.5 秒（截图 1）。
2. 点标注 235 人的街面图，「画监测区域」圈出广场，填区域面积：区域人数、人/㎡ 和热力图随之变化；整幅 218 人，误差 7.1%（截图 2）。
3. 阈值切到「按人数」，填 40 / 80 / 150：同一张图从蓝色变为红色。阈值必须递增，填错会提示，改动自动保存（截图 3）。
4. 点「运行示例序列」：24 张图逐张分析，显示进出人数、未来 10 分钟预测值和 95% 区间，以及距黄 / 橙 / 红还有几分钟（截图 4）。
5. 「接入真实画面」填视频文件、`rtsp://` 地址或 `0`（USB 摄像头）：实时出数，等级升高时自动写入台账并附截图，值班员点「确认 / 误报 / 已处置」，台账可导出 CSV（截图 5）。

导师现场换图：点「上传图片」选任意图片，在「现场核对」输入真实人数，当场显示误差。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 人数统计误差 ≤10% | 30 | 人少时用 YOLO11s 逐人检测；人挤人时用 DM-Count 密度回归（街面用 SHB 权重，高密度用 SHA 与 QNRF 融合）。场景类型可按摄像头设定，也可自动判断 | 各 30 张、调参时没看过的公开图片：ShanghaiTech B 平均误差 **7.4%**（21/30 张 ≤10%）；ShanghaiTech A（几百到上千人）**13.2%**，中位 9.6%；COCO 日常照片中位误差 0%，平均每张差 0.8 人（剔除 1 张看台人群未标注的错标图） |
| 四级预警触发正确、阈值可配置 | 25 | 按人/㎡ 或按人数两种方式；阈值在界面改，自动校验递增并保存，可存成多个方案 | pytest 覆盖每个阈值边界（0.49 / 0.5 / 0.99 / 1.0 …）全部通过 |
| 单张图片处理 ≤1 秒 | 20 | 密度模型 INT8 量化（ONNX Runtime），输入固定尺寸，启动时预热 | 固定场景：均值 0.14–0.50 秒，最大 0.53 秒；自动模式最大 0.99 秒 |
| 热力图和看板一眼看懂 | 15 | 顶部大号等级横幅 + 区域人数 / 密度 / 耗时；热力图按区域着色、可调透明度；趋势曲线带阈值线 | 见截图 1–4 |
| 部署说明完整 | 10 | 本页 + 一键启动 + Docker + /health + 模型校验 | — |

完整明细（每张图的真值、预测、误差、耗时）在 `eval_results.json`，复跑：`python tools/get_eval_data.py` 下载公开测试集，再 `python orders/01-crowd/evaluate.py`。自测：`python -m pytest orders/01-crowd/tests -q`（21 项）。

## 进出人数和趋势是怎么算的

- **进出人数**：对每张图的人脚点做跟踪，过出入口线时判定方向；离线 12 像素内来回晃动不重复计数，折返会记一进一出。人挤人时被遮挡的人会少计，适合通道式出入口。
- **10 分钟趋势**：取最近 5 分钟的人数做最小二乘直线外推，给 95% 预测区间；人数在上升时给出到达各级阈值的分钟数。少于 4 张或跨度不到 1 分钟时不做预测，界面明确提示。这是统计外推，不是深度预测模型。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人体检测 | Ultralytics YOLO11s 官方权重 | AGPL-3.0（本仓库代码同样以 AGPL-3.0 开源） |
| 密度回归 | DM-Count（Wang et al., NeurIPS 2020）官方权重，ShanghaiTech A/B、UCF-QNRF 训练；本仓库转为 INT8 ONNX（`tools/export_density.py`） | MIT |
| 示例照片 | COCO 2017（COCO128 子集） | CC BY 4.0 |
| 盲测与高密度示例 | ShanghaiTech Part A/B 测试集，经 `tools/get_eval_data.py` 下载到本机 | 学术数据集，仓库不分发 |
| 示例序列 | 用 COCO128 人物裁切拼贴到程序绘制的街景，画面带「合成示意」 | 同 COCO |

未使用任何真实监控图片。

## 红线自查

- 不做人脸识别、不做身份比对、不输出任何身份信息：只用“人”这一类的检测框和密度图；热力图做了大范围模糊，不会定位到单个人；pytest 检查输出里没有身份类字段。
- 所有结果只作提示：界面处处标“辅助提示 · 待人工复核”，系统不自动处置，台账记录复核人的决定。
- 本地离线：分析全部在本机完成，图片不上传任何第三方接口。

## 已知局限

- 自动模式在少数高密度俯拍图上会判成“街面”，误差变大（ShanghaiTech A 自动模式平均 17.3%）；摄像头位置固定，建议按摄像头设一次场景类型。
- 区域面积需要现场量一次，人/㎡ 的准确度取决于这个标定。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 | 原生 HTML + CSS + JS，1 个页面（`orders/01-crowd/static/`：index.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/01-crowd/app.py`；本题模块 `app.py`、`engine.py`；6 个 REST 接口，接口文档 `http://127.0.0.1:8001/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 01` → `http://127.0.0.1:8001/`；Docker：`docker compose up -d crowd01` |
| 测试 | `python -m pytest orders/01-crowd/tests`（14 个用例）；`python orders/01-crowd/evaluate.py` 按验收标准自测 |

### 模型、数据与引用

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人体检测
- [DM-Count](https://github.com/cvlab-stonybrook/DM-Count)（Wang et al., NeurIPS 2020，MIT）：密度回归，转 INT8 ONNX（`tools/export_density.py`）
- [ShanghaiTech Part A/B](https://huggingface.co/datasets/KTAEHWA/shanghaitech-crowd-counting)：盲测，学术数据集，只下载到本机不分发
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：示例与合成序列
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
