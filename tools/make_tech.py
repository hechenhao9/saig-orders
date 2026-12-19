"""生成每题 README 末尾的「技术说明」一节（前端 / 后端 / 数据库 / 大模型 / 模型与引用 / 部署 / 测试）。

用法：python tools/make_tech.py          # 重写所有 README 中 <!-- tech:start --> … <!-- tech:end --> 之间的内容
前端页面、后端模块、接口数、大模型调用位置从代码里自动统计；模型和数据来源写在下面的 SOURCES 表里。
"""
from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDERS = ROOT / "orders"
START, END = "<!-- tech:start -->", "<!-- tech:end -->"

# 产品线：共用引擎目录、数据库、docker compose 服务名
LINES = {
    "saig": ("common/saig", "`data/saig.db`（提示台账、复核记录，`common/saig/db.py`）"),
    "tuntun": ("common/tuntun", "`data/tuntun.db`（同学、互助单、A2A 消息、担保账本、信用，`common/tuntun/store.py`）"),
    "shop": ("common/shop", "`data/shop.db`（菜单、订单、会员、记账，#17–#21 共用，`common/shop/db.py`）"),
    "fengniao": ("common/fengniao", "`data/fengniao/fengniao.db`（项目、保存记录，`common/fengniao/store.py`）+ `data/fengniao/projects/` 图片与导出"),
}


def line_of(num: int) -> str:
    if 11 <= num <= 16:
        return "tuntun"
    if 17 <= num <= 21:
        return "shop"
    if 26 <= num <= 29:
        return "fengniao"
    return "saig"


DB = {  # 不在产品线共用库里的题
    22: "`orders/22-pattern-studio/data/jobs.sqlite`（设计任务、打样包记录）",
    23: "`orders/23-oldstreet-guide/saves/gaps.sqlite`（游客问到但资料库没有的问题，供讲解员补充）；史实库 `kb/buildings.json` 随代码版本管理",
    24: "`data/ep24.db`（活动、报名、候补、发件箱、签到、反馈、审计日志，`ep24/store.py`）",
    25: "`saves/registry.db`（作品登记表）、`saves/checks.db`（自查记录）",
    30: "`data/shop.db`（摊主店铺、商品、留言，`store.py`）",
    31: "`data/diagnosis.db`（诊断会话、报告）",
    32: "`data/32/concierge.db`（问答记录、前台工单，`store.py`）",
    33: "`data/capsules.db`（胶囊元数据；正文在浏览器端加密后才入库）",
    34: "`data/34/shifts.db`（人员、班次、打卡、结算，`shiftcore/store.py`）",
}

SERVICE = {1: "crowd01", 2: "traffic02", 3: "fall03", 4: "fight04", 5: "gather05", 6: "blade06", 7: "trace07", 8: "cover08", 9: "search09", 10: "board10", 17: "shop17", 18: "shop18",
           19: "shop19", 20: "shop20", 21: "shop21", 22: "pattern22", 23: "guide23", 24: "event24", 25: "aigc25", 30: "shop30",
           31: "diag31", 32: "hotel32", 33: "capsule33", 34: "shifts34"}

YOLO = "[Ultralytics YOLO11](https://github.com/ultralytics/ultralytics)（[文档](https://docs.ultralytics.com/models/yolo11/)，AGPL-3.0）"
COCO = "[COCO 2017](https://cocodataset.org/)（CC BY 4.0）"
CLIP = "[OpenAI CLIP ViT-B/32](https://github.com/openai/CLIP)（MIT，本仓库 `tools/export_clip.py` 转 INT8 ONNX）"
FASTAPI = "[FastAPI](https://fastapi.tiangolo.com/)（MIT）"
QR = "[qrcode](https://github.com/lincolnloop/python-qrcode)（BSD）"
RL = "[ReportLab](https://www.reportlab.com/)（BSD）"
XL = "[openpyxl](https://openpyxl.readthedocs.io/)（MIT）"
M37 = "https://github.com/37chengshan/"

SOURCES: dict[int, list[str]] = {
    1: [YOLO + "：人体检测", "[DM-Count](https://github.com/cvlab-stonybrook/DM-Count)（Wang et al., NeurIPS 2020，MIT）：密度回归，转 INT8 ONNX（`tools/export_density.py`）",
        "[ShanghaiTech Part A/B](https://huggingface.co/datasets/KTAEHWA/shanghaitech-crowd-counting)：盲测，学术数据集，只下载到本机不分发", COCO + "：示例与合成序列"],
    2: [YOLO + "：机动车、非机动车、行人检测（YOLO11m）", COCO + "：示例、盲测与合成回放"],
    3: [YOLO + "：人体检测与关键点（YOLO11s-pose）", CLIP + "：外观向量",
        "[DeZan/fall-detection](https://huggingface.co/datasets/DeZan/fall-detection)（MIT）、[Simuletic CCTV 跌倒合成样本](https://huggingface.co/datasets/Simuletic/CCTV_Incident_Dataset_Fall_Lying_Down_Detection)（CC BY 4.0）：训练与盲测",
        COCO + "：坐、蹲、弯腰难例"],
    5: [YOLO + "：人体检测", COCO + "：示例与合成回放", "[scikit-learn DBSCAN 思路](https://scikit-learn.org/stable/modules/clustering.html#dbscan)：人群聚类（本仓库 numpy 实现）"],
    6: [YOLO + "：人体姿态与检测", CLIP,
        "[Simuletic CCTV Knife Detection](https://huggingface.co/datasets/Simuletic/cctv-knife-detection-dataset)（CC BY 4.0）等，见上文「模型、数据和许可」"],
    4: [YOLO + "：人体检测（YOLO11n）与头部定位（YOLO11s-pose）", CLIP + "：画面与人物互动区域向量",
        "[Simuletic](https://huggingface.co/Simuletic) CCTV Aggressive Poses（CC BY 4.0，合成 CCTV）：冲突画面训练与示例",
        "[HMDB51](https://serre-lab.clps.brown.edu/resource/hmdb-a-large-human-motion-database/)（CC BY 4.0，电影和网络视频，不是监控）：拥抱、亲吻、握手、击剑、翻跟头等难例反例",
        "[SD-Turbo](https://huggingface.co/stabilityai/sd-turbo)（Stability AI 非商业研究许可）：第二种来源的测试/训练图，每张标“AI生成”",
        COCO + "：多人照片反例", "未使用 RWF-2000 等真实监控数据"],
    7: [YOLO + "：人和物（行李箱、背包、电动车等）检测",
        "[优图 ReID 基线](https://github.com/opencv/opencv_zoo/tree/main/models/person_reid_youtureid)（OpenCV Zoo，Apache-2.0）：只用衣着外观，人头区域先涂掉",
        CLIP + "：物品外观向量", "[Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（CC BY-NC 4.0，合成 CCTV）：演示图库与端到端评测"],
    8: [YOLO + "：人体姿态（头部位置）与携带物检测", "[Chinese-CLIP ViT-B/16](https://github.com/OFA-Sys/Chinese-CLIP)（OFA-Sys，MIT；[HF 权重](https://huggingface.co/OFA-Sys/chinese-clip-vit-base-patch16)）：中文图文向量，转 INT8 ONNX（`tools/export_cnclip.py`）",
        "[SD-Turbo](https://huggingface.co/stabilityai/sd-turbo)（Stability AI 非商业研究许可）：生成测试图，每张标“AI生成”",
        COCO + "：戴帽子/墨镜/头盔的真实照片（负样本）", "[Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（CC BY-NC 4.0，合成 CCTV）：普通行人负样本"],
    9: [YOLO + "：人、车、包检测（YOLO11m）", "[Chinese-CLIP ViT-B/16](https://github.com/OFA-Sys/Chinese-CLIP)（OFA-Sys，MIT；[HF 权重](https://huggingface.co/OFA-Sys/chinese-clip-vit-base-patch16)）：中文图文向量，转 INT8 ONNX（`tools/export_cnclip.py`）",
        "[COCO-CN](https://github.com/li-xirong/coco-cn)（人工中文描述，学术用途）：中文检索评测", "[Simuletic Pedestrian-1K](https://huggingface.co/datasets/Simuletic/CCTV-Pedestrian-1K-Person-Attribute-Dataset)（CC BY-NC 4.0，合成 CCTV）：演示图库与属性检索评测",
        COCO + "：演示图库", "可选：比赛方大模型接口只接收问句文字（`common/saig/llm.py`），图片不出本机"],
    10: ["汇总 #01–#09 本机提示台账，不做识别、不用模型", "[openpyxl](https://openpyxl.readthedocs.io/)：日报导出 Excel"],
    11: ["`tuntun-a2a/1.0` 协议与 JSON Schema 自写并公开：`orders/11-a2a-errand/protocol/`，第三方照文档即可接入（`tools/third_party_agent.py`）", QR],
    12: ["隐私三道闸为代码规则（`common/tuntun/privacy.py`），不依赖提示词"],
    13: ["复式记账与状态机自写（`common/tuntun/ledger.py`），全部为虚拟积分，不接真实支付"],
    14: ["信用公式公开在页面与 `common/tuntun/credit.py`，参数即服务端参数"],
    15: ["匹配排序自写（`common/tuntun/matching.py`）：校园路网步行距离 + 空闲 + 意愿 + 信用"],
    16: ["性格与日记生成：`common/tuntun/persona.py`；日记每句链接到原始协议消息"],
    17: [QR, "菜单与价格为自拟示例，店主后台可改"],
    18: ["[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）：本机离线语音识别",
        "[Paraformer 中文模型](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2023-09-14)（FunASR 发布，k2-fsa 转 ONNX，Apache-2.0）",
        "[vits-zh-hf-fanchen-C](https://huggingface.co/csukuangfj/vits-zh-hf-fanchen-C)：只用于合成 30 句测试录音",
        "[Open-Meteo](https://open-meteo.com/)（CC BY 4.0）：天气，用于备料建议"],
    19: ["[uer/roberta-base-finetuned-dianping-chinese](https://huggingface.co/uer/roberta-base-finetuned-dianping-chinese)（UER-py，Apache-2.0 代码）：评价情感，首次运行下载到本机",
        "仓库只带自训合议层权重 `data/head.npz`；评价全部为模拟数据"],
    20: ["[Stability AI sd-turbo](https://huggingface.co/stabilityai/sd-turbo)（Stability AI Community License）：菜品示意图本机生成，图上带 AI 生成标识",
        "[Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN)（BSD-3-Clause）：放大到 2048 像素",
        "[Noto Sans/Serif SC](https://github.com/notofonts/noto-cjk)、[Ma Shan Zheng](https://fonts.google.com/specimen/Ma+Shan+Zheng)（SIL OFL 1.1）：字体", RL],
    21: [QR, "会员、订单为程序生成的模拟数据，可一键清除"],
    22: [f"基于 [37chengshan/saig-22-laojie-pattern-studio]({M37}saig-22-laojie-pattern-studio)（MIT，许可全文 `LICENSE-37chengshan-MIT.txt`）改进",
         "图案由 `studio/motifs.py` 程序绘制，不用外部图片；图上史实只引用 #23 知识库原句",
         "印刷稿字体：[思源黑体 Noto Sans SC](https://github.com/notofonts/noto-cjk)（SIL OFL 1.1，可商用、可嵌入；随仓库 `fonts/`，许可全文 `fonts/OFL.txt`）", RL],
    23: ["史实库 `kb/buildings.json`：10 栋文保建筑 62 条，每条带政府网站或官方媒体出处链接（见上文「十栋建筑与资料」）",
         "大模型只负责把史实组织成讲解，事实以知识库为准，查不到答「暂无确切资料」"],
    24: [f"基于 [37chengshan/saig-24-culture-event-planner]({M37}saig-24-culture-event-planner)（MIT，许可全文 `LICENSE-37chengshan-MIT.txt`）改进",
         "[GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》](https://openstd.samr.gov.cn/)：海报显式 + 隐式标识", QR, RL],
    25: [f"基于 [37chengshan/saig-25-aigc-label-checker]({M37}saig-25-aigc-label-checker)（MIT，许可全文 `LICENSE-37chengshan-MIT.txt`）改进",
         "[RapidOCR](https://github.com/RapidAI/RapidOCR)（Apache-2.0）：跨平台离线文字识别",
         "[GB 45438-2025](https://openstd.samr.gov.cn/)：显式、隐式标识核对依据",
         "[imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)（BSD）：视频抽帧", COCO + "：自带测试集底图"],
    26: ["布局智能体自写（`common/fengniao/planner.py`）：约束摆放 + 7 项场地校验", RL + "：方案书 PDF", XL + "：物料清单、报价单",
         "点位图输出 PNG / SVG / DXF（DXF 自写，CAD 可打开）"],
    27: ["报价复核规则自写（`common/fengniao/quote_check.py`）：25 类错漏定位到单元格", XL],
    28: ["现场照片比对自写（`common/fengniao/site_check.py`）：与方案画面稿做颜色、构图比对", QR],
    29: ["印前检查自写（`common/fengniao/prepress.py`）：出血、裁切线、分辨率", RL, "[pypdf](https://github.com/py-pdf/pypdf)、[pypdfium2](https://github.com/pypdfium2-team/pypdfium2)：读回校验"],
    30: ["广告法极限词表：依据《中华人民共和国广告法》第九条", QR, "样例店铺全部虚构"],
    31: ["诊断模型与报价规则自写（`engine.py`）；单价表为内置参考假设，可在设置里改", RL + "：PDF 报告",
         "Word 报告按 [Office Open XML](https://learn.microsoft.com/office/open-xml/) 格式自写（`render.py`，标准库 zipfile），不依赖第三方库"],
    32: ["史实出处：新华网、界面新闻、China Daily、澎湃新闻等公开报道，逐句附链接（见上文「数据说明」）", "住宿须知为自拟示例，界面标注待酒店确认"],
    33: ["浏览器端加密：[Web Crypto API](https://developer.mozilla.org/docs/Web/API/Web_Crypto_API)（AES-GCM），服务器只存密文", "插画由本机程序绘制"],
    34: ["约束排班与独立校验自写（`shiftcore/`）", "无障碍依据 [WCAG 2.1](https://www.w3.org/TR/WCAG21/)：读屏、键盘、大字、高对比", XL],
}


def llm_models() -> str:
    """从 common/saig/llm.py 的 PROVIDERS["saig"] 读出默认模型，保证 README 与代码一致。"""
    t = (ROOT / "common" / "saig" / "llm.py").read_text("utf-8")
    m = re.search(r'"saig":\s*\{(.*?)\}', t, re.S)
    kv = dict(re.findall(r'"(\w+)":\s*"([^"]*)"', m.group(1))) if m else {}
    parts = [("问答与解析", "model"), ("长文写作", "write"), ("看图", "vision"), ("画图", "image"), ("备用", "fallback")]
    return "、".join(f"{cn} `{kv[k]}`" for cn, k in parts if kv.get(k))


LLM_MODELS = llm_models()


SKIP = {"__pycache__", ".pytest_cache", "node_modules"}


def doc1(f: Path) -> str:
    """Python 文件模块说明的第一行，用作目录树注释。"""
    try:
        d = ast.get_docstring(ast.parse(f.read_text("utf-8", errors="ignore")))
    except SyntaxError:
        return ""
    return (d or "").strip().splitlines()[0][:60] if d else ""


def tracked_files() -> set[Path]:
    """Git 已收录的文件。目录树只数这些，不把本机运行留下的缓存、导出件算进去。"""
    try:
        r = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return set()
    return {ROOT / n for n in r.decode("utf-8").split("\0") if n}


TRACKED = tracked_files()


def count_files(d: Path) -> int:
    """目录下的文件数：有 Git 记录时只数已收录的，没有（例如下载的压缩包）时数磁盘上的。"""
    files = [f for f in d.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
    return sum(1 for f in files if f in TRACKED) if TRACKED else len(files)


def tree(base: Path, prefix: str = "", depth: int = 0, max_items: int = 14) -> list[str]:
    items = sorted((x for x in base.iterdir() if x.name not in SKIP and not x.name.startswith(".")),
                   key=lambda x: (x.is_file(), x.name))
    out = []
    for i, x in enumerate(items[:max_items]):
        last = i == len(items[:max_items]) - 1 and len(items) <= max_items
        branch = "└── " if last else "├── "
        if x.is_dir():
            n = count_files(x)
            if depth >= 1 or x.name in ("screenshots", "samples", "output", "testset", "data", "kb", "saves"):
                out.append(f"{prefix}{branch}{x.name}/  （{n} 个文件）" if n else f"{prefix}{branch}{x.name}/  （运行时生成，不入库）")
            else:
                out.append(f"{prefix}{branch}{x.name}/")
                out += tree(x, prefix + ("    " if last else "│   "), depth + 1, max_items)
        else:
            note = doc1(x) if x.suffix == ".py" else ""
            out.append(f"{prefix}{branch}{x.name}" + (f"  # {note}" if note else ""))
    if len(items) > max_items:
        out.append(f"{prefix}└── … 另有 {len(items) - max_items} 项")
    return out


def git_log(paths: list[str]) -> tuple[int, str, str, list[str]]:
    try:
        r = subprocess.run(["git", "log", "--format=%h|%ad|%s", "--date=format:%m-%d %H:%M", "--no-merges", "--", *paths],
                           cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip().splitlines()
    except (OSError, subprocess.CalledProcessError):
        return 0, "", "", []
    if not r:
        return 0, "", "", []
    return len(r), r[-1].split("|")[1], r[0].split("|")[1], r[:6]


# 本机运行的 AI 模型（不含云端大模型，云端大模型从代码自动识别）
# 朗读声音：#17 长辈模式读菜单与后厨播报、#23 语音讲解、#34 朗读班表共用（common/ui/tts.py + voice.js）
VOICE_SRC = ("朗读声音：[Matcha-TTS 中文女声](https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models)（k2-fsa 发布的 matcha-icefall-zh-baker，"
             "用标贝中文标准女声音库训练，该音库限非商用）+ [Vocos 声码器](https://github.com/gemelo-ai/vocos)（MIT），"
             "由 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)（Apache-2.0）在本机合成，不联网；模型在 `models/tts-zh-baker/`，"
             "没有模型时自动退回浏览器自带语音")
VOICE_AI = "Matcha-TTS 中文女声 + Vocos 声码器（sherpa-onnx 本机合成朗读语音，接口 `/api/tts`；兜底为浏览器语音）"
VOICE_REFS = ["Mehta S. et al. Matcha-TTS: A Fast TTS Architecture with Conditional Flow Matching. ICASSP 2024.",
              "Siuzdak H. Vocos: Closing the Gap Between Time-Domain and Fourier-Based Neural Vocoders for High-Quality Audio Synthesis. ICLR 2024."]
VOICE_ORDERS = (17, 23, 34)

LOCAL_AI = {
    1: ["Ultralytics YOLO11s（人体检测）", "DM-Count（人群密度回归，INT8 ONNX）"],
    2: ["Ultralytics YOLO11m（车辆、非机动车、行人检测）"],
    3: ["Ultralytics YOLO11s-pose（人体关键点）", "OpenAI CLIP ViT-B/32（外观向量，INT8 ONNX）+ 本仓库训练的线性分类头"],
    4: ["Ultralytics YOLO11n（人体检测）/ YOLO11s-pose（头部定位）", "OpenAI CLIP ViT-B/32（画面与人物互动区域向量）+ 本仓库训练的线性分类器"],
    5: ["Ultralytics YOLO11s（人体检测）"],
    6: ["Ultralytics YOLO11s-pose / YOLO11m", "OpenAI CLIP ViT-B/32 + 本仓库训练的线性分类器（`blade_model.json`）"],
    7: ["Ultralytics YOLO11m（人和物检测）", "优图 ReID 基线（OpenCV Zoo，行人外观向量，FP16 ONNX）", "OpenAI CLIP ViT-B/32（物品外观向量，INT8 ONNX）"],
    8: ["Ultralytics YOLO11s-pose / YOLO11m（人体姿态与携带物检测）", "Chinese-CLIP ViT-B/16（中文图文比对，INT8 ONNX）+ 本仓库训练的两个线性探针（`cover_model.json`）",
        "Stability AI SD-Turbo（只用于生成带 AI 生成标识的测试图，日常运行不需要）"],
    9: ["Ultralytics YOLO11m（人、车、包检测）", "Chinese-CLIP ViT-B/16（中文图文向量，以文搜图，INT8 ONNX）"],
    18: ["sherpa-onnx + Paraformer 中文语音识别（本机离线）"],
    19: ["uer/roberta-base-finetuned-dianping-chinese（评价情感）+ 本仓库训练的合议层 `data/head.npz`"],
    20: ["Stability AI sd-turbo + Real-ESRGAN（只在生成示例图时用，日常运行不需要）"],
    25: ["RapidOCR（PP-OCR 系列 ONNX 模型，显式标识文字识别）"],
}

# 参考文献（论文、标准、法规）
REFS = {
    1: ["Wang B., Liu H., Samaras D., Hoai M. Distribution Matching for Crowd Counting. NeurIPS 2020.",
        "Zhang Y. et al. Single-Image Crowd Counting via Multi-Column Convolutional Neural Network. CVPR 2016（ShanghaiTech 数据集）."],
    3: ["Radford A. et al. Learning Transferable Visual Models From Natural Language Supervision. ICML 2021（CLIP）."],
    5: ["Ester M. et al. A Density-Based Algorithm for Discovering Clusters in Large Spatial Databases with Noise. KDD 1996（DBSCAN）."],
    6: ["Radford A. et al. Learning Transferable Visual Models From Natural Language Supervision. ICML 2021（CLIP）."],
    7: ["Radford A. et al. Learning Transferable Visual Models From Natural Language Supervision. ICML 2021（CLIP）.",
        "OpenCV Zoo. Person ReID (Youtu ReID Baseline). https://github.com/opencv/opencv_zoo"],
    8: ["Yang A. et al. Chinese CLIP: Contrastive Vision-Language Pretraining in Chinese. arXiv:2211.01335, 2022.",
        "Sauer A. et al. Adversarial Diffusion Distillation. 2023（SD-Turbo）.", "GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》."],
    9: ["Yang A. et al. Chinese CLIP: Contrastive Vision-Language Pretraining in Chinese. arXiv:2211.01335, 2022.",
        "Li X. et al. COCO-CN for Cross-Lingual Image Tagging, Captioning, and Retrieval. IEEE TMM 2019."],
    18: ["Gao Z. et al. Paraformer: Fast and Accurate Parallel Transformer for Non-autoregressive End-to-End Speech Recognition. Interspeech 2022."],
    19: ["Zhao Z. et al. UER: An Open-Source Toolkit for Pre-training Models. EMNLP-IJCNLP 2019 (Demo)."],
    20: ["Sauer A. et al. Adversarial Diffusion Distillation. 2023（SD-Turbo）.", "Wang X. et al. Real-ESRGAN. ICCVW 2021.",
         "GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》."],
    21: ["《中华人民共和国个人信息保护法》第十三、十四条（同意规则）."],
    22: ["GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》."],
    24: ["GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》."],
    25: ["GB 45438-2025《网络安全技术 人工智能生成合成内容标识方法》.", "《人工智能生成合成内容标识办法》（国家网信办等四部门，2025）.",
         "C2PA Technical Specification（Coalition for Content Provenance and Authenticity）."],
    30: ["《中华人民共和国广告法》第九条."],
    33: ["NIST SP 800-38D. Recommendation for Block Cipher Modes of Operation: Galois/Counter Mode (GCM)."],
    34: ["W3C. Web Content Accessibility Guidelines (WCAG) 2.1, 2018."],
}

for _n in VOICE_ORDERS:
    SOURCES.setdefault(_n, []).append(VOICE_SRC)
    LOCAL_AI.setdefault(_n, []).append(VOICE_AI)
    REFS.setdefault(_n, []).extend(VOICE_REFS)

AI_DEV = ("本题在开发中使用 AI 编程助手 **Claude Code（Anthropic Claude 模型）** 辅助完成需求拆解、代码编写、测试用例与文档；"
          "参赛者负责需求确认、方案取舍、验收与现场演示。所有代码都在本仓库公开，经 `tests/` 自动化测试和按验收标准的自测脚本验证，"
          "实测数字可按 README 中的命令复跑。参考其他选手作品时：带 MIT 许可证的仓库保留许可证并注明出处，无许可证的只借鉴思路、不复制代码。")


def llm_uses(paths: list[Path]) -> tuple[list[str], list[str]]:
    files, purposes = [], []
    for base in paths:
        for f in sorted(base.rglob("*.py")) if base.is_dir() else [base]:
            if "tests" in f.parts or f.name == "llm.py":
                continue
            t = f.read_text("utf-8", errors="ignore")
            if re.search(r"\bllm\.(chat|chat_json|vision|image|image_labeled|grounded_answer|parse)\(", t):
                files.append(str(f.relative_to(ROOT)).replace("\\", "/"))
                purposes += re.findall(r'purpose\s*=\s*"([^"]+)"', t)
    return files, sorted(set(purposes))


def endpoints(paths: list[Path]) -> int:
    n = 0
    for base in paths:
        for f in base.rglob("*.py") if base.is_dir() else [base]:
            if "tests" not in f.parts:
                n += len(re.findall(r"@(?:app|api|router|r)\.(?:get|post|put|delete|patch)\(", f.read_text("utf-8", errors="ignore")))
    return n


def section(d: Path) -> str:
    num = int(d.name[:2])
    line = line_of(num)
    eng_dir, line_db = LINES[line]
    eng = ROOT / eng_dir
    fe, be = d / "frontend", d / "backend"
    pages = sorted(p.name for p in fe.glob("*.html")) if fe.exists() else []
    page_where = f"`orders/{d.name}/frontend/`"
    shared = {"tuntun": "`common/tuntun/frontend/`（tt.css、tt.js）", "fengniao": "`common/fengniao/frontend/`（fn.css、fn.js）",
              "shop": "`common/shop/frontend/`（店主登录、后台框架）"}.get(line, "`common/static/`（saig.css、theme.js）")
    mods = sorted(p.name for p in be.glob("*.py")) if be.exists() else []
    for sub in sorted(x for x in be.iterdir() if x.is_dir() and (x / "__init__.py").exists()) if be.exists() else []:
        mods.append(sub.name + "/")
    scope = [d, eng] if line != "saig" else [d]
    n_ep = endpoints(scope)
    files, purposes = llm_uses([d] + ([eng] if line != "saig" else []))
    port = {"tuntun": 8611}.get(line, 8000 + num)
    svc = {"tuntun": "tuntun", "fengniao": "fengniao"}.get(line) or SERVICE.get(num, f"（未列入 compose，用 python run.py {num:02d}）")
    tests = len(re.findall(r"^def test_", "\n".join(f.read_text("utf-8") for f in (d / "tests").glob("test_*.py")), re.M)) if (d / "tests").exists() else 0
    db = DB.get(num, line_db)

    out = [START, "", "## 技术说明", "",
           "> 本节由 `tools/make_tech.py` 从代码自动统计生成。全站架构见 [docs/技术架构.md](../../docs/技术架构.md)，部署见 [docs/部署说明.md](../../docs/部署说明.md)。", "",
           "| 层 | 实现 |", "|---|---|",
           f"| 前端 `frontend/` | 原生 HTML + CSS + JS，{len(pages)} 个页面（{page_where}：{'、'.join(pages)}），共用资源 {shared}、`common/ui/`（明暗主题、手机适配）。**页面只通过 `fetch('/api/…')` 调后端 JSON 接口，不直连数据库** |",
           f"| 后端 `backend/` | Python 3.12 · FastAPI · Uvicorn；入口 `orders/{d.name}/backend/app.py`" + (f"，共用引擎 `{eng_dir}/`" if line != "saig" else "")
           + (f"；本题模块 {'、'.join(f'`{m}`' for m in mods)}" if mods else "") + f"；{n_ep} 个 REST 接口，接口文档 `http://127.0.0.1:{port}/docs` |",
           "| 数据库 | SQLite" + ("（WAL 日志）" if line in ("tuntun", "shop", "fengniao") and num not in DB else "") + f"：{db} |"]
    if files:
        out.append(f"| 大模型 | `common/saig/llm.py` 统一接入，默认比赛方接口 `https://llm.markyin.com/v1`（{LLM_MODELS}），可换任何 OpenAI 兼容接口，详见 [docs/大模型接入.md](../../docs/大模型接入.md)；"
                   f"调用位置 {'、'.join(f'`{f}`' for f in files)}" + (f"；用途：{'、'.join(purposes)}" if purposes else "")
                   + "；失败自动退回本地规则，每次调用记入 `data/ai_calls.jsonl` |")
    else:
        out.append("| 大模型 | 本题核心结果由本机模型与规则算出，不依赖云端大模型 |")
    out += [f"| 运行 | `python run.py {num:02d}` → `http://127.0.0.1:{port}/`；Docker：`docker compose up -d {svc}` |",
            f"| 运行日志 | [`logs/启动日志.log`](logs/启动日志.log)：`python tools/capture_logs.py {num:02d}` 真实启动本题并记录终端输出、端口就绪时间和首页 / 接口文档的请求结果 |",
            "| 验收对照 | 上文「对照验收标准（实测）」逐条对应导师验收标准；复跑命令见下行 |",
            f"| 测试 | `python -m pytest orders/{d.name}/tests`（{tests} 个用例）" + ("；`python orders/" + d.name + "/backend/evaluate.py` 按验收标准自测" if (be / "evaluate.py").exists() else "") + " |",
            ""]
    ai = ["## AI 使用与引用声明", "", "**1. 用到的 AI 模型与用途**", ""]
    for m in LOCAL_AI.get(num, []):
        ai.append(f"- 本机模型：{m}，在本机 CPU 推理，不上传数据")
    if files:
        ai.append(f"- 云端大模型：比赛方统一接口 `https://llm.markyin.com/v1`（{LLM_MODELS}，见 [docs/大模型接入.md](../../docs/大模型接入.md)）"
                   + (f"，本题用于：{'、'.join(purposes)}" if purposes else "") + "；事实、金额由本地数据校验，调用失败自动退回规则")
    if not LOCAL_AI.get(num) and not files:
        ai.append("- 本题不调用 AI 模型，结果全部由本地规则和算法给出")
    ai += ["", "**2. 技术来源、数据与许可**", ""]
    ai += [f"- {s}" for s in SOURCES.get(num, ["见上文"])]
    ai += ["- [FastAPI](https://fastapi.tiangolo.com/)（MIT）、[Uvicorn](https://www.uvicorn.org/)（BSD）、[SQLite](https://www.sqlite.org/)（公有领域）", ""]
    if REFS.get(num):
        ai += ["**3. 参考文献**", ""] + [f"{i}. {r}" for i, r in enumerate(REFS[num], 1)] + [""]
    ai += [f"**{4 if REFS.get(num) else 3}. AI 辅助开发声明**", "", AI_DEV, ""]

    req = "requirements-tuntun.txt（无 PyTorch）" if line == "tuntun" else "requirements.txt"
    out += ["### 部署", "",
            f"1. **Windows 免安装包**：解压后双击 `赛前自检.cmd`，再双击 `启动.cmd` 输入 `{num:02d}`，浏览器自动打开；包内自带 Python 3.12、依赖和模型，不用联网。",
            f"2. **源码运行**：`git clone https://github.com/hechenhao9/saig-orders && cd saig-orders`，Windows `start.cmd {num:02d}`、macOS/Linux `./start.sh {num:02d}`（首次自动建虚拟环境并安装 `{req}`），之后 `python run.py {num:02d}`。",
            f"3. **云服务器 / 独立访问地址**：`docker compose up -d --build {svc}`，安全组放行 `{port}` 端口后访问 `http://<服务器IP>:{port}/`；日志 `docker compose logs -f {svc}`。",
            "4. **手机扫码**：设环境变量 `SAIG_HOST=0.0.0.0` 再启动（免安装包启动菜单里选「手机扫码」），同一 Wi-Fi 的手机扫页面二维码进入。",
            f"5. **数据与备份**：{db.split('（')[0]} 等运行数据都在仓库根目录 `data/`（不入库），备份这个目录即可；大模型密钥只在本机 `llm.env`。", ""]

    paths = [f"orders/{d.name}"] + ([eng_dir] if line != "saig" else [])
    n, first, last, recent = git_log(paths)
    out += ["### 项目管理", "",
            f"- **版本管理**：本题代码在 Git 主干 `main`，{'、'.join(f'`{x}/`' for x in paths)} 共 {n} 次提交（{first} 至 {last}，UTC 时间），完整记录 `git log -- {' '.join(paths)}`。" if n else "- **版本管理**：Git 主干 `main`。",
            ]
    if recent:
        out += ["- **最近提交**：", ""] + [f"  - `{h}` {t}　{m[:80]}" for h, t, m in (x.split("|", 2) for x in recent)] + [""]
    out += ["- **需求跟踪**：上文「对照验收标准（实测）」逐条对应导师验收标准；全站对照见 [验收索引.md](../../验收索引.md)。",
            f"- **质量保证**：`tests/` {tests} 个用例" + ("、`backend/evaluate.py` 按验收标准出实测数字" if (be / "evaluate.py").exists() else "")
            + "；每次推送 GitHub Actions 自动运行（[ci.yml](../../.github/workflows/ci.yml)）。", ""]

    out += ["### 完整文件目录", "", "```", f"orders/{d.name}/"] + tree(d)
    if line != "saig":
        out += ["", f"{eng_dir}/   （本题共用引擎）"] + tree(eng)
    out += ["```", ""] + ai + [END]
    return "\n".join(out)


def main() -> None:
    for d in sorted(ORDERS.iterdir()):
        r = d / "README.md"
        if not ((d / "backend" / "app.py").exists() or (d / "app.py").exists()) or not r.exists():
            continue
        s = r.read_text("utf-8")
        sec = section(d)
        if START in s:
            s = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: sec, s, flags=re.S)
        else:
            s = s.rstrip() + "\n\n" + sec + "\n"
        r.write_text(s, "utf-8")
        print("ok", d.name)


if __name__ == "__main__":
    sys.exit(main())
