# #07 人与物图片轨迹溯源（跨摄像头）· 一页说明

**一句话**：把 4 个（可增减）摄像头的抓拍图导入本机图库，在任意一张图上**点选一个人或一件物品**（行李箱、双肩包、手提包、自行车、电动车、雨伞），系统只按**衣着、背包、颜色等外观**（不用人脸，人头区域先涂掉）在所有机位里找出它出现过的图片，**按时间串成轨迹画在街区平面图上**。值班人员可逐个确认 ✓ 或排除 ✗，确认结果会参与再次检索；轨迹可导出（CSV + 轨迹图 + 每站截图）或推送到 #10 看板复核。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录 `start.cmd 07`，浏览器打开 `http://127.0.0.1:8007/` |
| macOS / Linux | `./start.sh 07`（等同 `python run.py 07`） |
| Docker | `docker compose up trace07` |

- 硬件：普通 x86 CPU（实测 4 线程、无 GPU），内存 ≥4 GB。首次安装联网一次，之后完全离线。
- 首次打开点「载入样例图库（4 机位）」，或按机位把图片拖进页面（时间取 EXIF，没有就按“起始时间 + 间隔”）。
- **数据持久化**：图库、目标外观向量、机位位置存 SQLite（`data/trace07/index.db`），图片去掉 EXIF 后另存，重启不丢。
- 4 个机位（A1 地铁B口闸机、A2 换乘通道、A3 商场中庭、A4 步行街北口）的位置是自设的，按住 Alt 可在平面图上拖动调整并保存；导入时写新机位名就会新增机位。
- 页面适配手机，右上角切换明暗主题；`SAIG_PRODUCTION=1` 停用示例图库。

## 五分钟演示

1. 选机位 A1，点一张抓拍图，图上每个人和物品都有可点的框（截图 1）。
2. 点一个人：右侧列出 A2–A4 每个机位最像的 3 个候选和相似度，平面图上按时间画出 A1→…→A4 的路线和时刻（截图 2）。
3. 对候选点 ✓ / ✗，确认的会合并成新的外观再搜一遍，排除的不再出现（截图 3）。
4. 点一个行李箱或电动车，同样溯源（物品用 CLIP 外观 + 颜色直方图）（截图 4）。
5. 「导出轨迹」得到 ZIP（轨迹.csv、轨迹图.png、每站截图，人头已打码）；手机上也能看（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 4 个摄像头的抓拍图中找回目标图片 ≥80% | 35 | YOLO11m 检出人和物；人用优图 ReID 外观向量（头部 16% 区域先涂灰），物用 CLIP 向量 0.6 + HSV 颜色直方图 0.4；每个机位取最像的 3 个 | 演示图库端到端（4 个机位、60 人按路线行走 + 干扰图，共 240 张，走真实导入流程）：每个机位最像的 3 个里含目标 **180/180 = 100%** |
| 轨迹时间顺序正确、画在平面图上 | 25 | 命中按时间排序，同一机位 60 秒内的连续命中合并为一站；平面图 SVG 上按顺序连线并标时刻 | 60 人的轨迹时间顺序全部正确（60/60） |
| 检索一次 ≤1 分钟 | 15 | 导入时一次性算好外观向量，检索只做矩阵运算 | 检索一次平均不到 1 毫秒（240 张图库，矩阵运算）；导入每张约 0.9 秒（4 线程 CPU） |
| 只用外观特征，未用人脸 | 15 | 人头区域在提特征前涂灰、在所有展示和导出的图片上打码；系统没有人脸模型 | pytest 检查展示图与原图在头部不同 |
| 说明完整 | 10 | 本页 + 技术说明 + 一键启动 + `/health` | — |

复跑：`python orders/07-trace/backend/evaluate.py`（明细写入 `eval_results.json`）；自测：`python -m pytest orders/07-trace/tests -q`。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人和物检测 | [Ultralytics YOLO11m](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)） | AGPL-3.0（本仓库同样以 AGPL-3.0 开源） |
| 行人外观向量 | [优图 ReID 基线](https://github.com/opencv/opencv_zoo/tree/main/models/person_reid_youtureid)（OpenCV Zoo），FP32 权重转 FP16 ONNX（`tools/export_reid.py`，输出与原模型余弦 0.999998），许可证见 `models/reid/LICENSE-youtu-reid.txt` | Apache-2.0 |
| 物品外观向量 | [OpenAI CLIP ViT-B/32](https://github.com/openai/CLIP)，`tools/export_clip.py` 转 INT8 ONNX | MIT |
| 示例图库与评测 | [Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（合成 CCTV，200 人多视角） | CC BY-NC 4.0 |

Market-1501 等真实校园监控数据集按本题“不得使用真实监控图片”的要求**没有使用**。下载评测数据：`python tools/get_eval_data.py ped1k`。

## 红线自查

- 不做人脸识别、不做身份比对：只比对衣着和物品外观；头部在提取特征前就被涂掉，展示和导出的图片头部打码；输出里没有任何身份信息。
- 所有结果只作“辅助提示 · 待人工复核”：候选需人工 ✓/✗，轨迹推送到 #10 看板复核留痕。
- 本地离线，图片不上传。

## 已知局限

- 同款的包、行李箱之间外观很接近，物品溯源建议把相似度阈值调到 0.8 左右，并逐张人工确认。
- 同款同色衣服（如校服、工装）的人会排在前面，需要人工 ✗ 排除；确认 1–2 张正确图片后再搜会明显变准。
- 背对 / 正对镜头差别大、或被遮挡一半以上时相似度会下降，可把每机位候选数调到 5。
- 合成图库与真实现场仍有差距；现场换图时按机位导入导师的图片即可。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/07-trace/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/07-trace/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`make_samples.py`、`store.py`；13 个 REST 接口，接口文档 `http://127.0.0.1:8007/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 07` → `http://127.0.0.1:8007/`；Docker：`docker compose up -d trace07` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 07` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/07-trace/tests`（4 个用例）；`python orders/07-trace/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `07`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 07`、macOS/Linux `./start.sh 07`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 07`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build trace07`，安全组放行 `8007` 端口后访问 `http://<服务器IP>:8007/`；日志 `docker compose logs -f trace07`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/07-trace/` 共 6 次提交（12-19 04:08 至 12-19 05:28，UTC 时间），完整记录 `git log -- orders/07-trace`。
- **最近提交**：

  - `02b509a` 12-19 05:28　接口文档页 /docs 离线可用（自带 Swagger UI，Apache-2.0）；每题补后台界面截图 screenshots/6_后台接口文档.png（to
  - `be30f71` 12-19 05:15　技术说明：#04 #07 #08 #09 对应 compose 服务名
  - `973cb3d` 12-19 05:14　#07 #09 补技术说明、AI 使用与引用声明、启动日志、一页说明 PDF；验收索引与演示脚本重出
  - `7cbc2b2` 12-19 05:13　feat(07): 人与物跨摄像头轨迹溯源——ReID 外观检索 + 平面图轨迹
  - `515becb` 12-19 05:09　feat(09): 一句话查抓拍图片——中文 CLIP + 衣着/包/车辆条件检索
  - `79b1602` 12-19 04:08　#06 管制刀具类物品识别：手部窗口 + CLIP + 分类器，交叉验证召回 88.9%、长条物误报 2.7%、单张 0.68 秒；全站明暗主题切换与手机端适配

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 4 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/07-trace/
├── backend/
│   ├── app.py  # #07 人与物跨摄像头轨迹溯源 — http://127.0.0.1:8007/
│   ├── engine.py  # #07 人与物跨摄像头轨迹溯源 — engine.
│   ├── evaluate.py  # #07 self-test.
│   ├── make_samples.py  # Build the 4-camera demo gallery from Pedestrian-1K (Simuleti
│   └── store.py  # #07 local index: snapshots per camera, detected targets with
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （241 个文件）
├── saves/  （0 个文件）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_07.py  # #07: trajectory ordering, appearance-only similarity, store 
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11m（人和物检测），在本机 CPU 推理，不上传数据
- 本机模型：优图 ReID 基线（OpenCV Zoo，行人外观向量，FP16 ONNX），在本机 CPU 推理，不上传数据
- 本机模型：OpenAI CLIP ViT-B/32（物品外观向量，INT8 ONNX），在本机 CPU 推理，不上传数据

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人和物（行李箱、背包、电动车等）检测
- [优图 ReID 基线](https://github.com/opencv/opencv_zoo/tree/main/models/person_reid_youtureid)（OpenCV Zoo，Apache-2.0）：只用衣着外观，人头区域先涂掉
- [OpenAI CLIP ViT-B/32](https://github.com/openai/CLIP)（MIT，本仓库 `tools/export_clip.py` 转 INT8 ONNX）：物品外观向量
- [Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（CC BY-NC 4.0，合成 CCTV）：演示图库与端到端评测
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Radford A. et al. Learning Transferable Visual Models From Natural Language Supervision. ICML 2021（CLIP）.
2. OpenCV Zoo. Person ReID (Youtu ReID Baseline). https://github.com/opencv/opencv_zoo

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
