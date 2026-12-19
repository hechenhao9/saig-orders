# #10 统一预警看板与人工复核闭环 · 一页说明

**一句话**：#01–#09 各题写入同一个本机提示台账（`data/saig.db`），本看板把它们汇到一处：**离线示意地图点位、提示列表、截图三者联动**；每条提示有「确认 / 误报 / 已处置」三个按钮，每次操作记下谁、何时、从什么状态改到什么状态、写了什么，记录**只能追加、不能修改或删除**，并用 SHA-256 前后串链校验；**值班日报自动生成**（网页可打印成 PDF，另存 CSV 和 Markdown）；电脑、**手机扫码**、**大屏（不显示截图）**三种界面实时同步。系统不做人脸识别、不输出身份信息、不自动定性或处置。

## 怎么运行

| 场景 | 操作 |
|---|---|
| 只在本机用 | `python run.py 10`（Windows 双击 `start.cmd 10`），打开 `http://127.0.0.1:8010/` |
| 手机联动 | `python run.py 10 lan`，电脑点「📱 手机联动」，手机连同一 Wi-Fi 扫码即可复核（需六位联动码，码在二维码里；仅在可信的自用局域网使用） |
| 演示数据 | `python orders/10-board/backend/make_demo.py --n 70 --clear-demo`：生成一天的演示提示（图片取自各题公开数据集样例，盖“演示数据”水印，demo=1，可一键过滤） |
| 人工登记 | 点「＋ 人工登记」录入值班电话、巡逻上报等线索（来源、点位、等级、内容、可附截图），同样进入复核流程 |
| 真实接入 | 同时运行 #01/#02/#03/#05… 任意一题，它们产生的提示直接写入同一台账，看板 1 秒内出现并弹出“收到新提示”；其他系统可 `POST /api/ingest` 推送（JSON + 可选 base64 截图） |

普通电脑即可（纯网页 + SQLite，不需要 GPU、不联网）。页面：`/` 值班电脑，`/m` 手机，`/screen` 大屏，`/report` 日报。

## 五分钟演示

1. 打开看板：左边地图上每个点位显示提示数，红/橙/黄表示有待复核的高/较高/一般等级提示并闪烁，绿色表示已全部复核。点「步行街中段」，列表只剩该点位，点任一条，右侧出现截图和判断依据，地图上该点位加蓝圈（截图 1）。
2. 筛「待复核」，选一条，填值班员和意见，按「确认」（或键盘 1）；再按「已处置」并写处置记录。处置记录里能看到「自动生成 → 待复核 → 确认 → 已处置」每一步的人、时间、设备和校验值（截图 2）。
3. 点「📱 手机联动」，手机扫码进入 390 px 复核页，大按钮一键确认/误报；手机提交后电脑端列表、地图、计数实时刷新（截图 3）。
4. 点「🖥 大屏」：深色态势屏，只显示计数、点位、分时柱图和文字流水，**不显示任何截图**，适合放在公共区域（截图 4）。
5. 点「📄 值班日报」：自动汇总当天总数、复核率、各题误报率、处置记录、交班待复核、记录完整性校验，可打印 / 存 PDF / 导出 CSV（截图 5）。服务运行时每 10 分钟把今天和昨天的日报写到 `data/reports/`。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 地图点位、列表、截图三者联动 | 30 | 点点位 → 列表筛选；点列表 → 截图详情 + 地图高亮；点题号柱 / 计数卡 → 列表筛选；新接入的摄像头自动放到“未标定点位”栏，按住 Alt 拖到实际位置并保存 | 截图 1；测试 `test_state_has_cameras_and_alert`、`test_unknown_camera_gets_a_map_slot` |
| 复核和处置记录完整、可追溯 | 30 | 状态机：待复核→确认/误报，确认→已处置，确认/误报可“退回”但必须写原因；已处置后不可再改。每次操作追加一行（操作人、时间、设备、前后状态、意见），数据库触发器禁止 UPDATE/DELETE，每行含上一行的 SHA-256，绕过触发器改一行也能被校验发现 | 9 项自测全部通过；`test_audit_append_only_and_tamper_detected` 实测：改动第 2 行后校验指出“第 2 条起被改动” |
| 日报自动生成 | 15 | 网页打印/存 PDF，导出 Excel（概况、分题统计、明细、处置记录四张表）、CSV、Markdown；按自然日汇总：总数、各状态、各题误报率（≥30% 提示调参）、峰值时段、最多点位、首次复核中位时长、处置记录、交班待复核（按等级）、完整性校验，附签字栏 | 截图 5；`test_report_numbers` 校验数字、CSV 行数和 Markdown 表格 |
| 大屏和手机都能用 | 15 | 电脑三栏（≥1250 px）自动折成两栏/一栏；手机 390 px 专用页（底部大按钮、记住值班员）；1920×1080 大屏无图模式；三端用服务器推送（SSE）1 秒内同步 | 截图 3、4；手机外网访问必须带联动码（`test_phone_needs_pair_code`），点位调整只允许值班电脑 |
| 说明完整 | 10 | 本页 | — |

## 与其他选手相比

- 不是另做一份模拟数据：**直接接 #01–#09 的真实提示台账**，各题跑起来看板就有数据；也提供统一推送接口。
- 处置记录不仅“有”，而且**不可删改并可校验**；日报自动落盘，不依赖人点按钮。
- 完整审计记录可一键导出 JSON（含每条校验值和整链校验结果），便于归档或第三方核对；首次打开有 4 步操作引导（右下角“?”可再看）。
- 地图完全离线（内置示意图，不加载任何在线地图或瓦片，不向第三方发送坐标）。

## 数据与红线

- 只处理各题输出的辅助提示和截图，截图里的人头已在各题打码（#03/#04/#06）；看板本身不做任何识别。
- 地图是虚构示意图，点位名称为演示用，不代表真实布控；演示数据带“演示数据”水印并可一键过滤。
- 所有数据只在本机 `data/` 目录，不上传任何云端。代码 MIT 许可，自写；仅参考了 chouchiang00-code、37chengshan 作品的思路（手机扫码联动、无图大屏），未复制代码。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，4 个页面（`orders/10-board/frontend/`：index.html、m.html、report.html、screen.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/10-board/backend/app.py`；本题模块 `app.py`、`board.py`、`make_demo.py`；15 个 REST 接口，接口文档 `http://127.0.0.1:8010/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 10` → `http://127.0.0.1:8010/`；Docker：`docker compose up -d board10` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 10` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/10-board/tests`（10 个用例） |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `10`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 10`、macOS/Linux `./start.sh 10`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 10`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build board10`，安全组放行 `8010` 端口后访问 `http://<服务器IP>:8010/`；日志 `docker compose logs -f board10`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/10-board/` 共 11 次提交（12-18 23:43 至 12-19 04:46，UTC 时间），完整记录 `git log -- orders/10-board`。
- **最近提交**：

  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `9154aa1` 12-19 04:32　公安题：启动钩子改用 router.on_startup（日志无弃用警告）；主题按钮统一用 theme.js（Alt+T，与其他题共用记忆）；#10 深色样式；
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker
  - `79b1602` 12-19 04:08　#06 管制刀具类物品识别：手部窗口 + CLIP + 分类器，交叉验证召回 88.9%、长条物误报 2.7%、单张 0.68 秒；全站明暗主题切换与手机端适配

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 10 个用例；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/10-board/
├── backend/
│   ├── app.py  # #10 统一预警看板与人工复核闭环 — http://127.0.0.1:8010/   (python run.py 
│   ├── board.py  # #10 unified alert board: cameras on an offline schematic map
│   └── make_demo.py  # Fill the shared ledger with a believable day of DEMO prompts
├── frontend/
│   ├── board.css
│   ├── board.js
│   ├── index.html
│   ├── m.html
│   ├── report.html
│   └── screen.html
├── logs/
│   └── 启动日志.log
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_10.py  # #10 board logic: review state machine, append-only audit cha
├── README.md
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本题不调用 AI 模型，结果全部由本地规则和算法给出

**2. 技术来源、数据与许可**

- 汇总 #01–#09 本机提示台账，不做识别、不用模型
- [openpyxl](https://openpyxl.readthedocs.io/)：日报导出 Excel
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
