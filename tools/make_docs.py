"""生成提交材料：每单「一页说明.pdf」+ 根目录「验收索引.md」+「5分钟演示脚本.md」。

用法：python tools/make_docs.py [chromium路径]
- 一页说明.pdf：把 orders/<题>/README.md 排成 A4 PDF（含截图），放在同一目录。
- 验收索引.md：每单的验收标准逐条 → 实测结果 → 证据（截图、自测命令、页面地址），导师 10 分钟能验完。
- 5分钟演示脚本.md：每单按 5 张关键截图的顺序给出现场演示步骤。
依赖：pip install markdown；PDF 需要 Chrome/Chromium/Edge（不给路径时自动找）。
"""
import glob
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORDERS = sorted(d for d in (ROOT / "orders").iterdir() if (d / "README.md").exists())

CSS = """
@page { size: A4; margin: 12mm 13mm; }
body { font-family: "Microsoft YaHei","PingFang SC","Noto Sans CJK SC","Source Han Sans SC",sans-serif;
       font-size: 10.5pt; line-height: 1.55; color: #1d2329; }
h1 { font-size: 17pt; margin: 0 0 6px; border-bottom: 3px solid #c0392b; padding-bottom: 4px; }
h2 { font-size: 12.5pt; margin: 14px 0 4px; color: #8e2a1f; }
h3 { font-size: 11pt; margin: 10px 0 3px; }
table { border-collapse: collapse; width: 100%; margin: 6px 0; font-size: 9.2pt; }
th, td { border: 1px solid #c9ced3; padding: 3px 5px; vertical-align: top; }
th { background: #f3efe9; }
td:first-child, th:first-child { min-width: 6em; }
td:nth-child(2), th:nth-child(2) { white-space: nowrap; }
code, pre { font-family: Consolas, "Courier New", monospace; font-size: 8.8pt; background: #f5f6f7; }
pre { padding: 6px 8px; white-space: pre-wrap; border-radius: 4px; }
img { max-width: 100%; max-height: 120mm; display: block; margin: 6px auto; border: 1px solid #ddd; }
.shots { page-break-before: always; }
.shots figure { margin: 0 0 8px; page-break-inside: avoid; }
.shots figcaption { font-size: 9pt; color: #555; text-align: center; }
.foot { margin-top: 10px; font-size: 8.5pt; color: #777; }
"""


def find_chrome(arg=None):
    cands = [arg] if arg else []
    cands += glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome")
    cands += [shutil.which(n) for n in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge")]
    cands += [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def shots(d):
    return sorted((d / "screenshots").glob("*.png")) if (d / "screenshots").exists() else []


def caption(p):
    return re.sub(r"^\d+[_\-\s]*", "", p.stem).replace("_", "，")


def title(d):
    first = (d / "README.md").read_text("utf-8").splitlines()[0]
    t = re.sub(r"^#\s+", "", first).strip()
    return re.sub(r"\s*·\s*一页说明\s*$", "", t)


def make_pdf(d, chrome):
    import markdown
    md = (d / "README.md").read_text("utf-8")
    body = markdown.markdown(md, extensions=["tables", "fenced_code"])
    # README 里已经嵌了截图就不重复；没嵌的在末页补上 5 张关键截图
    figs = "".join(f'<figure><img src="{p.resolve().as_uri()}"><figcaption>截图 {i}：{html.escape(caption(p))}</figcaption></figure>'
                   for i, p in enumerate(shots(d), 1)) if "screenshots/" not in md else ""
    doc = (f'<!doctype html><html><head><meta charset="utf-8"><base href="{d.resolve().as_uri()}/">'
           f"<style>{CSS}</style></head><body>{body}"
           + (f'<div class="shots"><h2>5 张关键截图</h2>{figs}</div>' if figs else "")
           + '<p class="foot">本文件由 tools/make_docs.py 根据同目录 README.md 生成。</p></body></html>')
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(doc)
    out = d / "一页说明.pdf"
    subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={out}", Path(f.name).as_uri()], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    os.unlink(f.name)
    return out


def criteria_table(md):
    """README 里第一张带「分」列的验收表：返回 [(标准, 分, 实测)]。"""
    rows, head = [], None
    for line in md.splitlines():
        if not line.startswith("|"):
            if head is not None and rows:
                break
            head = None if head is None else head
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if head is None:
            if any(c == "分" or c.startswith("分值") for c in cells):
                head = cells
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(dict(zip(head, cells)))
    out = []
    for r in rows:
        k = list(r)
        crit = r.get(k[0], "")
        score = next((r[c] for c in k if c == "分" or c.startswith("分值")), "")
        res = r.get(k[-1], "")
        if crit and score:
            out.append((crit, score, res))
    return out


def run_line(d, md):
    m = re.search(r"http://127\.0\.0\.1:(\d+)[^\s`)）]*", md)
    url = m.group(0) if m else ""
    num = d.name[:2]
    cmd = f"start-tuntun.cmd {num}" if "start-tuntun" in md else f"start.cmd {num}"
    return cmd, url


def selftest_line(d):
    parts = []
    if (d / "tests").exists():
        parts.append(f"`python -m pytest -q orders/{d.name}/tests`")
    if (d / "backend" / "evaluate.py").exists():
        parts.append(f"`python orders/{d.name}/backend/evaluate.py`")
    return "；".join(parts) or "见一页说明"


def short(s, n=160):
    s = re.sub(r"\s+", " ", s)
    return s if len(s) <= n else s[: n - 1] + "…"


def make_index():
    idx = ["# 评分项验收索引", "",
           "每单：怎么启动 → 验收标准逐条的实测结果 → 去哪看证据。导师按这一页 10 分钟内可以验完一单。",
           "Windows 免安装包里双击「启动.cmd」选题号即可；源码运行见根目录 README。", ""]
    demo = ["# 5 分钟演示脚本", "",
            "每单按 5 张关键截图的顺序演示，每步约 1 分钟。演示前先双击「赛前自检.cmd」。", ""]
    idx.append("| 题 | 一页说明 | 截图 | 自测 |")
    idx.append("|---|---|---|---|")
    for d in ORDERS:
        pdf = f"[PDF](orders/{d.name}/一页说明.pdf)" if (d / "一页说明.pdf").exists() else ""
        idx.append(f"| [{title(d)}](#{d.name}) | [README](orders/{d.name}/README.md) {pdf} | {len(shots(d))} 张 | {selftest_line(d)} |")
    idx.append("")
    for d in ORDERS:
        md = (d / "README.md").read_text("utf-8")
        cmd, url = run_line(d, md)
        idx += [f'<a id="{d.name}"></a>', f"## {title(d)}", "",
                f"启动：`{cmd}`" + (f" → {url}" if url else "") + f"　自测：{selftest_line(d)}", ""]
        crit = criteria_table(md)
        if crit:
            idx += ["| 验收标准 | 分 | 实测结果（摘要，详见一页说明） |", "|---|---|---|"]
            idx += [f"| {short(c, 60)} | {s} | {short(r)} |" for c, s, r in crit]
            idx.append("")
        sh = shots(d)
        if sh:
            idx.append("证据截图：" + "　".join(f"[{i}](orders/{d.name}/screenshots/{p.name})" for i, p in enumerate(sh, 1)))
            idx.append("")
        demo += [f"## {title(d)}", "", f"0. 启动 `{cmd}`" + (f"，打开 {url}" if url else "")]
        demo += [f"{i}. {caption(p)}（对照 [截图 {i}](orders/{d.name}/screenshots/{p.name})）" for i, p in enumerate(sh, 1)]
        demo += ["", "收尾：打开一页说明的验收表，逐条指给导师看实测数字。", ""]
    (ROOT / "验收索引.md").write_text("\n".join(idx), "utf-8")
    (ROOT / "5分钟演示脚本.md").write_text("\n".join(demo), "utf-8")


if __name__ == "__main__":
    chrome = find_chrome(sys.argv[1] if len(sys.argv) > 1 else None)
    if chrome:
        for d in ORDERS:
            print("PDF", make_pdf(d, chrome).relative_to(ROOT))
    else:
        print("没找到 Chrome/Edge，跳过 PDF")
    make_index()
    print("写好 验收索引.md、5分钟演示脚本.md")
