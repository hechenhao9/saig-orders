# #11 豚豚帮我找人带饭

> 一句话说清：给谁用、解决什么问题。（写给评委看，先结论后细节。）

<!-- overview:start -->
**评委速览**

| 要求 | 达标 | 证据或说明 |
|---|---|---|
| 手机适配 | ❌ 未达标 |  |
| 明暗主题 | ❌ 未达标 |  |
| 前后端分离 | ❌ 未达标 |  |
| 数据库持久化 | ❌ 未达标 |  |
| 大模型为主路径并标注来源 | ❌ 未达标 |  |
| 公网网址 | ❌ 未达标 |  |
| 演示视频 | ❌ 未达标 |  |

**三分钟路线**

<!-- overview:end -->

## 亮点

- （三到五条，每条一句。只写评委能当场看到的，其中一条写清和常见做法不一样的地方。）

## 怎么运行

- 在线地址：`http://<服务器>/11-errand/`
- 本机启动：`uv run python scripts/dev.py 11`（后端 8111 端口，前端地址看终端输出）
- 接口文档：启动后打开 `http://127.0.0.1:8111/docs`（线上是 `http://<服务器>/11-errand/docs`）

## 验收对照

<!-- acceptance:start -->
| 验收标准 | 分值 | 当场可核对的证据 | 怎么演示 | 现在到哪一步 |
|---|---|---|---|---|
<!-- acceptance:end -->

## 大模型在这道题里做什么

| 用途 | 模型角色 | 提示词 | 调用位置 | 输出怎么把关 |
|---|---|---|---|---|
| 把一句话整理成工单 | 即时问答 | `backend/order11/prompts.py` 的 `TRIAGE` | `backend/order11/service.py` 的 `create_ticket` | 按 `TicketDraft` 校验结构，不合格让模型改一次，仍不合格就报错不入库 |
| 看照片整理成工单 | 看图 | `backend/order11/prompts.py` 的 `TRIAGE_PHOTO` | `backend/order11/service.py` 的 `create_ticket_from_photo` | 图片先校验、摆正、缩小；输出同样按 `TicketDraft` 校验；要求看不清就写看不清 |
| 就工单内容答疑 | 即时问答 | `backend/order11/prompts.py` 的 `ANSWER` | `backend/order11/service.py` 的 `answer` | 上下文只给这张工单，要求没有的信息直说没有；完整答完才入库 |

每条 AI 产出下方都标着实际作答的模型和耗时；规则生成的内容标“非 AI”。页面右上角点模型名，可以看到每一次调用的记录。

## 技术说明

- 前端 `frontend/`：React + TypeScript + Vite，只通过 `api/...` 接口取数据，不直接碰数据库。
- 后端 `backend/`：FastAPI + SQLAlchemy，数据存 SQLite（`data/11-errand.db`），重启不丢；大模型调用记录单独存 `data/11-errand.calls.db`。
- 手机适配和明暗主题来自共用界面库 `packages/ui`。
- 自动测试：`uv run pytest orders/11-errand/backend`（内存数据库 + 大模型替身，只验证我们自己的代码）。

## 数据与素材来源

| 内容 | 来源 | 许可 |
|---|---|---|
| （示例）演示用工单文本 | 自己编写 | — |

## AI 使用声明

- 运行时使用的大模型：见上表，接口与模型名在 `.env` 中配置。
- 开发过程使用了 AI 编程助手，代码经人工审阅和测试。
