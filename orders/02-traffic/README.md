# #02 车流统计与机动车、非机动车穿行 · 一页说明

**一句话**：给一张图片（或接入摄像头、RTSP、视频、抓拍文件夹），本机离线认出机动车、非机动车、行人三类并计数；在画面上画多块禁行区 / 步行区，车辆驶入时提示；连续画面里还能测出非机动车车速，发现“高速穿过人群”。不识别人脸和车牌，所有提示由值班人员复核。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录的 `start.cmd 02`，浏览器打开 `http://127.0.0.1:8002/` |
| macOS / Linux | `./start.sh 02` |
| Docker | `docker build -t saig . && docker run -p 8002:8002 saig 02` |

- 普通 CPU 即可（实测 4 线程 x86 CPU，无 GPU）。首次安装联网一次，之后完全离线，不调用云端接口。
- `/health` 查看服务和模型 SHA256 校验；`SAIG_PRODUCTION=1` 停用演示图片；`SAIG_HOST=0.0.0.0` 后手机同一 Wi-Fi 可看。

## 五分钟演示

1. 点任意一张 COCO 街景：三类数量、每个框（红 = 机动车、蓝 = 非机动车、绿 = 行人、灰 = 骑车的人），下方直接列出“标注 / 识别”数量供现场核对（截图 1）。
2. 点最后一张合成示意图：自带禁行区，区域内的轿车和摩托车被标红提示；再画一块步行区，步行区只对机动车提示（截图 2）。
3. 填机位名“步行街东口”点保存，清空后从下拉框载入，多块区域、比例尺、阈值全部还原。每个机位一套（截图 3）。
4. 点「示例①：轿车驶入禁行区」：13 张、每张间隔 5 秒。轿车第 1 次出现在区域里只标框，连续第 2 张才确认，确认一次写入复核台账（附截图），值班员点“确认 / 误报 / 已处置”，台账导出 CSV（截图 4）。
5. 点「示例②：自行车高速穿过人群」：每秒 4 张。第 4 张（0.75 秒）测出约 25 km/h（真值 25）、周边 3 人，提示一次；另一辆 8 km/h 慢骑的不提示（截图 5）。

导师现场换图：「上传图片」任选；或「批量上传多张」按文件名当作连续画面分析。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 三类识别准确率 ≥85% | 30 | YOLO11m（COCO 预训练）映射为三类；骑车的人单独标出，不算行人违规 | COCO val2017 **60 张盲测**（未参与调参、未用于抠图），按 IoU≥0.5 且类别正确计：中大目标准确率 **87.3%**，召回 82.6%，框对上后类别判对 **100%**；含远处极小目标的全部口径：机动车 86.4%、非机动车 84.8%、行人 77.3% |
| 禁行区驶入召回 ≥80%，误报每小时 ≤3 | 30 | 用车辆接地点（底边中点）判定入区，并内缩 8 像素防贴边误报；连续 2 张确认；同一辆车只提示一次 | **1 小时模拟回放**（每 10 秒一张、共 360 张，行人走动、远处道路正常车流、11 次驶入）：召回 **90.9%（10/11，漏 1 次轿车）**，误报 **0 次 / 小时** |
| 区域界面可画可存 | 15 | 画布逐点画禁行区 / 步行区，可画多块、改名、改类型、删除；按机位保存为 JSON，可多机位切换 | 见截图 2、3；pytest 覆盖保存 / 读取 |
| 单张图片 ≤1 秒 | 15 | 固定输入尺寸，启动时预热 | 60 张实测平均 **361 毫秒**，最长 **438 毫秒** |
| 说明完整 | 10 | 本页 + 一键启动 + Docker + /health + 模型校验 | — |

复跑：`python tools/get_eval_data.py` 下载 COCO val 分片，再 `python orders/02-traffic/backend/evaluate.py`，明细写入 `eval_results.json`。自测：`python -m pytest orders/02-traffic/tests -q`（10 项）。

## 高速穿行是怎么判断的

单张图看不出速度，所以接入连续画面后：每类目标分别跟踪（行人不会“继承”自行车的轨迹），用接地点位移 × 比例尺（米/像素）÷ 两次实际看到的时间差得到车速；**连续两段都超过阈值（默认 15 km/h）**、且 4 米内有 ≥3 个行人才提示，同一辆车只提示一次。比例尺在现场量一次：斑马线等已知长度 ÷ 像素数。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 目标检测 | Ultralytics YOLO11m 官方权重 | AGPL-3.0（本仓库代码同样以 AGPL-3.0 开源） |
| 示例与盲测图片 | COCO val2017 | CC BY 4.0 等（COCO Terms of Use） |
| 序列与回放 | COCO val2017 抠图贴到程序绘制的街景，画面带“合成示意” | 同 COCO |

未使用任何真实监控图片。

## 红线自查

- 只输出类别、框和置信度，不做人脸识别、不识别车牌；pytest 检查输出字段。
- 所有结果只作提示：界面标“辅助提示 · 待人工复核”，系统不自动处置，台账记录复核决定。
- 本地离线：分析全部在本机完成，图片不上传任何第三方接口。

## 已知局限

- 远处极小目标（面积 <32×32 像素）召回只有约 54%，禁行区应画在画面中近处；高位摄像头建议拉近焦距。
- 车速依赖比例尺标定，透视强烈的画面远近比例不同，误差会变大。
- 模拟回放是用公开图片拼贴的合成画面，真实路口上线前应在现场录像上再标定一次阈值。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/02-traffic/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/02-traffic/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`make_samples.py`、`replay.py`；6 个 REST 接口，接口文档 `http://127.0.0.1:8002/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 02` → `http://127.0.0.1:8002/`；Docker：`docker compose up -d traffic02` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 02` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/02-traffic/tests`（10 个用例）；`python orders/02-traffic/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `02`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 02`、macOS/Linux `./start.sh 02`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 02`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build traffic02`，安全组放行 `8002` 端口后访问 `http://<服务器IP>:8002/`；日志 `docker compose logs -f traffic02`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/02-traffic/` 共 10 次提交（12-18 15:07 至 12-19 04:46，UTC 时间），完整记录 `git log -- orders/02-traffic`。
- **最近提交**：

  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `9154aa1` 12-19 04:32　公安题：启动钩子改用 router.on_startup（日志无弃用警告）；主题按钮统一用 theme.js（Alt+T，与其他题共用记忆）；#10 深色样式；
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker
  - `79b1602` 12-19 04:08　#06 管制刀具类物品识别：手部窗口 + CLIP + 分类器，交叉验证召回 88.9%、长条物误报 2.7%、单张 0.68 秒；全站明暗主题切换与手机端适配

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 10 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/02-traffic/
├── backend/
│   ├── app.py  # #02 车流统计与机动车、非机动车穿行 — local web app (http://127.0.0.1:8002/)
│   ├── engine.py  # #02 车流统计与机动车、非机动车穿行识别.
│   ├── evaluate.py  # Self-test for #02 on public COCO val2017 street images. Writ
│   ├── make_samples.py  # Build #02 demo samples.
│   └── replay.py  # Synthetic replays with known ground truth, built from COCO v
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （39 个文件）
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_02.py  # Acceptance self-checks for #02 (run: python -m pytest orders
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11m（车辆、非机动车、行人检测），在本机 CPU 推理，不上传数据

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：机动车、非机动车、行人检测（YOLO11m）
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：示例、盲测与合成回放
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
