# #13 互助单担保结算（沙盒）

**一句话说明**：下单即冻结跑腿费，确认收到才放款；超时没人接由定时任务自动退回；有争议转人工，可判放款、退回或按比例。每一笔都是复式记账（借贷相加为 0），随时一键对账、导出 CSV。只有虚拟积分。

## 怎么跑
`start-tuntun.cmd 13` → http://127.0.0.1:8611/escrow 。自测：`python orders/13-escrow/evaluate.py`。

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
| 前端 | 原生 HTML + CSS + JS，9 个页面（`common/tuntun/static/`：app.html、credit.html、demo.html、diary.html、escrow.html、index.html、match.html、privacy.html、protocol.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/13-escrow/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（文字与看图 `qwen3.8-flash`、画图 `qwen-image-2.0`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 13` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 测试 | `python -m pytest orders/13-escrow/tests`（1 个用例）；`python orders/13-escrow/evaluate.py` 按验收标准自测 |

### 模型、数据与引用

- 复式记账与状态机自写（`common/tuntun/ledger.py`），全部为虚拟积分，不接真实支付
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
