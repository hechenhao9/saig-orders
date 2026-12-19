# #29 设计稿一键出印刷文件 · 一页说明

**一句话**：给一张尺寸表和一批设计稿（或直接用 #26 活动方案里的物料和设计稿），一键批量输出带出血、裁切线、套准标、色条和材质标注的印刷 PDF，文件按物料编号命名；每个 PDF 生成后由程序**重新读回**核对成品尺寸、出血、分辨率、命名和版边标注，出一份校验报告。全程本机运行，设计稿不外传。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows | 仓库根目录 `start.cmd 29`，浏览器自动打开 `http://127.0.0.1:8029/print` |
| macOS / Linux | `./start.sh 29`，或 `python run.py 29` |

- 依赖：Python 3.10+，`fastapi uvicorn python-multipart pillow openpyxl reportlab pypdf pypdfium2`；不需要 GPU，不联网。
- 同一个程序也是 #26–#28 的工作台：顶部导航切换，四单共用同一份项目数据。
- 命令行批量：`python orders/29-print-files/backend/make_samples.py` 重新生成示例设计稿、尺寸表和 `output/` 里的 10 个 PDF。

## 五分钟演示

1. 打开页面自动载入当前项目「2026 江岸 AI 创新大赛开幕式」的 9 项印刷物料：编号、尺寸、出血、材质、工艺、数量从 #26 的物料清单来，设计稿缩略图、有效分辨率和输出文件名同时算好（截图 1）。表里任一格可直接改，文件名和分辨率随之重算。
2. 换成「上传尺寸表和设计稿」：选 `samples/尺寸表.xlsx` 和 `samples/designs/` 的 10 张图，按文件名里的物料编号自动匹配；点「一键生成 10 个印刷 PDF」，逐个出文件并读回校验：**10/10 通过，页面实测 9.2 秒，合计 11.5 MB**（截图 2）。
3. 点任一成品放大：裁切线在出血外，三边套准标、左上 CMYK 色条，底边版边文字写明编号、成品尺寸、出血、材质、工艺、数量、有效分辨率、出血处理方式和文件名（截图 3）。
4. 上传 `samples/问题示例/`：40 dpi 的易拉宝被拦下（写真要求 ≥72 dpi，可勾选强制输出）；比例不对的门型展架提示“差 50%，按等比铺满裁切处理”后仍输出到正确尺寸；双面桌卡自动配上“背面”文件，输出 2 页（截图 4）。
5. 打开「校验报告」：每个文件读回的 TrimBox、出血、嵌入图像 dpi、命名和标注逐项打勾，可导出 CSV；ZIP 一次下载全部（截图 5）。「清除本批」从硬盘删掉这批上传的设计稿和生成文件。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 10 个文件尺寸出血正确 | 40 | 页面 = 成品 + 2×出血 + 2×版边；PDF 写入 **TrimBox（成品）/ BleedBox（含出血）**，印刷厂 RIP 直接识别；出血默认喷绘 50mm（包边）、写真/印刷 3mm；未留出血的稿四边镜像延展；超过 5.08 米的背景板按 1:10 写出并设 `/UserUnit 10` | `output/` 10 个 PDF 用 pypdf 读回：TrimBox 与尺寸表误差 **0.000 mm**（允许 0.1），出血每边 50.0 / 3.0 mm 误差 0.000 mm，10/10 通过（`output/校验报告.html`） |
| 标注和命名正确 | 25 | 文件名 `物料编号_名称_宽x高mm_材质_数量份.pdf`（1:10 的加 `_1比10`）；版边文字含编号、尺寸、出血、材质、工艺、数量、正/背面、dpi、文件名；裁切线、套准标、CMYK 色条 | 10/10 文件名符合规则；读回 PDF 文字层，编号/尺寸/出血/工艺/材质 10/10 齐全 |
| 分辨率够印 | 15 | 按成品 1:1 计算有效分辨率（铺满裁切按受限的一边算），门槛按工艺：喷绘 ≥25、写真 ≥72、印刷 ≥250 dpi；不够印默认拦下 | 读回嵌入图像：喷绘 30 dpi、写真 100 dpi、印刷 299.8–299.9 dpi，全部达标；40 dpi 的问题稿被拦下（pytest 覆盖） |
| 说明 | 20 | 本页 + 页面下方规则说明 + 校验报告 | — |

自测：`python -m pytest orders/29-print-files/tests -q`（16 项：默认出血、命名、坏数据拒收、表头同义词与 GBK CSV、镜像出血像素、比例/分辨率判断、PDF 读回、双面 2 页、1:10 UserUnit、10 个交付文件、上传—拦截—生成—清除全流程）。

## 出血和裁切规则

- **出血来源三种情况**：比例与成品一致 → 设计稿没留出血，四边镜像延展（印前常规做法，不拉伸画面）；比例与“成品+出血”一致 → 已含出血，原样使用；都不一致（差 >2%）→ 按所选方式（等比铺满裁切 / 等比留白 / 拉伸）处理并在表里和报告中标出。尺寸表“设计稿含出血”列可强制指定。
- **裁切线**从出血外 1–4mm 起画（随版边大小），不压画面；线条用套准色（CMYK 全 100%），每色版都有。
- **大幅面**：PDF 单页上限 200 英寸（5080mm），12m 主背景板按 1:10 写出并设 UserUnit 10，Acrobat 等软件读出的仍是 12000×3800mm。
- 尺寸表支持 xlsx / csv（UTF-8 或 GBK），表头可以叫“编号/物料编号”“宽/成品宽”或合并的“规格 600×900”；页面提供模板下载。

## 比对手多做了什么

尺寸表批量出 PDF 只是起点：这里另外做了 TrimBox/BleedBox 写入、生成后读回校验并出报告、按工艺区分的有效分辨率门槛、镜像出血、比例不符处理、超 200 英寸自动 1:10、双面物料两页、与 #26 方案共用物料编号和设计稿（设计师在 #26 上传终稿后这里自动使用）。

## 红线自查：设计稿不外传

- 设计稿和 PDF 只写在本机 `data/fengniao/print/<批次>/`，程序不调用任何外部接口、不上传。
- 每批可一键「清除本批设计稿和文件」，删除后接口返回 404，pytest 覆盖。
- 仓库里的 10 张示例设计稿由程序按活动标题自动绘制（`make_samples.py`），不含任何客户真实稿件。

## 已知局限

- 输出 RGB 图像的 PDF（设计稿是什么色彩模式就嵌什么，CMYK 的 JPEG 原样保留）；RGB→CMYK 请由印刷厂按其纸张/设备 ICC 转换，本工具不做无 ICC 的“粗转”。
- 矢量 PDF 设计稿按所需分辨率栅格化后再排版，矢量不保留。
- 版边文字随页面大小缩放；1:1 的小件（嘉宾证）文字约 2mm 高。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/29-print-files/frontend/`：print.html），共用资源 `common/fengniao/frontend/`（fn.css、fn.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/29-print-files/backend/app.py`，共用引擎 `common/fengniao/`；本题模块 `app.py`、`make_samples.py`；76 个 REST 接口，接口文档 `http://127.0.0.1:8029/docs` |
| 数据库 | SQLite（WAL 日志）：`data/fengniao/fengniao.db`（项目、保存记录，`common/fengniao/store.py`）+ `data/fengniao/projects/` 图片与导出 |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/fengniao/adjust.py`、`common/fengniao/planner.py`、`common/fengniao/routes_quote.py`、`common/fengniao/routes_site.py`；用途：改方案、整改说明、现场照片复核、读需求；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 29` → `http://127.0.0.1:8029/`；Docker：`docker compose up -d fengniao` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 29` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/29-print-files/tests`（13 个用例） |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `29`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 29`、macOS/Linux `./start.sh 29`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 29`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build fengniao`，安全组放行 `8029` 端口后访问 `http://<服务器IP>:8029/`；日志 `docker compose logs -f fengniao`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/fengniao/fengniao.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/29-print-files/`、`common/fengniao/` 共 19 次提交（12-18 15:25 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/29-print-files common/fengniao`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 13 个用例；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/29-print-files/
├── backend/
│   ├── app.py  # #29 设计稿一键出印刷文件 — 蜂鸟活动工作台（与 #26–#29 共用同一份项目数据）。运行：python run.
│   └── make_samples.py  # Build the #29 samples and the 10 finished PDFs.
├── frontend/
│   └── print.html
├── logs/
│   └── 启动日志.log
├── output/  （12 个文件）
├── samples/  （16 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_29.py  # #29 自测：python -m pytest orders/29-print-files/tests -q
├── README.md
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

- 印前检查自写（`common/fengniao/prepress.py`）：出血、裁切线、分辨率
- [ReportLab](https://www.reportlab.com/)（BSD）
- [pypdf](https://github.com/py-pdf/pypdf)、[pypdfium2](https://github.com/pypdfium2-team/pypdfium2)：读回校验
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
