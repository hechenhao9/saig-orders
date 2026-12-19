# #16 豚豚性格和“豚豚日记”

**一句话说明**：主人给豚豚选性格（元气豚 / 温柔豚 / 酷酷豚），之后它对主人、对别的豚豚说的每一句话都保持这个风格；每单结束后，两只豚豚各自把商量的过程写成日记，每句都能点回对应的原始协议消息；日记一键生成分享图（三种模板，自动脱敏）。

## 怎么跑
`start-tuntun.cmd 16` → http://127.0.0.1:8611/diary ；手机端「我的 → 豚豚性格」切换、「日记」查看。自测：`python orders/16-persona-diary/evaluate.py`。

## 对照验收标准（实测）

| 标准 | 分 | 实测 |
|---|---|---|
| 3 种性格前后一致 | 35 | **一致性自动测试**：同一组情境三种性格各说 20 句，交给只看措辞特征（感叹号、语气词、句长、句号）的风格检验器判断，**60/60 判对**；**真实对话**里总线上每只豚豚发出的每句话（自测 165 句）**100%** 保持自己的性格 |
| 日记准确记录过程 | 30 | 日记从协议消息和时间线生成，不靠模型编；每句带引用，点一下显示原始 JSON。自检逐句核对引用的消息是否存在、积分是否等于担保金额：**192/192 句通过**（18 篇日记） |
| 分享图好看 | 15 | 暖橙便签 / 粉色手帐 / 蓝色极简三种模板，一键下载 PNG；只出现豚豚昵称，主人原话默认隐去 |
| 说明完整 | 20 | 本页 + 3 份日记样例 + 5 张截图 |

**3 份日记样例**（`samples/`）：酷酷豚（接单方，蓝色极简）、元气豚（发单方，暖橙便签）、温柔豚（接单方，粉色手帐）。

- 性格只改措辞：数字、地点、要不要先问主人全部由代码决定。可选接入大模型改写（设置 `TUNTUN_LLM_BASE / TUNTUN_LLM_KEY / TUNTUN_LLM_MODEL`，OpenAI 兼容接口）；改写结果必须保留原句全部数字、通过隐私打码、被风格检验器判为同一性格，否则退回模板原句。默认离线不调用模型。
- 日记里有“中途有豚豚想打听主人的宿舍号，我没说”这类隐私事件，来自 #12 的拦截记录。

## 红线
豚豚形象是自己画的示意图（代码绘制的矢量小猪，三种性格三种表情），只用于本题，不得另作商用。

## 截图
1 三种性格同一件事三种说法 · 2 性格一致性自动测试 · 3 日记每句可点回原始消息 · 4 日记一键生成分享图 · 5 手机上切换豚豚性格

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 | 原生 HTML + CSS + JS，9 个页面（`common/tuntun/static/`：app.html、credit.html、demo.html、diary.html、escrow.html、index.html、match.html、privacy.html、protocol.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/16-persona-diary/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（文字与看图 `qwen3.8-flash`、画图 `qwen-image-2.0`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 16` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 测试 | `python -m pytest orders/16-persona-diary/tests`（1 个用例）；`python orders/16-persona-diary/evaluate.py` 按验收标准自测 |

### 模型、数据与引用

- 性格与日记生成：`common/tuntun/persona.py`；日记每句链接到原始协议消息
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
