# #27 物料清单和报价自动核算 · 一页说明

**一句话**：把任意一份报价单（Excel / CSV，自家或别家版式都行）交给它，它逐格复算面积、数量×单价、小计、管理费、税额、价税合计，核对大写金额，再对照点位清单找出漏项、多项和数量不符；每个问题都标到具体单元格并给出“应为”，一键导出批注版和修正版 Excel。全部在本机完成，报价单不出电脑。

它是“蜂鸟活动工作台”的一部分：和 #26 方案、#28 施工打卡、#29 印刷文件共用同一份项目数据和同一张价格表，#26 出的报价单和物料清单可以直接拿来核对。


**企业物料库**：「价格表」页可以直接导入公司自己的价格表（.xlsx / .csv，UTF-8、GB18030 都行；表头不在第一行、列名叫「物料名称 / 计量单位 / 含税单价」也能认），先预览哪些单价变了、新增了哪些物料，确认才保存；默认只更新同编号 / 同名称并追加新物料，也可整表替换。每次保存、导入、恢复示例前自动备份上一版（保留 20 版），可一键恢复；可导出物料库 Excel 给同事改完再导回来。#26 出报价和这里核对立即按新物料库（自测 `test_company_pricebook_import_export_versions`）。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录 `start.cmd 27`（或命令行 `start.cmd 27`），浏览器自动打开 `http://127.0.0.1:8027/quote` |
| macOS / Linux | `./start.sh 27`，或 `python run.py 27` |

- 只用 CPU，不需要模型和网络；Python 3.10–3.13，依赖见 `requirements.txt`（openpyxl、fastapi）。
- 首次启动会自动生成两个示例项目（SAIG 主会场开幕式、滨江多功能厅答谢会），页面右上角切换。
- 示例文件在 `samples/`：别家版式含错报价单、GBK 编码 CSV、逐点位的点位清单、随机改错 5 处的考题和答案（`python orders/27-quote-check/backend/make_samples.py` 重新生成）。

## 五分钟演示

1. 选“导师考题：随机改错 5 处” → “出题并核对”：系统从 15 种常见改法里随机挑 5 种改进当前项目的报价单，核对后错处标红、问题清单逐条给出单元格和应改值；点“揭晓答案并对照”显示 5/5（截图 1）。也可以先“下载原表”交给导师，导师自己再改，改完“上传 Excel”核对。
2. 选“当前项目的报价单”：#26 生成的报价单逐项复算，0 错；右侧并列“表内写的 / 更正后”的小计、管理费 8%、不含税合计、税额 6%、价税合计和大写（截图 2）。
3. “上传 Excel / CSV” 选 `samples/外部版式报价单_含错.xlsx`（标题两行、“金额”下分“单价/合价”两行表头、规格写 3m×2m / 80*200cm、金额带 ¥ 和千分位、数量写“4张”）：6 处埋好的错全部找出，含按 13% 算税的口径混用和漏掉的茶歇台（截图 3）。
4. “复检修正版”：修正版补上漏项、改正单价金额、重算合计和大写，复检 0 错（截图 4）。“下载批注版 Excel” 在原表上把错格涂红并写批注，首页是“核对结果”清单；“下载修正版 Excel” 附“修正记录”页。
5. “价格表（可改）”：和 #26 共用的自拟价格表，可现场改单价、管理费率、税率，改完重新核对即生效（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 合计和税点算对 | 35 | 全程整数“分”计算，四舍五入 ROUND_HALF_UP；逐行复算 数量×(面积)×单价，面积由规格换算；合计区逐级核对 小计→管理费→不含税合计→税额→价税合计，每一级接受“表内值 / 明细之和 / 更正后明细”任一合理来源，所以一处错只报一次，不会连锁报一串 | 两个示例项目原始报价单：0 错 0 提醒；外部版式 GBK CSV：0 错；pytest 51 项全过 |
| 大小写一致 | 20 | 大写↔小写双向转换（支持“人民币…元整 / 零 / 角分”规则和“一二三十百千”等不规范写法），大写与价税合计逐分比对，另查书写不规范 | 往返测试 9 组金额全部一致；考题里“大写写错一个字”148/148 次检出 |
| 导师改 5 处错漏能找出 ≥4 | 25 | 25 类检查（见下），漏项/多项/数量对照 #26 物料清单或上传的点位清单 | 两个项目各 200 次、每次随机改 5 处（共 2000 处）：找出 **1999 处（99.95%）**；**400 次全部 ≥4/5**，399 次 5/5；单次核对中位 35 ms。唯一漏掉的是“小计改动后恰好等于另一处改动后的明细之和”的巧合。外部版式样例 6/6 |
| 说明 | 20 | 本页 + 页面内提示 + 批注版 Excel 的“核对结果”页 | — |

明细在 `eval_results.json`（每种改法的检出数、两个项目各自的结果），复跑：`python orders/27-quote-check/backend/evaluate.py`。自测：`python -m pytest orders/27-quote-check/tests -q`。注意：这 2000 处是程序按 15 种导师常见改法模拟的，不是真人导师改的；现场请导师随手改。

**25 类检查**：金额≠数量×单价（×面积）｜面积与规格不符｜单价与价格表不符｜单位与价格表不一致｜小计≠明细之和｜管理费算错｜不含税合计算错｜税额算错｜税率口径混用（按 13%/9%/3%/1% 算、税基用了小计、标签税率与约定不符）｜价税合计算错｜大写与小写不符｜大写书写不规范｜漏项｜多项｜数量与点位清单不符｜重复行｜缺数量或单价｜不是数字｜负数或零｜超过两位小数｜规格读不出尺寸｜价格表里没有的项目｜缺合计/税额/大写行｜公式没有缓存结果｜合计需随明细一起更正。

## 计算口径

- 单价到分；面积 = 宽×高 换算成米、四舍五入到 0.01 ㎡；金额 = 数量 × 面积 × 单价，四舍五入到分。
- 管理费 = 小计 × 管理费率；不含税合计 = 小计 + 管理费；税额 = 不含税合计 × 税率；价税合计 = 不含税合计 + 税额。费率、税率在价格表里设置（示例：管理费 8%、增值税 6%）。
- 规格识别：`3000×2000mm`、`3m×2m`、`300x200cm`、`15000*4600`（不写单位时 ≤30 按米、否则按毫米）。
- 读表：前 30 行内按同义词找表头（序号/编号/名称/规格/材质/单位/数量/面积/单价/金额/合价/小计/备注…），支持两行表头和合并单元格；合计区标签可在任意一列；CSV 自动识别 UTF-8 / GBK(GB18030) / UTF-16。

## 红线自查：历史报价单不外传

- 上传的报价单和点位清单只在本机程序内存里处理，不写硬盘、不调用任何联网接口；4 小时无操作自动清除，点“删除本次上传”立即清除（`DELETE /api/quote/{会话}`，pytest 验证删除后无法再下载）。
- 服务默认只监听本机 `127.0.0.1`（只有为 #28 手机打卡设 `SAIG_HOST=0.0.0.0` 时才对同一 Wi-Fi 开放）；批注版、修正版 Excel 只下载到你自己的电脑。
- 示例报价单全部是自拟数据，没有使用任何真实客户的历史报价。

## 已知局限

- 旧版 `.xls` 需先在 Excel / WPS 另存为 `.xlsx`；只含公式、从没在 Excel 里保存过的文件读不到计算结果，会提示先打开保存。
- “多项”只能判断点位清单里没有；确实要加的项目（如临时加的 LED 屏）请补进点位清单或在 #26 价格表里加项。
- 规格写成纯文字（如“大号”）时无法核面积，会提醒人工确认。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/27-quote-check/frontend/`：quote.html），共用资源 `common/fengniao/frontend/`（fn.css、fn.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/27-quote-check/backend/app.py`，共用引擎 `common/fengniao/`；本题模块 `app.py`、`evaluate.py`、`make_samples.py`；76 个 REST 接口，接口文档 `http://127.0.0.1:8027/docs` |
| 数据库 | SQLite（WAL 日志）：`data/fengniao/fengniao.db`（项目、保存记录，`common/fengniao/store.py`）+ `data/fengniao/projects/` 图片与导出 |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `common/fengniao/adjust.py`、`common/fengniao/planner.py`、`common/fengniao/routes_quote.py`、`common/fengniao/routes_site.py`；用途：改方案、整改说明、现场照片复核、读需求；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 27` → `http://127.0.0.1:8027/`；Docker：`docker compose up -d fengniao` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 27` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/27-quote-check/tests`（15 个用例）；`python orders/27-quote-check/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `27`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 27`、macOS/Linux `./start.sh 27`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 27`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build fengniao`，安全组放行 `8027` 端口后访问 `http://<服务器IP>:8027/`；日志 `docker compose logs -f fengniao`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/fengniao/fengniao.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/27-quote-check/`、`common/fengniao/` 共 19 次提交（12-18 15:25 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/27-quote-check common/fengniao`。
- **最近提交**：

  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /
  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 15 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/27-quote-check/
├── backend/
│   ├── app.py  # #27 物料清单和报价自动核算 — 蜂鸟活动工作台（与 #26–#29 共用同一份项目数据）。运行：python run
│   ├── evaluate.py  # #27 实测：导师随机改 5 处，看能找出几处（python orders/27-quote-check/backend
│   └── make_samples.py  # Write the #27 sample files (python orders/27-quote-check/bac
├── frontend/
│   └── quote.html
├── logs/
│   └── 启动日志.log
├── samples/  （6 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_27.py  # Acceptance self-checks for #27 (run: python -m pytest orders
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

- 报价复核规则自写（`common/fengniao/quote_check.py`）：25 类错漏定位到单元格
- [openpyxl](https://openpyxl.readthedocs.io/)（MIT）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
