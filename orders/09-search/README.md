# #09 用一句话查抓拍图片 · 一页说明

**一句话**：把抓拍图片（文件夹、metadata.csv 或标准文件名）导入本机图库，值班民警输入“下午3点后穿红外套、背黑色双肩包的人”这样的一句话，系统先按**时间段、摄像头**硬筛选，再按**衣着颜色、包、车辆**和中文图文语义排序，返回命中图片、时间点和命中理由（图上框出是哪个人）。结果可勾选后**一键导出 ZIP**（图片 + 清单.csv + metadata.csv），或推送到 #10 看板人工复核。全部本机离线，不做人脸识别。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录 `start.cmd 09`，浏览器打开 `http://127.0.0.1:8009/` |
| macOS / Linux | `./start.sh 09`（等同 `python run.py 09`） |
| Docker | `docker compose up search09` |

- 硬件：普通 x86 CPU（实测 4 线程、无 GPU），内存 ≥4 GB。首次安装联网一次，之后完全离线。
- 首次打开点「载入样例图库」（240 张，6 个摄像头，时间改为今天 07:00–21:00），或把自己的图片文件夹拖进页面。
- **数据持久化**：图库索引存 SQLite（`data/search09/index.db`），图片去掉 EXIF 后另存，重启不丢；推送的复核记录进 `data/saig.db`。
- 页面适配手机，右上角切换明暗主题；`SAIG_PRODUCTION=1` 停用示例图库。

## 五分钟演示

1. 输入“下午3点后穿红外套、背黑色双肩包的人”：条件栏显示“时间 15:00–24:00 · 上衣红 · 黑色双肩包”，结果按匹配度排序，每张图框出命中的人并写明“上衣红 ✓ 黑色双肩包 ✓”（截图 1）。
2. 输入“拉着行李箱的人”“骑自行车的人”等，结果框出人和物（截图 2）。
3. 在筛选栏选摄像头（或在句子里写“2号摄像头”“昨天傍晚”）再输入“骑自行车的人”，被筛掉的数量写在结果上方（截图 3）。
4. 点开任意结果看原图、拍摄时间、摄像头和时间来源（文件名 / metadata.csv / EXIF）（截图 4）。
5. 勾选结果，点「导出 ZIP」或「推送看板复核」（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 10 条导师描述，前 5 个结果命中 ≥7 条 | 40 | 规则先把一句话拆成时间、摄像头、上衣/下装颜色、包、车辆；YOLO11m 找出每个人、车、包并计算 12 种颜色；中文 CLIP 给整图和每个目标打语义分；同一个人同时满足多个条件才加分；最后对排在前 30 的候选，用上半身/下半身的局部向量和“藏青色毛衣”“深灰色牛仔裤”这样的原话比对，按服装款式再排一次 | 40 句自动生成的衣着描述（500 张合成 CCTV 图库，答案按数据集标注自动判定；颜色、服装款式、包**全部对上**才算命中）：前 5 个结果命中 **29/40 = 72.5%**；另换两组各 40 句没参与调参的新问句，都是 **31/40 = 77.5%**。只看颜色和包是 35/40；只用中文 CLIP 时是 19/40 |
| 查询一次 ≤30 秒 | 20 | 图片导入时一次性算好向量和颜色，查询只做矩阵运算 | 40 句查询全部 ≤0.4 秒（500 张图库）；示例图库 239 张查询约 0.1 秒；导入每张约 1.5 秒（后台排队，边导入边可查） |
| 时间段、摄像头筛选可用 | 15 | 一句话里的“下午3点后”“昨天傍晚”“2号摄像头”自动变成筛选条件；也可在筛选栏手选 | pytest 覆盖 7 种时间说法、跨“下午”推断、摄像头和日期 |
| 图片导出可用 | 15 | 勾选后导出 ZIP：命中图片（按时间_摄像头命名）+ 清单.csv（时间、摄像头、匹配理由）+ metadata.csv（可再次导入） | pytest 解包核对 |
| 说明完整 | 10 | 本页 + 技术说明 + 一键启动 + `/health` | — |

另测整图中文语义检索（COCO-CN 人工中文描述）：185 句人工中文描述在 1000 张 COCO 图中检索，正确图片排第 1 的 46.5%，进前 5 的 **70.8%**，进前 10 的 83.2%（只用整图语义）。复跑：`python orders/09-search/backend/evaluate.py`（明细写入 `eval_results.json`）；自测：`python -m pytest orders/09-search/tests -q`（17 项，含大模型返回非法颜色/摄像头被丢弃、断网退回规则）。

## 可选：大模型辅助理解问句

勾选「大模型辅助理解问句」后，**只把这句话的文字**发给比赛方大模型接口（`common/saig/llm.py`，在 `llm.env` 配置），由它补全规则没听懂的说法（如“一身黑”“傍晚五点多”“拖着箱子”）。返回的每个字段都按固定的颜色表、包和车辆类型、已有摄像头名单校验，不合法的丢弃；规则已识别的条件以规则为准。**图片始终不出本机**；未配置或断网时自动退回本地规则，页面写明本次用的是哪种。调用记录写在 `data/ai_calls.jsonl`。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人、车、包检测 | [Ultralytics YOLO11m](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)） | AGPL-3.0（本仓库同样以 AGPL-3.0 开源） |
| 中文图文向量 | [Chinese-CLIP ViT-B/16](https://github.com/OFA-Sys/Chinese-CLIP)（[HF 权重](https://huggingface.co/OFA-Sys/chinese-clip-vit-base-patch16)），`tools/export_cnclip.py` 转 INT8 ONNX | MIT |
| 示例图库、属性检索评测 | [Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（合成 CCTV） + [COCO val2017](https://cocodataset.org/) | CC BY-NC 4.0；COCO 标注 CC BY 4.0 |
| 中文语义检索评测 | [COCO-CN](https://github.com/li-xirong/coco-cn) 人工中文描述 | 学术用途，只下载到本机 |
| 思路参考 | [chouchiang00-code/saig-09-chinese-image-search](https://github.com/chouchiang00-code/saig-09-chinese-image-search)（MIT）：中文 CLIP 检索与导出的思路；本仓库代码自写 | — |

下载评测数据：`python tools/get_eval_data.py coco cococn ped1k`。未使用任何真实监控图片。

## 红线自查

- 不做人脸识别、不做身份比对：只用衣着颜色、包、车辆和整图语义；结果中不输出任何身份信息。
- 结果只作“辅助提示 · 待人工复核”；推送到 #10 看板后由值班人员复核留痕。
- 本地离线；大模型为可选项，且只发送问句文字。

## 已知局限

- 服装款式相近（毛衣和卫衣、西裤和运动裤）以及卡其/深灰下装、黄/绿上衣仍是最容易错的地方；款式二次排序的权重是在第一组 40 句上选的，所以同时给出两组新问句的结果。
- 远处很小的人（高度不足画面 8%）颜色判断不稳，排序会靠后。
- “红”和“粉”、“蓝”和“青”在逆光下容易混，系统把相近颜色记作半分匹配。
- 合成图库与真实路口仍有差距；现场换图时请先导入导师的图片再查询。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/09-search/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/09-search/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`gallery.py`、`make_samples.py`；9 个 REST 接口，接口文档 `http://127.0.0.1:8009/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/09-search/backend/engine.py`；用途：问句理解；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 09` → `http://127.0.0.1:8009/`；Docker：`docker compose up -d search09` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 09` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/09-search/tests`（10 个用例）；`python orders/09-search/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `09`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 09`、macOS/Linux `./start.sh 09`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 09`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build search09`，安全组放行 `8009` 端口后访问 `http://<服务器IP>:8009/`；日志 `docker compose logs -f search09`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/09-search/` 共 6 次提交（12-19 04:08 至 12-19 05:28，UTC 时间），完整记录 `git log -- orders/09-search`。
- **最近提交**：

  - `02b509a` 12-19 05:28　接口文档页 /docs 离线可用（自带 Swagger UI，Apache-2.0）；每题补后台界面截图 screenshots/6_后台接口文档.png（to
  - `be30f71` 12-19 05:15　技术说明：#04 #07 #08 #09 对应 compose 服务名
  - `973cb3d` 12-19 05:14　#07 #09 补技术说明、AI 使用与引用声明、启动日志、一页说明 PDF；验收索引与演示脚本重出
  - `7cbc2b2` 12-19 05:13　feat(07): 人与物跨摄像头轨迹溯源——ReID 外观检索 + 平面图轨迹
  - `515becb` 12-19 05:09　feat(09): 一句话查抓拍图片——中文 CLIP + 衣着/包/车辆条件检索
  - `79b1602` 12-19 04:08　#06 管制刀具类物品识别：手部窗口 + CLIP + 分类器，交叉验证召回 88.9%、长条物误报 2.7%、单张 0.68 秒；全站明暗主题切换与手机端适配

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 10 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/09-search/
├── backend/
│   ├── app.py  # #09 用一句话查抓拍图片 — http://127.0.0.1:8009/
│   ├── engine.py  # #09 用一句话查抓拍图片: Chinese query -> structured conditions (time,
│   ├── evaluate.py  # #09 self-test.
│   ├── gallery.py  # Local image gallery for #09: SQLite metadata + attributes, e
│   └── make_samples.py  # Build samples/gallery: Pedestrian-1K synthetic CCTV people (
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （240 个文件）
├── saves/  （0 个文件）
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_09.py  # #09: query parsing, colour naming, joint person conditions, 
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11m（人、车、包检测），在本机 CPU 推理，不上传数据
- 本机模型：Chinese-CLIP ViT-B/16（中文图文向量，以文搜图，INT8 ONNX），在本机 CPU 推理，不上传数据
- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：问句理解；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人、车、包检测（YOLO11m）
- [Chinese-CLIP ViT-B/16](https://github.com/OFA-Sys/Chinese-CLIP)（OFA-Sys，MIT；[HF 权重](https://huggingface.co/OFA-Sys/chinese-clip-vit-base-patch16)）：中文图文向量，转 INT8 ONNX（`tools/export_cnclip.py`）
- [COCO-CN](https://github.com/li-xirong/coco-cn)（人工中文描述，学术用途）：中文检索评测
- [Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（CC BY-NC 4.0，合成 CCTV）：演示图库与属性检索评测
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：演示图库
- 可选：比赛方大模型接口只接收问句文字（`common/saig/llm.py`），图片不出本机
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Yang A. et al. Chinese CLIP: Contrastive Vision-Language Pretraining in Chinese. arXiv:2211.01335, 2022.
2. Li X. et al. COCO-CN for Cross-Lingual Image Tagging, Captioning, and Retrieval. IEEE TMM 2019.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
