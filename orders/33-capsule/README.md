# #33 Mark印时间胶囊：写给十年后的自己 · 一页说明

**一句话**：小印陪你聊 5 个小问题（可点选、可语音、可跳过），只用你自己的话排成一封写给十年后的信，逐句标出哪些字是你说的、哪些是系统加的衔接词，算出「原话保留率」；配一张本机程序画的汉口江滩插画（或你自己的照片），**本人勾选确认后**才在浏览器里用你的取信口令加密，服务器只存密文；最后得到一个短链接，可一键写进 NFC 卡（Mark印卡），也能打印卡面。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows | `start.cmd 33`，浏览器打开 `http://127.0.0.1:8033/` |
| macOS / Linux | `./start.sh 33` 或 `python run.py 33` |

- 完全离线，不需要任何密钥。数据在仓库根目录 `data/33/capsules.db`（SQLite，只有密文）。
- 手机碰卡 / 扫码：用 `SAIG_HOST=0.0.0.0` 启动，二维码和卡里写的网址自动换成电脑的局域网地址；正式活动设 `SAIG33_PUBLIC_BASE=https://你的域名`（https 下安卓 Chrome 可网页一键写卡）。
- 可选大模型润色：设 `SAIG_LLM_BASE_URL` / `SAIG_LLM_API_KEY` / `SAIG_LLM_MODEL`，页面出现「大模型润色」按钮；润色稿只要多出一个你没说过的实词就被拒绝。不设则显示「离线引擎」。
- 自测：`python -m pytest orders/33-capsule/tests -q`（15 项）；评测：`python orders/33-capsule/backend/evaluate.py`（需要 Node，或用 Playwright 自带的 Node）。

## 五分钟演示

1. 打开首页，回答 5 个问题：可以点快捷回答、打字、按 🎤 说话，也可以点「跳过」。答得太短时，小印会追问一句。右上角 3 分钟倒计时，顶栏一直显示「未保存 · 只在本页内存」（截图 1）。
2. 答完自动成信，显示原话保留率（示例 88.2%）。信纸上按来源标色：黄色是你的原话，蓝色虚线是衔接词，绿色是「我→你」的人称调整；右边是逐段「原话对照」，去掉的口头语用删除线标出。点「自己改改」可以随便改，改动部分标紫色并计入你的字（截图 2）。
3. 配图：按你话里的线索自动选好（老周说了「凌晨」，自动选的是「冬·星夜·江滩天际线」；截图里换成了「秋·黄昏」），可以换场景、季节、光线，也可以用自己的照片。点「本人确认」弹出确认层，写明「尚未保存，服务器上 0 条记录」；不勾选确认，「加密封存」按钮点不了（截图 3）。
4. 勾选确认后点「加密封存」。浏览器用 PBKDF2（20 万次）派生密钥，再用 AES-256-GCM 加密，服务器只收到密文。之后会生成短链接、二维码、NDEF 字节和可打印卡面（SVG / PNG）。手机打开卡片页能看到火漆信封、开启日倒计时（3652 天）、「写入 NFC 卡」和二维码（截图 4）。
5. 在卡片页输入取信口令，本机解密出信。如果还没到开启日，会提示「你本人提前打开，别人看不到」。「公开这封信」默认关闭，打开要单独勾选同意，之后随时能关；关掉后服务器立刻删掉那份明文。也可以凭口令删除整个胶囊（截图 5）。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 3 分钟内完成 | 30 | 5 个短问题 + 快捷回答 + 语音 + 可跳过；成信、配图都是本机即时完成；全程倒计时 | 截图流程（按模拟的答题节奏计时）用时 **2:02**。按输入速度估算（`eval_results.json`）：5 段对话按各自的输入方式，4/5 在 3 分钟内；全部用语音时 5/5 在 3 分钟内（最长 169 秒）。一个字一个字打出 117 字的学生约 216 秒。成信耗时不到 5 毫秒 |
| 文字是用户自己的意思 | 30 | 确定性成文：正文只用你的原话，只允许加固定词表里的衔接词（11 个），只在「问你 / 希望你」两段把指未来自己的「我」改成「你」；口头语（嗯 / 那个 / 然后…）删掉并标出；大模型润色会经过「不许加新实词」的校验 | 5 段虚构对话（话少的、话痨的、学生、新手妈妈、汉口早点铺老板）的原话保留率分别为 **90.0 / 97.2 / 88.0 / 85.9 / 88.2%**，最低 85.9%，平均 89.9%；5/5 段对话里，用户说过的每个字都按原顺序留在信里（pytest 逐段比对） |
| 页面好看 | 20 | 暖色信纸、程序生成的汉口江滩 / 海边 / 山野插画（4 季 × 3 种光线）、火漆信封动画、卡面正反面设计；手机 390 宽单独排版 | 见截图 1–5 |
| 说明完整 | 20 | 本页 + 页面内每一步的隐私说明 + NFC 写卡备用办法（NFC Tools 步骤、NDEF / TLV 十六进制） | — |

## 红线怎么守：内容只本人可见，公开须本人同意

- **确认前不保存**：聊天、成信、配图都只在网页内存里完成，前端代码只在两处发 POST：一处是「加密封存」，一处是本人主动点的「大模型润色」（pytest 检查了这一点）。服务器拒收没有 `confirmed_by_owner` 的请求。测试验证确认前数据库里 0 条记录。
- **服务器读不到**：加密在浏览器里完成。手机走局域网 http 时浏览器没有 Web Crypto，会自动换成同算法的纯 JS 实现，测试里和 WebCrypto 逐字节一致。数据库只存密文、盐、IV 和「口令凭证」的 SHA-256，没有明文字段；带 `letter` / `text` 字段的请求直接返回 422。照片和信一起加密，卡面只用程序插画。
- **公开**：默认关闭，需要本人解锁后单独勾选「我本人同意公开」；关闭后明文立即从库里删除。删除和公开都要凭口令派生的凭证，同一个胶囊连错 10 次锁 10 分钟。
- 语音输入要先点一次确认：页面说明浏览器的语音识别可能会把声音交给浏览器厂商处理。插画标有「程序生成插画」，界面文案不含极限词（有测试检查）。

## 数据说明

5 段示例对话（`samples/conversations.json`）里的人物、店铺和经历都是虚构的，不含任何真实个人信息。插画由本机程序绘制，「Mark印」只用文字字样，没有模仿任何真实标志。

## 局限

- 网页一键写卡（Web NFC）只支持安卓 Chrome，而且需要 https。其他情况按页面上的步骤用 NFC Tools 写入网址，或把 NDEF 字节交给写卡器。
- 口令无法找回，这是「服务器读不到」的代价；口令太弱时，拿到密文的人可以离线猜。建议口令 8 位以上。
- 衔接词是规则拼的，回答特别短（比如每题只有 1–2 个字）时读起来会比较碎，保留率也会降到 85% 以下，页面会如实显示，并提示多写一句。
- 用时是按输入速度估算的，不是真人实测。长段打字的用户可能超过 3 分钟，建议用语音。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 `frontend/` | 原生 HTML + CSS + JS，2 个页面（`orders/33-capsule/frontend/`：card.html、index.html），共用资源 `common/static/`（saig.css、theme.js）、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |
| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/33-capsule/backend/app.py`；本题模块 `app.py`、`capsule_core.py`、`evaluate.py`；11 个 REST 接口，接口文档 `http://127.0.0.1:8033/docs` |
| 数据库 | SQLite：`data/capsules.db`（胶囊元数据；正文在浏览器端加密后才入库） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/33-capsule/backend/app.py`；用途：信封插画；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 33` → `http://127.0.0.1:8033/`；Docker：`docker compose up -d capsule33` |
| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py 33` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |
| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |
| 测试 | `python -m pytest orders/33-capsule/tests`（15 个用例）；`python orders/33-capsule/backend/evaluate.py` 按验收标准自测 |

### 部署

1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `33`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。
2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd 33`、macOS/Linux `./start.sh 33`（首次自动建虚拟环境并安装 `requirements.txt`），之后 `python run.py 33`。
3. **云服务器 / 独立访问地址**：`docker compose up -d --build capsule33`，安全组放行 `8033` 端口后访问 `http://<服务器IP>:8033/`；日志 `docker compose logs -f capsule33`。
4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。
5. **数据与备份**：`data/capsules.db` 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。

### 项目管理

- **版本管理**：本题代码在 Git 主干 `main`，`orders/33-capsule/` 共 11 次提交（12-18 15:39 至 12-19 05:00，UTC 时间），完整记录 `git log -- orders/33-capsule`。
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
orders/33-capsule/
├── backend/
│   ├── app.py  # #33 Mark印时间胶囊：写给十年后的自己。
│   ├── capsule_core.py  # Pure helpers for #33: NDEF URL record bytes, the 'no new con
│   └── evaluate.py  # #33 评测：5 段虚构对话 → 原话保留率、是否一字不漏、预计完成用时。写入 eval_results.json。
├── frontend/
│   ├── app.js
│   ├── card.css
│   ├── card.html
│   ├── card.js
│   ├── cardart.js
│   ├── composer.js
│   ├── cover.js
│   ├── index.html
│   ├── sealcrypto.js
│   └── style.css
├── logs/
│   └── 启动日志.log
├── samples/  （1 个文件）
├── saves/  （0 个文件）
├── screenshots/  （5 个文件）
├── tests/
│   ├── compose_check.js
│   ├── conftest.py  # 让测试能直接导入本题后端模块（orders/<题>/backend/）。
│   ├── crypto_check.js
│   └── test_33.py  # #33 时间胶囊：确认前零记录、服务器只有密文、原话保留、公开默认关闭、NDEF 字节。
├── README.md
├── eval_results.json
└── 一页说明.pdf
```

## AI 使用与引用声明

**1. 用到的 AI 模型与用途**

- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（问答与解析 `qwen3.8-flash`、长文写作 `qwen4-max`、看图 `qwen4-max`、画图 `qwen-image-2.0`、备用 `deepseek-v4.1-flash`，见 [docs/大模型接入.md](../../docs/大模型接入.md)），本题用于：信封插画；事实、金额由本地数据校验，调用失败自动退回规则

**2. 技术来源、数据与许可**

- 浏览器端加密：[Web Crypto API](https://developer.mozilla.org/docs/Web/API/Web_Crypto_API)（AES-GCM），服务器只存密文
- 插画由本机程序绘制
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

**3. 参考文献**

1. NIST SP 800-38D. Recommendation for Block Cipher Modes of Operation: Galois/Counter Mode (GCM).

**4. AI 辅助开发声明**

本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。

<!-- tech:end -->
