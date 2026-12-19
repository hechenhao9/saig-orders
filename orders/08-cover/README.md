# #08 特殊装束与遮面提示 · 一页说明

**一句话**：老街上汉服、cosplay、拍照造型都是正常游玩，本系统**只关注两种需要人工看一眼的情况**：**全脸遮挡**（头套、全脸面具、整张脸裹住）且在同一机位**持续出现**，以及**携带超大件不明包裹**。提示**默认关闭**，由值班人员在特定时段手动开启（可按星期和时段设置、可设几小时后自动关闭，每次开关留记录）。每条提示带标注图、人员放大图（头部打码）和判断依据，写入复核台账，由 #10 看板人工复核。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录 `start.cmd 08`，浏览器打开 `http://127.0.0.1:8008/` |
| macOS / Linux | `./start.sh 08`（等同 `python run.py 08`） |
| Docker | `docker compose up cover08` |

- 硬件：普通 x86 CPU（实测 4 线程、无 GPU），内存 ≥4 GB。首次安装联网一次，之后完全离线。
- **数据持久化**：开关、时段、自动关闭、开关记录、30 秒内的候选记忆存 SQLite（`data/cover08.db`），重启不丢；确认的提示写入共用台账 `data/saig.db`。
- 页面适配手机，右上角切换明暗主题；`SAIG_PRODUCTION=1` 停用示例图。

## 五分钟演示

1. 打开页面：右侧开关显示“已关闭（默认）”。点一张“全脸遮挡”示例：识别为候选，但横幅写明“提示未开启”，不写台账（截图 1）。
2. 打开开关、设一个时段（如每天 20:00–06:00，可跨夜）并保存，开关记录里出现“值班员 开启提示”（截图 2）。
3. 对同一示例点「连续两帧」：同一机位相隔 5 秒再次出现、衣着颜色相近 → 确认，红框提示并写入复核台账（截图 3）。
4. 点汉服、cosplay、帽子口罩、墨镜、头盔示例：都不提示，并写明“头部最像什么”（截图 4）。
5. 「全部示例跑一遍」：自动统计两类识别率和正常装束误报（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 两类情况都能识别 | 40 | **全脸遮挡**：姿态模型定位头部，中文 CLIP 取头部和全身的图像向量，交给小样本线性探针打分；**超大包裹**：全身和整图向量交给另一个探针打分；页面同时用中文描述说明“看起来像什么”（4 种遮脸、4 种大包裹、19 种正常样子）；**持续**：同一机位 1–30 秒内再次出现且衣着颜色相似度 ≥0.75 才确认 | 留一法（每张图由没见过它的探针判定）：18 张里识别 **15 张 = 83.3%**（全脸遮挡 8/9，超大件包裹 7/9） |
| 汉服、cosplay、帽子口罩不提示（误报 ≤5%） | 30 | 汉服、cosplay、帽子口罩、墨镜、头盔、普通背包、行李箱、普通行人都作为“正常”样本参与探针训练和评测 | 37 张正常装束里误提示 **1 张 = 2.7%**（一张拉行李箱的图）；汉服 0/3、cosplay 0/3、帽子口罩 0/3、墨镜 0/3、头盔 0/5 |
| 开关和时段设置可用 | 20 | 默认关闭；手动开启/关闭记录操作人；按星期 + 时段（可跨夜）生效；开启 N 小时后自动关闭；设置存数据库 | pytest 覆盖默认关闭、重启后保持、跨夜时段、自动关闭、关闭时不写台账 |
| 说明完整 | 10 | 本页 + 技术说明 + 一键启动 + `/health` | — |

连续帧确认：相隔 5 秒的第二帧 16/16 被确认；相隔 45 秒或换了一个人 28/29 仍只是候选。单张平均 0.7 秒、最长 1.0 秒（4 线程 CPU）。只用零样本中文描述时识别 12/18、误报 20/37，所以改用线性探针；样本只有 55 张，数字用留一法给出，不是训练集上的成绩。复跑：`python orders/08-cover/backend/train_probe.py && python orders/08-cover/backend/evaluate.py`（明细写入 `eval_results.json`）；自测：`python -m pytest orders/08-cover/tests -q`。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人体姿态、携带物检测 | [Ultralytics YOLO11s-pose / YOLO11m](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)） | AGPL-3.0（本仓库同样以 AGPL-3.0 开源） |
| 中文图文比对 | [Chinese-CLIP ViT-B/16](https://github.com/OFA-Sys/Chinese-CLIP)（[HF 权重](https://huggingface.co/OFA-Sys/chinese-clip-vit-base-patch16)），`tools/export_cnclip.py` 转 INT8 ONNX | MIT |
| 测试图（两类情况 + 汉服、cosplay、帽子口罩、墨镜、头盔、背包、行李箱） | [SD-Turbo](https://huggingface.co/stabilityai/sd-turbo) 本机生成（`tools/gen08_images.py`），**每张右下角标“AI生成”** | Stability AI 非商业研究许可 |
| 真实照片负样本（戴帽子、墨镜、头盔的人） | [COCO val2017](https://cocodataset.org/) + [COCO-CN](https://github.com/li-xirong/coco-cn) 中文描述挑选 | 标注 CC BY 4.0，图片版权归 Flickr 原作者 |
| 普通行人负样本 | [Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（合成 CCTV） | CC BY-NC 4.0 |
| 两个线性探针 | 本仓库 `backend/train_probe.py` 用样例图在中文 CLIP 向量上训练（岭回归，numpy），权重在 `cover_model.json` | 随仓库 AGPL-3.0 |

未使用任何真实监控图片。

## 红线自查

- 不做人脸识别、不做身份比对：只判断“头部是否被整体遮挡”，不提取人脸特征；所有展示、存档的图片头部均打码；输出里没有身份信息。
- 所有结果只作“辅助提示 · 待人工复核”；单帧只算候选，确认后也只进复核台账，不自动处置。
- 对外表述不使用“奇装异服”等带评判的词；正常游玩装束明确列为不提示。

## 已知局限

- 探针只用了 55 张样例（18 张正样本），换成差别很大的现场图片时可能漏提示或误提示；页面支持批量上传新图片重新统计，把新图加入 `samples/manifest.json` 后重跑 `train_probe.py` 即可更新。
- 测试图以 AI 生成图为主，真实现场的光线、角度、遮挡会更复杂；上线前应用自拍道具图（本人同意）批量上传重新统计。
- 戴全盔的骑手、医护防护面罩等合理的全脸遮挡也可能被判为候选，因此必须连续出现才确认，并由人工判断。
- “超大包裹”按画面中相对人体的大小判断，远处的小人或俯拍角度会影响判断。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/08-cover/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/08-cover/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`make_samples.py`、`probe.py`、`train_probe.py`；7 个 REST 接口，接口文档 `http://127.0.0.1:8008/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 08` → `http://127.0.0.1:8008/`；Docker：`docker compose up -d cover08` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 08` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/08-cover/tests`（7 个用例）；`python orders/08-cover/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `08`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 08`、macOS/Linux `./start.sh 08`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 08`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build cover08`，安全组放行 `8008` 端口后访问 `http://<服务器IP>:8008/`；日志 `docker compose logs -f cover08`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/08-cover/` 共 5 次提交（12-19 05:27 至 12-19 06:37，UTC 时间），完整记录 `git log -- orders/08-cover`。
- **最近提交**：

  - `2e4ef9e` 12-19 06:37　perf(01,04,06,08): 启动预热走完整流程并显示进度，批量逐批出结果
  - `158fd0d` 12-19 06:09　fix: 数据库并发、迟到的 AI 结果不覆盖用户输入、慢调用不挡主流程
  - `4dc24c6` 12-19 05:33　#04 补 AI 使用与引用声明、后台界面截图、一页说明 PDF；#08 一页说明按最终数字重出；验收索引与演示脚本含全部 34 题
  - `150e9dd` 12-19 05:29　#08 补技术说明、AI 使用与引用声明、启动日志、后台界面截图、一页说明 PDF；验收索引重出
  - `207b48c` 12-19 05:27　feat(08): 特殊装束与遮面提示——全脸遮挡/超大件包裹两类提示

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 7 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/08-cover/
├── backend/
│   ├── app.py  # #08 特殊装束与遮面提示 — http://127.0.0.1:8008/
│   ├── engine.py  # #08 特殊装束与遮面提示 — engine.
│   ├── evaluate.py  # #08 self-test on samples/manifest.json: leave-one-out.
│   ├── make_samples.py  # Build #08 samples/manifest.json.
│   ├── probe.py  # Few-shot linear probe on Chinese-CLIP features for #08 (ridg
│   └── train_probe.py  # Train the #08 linear probes on samples/manifest.json and wri
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （57 个文件）
├── saves/  （运行时生成，不入库）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_08.py  # #08: default-off switch, periods across midnight, two-frame 
├── README.md
├── cover_model.json
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11s-pose / YOLO11m（人体姿态与携带物检测），在本机 CPU 推理，不上传数据
- 本机模型：Chinese-CLIP ViT-B/16（中文图文比对，INT8 ONNX）+ 本仓库训练的两个线性探针（`cover_model.json`），在本机 CPU 推理，不上传数据
- 本机模型：Stability AI SD-Turbo（只用于生成带 AI 生成标识的测试图，日常运行不需要），在本机 CPU 推理，不上传数据

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人体姿态（头部位置）与携带物检测
- [Chinese-CLIP ViT-B/16](https://github.com/OFA-Sys/Chinese-CLIP)（OFA-Sys，MIT；[HF 权重](https://huggingface.co/OFA-Sys/chinese-clip-vit-base-patch16)）：中文图文向量，转 INT8 ONNX（`tools/export_cnclip.py`）
- [SD-Turbo](https://huggingface.co/stabilityai/sd-turbo)（Stability AI 非商业研究许可）：生成测试图，每张标“AI生成”
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：戴帽子/墨镜/头盔的真实照片（负样本）
- [Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（CC BY-NC 4.0，合成 CCTV）：普通行人负样本
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Yang A. et al. Chinese CLIP: Contrastive Vision-Language Pretraining in Chinese. arXiv:2211.01335, 2022.
2. Sauer A. et al. Adversarial Diffusion Distillation. 2023（SD-Turbo）.
3. GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
