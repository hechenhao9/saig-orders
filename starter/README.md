# 比赛起手模板

开赛时把这个目录复制成新仓库，第一道题十分钟内就能有：前后端分离、数据库、手机适配、明暗主题、
大模型（带调用记录）、自动检查、一键上线。2026 年这些是在最后 6 小时里给 34 道题补的，这次提前备好。

打法和时间安排见 [docs/打法.md](docs/打法.md)，交付前怎么自查见 [docs/交付前自查.md](docs/交付前自查.md)，赛前要准备的事见 [docs/赛前清单.md](docs/赛前清单.md)。开赛第一小时要填的 [docs/标准卡.md](docs/标准卡.md) 记着选手的要求、表单每一栏和导师怎么验收。

## 十分钟上手

需要 Python 3.12、[uv](https://docs.astral.sh/uv/)、Node.js 22.18 或更新。Windows、macOS、Linux 都可以。

```bash
uv sync                     # 装后端依赖（版本锁在 uv.lock）
npm install                 # 装前端依赖（版本锁在 package-lock.json）
cp .env.example .env        # 填大模型接口地址、密钥、模型名
uv run python scripts/llm_check.py      # 用真实接口测三种调用，顺便测速
uv run python scripts/dev.py 00         # 起示例题：后端 + 前端，改代码自动刷新
```

## 开一道新题

```bash
uv run python scripts/new_order.py 07 trace "跨镜头找人" --mentor "T01 公安视觉" --grade S
npm install
uv run python scripts/dev.py 07
```

生成的 `orders/07-trace/` 里带着一套能跑的示例（一句话或一张照片生成工单、流式问答、问答入库），照着改。
示例代码没换掉之前，`scripts/audit.py` 会一直提醒：

| 要改的 | 文件 |
|---|---|
| 拆题卡片：验收标准、证据、演示动作、红线、三分钟路线（先填完再开工） | `acceptance.toml` |
| 数据表 | `backend/order07/models.py` |
| 接口的输入输出、要大模型输出的结构 | `backend/order07/schemas.py` |
| 提示词 | `backend/order07/prompts.py` |
| 业务逻辑 | `backend/order07/service.py` |
| 接口 | `backend/order07/routes.py` |
| 页面 | `frontend/src/` |
| 给导师看的说明 | `README.md` |

题号、标题、端口只写在 `order.toml` 一处，后端、前端、脚本、部署文件都从那里读。
每题的后端包名带题号（`order07`），所有题可以在同一个环境里一起跑测试，互不冲突。

## 目录

```
packages/kit/     各题共用的后端底座 saigkit：配置、数据库、大模型、图片上传、应用工厂
packages/ui/      各题共用的界面库：外框、明暗主题、手机适配、接口调用、提示条、大模型面板
orders/NN-名字/   一道题 = order.toml + frontend/ + backend/ + acceptance.toml + README.md
scripts/          新建题目、开发启动、提交前自查、记分表、大模型自检、上线冒烟、录视频（video/）
deploy/           镜像、容器编排、反向代理（后两个由脚本生成）
competition.toml  当届计分规则，记分表按它算
```

## 常用命令

| 做什么 | 命令 |
|---|---|
| 提交前自查（和自动检查同一套） | `uv run python scripts/check.py` |
| 记分表，并刷新各题 README 的评委速览 | `uv run python scripts/status.py --write` |
| 交付前查“假 AI”、写死演示、模板残留的痕迹 | `uv run python scripts/audit.py` |
| 只起后端（评委电脑、服务器） | `uv run python -m saigkit.run 07` |
| 本机模拟线上 | `npm run build && docker compose -f deploy/compose.yaml up --build` |
| 上线后检查每题能打开、大模型配好了 | `uv run python scripts/smoke.py http://服务器地址` |
| 按脚本真实点击，录带字幕的演示视频 | `node scripts/video/record.mjs 07`（脚本是每题的 `video.mjs`） |
| 线上出问题，退回上一个版本 | 服务器上 `bash /opt/saig/release.sh rollback` |

## 几条固定做法

- **大模型是主功能，不是可选项。** 没配置时接口直接报错、页面右上角提示，不悄悄退回规则程序。
- **每条产出标来源。** 接口把 `provenance`（模型名、耗时、降级原因）和结果一起返回，页面用 `<SourceTag>` 照着标；规则生成的标“非 AI”。只有真的换了备用模型才写降级原因。
- **大模型出错不装没事。** 超时、限流、被截断各有各的处理（重试、换备用模型、加大额度），连重试在内有总时限；都不行就明确报错，报错里不带接口返回的原文和密钥。
- **公网网址有调用上限。** 每小时调用数到 `LLM_MAX_CALLS_PER_HOUR` 就先拒绝，保住密钥额度。
- **每题首页有“评委体验”。** `<JudgeTour>` 一键用样例走完主流程，每一步调真实接口，和手动操作是同一条路；哪一步没走通，原因留在卡片上，可以从那一步重试。
- **README 开头是给评委的速览**，由拆题卡片生成，没做到的照实写“未达标”。
- **模型只负责理解和表达。** 价格、库存、金额、史实由我们自己的数据给出，并对模型输出做校验。
- **测试用的大模型替身只验证我们自己的代码。** 真模型的效果用 `llm_check.py` 和当面演示来验。
- **记分表只认保守分。** “自己测过”不算数，在选手电脑上实跑过或导师看过才算，而且要写凭证（什么时候、谁、看到了什么），不写脚本不认。
- **数据库加字段不用删库。** 启动时自动补上新加的可空列或带默认值的列；其它改动明确报错，不带病启动。
- **上传的图片先校验再用。** `saigkit.uploads.read_photo` 真的解码一遍、摆正方向、缩到长边 1568 像素，再交给看图模型。
- **视频不摆拍，数字不手写。** 演示视频由 `video.mjs` 驱动真实浏览器录制；旁白里的每个数字都和当时的页面核对，对不上就不出片。
- **时间一律带时区存 UTC**，前端按本地时间显示。
- **前端只写相对地址 `api/...`**，同一份产物在本机、子路径、域名下都能用。

## 上线

1. 服务器上跑一次 `deploy/server-setup.sh`，把 `.env` 放到 `/opt/saig/.env`。
2. 在 GitHub 仓库设置里填 `DEPLOY_HOST`、`DEPLOY_USER`、`DEPLOY_SSH_KEY`，并把变量 `DEPLOY_ENABLED` 设为 `true`。
3. 之后每次推送到 main，自动检查通过后才上线，每题的地址是 `http://服务器地址/NN-名字/`。
   上线后自动做冒烟检查，不通过就自动退回上一个版本。
4. 有域名时在 `competition.toml` 里填 `site_address` 并重新运行 `scripts/gen_deploy.py`，Caddy 自动申请证书走 https。
   手机上用摄像头、麦克风要求 https，有这类题就要配域名。

镜像在 GitHub 上构建后整包传到服务器，服务器不需要访问镜像仓库。GitHub 用不了时的备用办法见 [docs/赛前清单.md](docs/赛前清单.md)。
模板示例题只在还没有别的题时才会部署，不会出现在正式的作品目录里。
