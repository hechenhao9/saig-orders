# #11 豚豚帮我找人带饭：A2A 互助单全流程

**一句话说明**：同学对自己的豚豚说“谁能帮我带份饭”，豚豚把话整理成任务卡，按 `tuntun-a2a/1.0` 协议每轮最多问 3 只最合适的豚豚；对方豚豚先按它主人的预设规则筛，再问主人愿不愿意接；两边主人确认同一版条款后冻结跑腿费，送到确认后放款，最后互评。三部手机扫码即可同时在线完成一单。#11–#16 共用一个引擎（`common/tuntun/`）。


**语音派单**：手机端输入框左边的 🎤，按一下直接说「谁能帮我带份饭，二食堂，十二点前送到宿舍」，识别结果填进输入框，主人看一眼再点发送（用浏览器自带语音识别：Chrome / Edge / 安卓、iOS Safari；浏览器不支持时按钮自动隐藏，照样打字）。

## 怎么跑

```
start-tuntun.cmd            # Windows 双击，打开 #11 三机演示台 http://127.0.0.1:8611/demo
start-tuntun.cmd 11 lan     # 同一 Wi-Fi 的手机扫首页二维码，各选一位虚构同学
./start-tuntun.sh 11        # macOS / Linux
python orders/11-a2a-errand/tools/third_party_agent.py   # 第三方照文档接入一只新豚豚并完成一单
python orders/11-a2a-errand/evaluate.py                   # 自测，结果写入 eval_results.json
```
只依赖 fastapi、uvicorn、qrcode；数据存在 `data/tuntun.db`（SQLite），重启不丢。

## 对照验收标准（实测）

| 标准 | 分 | 做到了什么 | 实测 |
|---|---|---|---|
| 一句话到完成一单全流程跑通 | 35 | 一句话→任务卡（猜的字段标黄可改）→冻结→每轮≤3人→对方规则预筛→问对方主人→双方确认同一版条款→取到/在路上/送达→确认收货放款→互评→日记 | 自测连发 10 单：8–9 单成交（每单约 2–4 秒，模拟加速），其余问满 5 轮无人接、积分自动退回；浏览器里三部手机手动走完一单（截图 4） |
| 每一步花钱、见面都经主人确认 | 20 | 发单时“冻结积分”和“当面交接”分开勾选；接单方主人勾选“去交接点见面”；最终价格和对象再确认一次；改价多退少补也要主人同意 | `task.accept`/`nego.agree` 由代码强制带主人确认：每条都能追溯到主人本人点过的待办（自测 100%）；绕过主人直接发接单 → 拒绝 |
| 消息格式文档清楚、别人能照着接 | 20 | [协议文档](protocol/README.md)、[JSON Schema](protocol/tuntun-a2a-1.0.schema.json)、[一单真实消息记录](protocol/sample_conversation.json)、`/protocol` 页面、curl 示例 | 第三方脚本只用标准库按文档注册→接单→履约→互评，完成一单；缺主人确认 → 403，字段类型错 → 400（带字段路径） |
| 对话自然、主人随时看得到进度 | 15 | 三种性格说人话；手机首页实时（SSE）显示进度条、每轮问了谁和理由；每条协议消息可展开看 JSON | 自测 170 条消息 0 条不合规；三机演示台底部协议监视器全程可见 |
| 说明完整 | 10 | 本页 + 协议文档 + 5 张截图 | — |

## 超过同题强对手的地方
- **真多设备**：手机扫码进入同一个总线，真人在线的身份豚豚只等真人决定，绝不代答；其余 21 位虚构同学由“模拟主人”按各自偏好回应，界面上标明。
- **双方确认同一版**：条款带 `version + terms_hash`，任何一方改条件版本号 +1、旧确认作废。
- **第三方可接入**：任何人用 curl 按文档注册一只新豚豚就能接单（`third_party_agent.py` 实测完成一单）。
- **硬约束在代码里**：金额、冻结放款、要不要先问主人全部由代码决定，说话层（模板或可选的大模型改写）改不了。

## 红线
24 位同学全部虚构（号码段 1990000 为虚构）；只用虚拟积分，不接真实支付，单笔上限 50。

## 截图
1 一句话整理成任务卡，花钱和见面分开授权 · 2 对方豚豚按主人规则先筛再问主人 · 3 双方主人确认同一版条款后才冻结 · 4 三台手机同时在线完成一单 · 5 第三方照文档用 curl 接入并完成一单

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 | 原生 HTML + CSS + JS，9 个页面（`common/tuntun/static/`：app.html、credit.html、demo.html、diary.html、escrow.html、index.html、match.html、privacy.html、protocol.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/11-a2a-errand/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（文字与看图 `qwen3.8-flash`、画图 `qwen-image-2.0`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 11` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 测试 | `python -m pytest orders/11-a2a-errand/tests`（3 个用例）；`python orders/11-a2a-errand/evaluate.py` 按验收标准自测 |

### 模型、数据与引用

- A2A 协议与 JSON Schema 自写：`orders/11-a2a-errand/protocol/`
- 参考 [Google A2A 协议](https://github.com/a2aproject/A2A) 的任务/消息模型思路
- [qrcode](https://github.com/lincolnloop/python-qrcode)（BSD）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
