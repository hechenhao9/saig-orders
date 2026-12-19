# #17 扫码点单智能体 · 一页说明

**一句话**：顾客用微信或手机相机扫桌上的二维码，就能看菜单、问「两个人吃什么、不吃辣、60 块以内」、下单（堂食或打包）；后厨屏在 1 秒内响铃、语音播报并可自动出 58mm 小票；店主在后台改价、标记售罄，所有开着的顾客点单页马上同步。长辈可切到大字「长辈模式」，点「推荐一份」、「读给我听」。

本单属于陶仙居**小店后台**：#17 扫码点单、#18 语音记账、#19 评价回复、#20 海报图文、#21 会员复购共用一个程序和一份数据（`data/shop.db`）。扫码下的单自动进 #18 的账、给 #21 的会员积分；菜单价格 #20 海报直接读。


**菜品照片**：店主在「菜单」页点菜名左边的方框，手机直接拍照或选图；服务端转正方向、去掉照片里的 EXIF（含拍摄地点）、裁成 4:3，已打开的顾客手机 1 秒内换上新图，可随时删除（自测 `test_owner_uploads_dish_photo_and_phone_sees_it`）。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 双击仓库根目录 `start.cmd 17`，浏览器自动打开后厨屏 `http://127.0.0.1:8017/admin/kitchen` |
| macOS / Linux | `./start.sh 17`（或 `python run.py 17`） |

- 第一次打开会让店主设一个密码。后台（后厨屏、改价、记账、会员）只有店主密码能进；顾客扫码只能看到点单页。
- **手机点单**：电脑和手机连同一个 Wi-Fi，后台「桌码」页打印每张桌的二维码贴到桌上（二维码里是这台电脑的局域网地址，启动时也会在窗口里打印出来）。店里有固定 IP、内网穿透或域名时，在「桌码」页填上，二维码自动换成新地址。
- **后厨出票**：把 58mm 小票打印机设为默认打印机，勾选「来单自动打印小票」。Chrome 加启动参数 `--kiosk-printing` 可以不弹打印窗直接出票；不接打印机也能只看屏幕。
- 不需要联网、不需要显卡，普通电脑即可。可选：设置 `SHOP_LLM_BASE_URL / SHOP_LLM_API_KEY / SHOP_LLM_MODEL`（兼容 OpenAI 接口，如 DeepSeek），「问一问」的回答会更口语；不设也完全可用，推荐的菜始终按菜单规则算。

## 五分钟演示

1. 手机扫 A3 桌码，点「两个人吃什么」或输入「三个人，带小孩，60 块以内」：给出鱼籽炸酱面 + 牛肉炸酱面 + 儿童小份 + 凉拌黄瓜共 58 元，点「全部加入」（截图 1）。
2. 点「选好了」看核对单：每行「单价 × 数量 = 小计」，填备注后「确认下单」；出现取餐号，进度条「后厨已收单 → 正在做 → 已出餐」由后厨实时推回手机（截图 2）。
3. 电脑后厨屏：新单闪烁、响铃、语音「B1 桌新订单，牛肉炸酱面 1 份……」，每单显示扫码到收单秒数和推送毫秒数；「开始做 / 出餐 / 已收款 / 打印小票 / 取消」（截图 3）。
4. 顾客正在核对订单时，店主在「菜单」页把双份鱼籽炸酱面标售罄、牛肉炸酱面改成 23 元：手机 0.1 秒内提示「刚刚卖完了，已从购物车拿掉」「价格调整为 ¥23」，合计自动变（截图 4）。就算手机断网没收到，下单时服务器也会按最新价格核对，不一致就拦下并列出变化。
5. 切「长辈模式」：大字大按钮、只留面/套餐/饮品；「推荐一份」直接配好单人套餐并读出来，核对页「读给我听」朗读菜名和总价；右边是可打印的 A4 桌码（截图 5）。

导师现场验：用自己手机扫桌码点单，后厨屏同时看到。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 扫码到后厨收单 ≤1 分钟 | 30 | 服务器推送（SSE），后厨屏收到即自动回执记时；断线 2 秒自动重连并补拉当天订单；后厨屏可响铃、播报、自动出票 | 真浏览器手机尺寸、5 位模拟顾客（打开桌码页→问一问→加入→核对→下单）：**打开页面到后厨屏出现 0.54–0.71 秒**，点「确认下单」到后厨屏出现 116–207 毫秒。服务器侧 60 部手机同时开着点单页时，连下 30 单推送延迟中位 29 毫秒、最长 32 毫秒。真人挑菜的时间另算，系统本身耗时不到 1 秒 |
| 金额与菜单价格完全一致 | 25 | 金额只在服务器按当前菜单计算（单位：分，整数），不信手机传来的价格；手机看到的价格和服务器不一致就 409 拦下，列出哪道菜改价/售罄 | 1000 个随机购物车（1–6 道菜 × 1–5 份，其中 200 个伪造了价格）：**1000/1000 金额与菜单逐项相符**；改价、售罄后用旧价格下单均被拦下 |
| 售罄改价即时生效 | 20 | 改价/售罄写库即推送到所有打开的点单页，购物车里的售罄菜自动拿掉并提示；每次改价有记录；「一键恢复全部售罄」 | 后台点售罄到顾客页提示 **105 毫秒**，改价到顾客核对单金额更新 **77 毫秒** |
| 老人也会用 | 15 | 长辈模式：字号 20–24px、按钮 48px、隐藏次要分类和问答；「推荐一份」一键配餐；「读给我听」朗读菜单和核对单（浏览器自带语音，不联网）；下单前必经核对页；取餐号 44px；记住上次的模式 | 截图 5；全程 3 次点击可下单（长辈模式→推荐一份→确认下单） |
| 说明 | 10 | 本页 + 一键启动 + 桌码打印 + 自测 | — |

复跑：`python -m pytest orders/17-scan-order/tests -q`（7 项：权限、1000 单金额、改价售罄拦截、异常输入、会员优惠接口、问一问、推送延迟），结果写入 `test_results.json`；端到端和截图：先启动程序，再 `python tools/shot17.py http://127.0.0.1:8017`，结果写入 `e2e_results.json`。

## 「问一问」能回答什么

价格（「牛肉面多少钱」）、辣不辣、有没有素的、含不含鱼/蛋/大豆等过敏原、几个人吃什么、预算多少以内、带小孩、营业时间和地址。全部从当前菜单数据里取：售罄的菜不会推荐，过敏原避开，预算超了会明说「预算有点紧，最便宜要 xx 元」。不会编造菜单里没有的菜和功效。

## 红线自查

- 不写极限词和功效：菜单描述只写做法和配料；后台新增菜品时介绍里出现「最、第一、正宗、顶级、唯一、治、养生」等词会拦下；接入大模型时回答含这些字眼会被丢弃，改用规则答案；自测检查问一问的回答不含「最」「第一」「正宗」。
- 不收集个人信息：点单不需要登录、不要手机号；订单只记桌号和菜。会员是顾客自愿另外加入（见 #21）。
- 不接真实支付：订单标「未付/已付」，由柜台收款后点「已收款」。

## 数据和许可

- 菜单和价格是参考武汉同类面馆自拟的示例，店主在后台改成自己的；示例地址需改成门店真实地址。
- 演示订单由 Playwright 脚本模拟顾客生成；首页可载入 30 天模拟流水（带「模拟」标记），正式营业前一键清除，真实订单不受影响。
- 依赖：FastAPI、Uvicorn（MIT/BSD）、qrcode（BSD）。代码随仓库 AGPL-3.0 开源。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，4 个页面（`orders/17-scan-order/frontend/`：kitchen.html、menu.html、order.html、tables.html），共用资源 `common/shop/frontend/`（店主登录、后台框架）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/17-scan-order/backend/app.py`，共用引擎 `common/shop/`；本题模块 `app.py`、`o17_chat.py`、`routes.py`；42 个 REST 接口，接口文档 `http://127.0.0.1:8017/docs` |
| 数据库 | SQLite（WAL 日志）：`data/shop.db`（菜单、订单、会员、记账，#17–#21 共用，`common/shop/db.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/17-scan-order/backend/o17_chat.py`；用途：点单问答；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 17` → `http://127.0.0.1:8017/`；Docker：`docker compose up -d shop17` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 17` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/17-scan-order/tests`（8 个用例） |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `17`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 17`、macOS/Linux `./start.sh 17`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 17`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build shop17`，安全组放行 `8017` 端口后访问 `http://<服务器IP>:8017/`；日志 `docker compose logs -f shop17`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/shop.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/17-scan-order/`、`common/shop/` 共 18 次提交（12-18 15:16 至 12-19 05:29，UTC 时间），完整记录 `git log -- orders/17-scan-order common/shop`。
- **最近提交**：

  - `150e9dd` 12-19 05:29　#08 补技术说明、AI 使用与引用声明、启动日志、后台界面截图、一页说明 PDF；验收索引重出
  - `02b509a` 12-19 05:28　接口文档页 /docs 离线可用（自带 Swagger UI，Apache-2.0）；每题补后台界面截图 screenshots/6_后台接口文档.png（to
  - `be30f71` 12-19 05:15　技术说明：#04 #07 #08 #09 对应 compose 服务名
  - `973cb3d` 12-19 05:14　#07 #09 补技术说明、AI 使用与引用声明、启动日志、一页说明 PDF；验收索引与演示脚本重出
  - `6de8cc2` 12-19 05:00　代码规范：加入 ruff（pyproject.toml）并进 CI；清理 61 处未用导入、9 处未用变量；README 模型名改为直接读取 llm.py 默认
  - `1fb0ee7` 12-19 04:49　手机页面：主题按钮与右下角 AI 状态条自动抬到底部标签栏、输入框之上，不再挡住「豚豚 / 日记 / 我的」和发送按钮；#24 扫码签到多策略解二维码（原图 /

- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。
- **质量保证**：`tests/` 8 个用例；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。

### 完整文件目录

```
orders/17-scan-order/
├── backend/
│   ├── app.py  # #17 扫码点单 — 启动陶仙居小店后台（http://127.0.0.1:8017/），默认打开后厨屏。
│   ├── o17_chat.py  # #17 点单页的「问一问」：按菜单数据回答价格、辣度、荤素、过敏原，按人数和预算推荐。
│   └── routes.py  # #17 扫码点单：顾客手机点单页、后厨屏、菜单管理、桌码打印，以及店主后台首页的数据接口。
├── frontend/
│   ├── kitchen.html
│   ├── menu.html
│   ├── order.html
│   └── tables.html
├── logs/
│   └── 启动日志.log
├── screenshots/  （6 个文件）
├── tests/
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   └── test_17.py  # #17 自测：金额与菜单完全一致、改价/售罄拦截、权限、问一问、后厨推送延迟。
├── README.md
├── e2e_results.json
├── test_results.json
└── 一页说明.pdf

common/shop/   （本题共用引擎）
├── fonts/
│   ├── MaShanZheng.ttf
│   ├── NotoSansSC.ttf
│   ├── NotoSerifSC.ttf
│   └── ZCOOLXiaoWei.ttf
├── frontend/
│   ├── admin.html
│   ├── login.html
│   ├── shop.css
│   └── shop.js
├── __init__.py
├── app.py  # One local web app for the whole shop: customers' phones, the
├── db.py  # 陶仙居小店后台的共享数据：菜单、订单、会员、记账都在同一个本地 SQLite 文件里（data/shop.db）。
└── demo.py  # 模拟数据：30 天订单流水、天气、会员（全部 demo=1，后台一键清除，换成真实经营数据）。
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 本机模型：Matcha-TTS 中文女声 + Vocos 声码器（sherpa-onnx 本机合成朗读语音，接口 `/api/tts`；兜底为浏览器语音），在本机 CPU 推理，不上传数据
- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：点单问答；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- [qrcode](https://github.com/lincolnloop/python-qrcode)（BSD）
- 菜单与价格为自拟示例，店主后台可改
- 朗读声音：[Matcha-TTS 中文女声](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models)（k2-fsa 发布的 matcha-icefall-zh-baker，用标贝中文标准女声音库训练，该音库限非商用）+ [Vocos 声码器](https://github.com/gemelo-ai/vocos)（MIT），由 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）在本机合成，不联网；模型在 `models/tts-zh-baker/`，没有模型时自动退回浏览器自带语音
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. Mehta S. et al. Matcha-TTS: A Fast TTS Architecture with Conditional Flow Matching. ICASSP 2024.
2. Siuzdak H. Vocos: Closing the Gap Between Time-Domain and Fourier-Based Neural Vocoders for High-Quality Audio Synthesis. ICLR 2024.

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
