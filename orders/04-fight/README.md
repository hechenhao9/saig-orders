# #04 打架斗殴（激烈肢体冲突）识别 · 一页说明

**一句话**：上传一张图片或同一机位的一组连续抓拍，本机离线判断画面里是否有**激烈肢体冲突**，并把拥抱、亲吻、握手、跳舞、孩子打闹、击剑和街头表演这些容易混淆的画面排除在外。连续 2 张超过阈值才提示，提示附带**前后各 5 张抓拍**的证据条，写入复核台账（#10 看板可见），由值班人员人工复核。头部自动打码，不做人脸识别。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录 `start.cmd 04`，浏览器打开 `http://127.0.0.1:8004/` |
| macOS / Linux | `./start.sh 04`（等同 `python run.py 04`） |
| Docker | `docker compose up fight04` |

- 硬件：普通 x86 CPU 即可（实测 4 线程、无 GPU），内存 ≥4 GB。首次安装联网一次，之后完全离线。
- `/health` 查看服务状态；`SAIG_HOST=0.0.0.0` 后同一 Wi-Fi 的手机可访问（页面已适配手机，右上角可切换明暗主题）。
- 数据持久化：每条提示（打码后的抓拍、证据条、可能性、机位、时间）写入本机 SQLite `data/saig.db`，复核记录追加式保存并带 SHA-256 校验链。

## 五分钟演示

1. 点一张“打架”示例图：横幅显示“疑似激烈肢体冲突 92%”，右侧列出打斗、拥抱、跳舞/表演、打闹玩耍、正常活动五种可能和判断依据（截图 1）。
2. 点“拥抱”“跳舞”“表演”“打闹”示例图：不提示，并写明画面最像什么（截图 2）。
3. 点连续抓拍「① 地铁通道：正常→冲突→散开」：时间轴上连续 2 张超过阈值的位置给出一次提示，下方是前 5 张、提示时刻、后 5 张的证据条，并写入复核台账（截图 3）。
4. 点「全部示例跑一遍」或「批量上传」：导师换几十张图一次跑完，自动统计召回和各类误报（截图 4）。
5. 右侧自测结果面板：交叉验证的召回、误报和每一类的明细（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 冲突画面召回 ≥80% | 35 | YOLO11n 找出离得最近的一组人；整幅画面和这组人的局部各用 CLIP 编码，并与五种场景描述比对；加上人数、贴身程度等几何特征，由逻辑回归给出冲突可能性 | 5 折交叉验证 **112/115 = 97.4%**（Simuletic 合成 CCTV 打斗 102/103，SD-Turbo 生成的打架图 10/12） |
| 打闹、拥抱、表演误报 ≤10% | 25 | 训练时专门放入拥抱、亲吻、握手、鼓掌、击剑、剑术表演、侧手翻、空翻、跳舞、孩子打闹作为反例 | 这些难例误报 **1/260 = 0.4%**；全部反例（含 250 张多人照片、80 张行人）1/590 = 0.2% |
| 提示带前后各 5 张抓拍 | 15 | 连续抓拍缓存在内存，提示时取前 5 张、提示时刻、后 5 张拼成带时间轴的证据条；同一事件只提示一次 | pytest 检查张数、冷却和证据条；示例序列见截图 3 |
| 单张图片处理 ≤1 秒 | 15 | YOLO11n + CLIP ViT-B/32 INT8 ONNX | 连续 16 张实测平均 **约 0.13 秒/张**（4 线程 CPU，不含首次加载模型） |
| 说明完整 | 10 | 本页 + 一键启动 + Docker + `/health` | — |

**跨域检验（如实说明）**：训练时完全不放 SD-Turbo 生成图、再给这些图打分，打架图只认出 4/12，正常互动 0/20 误报。说明只用一种来源的图训练时，换一种画风会漏提示；因此最终模型把两种来源都放进训练，上表数字是两种来源一起做交叉验证的结果。导师现场换图时，如果画风差别很大，建议把阈值从 0.5 调到 0.4（交叉验证：召回 114/115，难例误报 1/260）。

阈值曲线（交叉验证）：0.3 → 召回 114/115、难例误报 3/260；0.4 → 114/115、1/260；**0.5（默认）→ 112/115、1/260**；0.7 → 109/115、0/260。复跑：`python orders/04-fight/backend/train_still.py`（明细写入 `eval_results.json`）；自测：`python -m pytest orders/04-fight/tests -q`。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人体检测 YOLO11n、头部定位 YOLO11s-pose | [Ultralytics](https://github.com/ultralytics/ultralytics)（[模型文档](https://docs.ultralytics.com/models/yolo11/)） | AGPL-3.0（本仓库同样以 AGPL-3.0 开源） |
| CLIP ViT-B/32 | [OpenAI CLIP](https://github.com/openai/CLIP)，本仓库 `tools/export_clip.py` 导出为 INT8 ONNX | MIT |
| 冲突分类器 `fight_model.json` | 本仓库 `backend/train_still.py` 训练（逻辑回归，numpy） | 随仓库 AGPL-3.0 |
| 打斗姿态图片（训练 + 示例） | [Simuletic](https://huggingface.co/Simuletic) CCTV Aggressive Poses（合成 CCTV，103 张） | CC BY 4.0 |
| 拥抱、亲吻、握手、鼓掌、击剑、剑术、侧手翻、空翻（训练反例 + 示例，每段视频取中间一帧） | [HMDB51](https://serre-lab.clps.brown.edu/resource/hmdb-a-large-human-motion-database/)（电影和网络视频片段，不是监控） | CC BY 4.0 |
| 打架、拥抱、跳舞、打闹、表演、正常（第二种来源，32 张） | [SD-Turbo](https://huggingface.co/stabilityai/sd-turbo) 本机生成（`tools/gen08_images.py … 04`），**每张右下角标“AI生成”** | Stability AI 非商业研究许可 |
| 多人照片、行人反例 | [COCO val2017](https://cocodataset.org/)、[Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset) | 标注 CC BY 4.0；CC BY-NC 4.0 |

**未使用任何真实监控图片或视频**：RWF-2000 等数据集采自真实监控，按本题要求没有使用。训练好的权重随仓库提供，不重新训练也能运行。

## 红线自查

- 不做人脸识别、不做身份比对、不输出身份信息：只看动作和人群位置，出图和存证前头部自动打码。
- 所有结果只作“辅助提示 · 待人工复核”，系统不定性、不处置；复核在 #10 看板完成并留痕。
- 本机离线运行，图片不上传任何第三方。

## 已知局限

- 本题按要求只处理图片，不看视频里的动作快慢；单张静止画面里“挥拳”和“舞蹈动作”有时确实难分，所以要求连续 2 张都超过阈值才提示。
- 训练用的冲突画面是合成 CCTV 和 AI 生成图，与真实现场的光线、角度有差距（见上面的跨域检验）；上线前应该用现场自拍的模拟画面（当事人同意）批量上传重新统计，并把新图加入训练。
- 人很小（远景）或互相遮挡严重时，容易漏提示。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/04-fight/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/04-fight/backend/app.py`；本题模块 `app.py`、`engine.py`、`make_samples.py`、`train_still.py`；4 个 REST 接口，接口文档 `http://127.0.0.1:8004/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 04` → `http://127.0.0.1:8004/`；Docker：`docker compose up -d fight04` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 04` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/04-fight/tests`（5 个用例） |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `04`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 04`、macOS/Linux `./start.sh 04`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 04`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build fight04`，安全组放行 `8004` 端口后访问 `http://<服务器IP>:8004/`；日志 `docker compose logs -f fight04`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/04-fight/` 共 4 次提交（12-19 05:30 至 12-19 06:37，UTC 时间），完整记录 `git log -- orders/04-fight`。
- **最近提交**：

  - `2e4ef9e` 12-19 06:37　perf(01,04,06,08): 启动预热走完整流程并显示进度，批量逐批出结果
  - `4dc24c6` 12-19 05:33　#04 补 AI 使用与引用声明、后台界面截图、一页说明 PDF；#08 一页说明按最终数字重出；验收索引与演示脚本含全部 34 题
  - `1d06340` 12-19 05:31　docs(04): 技术说明、启动日志；模型与数据来源改为现用数据（不含 RWF-2000）
  - `ac7453d` 12-19 05:30　feat(04): 打架斗殴（激烈肢体冲突）识别——单张判别 + 连续抓拍确认

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 5 个用例；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/04-fight/
├── backend/
│   ├── app.py  # #04 打架斗殴（激烈肢体冲突）识别 — http://127.0.0.1:8004/
│   ├── engine.py  # #04 打架斗殴识别 — engine.
│   ├── make_samples.py  # Build #04 samples/: example stills + demo sequences (samples
│   └── train_still.py  # Train and cross-validate the #04 still-image conflict model 
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （82 个文件）
├── saves/  （运行时生成，不入库）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_04.py  # #04: per-still contract, series logic (2 consecutive, one pr
├── README.md
├── eval_results.json
├── fight_model.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11n（人体检测）/ YOLO11s-pose（头部定位），在本机 CPU 推理，不上传数据
- 本机模型：OpenAI CLIP ViT-B/32（画面与人物互动区域向量）+ 本仓库训练的线性分类器，在本机 CPU 推理，不上传数据

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人体检测（YOLO11n）与头部定位（YOLO11s-pose）
- [OpenAI CLIP ViT-B/32](https://github.com/openai/CLIP)（MIT，本仓库 `tools/export_clip.py` 转 INT8 ONNX）：画面与人物互动区域向量
- [Simuletic](https://huggingface.co/Simuletic) CCTV Aggressive Poses（CC BY 4.0，合成 CCTV）：冲突画面训练与示例
- [HMDB51](https://serre-lab.clps.brown.edu/resource/hmdb-a-large-human-motion-database/)（CC BY 4.0，电影和网络视频，不是监控）：拥抱、亲吻、握手、击剑、翻跟头等难例反例
- [SD-Turbo](https://huggingface.co/stabilityai/sd-turbo)（Stability AI 非商业研究许可）：第二种来源的测试/训练图，每张标“AI生成”
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：多人照片反例
- 未使用 RWF-2000 等真实监控数据
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
