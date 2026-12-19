# #11 豚豚帮我找人带饭：A2A 互助单全流程

**一句话说明**：同学对自己的豚豚说“谁能帮我带份饭”，豚豚把话整理成任务卡，按 `tuntun-a2a/1.0` 协议每轮最多问 3 只最合适的豚豚；对方豚豚先按它主人的预设规则筛，再问主人愿不愿意接；两边主人确认同一版条款后冻结跑腿费，送到确认后放款，最后互评。三部手机扫码即可同时在线完成一单。#11–#16 共用一个引擎（`common/tuntun/`）。


**语音派单**：手机端输入框左边的 🎤，按一下直接说「谁能帮我带份饭，二食堂，十二点前送到宿舍」，识别结果填进输入框，主人看一眼再点发送（用浏览器自带语音识别：Chrome / Edge / 安卓、iOS Safari；浏览器不支持时按钮自动隐藏，照样打字）。

## 怎么跑

```
start-tuntun.cmd            # Windows 双击，打开 #11 三机演示台 http://127.0.0.1:8611/demo
start-tuntun.cmd 11 lan     # 同一 Wi-Fi 的手机扫首页二维码，各选一位虚构同学
./start-tuntun.sh 11        # macOS / Linux
python orders/11-a2a-errand/tools/third_party_agent.py   # 第三方照文档接入一只新豚豚并完成一单
python orders/11-a2a-errand/backend/evaluate.py                   # 自测，结果写入 eval_results.json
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
| 前端 `frontend/` | 原生 HTML + CSS + JS，4 个页面（`orders/11-a2a-errand/frontend/`：app.html、demo.html、index.html、protocol.html），共用资源 `common/tuntun/frontend/`（tt.css、tt.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/11-a2a-errand/backend/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`、`evaluate.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 11` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 11` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/11-a2a-errand/tests`（3 个用例）；`python orders/11-a2a-errand/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `11`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 11`、macOS/Linux `./start.sh 11`（首次自动建虚拟环境并安装 `requirements-tuntun.txt（无 PyTorch）`），之后 `python run.py 11`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build tuntun`，安全组放行 `8611` 端口后访问 `http://<服务器IP>:8611/`；日志 `docker compose logs -f tuntun`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/tuntun.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/11-a2a-errand/`、`common/tuntun/` 共 12 次提交（12-18 18:06 至 12-19 04:49，UTC 时间），完整记录 `git log -- orders/11-a2a-errand common/tuntun`。
- **最近提交**：

  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker
  - `d11443f` 12-19 04:07　全部页面接入共用界面层：明暗主题切换（右下角按钮 / Alt+T，跨页记忆）与手机端适配

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 3 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/11-a2a-errand/
├── backend/
│   ├── app.py  # #11 启动豚豚互助（#11–#16 共用一个服务），并打开本题页面 http://127.0.0.1:8611/dem
│   └── evaluate.py  # 自测：#11–#16 共用一个引擎，这里一次跑完六题的指标，结果写到各题目录的 eval_results.json（约 
├── frontend/
│   ├── app.html
│   ├── demo.html
│   ├── index.html
│   └── protocol.html
├── logs/
│   └── 启动日志.log
├── protocol/
│   ├── README.md
│   ├── sample_conversation.json
│   └── tuntun-a2a-1.0.schema.json
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_11.py
├── tools/
│   └── third_party_agent.py  # 第三方豚豚接入示例：只用 Python 标准库，严格按 tuntun-a2a/1.0 文档的 HTTP 接口，接入一只新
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

- `tuntun-a2a/1.0` 协议与 JSON Schema 自写并公开：`orders/11-a2a-errand/protocol/`，第三方照文档即可接入（`tools/third_party_agent.py`）
- [qrcode](https://github.com/lincolnloop/python-qrcode)（BSD）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
