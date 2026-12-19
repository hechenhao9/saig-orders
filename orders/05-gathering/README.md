# #05 异常聚集识别 · 一页说明

**一句话**：接入摄像头、视频或抓拍文件夹，本机离线数人，识别两类异常：**人数突增**（短时间内涌入大量人）和**围聚**（一群人在同一处聚着不散）。公交站、排队口等可以画成白名单区，放学接送、周末集市等可以设成白名单时段（按星期、节假日、调休日），都在界面里设、按机位保存。每条提示附截图、人数曲线和触发规则。不做人脸识别，所有提示由值班人员复核。

## 怎么运行（约 1 分钟，首次安装 5–10 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录的 `start.cmd 05`，浏览器打开 `http://127.0.0.1:8005/` |
| macOS / Linux | `./start.sh 05` |
| Docker | `docker build -t saig . && docker run -p 8005:8005 saig 05` |

- 普通 CPU 即可（实测 4 线程 x86 CPU，无 GPU）。首次安装联网一次，之后完全离线。
- `/health` 查看服务和模型校验；`SAIG_PRODUCTION=1` 停用演示图片；`SAIG_HOST=0.0.0.0` 后手机同一 Wi-Fi 可看。

## 五分钟演示

1. 点「① 围聚」：9 人陆续聚到一处，停留满 90 秒时红色椭圆圈出并提示“围聚：8 人停留 1分30秒”；复核台账里有截图、人数曲线和触发规则（截图 1）。
2. 点「② 人数突增」：20 秒内涌入 18 人，近 1 分钟均值比前 10 分钟基线多出阈值且上升够快，提示一次（截图 2）。
3. 点「③ 路过人群」：成群走过、短暂停留 40 秒，只显示“候选”，不提示（截图 3）。
4. 点「④ 白名单区」：公交站 8 人候车，灰色显示、不计入；机位设置保存后清空再载入，区域和时段全部还原（截图 4）。
5. 点「⑤ 白名单时段」：同一段围聚发生在 16:32 放学接送时段，系统识别到但不提示，并写明原因（截图 5）。右侧可输入任意时刻，检查是否处于白名单时段。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 突增和围聚两类都能识别 | 35 | **突增**：近 60 秒均值对比前 10 分钟基线，要求多出 ≥6 人、达到基线 1.5 倍、上升 ≥5 人/分；**围聚**：按人体高度自动标定地面，把脚点换成米，用 DBSCAN 找 1.8 米内 ≥6 人的人群，同一处停留 ≥90 秒才提示 | 1 小时合成回放（每 10 秒一张，共 360 张）：突增 **2/2**、围聚 **3/3**；另换 2 套随机场景共 3 小时：突增 **6/6**、围聚 **8/9** |
| 白名单区域和时段生效 | 25 | 白名单区内的人不参与判断；白名单时段按星期 + 时间段，可跨夜，节假日和调休上班日单独设置；全部在界面设、按机位保存 | 回放中白名单区候车、放学时段围聚和突增共 3 件，**0 次提示**（3 小时 9 件也全为 0）；关掉白名单后同一回放有 4 次提示，说明白名单确实在起作用 |
| 误报每小时 ≤3 | 20 | 停留时长、人数和上升速度三重条件；同一事件只提示一次，并有 5 分钟冷却与合并 | 回放中有 8 组结伴路过、慢速游览团、3 次约 40 秒短暂停留、缓慢变化的背景人流：**误报 0 次 / 小时**（3 小时合计 0） |
| 提示带截图和人数曲线 | 10 | 每条提示存两张图：标注截图，以及“截图 + 近 15 分钟人数曲线 + 触发规则”的证据卡，可导出 | 见截图 1、2；pytest 检查台账有两张图和曲线 |
| 说明完整 | 10 | 本页 + 一键启动 + Docker + /health | — |

单张处理（检测 + 规则 + 画图）平均 **180 毫秒**，最长 337 毫秒。复跑：`python orders/05-gathering/backend/evaluate.py`，明细（每次提示的时间、规则、是否命中，参数扫描）在 `eval_results.json`。自测：`python -m pytest orders/05-gathering/tests -q`（22 项，覆盖停留边界、路过、人数不足、白名单区、白名单时段跨夜和节假日、调休、事件合并、慢增长不算突增等）。

## 规则怎么判断

- **地面标定**：远处的人显得矮、近处的人显得高，系统从画面里单独站立的人自动拟合出这个关系，把像素换算成地面上的米；也可改为固定比例尺。
- **围聚**：只看相互距离在 1.8 米内、至少 6 人的人群；人群中心移动不超过 3 米才算“停在原地”，成群走过的人不会累计停留时间；短暂遮挡 25 秒内不中断计时。
- **突增**：近 60 秒的平均人数和此前 10 分钟的中位数比较，同时要求上升速度够快，所以早晚高峰那种慢慢变多的人流不会提示。可以画“监测区”分别统计。
- **白名单时段**：时段内照常识别，但不提示（界面写明原因）；时段结束后人群还要再停留满设定时长才提示。
- 所有阈值都在界面右侧，可按机位保存。

## 模型、数据和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 人体检测 | Ultralytics YOLO11s 官方权重 | AGPL-3.0（本仓库代码同样以 AGPL-3.0 开源） |
| 示例照片 | COCO val2017 | CC BY 4.0 |
| 演示序列与 1 小时回放 | COCO 人物裁切贴到程序绘制的街景，画面标“合成示意” | 同 COCO |

未使用任何真实监控图片。

## 红线自查

- 只检测“人”这一类并计数，不做人脸识别、不输出身份；pytest 检查输出字段。
- 所有结果只作提示：界面标“辅助提示 · 待人工复核”，台账记录复核决定。
- 本地离线：分析全部在本机完成。

## 已知局限

- 人挤人时检测会少数（回放中平均少数 17.6%），因此阈值按“检测到的人数”设定；人很密的广场建议配合 #01 的密度计数。
- 3 小时回放漏掉的 1 次围聚是 6 人恰好处在阈值边缘、又被路人遮挡；把最少人数调到 5 可召回，但误报风险会升高（参数扫描见 `eval_results.json`）。
- 回放是公开图片拼贴的合成画面；上线前应在现场录像上把停留时长和人数阈值再校一次。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，1 个页面（`orders/05-gathering/frontend/`：index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/05-gathering/backend/app.py`；本题模块 `app.py`、`engine.py`、`evaluate.py`、`make_samples.py`、`replay.py`；8 个 REST 接口，接口文档 `http://127.0.0.1:8005/docs` |
| 数据库 | SQLite：`data/saig.db`（提示台账、复核记录，`common/saig/db.py`） |
| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |
| 运行 | `python run.py 05` → `http://127.0.0.1:8005/`；Docker：`docker compose up -d gather05` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 05` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/05-gathering/tests`（16 个用例）；`python orders/05-gathering/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `05`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 05`、macOS/Linux `./start.sh 05`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 05`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build gather05`，安全组放行 `8005` 端口后访问 `http://<服务器IP>:8005/`；日志 `docker compose logs -f gather05`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/saig.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/05-gathering/` 共 10 次提交（12-18 23:08 至 12-19 04:46，UTC 时间），完整记录 `git log -- orders/05-gathering`。
- **最近提交**：

  - `9ebf137` 12-19 04:46　每题拆分 frontend/（页面）与 backend/（FastAPI 入口与业务模块）；每题 README 增加「AI 使用与引用声明」；重出启动日志与一页
  - `9154aa1` 12-19 04:32　公安题：启动钩子改用 router.on_startup（日志无弃用警告）；主题按钮统一用 theme.js（Alt+T，与其他题共用记忆）；#10 深色样式；
  - `599735e` 12-19 04:25　每题真实启动日志 logs/启动日志.log（tools/capture_logs.py）；README 技术说明补部署、项目管理（本题提交记录）、完整文件目录
  - `4b7d886` 12-19 04:18　仓库首页：技术栈徽章、文档入口、现场新规则逐条对照表；目录补 common/ui、common/moyi、docs；重出一页说明 PDF 与验收索引（含技术说明
  - `73a3991` 12-19 04:16　合规整改：每题 README 增加「技术说明」（前端/后端/数据库/大模型/模型与引用链接/运行/测试）；docs/ 技术架构、部署说明、项目管理；docker
  - `79b1602` 12-19 04:08　#06 管制刀具类物品识别：手部窗口 + CLIP + 分类器，交叉验证召回 88.9%、长条物误报 2.7%、单张 0.68 秒；全站明暗主题切换与手机端适配

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 16 个用例、`backend/evaluate.py` 按验收标准出实测数字；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/05-gathering/
├── backend/
│   ├── app.py  # #05 异常聚集识别 — local web app (http://127.0.0.1:8005/).
│   ├── engine.py  # #05 异常聚集识别：人数突增 + 围聚（停留聚集），支持白名单区域和白名单时段.
│   ├── evaluate.py  # Self-test for #05 异常聚集识别. Writes eval_results.json.
│   ├── make_samples.py  # Build #05 demo samples.
│   └── replay.py  # Synthetic street replays with known ground truth (COCO val20
├── frontend/
│   └── index.html
├── logs/
│   └── 启动日志.log
├── samples/  （97 个文件）
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_05.py  # Logic and acceptance self-checks for #05 (run: python -m pyt
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Ultralytics YOLO11s（人体检测），在本机 CPU 推理，不上传数据

**2. 技术来源、数据与许可**

- [Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）：人体检测
- [COCO 2017](https://cocodataset.org/)（CC BY 4.0）：示例与合成回放
- [scikit-learn DBSCAN 思路](https://scikit-learn.org/stable/modules/clustering.html#dbscan)：人群聚类（本仓库 numpy 实现）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Ester M. et al. A Density-Based Algorithm for Discovering Clusters in Large Spatial Databases with Noise. KDD 1996（DBSCAN）.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
