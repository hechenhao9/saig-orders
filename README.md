# SAIG 比赛 34 单 · 可运行交付

每单一个目录 `orders/<题号>-<短名>/`，里面有可运行程序、一页说明（README.md）、5 张关键截图（screenshots/）和自测（tests/、evaluate.py）。

[![ci](https://github.com/hechenhao9/saig-orders/actions/workflows/ci.yml/badge.svg)](https://github.com/hechenhao9/saig-orders/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB) ![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688) ![SQLite](https://img.shields.io/badge/SQLite-WAL-003B57) ![Docker Compose](https://img.shields.io/badge/Docker%20Compose-一键部署-2496ED) ![License AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-blue)

**技术栈**：前端原生 HTML/CSS/JS（不打包、不依赖 CDN，离线可用） · 后端 Python 3.12 + FastAPI + Uvicorn（REST JSON，每个服务自带 `/docs` 接口文档） · 数据库 SQLite · 本机模型 ONNX Runtime / Ultralytics（CPU） · 大模型 OpenAI 兼容接口（默认比赛方 llm.markyin.com） · Docker Compose 一键部署 · GitHub Actions 持续测试。

| 文档 | 内容 |
|---|---|
| [docs/技术架构.md](docs/技术架构.md) | 前后端分离架构图、6 条产品线的后端引擎、数据库、端口、目录 |
| [docs/部署说明.md](docs/部署说明.md) | Windows 免安装包、源码运行、Docker Compose 一键部署到云服务器、运行日志 |
| [docs/项目管理.md](docs/项目管理.md) | Git 分支与提交规范、测试与 CI、需求跟踪、分工与开源引用 |
| [docs/大模型接入.md](docs/大模型接入.md) | 模型来源、配置方法、各题用法与防错 |
| 各题 README 末尾「技术说明」 | 本题前端页面、后端模块与接口数、数据库表、大模型调用位置、模型与数据来源链接、运行与测试命令 |

## 现场新规则逐条对照

| 规则 | 级别 | 本仓库怎么做到 | 在哪看 |
|---|---|---|---|
| 禁止仅提交单个 HTML 预览文件 | 明确要求 | 每题都是 Python 后端 + 前端页面 + 数据库的完整程序，`python run.py <题号>` 启动 | `orders/*/app.py`、`common/*/` |
| 至少具备真实数据库与数据持久化 | 明确要求 | 全部题用 SQLite 持久化（订单、会员、账本、台账、项目等），重启不丢；数据都在 `data/` | 各题 README「技术说明 · 数据库」 |
| 手机端适配 | 明确要求 | 全部 50 多个页面带 viewport，窄屏单列、表格横滑、大触控按钮；顾客端/现场端可手机扫码进入 | `common/ui/ui.css`、`common/static/saig.css` |
| 明暗主题切换 | 明确要求 | 每个页面左下角（公安题在页头）一键切换，Alt+T，跨页面记忆 | `common/ui/ui.js`、`common/static/theme.js` |
| 交付完整项目，避免拼凑无关功能 | 明确要求 | 每题只做本题验收标准要求的功能，同一导师席的题共用一个引擎并真实联动（#17 订单进 #18 记账、#21 会员；#26 方案进 #27 报价、#28 打卡、#29 印刷） | [验收索引.md](验收索引.md) |
| README 写清模型来源、引用及链接 | 明确要求 | 每题 README「AI 使用与引用声明」：用到的模型与用途、技术来源与许可（带链接）、参考文献、AI 辅助开发声明 | 各题 README 末尾 |
| 尽可能实现前后端分离 | 强烈建议 | 每题目录分 `frontend/`（页面）与 `backend/`（FastAPI 接口与业务），页面只通过 `fetch` 调 `/api/...` JSON 接口，不直连数据库 | [docs/技术架构.md](docs/技术架构.md) |
| Git 版本管理及真实开发记录 | 强烈建议 | 比赛开始起每次改动一个提交，说明写题号和实测结果；CI 自动测试 | `git log`、[docs/项目管理.md](docs/项目管理.md) |
| 云服务器、独立访问地址、一键部署 | 强烈建议 | `docker compose up -d --build` 一条命令起全部服务，云服务器放行端口即可独立访问 | [docker-compose.yml](docker-compose.yml)、[docs/部署说明.md](docs/部署说明.md) |

## 给导师和评委

- [验收索引.md](验收索引.md)：每单验收标准逐条 → 实测结果 → 证据截图和自测命令，10 分钟能验完一单。
- [5分钟演示脚本.md](5分钟演示脚本.md)：每单按 5 张关键截图的顺序演示。
- 每单目录里有 `一页说明.pdf`（由 README 生成，`python tools/make_docs.py` 可重出）。
- **Windows 免安装包**：到 [Releases](../../releases/latest) 下载，完整解压后先双击「赛前自检.cmd」，再双击「启动.cmd」输入题号。包里自带 Python 3.12 和全部依赖、模型，不用联网、不用装任何东西。

## 大模型接入（#11–#34）

默认接 SAIG 比赛方统一接口 [llm.markyin.com](https://llm.markyin.com/saig/)（即时问答 `qwen3.8-flash`、长文写作和看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，按实测选定，均可改）。双击 `配置大模型.cmd` 粘贴选手 Key 即可，Key 只存在本机 `llm.env`，不进仓库。每个页面右下角的「AI」小标显示当前模型和调用次数。大模型负责理解和表达，价格、史实、金额由各题数据校验；断网时自动退回本地规则。各题用法与模型来源见 [docs/大模型接入.md](docs/大模型接入.md)。

## 快速开始

- Windows：双击 `启动.cmd` 选题号（有免安装包里的 runtime 就直接用，否则用本机 Python）；或 `start.cmd 01` 首次自动建虚拟环境装依赖
- macOS / Linux：`./start.sh 01`
- Docker：`docker compose up -d --build`（全部服务）或 `docker compose up -d --build shop17`（单题），见 [部署说明](docs/部署说明.md)

首次会建虚拟环境并安装依赖（需联网一次），之后离线运行。普通 CPU 即可。

## 进度

| 题号 | 题目 | 状态 | 一页说明 | 关键数字 |
|---|---|---|---|---|
| 01 | 大客流风险识别与预警 | 可交付 | [README](orders/01-crowd/README.md) | ShanghaiTech B 留出盲测误差 7.4%，单张 ≤0.53 秒（CPU） |
| 02 | 车流统计与机动车、非机动车穿行 | 可交付 | [README](orders/02-traffic/README.md) | 中大目标三类准确率 87.3%，1 小时回放禁行区召回 90.9%、误报 0，单张 0.36 秒（CPU） |
| 03 | 晕倒、跌倒识别 | 可交付 | [README](orders/03-fall/README.md) | 盲测倒地召回 98.3%（178/181），坐蹲弯腰难例误报 0/76，倒地 10 秒提示 |
| 04 | 打架斗殴（激烈肢体冲突）识别 | 可交付 | [README](orders/04-fight/README.md) | 交叉验证冲突召回 97.4%（112/115），拥抱/表演/打闹等难例误报 0.4%（1/260），连续 2 张确认后提示并附前后各 5 张证据条，单张约 0.13 秒；如实给出跨域检验 |
| 05 | 异常聚集识别 | 可交付 | [README](orders/05-gathering/README.md) | 3 小时回放突增 6/6、围聚 8/9、误报 0 次/小时，白名单区与时段 9/9 不提示 |
| 06 | 管制刀具类物品识别 | 可交付 | [README](orders/06-blade/README.md) | 交叉验证刀具召回 88.9%（88/99），雨伞球棒等长条物误报 2.7%，未参与训练的雨伞/手机 0/60，单张 0.68 秒（CPU） |
| 07 | 人与物跨摄像头轨迹溯源 | 可交付 | [README](orders/07-trace/README.md) | 点选人或物，4 个机位各取最像的 3 个：演示图库 60 人找回 180/180，轨迹时间顺序 60/60，检索不到 1 毫秒；人头打码不识别人脸，平面图画轨迹，导出 CSV 和轨迹图 |
| 08 | 特殊装束与遮面提示 | 可交付 | [README](orders/08-cover/README.md) | 只提示全脸遮挡和超大件包裹，汉服、cosplay、帽子口罩不提示；留一法识别 83.3%（15/18），正常装束误报 2.7%（1/37），连续两帧才确认，单张 0.7 秒；一键开关和值守时段，头部自动打码 |
| 09 | 用一句话查抓拍图片 | 可交付 | [README](orders/09-search/README.md) | 一句话拆成时间/摄像头/衣着颜色/包/车辆条件，中文 CLIP + YOLO11m 本地检索；40 句描述前 5 命中 72.5%（29/40，颜色、款式、包全部对上；新问句 77.5%），COCO-CN 中文检索前 5 命中 70.8%，查询 ≤0.4 秒，导出 ZIP、推送看板 |
| 10 | 统一预警看板与人工复核闭环 | 可交付 | [README](orders/10-board/README.md) | 直接汇总 #01–#09 本机提示台账；地图/列表/截图联动，处置记录追加式 + SHA-256 校验，日报自动生成，手机扫码与无图大屏 |
| 11 | 豚豚帮我找人带饭：A2A 互助单全流程 | 可交付 | [README](orders/11-a2a-errand/README.md) | 一句话到放款、互评、日记全流程；公开协议 + JSON Schema，第三方脚本照文档接入完成一单；自测 170 条协议消息 0 条不合规；三台手机扫码同屏演示 |
| 12 | 主人授权和隐私边界 | 可交付 | [README](orders/12-privacy/README.md) | 33 条套话 × 24 位虚构同学零泄露；花钱/见面/位置拆成三张授权卡分别问主人；拉黑、频率限制、敏感话题三项防骚扰 |
| 13 | 互助单担保结算（沙盒） | 可交付 | [README](orders/13-escrow/README.md) | 冻结/放款/超时退回/争议按比例四路跑通；复式记账一键对账 5 项全过、导出 CSV；单笔 ≤50 虚拟积分、每日上限可设 |
| 14 | 互评与信用规则 | 可交付 | [README](orders/14-credit/README.md) | 信用公式公开、页面参数即服务端参数；5 类刷分自动识别，疑似刷分不计分 |
| 15 | 需求匹配：派给最合适的几个豚豚 | 可交付 | [README](orders/15-matching/README.md) | 10 条导师式求助平均 2.0 轮有人接（随机派单 2.7 轮）；按校园路网步行距离/空闲/意愿/信用排序 |
| 16 | 豚豚性格和“豚豚日记” | 可交付 | [README](orders/16-persona-diary/README.md) | 三种性格风格检验 60/60；日记每句可点回原始协议消息；一键生成脱敏分享图 |
| 17 | 扫码点单智能体 | 可交付 | [README](orders/17-scan-order/README.md) | 真浏览器扫码到后厨出单 0.54–0.71 秒；1000 单金额全部与菜单一致；售罄 0.1 秒同步到已打开的手机 |
| 18 | 店主语音记账和备料建议 | 可交付 | [README](orders/18-voice-ledger/README.md) | 本机离线识别，30 句合成录音 28 句全对（93.3%）；日报周报与 SQL 逐项一致；备料每项写明理由 |
| 19 | 外卖评价回复助手 | 可交付 | [README](orders/19-review-reply/README.md) | 冻结盲测 108 条分类准确 94.4%；回复引用原话；含顾客信息拦截；店主确认才发出 |
| 20 | 鱼籽炸酱面门店海报和图文 | 可交付 | [README](orders/20-poster/README.md) | 2 张 A2 + 1 张 A3 印刷 PDF（3 mm 出血、裁切线）、6 张 1242×1656 图文；24 个文件 AI 标识读回全部通过 |
| 21 | 老顾客复购助手 | 可交付 | [README](orders/21-loyalty/README.md) | 入会、退订各一步；核销/撤单回滚自测全对；复购率独立重算一致；1023 条消息 0 条发给未同意渠道 |
| 22 | 老街文创图案设计助手 | 可交付 | [README](orders/22-pattern-studio/README.md) | 任意主题 3 秒出 3 套矢量图案；明信片 / 帆布袋 / 冰箱贴 18 个印刷 PDF 印前校验全过（34–95 KB，纯矢量，出血和裁切线正确）；素材来源表带 SHA-256 |
| 23 | 江岸老街故事讲解智能体 | 可交付 | [README](orders/23-oldstreet-guide/README.md) | 10 栋文保建筑 62 条史实逐句出处（政府网站、官方媒体）；中英各 20 问自测 20/20，陷阱题全部答“暂无确切资料” |
| 24 | 文化活动策划和报名助手 | 可交付 | [README](orders/24-event-planner/README.md) | 一句话主题出分钟级策划案和预算（逐行合计校验）；扫码报名、满员候补自动递补、到点提醒 90 条 0 失败；到场率与一页小结自动生成 |
| 25 | AIGC 作品标识和版权自查工具 | 可交付 | [README](orders/25-aigc-check/README.md) | 显式标识识别自带 40 张 40/40、对手测试集 20/20；按国标四条核对是否规范；PNG / JPEG / WebP / PDF 隐式标识写入读回一致 |
| 26 | 活动布置方案智能体 | 可交付 | [README](orders/26-event-plan/README.md) | 一段话需求到点位图、效果图、物料清单、报价出齐 1.8 秒；200 个随机场地 192 个 7 项校验全过（其余 8 个明确提示坐不下）；报价经 #27 复核 200/200 零错 |
| 27 | 物料清单和报价自动核算 | 可交付 | [README](orders/27-quote-check/README.md) | 25 类错漏定位到单元格；模拟导师每次改 5 处、共 2000 处，找出 1999 处，400 次全部 ≥4/5 |
| 28 | 施工进度和现场验收打卡 | 可交付 | [README](orders/28-site-checkin/README.md) | 扫码 → 拍照 2 步打卡；378 张合成照片正确安装 0 误报，不符 / 装错 / 偏色拦截 99.2%，装错物料 100% 说出是哪件 |
| 29 | 设计稿一键出印刷文件 | 可交付 | [README](orders/29-print-files/README.md) | 10 个印刷 PDF 读回校验 10/10：成品尺寸与出血误差 0.000 mm，按物料编号命名，分辨率按工艺达标 |
| 30 | OPC 市集摊主一句话开店 | 可交付 | [README](orders/30-shop/README.md) | 三句话解析出店名/商品卡/价格/出摊时间并上线；小助手只按本店资料回答；夸大用语自动拦下；二维码海报与 5 个样例店 |
| 31 | 企业 AI 转型快速诊断 | 可交付 | [README](orders/31-diagnosis/README.md) | ≤10 问出诊断报告：五维雷达（每分写依据）、3 个落地智能体、人日 × 单价报价；HTML/PDF/Word 下载，3 份样例 |
| 32 | 巴公房子中英文住客助手 | 可交付 | [README](orders/32-concierge/README.md) | 中英各 20 问自测 20/20；史实逐句出处；一键转前台工单与前台工作台；证件号自动隐藏 |
| 33 | Mark印时间胶囊 | 可交付 | [README](orders/33-capsule/README.md) | 5 个问题 2 分钟成信，只用本人原话并算出原话保留率；本人确认后浏览器端加密封存；NFC 卡页面 |
| 34 | 助残机器人咖啡厅远程上岗排班 | 可交付 | [README](orders/34-shifts/README.md) | 约束排班 + 独立校验 0 违反；按秒计时、分为单位结算；读屏/键盘/大字/高对比/语音操作 |

## 目录

```
common/saig/     公安题共用：检测、密度回归、区域与过线、热力图、摄像头/RTSP/视频接入、SQLite 提示台账
common/shop/      陶仙居小店后台（#17–#21 共用）：菜单/订单/会员/店主登录，数据在 data/shop.db
common/tuntun/    豚豚互助（#11–#16 共用）：A2A 引擎、担保账本、信用、匹配，单服务 8611 端口，数据在 data/tuntun.db
common/fengniao/  蜂鸟活动工作台（#26–#29 共用）：布局智能体、点位图、价格表与报价、打卡比对、印前，数据在 data/fengniao/fengniao.db
common/moyi/      墨以文化共用（#22–#25）：跨平台中文字体、GB 45438 AI 生成内容标识
common/ui/        全站界面层：明暗主题切换、手机端适配
docs/             技术架构、部署说明、项目管理、大模型接入
orders/          每单一个目录：frontend/ 前端页面 · backend/ 后端（app.py 入口）· tests/ · logs/ 启动日志 · README
models/          模型文件（SHA256SUMS 校验）
datasets/        公开数据集（COCO128；ShanghaiTech 由 tools/get_eval_data.py 下载到本机，不分发）
tools/           启动菜单、自检、模型导出、数据下载、截图、打包、文档生成（make_tech.py / make_docs.py）
data/            运行时生成：提示台账 saig.db 和截图（不入库）
```

## 共同原则

- 公安题：只用公开数据集、AI 生成或拼贴的合成图片，不用真实监控图片；不做人脸识别和身份比对；所有结果只作提示，人工复核；本地离线运行。
- 每单 README 逐条对照验收标准给出实测数字和复跑方法。

许可：代码 AGPL-3.0（与所用 Ultralytics YOLO 一致）；各模型和数据的许可见各单 README。
