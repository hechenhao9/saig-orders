# #34 助残机器人咖啡厅远程上岗排班 · 一页说明

**一句话**：伙伴在家远程操控咖啡厅机器人上岗。店长这边按每个人自己填写的可工作时段一键自动排一周的班，并有独立校验器逐小时复核，结果显示“0 违反”；排不满的时段逐条写明原因。伙伴那边用大按钮、读屏、键盘或语音完成培训打卡和上岗计时，结算时每一步公式都写出来，金额用整数“分”精确计算。全部离线运行，不需要大模型。

## 怎么运行

| 系统 | 操作 |
|---|---|
| Windows | `start.cmd 34`，浏览器打开 `http://127.0.0.1:8034/` |
| macOS / Linux | `./start.sh 34` 或 `python run.py 34` |

- 第一次启动会自动在 `data/34/shifts.db`（SQLite）生成演示数据：20 位虚构伙伴、3 周排班、上周和本周的打卡、培训记录。删掉这个文件就会重新生成。
- 登录：伙伴选名字，PIN 都是 **1234**；店长 PIN 是 **8888**。
- 手机在同一 Wi-Fi 下使用：先设 `SAIG_HOST=0.0.0.0` 再启动，手机打开 `http://电脑IP:8034/`，页面宽 390px 也能用。
- 本单不调用大模型，页面上方显示“离线引擎”。语音识别用浏览器自带的 Web Speech API（Chrome / Edge 支持）；浏览器不支持时，可以在“输入指令”框里打字，用的是同一个指令解析器。

## 五分钟演示

1. **自动排班**（截图 1）：店长登录 →「排班周视图」→ 点「自动排班」（Alt+A），约 0.1 秒排完 110 个班次。绿色横幅显示“满足每人时段：0 违反”，右侧列出 17 处缺口和原因，例如“周三 18:00–19:00 送餐巡场缺 1 人：20 位伙伴中，8 人这一时段不在可工作时段，8 人未完成该岗位培训，3 人此时段已有班，1 人再排会超过本人连续上岗上限”。点任意班次可以手动调整，改的时候会实时检查冲突，有冲突就不能保存。也可以导出 CSV 或打印。
2. **可用时段与约束**（截图 2）：「员工与可用时段」页可以改时薪、周/日上限、偏好岗位，以及本人选择的便利选项（如“需要较长休息”会把两段班之间的间隔设为至少 2 小时）。每周时段是 7×12 的格子，用方向键移动，空格切换。保存后点「保存并重新自动排班本周」即可。「门店需求」页设置机器人台数和每小时需要的人数。
3. **员工端上岗计时**（截图 3）：伙伴登录后，点「大字」「高对比」或说“放大字体”。三个大按钮是开始上岗（Alt+S）、休息（Alt+R）、结束上岗（Alt+E），计时器实时走动。播报栏（aria-live）会读出“已开始上岗，08:02。今天排班 08:00–12:00，准时。”提前到岗、迟到、排班外时长都会当场说明。
4. **计时结算**（截图 4）：店长 →「计时结算」，每人一行，显示计薪分钟、培训分钟、已确认加班、待确认、迟到/早退和应发金额。右侧按 ①–⑤ 列出计算式，例如“正常计薪 1269 分钟 × 29.00 ÷ 60 = 613.3500；加班 35 分钟 × 29.00 × 1.5 ÷ 60 = 25.3750；合计 638.7250 → 638.73 元”。打卡可以更正或补录，必须填写原因，系统记录操作人、时间、原值和新值。结算表可以导出 CSV。
5. **语音和读屏**（截图 5）：在“语音操作”里点「按一下说话」（Alt+V），或者输入“开始上港”（识别错的字也能纠正）、“今天几点上班”、“本周工资多少”、“帮助”。每条指令都显示“听到什么 → 识别成哪条指令 → 结果”，结果也会朗读出来。帮助区还列出全部快捷键、指令说法和本页无障碍自检结果（0 问题）。在线培训有 4 个模块，读完正文做小测验，全部答对后完成打卡并自动解锁对应岗位。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 排班满足每人时段 | 30 | 纯 Python 求解器，按懒惰贪心 → 补缺口（延长相邻班次 / 新开班次 / 把一个班让给别人）→ 均衡工时的局部搜索。硬约束包括：可工作时段、培训资质、不重叠、日/周上限、连续上岗上限、休息间隔、跨天休息 11 小时、机器人台数、最短 2 小时。另有一个与求解器不共用代码的**独立校验器**逐小时复核 | 演示 3 周：**0 违反**（每周 347 个上岗小时逐一复核），需求覆盖 93.8%，17 处缺口每处都写明原因；200 组随机团队：**0 违反**（复核 38,994 小时）；向排班里人为注入 134 处错误，校验器**全部查出**；单次排班约 0.1 秒 |
| 计时结算正确 | 25 | 规则 R1–R6 原文显示在页面上。每次上岗按秒累计后向下取整到分钟；休息不计薪；提前到岗不计薪；排班外时长需店长确认后按 1.5 倍计入；用 `Fraction` 和整数“分”计算，只在最后四舍五入到分一次；更正打卡留痕 | 500 条随机上岗记录与“逐秒模拟”的独立算法对比，**0 不一致**；手算用例（如 3 分钟 × 26.10 元 = 130.5 分 → 131 分）全部一致；全店合计等于各人之和 |
| 读屏和语音操作可用 | 25 | 页面有 header / nav / main 地标、跳到主要内容链接、aria-live 播报、表格 caption 和 th scope；全部操作都能只用键盘完成，焦点框清晰可见，并提供 Alt 快捷键；大字（150%–200%，会保存）和高对比可切换，并遵循 prefers-reduced-motion；状态同时用文字和图形表示，不只靠颜色。语音识别使用 Web Speech zh-CN，回复用 speechSynthesis 朗读；文字指令框走同一个解析器 | 自写的页面自检（16 条规则，包括对比度 ≥ 4.5:1）在 10 个页面状态下检查 4,036 个元素，结果 **0 问题**（`a11y_results.json`）；指令解析：89 句测试说法（含错字、口语、否定句、无关句）**100%** 识别正确 |
| 说明完整 | 20 | 本页 + 页面内帮助（快捷键表、指令表、结算规则） | — |

复跑：`python -m pytest orders/34-shifts/tests -q`（42 项全部通过）；`python orders/34-shifts/backend/evaluate.py` 生成 `eval_results.json`；`python tools/shot34.py` 会启动一份使用临时数据库的应用，生成 5 张截图并重新做无障碍自检。

## 红线怎么守

- **不使用真实员工信息**：20 位伙伴的姓名、时段、时薪、PIN 都是虚构的，页面和导出文件都标注“虚构”。
- **尊重每一位伙伴**：界面统一称“伙伴”。系统不记录残障类别或任何医疗信息，只保存本人自愿选择的便利选项（偏好语音、偏好大字、需要较长休息等），这些选项只用于调整排班和界面。测试会检查界面文字和数据里没有不尊重的称呼。员工第一次登录时，系统按本人的偏好自动开启大字、高对比或朗读。
- 求助、迟到等情况的说明都只陈述事实（“按实际时间计薪”），没有任何评价性措辞。

## 数据说明

所有人员、门店（暖光机器人咖啡厅）、时薪、打卡和培训记录都是程序生成的虚构演示数据，不含任何真实个人信息。数据只保存在本机 SQLite 中。

## 局限

- 排班以整点为单位。求解器是启发式算法，不保证全局最优（随机团队平均覆盖 53%，因为这些团队本身人手就不够）；但是否违反约束由独立校验器保证。
- 语音识别依赖浏览器：Firefox 和部分国产浏览器没有 SpeechRecognition，需要用文字指令框。另外，指令测试集由开发方编写，真实口音下的效果需要现场再试。
- PIN 登录只适合门店内网演示；正式使用需要接入门店现有账号体系。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/34-shifts/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/34-shifts/backend/app.py`；本题模块 `app.py`、`evaluate.py`、`shiftcore/`；31 个 REST 接口，接口文档 `http://127.0.0.1:8034/docs` |
| 数据库 | SQLite：`data/34/shifts.db`（人员、班次、打卡、结算，`shiftcore/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/34-shifts/backend/app.py`；用途：语音指令理解；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 34` → `http://127.0.0.1:8034/`；Docker：`docker compose up -d shifts34` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 34` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/34-shifts/tests`（24 个用例）；`python orders/34-shifts/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `34`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 34`、macOS/Linux `./start.sh 34`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 34`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build shifts34`，安全组放行 `8034` 端口后访问 `http://<服务器IP>:8034/`；日志 `docker compose logs -f shifts34`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/34/shifts.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/34-shifts/` 共 15 次提交（12-18 15:39 至 12-19 05:29，UTC 时间），完整记录 `git log -- orders/34-shifts`。
- **最近提交**：

  - `150e9dd` 12-19 05:29　#08 补技术说明、AI 使用与引用声明、启动日志、后台界面截图、一页说明 PDF；验收索引重出
  - `02b509a` 12-19 05:28　接口文档页 /docs 离线可用（自带 Swagger UI，Apache-2.0）；每题补后台界面截图 screenshots/6_后台接口文档.png（to
  - `be30f71` 12-19 05:15　技术说明：#04 #07 #08 #09 对应 compose 服务名
  - `973cb3d` 12-19 05:14　#07 #09 补技术说明、AI 使用与引用声明、启动日志、一页说明 PDF；验收索引与演示脚本重出
  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 24 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/34-shifts/
├── backend/
│   ├── shiftcore/  （6 个文件）
│   ├── app.py  # #34 助残机器人咖啡厅远程上岗排班 — local web app (http://127.0.0.1:8034/).
│   └── evaluate.py  # Measurable acceptance checks for #34 -> eval_results.json
├── frontend/
│   ├── a11ycheck.js
│   ├── core.js
│   ├── employee.js
│   ├── index.html
│   ├── manager.js
│   └── style.css
├── logs/
│   └── 启动日志.log
├── saves/  （0 个文件）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_34.py  # Acceptance self-checks for #34 (run: python -m pytest orders
├── README.md
├── a11y_results.json
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Matcha-TTS 中文女声 + Vocos 声码器（sherpa-onnx 本机合成朗读语音，接口 `/api/tts`；兜底为浏览器语音），在本机 CPU 推理，不上传数据
- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：语音指令理解；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 约束排班与独立校验自写（`shiftcore/`）
- 无障碍依据 [WCAG 2.1](https://www.w3.org/TR/WCAG21/)：读屏、键盘、大字、高对比
- [openpyxl](https://openpyxl.readthedocs.io/)（MIT）
- 朗读声音：[Matcha-TTS 中文女声](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models)（k2-fsa 发布的 matcha-icefall-zh-baker，用标贝中文标准女声音库训练，该音库限非商用）+ [Vocos 声码器](https://github.com/gemelo-ai/vocos)（MIT），由 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）在本机合成，不联网；模型在 `models/tts-zh-baker/`，没有模型时自动退回浏览器自带语音
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. W3C. Web Content Accessibility Guidelines (WCAG) 2.1, 2018.
2. Mehta S. et al. Matcha-TTS: A Fast TTS Architecture with Conditional Flow Matching. ICASSP 2024.
3. Siuzdak H. Vocos: Closing the Gap Between Time-Domain and Fourier-Based Neural Vocoders for High-Quality Audio Synthesis. ICLR 2024.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
