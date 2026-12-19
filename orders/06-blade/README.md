# #06 管制刀具类物品识别 · 一页说明

**一句话**：上传或批量导入图片，本机离线找出**手中握着或露出的长刀**，同时把雨伞、球棒、球拍、自拍杆、长面包、扇子、手机、瓶子等长条物排除在外。每条提示带**置信度、局部放大图和判断依据**，写入复核台账（#10 看板可见），由值班人员人工复核。画面中的头部自动打码，不做人脸识别。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录 `start.cmd 06`，浏览器打开 `http://127.0.0.1:8006/` |
| macOS / Linux | `./start.sh 06`（等同 `python run.py 06`） |
| Docker | `docker build -t saig . && docker run -p 8006:8006 saig 06` |

- 硬件：普通 x86 CPU 即可（实测 4 线程、无 GPU），内存 ≥4 GB。首次安装联网一次，之后完全离线。
- `/health` 查看服务和模型文件校验；`SAIG_PRODUCTION=1` 停用示例图；`SAIG_HOST=0.0.0.0` 后同一 Wi-Fi 的手机可访问（页面已适配手机，右上角可切换明暗主题）。
- 数据持久化：每条命中提示（标注图、放大图、置信度、机位、时间）写入本机 SQLite `data/saig.db`，复核记录追加式保存并带 SHA-256 校验链。

## 五分钟演示

1. 点第一张示例图：手持刀具被红框标出，横幅显示“疑似手持刀具 91%”，右侧是局部放大图、置信度条和判断依据，并写入复核台账（截图 1）。
2. 点一张**手持雨伞**的图：最可疑处给出黄框和较低概率，说明“最像收拢的雨伞”，不提示（截图 2）。
3. 点**球棒 / 球拍 / 滑雪板**等图：同样不提示，并写明最像什么（截图 3）。
4. 点「全部示例跑一遍」或「批量上传」：导师换几十张图一次跑完，自动统计召回和误报，每行带放大图（截图 4）。
5. 拖动阈值滑块看召回和误报的取舍；右侧是自测结果面板（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 道具刀具露出时召回 ≥80% | 35 | 姿态模型找手腕，在每只手边截两种尺度的窗口；检测器低阈值框出的刀形物也作为候选；CLIP 编码 + 零样本描述比对 + 逻辑回归 | 5 折交叉验证 **88/99 = 88.9%**（按图计，必须是刀所在的手部窗口超过阈值才算召回） |
| 常见长条物误报 ≤5% | 30 | 分类器训练时专门加入雨伞、球棒、球拍、手机、瓶子、热狗、牙刷、滑雪板等负样本；零样本描述包括自拍杆、长面包、折扇、钢尺 | 交叉验证 **7/258 = 2.7%**；另取**未参与训练**的 Pedestrian-1K 手持雨伞 40 张 + 手机 20 张：**0/60** |
| 提示带置信度和放大图 | 15 | 横幅、置信度条、局部放大图、判断依据（“最像什么、刀具相似度多少”） | 每次分析都返回；pytest 检查字段 |
| 单张图片处理 ≤1 秒 | 10 | 姿态 YOLO11s-pose + YOLO11m 刀具框（960 输入）+ CLIP INT8 ONNX | 30 张实测平均 **683 毫秒**，最长 726 毫秒（不含首次加载模型） |
| 说明完整 | 10 | 本页 + 一键启动 + Docker + `/health` | — |

阈值曲线（交叉验证）：0.4 → 召回 95/99、误报 16/258；0.5 → 94/99、10/258；**0.6（默认）→ 88/99、7/258**；0.7 → 75/99、1/258。复跑：`python orders/06-blade/backend/evaluate.py`（明细写入 `eval_results.json`）；自测：`python -m pytest orders/06-blade/tests -q`。

## 技术说明（前后端）

- **后端**：FastAPI（`app.py`），接口 `/api/manifest`、`/api/analyze`（单张）、`/api/batch`（批量），命中结果经 `common/saig/db.py` 写入 SQLite 台账。
- **识别引擎**（`engine.py`）：① YOLO11s-pose 找人和手腕，沿小臂方向外推截取手部窗口；② YOLO11m 以 0.05 低阈值找 knife/scissors 框；③ 每个窗口用 CLIP ViT-B/32（INT8 ONNX）编码，与 10 类描述做零样本比对；④ 逻辑回归（`blade_model.json`，`train.py` 训练）输出刀具概率，取最高窗口；⑤ 头部像素化后再出图。
- **前端**：原生 HTML/JS（`static/index.html`），共用样式 `common/static/saig.css`、明暗主题 `theme.js`、首次打开引导 `guide.js`。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人体姿态 YOLO11s-pose、检测 YOLO11m | [Ultralytics](https://github.com/ultralytics/ultralytics)（[模型文档](https://docs.ultralytics.com/models/yolo11/)） | AGPL-3.0（本仓库同样以 AGPL-3.0 开源） |
| CLIP ViT-B/32 | [OpenAI CLIP](https://github.com/openai/CLIP)，本仓库 `tools/export_clip.py` 导出为 INT8 ONNX | MIT |
| 刀具图片（训练 + 评测 + 示例） | [Simuletic CCTV Knife Detection](https://huggingface.co/datasets/Simuletic/cctv-knife-detection-dataset)（合成 CCTV） | CC BY 4.0 |
| 手持雨伞（训练负样本，本地评测） | [Simuletic Rifles vs Umbrellas](https://huggingface.co/datasets/Simuletic/CCTV_Weapon_Detection_Rifles_vs_Umbrellas) | CC BY-NC 4.0 |
| 长条物负样本、示例 | [COCO val2017](https://cocodataset.org/)（[HF 镜像](https://huggingface.co/datasets/detection-datasets/coco)） | 标注 CC BY 4.0，图片版权归 Flickr 原作者 |
| 未参与训练的雨伞/手机测试、示例 | [Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset) | CC BY-NC 4.0 |

下载评测数据：`python tools/get_eval_data.py knife coco ped1k`。未使用任何真实监控图片。

## 红线自查

- 不做人脸识别、不做身份比对、不输出身份信息：只分析手部窗口，出图前头部自动打码（pytest 检查打码确实改变了头部像素）。
- 所有结果只作“辅助提示 · 待人工复核”，系统不定性、不处置；复核在 #10 看板完成并留痕。

## 已知局限

- 训练和评测图片以合成 CCTV 为主，真实现场的光照、角度会不同；上线前应在本地自拍道具图上重新校阈值（批量上传可直接统计）。
- 刀被身体完全挡住、或人手不可见时不会提示；收拢的长柄雨伞仍是最主要的误报来源（7/82）。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/06-blade/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/06-blade/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`make_samples.py`、`train.py`；3 个 REST 接口，接口文档 `http://127.0.0.1:8006/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 06` → `http://127.0.0.1:8006/`；Docker：`docker compose up -d blade06` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 06` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/06-blade/tests`（5 个用例）；`python orders/06-blade/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `06`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 06`、macOS/Linux `./start.sh 06`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 06`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build blade06`，安全组放行 `8006` 端口后访问 `http://<服务器IP>:8006/`；日志 `docker compose logs -f blade06`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/06-blade/` 共 8 次提交（12-19 04:08 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/06-blade`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `9154aa1` 12-19 04:32　公安题：启动钩子改用 router.on_startup（日志无弃用警告）；主题按钮统一用 theme.js（Alt+T，与其他题共用记忆）；#10 深色样式；
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 5 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/06-blade/
├── backend/
│   ├── app.py  # #06 管制刀具类物品识别 — http://127.0.0.1:8006/
│   ├── engine.py  # #06 管制刀具类物品识别 — engine.
│   ├── evaluate.py  # #06 self-test (python orders/06-blade/backend/evaluate.py).
│   ├── make_samples.py  # Build #06 demo samples (samples/images + manifest.json) from
│   └── train.py  # Train the #06 hand-window blade model and cache every evalua
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （29 个文件）
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_06.py  # #06: model file, feature layout, analyze output contract, he
├── README.md
├── blade_model.json
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11s-pose / YOLO11m，在本机 CPU 推理，不上传数据
- 本机模型：OpenAI CLIP ViT-B/32 + 本仓库训练的线性分类器（`blade_model.json`），在本机 CPU 推理，不上传数据

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人体姿态与检测
- [OpenAI CLIP ViT-B/32](https://github.com/openai/CLIP)（MIT，本仓库 `tools/export_clip.py` 转 INT8 ONNX）
- [Simuletic CCTV Knife Detection](https://huggingface.co/datasets/Simuletic/cctv-knife-detection-dataset)（CC BY 4.0）等，见上文「模型、数据和许可」
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Radford A. et al. Learning Transferable Visual Models From Natural Language Supervision. ICML 2021（CLIP）.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
