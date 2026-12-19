# #16 豚豚性格和“豚豚日记”

**一句话说明**：主人给豚豚选性格（元气豚 / 温柔豚 / 酷酷豚），之后它对主人、对别的豚豚说的每一句话都保持这个风格；每单结束后，两只豚豚各自把商量的过程写成日记，每句都能点回对应的原始协议消息；日记一键生成分享图（三种模板，自动脱敏）。

## 怎么跑
`start-tuntun.cmd 16` → http://127.0.0.1:8611/diary ；手机端「我的 → 豚豚性格」切换、「日记」查看。自测：`python orders/16-persona-diary/backend/evaluate.py`。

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
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/16-persona-diary/frontend/`：diary.html），共用资源 `common/tuntun/frontend/`（tt.css、tt.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/16-persona-diary/backend/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`、`evaluate.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 16` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 16` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/16-persona-diary/tests`（1 个用例）；`python orders/16-persona-diary/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `16`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 16`、macOS/Linux `./start.sh 16`（首次自动建虚拟环境并安装 `requirements-tuntun.txt（无 PyTorch）`），之后 `python run.py 16`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build tuntun`，安全组放行 `8611` 端口后访问 `http://<服务器IP>:8611/`；日志 `docker compose logs -f tuntun`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/tuntun.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/16-persona-diary/`、`common/tuntun/` 共 12 次提交（12-18 18:06 至 12-19 04:49，UTC 时间），完整记录 `git log -- orders/16-persona-diary common/tuntun`。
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
orders/16-persona-diary/
├── backend/
│   ├── app.py  # #16 启动豚豚互助（#11–#16 共用一个服务），并打开本题页面 http://127.0.0.1:8611/dia
│   └── evaluate.py  # 自测：#11–#16 共用一个引擎，这里一次跑完六题的指标，结果写到各题目录的 eval_results.json（约 
├── frontend/
│   └── diary.html
├── logs/
│   └── 启动日志.log
├── samples/  （3 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_16.py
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

- 性格与日记生成：`common/tuntun/persona.py`；日记每句链接到原始协议消息
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
