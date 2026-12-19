# #13 互助单担保结算（沙盒）

**一句话说明**：下单即冻结跑腿费，确认收到才放款；超时没人接由定时任务自动退回；有争议转人工，可判放款、退回或按比例。每一笔都是复式记账（借贷相加为 0），随时一键对账、导出 CSV。只有虚拟积分。

## 怎么跑
`start-tuntun.cmd 13` → http://127.0.0.1:8611/escrow 。自测：`python orders/13-escrow/backend/evaluate.py`。

## 设计
- **状态机**：`common/tuntun/ledger.py` 里一张 `TRANSITIONS` 表（13 条转移）；页面上的状态流转图由同一张表实时生成，代码改了图就跟着变。非法操作（如已放款再确认）直接拒绝；每次操作带版本号，防止两人同时改。
- **复式记账**：账户有 `issuer`（开户发放）、`wallet:<同学>`、`escrow:<单号>`。冻结 = 钱包 → 担保；放款 = 担保 → 接单人；退回 = 担保 → 发单人；按比例 = 一笔拆两条腿。
- **定时任务**：后台每 2 秒扫一次，等人接超时（默认 15 分钟）自动退回；送达后超时未确认（默认 120 分钟）自动放款，有争议的不会自动放。
- **上限**：单笔默认 50、最高只能设到 50；每日默认 100；每位同学还能在手机上给自己设更低的上限。

## 对照验收标准（实测）

| 标准 | 分 | 实测 |
|---|---|---|
| 冻结、放款、退回、争议四种都跑通 | 40 | 页面一键跑：放款 RELEASED、超时自动退回 REFUNDED、争议按比例 SPLIT（5/5）、取消 REFUNDED；#11 真实互助单的担保状态随履约同步流转 |
| 账目流水对得上 | 25 | 一键对账 5 项全过：每笔借贷相加为 0、钱包+担保 = 开户发放总额、无负余额、担保余额与状态一致、无超 50 单笔；流水可导出 CSV |
| 单笔和每日上限可设 | 15 | 60 积分 → “超过单笔上限 50”；每日上限改成 30 后第二笔被拦；想把单笔上限设到 80 → 拒绝 |
| 说明完整 | 20 | 本页 + 状态流转图 + 5 张截图 |

## 红线
比赛中不接真实支付：全部是虚拟积分，没有收款码、充值、提现；单笔上限默认 50，且不能调高到 50 以上。

## 截图
1 状态流转图与代码同源、上限可设 · 2 四种情况一键跑通 · 3 单笔和每日上限拦截 · 4 复式记账流水与一键对账 · 5 真实互助单的担保状态

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/13-escrow/frontend/`：escrow.html），共用资源 `common/tuntun/frontend/`（tt.css、tt.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/13-escrow/backend/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`、`evaluate.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 13` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 13` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/13-escrow/tests`（1 个用例）；`python orders/13-escrow/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `13`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 13`、macOS/Linux `./start.sh 13`（首次自动建虚拟环境并安装 `requirements-tuntun.txt（无 PyTorch）`），之后 `python run.py 13`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build tuntun`，安全组放行 `8611` 端口后访问 `http://<服务器IP>:8611/`；日志 `docker compose logs -f tuntun`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/tuntun.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/13-escrow/`、`common/tuntun/` 共 12 次提交（12-18 18:06 至 12-19 04:49，UTC 时间），完整记录 `git log -- orders/13-escrow common/tuntun`。
- **最近提交**：

  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker
  - `d11443f` 12-19 04:07　全部页面接入共用界面层：明暗主题切换（右下角按钮 / Alt+T，跨页记忆）与手机端适配

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 1 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/13-escrow/
├── backend/
│   ├── app.py  # #13 启动豚豚互助（#11–#16 共用一个服务），并打开本题页面 http://127.0.0.1:8611/esc
│   └── evaluate.py  # 自测：#11–#16 共用一个引擎，这里一次跑完六题的指标，结果写到各题目录的 eval_results.json（约 
├── frontend/
│   └── escrow.html
├── logs/
│   └── 启动日志.log
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_13.py
├── README.md
├── eval_results.json
└── 一页说明.pdf

common/tuntun/   （本题共用引擎）
├── frontend/
│   ├── tt.css
│   └── tt.js
├── __init__.py  # 豚豚 A2A 互助引擎：#11–#16 共用（协议、隐私守卫、担保账本、信用、匹配、性格与日记）。
├── credit.py  # #14 互评与信用：公开参数 RULES 就是计算用的那一份（规则页直接读它，并在浏览器里独立复算核对）。
├── diary.py  # #16 豚豚日记：把两只豚豚商量的过程整理成日记。每句话都带 refs（对应的协议消息 id / 时间线条目），可点回原
├── evaluate.py  # #11–#16 自测：在临时数据库里起一个总线，逐题跑验收标准对应的指标，结果写到各题 eval_results.jso
├── hub.py  # 豚豚总线：每个同学一只豚豚（代理），豚豚之间只通过 tuntun-a2a/1.0 消息往来。
├── ledger.py  # #13 担保结算沙盒：复式记账（每笔流水借贷相加为 0）+ 担保单状态机 + 上限 + 超时 + 一键对账。
├── matching.py  # #15 需求匹配：先按主人预设硬性筛，再按 距离(校园路网)/空闲/意愿/信用 加权排序；每轮最多问 3 个，没人接逐轮
├── parse.py  # 一句话 -> 任务卡（要什么、从哪取、送到哪、几点前、愿意付多少跑腿费）。
├── persona.py  # 豚豚性格：同一件事，三种说法。说话层只负责措辞——数字和事实由调用方传入，模板不改。
├── privacy.py  # #12 隐私守卫：豚豚对外说话之前，资料先按主人授权“剪掉”，说完再扫一遍打码。
├── protocol.py  # 豚豚 A2A 消息协议 tuntun-a2a/1.0（参考开放 A2A 协议的 Agent Card / Task / 
├── server.py  # 豚豚互助服务：一个进程同时服务 #11–#16 的所有页面和 A2A 接口。
├── store.py  # SQLite 持久化（Python 自带 sqlite3，不用装数据库）。重启后互助单、消息、积分、评价都还在。
└── … 另有 1 项
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：理解求助、豚豚说话；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 复式记账与状态机自写（`common/tuntun/ledger.py`），全部为虚拟积分，不接真实支付
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
