# #24 文化活动策划和报名助手 · 一页说明

**一句话**：输入一句活动主题，生成可直接执行的策划案（分钟级流程、分工、物料、预算、应急预案）、三端宣传文案和带报名二维码的海报。手机扫码报名，满员自动候补，有人取消自动递补，到点自动发提醒，现场扫码签到，活动后一键出一页小结。报名信息只用于本活动，到期自动删除。全程离线，不需要任何密钥。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | `set SAIG_HOST=0.0.0.0` 后 `start.cmd 24`，电脑浏览器打开 `http://127.0.0.1:8024/` |
| macOS / Linux | `SAIG_HOST=0.0.0.0 ./start.sh 24` |

- 设 `SAIG_HOST=0.0.0.0` 后，海报二维码自动换成电脑的局域网地址，同一 Wi-Fi 的手机扫码就能报名。不设则只有本机能打开报名页，界面会提示。部署到公网时设 `SAIG_PUBLIC_URL=https://你的域名`。
- 邮件提醒（可选）：设 `SAIG_SMTP_HOST`、`SAIG_SMTP_PORT`、`SAIG_SMTP_USER`、`SAIG_SMTP_PASS`，填了邮箱的报名者会同时收到邮件。不设时站内信照常送达个人页，邮件记为「待发（未配置邮件）」，不会假装发出。
- 管理功能（名单、签到、发提醒、删除数据）只在主办方电脑上可用，手机只能打开报名页和自己的个人页。

## 五分钟演示

1. 「新建活动」输入「沿黎黄陂路走读近代建筑，用拓印把老街带回家」，点「生成策划案」：得到 150 分钟的分钟级流程、8 人分工、物料清单、预算 ¥3,981（单价×数量逐行合计）、雨天和安全预案、无障碍安排。策划案可下载 PDF、Markdown 和带公式的 Excel 预算表（截图 1）。
2. 「宣传与海报」：A4 / A3 打印 PDF 和手机转发版海报，二维码直达报名页。公众号、朋友圈、小红书、社区通知四份文案可直接改，改完自动检查广告法极限用语，有问题标出位置和替换建议，不通过就不能发布（截图 2）。
3. 用手机扫海报二维码报名：只填称呼和手机号，邮箱和协助需求可选，必须勾选「仅用于本次活动」才能提交。提交后进入个人页，有签到二维码、站内消息、加入日历（.ics）和一键取消（截图 3）。
4. 「报名与提醒」：名额 20 人报满后自动进入候补，有人取消，第一位候补自动转正并收到通知。提醒发件箱按 T-1 天、T-2 小时到点自动发送，已取消和仍在候补的人会被跳过，每条都有发送记录。演示时点「立即模拟到点」，不用等（截图 4）。
5. 「现场签到」用摄像头扫参与者个人页的二维码，或输入 6 位签到码。活动后参与者匿名填 1 分钟反馈，「活动小结」一键出一页 PDF / PNG：报名、候补、到场率、取消、满意度、反馈标签和下次改进建议（截图 5）。

全套样例已在 `samples/`：策划案 PDF 和 Markdown、预算表 Excel、宣传文案、A3 / A4 海报、日历提醒 .ics、发件记录、一页小结、审计日志。这些由 `python orders/24-event-planner/backend/make_samples.py` 按真实流程跑出来：24 人报名、3 人取消、2 人自动递补、两轮提醒、19 人签到、14 份反馈，最后到期自动删除报名个人信息。报名者均为虚构。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 策划案可执行 | 35 | 规则 + 模板离线生成：分钟级流程（含工作人员到场和撤场）、分工与人数、物料清单、逐行预算、筹备倒排期、风险与应急预案、无障碍安排；讲解要点只引用 #23 知识库里带出处的史实 | 流程各段首尾相接，合计正好等于活动时长；预算每行单价×数量与合计一致。pytest 用多组名额、时长、场地费参数检查以上两点，并检查讲解史实全部来自知识库 |
| 报名和提醒跑通 | 30 | 扫码报名 → 名额和候补 → 取消自动递补 → 后台定时器按 T-1 天、T-2 小时到点发送（站内信必达，邮件可选）→ .ics → 扫码签到 → 匿名反馈 | 样例全流程：提醒已发 90 条，13 条邮件待发（未配置 SMTP），失败 0 条，跳过 6 条（已取消）；到场率 90.5%。pytest 31 项全部通过，覆盖递补、上海时区的提醒时刻、到点才发、SMTP 发送、签到、反馈 |
| 海报可用 | 20 | 程序绘制红砖立面插画（不用外部图片），A4 300dpi PNG + A4 / A3 矢量文字 PDF + 手机版；二维码是真实报名地址 | pytest 用 OpenCV 解码海报二维码，结果与报名地址一致；海报右下角有「AI生成」显式标识，PNG / PDF 有隐式元数据 |
| 说明完整 | 15 | 本页 + 一键启动 + 全套样例 + 自测 | — |

自测：`python -m pytest orders/24-event-planner/tests -q`（31 项）。截图：`python tools/shot24.py`（脚本会自己启动一个临时实例）。

## 红线自查：报名信息只用于本活动

- 报名页写明用途「仅用于本次活动的确认、提醒和签到，活动结束 N 天后删除」，不勾选同意就不能提交。
- 每个活动的数据相互隔离：管理接口要带该活动自己的管理密钥，用 A 活动的密钥查不到 B 活动的名单（pytest 验证）。没有跨活动导出或合并名单的功能。
- 名单上的手机号打码显示。一页小结和反馈都不含个人信息，反馈匿名、不与报名记录关联。
- 活动结束 N 天后（默认 7 天）自动删除全部报名个人信息，也可以在「数据与隐私」页手动删除，需要输入活动名前 6 个字确认。删除和导出都写入审计日志。

## 基于谁改进

基于 [37chengshan/saig-24-culture-event-planner](https://github.com/37chengshan/saig-24-culture-event-planner)（MIT，许可全文见 `LICENSE-37chengshan-MIT.txt`）改进，沿用了它的策划案结构和海报「显式 + 隐式双标识」思路。主要改动：

- 默认全离线：策划案和文案不调用云端模型。
- 中文字体从只认 macOS 路径改为 Windows、macOS、Linux 都能用。
- 海报二维码从装饰图形改为真实可扫的报名地址。
- 新增满员候补和自动递补、真实发件箱（站内信 + 可选邮件，到点自动发送）、扫码签到、匿名反馈、一页小结。
- 新增按活动隔离数据、到期自动删除和审计日志。

## 说明与已知局限

- 策划案、文案和海报由程序按模板和规则生成，没有调用大模型。按「AI 辅助生成」保守处理，界面和海报都加了标识，发布前请人工核对。
- 没有接短信接口。提醒通过站内信（报名者打开个人页即可看到）和可选的邮件送达。
- 摄像头扫码需要浏览器支持 BarcodeDetector（Chrome / Edge 支持）。不支持时输入 6 位签到码，同样可用。
- 定时器随程序运行。电脑关机期间到点的提醒，会在下次启动后补发，发件记录写明实际发送时间。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，3 个页面（`orders/24-event-planner/frontend/`：index.html、me.html、signup.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/24-event-planner/backend/app.py`；本题模块 `app.py`、`make_samples.py`、`ep24/`；34 个 REST 接口，接口文档 `http://127.0.0.1:8024/docs` |
| 数据库 | SQLite：`data/ep24.db`（活动、报名、候补、发件箱、签到、反馈、审计日志，`ep24/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/24-event-planner/backend/app.py`；用途：活动宣传文案；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 24` → `http://127.0.0.1:8024/`；Docker：`docker compose up -d event24` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 24` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/24-event-planner/tests`（20 个用例） |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `24`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 24`、macOS/Linux `./start.sh 24`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 24`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build event24`，安全组放行 `8024` 端口后访问 `http://<服务器IP>:8024/`；日志 `docker compose logs -f event24`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/ep24.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/24-event-planner/` 共 12 次提交（12-18 23:09 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/24-event-planner`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 20 个用例；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/24-event-planner/
├── backend/
│   ├── ep24/  （5 个文件）
│   ├── app.py  # #24 文化活动策划和报名助手 — local web app (http://127.0.0.1:8024/).
│   └── make_samples.py  # 生成 #24 的一套完整样例（虚构报名者）：python orders/24-event-planner/backend
├── data/  （1 个文件）
├── frontend/
│   ├── console.js
│   ├── index.html
│   ├── me.html
│   ├── pub.js
│   ├── signup.html
│   └── style.css
├── logs/
│   └── 启动日志.log
├── samples/  （14 个文件）
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_24.py  # #24 自测：python -m pytest orders/24-event-planner/tests -q
├── LICENSE-37chengshan-MIT.txt
├── README.md
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：活动宣传文案；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 基于 [37chengshan/saig-24-culture-event-planner](https://github.com/37chengshan/saig-24-culture-event-planner)（MIT，许可全文 `LICENSE-37chengshan-MIT.txt`）改进
- [GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》](https://openstd.samr.gov.cn/)：海报显式 + 隐式标识
- [qrcode](https://github.com/lincolnloop/python-qrcode)（BSD）
- [ReportLab](https://www.reportlab.com/)（BSD）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
