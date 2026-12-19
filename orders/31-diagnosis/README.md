# #31 企业 AI 转型快速诊断 · 一页说明

**一句话**：企业打电话来问“我们怎么用 AI”，顾问边聊边点，10 个问题以内（按行业自动换问法），当场出一份诊断报告：五维成熟度雷达图（每一分都写明依据）、3 个能落地的智能体（工具、数据、谁来复核、两周 MVP 交付物）、工期甘特图，以及“人日 × 单价”逐行算出的价格区间。报告可下载 HTML / PDF / Word / Markdown，不承诺任何收益数字。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows | 在仓库根目录运行 `start.cmd 31`，浏览器打开 `http://127.0.0.1:8031/` |
| macOS / Linux | `./start.sh 31` 或 `python run.py 31` |

- 只依赖 FastAPI + uvicorn，完全离线，不需要大模型 Key。数据（问诊记录、报告、单价设置）保存在 `data/31/diagnosis.db`（SQLite），重启后还在。
- PDF：优先用 Playwright Chromium；没装时自动调用本机 Chrome / Edge 的无头打印（也可用环境变量 `SAIG_CHROME=浏览器路径` 指定）；都没有时，报告页上的「打印 / 另存为 PDF」按钮配有 A4 打印样式。
- 手机同一 Wi-Fi：设 `SAIG_HOST=0.0.0.0` 再启动，手机打开 `http://电脑IP:8031/`（390px 宽度已适配）。
- 可选大模型（只润色报告总结段，事实和数字不变）：设 `SAIG_LLM_BASE_URL`、`SAIG_LLM_API_KEY`、`SAIG_LLM_MODEL`。润色结果命中红线，或出现原文没有的数字，就丢弃改用离线原文。页面右上角显示「离线引擎」或「大模型：xxx」。

## 五分钟演示

1. 「对话问诊」填企业称呼，点「开始问诊」。每问都能点选，也能直接打字，例如“司机回单要手工录入对账”。右侧显示「第 7/10 问」、计时器和已经收集到的信息（截图 1）。
2. 答完后出报告。「现状诊断」有五维雷达图（数据、流程、人员、工具、治理），下面逐条列出每一分对应的是哪一问的哪句回答（截图 2）。
3. 「3 个可落地的智能体建议」：每个都写清为什么选它（对应哪一问的回答）、工具类别、要连接的数据、人工复核（谁复核、什么时候、怎么复核）、两周 MVP 交付物、人日、前提、风险和试点验证指标（截图 3）。
4. 「实施路线图」甘特图标出每个智能体第 2 周末的 MVP 演示；「价格区间与计算依据」列出单价表和每个角色的“人日 × 单价”算式、按回答做的人日调整、预留比例、月运行费用（tokens 用量 × 单价），并和预算对照（截图 4）。
5. 「报告记录与样例」里有 3 家虚构样例企业和刚生成的报告，每份都能下载 PDF / HTML / Word / MD。「设置：单价表」可以改各角色单价、API 单价和预留比例，保存后生效，旧报告可以「按当前单价重算」（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 20 分钟内出报告 | 30 | 最多 10 问，10 人以下的企业跳过 IT 问题只问 9 问；每问都有选项可点；答完前 5 问后可以「直接出报告」，没答的问题按保守假设处理，并在报告里注明；超过 15 分钟时提示可以直接出报告。报告里记录问诊的真实用时 | 7 个行业 × 各档规模共 34 条问诊路径，问题数最多 10；脚本点完 10 问并出报告用时 19 秒（截图 1、2）；引擎生成一份报告平均 2.7 ms，最长 9 ms（2000 个随机企业画像）；经 HTTP 接口跑完 3 家样例的整个流程各约 0.1 秒。人工问诊每问约 20–40 秒，10 问大约 5 分钟（这是估算） |
| 建议具体可落地 | 35 | 内置 32 个智能体方案模板（`catalog.py`），按行业、耗时事项、业务环节、现有数据、IT 能力、预算、敏感度打分，选出 3 个不同的方案；每个方案带上述全部字段，“为什么选它”逐条引用对应问题的回答 | 2000 个随机画像中，2000/2000 份报告的 3 个建议字段齐全；有 93.4% 的试点 1 直接对应客户说的耗时事项；32 个模板都被推荐过；自由文本解析测试集（另行编写的顾客口语说法）单选 35/35、多选 10/10 |
| 价格区间有依据 | 15 | 价格 = Σ 各角色人日（模板基准 + 按回答调整，逐条写原因）× 单价区间 ×（1 + 预留比例）。另算月运行费：调用次数 × tokens × 工作日 × API 单价，有 OCR 的加上 OCR 费用，再加上服务器费用。单价表在设置里可改，并保存 | 6000/6000 个价格由测试按公式重新计算，结果一致；单价翻倍后价格同步翻倍（pytest）；不合法的单价（下限大于上限）会被拒绝 |
| 说明完整 | 20 | 本页、报告里的计算式、免责声明、问诊记录附录、3 份样例报告（HTML + PDF + MD，见 `samples/`） | `python -m pytest orders/31-diagnosis/tests -q` 共 47 项，全部通过；`python orders/31-diagnosis/backend/evaluate.py` 生成 `eval_results.json` |

## 红线怎么守：不承诺收益数字

- `guard.py` 过滤两类说法：一是收益承诺，如“提升/节省/降低 … 数字 + %/万/元/小时/人”、ROI、回本、回收期、“保证/确保 … 效果”；二是广告法极限用语，如最、第一、100%、绝对、唯一等。报告的所有文字（包括大模型润色的部分）落盘前都要经过它，命中的句子会替换成中性说法。
- 实测：20 条违规说法全部拦下（20/20），15 条正常说法没有误拦（15/15）；2000 份随机报告和 3 份样例都是 0 处命中，引擎原文本身就不含收益数字（不是事后删掉的）。
- 报告只写“试点验证指标”，比如“每张单的人工改正字段数”，并注明“由企业自行测量，本报告不预设任何数值”。
- 每个建议都有人工复核环节。医疗健康行业只做非诊疗场景；教育行业不对学习效果作承诺。

## 数据说明

- 3 家样例企业都是虚构的：汉口恒固五金配件厂（60 人）、江汉路某连锁茶饮（12 家门店）、汉阳某建筑设计事务所（25 人）。它们的口语回答写在 `make_samples.py` 里，经真实的对话接口和引擎跑出报告。截图里的同城物流公司也是虚构的。不涉及任何真实的个人或企业信息。
- 单价表是本工具内置的参考假设（武汉地区中小企业软件外包常见的人日价格量级），不是任何机构的官方价格；API 单价和用量同样是假设，都可以在设置里改。

## 局限

- 自由文本靠关键词规则理解，说法太特别时会请对方改为点选，这次回答不计入题数。
- 价格区间偏宽：下限按“人日下限 × 单价下限”算，上限按“人日上限 × 单价上限”算，所以另给一个“常见落点”供参考。正式报价以供应商书面报价为准。
- 成熟度评分规则是透明的加减分规则（`engine.py` 的 `maturity()`），不是统计模型。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/31-diagnosis/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/31-diagnosis/backend/app.py`；本题模块 `app.py`、`catalog.py`、`engine.py`、`evaluate.py`、`guard.py`、`make_samples.py`、`render.py`；15 个 REST 接口，接口文档 `http://127.0.0.1:8031/docs` |
| 数据库 | SQLite：`data/diagnosis.db`（诊断会话、报告） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/31-diagnosis/backend/engine.py`；用途：写诊断报告、理解回答；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 31` → `http://127.0.0.1:8031/`；Docker：`docker compose up -d diag31` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 31` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/31-diagnosis/tests`（17 个用例）；`python orders/31-diagnosis/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `31`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 31`、macOS/Linux `./start.sh 31`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 31`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build diag31`，安全组放行 `8031` 端口后访问 `http://<服务器IP>:8031/`；日志 `docker compose logs -f diag31`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/diagnosis.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/31-diagnosis/` 共 11 次提交（12-18 15:39 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/31-diagnosis`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 17 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/31-diagnosis/
├── backend/
│   ├── app.py  # #31 企业 AI 转型快速诊断 — local web app (http://127.0.0.1:8031/).
│   ├── catalog.py  # 智能体方案模板库 + 默认单价表（全部为本工具内置的参考假设，可在「设置」里改单价）。
│   ├── engine.py  # #31 企业 AI 转型快速诊断 — 离线诊断引擎。
│   ├── evaluate.py  # Measure #31 against the acceptance table; writes eval_result
│   ├── guard.py  # 红线过滤：报告里不得出现收益承诺（提效 x%、节省 x 万、ROI、保证回本……）和广告法极限用语。
│   ├── make_samples.py  # Run 3 fictional companies through the real conversation API 
│   └── render.py  # Report rendering: self-contained HTML (inline CSS + SVG rada
├── frontend/
│   ├── app.js
│   ├── index.html
│   └── style.css
├── logs/
│   └── 启动日志.log
├── samples/  （11 个文件）
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_31.py  # Acceptance self-checks for #31 (run: python -m pytest orders
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：写诊断报告、理解回答；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 诊断模型与报价规则自写（`engine.py`）；单价表为内置参考假设，可在设置里改
- [ReportLab](https://www.reportlab.com/)（BSD）：PDF 报告
- Word 报告按 [Office Open XML](https://learn.microsoft.com/office/open-xml/) 格式自写（`render.py`，标准库 zipfile），不依赖第三方库
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
