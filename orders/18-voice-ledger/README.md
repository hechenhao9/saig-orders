# #18 店主语音记账和备料建议 · 一页说明

**一句话**：老板收工后对着电脑说一句「今天进了二十斤猪肉末花了三百二，外卖平台进账八百五」，本机离线听懂，拆成一笔一笔的账，老板看一眼点「确认入账」就记好了。系统自动出日报、周报（可导出 Excel），并按本店自己的销量和明天的天气给出备料清单，每一项都写明是怎么算出来的。

它是「陶仙居小店后台」的一部分：#17 扫码点单、#18 语音记账、#19 评价回复、#20 海报、#21 复购助手共用同一份本地数据 `data/shop.db`。扫码下的单自动算进收入，不用再口述；口述只记扫码以外的钱（现金、外卖平台进账、进货、房租水电等）。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows | `start.cmd 18`，浏览器自动打开 `http://127.0.0.1:8018/admin/ledger` |
| macOS / Linux | `./start.sh 18` 或 `python run.py 18` |

- 第一次打开先设店主密码。账本只有店主登录后能看，数据只存在本机 `data/shop.db`，不上传任何服务器。
- 语音识别完全在本机：sherpa-onnx + Paraformer 中文模型。仓库自带小模型（82 MB）；第一次启动会在后台自动下载更准的大模型（243 MB，huggingface.co 不通时自动换 hf-mirror.com），下好后自动切换，下不了就继续用小模型。`SHOP_OFFLINE=1` 可关闭下载。
- 普通 CPU 即可：一句 5–8 秒的话识别约 0.2 秒。
- 电脑上直接点「点我开始说」录音（浏览器会问一次麦克风权限）。手机通过 Wi-Fi 打开时浏览器不允许 http 页面用麦克风，这时点文字框、用手机输入法自带的语音键说话，效果一样；也可以上传手机录好的录音文件。
- 天气：联网时自动取 Open-Meteo 的明日预报（门店经纬度在总览页设置）；不联网时在下拉框里手选。

## 五分钟演示

1. 点「点我开始说」，说「今天进了二十斤猪肉末花了三百二，外卖平台进账八百五，鸡蛋两板一共三十六块」：0.4 秒后出现 3 张待确认的账，每个字段都能改，点「确认入账（3 笔）」才写入（截图 1）。
2. 「识别自测」页：30 条测试录音逐句显示原话、听成了什么、拆出的账和对错（截图 2）。
3. 「日报」：收入分「扫码点单（自动进账）」和「口述/手记」两栏，支出按类别，卖得最多的菜，和上周同一天对比（截图 3）。
4. 「周报」：每天收支、毛利，对比上周同期，点「导出 Excel」得到带公式核对的表格（截图 4）。
5. 「明天备料」：每种原料建议进多少、大约花多少钱，旁边一句话写清依据：每道菜明天预计卖多少（近 4 个同星期几平均与近 7 天平均按 6:4 合成，再乘本店历史上同类天气的销量系数）→ 按配方折成原料 → 加余量 → 减库存 → 按进货单位取整（截图 5）。可打印成进货单。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 10 句语音记账准确 ≥9 句 | 40 | 本机 Paraformer 识别 → 规则解析：中文数字（三十二、两百五、十八块五、三斤半）、一句多笔、收入/支出判断、按拼音模糊匹配菜名和原料（识别常把「碗」写成「万」、「籽」写成「子」，会自动纠正）、单价和总价区分、今天/昨天/前天；任何一笔都要店主确认才入账 | 30 条合成录音（30 种人声、语速 0.9–1.1、加底噪）：**大模型 28/30 句全对（93.3%），前 10 句 9/10**；33 笔账 31 笔对；小模型 26/30（86.7%）。同样 30 句直接打字解析 30/30。识别平均 0.17 秒/句 |
| 日报周报正确 | 25 | 收入 = 扫码点单实收 + 口述/手记收入；支出 = 口述/手记支出；毛利 = 收入 − 支出；对比上周同期 | 自测把日报、周报每个数字和直接写 SQL 算出的结果逐项比对，一致；Excel 导出读回核对一致 |
| 备料建议说得出理由 | 20 | 每一项都写明：用了哪几天的历史、天气系数从本店多少天的数据学来、配方用量、余量、库存、取整单位 | 自测检查每一行都有理由且数字能对上；改库存盘点后建议量随之变化 |
| 说明 | 15 | 本页 + 5 张截图 | — |

复跑：`python orders/18-voice-ledger/backend/evaluate.py`（结果写入 `eval_results*.json`）；自测 `python -m pytest orders/18-voice-ledger/tests -q`（19 项全部通过）。

**要说清楚的地方**：测试录音是用语音合成生成的（`o18_make_samples.py`，sherpa-onnx 中英 VITS 模型），不是真人录音；解析规则是参照这 30 句的说法写的，所以「打字解析 30/30」不代表陌生说法也全对。现场导师真人说话可能出现听错，界面上每笔都可改，确认前不会入账。错的 2 句是把「卖了八份单人套餐」听成「买了八分带人头三」、把「一斤十六」听成「一斤石榴」。

## 红线自查：账目数据只存在店主自己的账户

- 账本相关的页面和接口全部要店主密码登录，没登录访问一律 401（自测覆盖）；顾客扫码点单只能看到菜单和自己的订单。
- 语音在本机识别，录音不上传；账目只写入本机 SQLite 文件，可随时复制备份。
- 可选的大模型下载只下载模型文件，不上传任何内容。

## 数据与许可

- 30 天流水为模拟数据：订单来自 `common/shop/demo.py`，进货支出由本模块按订单量生成，均标记「模拟」，在总览页一键清除。
- 语音识别：sherpa-onnx（Apache-2.0）；Paraformer 中文模型（FunASR 发布，k2-fsa 转为 ONNX，模型页标注 Apache-2.0）。
- 天气：Open-Meteo（CC BY 4.0，非商用免费，商用需按其条款）。
- 代码 AGPL-3.0，与仓库一致。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/18-voice-ledger/frontend/`：ledger.html），共用资源 `common/shop/frontend/`（店主登录、后台框架）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/18-voice-ledger/backend/app.py`，共用引擎 `common/shop/`；本题模块 `app.py`、`evaluate.py`、`get_asr_large.py`、`o18_asr.py`、`o18_ledger.py`、`o18_llm.py`、`o18_make_samples.py`、`o18_parse.py`、`routes.py`；27 个 REST 接口，接口文档 `http://127.0.0.1:8018/docs` |
| 数据库 | SQLite（WAL 日志）：`data/shop.db`（菜单、订单、会员、记账，#17–#21 共用，`common/shop/db.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/18-voice-ledger/backend/o18_llm.py`；用途：语音记账解析；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 18` → `http://127.0.0.1:8018/`；Docker：`docker compose up -d shop18` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 18` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/18-voice-ledger/tests`（10 个用例）；`python orders/18-voice-ledger/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `18`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 18`、macOS/Linux `./start.sh 18`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 18`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build shop18`，安全组放行 `8018` 端口后访问 `http://<服务器IP>:8018/`；日志 `docker compose logs -f shop18`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/shop.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/18-voice-ledger/`、`common/shop/` 共 14 次提交（12-18 15:16 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/18-voice-ledger common/shop`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 10 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/18-voice-ledger/
├── backend/
│   ├── app.py  # #18 店主语音记账和备料建议 — 启动小店后台并打开记账页（http://127.0.0.1:8018/admin/l
│   ├── evaluate.py  # 语音记账准确率：samples/ 里每条录音 → 本机识别 → 拆账，和标准答案逐笔比对。
│   ├── get_asr_large.py  # 可选：下载更准的中文语音识别大模型（Paraformer-zh int8，243 MB），放到 models/asr-p
│   ├── o18_asr.py  # 本机离线语音识别：sherpa-onnx + Paraformer 中文小模型（models/asr-paraforme
│   ├── o18_ledger.py  # 账本、日报周报、备料建议。数据全部在本机 data/shop.db（只有店主登录后能看）。
│   ├── o18_llm.py  # 可选：本地规则没把握时，用店主自己配置的大模型（OpenAI 兼容接口）再解析一次。
│   ├── o18_make_samples.py  # 生成测试录音：用 sherpa-onnx 的中文语音合成（vits-zh-hf-fanchen-C，187 种不同人声）
│   ├── o18_parse.py  # 把一句口语记账（语音识别的结果或手打的字）拆成账目。
│   └── routes.py  # #18 店主语音记账和备料建议 — routes mounted into the shared shop app (o
├── frontend/
│   ├── ledger.css
│   ├── ledger.html
│   └── ledger.js
├── logs/
│   └── 启动日志.log
├── samples/  （32 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_18.py  # #18 自测：python -m pytest orders/18-voice-ledger/tests -q
├── README.md
├── eval_results.json
├── eval_results_large.json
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

- 本机模型：sherpa-onnx + Paraformer 中文语音识别（本机离线），在本机 CPU 推理，不上传数据
- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：语音记账解析；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）：本机离线语音识别
- [Paraformer 中文模型](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14)（FunASR 发布，k2-fsa 转 ONNX，Apache-2.0）
- [vits-zh-hf-fanchen-C](https://huggingface.co/csukuangfj/vits-zh-hf-fanchen-C)：只用于合成 30 句测试录音
- [Open-Meteo](https://open-meteo.com/)（CC BY 4.0）：天气，用于备料建议
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Gao Z. et al. Paraformer: Fast and Accurate Parallel Transformer for Non-autoregressive End-to-End Speech Recognition. Interspeech 2022.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
