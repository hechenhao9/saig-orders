# #25 AIGC 作品标识和版权自查工具 · 一页说明

**一句话**：把图片拖进网页，本机离线识别有没有显式 AI 标识，并逐条对照 GB 45438-2025 检查是否规范；读出文件里的隐式标识（PNG / JPEG / WebP / PDF，含 C2PA）；一键写入显式和隐式双标识并当场读回核对；每件作品登记素材来源和许可，自动判断能不能发布，登记表可导出 Excel。不去除、不覆盖任何人的标识。


**视频也能查、能补标识**：拖入 MP4 / MOV / WebM / MKV，抽起始画面、第 1 秒、1/4、中间、3/4、末尾 6 帧做 OCR，按 GB 45438 要求判断起始画面有没有显著提示、是否全程显示，并读视频元数据里的 AIGC 隐式标识（以及 C2PA 内容凭证）。「加标识」对视频会在右下角全程叠加「AI生成」（字高 ≥ 短边 5%，音频原样保留），把 7 个键写进元数据，处理完重新识别、读回比对。带他人隐式标识的视频同样拒绝处理。ffmpeg 用 imageio-ffmpeg 自带的，不用另装（自测 `test_video_inspect_and_mark`）。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 仓库根目录 `start.cmd 25`，浏览器打开 `http://127.0.0.1:8025/` |
| macOS / Linux | `./start.sh 25` |
| 命令行 | `python orders/25-aigc-check/backend/cli.py inspect 文件夹 --csv 报告.csv`；`cli.py mark 原图 成品`；`cli.py read 文件` |

- 文字识别用 RapidOCR（ONNX 模型随 pip 包安装），Windows、macOS、Linux 结果一致，不联网、不上传。耗时（4 核云主机实测，60 张测试图）：有标识的图平均约 0.5 秒；没有标识的图要把四角、上下边和整图 7 个区域都看完，平均约 0.8 秒，最长 1.5 秒。笔记本同时开着别的程序时会慢几倍。同一个文件（按内容 SHA-256）再次检查不重复识别，直接取上次结果，页面会注明。
- 运行数据（上传的图、成品、登记表数据库）在 `orders/25-aigc-check/saves/`，不入库。

## 五分钟演示

1. 「批量自查」点「一键检查自带 40 张测试图」，或把导师给的图片一次拖进来：每张给出显式标识「有 / 疑似 / 无」、识别到的文字和位置、隐式标识和生成方，以及结论。本批结果可导出 CSV 报告（截图 1）。
2. 往下看规范核对：有的图标识写的是「AI作图」，缺「生成 / 合成」字样；有的字高只有最短边的 3.9%，不到 5%。这些都标成「有标识但不规范」。只有隐式标识、画面上没字的图也能单独认出来（截图 2）。
3. 对一张没加标识的图点「加标识」，填 AI 工具，点「写入显式 + 隐式标识，并读回校验」：右下角按 5% 字高加上「AI生成」，红框是重新识别的位置。写入的 7 个字段与读回的完全一致，可下载成品（截图 3）。
4. 红线演示：对一张别人用 Stable Diffusion 生成、带生成参数的图点「加标识」，工具拒绝处理，因为重新保存会丢掉别人的信息，原文件不动（截图 4）。
5. 「作品登记表」：点「登记」会自动带入文件名、SHA-256 和标识状态，再补上素材来源、许可和权利人。系统自动判断「可以发布」或「需整改：缺隐式标识 / 素材来源待补」，可导出 Excel 和 CSV（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 导师现场给 20 张图，判断正确 ≥18 张 | 40 | 先扫四个角、上下边，再扫整图，小区域放大后识别；规则覆盖「AI生成 / 合成 / 辅助生成」「人工智能生成」「AIGC」、国内外生成平台角标和英文标识；街名、署名、「生成日期」「AIRPORT」等干扰字不算；只有孤零零的「AI」两个字母时判「疑似」，交给人看 | **自带 40 张：40/40**（20 正 20 负，误报 0）；**对手 37chengshan 自带的 20 张测试图：20/20**（其 README 自报 19/20）；平均 0.7 秒 / 张，最长 1.5 秒（4 核云主机；初筛用较小的检测尺度，读到标识后按原尺度重读再量字高，60 张的结论与全程原尺度逐项一致） |
| 元数据写入后可读回 | 25 | 按 GB 45438-2025 附录 E 写 `AIGC` 字段，7 个键齐全。首次写入时传播方等于生成方，字段值转成标准要求的 ASCII 字符。每个文件只保留一个隐式标识（第 6.1 条）：PNG 用 iTXt，JPEG / WebP 用 XMP，PDF 用文档信息 | PNG / JPEG / WebP / PDF 写入后读回逐字段一致（pytest）；网页每次写入后自动重新读回并显示「与写入一致」 |
| 登记表可导出 | 20 | SQLite 登记表 17 列：编号、作品、文件、SHA-256、是否 AI、AI 工具、素材来源类型和说明、许可、权利人、显式 / 隐式标识、生成方、内容编号、结论、备注、时间 | 导出 Excel（表头着色、冻结首行）和 CSV（带 BOM，Excel 直接打开不乱码）；pytest 核对导出内容 |
| 说明完整 | 15 | 本页 + 一键启动 + 命令行 + 自带测试集 + 自测 | — |

复跑：`python orders/25-aigc-check/backend/evaluate.py`（两套测试图，明细写入 `eval_results.json`）；`python -m pytest orders/25-aigc-check/tests -q`（24 项）；测试图可用 `make_testset.py` 重新生成。

## 显式标识怎样算「规范」（GB 45438-2025 第 5.2 条）

逐条核对四点：① 含「人工智能」或「AI」；② 含「生成」或「合成」；③ 位于图片的边或角；④ 文字高度不低于画面最短边的 5%。只写「AIGC」或平台名的，算「有标识但不规范」。字高按识别框估算，留了 20% 余量。

## 红线自查：工具不得用于去除他人标识

- 没有任何删除标识的功能，网页和命令行都没有。命令行传 `--strip`、`remove` 之类的参数，直接拒绝并返回退出码 42（pytest 验证）。
- 原图已有合规的显式标识时，不再重复添加，也不遮盖原标识。
- 文件里已有别人的 GB 45438 隐式标识时，生成方的名称、内容编号和预留字段原样保留，只更新传播方（pytest 验证）。
- 文件带有 C2PA 内容凭证、生成参数等我们无法原样保留的信息时，重新保存会丢失这些信息，所以拒绝处理，原文件不动（网页和命令行都一样；pytest 验证了网页接口）。

## 基于谁改进

基于 [37chengshan/saig-25-aigc-label-checker](https://github.com/37chengshan/saig-25-aigc-label-checker)（MIT，许可全文见 `LICENSE-37chengshan-MIT.txt`）改进，沿用了它的元数据读写代码和标识文字匹配规则，测试也用了它自带的 20 张图。主要改动：

- 文字识别从 macOS 专用的 Apple Vision 改为跨平台的 RapidOCR，Windows 上开箱即用。原版在非 Mac 电脑上要另装 tesseract，否则识别不到文字。
- 隐式标识改得更贴合标准原文：字段值只用 ASCII，传播方首次写入时等于生成方，每个文件只留一个标识。新增 PDF 读写和 C2PA 识别。
- 新增按国标四条逐项核对显式标识是否规范、「疑似」分级、批量自查报告、遇到他人信息时拒绝处理，以及 40 张自带测试集。

## 测试数据与许可

- `testset/own40/`：底图来自 COCO128 公开照片（COCO 图片许可为 CC BY 4.0），只作测试，不作为作品发布。标识文字由 `make_testset.py` 程序加上，真值见 `manifest.json`。
- `testset/external_37chengshan/`：来自 37chengshan 仓库的测试图，MIT 许可，原样保留。

## 已知局限

- 只识别文字类显式标识。纯图形角标（没有文字的 logo）会判成「无」或「疑似」，需要人看。
- 艺术字、竖排或严重变形的文字可能漏识别。这类图片会标成「疑似」或「无」，并列出识别到的全部文字，方便人工复核。
- 隐式标识只认 GB 45438 的 `AIGC` 字段、C2PA 和常见生成参数，不校验 C2PA 签名是否有效。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/25-aigc-check/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/25-aigc-check/backend/app.py`；本题模块 `app.py`、`cli.py`、`engine.py`、`evaluate.py`、`make_testset.py`、`registry.py`、`video.py`；13 个 REST 接口，接口文档 `http://127.0.0.1:8025/docs` |
| 数据库 | SQLite：`saves/registry.db`（作品登记表）、`saves/checks.db`（自查记录） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/25-aigc-check/backend/app.py`；用途：看图合规复核；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 25` → `http://127.0.0.1:8025/`；Docker：`docker compose up -d aigc25` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 25` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/25-aigc-check/tests`（13 个用例）；`python orders/25-aigc-check/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `25`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 25`、macOS/Linux `./start.sh 25`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 25`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build aigc25`，安全组放行 `8025` 端口后访问 `http://<服务器IP>:8025/`；日志 `docker compose logs -f aigc25`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`saves/registry.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/25-aigc-check/` 共 15 次提交（12-18 23:29 至 12-19 05:28，UTC 时间），完整记录 `git log -- orders/25-aigc-check`。
- **最近提交**：

  - `02b509a` 12-19 05:28　接口文档页 /docs 离线可用（自带 Swagger UI，Apache-2.0）；每题补后台界面截图 screenshots/6_后台接口文档.png（to
  - `be30f71` 12-19 05:15　技术说明：#04 #07 #08 #09 对应 compose 服务名
  - `973cb3d` 12-19 05:14　#07 #09 补技术说明、AI 使用与引用声明、启动日志、一页说明 PDF；验收索引与演示脚本重出
  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 13 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/25-aigc-check/
├── backend/
│   ├── app.py  # #25 AIGC 作品标识和版权自查工具 — 本机网页 http://127.0.0.1:8025/
│   ├── cli.py  # #25 命令行：批量自查 / 加标识 / 读隐式标识，方便其他程序调用。
│   ├── engine.py  # #25 AIGC 标识自查引擎：显式标识检测（跨平台离线 OCR）+ 隐式标识读写（common/moyi/aigc.p
│   ├── evaluate.py  # #25 显式标识识别自测：python orders/25-aigc-check/backend/evaluate.py
│   ├── make_testset.py  # 生成 #25 自测图片集（40 张，带真值）：python orders/25-aigc-check/backend/m
│   ├── registry.py  # 作品登记表（SQLite）：每件作品的素材来源、许可、AI 工具、显式/隐式标识状态；可导出 CSV / Excel。
│   └── video.py  # 视频 AIGC 标识自查与补加（GB 45438-2025 第 5 章视频要求）。
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── saves/  （10 个文件）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_25.py
├── testset/  （62 个文件）
├── LICENSE-37chengshan-MIT.txt
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：RapidOCR（PP-OCR 系列 ONNX 模型，显式标识文字识别），在本机 CPU 推理，不上传数据
- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：看图合规复核；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 基于 [37chengshan/saig-25-aigc-label-checker](https://github.com/37chengshan/saig-25-aigc-label-checker)（MIT，许可全文 `LICENSE-37chengshan-MIT.txt`）改进
- [RapidOCR](https://github.com/RapidAI/RapidOCR)（Apache-2.0）：跨平台离线文字识别
- [GB 45438-2025](https://openstd.samr.gov.cn/)：显式、隐式标识核对依据
- [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)（BSD）：视频抽帧
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：自带测试集底图
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》.
2. 《人工智能生成合成内容标识办法》（国家网信办等四部门，2025）.
3. C2PA Technical Specification（Coalition for Content Provenance and Authenticity）.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
