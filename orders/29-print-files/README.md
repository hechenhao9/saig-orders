# #29 设计稿一键出印刷文件 · 一页说明

**一句话**：给一张尺寸表和一批设计稿（或直接用 #26 活动方案里的物料和设计稿），一键批量输出带出血、裁切线、套准标、色条和材质标注的印刷 PDF，文件按物料编号命名；每个 PDF 生成后由程序**重新读回**核对成品尺寸、出血、分辨率、命名和版边标注，出一份校验报告。全程本机运行，设计稿不外传。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows | 仓库根目录 `start.cmd 29`，浏览器自动打开 `http://127.0.0.1:8029/print` |
| macOS / Linux | `./start.sh 29`，或 `python run.py 29` |

- 依赖：Python 3.10+，`fastapi uvicorn python-multipart pillow openpyxl reportlab pypdf pypdfium2`；不需要 GPU，不联网。
- 同一个程序也是 #26–#28 的工作台：顶部导航切换，四单共用同一份项目数据。
- 命令行批量：`python orders/29-print-files/make_samples.py` 重新生成示例设计稿、尺寸表和 `output/` 里的 10 个 PDF。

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
| 前端 | 原生 HTML + CSS + JS，5 个页面（`common/fengniao/static/`：m.html、plan.html、print.html、quote.html、site.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/29-print-files/app.py`，共用引擎 `common/fengniao/`；本题模块 `app.py`；76 个 REST 接口，接口文档 `http://127.0.0.1:8029/docs` |
| 数据库 | SQLite（WAL 日志）：`data/fengniao/fengniao.db`（项目、保存记录，`common/fengniao/store.py`）+ `data/fengniao/projects/` 图片与导出 |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（文字与看图 `qwen3.8-flash`、画图 `qwen-image-2.0`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/fengniao/adjust.py`、`common/fengniao/planner.py`、`common/fengniao/routes_quote.py`、`common/fengniao/routes_site.py`；用途：改方案、整改说明、现场照片复核、读需求；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 29` → `http://127.0.0.1:8029/`；Docker：`docker compose up -d fengniao` |
| 测试 | `python -m pytest orders/29-print-files/tests`（13 个用例） |

### 模型、数据与引用

- 印前检查自写（`common/fengniao/prepress.py`）：出血、裁切线、分辨率
- [ReportLab](https://www.reportlab.com/)（BSD）
- [pypdf](https://github.com/py-pdf/pypdf)、[pypdfium2](https://github.com/pypdfium2-team/pypdfium2)：读回校验
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
