# #03 晕倒、跌倒识别 · 一页说明

**一句话**：接入摄像头、视频或抓拍文件夹（也可上传单张图片），本机离线判断画面里每个人是不是倒在地上；倒地状态持续满 5 / 10 / 15 秒（可选）才提示，下蹲、系鞋带、坐长椅都不提示。每条提示带截图（头部自动打码）、时间、机位、位置和已倒地秒数，可一键导出证据包。不做人脸识别，所有提示由值班人员复核。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录的 `start.cmd 03`，浏览器打开 `http://127.0.0.1:8003/` |
| macOS / Linux | `./start.sh 03` |
| Docker | `docker build -t saig . && docker run -p 8003:8003 saig 03` |

- 普通 CPU 即可（实测 4 线程 x86 CPU，无 GPU）。首次安装联网一次，之后完全离线，不调用云端接口。
- `/health` 查看服务和模型 SHA256 校验；`SAIG_PRODUCTION=1` 停用演示图片；`SAIG_HOST=0.0.0.0` 后手机同一 Wi-Fi 可看。

## 五分钟演示

1. 点第一张示例（合成 CCTV 画面）：红框“倒地 98%”，下方写明依据：外观最像“躺/倒地”、躯干倾斜约 66°；头部已打码（截图 1）。
2. 点下蹲、弯腰的难例（COCO 公开图片）：判为“蹲/跪”，倒地可能只有 14%，不提示（截图 2）；坐着的人同样不提示（截图 3）。
3. 点「运行示例」：30 秒合成画面，路人第 6 秒倒地，旁边有人下蹲 7 秒，长椅上一直有人坐。倒地第 16 秒（满 10 秒）发出一次提示，写入复核台账，附打码截图和证据包 ZIP（截图 4）。
4. 拖动时间轴到第 10 秒：倒地已 4 秒、尚未提示，下蹲的人只标绿框（截图 5）。把“持续多久才提示”改成 5 秒或 15 秒再运行，提示时间相应变成第 11 秒或第 21 秒。
5. 「接入实时画面」填 `0`（USB 摄像头）、`rtsp://…` 或视频文件，现场躺下即可看到计时；值班员点“确认 / 误报 / 已处置”，台账导出 CSV。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 倒地召回 ≥85% | 35 | YOLO11s-pose 找人和 17 个关键点；每人裁图算 CLIP 外观向量，再加躯干倾角、臀踝高差等姿态特征，用逻辑回归判断是否躺在地上 | **盲测 181 人召回 98.3%（178/181）**：DeZan 跌倒数据集验证集 67/70，Simuletic 合成 CCTV 111/111；两者都没参与训练 |
| 蹲、坐等误报 ≤10% | 25 | 训练时加入人工标注的坐 / 蹲 / 弯腰难例；单张之外还要求持续满设定秒数 | 盲测坐 / 走 32 人误报 **0**；COCO 坐、蹲、弯腰、运动难例 76 人（5 折交叉验证）误报 **0%**（不加难例训练时为 7/76）；坐或走 25 秒的 19 段画面误提示 **0** |
| 倒地到提示 ≤15 秒 | 15 | 持续时间可选 5 / 10 / 15 秒，满了立即提示，一次倒地只提示一次 | 30 段倒地画面全部提示，默认 10 秒档**最长 10 秒**；单张平均 183 毫秒、最长 304 毫秒，不拖慢计时 |
| 提示含截图、时间、位置 | 15 | 台账记录时间、机位、区域名和画面位置、已倒地秒数和判断依据；截图头部自动打码；证据包 ZIP 含截图、提示卡和原始记录 | pytest 检查台账字段和证据包内容 |
| 说明完整 | 10 | 本页 + 一键启动 + Docker + /health + 模型校验 | — |

复跑：`python tools/get_eval_data.py fall` 下载公开数据，`python orders/03-fall/backend/train.py --rebuild` 重新训练，`python orders/03-fall/backend/evaluate.py` 出数字，明细在 `eval_results.json`。自测：`python -m pytest orders/03-fall/tests -q`（7 项）。

## 怎么判断“倒地”

- **单张**：人体检测框 + 关键点算出躯干倾角、头与臀、臀与脚的高差；CLIP 看外观像“躺 / 坐 / 蹲 / 站”中的哪一种；两类信息合成一个“倒地可能”。阈值默认 0.4，可调。
- **连续画面**：同一个人倒地可能持续高于阈值并满设定秒数才提示；中途站起来超过 2.5 秒就重新计时。下蹲系鞋带、拍照半蹲通常几秒就起身，因此不会提示。
- 每条提示写清依据（外观像什么、躯干倾斜多少度），方便值班员复核。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人体检测和关键点 | Ultralytics YOLO11s-pose 官方权重 | AGPL-3.0（本仓库代码同样以 AGPL-3.0 开源） |
| 外观向量 | OpenAI CLIP ViT-B/32，本仓库转为 INT8 ONNX（`tools/export_clip.py`） | MIT |
| 训练和盲测 | DeZan/fall-detection（跌倒 / 坐 / 走）；Simuletic CCTV 跌倒合成样本 111 张 | MIT；CC BY 4.0 |
| 难例 | COCO val2017 中 76 个坐、蹲、弯腰、运动的人，人工标注（`datasets/fall_hardneg/`） | CC BY 4.0 |
| 演示序列 | 上述图片的人物裁切贴到程序绘制的街景，画面标“合成示意” | 同上 |

未使用任何真实监控图片。

## 红线自查

- 只判断人体姿态，不做人脸识别、不比对身份；截图和证据包里所有人的头部自动打码；pytest 检查打码和输出字段。
- 所有结果只作提示：界面标“辅助提示 · 待人工复核”，台账记录复核决定。
- 本地离线：分析全部在本机完成。

## 已知局限

- 盲测里漏掉的 3 人是只拍到局部身体、或和别人重叠的倒地者；被车辆、柜台大面积遮挡时可能漏报。
- 躺在长椅或草坪上休息的人也会被当作“倒地”计时，可以画监测区域把长椅、草坪排除在外，或调长持续时间。
- 公开数据里没有真实监控视频，连续画面的时延是在合成序列上测的；上线前应在现场录像上复核一次阈值。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/03-fall/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/03-fall/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`make_samples.py`、`posture.py`、`train.py`；7 个 REST 接口，接口文档 `http://127.0.0.1:8003/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 03` → `http://127.0.0.1:8003/`；Docker：`docker compose up -d fall03` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 03` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/03-fall/tests`（7 个用例）；`python orders/03-fall/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `03`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 03`、macOS/Linux `./start.sh 03`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 03`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build fall03`，安全组放行 `8003` 端口后访问 `http://<服务器IP>:8003/`；日志 `docker compose logs -f fall03`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/03-fall/` 共 12 次提交（12-18 18:08 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/03-fall`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `9154aa1` 12-19 04:32　公安题：启动钩子改用 router.on_startup（日志无弃用警告）；主题按钮统一用 theme.js（Alt+T，与其他题共用记忆）；#10 深色样式；
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 7 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/03-fall/
├── backend/
│   ├── app.py  # #03 晕倒、跌倒识别 — local web app (http://127.0.0.1:8003/).
│   ├── engine.py  # #03 晕倒、跌倒识别 — engine.
│   ├── evaluate.py  # #03 evaluation (python orders/03-fall/backend/evaluate.py; d
│   ├── make_samples.py  # Build #03 demo samples.
│   ├── posture.py  # Posture features from 17 COCO keypoints + box, and a small l
│   └── train.py  # Train the lying-vs-not model on the public DeZan fall datase
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （42 个文件）
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_03.py  # Acceptance self-checks for #03 (run: python -m pytest orders
├── README.md
├── eval_results.json
├── fall_model.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11s-pose（人体关键点），在本机 CPU 推理，不上传数据
- 本机模型：OpenAI CLIP ViT-B/32（外观向量，INT8 ONNX）+ 本仓库训练的线性分类头，在本机 CPU 推理，不上传数据

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人体检测与关键点（YOLO11s-pose）
- [OpenAI CLIP ViT-B/32](https://github.com/openai/CLIP)（MIT，本仓库 `tools/export_clip.py` 转 INT8 ONNX）：外观向量
- [DeZan/fall-detection](https://huggingface.co/datasets/DeZan/fall-detection)（MIT）、[Simuletic CCTV 跌倒合成样本](https://huggingface.co/datasets/Simuletic/CCTV_Incident_Dataset_Fall_Lying_Down_Detection)（CC BY 4.0）：训练与盲测
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：坐、蹲、弯腰难例
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Radford A. et al. Learning Transferable Visual Models From Natural Language Supervision. ICML 2021（CLIP）.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
