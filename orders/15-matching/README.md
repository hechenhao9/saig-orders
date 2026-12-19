# #15 需求匹配：派给最合适的几个豚豚

**一句话说明**：一条求助先按每位同学主人设的规则硬性筛（在上课、不接这类单、跑腿费太低、太远、手上单满、到休息时间、信用低于 40），再按 **距离（校园路网步行，不是直线）/ 空闲 / 意愿 / 信用** 加权排序；每轮最多问 3 只豚豚，没人接逐轮扩大半径（700 米 → 1400 米 → 全校），每个人为什么被选中都有一句人话理由。

## 怎么跑
`start-tuntun.cmd 15` → http://127.0.0.1:8611/match 。自测：`python orders/15-matching/evaluate.py`。

## 对照验收标准（实测）

| 标准 | 分 | 实测 |
|---|---|---|
| 导师现场发 10 条求助，平均 3 轮内有人接 | 35 | 页面“一键 10 条导师式求助”（不同时段、不同楼栋、四类单）：**平均 2.0 轮**（没人接的按 6 轮计入），9/10 有人接、8/10 在 3 轮内；同样 10 条“每轮随机问 3 人”平均 2.7 轮。导师可直接改这 10 条或在上方现场输入任意求助 |
| 每轮不超过 3 人 | 25 | 代码常量 `PER_ROUND = 3`；10 条与 #11 真实派单的每一轮都 ≤3 人（自测 `max_per_round = 3`） |
| 排序理由可读 | 20 | 例：“在二食堂，到二食堂0米、全程1216米（顺路），接下来到截止都没课，常接‘带饭’，过去接单率54%，信用68”；被筛掉的也写原因（如“超出 TA 愿意走的距离”） |
| 说明完整 | 20 | 本页 + 5 张截图 |

- 距离按校园路网最短路（Dijkstra），南湖不能穿越，地图上同时画出直线作对比。
- 四项权重可在页面滑块调整并保存（运营后台），立即影响真实派单。
- 接单意愿由“模拟主人”按各自偏好独立决定，和排序打分是两套逻辑，避免自己给自己打分。另有 200 条随机时段求助的对比结果写在 `eval_results.json`：随机时段很多同学在上课，两种方式能问的人都很少，差距不大（2.25 vs 2.29 轮），如实列出。
- 真人在线（手机已打开）的同学略微优先（+8 分），因为能马上回复。

## 红线
不使用任何真实学生信息：24 位同学、校园地图全部虚构。

## 截图
1 导师现场发求助，排序和理由 · 2 按校园路网算距离 · 3 一键 10 条求助 · 4 运营后台调权重 · 5 真实派单每轮最多 3 人并写明理由

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 | 原生 HTML + CSS + JS，9 个页面（`common/tuntun/static/`：app.html、credit.html、demo.html、diary.html、escrow.html、index.html、match.html、privacy.html、protocol.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/15-matching/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（文字与看图 `qwen3.8-flash`、画图 `qwen-image-2.0`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 15` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 测试 | `python -m pytest orders/15-matching/tests`（1 个用例）；`python orders/15-matching/evaluate.py` 按验收标准自测 |

### 模型、数据与引用

- 匹配排序自写（`common/tuntun/matching.py`）：校园路网步行距离 + 空闲 + 意愿 + 信用
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
