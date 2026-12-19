# #14 互评与信用规则

**一句话说明**：完成后双方互评；信用分 = 基础分 + 评价 + 履约率 + 准时率 + 经验 − 争议责任，规则全部公开，规则页显示的那份参数 JSON 就是服务端计算用的那份；5 种刷分方式自动识别，疑似刷分的评价和订单不计分，每个人都能看到自己分数的逐项来源。

## 怎么跑
`start-tuntun.cmd 14` → http://127.0.0.1:8611/credit （`?who=zhou` 直接看某人明细）。自测：`python orders/14-credit/evaluate.py`。

## 信用规则（一页）
| 项 | 算法 |
|---|---|
| 基础分 | 60 |
| 评价 | 有效评价做贝叶斯平均（先放 5 条 4 星打底），每比 4 星高 1 星 +12、低 1 星 −12 |
| 履约率 | 完成 ÷（完成 + 自己取消 + 接了没做 + 争议判自己责任）；100% +20，80% 为 0，最多扣 40 |
| 准时率 | 当帮手时准时送达比例；100% +5，80% 为 0，最多扣 10 |
| 经验 | 2 × ln(1 + 完成单数)，最多 +8 |
| 争议责任 | 每次 −6 |
| 范围 | 0–100 |

**刷分识别**（命中的评价不计、相关订单不算完成单）：① 同两人 7 天内 ≥4 单互给 5 星（保留第一单）；② 小团体环形互评 A→B→C→A；③ 24 小时内 ≥3 条来自新号（历史 ≤2 单）的 5 星；④ 秒完成：比按 160 米/分钟快跑走完全程还快；⑤ 零成本刷单：同两人 ≥3 单跑腿费 ≤1 且都是 5 星。

## 对照验收标准（实测）

| 标准 | 分 | 实测 |
|---|---|---|
| 信用分计算和公开规则一致 | 35 | 规则页直接渲染计算用的参数 JSON；浏览器用 JS 按公开规则从原始订单**独立复算**每个人的分数：**24/24 与服务器一致**（含新号 29/29） |
| 能识别 3 种刷分方式 | 30 | 266 条模拟订单（240 正常 + 26 条注入的 5 类刷分）、443 条评价：**5 类全部识别**，命中 39 条，**正常评价误判 0**；注入的 41 条中 2 条是规则按设计保留的“第一单” |
| 界面清楚 | 15 | 排行榜同时显示“剔除刷分前/后”的分数和差值；点人看逐项来源和被剔除评价的原因 |
| 说明完整 | 20 | 本页（信用规则一页）+ 5 张截图 |

模拟订单可按种子重新生成（≥200 条，页面上一键）。真实完成的互助单和互评会实时计入信用分，并回流到 #15 匹配排序。

## 红线
信用分只在互助场景内使用：没有任何对外查询接口或导出，页面和代码中都写明。

## 截图
1 信用排行（剔除刷分前后对比）· 2 每个人分数的逐项来源 · 3 识别五种刷分方式 · 4 公开规则即计算参数，浏览器独立复算一致 · 5 新号集中好评被剔除并说明原因

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 | 原生 HTML + CSS + JS，9 个页面（`common/tuntun/static/`：app.html、credit.html、demo.html、diary.html、escrow.html、index.html、match.html、privacy.html、protocol.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/14-credit/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（文字与看图 `qwen3.8-flash`、画图 `qwen-image-2.0`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 14` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 测试 | `python -m pytest orders/14-credit/tests`（1 个用例）；`python orders/14-credit/evaluate.py` 按验收标准自测 |

### 模型、数据与引用

- 信用公式公开在页面与 `common/tuntun/credit.py`，参数即服务端参数
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
