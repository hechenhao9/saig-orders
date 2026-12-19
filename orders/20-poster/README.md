# #20 鱼籽炸酱面门店海报和图文 · 一页说明

**一句话**：店主在小店后台点一下「重新出图」，30 秒内得到 2 张 A2 门店海报、1 张 A3 墙面菜单（印刷厂直接能印的 CMYK PDF，带 3 mm 出血和裁切线）和 6 张小红书图 + 小红书 / 大众点评文案。价格直接读后台菜单，改价后一键重出；文案过极限词、功效词检查才能导出；所有含 AI 生成图片的文件同时带看得见的「AI生成」标识和文件元数据里的隐式标识，并自动读回自检。

这是陶仙居小店后台的一部分：#17 扫码点单、#18 语音记账、#19 评价回复、#20 海报图文、#21 会员复购共用同一份数据 `data/shop.db`。

## 怎么运行（约 1 分钟）

| 系统 | 操作 |
|---|---|
| Windows 10/11 | 仓库根目录命令行 `start.cmd 20`，浏览器自动打开 `http://127.0.0.1:8020/admin/posters` |
| macOS / Linux | `./start.sh 20`（或 `python run.py 20`） |

- 第一次打开先设店主密码（后台只有店主能进，顾客扫码点单不用登录）。
- 普通电脑即可，出全部 9 张图约 15–30 秒（4 线程 CPU 实测 14 秒）。不联网也能用。
- 依赖：Pillow、reportlab、pikepdf、qrcode（`requirements.txt`）。字体随仓库提供（`common/shop/fonts/`，SIL OFL）。
- 在后台「店铺资料」改店名、地址、营业时间；可设「扫码地址」（固定域名或店里电脑的固定 IP），海报上的二维码就指向它。

## 五分钟演示

1. 打开「海报图文」：三张印刷品的预览，每张下面是自动印前检查（文字离裁切线 ≥6 mm、最小字号、无重叠、AI 角标和说明），下载 PDF 带裁切线 / PDF 出血版 / 300 dpi JPG / SVG 源文件（截图 1）。
2. 点海报看大图：AI 生成的菜品图右上角有「AI生成」角标，底部有「图中菜品为AI生成示意图，以店内实物为准」（截图 2）。
3. 到「菜单」把鱼籽炸酱面从 18 改成 19 元，回到海报页出现「菜单或店铺资料改过了：鱼籽炸酱面 18 → 19 元」，点「改价后重出」，菜单、海报、小红书图和文案里的价格全部更新（截图 3）。
4. 小红书 6 张图（封面、招牌面、怎么拌、小菜饮品、门店和营业时间、扫码点单和会员）。把标题改成「全城最好吃的鱼籽炸酱面，正宗老味道」，「最」「正宗」立刻标红，导出按钮被拦住；点「恢复默认文案」再导出（截图 4）。
5. 「图片素材」：6 个图位，店主上传自己拍的照片就替换 AI 示意图（换上后该图位不再标 AI）；带 AI 标识的图片不能冒充实拍上传。「AI 标识自检」列出每个文件的显式标识和读回的元数据位置（截图 5）。
6. 「下载全部」：一个 ZIP，里面是印刷包、小红书图文包、大众点评文案、标识自检报告 CSV、给印刷厂的说明、图片素材和字体（源文件）。

## 成品示例

`成品示例/` 里是用默认菜单直接出的一套成品：2 张 A2 海报和 1 张 A3 菜单的印刷 PDF（出血版）和预览图、6 张小红书图、小红书和大众点评文案、标识自检报告。带裁切线版、SVG 源文件和 PNG 原图在后台「下载全部」的 ZIP 里。

## 对照验收标准（实测）

| 验收标准 | 分 | 做法 | 实测结果 |
|---|---|---|---|
| 海报菜单能直接印 | 35 | 海报 A2 420×594 mm、菜单 A3 297×420 mm，四边 3 mm 出血，300 dpi，CMYK PDF；PDF 写好 TrimBox / BleedBox，带裁切线版给线下印刷厂、出血版给网印平台；文字离裁切线 ≥6 mm；按观看距离设最小字号（海报正文 ≥5 mm 约 2 米可读，菜单 ≥3.5 mm 约 1 米可读）；自动查文字重叠和图片精度 | 3 张印刷品印前检查全部通过：海报 5031×7087 像素、菜单 3579×5031 像素；PDF 实测 TrimBox 420.0×594.0 / 297.0×420.0 mm、BleedBox 426.0×600.0 / 303.0×426.0 mm；海报最小正文 5 mm、菜单 3.5 mm（标签 3.4 mm 以上） |
| 图文能直接发 | 30 | 6 张 1242×1656（小红书 3:4）PNG + JPG；小红书标题 ≤20 字、正文、话题；大众点评版写清菜品价格、口味、过敏提示；一键复制；价格全部读后台菜单 | 6 张全部 1242×1656、无文字出界和重叠；默认文案 0 处极限词 / 功效词，标题 15 字 |
| AI 标识齐全 | 20 | 显式：每张 AI 图所在位置都加「AI生成」角标（自动避开出血和裁切区），并在页面底部加说明文字；隐式：按 GB 45438-2025 写 AIGC 字段（Label、ContentProducer、ProduceID 等）到 PNG iTXt + XMP、JPEG EXIF（ImageDescription、UserComment）+ XMP、PDF Keywords + XMP；出图后逐个文件读回 | 标识自检 24 个文件（含 AI 图 21 个）全部通过，每个含 AI 图的文件读回 2–3 处隐式标识 |
| 说明 | 15 | 本页 + 后台页内提示 + ZIP 内「给印刷厂.txt」 | — |

自测：`python -m pytest orders/20-poster/tests -q`（14 项：尺寸与 PDF 盒子、印前检查、改价联动、极限词拦截 6 例、合法用词不误拦、元数据写读、实拍上传替换、AI 图不能冒充实拍、文案违规时导出被拦、ZIP 无重名）。

## 红线自查

- 不写极限词和功效词：内置《广告法》极限用语和餐饮常见功效用语词表（最、第一、正宗、顶级、独家、百分百、养生、清热、开胃、健康等近 80 个），文案命中就标红并拦住导出；海报上的固定文字也过了同一检查。
- 不用明星肖像和他人作品：图片只有两种来源，店主自己拍的照片，或本机用 sd-turbo 生成的菜品 / 门店示意图（提示词排除人物、人脸、文字和商标）；字体全部是 SIL OFL 开源字体。
- AI 生成内容全部加标识，并保证裁切后角标还在画面里。

## 数据、模型和许可

| 内容 | 来源 | 许可 |
|---|---|---|
| 菜品、门店示意图（6 张） | Stability AI sd-turbo 本机生成（4 步，512 像素），Real-ESRGAN x4 放大到 2048 像素；生成脚本 `tools/gen20_images.py`，日常使用不需要装 | Stability AI Community License（年收入 100 万美元以下可免费商用，商用需在 stability.ai/community-license 登记；Powered by Stability AI）；Real-ESRGAN BSD-3-Clause |
| 字体 | Noto Sans SC、Noto Serif SC、Ma Shan Zheng | SIL Open Font License 1.1 |
| 菜单和价格 | 小店后台示例菜单（店主在后台改成自家的） | — |

## 已知局限

- AI 示意图是 512 像素生成再放大，A2 上实际约 120–190 dpi，远看没问题，近看不如实拍；正式印刷建议店主上传手机原图（3000 像素以上），后台低于 800 像素会提醒。
- CMYK 用 Pillow 通用转换，没有套印刷厂 ICC 曲线；大批量前先打一张样确认颜色。
- 二维码默认指向店里电脑的局域网地址，换路由器后会变；印海报前在「店铺资料」设固定的扫码地址。

<!-- tech:start -->

## 技术说明

> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。

| 层 | 实现 |
|---|---|
| 前端 | 原生 HTML + CSS + JS，1 个页面（`orders/20-poster/static/`：index.html），只通过 `fetch` 调后端 JSON 接口；共用 `common/ui` 明暗主题切换与手机端适配 |
| 后端 | Python 3.12 · FastAPI · Uvicorn；入口 `orders/20-poster/app.py`，共用引擎 `common/shop/`；本题模块 `app.py`、`o20_aigc.py`、`o20_build.py`、`o20_copy.py`、`o20_layout.py`、`routes.py`；24 个 REST 接口，接口文档 `http://127.0.0.1:8020/docs` |
| 数据库 | SQLite（WAL 日志）：`data/shop.db`（菜单、订单、会员、记账，#17–#21 共用，`common/shop/db.py`） |
| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（文字与看图 `qwen3.8-flash`、画图 `qwen-image-2.0`），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；调用位置 `orders/20-poster/routes.py`；用途：探店文案、海报配图；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |
| 运行 | `python run.py 20` → `http://127.0.0.1:8020/`；Docker：`docker compose up -d shop20` |
| 测试 | `python -m pytest orders/20-poster/tests`（10 个用例） |

### 模型、数据与引用

- [Stability AI sd-turbo](https://huggingface.co/stabilityai/sd-turbo)（Stability AI Community License）：菜品示意图本机生成，图上带 AI 生成标识
- [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN)（BSD-3-Clause）：放大到 2048 像素
- [Noto Sans/Serif SC](https://github.com/notofonts/noto-cjk)、[Ma Shan Zheng](https://fonts.google.com/specimen/Ma+Shan+Zheng)（SIL OFL 1.1）：字体
- [ReportLab](https://www.reportlab.com/)（BSD）
- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）

<!-- tech:end -->
