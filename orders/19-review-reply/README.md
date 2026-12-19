# #19 外卖评价回复助手 · 一页说明

**一句话**：把美团、饿了么、大众点评的评价贴进来或导入表格，自动分成好评 / 中评 / 差评并标出问题（口味、分量、等待、包装、卫生……），为每条写一份引用顾客原话、说清具体改进的回复草稿；新差评一进来就弹窗、响铃、发桌面通知；任何回复都要店主看过、点「确认发出」才会发出，回复里带顾客手机号、地址、订单号的一律拦住。

它是「陶仙居小店后台」的一部分：#17 扫码点单、#18 语音记账、#19 评价回复、#20 海报、#21 复购助手共用同一份本地数据 `data/shop.db`。在后台任何一页开着，差评提醒都能收到。


**平台规则拦截**：回复里出现引导加微信/QQ、好评返现或送东西换好评、要求顾客删改差评、刷好评，检查区标红「违反平台规则，不能发」，确认按钮变灰，服务端也拒绝发出（自测 `test_platform_rule_violations_blocked`）。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows | `start.cmd 19`，浏览器自动打开 `http://127.0.0.1:8019/admin/reviews` |
| macOS / Linux | `./start.sh 19` 或 `python run.py 19` |

- 第一次打开先设店主密码，只有店主能进。
- 第一次启动会在后台下载点评情感模型（约 400 MB，只需一次，huggingface.co 不通时自动换 hf-mirror.com），下载期间和下载失败时只用规则引擎，页面右下「设置」显示模型状态。模型用 numpy 直接推理，不需要装 PyTorch。
- 可选：设置环境变量 `SHOP_LLM_BASE_URL / SHOP_LLM_API_KEY / SHOP_LLM_MODEL`（任何 OpenAI 兼容接口，如 DeepSeek）后，草稿多一个「用大模型润色」按钮；不设也完全能用。

## 五分钟演示

1. 点「载入 50 条示例评价（模拟）」或粘贴几行评价（可带星级），自动分类、标出问题标签；上方统计待回复、差评待回复、紧急（食品安全）条数和差评回复用时（截图 1）。
2. 另开一个页面新增一条「面里有一小块塑料片」的差评：当前页右上角立刻弹出红色「紧急差评」提醒，同时响铃和桌面通知（截图 2）。
3. 点一条「等了一个多小时才到，面全坨了」：草稿引用「等了一个多小时才到」，写明出餐和外卖分装的具体改法；可切换亲切 / 正式 / 简短，或「换一种说法」（截图 3）。
4. 在草稿里加上顾客手机号：下方立即提示「有顾客信息，不能发」，确认按钮变灰；服务端也会再查一遍拒绝（截图 4）。
5. 点「确认发出」：回复复制到剪贴板并打开对应平台商家后台，状态变为已回复，记下等了多久（截图 5）。分错的评价点「好评 / 中评 / 差评」一键改正。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 分类准确 ≥90% | 35 | 两路独立判断再合议：① 自写规则引擎（否定、转折「但是 / 就是 / 可惜」、反讽句式、菜品问题词、星级）；② 大众点评评论训练的 RoBERTa 情感模型（uer/roberta-base-finetuned-dianping-chinese）；用一个很小的逻辑回归把两路合成三分类。两路分歧大或把握低时标「待你确认」 | **冻结盲测集 108 条（从未用于训练和调参，SHA256 锁定）：94.4%**；好评召回 92.7%、中评 100%、差评 91.2%；反讽 4/6、褒贬混合 4/6；2 条差评被判成好评（都是反讽）；5 条交店主确认，这 5 条里没有判错的。只用规则引擎时 67.6% |
| 回复得体不套话 | 30 | 草稿引用顾客原话；每个投诉方面配一条具体改进（不是「我们会改进」）；好评感谢具体的点；禁用「亲亲 / 感谢您的支持 / 我们会继续努力」等套话；同一天的回复开头不重复 | 自测：3 种语气的草稿都不含禁用套话，投诉草稿都引用了顾客说的问题；见截图 3、5 |
| 店主确认才发出 | 20 | 唯一的发出接口要求 `confirm: true` 和店主登录；发出前再查顾客信息；没有定时、自动、批量发送 | 自测：不带确认、确认值不是 true 都被拒；静态检查全部代码，只有「确认发出」和载入示例两处会把状态写成已回复；带手机号的回复被拒 |
| 说明 | 15 | 本页 + 5 张截图 | — |

复跑：`python orders/19-review-reply/backend/evaluate.py`（盲测集，先校验 SHA256）；`--dev` 看开发集。自测：`python -m pytest orders/19-review-reply/tests -q`（8 项全部通过）。

**测试集是怎么来的，如实说明**：所有评价都是我们自己写的模拟评价。第一套测试集（136 条）测过一轮后用来调规则，转成了开发集（不再作为成绩）；第二套（117 条）用来挑合议层的参数，合议准确率 84.6%；最后一套 108 条写好后锁定，没有再调任何东西，94.4% 是这一套的成绩。

## 红线自查

- **不生成假评价、不刷好评**：工具只读入顾客已经写下的评价并帮店主回复，没有生成评价、批量好评的功能；50 条示例评价全部标「模拟」，可一键清除。
- **回复不得泄露顾客信息**：草稿生成时就去掉手机号、地址、订单号、身份证号、昵称；发出前前端和服务端各查一次，查到就拒绝发出（自测覆盖：顾客自己在评价里留了手机号，草稿里也不会出现）。
- **不自动发出**：外卖平台的商家回复接口需要门店自己在平台开放平台申请；本工具点「确认发出」时把回复复制好并打开商家后台，店主粘贴即可。门店有接口时可在设置里填转发地址，同样只在店主确认后调用。

## 数据与许可

- 评价全部为模拟数据（`data/*.jsonl`），不含真实顾客信息。
- 情感模型：uer/roberta-base-finetuned-dianping-chinese（UER-py 发布；模型页未标注许可，UER-py 代码为 Apache-2.0，商用前请向作者确认），首次运行时下载到本机 `data/models/`，仓库只带几十 KB 的合议层权重 `data/head.npz`。
- 代码 AGPL-3.0，与仓库一致。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/19-review-reply/frontend/`：reviews.html），共用资源 `common/shop/frontend/`（店主登录、后台框架）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/19-review-reply/backend/app.py`，共用引擎 `common/shop/`；本题模块 `app.py`、`evaluate.py`、`o19_classify.py`、`o19_head.py`、`o19_judge.py`、`o19_model.py`、`o19_reply.py`、`routes.py`；26 个 REST 接口，接口文档 `http://127.0.0.1:8019/docs` |
| 数据库 | SQLite（WAL 日志）：`data/shop.db`（菜单、订单、会员、记账，#17–#21 共用，`common/shop/db.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/19-review-reply/backend/o19_reply.py`；用途：评价回复草稿；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 19` → `http://127.0.0.1:8019/`；Docker：`docker compose up -d shop19` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 19` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/19-review-reply/tests`（9 个用例）；`python orders/19-review-reply/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `19`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 19`、macOS/Linux `./start.sh 19`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 19`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build shop19`，安全组放行 `8019` 端口后访问 `http://<服务器IP>:8019/`；日志 `docker compose logs -f shop19`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/shop.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/19-review-reply/`、`common/shop/` 共 15 次提交（12-18 15:16 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/19-review-reply common/shop`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 9 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/19-review-reply/
├── backend/
│   ├── app.py  # #19 外卖评价回复助手 —— 小店后台的一部分（与 #17 #18 #20 #21 共用 data/shop.db）。
│   ├── evaluate.py  # #19 分类准确率：在冻结的测试集上跑（写规则之前就写好并锁定，SHA256 校验，防止事后改题）。
│   ├── o19_classify.py  # 评价分类：规则引擎（评委一）+ 点评情感模型（评委二）合议，分好评 / 中评 / 差评，并标出问题方面和紧急程度。
│   ├── o19_head.py  # 合议层：把"规则引擎的判断和计数"与"点评模型的句向量"拼起来，用一个很小的三分类器（逻辑回归）给出好 / 中 / 差。
│   ├── o19_judge.py  # 一次给一批评价下结论：规则引擎 + 点评模型 + 合议层；星级（有的话）和食品安全词做最后把关。
│   ├── o19_model.py  # 第二位"评委"：在大众点评餐饮评价上训练的中文 RoBERTa 情感模型（uer/roberta-base-finetu
│   ├── o19_reply.py  # 回复草稿：引用顾客说的具体那句话，按问题方面给出具体做法；三种语气；换说法不重样。
│   └── routes.py  # #19 外卖评价回复助手：读入评价 → 分好 / 中 / 差 → 写回复草稿 → 店主确认后才发出；差评即时提醒。
├── data/  （6 个文件）
├── frontend/
│   ├── alert.js
│   └── reviews.html
├── logs/
│   └── 启动日志.log
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_19.py  # #19 自测：分类、回复不套话、顾客信息拦截、只有店主确认才发出、差评即时推送。
├── README.md
├── eval_results.json
├── eval_results_t1.json
├── eval_results_test2_set.json
└── 一页说明.pdf

common/shop/   （本题共用引擎）
├── fonts/
│   ├── MaShanZheng.ttf
│   ├── NotoSansSC.ttf
│   ├── NotoSerifSC.ttf
│   └── ZCOOLXiaoWei.ttf
├── frontend/
│   ├── admin.html
│   ├── login.html
│   ├── shop.css
│   └── shop.js
├── __init__.py
├── app.py  # One local web app for the whole shop: customers' phones, the
├── db.py  # 陶仙居小店后台的共享数据：菜单、订单、会员、记账都在同一个本地 SQLite 文件里（data/shop.db）。
└── demo.py  # 模拟数据：30 天订单流水、天气、会员（全部 demo=1，后台一键清除，换成真实经营数据）。
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：uer/roberta-base-finetuned-dianping-chinese（评价情感）+ 本仓库训练的合议层 `data/head.npz`，在本机 CPU 推理，不上传数据
- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：评价回复草稿；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- [uer/roberta-base-finetuned-dianping-chinese](https://huggingface.co/uer/roberta-base-finetuned-dianping-chinese)（UER-py，Apache-2.0 代码）：评价情感，首次运行下载到本机
- 仓库只带自训合议层权重 `data/head.npz`；评价全部为模拟数据
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Zhao Z. et al. UER: An Open-Source Toolkit for Pre-training Models. EMNLP-IJCNLP 2019 (Demo).

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
