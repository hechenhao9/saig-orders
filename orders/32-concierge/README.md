# #32 巴公房子中英文住客助手 · 一页说明

**一句话**：住在巴公房子的外宾和选手，用中文或英文问入住、早餐、设施、周边、交通和这栋楼的历史，助手用提问的语言作答，史实逐句标出处；答不准或涉及房价房态、退款投诉、报修、身体不适时直接转人工；“联系前台”按钮一直在，前台在 `/desk` 工作台接单、回复、办结，住客端实时看到“已送达 → 前台已接单 → 已处理”。全程离线可用，不收集证件信息。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows | 双击 `start.cmd 32`，打开 `http://127.0.0.1:8032/` |
| macOS / Linux | `./start.sh 32` 或 `python run.py 32` |

- 住客页 `/`，前台工作台 `/desk`（演示 PIN `2468`，虚构；用环境变量 `CONCIERGE_PIN` 改），自测页 `/selftest`。
- 手机同一 Wi-Fi：设 `SAIG_HOST=0.0.0.0` 再启动。工作台右侧有两个二维码（前台 / 住客），按本机局域网 IP 生成，手机扫码即可打开。
- 可选大模型（只润色措辞，事实和数字不变，失败自动回落）：`SAIG_LLM_BASE_URL`、`SAIG_LLM_API_KEY`、`SAIG_LLM_MODEL`。页面右上角显示“离线引擎”或“大模型：模型名”。
- 工单和对话存在 `data/32/concierge.db`（SQLite），重启后仍在。

## 五分钟演示

1. **中文问答**：点快捷问题或输入“早歺几点到几点啊”“无限网密吗多少”（有错别字也能识别）。自拟内容的回答带“示例住宿须知（自拟，待酒店确认）”标签，交通类带“距离/用时为估算”和出处（截图 1）。
2. **英文问答**：切到 EN，问 “Could you hang on to our suitcases after we check out?”。回答按酒店礼宾的口吻撰写，不是机器翻译；中英文提问各自得到对应语言的回答（截图 2）。
3. **历史**：右侧“历史故事”有 6 张时间线卡片，每句话后有角标，点“出处”展开媒体名称和原文链接。资料之间说法不一致的（如建筑面积），照实写明（截图 3）。
4. **一键转人工**：手机上问“我护照号E12345678，今晚还有套房吗”。护照号入库前即被隐藏，同时提醒住客；房态问题自动生成工单。点“联系前台”可补房间号。前台登录 `/desk` 后接单、回复，住客端立刻看到回复和三步回执，办结后可以打分。另一位住客报告“smoke… on fire”，系统立即显示 119/120/110，并生成置顶的紧急工单（截图 4）。
5. **自测**：打开 `/selftest`，当场运行中英各 20 问、转人工全流程和证件号脱敏（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 20 问答对 ≥17 问 | 35 | 41 个双语意图，每个都有中英关键词、同义词和例句。检索流程：先判断语言、归一化、纠错别字，再做关键词加权（长词优先）加 BM25（中文按字和二元组，英文用词干）。置信度不够就转人工，不硬猜 | 自测题措辞与知识库不同，含错别字和口语：**中文 20/20，英文 20/20**，回答语言 40/40 与提问一致。另有 30 题盲测补充集，写好后没有再调参：**26/30**，其中 1 题没把握，转了人工。单题平均 7 ms |
| 英文自然 | 25 | 英文答案逐条按酒店礼宾口吻撰写（例如 “Happy to arrange…”“Please don't tough it out…”），不做机器直译。英文提问时，只有给出租车司机看的地址会附中文 | 见截图 2 与 `eval_results.json` 中 20 条英文原文 |
| 转人工可用 | 20 | “联系前台”一直可见；房价/房态、退款、投诉、报修、身体不适、助手无把握时自动转人工。工单带对话上下文和可选房间号。前台 PIN 登录后看到实时队列（每 1.5 秒刷新，紧急工单置顶），可接单、回复（回复即时出现在住客端）、办结；住客端显示三步回执和用时，并可评分。前台入口可扫二维码用手机打开 | 全流程 11 步 **11/11** 通过（pytest 和 `/selftest` 均用 TestClient 跑通）。截图演示：接单用时 2.6 秒，从发起到办结 4.5 秒 |
| 说明完整 | 20 | 本页 + `/selftest` + `eval_results.json` + `/health` | pytest **25 项全部通过** |

复跑：`python orders/32-concierge/backend/evaluate.py`（写入 `eval_results.json`）；`python -m pytest orders/32-concierge/tests -q`。

## 红线怎么守：不收集住客证件信息

- 没有任何证件字段。住客消息、房间号、给前台的留言，在写入数据库**之前**都会先脱敏，存储层写入时再检查一次。能识别 18 位和 15 位身份证号、护照号（E12345678、EA1234567）、港澳通行证，以及“passport no / 证件号 + 号码”这类写法。房间号和手机号不会被误删。
- 发现疑似证件号时，住客端会提醒“已自动隐藏，不会保存，证件请到前台当面出示”。前台看到的只有“［证件号已隐藏］”。
- pytest 直接读取 SQLite 文件的字节，确认里面查不到测试用的证件号。房间号一栏如果填了护照号，也会被清空。
- 广告法：所有回答经过绝对化用语过滤（最好、第一、顶级、100%、best 等），pytest 检查整个知识库没有违规词。

## 数据说明

- **史实**全部来自公开报道，每句都附出处：新华网（2020）、界面新闻（2024）、China Daily（2026）、WorldArchitecture、Chinatripedia、澎湃新闻（江汉关）、Wikipedia（地铁 2 号线和江汉路站）。买购网百科是用户编辑的词条，只作旁证，并在出处里注明。
- **住宿须知**（14:00 入住、早餐 7:00–10:00、Wi-Fi 名称、寄存、禁烟等）为本作品自拟，界面上一律标注“示例住宿须知（自拟，待酒店确认）”。
- **距离和步行时间**为估算，地图是不按比例的离线示意图，没有调用外部地图服务。
- 前台人员（“前台-小林”）、PIN、房间号都是虚构的。本作品是演示，不是酒店官方服务，不含任何真实个人信息。

## 局限

- 检索基于规则和统计，不是生成式理解。超出知识库的问题（例如健身房、泳池）会转人工，不会回答。盲测里有 3 题落到了相邻意图，例如“一点钟到能先进房间吗”给出的是入住时间说明，没有给提前入住的说明。
- 实时信息（房态、价格、展馆当天是否开放）不由助手回答，一律转前台。
- 前台实时刷新用的是轮询（1.5 秒），没有用推送。工作台 PIN 只适合演示，正式使用需要接入酒店的账号体系。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，3 个页面（`orders/32-concierge/frontend/`：desk.html、index.html、selftest.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/32-concierge/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`kb.py`、`store.py`；15 个 REST 接口，接口文档 `http://127.0.0.1:8032/docs` |
| 数据库 | SQLite：`data/32/concierge.db`（问答记录、前台工单，`store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/32-concierge/backend/engine.py`；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 32` → `http://127.0.0.1:8032/`；Docker：`docker compose up -d hotel32` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 32` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/32-concierge/tests`（15 个用例）；`python orders/32-concierge/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `32`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 32`、macOS/Linux `./start.sh 32`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 32`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build hotel32`，安全组放行 `8032` 端口后访问 `http://<服务器IP>:8032/`；日志 `docker compose logs -f hotel32`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/32/concierge.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/32-concierge/` 共 11 次提交（12-18 15:39 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/32-concierge`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 15 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/32-concierge/
├── backend/
│   ├── app.py  # #32 巴公房子中英文住客助手 — local web app (http://127.0.0.1:8032/).
│   ├── engine.py  # Deterministic bilingual retrieval engine for the Ba Gong Hou
│   ├── evaluate.py  # #32 self-test: 20 Chinese + 20 English questions (+30 blind 
│   ├── kb.py  # Bilingual knowledge base for the Ba Gong House guest concier
│   └── store.py  # SQLite persistence for conversations, messages and front-des
├── frontend/
│   ├── desk.html
│   ├── desk.js
│   ├── guest.js
│   ├── index.html
│   ├── selftest.html
│   └── style.css
├── logs/
│   └── 启动日志.log
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_32.py  # pytest for #32: retrieval accuracy, language, hand-off flow,
├── README.md
├── eval_blind.json
├── eval_questions.json
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)）；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 史实出处：新华网、界面新闻、China Daily、澎湃新闻等公开报道，逐句附链接（见上文「数据说明」）
- 住宿须知为自拟示例，界面标注待酒店确认
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
