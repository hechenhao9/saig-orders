# SAIG 比赛 34 单 · 可运行交付

每单一个目录 `orders/<题号>-<短名>/`，里面有可运行程序、一页说明（README.md）、5 张关键截图（screenshots/）和自测（tests/、evaluate.py）。

## 快速开始

- Windows：双击 `start.cmd`（默认 #01），或在命令行 `start.cmd 01`
- macOS / Linux：`./start.sh 01`
- Docker：`docker build -t saig . && docker run -p 8001:8001 saig 01`

首次会建虚拟环境并安装依赖（需联网一次），之后离线运行。普通 CPU 即可。

## 进度

| 题号 | 题目 | 状态 | 一页说明 | 关键数字 |
|---|---|---|---|---|
| 01 | 大客流风险识别与预警 | 可交付 | [README](orders/01-crowd/README.md) | ShanghaiTech B 留出盲测误差 7.4%，单张 ≤0.53 秒（CPU） |
| 02 | 车流统计与机动车、非机动车穿行 | 可交付 | [README](orders/02-traffic/README.md) | 中大目标三类准确率 87.3%，1 小时回放禁行区召回 90.9%、误报 0，单张 0.36 秒（CPU） |
| 03 | 晕倒、跌倒识别 | 可交付 | [README](orders/03-fall/README.md) | 盲测倒地召回 98.3%（178/181），坐蹲弯腰难例误报 0/76，倒地 10 秒提示 |
| 05 | 异常聚集识别 | 可交付 | [README](orders/05-gathering/README.md) | 3 小时回放突增 6/6、围聚 8/9、误报 0 次/小时，白名单区与时段 9/9 不提示 |
| 10 | 统一预警看板与人工复核闭环 | 可交付 | [README](orders/10-board/README.md) | 直接汇总 #01–#09 本机提示台账；地图/列表/截图联动，处置记录追加式 + SHA-256 校验，日报自动生成，手机扫码与无图大屏 |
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

## 目录

```
common/saig/     公安题共用：检测、密度回归、区域与过线、热力图、摄像头/RTSP/视频接入、SQLite 提示台账
common/shop/      陶仙居小店后台（#17–#21 共用）：菜单/订单/会员/店主登录，数据在 data/shop.db
common/fengniao/  蜂鸟活动工作台（#26–#29 共用）：布局智能体、点位图、价格表与报价、打卡比对、印前，数据在 data/fengniao/
orders/          每单一个目录
models/          模型文件（SHA256SUMS 校验）
datasets/        公开数据集（COCO128；ShanghaiTech 由 tools/get_eval_data.py 下载到本机，不分发）
tools/           模型导出、数据下载、截图脚本
data/            运行时生成：提示台账 saig.db 和截图（不入库）
```

## 共同原则

- 公安题：只用公开数据集、AI 生成或拼贴的合成图片，不用真实监控图片；不做人脸识别和身份比对；所有结果只作提示，人工复核；本地离线运行。
- 每单 README 逐条对照验收标准给出实测数字和复跑方法。

许可：代码 AGPL-3.0（与所用 Ultralytics YOLO 一致）；各模型和数据的许可见各单 README。
