# #26 活动布置方案智能体 · 一页说明

**一句话**：把客户发来的一段话（“12 月 20 日在主会场办开幕式，150 人，科技蓝，预算 8 万，要签到和拍照墙”）贴进来，选场地或上传平面图，点一下：约 2 秒出齐**点位图、效果图、物料清单（尺寸 / 材质 / 数量）、按价格表算的报价单**，打包成可直接发客户的方案书 PDF 和 ZIP。设计师在点位图上拖动微调，校验、清单和报价当场跟着变。

它是「蜂鸟活动工作台」的第一站：同一份项目数据接着流到 #27 报价核算、#28 施工打卡（点位码）、#29 印刷文件，不用重新录入。


**一句话改方案（先预览后落地，可撤销）**：点位图上方输入「把签到台放到入口左边，增加两个易拉宝，舞台往后移动一米，保持120个座位，总预算控制在15000以内」，先列出听懂的每一项、点位 / 座位 / 校验 / 价税合计的前后对比和金额差、新增和去掉的物料；点「确认应用」才保存，「撤销」可连退 10 步（只撤方案，现场打卡和照片不受影响）。前 / 后按舞台方向，左 / 右按观众面向舞台；推到墙外会自动收回并说明实际挪了多少；听不懂的分句原样列出、不会瞎改。规则全在本地代码（`common/fengniao/adjust.py`），不联网也能用；自测 `test_one_sentence_adjust_preview_apply_undo`。

## 怎么运行

| 系统 | 操作 |
|---|---|
| Windows 10/11 | `start.cmd 26`，浏览器打开 `http://127.0.0.1:8026/plan` |
| macOS / Linux | `./start.sh 26` 或 `python run.py 26` |

- 普通电脑即可，全程离线，不调用任何云端接口；效果图在浏览器里用 WebGL 实时渲染。
- 自带两个示例场地；价格表是自拟示例，在 #27 页面的「价格表」里可改，改完 #26 的报价立即按新价算。

## 五分钟演示

1. 点「示例：开幕式 150 人」→「生成方案」。智能体先拆出类型、人数、标题、日期、主色、风格、预算、要的东西；缺的信息列成追问，先按默认值出方案。**四样出齐计时 1.8 秒**（截图 1）。
2. 「点位图」：毫米坐标，墙、柱、门、出入口 1.5 m 净空都画出来，点位按区域编号（A 舞台区、B 观众区、C 签到区、D 导视、E 通道）。把签到拍照墙拖到门口，系统当场报「堵住出入口：C02」并标红；拖回去恢复 7/7 通过。可下载 PNG / SVG / **DXF（CAD 里接着改）**（截图 2）。
3. 换「上传我的平面图」：上传滨江多功能厅的线稿平面图，填房间实际宽度 20 m，点「识别」：墙、1 根柱、2 个门洞自动读出并换算成毫米，再贴入答谢晚宴需求，生成中国红配金的宴会方案和三维效果图（截图 3）。
4. 「效果图」：入口看舞台、舞台看观众、鸟瞰、签到区四个视角一键保存；再上传客户发来的现场照片，在照片上点 4 个角，把背景板画面透视贴上去。**每张效果图都由服务端盖上“效果示意图 · 非实景 · 尺寸以点位图为准”**（截图 4）。
5. 「报价单」：每行按价格表计价，面积到 0.01 ㎡、金额到分，小计 → 管理费 8% → 不含税合计 → 税额 6% → 价税合计 → 大写；对比客户预算，超了会列出可精简项并能一键「按预算精简」（截图 5）。「方案包」下载 ZIP。

## 两个场地各跑一遍的成品（`output/`）

| 场地 | 需求 | 结果 |
|---|---|---|
| SAIG 主会场（自拟 30×18 m，4 根柱，3 个出入口） | 开幕式 150 人，科技蓝，预算 8 万 | 33 个点位、150 座，7/7 校验通过，价税合计 35,765.96 元（叁万伍仟柒佰陆拾伍元玖角陆分），4 个视角 + 1 张现场照片合成 |
| 滨江多功能厅（上传平面图识别，20×13 m，1 根柱，2 个出入口） | 答谢晚宴 60 人，中国红配金，国潮，预算 5 万 | 35 个点位、6 桌 60 座，7/7 校验通过，价税合计 22,320.57 元，4 个视角 |

每个文件夹：`01_方案书.pdf`（封面效果图、点位图、效果图、物料画面初稿、物料清单、报价单）、`02_点位图` PNG/SVG/DXF、`03_效果图（示意）`、`04_物料清单.xlsx`、`05_报价单.xlsx`、`06_物料画面初稿`（每个印刷物料一张，尺寸与清单一致）、`project.json`。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 四样 30 分钟出齐 | 30 | 需求解析 → 布局 → 校验 → 清单 → 报价在本机毫秒级完成，三维场景按同一份毫米数据搭建，自动保存 4 个视角，方案包随时可下 | 两个示例场地在浏览器里从点击到四样出齐 **1.8 秒 / 2.1 秒**；200 个随机场地平均布局 3.5 毫秒 |
| 点位尺寸与平面图对得上 | 25 | 所有点位用毫米坐标，与场地墙、柱、门同一坐标系；7 项校验：在墙内、离柱 ≥300 mm、出入口前 1.5 m 无物料、互不重叠、高度低于层高 − 300 mm、座位 ≥ 来宾、第一排距舞台 ≥ 2 m（宴会桌椅 ≥ 1.5 m）；平面图图片可自动识别后换算毫米 | 200 个随机场地（14–40 m、0–6 根柱、1–3 个出入口、四类活动）：**192 个 7 项全过**，另 8 个是场地确实坐不下，系统明确提示“场地最多排 N 座”；画出的平面图自动识别读回尺寸、柱、门 **200/200 一致** |
| 报价按价格表无算错 | 20 | 金额全程整数“分”、四舍五入；单价取自价格表；小计、管理费、税额、价税合计、大写逐级计算 | 200 个随机方案的报价单导出 Excel 后，用 #27 的核算器（25 类检查）复核：**200/200 零错误** |
| 效果图能给客户看 | 15 | 设计稿初稿按需求的标题、日期、主色、风格自动生成，贴到三维场景的背景板、签到墙、易拉宝、吊旗、地贴上；舞台灯光、红毯路引、座椅/宴会桌；可贴到客户现场照片上 | 见截图 3、4 和 `output/*/03_效果图（示意）` |
| 说明 | 10 | 本页 | — |

复跑：`python orders/26-event-plan/backend/evaluate.py`（明细在 `eval_results.json`）；自测：`python -m pytest orders/26-event-plan/tests -q`（16 项全部通过，含“拖到门口必须报警”和“效果图必须带示意标注”）。截图：`node tools/shot26.js`。

## 红线自查：效果图标注“示意”

- 三维效果图、现场照片合成图在**服务端保存时统一加盖**“效果示意图 · 非实景 · 尺寸以点位图为准”角标和斜向“效果示意”水印，浏览器端绕不过去；pytest 检查。
- 三维视图窗口左上角常驻同一标注；方案书封面和效果图页再写一遍“效果图为示意，非实景”。
- 演示用现场照片来自公开数据集（MIT Indoor Scenes，见 `samples/来源.txt`），场地和平面图为自拟。

## 已知局限

- 平面图自动识别适合黑白线稿（墙为粗黑线）；彩色效果图式平面图、弧形墙请手动填尺寸和柱、门（界面可直接改）。
- 布局按矩形房间；异形场地先按外包矩形出方案，再在点位图上拖动调整。
- 物料画面是设计初稿，设计师上传终稿后，三维效果、#28 比对和 #29 印刷文件自动改用终稿。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/26-event-plan/frontend/`：plan.html），共用资源 `common/fengniao/frontend/`（fn.css、fn.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/26-event-plan/backend/app.py`，共用引擎 `common/fengniao/`；本题模块 `app.py`、`evaluate.py`；76 个 REST 接口，接口文档 `http://127.0.0.1:8026/docs` |
| 数据库 | SQLite（WAL 日志）：`data/fengniao/fengniao.db`（项目、保存记录，`common/fengniao/store.py`）+ `data/fengniao/projects/` 图片与导出 |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/fengniao/adjust.py`、`common/fengniao/planner.py`、`common/fengniao/routes_quote.py`、`common/fengniao/routes_site.py`；用途：改方案、整改说明、现场照片复核、读需求；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 26` → `http://127.0.0.1:8026/`；Docker：`docker compose up -d fengniao` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 26` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/26-event-plan/tests`（10 个用例）；`python orders/26-event-plan/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `26`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 26`、macOS/Linux `./start.sh 26`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 26`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build fengniao`，安全组放行 `8026` 端口后访问 `http://<服务器IP>:8026/`；日志 `docker compose logs -f fengniao`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/fengniao/fengniao.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/26-event-plan/`、`common/fengniao/` 共 19 次提交（12-18 15:25 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/26-event-plan common/fengniao`。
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
orders/26-event-plan/
├── backend/
│   ├── app.py  # #26 活动布置方案智能体 — 蜂鸟活动工作台（与 #26–#29 共用同一份项目数据）。运行：python run.p
│   └── evaluate.py  # #26 self-evaluation: run the planning agent on 200 random ve
├── frontend/
│   └── plan.html
├── logs/
│   └── 启动日志.log
├── output/  （43 个文件）
├── samples/  （5 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_26.py  # Acceptance self-checks for #26 (run: python -m pytest orders
├── README.md
├── eval_results.json
└── 一页说明.pdf

common/fengniao/   （本题共用引擎）
├── frontend/
│   ├── vendor/  （3 个文件）
│   ├── fn.css
│   └── fn.js
├── __init__.py
├── adjust.py  # 一句话改方案（#26）：先预览改动和金额差，确认后才落地，可以撤销。
├── art.py  # Design drafts (设计稿初稿) for every printed point, drawn from th
├── catalog.py  # Example price list (示例价格表, 自拟) and the material catalogue ev
├── drawing.py  # Point plan (点位图) drawn once as primitives in millimetres, th
├── fonts.py  # Find a Chinese-capable font on Windows, macOS or Linux (noth
├── money.py  # Money in integer fen (分), RMB uppercase (大写) both ways. No f
├── planner.py  # The layout agent of #26: brief text -> structured needs -> p
├── prepress.py  # #29 设计稿一键出印刷文件: size table + design files -> one print-ready
├── pricebook.py  # 企业物料库（价格表）导入 / 导出 / 版本备份（#26 出报价、#27 核对共用同一张）。
├── quote_check.py  # #27 报价单核算：读任意版式的报价单（xlsx / csv），逐格复算，找出错漏并给出修正值。
├── routes_plan.py  # #26 extras: saved 3D renders, venue photos with the design c
├── routes_print.py  # #29 routes: size table + designs -> print PDFs, read back an
└── … 另有 7 项
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：改方案、整改说明、现场照片复核、读需求；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 布局智能体自写（`common/fengniao/planner.py`）：约束摆放 + 7 项场地校验
- [ReportLab](https://www.reportlab.com/)（BSD）：方案书 PDF
- [openpyxl](https://openpyxl.readthedocs.io/)（MIT）：物料清单、报价单
- 点位图输出 PNG / SVG / DXF（DXF 自写，CAD 可打开）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
