# #14 互评与信用规则

**一句话说明**：完成后双方互评；信用分 = 基础分 + 评价 + 履约率 + 准时率 + 经验 − 争议责任，规则全部公开，规则页显示的那份参数 JSON 就是服务端计算用的那份；5 种刷分方式自动识别，疑似刷分的评价和订单不计分，每个人都能看到自己分数的逐项来源。

## 怎么跑
`start-tuntun.cmd 14` → http://127.0.0.1:8611/credit （`?who=zhou` 直接看某人明细）。自测：`python orders/14-credit/backend/evaluate.py`。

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
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/14-credit/frontend/`：credit.html），共用资源 `common/tuntun/frontend/`（tt.css、tt.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/14-credit/backend/app.py`，共用引擎 `common/tuntun/`；本题模块 `app.py`、`evaluate.py`；51 个 REST 接口，接口文档 `http://127.0.0.1:8611/docs` |
| 数据库 | SQLite（WAL 日志）：`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/tuntun/parse.py`、`common/tuntun/persona.py`；用途：理解求助、豚豚说话；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 14` → `http://127.0.0.1:8611/`；Docker：`docker compose up -d tuntun` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 14` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/14-credit/tests`（1 个用例）；`python orders/14-credit/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `14`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 14`、macOS/Linux `./start.sh 14`（首次自动建虚拟环境并安装 `requirements-tuntun.txt（无 PyTorch）`），之后 `python run.py 14`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build tuntun`，安全组放行 `8611` 端口后访问 `http://<服务器IP>:8611/`；日志 `docker compose logs -f tuntun`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/tuntun.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/14-credit/`、`common/tuntun/` 共 12 次提交（12-18 18:06 至 12-19 04:49，UTC 时间），完整记录 `git log -- orders/14-credit common/tuntun`。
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
orders/14-credit/
├── backend/
│   ├── app.py  # #14 启动豚豚互助（#11–#16 共用一个服务），并打开本题页面 http://127.0.0.1:8611/cre
│   └── evaluate.py  # 自测：#11–#16 共用一个引擎，这里一次跑完六题的指标，结果写到各题目录的 eval_results.json（约 
├── frontend/
│   └── credit.html
├── logs/
│   └── 启动日志.log
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_14.py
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

- 信用公式公开在页面与 `common/tuntun/credit.py`，参数即服务端参数
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
