# #28 施工进度和现场验收打卡 · 一页说明

**一句话**：每个点位贴一张二维码，师傅用手机相机扫码、拍一张照，两步完成打卡；系统当场把照片和这个点位的设计稿比对，标出「一致 / 颜色不符 / 画面不符 / 装错物料」，负责人在电脑上看到按施工队、区域汇总的进度表和点位图，一键导出 Excel 或生成发微信群的日报图片。

点位、物料和设计稿直接来自 #26 生成的方案（蜂鸟活动工作台，#26–#29 共用一份项目数据），不用重新录入。

## 怎么运行

| 系统 | 操作 |
|---|---|
| Windows 10/11 | `start.cmd 28`，浏览器打开 `http://127.0.0.1:8028/site` |
| macOS / Linux | `./start.sh 28` 或 `python run.py 28` |
| 手机扫码打卡 | 先设 `SAIG_HOST=0.0.0.0`（Windows：`set SAIG_HOST=0.0.0.0`）再启动，手机连同一 Wi-Fi，扫看板右上角的二维码 |

- 普通电脑即可，比对一张照片平均 0.44 秒（CPU）。全程离线，不调用任何云端接口。
- 首次启动自带两个示例项目（SAIG 主会场开幕式、滨江多功能厅答谢会），`python orders/28-site-checkin/backend/seed_demo.py` 可灌入一批演示打卡。

## 五分钟演示

1. 打开看板：完成率、已完成、待确认、不符、未开始五个数字，点位图上每个点位按状态着色，点任一点位看历次照片和比对结果（截图 1）。
2. 点「打印点位码」得到 A4 PDF，每页 12 个点位码。手机扫 D02 的码 → 页面直接显示该点位的设计稿 → 点「拍照打卡」拍一张，自动上传比对：**扫码、拍照，共 2 步**（截图 2）。没有点位码时也可在手机页列表里选点位，3 步。
3. 拍一张颜色印错的易拉宝：当场显示「颜色不符，色差 46（允许 14），请核对印刷文件」，点位变红进入「不符待整改」，师傅整改后点「整改后重拍」（截图 3）。
4. 把签到拍照墙的画面装到别的点位：系统不只说“不符”，而是指出「装错物料：照片里是 签到拍照墙（QDQ-01）」（截图 4）。
5. 负责人点「现在截止核对」：仍未打卡的点位标为「缺项」；「导出进度表 Excel」按施工队 / 区域汇总并列出每个点位的状态、时间、师傅、备注；「生成日报图片」得到一张手机竖屏图片，直接发给负责人（截图 5）。负责人也可对任何点位「确认完成 / 退回整改」并写备注。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 打卡 ≤3 步 | 30 | 点位二维码带项目、口令和点位编号；手机页打开即定位到该点位；拍照后自动上传，不用再点提交；师傅名字记在手机上 | 扫码 → 拍照，**2 步**；无码时选点位 → 拍照，3 步 |
| 进度表正确 | 30 | 每个点位取最新一次有效打卡定状态；负责人改判优先；截止后未打卡记缺项；按施工队和区域汇总 | pytest 覆盖状态推导与负责人改判、截止后缺项、按队 / 区域汇总数字、扫码打卡全流程、无口令拒绝访问、点位码 PDF 解码回点位（`python -m pytest orders/28-site-checkin/tests -q` 全部通过） |
| 识别明显与效果图不符 | 20 | 先查模糊 / 过暗 / 过曝；再用 SIFT 特征 + RANSAC 单应在照片里找到设计稿，透视对齐后比颜色（Lab 色度差中位数）和结构（对齐灰度相关）；本点位找不到时，在项目其他印刷画面里找，认出装错的是哪件 | 378 张合成照片（下表）：正确安装全部判「一致」，误报 0；画面不对、颜色不对、装错物料合计 99.2% 被拦下，没有一张被误判为「一致」；装错物料 100% 指名是哪件 |
| 说明 | 20 | 本页 | — |

比对测试集（`python orders/28-site-checkin/backend/evaluate.py`，明细在 `eval_results.json`）：用两个示例项目的设计稿，透视贴进 COCO 公开实拍照片，随机倾斜 ±25°、缩放、透视、光照、偏色、模糊、噪声、JPEG 压缩。

| 情况 | 张数 | 结果 |
|---|---|---|
| 正确安装 | 84 | 84 判「一致」（100%），0 张误报 |
| 装错物料（换成本项目另一件画面） | 84 | 84 判「装错物料」，且全部说对了是哪一件 |
| 颜色印错（色相整体偏移） | 84 | 76 判「颜色不符」，8 判「装错物料」（同主题画面配色接近），全部被拦下 |
| 墙上什么都没装 | 84 | 82 判「画面不符」，2 判「请重拍」 |
| 拍糊了 | 42 | 32 提示「请重拍」，8 张仍能认出判「一致」，2 张判不符 |

平均 441 毫秒 / 张，95% 在 681 毫秒内。注意：这是合成照片，不是现场实拍；现场光照更复杂，阈值可在 `site_check.py` 顶部调整。

## 红线自查：照片只用于项目内部

- 照片只存本机 `data/fengniao/projects/<项目>/photos/`，不上传任何第三方；`data/` 不进代码仓库。
- 手机页和照片地址都要带项目口令（每个项目随机生成），只拿到点位编号打不开；照片角落自动加「点位 · 时间 · 师傅 · 仅限项目内部」水印。
- 只读进度链接不含照片原图。仓库里的演示照片全部是程序合成，没有真实施工现场照片。

## 已知局限

- 舞台、座椅、签到台这类没有印刷画面的点位，只做照片质量检查后存档，状态为「待确认」，需负责人看照片确认，不做自动判断。
- 画面相近的同主题物料（同一套配色的易拉宝和门型展架）在严重偏色时可能被说成装错物料，但不会被放过。
- 手机扫码需要电脑和手机在同一 Wi-Fi，并用 `SAIG_HOST=0.0.0.0` 启动；会场网络隔离客户端时可用手机热点。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，2 个页面（`orders/28-site-checkin/frontend/`：m.html、site.html），共用资源 `common/fengniao/frontend/`（fn.css、fn.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/28-site-checkin/backend/app.py`，共用引擎 `common/fengniao/`；本题模块 `app.py`、`evaluate.py`、`seed_demo.py`；76 个 REST 接口，接口文档 `http://127.0.0.1:8028/docs` |
| 数据库 | SQLite（WAL 日志）：`data/fengniao/fengniao.db`（项目、保存记录，`common/fengniao/store.py`）+ `data/fengniao/projects/` 图片与导出 |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/fengniao/adjust.py`、`common/fengniao/planner.py`、`common/fengniao/routes_quote.py`、`common/fengniao/routes_site.py`；用途：改方案、整改说明、现场照片复核、读需求；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 28` → `http://127.0.0.1:8028/`；Docker：`docker compose up -d fengniao` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 28` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/28-site-checkin/tests`（11 个用例）；`python orders/28-site-checkin/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `28`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 28`、macOS/Linux `./start.sh 28`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 28`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build fengniao`，安全组放行 `8028` 端口后访问 `http://<服务器IP>:8028/`；日志 `docker compose logs -f fengniao`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/fengniao/fengniao.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/28-site-checkin/`、`common/fengniao/` 共 20 次提交（12-18 15:25 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/28-site-checkin common/fengniao`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 11 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/28-site-checkin/
├── backend/
│   ├── app.py  # #28 施工进度和现场验收打卡 — 蜂鸟活动工作台（与 #26–#29 共用同一份项目数据）。运行：python run
│   ├── evaluate.py  # #28 evidence: how well the photo check tells "装好了" from "不符"
│   └── seed_demo.py  # Fill the demo project with check-ins through the real API, f
├── frontend/
│   ├── m.html
│   └── site.html
├── logs/
│   └── 启动日志.log
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_28.py  # #28 self-checks: photo verdicts, status rules, progress tabl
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

- 现场照片比对自写（`common/fengniao/site_check.py`）：与方案画面稿做颜色、构图比对
- [qrcode](https://github.com/lincolnloop/python-qrcode)（BSD）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
