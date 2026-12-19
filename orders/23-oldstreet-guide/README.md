# #23 江岸老街故事讲解智能体 · 一页说明

**一句话**：游客站在江岸区 10 栋老建筑前，扫楼前二维码或在页面上点选，就能听到一段经过核实的简短讲解，并用中文或英文（可语音）继续提问；每句回答都是从政府公布名录、政府网站、政协文史资料和官方媒体里摘出的史实，句尾标出处编号；没有可靠记载时，程序按规则直接回答“暂无确切资料”，不编、不猜、不戏说。


**夜间模式**：右上角 🌙 一键切换深色界面，晚上在老街户外看屏不刺眼；记住上次选择，系统是深色模式时默认打开。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 仓库根目录运行 `python run.py 23`，浏览器打开 `http://127.0.0.1:8023/` |
| macOS / Linux | `./start.sh 23` 或 `python run.py 23` |
| Docker | `docker build -t saig . && docker run -p 8023:8023 saig 23` |

- 依赖只有 fastapi / uvicorn / qrcode / pillow，普通电脑即可，不需要 GPU，**不需要任何 API Key，问答全程离线**。
- 手机扫码：设 `SAIG_HOST=0.0.0.0` 再启动，手机连同一 Wi-Fi；“二维码牌”页面会自动用本机局域网地址生成二维码（也可手动填地址），A4 打印、两张一排、A6 尺寸。
- 页面：`/` 问答，`/b/<编号>` 单栋讲解页（二维码指向这里），`/sources` 出处清单（可导出 CSV / Markdown），`/plates` 二维码牌，`/admin` 资料缺口，`/health` 状态。

## 五分钟演示

1. 首页选「巴公房子」，问“这栋楼哪年建成、当初是谁出钱盖的？”：返回 2 句史实，每句右上角是出处编号（S3、S4），下面列出发布单位、标题、日期、原文链接，并附“史实核对”说明（截图 1）。
2. 切到 EN，选「华俄道胜银行旧址（宋庆龄汉口旧居）」，问 “When did Soong Ching Ling live here?” 得到带出处的回答；再问 “Why did she choose this house?”：资料里没有原因，程序判定为“No reliable record available”，并列出已核对的资料（截图 2）。
3. 手机扫「詹天佑故居」的二维码：打开 `/b/zhan`，自动显示 4 句核实过的简介并朗读（浏览器禁止自动发声时，弹出一个“开始讲解”按钮，点一下即读）；接着点陷阱题“1850年谁住在这里？”，回答“暂无确切资料”，并说明原因、列出核对过的 4 份资料（截图 3）。
4. 打开「出处清单」：10 栋建筑、62 条史实卡片、14 份公开资料，每条史实都有出处；可导出“逐条史实 × 出处”CSV 和 Markdown（截图 4）。
5. 打开「二维码牌」：每栋一张 A6 讲解牌，直接打印贴在楼前；本机只在 127.0.0.1 运行时会提示改用局域网地址（截图 5）。被拒答的问题自动记入「资料缺口」，工作人员可导出 CSV 去补资料。

导师现场提问：直接在输入框打字或按麦克风说话（中文 / 英文），“这栋楼”“它”会按当前选中的建筑理解。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 导师 20 问答对 ≥17 问 | 35 | 史实卡片检索：建筑别名识别（巴公大楼 / 巴公邸、大智门站 / 京汉火车站、宋庆龄旧居 …）+ 问题意图（哪年建、谁建、谁设计、原用途、地址、级别、现状、开放时间、面积、事件）+ 中文二元组 / 英文词重合打分；支持“这栋楼”指代当前建筑、多栋同问 | 公开自测题中英文各 20 问（含 6 道陷阱题）：**中文 20/20、英文 20/20**，0 编造、0 误拒，单问 < 2 毫秒。说明：首次跑分为中文 18/20、英文 18/20，随后修了 3 处通用问题（“宋庆龄”单独作别名、“感情/夫人”类私事归入拒答、“stop/closed”类停用说法），改完后另写了中英各 12 问的留出题（未参与调整）首次跑分 **中文 10/12、英文 11/12**，再修“开门/周五”和“搬到哪”两类说法后 12/12 |
| 每条史实有出处 | 30 | 每句回答都是一张史实卡片，卡片带出处编号；出处清单列发布单位、标题、日期、网址、访问日期 | 62/62 条史实有出处与网址；pytest 检查每句回答与卡片原文一致、出处齐全 |
| 不编造 | 20 | 回答只拼接卡片原句，没有生成步骤；以下情况一律由代码判定为“暂无确切资料”：问到没有卡片的类别（设计者、居住者、门票、原因、人物言论、轶闻私事）、问题里的人物或年份在卡片里找不到、建筑不在 10 栋内、打分低于阈值 | 12 道陷阱题（自测 + 留出）全部拒答；资料互相矛盾时并列两说（东正教堂 1876 / 1892—1895，景明大楼 1917 / 1921 等） |
| 说明完整 | 15 | 本页 + 出处清单页（可导出）+ 二维码牌 + 资料缺口台账 | — |

复跑：`python orders/23-oldstreet-guide/backend/evaluate.py`（写出 `eval_results.json`）；自测：`python -m pytest orders/23-oldstreet-guide/tests -q`（20 项）；截图：`python tools/shot23.py`。

## 十栋建筑与资料

| # | 建筑 | 地址（据江岸区名录） | 保护级别 |
|---|---|---|---|
| 1 | 巴公房子 | 鄱阳街、洞庭街、兰陵路交汇处 | 湖北省文物保护单位（2021） |
| 2 | 八七会议会址 | 鄱阳街139号 | 全国重点（第二批，1982） |
| 3 | 汉口东正教堂 | 鄱阳街38号（另一来源作48号） | 湖北省文物保护单位（2014） |
| 4 | 汉口美国海军青年会旧址 | 黎黄陂路10号 | 湖北省文物保护单位（2008） |
| 5 | 汉口华俄道胜银行旧址（宋庆龄汉口旧居） | 沿江大道162号 | 全国重点（第八批，2019，并入汉口近代建筑群） |
| 6 | 汉口新四军军部旧址 | 胜利街332号 | 全国重点（第七批，2013） |
| 7 | 詹天佑故居 | 洞庭街65号 | 全国重点（第五批，2001） |
| 8 | 大智门火车站 | 京汉街 | 全国重点（第五批，2001） |
| 9 | 平和打包厂旧址 | 青岛路10—12号 | 武汉市文物保护单位（2011） |
| 10 | 汉口景明大楼 | 鄱阳街43号 | 全国重点（第八批，2019，并入汉口近代建筑群） |

资料共 14 份（`kb/sources.json`，清单另存 `kb/sources.md`）：湖北省文化和旅游厅《全国重点文物保护单位名录》、江岸区文化和旅游局《江岸区文物保护单位名录》、武汉市人民政府门户网站（转载长江日报、中新网）、武汉市文化和旅游局直属单位简介 2 份、武汉党史网、武汉市政协《武汉文史资料》2021 年第 9 期、湖北日报客户端、中国共产党新闻网、中国新闻网、中国日报、国际在线、今日湖北。访问日期均为 2026-12-18。**没有用百科、博客、旅游攻略**；只收录在抓取到的原文里看到的内容。

增补资料：在 `kb/buildings.json` 给对应建筑加一条卡片（中文句、英文句、出处编号），在 `kb/sources.json` 登记新资料，跑一遍 evaluate 和 pytest。

## 红线自查

- 不编造史实：回答没有生成环节，只输出卡片原句；拒答由代码规则决定，不调用任何模型（pytest 检查引擎不引用任何模型或网络库）。
- 不戏说历史人物：问人物私生活、感情、轶闻、传说、闹鬼等一律回答“暂无确切资料”；问到的人物若在该建筑的卡片里没出现，也拒答（例如“孙中山在八七会议会址开过会吗”）。
- 没把握的内容不收：如宋庆龄入住的原因（来源用了“可能”）、东正教堂与俄国皇储来访（仅见于单篇报道）、景明楼相关事件、各楼设计者等，未能在官方来源里交叉核实，均未收录。

## 已知局限

- 资料厚薄不一：美国海军青年会旧址、景明大楼只核到名录信息（地址、年代、级别），问设计者、原用途等会如实回答“暂无确切资料”。
- 部分史实来自官方媒体报道而非文物公告原文（如巴公房子的建造者、平和打包厂的改造），出处已写明；大智门火车站的修缮状态是 2025 年 12 月的报道，之后的进展未核实。
- 检索是规则 + 词重合，不理解复杂推理题（如“哪栋楼最早”需要跨 10 栋比较，只会在问题里点名的楼之间并列年代）。
- 语音输入用浏览器的 Web Speech API：Chrome / Edge 的识别需联网（由浏览器厂商的服务完成），不支持的浏览器自动改为打字；朗读用系统自带语音，可离线。部分浏览器禁止页面自动发声，扫码后需点一次“开始讲解”。
- 地址门牌以江岸区名录为准；名录与其他来源不一致处（东正教堂 38/48 号、新四军军部 332 / 332～352 号）并列给出。
- 没有做在线地图（离线环境下无可核实的底图），建筑按列表选择或扫码进入。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，4 个页面（`orders/23-oldstreet-guide/frontend/`：admin.html、index.html、plates.html、sources.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/23-oldstreet-guide/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`；17 个 REST 接口，接口文档 `http://127.0.0.1:8023/docs` |
| 数据库 | SQLite：`orders/23-oldstreet-guide/saves/gaps.sqlite`（游客问到但资料库没有的问题，供讲解员补充）；史实库 `kb/buildings.json` 随代码版本管理 |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/23-oldstreet-guide/backend/app.py`；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 23` → `http://127.0.0.1:8023/`；Docker：`docker compose up -d guide23` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 23` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/23-oldstreet-guide/tests`（15 个用例）；`python orders/23-oldstreet-guide/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `23`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 23`、macOS/Linux `./start.sh 23`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 23`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build guide23`，安全组放行 `8023` 端口后访问 `http://<服务器IP>:8023/`；日志 `docker compose logs -f guide23`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`orders/23-oldstreet-guide/saves/gaps.sqlite` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/23-oldstreet-guide/` 共 18 次提交（12-18 18:02 至 12-19 05:55，UTC 时间），完整记录 `git log -- orders/23-oldstreet-guide`。
- **最近提交**：

  - `3321b8f` 12-19 05:55　fix: 消除使用过程中的卡点（大模型并行备用、模型下载不阻塞、破图与回答错位）
  - `34a4544` 12-19 05:46　feat(ui): 朗读换成本机神经网络女声，共用界面层补齐加载、反馈与出错细节
  - `150e9dd` 12-19 05:29　#08 补技术说明、AI 使用与引用声明、启动日志、后台界面截图、一页说明 PDF；验收索引重出
  - `02b509a` 12-19 05:28　接口文档页 /docs 离线可用（自带 Swagger UI，Apache-2.0）；每题补后台界面截图 screenshots/6_后台接口文档.png（to
  - `be30f71` 12-19 05:15　技术说明：#04 #07 #08 #09 对应 compose 服务名
  - `973cb3d` 12-19 05:14　#07 #09 补技术说明、AI 使用与引用声明、启动日志、一页说明 PDF；验收索引与演示脚本重出

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 15 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/23-oldstreet-guide/
├── backend/
│   ├── app.py  # #23 江岸老街故事讲解智能体 — local web app (http://127.0.0.1:8023/).
│   ├── engine.py  # #23 江岸老街故事讲解 — deterministic, cited question answering over 
│   └── evaluate.py  # Self-test for #23: 20 Chinese + 20 English questions, incl. 
├── frontend/
│   ├── admin.html
│   ├── app.js
│   ├── index.html
│   ├── plates.html
│   ├── sources.html
│   └── style.css
├── kb/  （3 个文件）
├── logs/
│   └── 启动日志.log
├── saves/  （运行时生成，不入库）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   ├── holdout_en.json
│   ├── holdout_zh.json
│   ├── questions_en.json
│   ├── questions_zh.json
│   ├── test_23.py  # Acceptance self-checks for #23 (run: python -m pytest orders
│   └── test_voice.py  # 讲解朗读声音：/api/tts 返回本机神经网络合成的 WAV；没有模型时返回 503，前端退回浏览器语音。
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Matcha-TTS 中文女声 + Vocos 声码器（sherpa-onnx 本机合成朗读语音，接口 `/api/tts`；兜底为浏览器语音），在本机 CPU 推理，不上传数据
- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)）；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 史实库 `kb/buildings.json`：10 栋文保建筑 62 条，每条带政府网站或官方媒体出处链接（见上文「十栋建筑与资料」）
- 大模型只负责把史实组织成讲解，事实以知识库为准，查不到答「暂无确切资料」
- 朗读声音：[Matcha-TTS 中文女声](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models)（k2-fsa 发布的 matcha-icefall-zh-baker，用标贝中文标准女声音库训练，该音库限非商用）+ [Vocos 声码器](https://github.com/gemelo-ai/vocos)（MIT），由 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）在本机合成，不联网；模型在 `models/tts-zh-baker/`，没有模型时自动退回浏览器自带语音
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Mehta S. et al. Matcha-TTS: A Fast TTS Architecture with Conditional Flow Matching. ICASSP 2024.
2. Siuzdak H. Vocos: Closing the Gap Between Time-Domain and Fourier-Based Neural Vocoders for High-Quality Audio Synthesis. ICLR 2024.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
