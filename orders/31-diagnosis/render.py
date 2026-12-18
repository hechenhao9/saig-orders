"""Report rendering: self-contained HTML (inline CSS + SVG radar/Gantt), Markdown, DOCX (raw OOXML, no extra
dependency) and PDF (Playwright if installed, else any local Chrome/Edge/Chromium in headless print mode)."""
from __future__ import annotations

import html
import math
import os
import shutil
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

E = html.escape
COL = ["#2563eb", "#0f9d76", "#d97706"]


def money(x):
    return f"¥{x:,.0f}"


def wan(x):
    return f"{x / 10000:.1f} 万" if x >= 10000 else f"{x:,.0f} 元"


def wk(ph):
    a, b = ph["start"] + 1, ph["start"] + ph["dur"]
    return f"第 {a} 周" if a == b else f"第 {a}–{b} 周"


def dur(sec):
    if sec is None:
        return "—"
    sec = int(sec)
    return f"{sec // 60} 分 {sec % 60:02d} 秒"


# ------------------------------------------------------------------ SVG
def radar_svg(dims, size=340):
    W = size + 80
    cx, cy = W / 2, size / 2
    R = size / 2 - 58
    n = len(dims)
    pts = lambda r, i: (cx + r * math.sin(2 * math.pi * i / n), cy - r * math.cos(2 * math.pi * i / n))
    out = [f'<svg viewBox="0 0 {W} {size}" width="{W}" height="{size}" role="img" aria-label="五维成熟度雷达图" class="radar">']
    for lv in range(1, 6):
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in (pts(R * lv / 5, i) for i in range(n)))
        out.append(f'<polygon points="{poly}" fill="{"#f8fafc" if lv % 2 else "#fff"}" stroke="#d6dbe3" stroke-width="1"/>')
    for i in range(n):
        x, y = pts(R, i)
        out.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="#d6dbe3"/>')
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in (pts(R * d["score"] / 5, i) for i, d in enumerate(dims)))
    out.append(f'<polygon points="{poly}" fill="rgba(37,99,235,.18)" stroke="#2563eb" stroke-width="2.5"/>')
    for i, d in enumerate(dims):
        x, y = pts(R * d["score"] / 5, i)
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#2563eb"/>')
        lx, ly = pts(R + 30, i)
        anchor = "middle" if abs(lx - cx) < 10 else ("start" if lx > cx else "end")
        out.append(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}" font-size="13" fill="#1d2330">{E(d["name"])}</text>')
        out.append(f'<text x="{lx:.1f}" y="{ly + 16:.1f}" text-anchor="{anchor}" font-size="13" font-weight="700" fill="#2563eb">{d["score"]:g} / 5</text>')
    for lv in (1, 3, 5):
        x, y = pts(R * lv / 5, 0)
        out.append(f'<text x="{x + 4:.1f}" y="{y + 4:.1f}" font-size="10" fill="#94a3b8">{lv}</text>')
    out.append("</svg>")
    return "".join(out)


def gantt_svg(road, width=900):
    bars = road["bars"]
    weeks = road["weeks"]
    left, top, rowh = 210, 34, 30
    rows = sum(len(b["phases"]) for b in bars) + len(bars)
    h = top + rows * rowh + 30
    cw = (width - left - 20) / weeks
    o = [f'<svg viewBox="0 0 {width} {h}" width="100%" role="img" aria-label="实施路线图甘特图" class="gantt">']
    for w in range(weeks + 1):
        x = left + w * cw
        o.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{h - 24}" stroke="#e5e7eb"/>')
        if w < weeks:
            o.append(f'<text x="{x + cw / 2:.1f}" y="{top - 12}" text-anchor="middle" font-size="11" fill="#6b7280">第{w + 1}周</text>')
    y = top
    for bi, b in enumerate(bars):
        c = COL[bi % 3]
        o.append(f'<text x="8" y="{y + 19}" font-size="13" font-weight="700" fill="{c}">试点 {b["rank"]}：{E(b["name"])}</text>')
        y += rowh
        for p in b["phases"]:
            x = left + p["start"] * cw
            op = {"需求与数据准备": .45, "MVP 开发与演示": .8, "试点运行（人工复核）": 1, "优化与推广": .6}.get(p["name"], .8)
            o.append(f'<text x="22" y="{y + 19}" font-size="12" fill="#374151">{E(p["name"])}</text>')
            o.append(f'<rect x="{x + 1:.1f}" y="{y + 6}" width="{p["dur"] * cw - 2:.1f}" height="{rowh - 12}" rx="4" fill="{c}" fill-opacity="{op}"/>')
            o.append(f'<text x="{x + p["dur"] * cw / 2:.1f}" y="{y + 19}" text-anchor="middle" font-size="11" fill="#fff" font-weight="600">{p["dur"]} 周</text>')
            if p["name"].startswith("MVP"):
                mx = left + b["mvp_week"] * cw
                o.append(f'<polygon points="{mx:.1f},{y + 3} {mx + 7:.1f},{y + 15} {mx:.1f},{y + 27} {mx - 7:.1f},{y + 15}" fill="#111827"/>')
                o.append(f'<text x="{mx + 10:.1f}" y="{y + 19}" font-size="11" fill="#111827">两周 MVP 演示</text>')
            y += rowh
    o.append(f'<text x="{left}" y="{h - 6}" font-size="11" fill="#6b7280">◆ 里程碑：每个智能体开工后第 2 周末演示 MVP；试点期全程人工复核。总工期约 {weeks} 周。</text>')
    o.append("</svg>")
    return "".join(o)


# ------------------------------------------------------------------ HTML
CSS = """
:root{--ink:#1d2330;--mute:#5b6472;--line:#e3e6ec;--acc:#2563eb;--bg:#f6f7f9}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.65 -apple-system,"Microsoft YaHei","PingFang SC","Noto Sans CJK SC","WenQuanYi Zen Hei",sans-serif}
.doc{max-width:960px;margin:0 auto;background:#fff;padding:36px 44px 40px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:30px 0 12px;padding-bottom:6px;border-bottom:2px solid var(--ink)}
h3{font-size:16px;margin:0 0 8px}
.sub{color:var(--mute);font-size:13px}
.meta{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0}
.meta div{background:#f8fafc;border:1px solid var(--line);border-radius:8px;padding:8px 10px}
.meta b{display:block;font-size:18px}.meta span{font-size:12px;color:var(--mute)}
.fict{display:inline-block;background:#fef3c7;color:#92400e;border-radius:999px;padding:1px 10px;font-size:12px;margin-left:8px;vertical-align:middle}
.summary{background:#eff6ff;border-left:4px solid var(--acc);padding:10px 14px;border-radius:6px}
.diag{display:grid;grid-template-columns:420px 1fr;gap:18px;align-items:center;margin:8px 0}
.evc{font-size:12.5px;color:#374151}
table{border-collapse:collapse;width:100%;font-size:13px;margin:6px 0}
th,td{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f3f4f6;font-weight:600}
td.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.score{font-weight:700;color:var(--acc);white-space:nowrap}
.ev{margin:0;padding-left:16px;font-size:12px;color:var(--mute)}
.rec{border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:14px 0;break-inside:avoid-page}
.rec .hd{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:6px}
.rk{color:#fff;border-radius:6px;padding:1px 9px;font-weight:700}
.cat{font-size:12px;background:#f1f5f9;border-radius:999px;padding:2px 10px}
.price-tag{margin-left:auto;font-weight:700}
.kv{display:grid;grid-template-columns:118px 1fr;gap:4px 12px;font-size:13.5px}
.kv dt{color:var(--mute)}.kv dd{margin:0}
.why li{margin:2px 0}
.review{background:#f0fdf4;border:1px solid #bbf7d0;border-radius:8px;padding:8px 10px}
.mvp{background:#fff7ed;border:1px solid #fed7aa;border-radius:8px;padding:8px 10px}
.formula{font-family:ui-monospace,Consolas,"Microsoft YaHei",monospace;font-size:12.5px;background:#f8fafc;border:1px solid var(--line);border-radius:6px;padding:8px 10px;margin:6px 0;white-space:pre-wrap}
.total{font-size:16px}
.small{font-size:12px;color:var(--mute)}
.disc{background:#fef2f2;border:1px solid #fecaca;border-radius:8px;padding:10px 14px;font-size:13px}
.toolbar{position:sticky;top:0;z-index:5;background:#111827;color:#fff;display:flex;gap:8px;align-items:center;padding:8px 16px;flex-wrap:wrap}
.toolbar a,.toolbar button{color:#111827;background:#fff;border:0;border-radius:6px;padding:5px 12px;font:inherit;font-size:13px;text-decoration:none;cursor:pointer}
.toolbar a:focus,.toolbar button:focus{outline:3px solid #93c5fd}
.toolbar .sp{margin-left:auto;font-size:12px;color:#cbd5e1}
@media (max-width:700px){.doc{padding:18px 14px}.meta{grid-template-columns:1fr 1fr}.diag{grid-template-columns:1fr}.kv{grid-template-columns:1fr}.radar{max-width:100%;height:auto}}
@page{size:A4;margin:14mm 12mm}
@media print{body{background:#fff}.diag{grid-template-columns:270px 1fr;gap:10px}.radar{width:270px;height:auto}.toolbar{display:none}.doc{max-width:none;padding:0}h2{break-after:avoid}
.rec,.diag,table,.formula{break-inside:avoid}a{color:inherit;text-decoration:none}}
"""


def _ul(items, cls=""):
    return f'<ul class="{cls}">' + "".join(f"<li>{E(str(x))}</li>" for x in items) + "</ul>"


def report_html(r: dict, toolbar: str = "") -> str:
    m, pr = r["maturity"], r["pricing"]
    pf = r["profile"]
    h = [f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>AI 转型快速诊断报告 · {E(r["company"])}</title><style>{CSS}</style></head><body>{toolbar}<main class="doc">']
    fict = '<span class="fict">虚构样例企业</span>' if r.get("fictional") else ""
    h.append(f'<h1>AI 转型快速诊断报告{fict}</h1><div class="sub">{E(r["company"])} · {E(r["industry_label"])} · 生成于 {E(r["created_at"])} · {E(r.get("engine", "离线引擎"))}</div>')
    dbox = ('<div><b>脚本回放</b><span>样例由问诊记录回放生成；现场问诊记录真实用时（要求 ≤ 20 分钟）</span></div>' if r.get("replay")
            else f'<div><b>{dur(r.get("duration_sec"))}</b><span>问诊到出报告用时（要求 ≤ 20 分钟）</span></div>')
    h.append('<div class="meta">' + dbox +
             f'<div><b>{r["question_count"]} 问</b><span>本行业路径共 {r["question_total"]} 问（≤ 10）</span></div>'
             f'<div><b>{E(m["level"])} · {m["avg"]:g}/5</b><span>五维成熟度</span></div>'
             f'<div><b>{wan(pr["first_lo"])}–{wan(pr["first_hi"])}</b><span>试点 1 价格区间（含预留）</span></div></div>')
    h.append(f'<p class="summary">{E(r["summary"])}</p>')
    # 现状
    h.append('<h2 id="status">一、现状诊断</h2>')
    h.append('<table class="prof"><colgroup><col style="width:14%"><col style="width:36%"><col style="width:14%"><col style="width:36%"></colgroup><tr><th>行业</th><td>' + E(pf["industry"]) + '</td><th>规模</th><td>' + E(pf["size"]) +
             '</td></tr><tr><th>想先理顺的环节</th><td>' + E("、".join(pf["flows"])) + '</td><th>主要耗时</th><td>' +
             E("；".join(pf["pains"])) + '</td></tr><tr><th>数据在哪里</th><td>' + E("；".join(pf["data"])) +
             '</td><th>IT 情况</th><td>' + E(pf["it"]) + '</td></tr><tr><th>牵头人</th><td>' + E(pf["owner"]) +
             '</td><th>敏感信息</th><td>' + E("；".join(pf["compliance"])) + '</td></tr><tr><th>首期预算</th><td>' +
             E(pf["budget"]) + '</td><th>期望节奏</th><td>' + E(pf["timeline"]) + '</td></tr></table>')
    h.append(f'<div class="diag" id="radar">{radar_svg(m["dims"])}<div><table><tr><th style="width:96px">维度</th><th style="width:56px">得分</th><th>差距与建议</th></tr>')
    for d in m["dims"]:
        h.append(f'<tr><td>{E(d["name"])}</td><td class="score">{d["score"]:g} / 5</td><td>{E(d["gap"])}</td></tr>')
    h.append(f'<tr><th>平均</th><th class="score">{m["avg"]:g}</th><th>{E(m["level"])}</th></tr></table>'
             '<p class="small">评分规则：每维 0.5–5 分，按回答逐项加减（规则见 engine.py maturity()）。平均 &lt;1.8 起步期，&lt;2.6 探索期，&lt;3.4 成长期，其余深化期。</p></div></div>')
    h.append('<table id="evidence"><tr><th style="width:96px">维度</th><th>评分依据（逐条来自您的回答，可复核）</th></tr>')
    for d in m["dims"]:
        h.append(f'<tr><td>{E(d["name"])}</td><td class="evc">{"；".join(E(x) for x in d["evidence"])}</td></tr>')
    h.append('</table>')
    h.append("<h3>主要发现</h3>" + _ul(r["findings"]))
    # 建议
    from catalog import TEMPLATES
    h.append('<h2 id="recs">二、3 个可落地的智能体建议</h2><p class="small">' + f'从内置 {len(TEMPLATES)} 个方案模板中按行业、耗时事项、现有数据、IT 能力、预算和敏感度打分选出；每个都包含人工复核环节和两周 MVP 交付物。</p>')
    for i, x in enumerate(r["recs"]):
        p = x["price"]
        rv = x["review"]
        h.append(f'<section class="rec" id="rec{x["rank"]}"><div class="hd"><span class="rk" style="background:{COL[i % 3]}">试点 {x["rank"]}</span>'
                 f'<h3 style="margin:0">{E(x["name"])}</h3><span class="cat">{E(x["cat"])}</span>'
                 f'<span class="price-tag">{money(p["total_lo"])}–{money(p["total_hi"])}</span></div>')
        h.append('<dl class="kv">'
                 f'<dt>为什么选它</dt><dd>{_ul(x["why"], "why")}</dd>'
                 f'<dt>具体做什么</dt><dd>{E(x["solves"])}</dd>'
                 f'<dt>工具类别</dt><dd>{E(x["tools"])}</dd>'
                 f'<dt>连接的数据</dt><dd>{E("；".join(x["connects"]))}</dd>'
                 f'<dt>人工复核</dt><dd class="review"><b>谁：</b>{E(rv["who"])}　<b>何时：</b>{E(rv["when"])}<br><b>怎么复核：</b>{E(rv["how"])}</dd>'
                 f'<dt>两周 MVP 交付</dt><dd class="mvp">{E(x["mvp"])}</dd>'
                 f'<dt>分阶段计划</dt><dd>' + "；".join(f'{wk(ph)} {E(ph["name"])}' for ph in x["phases"]) +
                 f'（约 {x["weeks"]} 周）</dd>'
                 f'<dt>人日估算</dt><dd>{p["days_lo"]}–{p["days_hi"]} 人日（' + "，".join(f'{E(rw["role_label"])} {rw["lo"]}–{rw["hi"]}' for rw in p["rows"]) + '）</dd>'
                 f'<dt>月运行费用</dt><dd>¥{p["run_lo"]:,}–{p["run_hi"]:,}/月（模型调用{"+ OCR" if len(p["run_lines"]) > 1 else ""}，计算见第四节）</dd>'
                 f'<dt>前提</dt><dd>{E("；".join(x["prereq"]))}</dd>'
                 f'<dt>风险</dt><dd>{E("；".join(x["risks"]))}</dd>'
                 f'<dt>试点验证指标</dt><dd>{E("；".join(x["checks"]))}<div class="small">试点验证指标由企业自行测量，本报告不预设任何数值。</div></dd>'
                 '</dl></section>')
    # 路线图
    h.append(f'<h2 id="gantt">三、实施路线图（工期）</h2>{gantt_svg(r["roadmap"])}'
             f'<p class="small">相邻两个试点错开 {r["roadmap"]["stagger"]} 周启动（按 IT 力量和期望节奏确定），避免同时占用业务人员。后一个试点是否启动，以前一个试点的复盘结果为准。</p>')
    # 价格
    h.append('<h2 id="price">四、价格区间与计算依据</h2>')
    h.append(f'<p><b>单价表</b>（{E(pr["rate_label"])}）</p><table><tr><th>角色</th><th>单价下限</th><th>单价上限</th></tr>')
    for k, (lo, hi) in pr["rates"].items():
        h.append(f'<tr><td>{E(pr["role_labels"][k])}</td><td class="num">{money(lo)}/人日</td><td class="num">{money(hi)}/人日</td></tr>')
    h.append('</table><p class="small">区间算法：下限 = 各角色人日下限 × 单价下限；上限 = 人日上限 × 单价上限；再乘 (1 + 预留比例)。人日 = 模板基准人日 + 按您的回答所做的调整（逐条列出）。</p>')
    h.append('<table><tr><th>智能体</th><th>人日</th><th>开发费用区间（含预留）</th><th>常见落点</th><th>月运行费用</th></tr>')
    for x in r["recs"]:
        p = x["price"]
        h.append(f'<tr><td>试点 {x["rank"]}　{E(x["name"])}</td><td class="num">{p["days_lo"]}–{p["days_hi"]}</td><td class="num">{money(p["total_lo"])}–{money(p["total_hi"])}</td><td class="num">≈ {money(p["mid"])}</td><td class="num">¥{p["run_lo"]:,}–{p["run_hi"]:,}</td></tr>')
    h.append(f'<tr><th>三个合计</th><th></th><th class="num total">{money(pr["all_lo"])}–{money(pr["all_hi"])}</th><th></th>'
             f'<th class="num">¥{pr["run_lo"]:,}–{pr["run_hi"]:,}/月<br><span class="small">含服务器/向量库 ¥{pr["hosting"][0]}–{pr["hosting"][1]}</span></th></tr></table>')
    h.append(f'<p><b>与预算对照：</b>{E(pr["budget_note"])}</p>')
    for x in r["recs"]:
        p = x["price"]
        lines = [f'【试点 {x["rank"]}　{x["name"]}】']
        if p["adjust"]:
            lines.append("人日调整（依据您的回答）：")
            lines += [f'  + {a["lo"]}–{a["hi"]} 人日（{pr["role_labels"][a["role"]]}）：{a["why"]}' for a in p["adjust"]]
        lines += [rw["formula"] for rw in p["rows"]]
        lines.append(p["total_line"])
        lines += ["月运行：" + ln for ln in p["run_lines"]]
        h.append(f'<div class="formula">{E(chr(10).join(lines))}</div>')
    # 风险、下一步、免责
    h.append('<h2 id="risk">五、风险与前提</h2>' + _ul(r["risks"]))
    h.append('<h2 id="next">六、下一步：企业需要准备什么</h2><ol>' + "".join(f"<li>{E(s)}</li>" for s in r["next_steps"]) + "</ol>")
    h.append('<h2 id="disc">七、说明与免责声明</h2><div class="disc">' + _ul(r["disclaimer"]) +
             f'<div class="small">红线自检：生成文字已通过「收益承诺 + 广告法极限用语」过滤，命中 {r["red_line"]["hits"]} 处。</div></div>')
    if r.get("transcript"):
        h.append('<h2 id="log">附：问诊记录</h2><table><tr><th style="width:44px">#</th><th>问题</th><th>回答</th></tr>')
        for i, t in enumerate(r["transcript"], 1):
            h.append(f'<tr><td>{i}</td><td>{E(t["q"])}</td><td>{E(t["a"])}</td></tr>')
        h.append("</table>")
    h.append('<p class="small" style="margin-top:24px">本报告由「#31 企业 AI 转型快速诊断」离线引擎生成。方案、单价与用量均为参考假设，可在工具设置中修改后重新生成。</p></main></body></html>')
    return "".join(h)


# ------------------------------------------------------------------ Markdown
def report_md(r: dict) -> str:
    m, pr = r["maturity"], r["pricing"]
    L = [f"# AI 转型快速诊断报告 · {r['company']}" + ("（虚构样例企业）" if r.get("fictional") else ""), "",
         f"- 行业：{r['industry_label']}　生成时间：{r['created_at']}　问诊用时：{dur(r.get('duration_sec'))}　问题数：{r['question_count']}/{r['question_total']}",
         f"- 成熟度：{m['level']}（{m['avg']:g}/5）", "", "> " + r["summary"], "", "## 一、现状诊断", "",
         "| 维度 | 得分 | 评分依据 | 差距与建议 |", "|---|---|---|---|"]
    for d in m["dims"]:
        L.append(f"| {d['name']} | {d['score']:g} | {'；'.join(d['evidence'])} | {d['gap']} |")
    L += ["", "主要发现：", *[f"- {x}" for x in r["findings"]], "", "## 二、3 个可落地的智能体建议", ""]
    for x in r["recs"]:
        p, rv = x["price"], x["review"]
        L += [f"### 试点 {x['rank']}：{x['name']}（{money(p['total_lo'])}–{money(p['total_hi'])}）", "",
              f"- 工具类别：{x['tools']}", f"- 具体做什么：{x['solves']}", "- 为什么选它：" + "；".join(x["why"]),
              f"- 连接的数据：{'；'.join(x['connects'])}", f"- 人工复核：{rv['who']}，{rv['when']}；{rv['how']}",
              f"- 两周 MVP 交付：{x['mvp']}",
              "- 分阶段计划：" + "；".join(f"{wk(ph)} {ph['name']}" for ph in x["phases"]),
              f"- 人日：{p['days_lo']}–{p['days_hi']}；月运行费用 ¥{p['run_lo']:,}–{p['run_hi']:,}",
              f"- 前提：{'；'.join(x['prereq'])}", f"- 风险：{'；'.join(x['risks'])}",
              f"- 试点验证指标（企业自行测量，不预设数值）：{'；'.join(x['checks'])}", ""]
    L += ["## 三、实施路线图", "", f"总工期约 {r['roadmap']['weeks']} 周；相邻试点错开 {r['roadmap']['stagger']} 周。", ""]
    L += ["## 四、价格区间与计算依据", "", f"单价表（{pr['rate_label']}）：", "", "| 角色 | 单价区间 |", "|---|---|"]
    L += [f"| {pr['role_labels'][k]} | {money(lo)}–{money(hi)}/人日 |" for k, (lo, hi) in pr["rates"].items()]
    L += ["", "```"]
    for x in r["recs"]:
        p = x["price"]
        L.append(f"【试点 {x['rank']} {x['name']}】")
        L += [f"  + {a['lo']}–{a['hi']} 人日（{pr['role_labels'][a['role']]}）：{a['why']}" for a in p["adjust"]]
        L += [rw["formula"] for rw in p["rows"]] + [p["total_line"]] + ["月运行：" + ln for ln in p["run_lines"]] + [""]
    L += ["```", "", f"三个合计：{money(pr['all_lo'])}–{money(pr['all_hi'])}；月运行合计 ¥{pr['run_lo']:,}–{pr['run_hi']:,}（含服务器）。",
          "", pr["budget_note"], "", "## 五、风险与前提", "", *[f"- {x}" for x in r["risks"]], "",
          "## 六、下一步", "", *[f"{i}. {x}" for i, x in enumerate(r["next_steps"], 1)], "", "## 七、说明与免责声明", "",
          *[f"- {x}" for x in r["disclaimer"]], ""]
    return "\n".join(L)


# ------------------------------------------------------------------ DOCX (minimal OOXML, no dependency)
def _p(text, bold=False, size=None):
    rpr = ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size}"/>' if size else "")
    t = html.escape(text, quote=False)
    return f'<w:p><w:r><w:rPr><w:rFonts w:eastAsia="Microsoft YaHei"/>{rpr}</w:rPr><w:t xml:space="preserve">{t}</w:t></w:r></w:p>'


def _tbl(rows):
    out = ['<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>'
           + "".join(f'<w:{s} w:val="single" w:sz="4" w:color="BBBBBB"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
           + "</w:tblBorders></w:tblPr>"]
    for i, row in enumerate(rows):
        out.append("<w:tr>" + "".join(f"<w:tc><w:tcPr/>{_p(str(c), bold=i == 0, size=18)}</w:tc>" for c in row) + "</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)


def report_docx(r: dict) -> bytes:
    body = []
    for line in report_md(r).split("\n"):
        if line.startswith("|---"):
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if body and isinstance(body[-1], list):
                body[-1].append(cells)
            else:
                body.append([cells])
            continue
        if line.startswith("```"):
            continue
        if line.startswith("# "):
            body.append(_p(line[2:], True, 36))
        elif line.startswith("## "):
            body.append(_p(line[3:], True, 28))
        elif line.startswith("### "):
            body.append(_p(line[4:], True, 24))
        elif line.strip():
            body.append(_p(line.lstrip("> ")))
    xml = "".join(_tbl(b) if isinstance(b, list) else b for b in body)
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:body>{xml}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1000" w:bottom="1134" w:left="1000" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr></w:body></w:document>')
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
    return buf.getvalue()


# ------------------------------------------------------------------ PDF
def _browsers():
    env = os.environ.get("SAIG_CHROME")
    cands = [env] if env else []
    for n in ("google-chrome", "chromium", "chromium-browser", "msedge", "microsoft-edge", "chrome"):
        p = shutil.which(n)
        if p:
            cands.append(p)
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
        if Path(p).exists():
            cands.append(p)
    return [c for c in cands if c]


def html_to_pdf(doc: str) -> bytes | None:
    """Playwright Chromium first; otherwise a local Chrome/Edge in headless --print-to-pdf; None if neither."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = None
            try:
                b = p.chromium.launch()
            except Exception:
                for exe in _browsers():
                    try:
                        b = p.chromium.launch(executable_path=exe)
                        break
                    except Exception:
                        continue
            if b:
                pg = b.new_page()
                pg.set_content(doc, wait_until="load")
                pdf = pg.pdf(format="A4", print_background=True, margin={"top": "14mm", "bottom": "14mm", "left": "12mm", "right": "12mm"})
                b.close()
                return pdf
    except Exception:
        pass
    for exe in _browsers():
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "r.html", Path(td) / "r.pdf"
            src.write_text(doc, "utf-8")
            try:
                subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                                f"--print-to-pdf={out}", src.as_uri()], timeout=60, capture_output=True)
            except Exception:
                continue
            if out.exists() and out.stat().st_size > 1000:
                return out.read_bytes()
    return None
