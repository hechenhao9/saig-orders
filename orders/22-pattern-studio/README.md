# #22 老街文创图案设计助手 · 一页说明

**一句话**：输入一个江岸老街主题（如「黎黄陂路」「巴公房子」），3 秒出 3 套矢量文创图案，自动套到明信片、帆布袋、冰箱贴，生成带出血和裁切线的印刷 PDF、样机图、素材来源表和印厂规格单，一键下载打样包交给印厂。也可以上传自己拍的照片，描摹成 3 套图案。全程离线，不需要任何密钥。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 仓库根目录 `start.cmd 22`，浏览器打开 `http://127.0.0.1:8022/` |
| macOS / Linux | `./start.sh 22` |
| 直接用 Python | `pip install -r requirements.txt` 后 `python run.py 22` |

- 中文字体：印刷稿和来源表默认用随仓库的思源黑体（`fonts/NotoSansSC-Regular.ttf`，SIL OFL 1.1，可商用、可嵌入），不依赖电脑上的系统字体，也没有微软雅黑等的商用授权问题；也可设 `SAIG_FONT=字体路径` 指定。印刷稿里字体子集嵌入。
- 可选 AI 生图：设 `IMAGE_API_BASE`、`IMAGE_API_KEY`（OpenAI 兼容接口）后「AI 生图」页签可用。AI 图不会直接印，先经过矢量描摹；凡含 AI 内容的图案都印「AI生成」显式标识，PNG / PDF 写入 GB 45438-2025 隐式元数据。不设就不调用任何外部接口。

## 五分钟演示

1. 输入「巴公房子」点「生成 3 套图案」：A 砖拱连续纹样、B 复古套色海报、C 装饰艺术徽章，每套自动套到明信片、帆布袋、冰箱贴样机。左侧显示图上引用的史实和出处（截图 1）。
2. 切到「印刷稿与印前校验」：9 个 PDF 逐项校验成品尺寸、四边出血、Box 嵌套、裁切线在出血外、分辨率、字体嵌入、冰箱贴模切专色线、AI 标识一致、文件大小，右侧是带裁切线和色标的整版预览（截图 2）。
3. 切到「素材来源表」：每个图形、引用的史实、字体、配色、借用的代码都登记了来源、许可、权利人和 SHA-256，可导出 XLSX / CSV（截图 3）。
4. 「上传自摄照片」：选照片、填拍摄者和日期、勾选「本人拍摄」声明，得到木刻线稿、孔版套色、几何四方连续 3 套矢量图案。截图里用的是程序合成的测试图，文件名和主题都写明「非真实建筑」（截图 4）。
5. 点任一样机放大看细节，顶部「一键打样包 ZIP」下载：9 个印刷 PDF、SVG 矢量源文件、样机图、素材来源表、印厂规格单（尺寸、出血、材质、工艺、数量）、印前校验报告（截图 5）。

样例成品已放在 `samples/黎黄陂路/` 和 `samples/巴公房子/`，不用运行也能直接看、直接发印厂。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 能直接打样 | 35 | 图案全是矢量路径，任意放大不糊；PDF 带裁切线、套准标、色标和物料信息条（在成品外）；字体子集嵌入；附印厂规格单 | 2 个样例主题共 18 个 PDF 印前校验全部通过；纯矢量，每个 34–95 KB；一个主题从输入到 9 个 PDF 约 3 秒（4 核 CPU） |
| 3 种产品尺寸正确、带出血 | 25 | 明信片 148×100 mm + 3 mm；帆布袋印面 240×280 mm + 5 mm（按 380×420 mm 常规袋身）；冰箱贴 70×50 mm + 3 mm，R4 圆角模切线为 CutContour 专色、叠印 | 用 pypdf 读 TrimBox / BleedBox / MediaBox 核对，18 个文件全部与规格一致；故意做错尺寸和低分辨率的文件，校验器能报错（pytest 19 项全部通过） |
| 素材来源表完整 | 20 | 每个任务自动生成来源表：图形、照片、史实文字、字体、配色、借用代码，各有类型、出处、许可、权利人、SHA-256、日期、是否 AI 生成、用在哪 | 样例「巴公房子」8 项、「黎黄陂路」同样完整；pytest 检查每行必填字段非空、每条史实都带出处链接 |
| 说明完整 | 20 | 本页 + 一键启动 + 样例成品 + 自测 | — |

自测：`python -m pytest orders/22-pattern-studio/tests -q`（19 项）。截图：先启动，再 `python tools/shot22.py`。

## 素材与许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 图案图形 | 本工具 `studio/motifs.py`、`studio/photo.py` 程序绘制或描摹，不用任何外部图片 | 墨以文化自有 |
| 图上史实文字 | 只从 #23 知识库 `orders/23-oldstreet-guide/kb/buildings.json` 原句引用，每条带政府网站或官方媒体出处 | 事实信息，注明出处 |
| 中文字体 | 思源黑体 Noto Sans SC Regular（随仓库 `fonts/`），子集嵌入 PDF | SIL OFL 1.1，可商用；许可全文 `fonts/OFL.txt` |
| 印前思路与部分代码 | 37chengshan/saig-22-laojie-pattern-studio | MIT，许可全文见 `LICENSE-37chengshan-MIT.txt` |

## 基于谁改进

基于 [37chengshan/saig-22-laojie-pattern-studio](https://github.com/37chengshan/saig-22-laojie-pattern-studio)（MIT）改进，沿用了它的三种产品规格、出血和裁切线、来源台账的思路。主要改动：

- 输入任意主题不再依赖云端大模型和生图密钥，离线生成 3 套矢量图案。原版离线只有 3 个固定预设。
- 印刷稿从 12–14 MB 的位图 PDF 改成 34–95 KB 的纯矢量 PDF，任意放大不糊。
- 字体从只认 macOS 路径改为 Windows、macOS、Linux 自动查找。原版在 Windows 上中文会变方框。
- 新增「上传自摄照片」描摹出图、样机图、打样包 ZIP、印厂规格单，以及能发现错误文件的印前校验器。
- 图上史实从 #23 的带出处知识库原句引用，不再由模型自由发挥。

## 红线自查

- **只用自有或公有领域素材**：图形全部由程序绘制，或描摹使用者本人拍摄的照片。上传照片必须勾选「本人拍摄或拥有著作权」声明，否则拒绝（pytest 有检查）。不下载任何网络图片。
- **AI 生成内容加标识**：默认路径不用 AI，来源表「AI 生成」一栏为「否」。启用 AI 生图后，所有衍生图案都印「AI生成」显式标识，PNG 和 PDF 写入隐式元数据，校验器核对两者一致。
- **历史建筑表现要尊重原貌**：程序图案只用拱窗、砖纹等通用纹样，大幅图案上都印「风格化纹样，非建筑测绘」，不冒充某栋楼的真实立面。照片路径只裁切和描摹，不拉伸、不重绘，比例保持原样。图上的年份和史实只取自有出处的知识库，知识库里没有的主题不写任何史实。

## 已知局限

- 程序图案是风格化纹样，不是建筑写实画。要表现某栋楼的真实样子，请走「上传自摄照片」。
- 颜色按 RGB 设计，规格单给了 CMYK 近似值，但没有嵌入印厂 ICC 曲线。正式大批量印刷前请让印厂出一次数码样。
- 帆布袋印面按 380×420 mm 常规袋身估算。袋型不同时需要在 `studio/prepress.py` 的产品规格里改尺寸后重新生成。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/22-pattern-studio/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/22-pattern-studio/backend/app.py`；本题模块 `app.py`、`studio/`；8 个 REST 接口，接口文档 `http://127.0.0.1:8022/docs` |
| 数据库 | SQLite：`orders/22-pattern-studio/data/jobs.sqlite`（设计任务、打样包记录） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 22` → `http://127.0.0.1:8022/`；Docker：`docker compose up -d pattern22` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 22` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/22-pattern-studio/tests`（13 个用例） |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `22`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 22`、macOS/Linux `./start.sh 22`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 22`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build pattern22`，安全组放行 `8022` 端口后访问 `http://<服务器IP>:8022/`；日志 `docker compose logs -f pattern22`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`orders/22-pattern-studio/data/jobs.sqlite` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/22-pattern-studio/` 共 16 次提交（12-18 23:06 至 12-19 05:29，UTC 时间），完整记录 `git log -- orders/22-pattern-studio`。
- **最近提交**：

  - `150e9dd` 12-19 05:29　#08 补技术说明、AI 使用与引用声明、启动日志、后台界面截图、一页说明 PDF；验收索引重出
  - `02b509a` 12-19 05:28　接口文档页 /docs 离线可用（自带 Swagger UI，Apache-2.0）；每题补后台界面截图 screenshots/6_后台接口文档.png（to
  - `be30f71` 12-19 05:15　技术说明：#04 #07 #08 #09 对应 compose 服务名
  - `973cb3d` 12-19 05:14　#07 #09 补技术说明、AI 使用与引用声明、启动日志、一页说明 PDF；验收索引与演示脚本重出
  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 13 个用例；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/22-pattern-studio/
├── backend/
│   ├── studio/  （9 个文件）
│   └── app.py  # #22 老街文创图案设计助手 — local web app (http://127.0.0.1:8022/).
├── data/  （1 个文件）
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （66 个文件）
├── saves/  （0 个文件）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_22.py  # Acceptance self-checks for #22 (run: python -m pytest orders
├── LICENSE-37chengshan-MIT.txt
├── README.md
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本题不调用 AI 模型，结果全部由本地规则和算法给出

**2. 技术来源、数据与许可**

- 基于 [37chengshan/saig-22-laojie-pattern-studio](https://github.com/37chengshan/saig-22-laojie-pattern-studio)（MIT，许可全文 `LICENSE-37chengshan-MIT.txt`）改进
- 图案由 `studio/motifs.py` 程序绘制，不用外部图片；图上史实只引用 #23 知识库原句
- 印刷稿字体：[思源黑体 Noto Sans SC](https://github.com/notofonts/noto-cjk)（SIL OFL 1.1，可商用、可嵌入；随仓库 `fonts/`，许可全文 `fonts/OFL.txt`）
- [ReportLab](https://www.reportlab.com/)（BSD）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
