"""Run 3 fictional companies through the real conversation API + engine, then write
samples/companies.json and each company's report as HTML / PDF / Markdown.

    python orders/31-diagnosis/backend/make_samples.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
os.environ["SAIG31_DATA"] = tempfile.mkdtemp()  # keep the user's history clean
sys.path.insert(0, str(HERE / "backend"))
import app as A  # noqa: E402
import engine  # noqa: E402
import render  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

OUT = HERE / "samples"
# 每家企业的回答按「顾客在电话里会怎么说」来写，故意混用自由文本和点选，走真实解析规则。
COMPANIES = [
    {"slug": "1_hankou_hardware", "company": "汉口恒固五金配件厂（虚构）",
     "story": "汉口一家约 60 人的五金配件厂，客户在微信群下单，跟单员抄到 Excel，质检记录手写。",
     "say": ["我们是做五金配件的工厂", "60 人左右", "接单录入和质检最乱，还有采购库存",
             "每天在微信群里接单再抄到 Excel，质检记录全是手写的", "微信群、Excel，质检记录是纸质的，用的管家婆进销存",
             "有一个兼职网管", "老板自己抓", "报价和图纸不能外泄", "10万左右", "3个月内"]},
    {"slug": "2_jianghan_tea", "company": "江汉路某连锁茶饮（虚构，12 家门店）",
     "story": "江汉路一带 12 家门店的连锁茶饮，店长每周花大量时间排班，订货凭经验。",
     "say": ["连锁茶饮", "12家店，100来号人", "排班、订货库存、外卖评价",
             "店长每周排班要花一下午，订货靠经验，门店天天回答顾客同样的问题", "收银系统和美团饿了么后台，排班用 Excel，有企业微信",
             "没有IT，收银系统是厂商维护", "运营经理负责", "有会员手机号", "15到20万", "越快越好，一个月内"]},
    {"slug": "3_design_studio", "company": "汉阳某建筑设计事务所（虚构，25 人）",
     "story": "一家 25 人的建筑设计事务所，投标方案和找历史项目资料占用设计师大量时间。",
     "say": ["建筑设计事务所", "25人", "投标方案、案例图纸检索、合同审核",
             "写投标方案、找以前的项目图纸资料、看合同条款", "共享盘NAS里的Word、PDF和图纸，项目台账是Excel，用钉钉",
             "没有专职IT，电脑外包", "由一位合伙人牵头", "合同和图纸都是商业机密", "5万以内先试试", "半年内"]},
]


def run_company(c, co):
    s = c.post("/api/session", json={"company": co["company"]}).json()
    sid, q, i = s["id"], s["question"], 0
    while q:
        r = c.post(f"/api/session/{sid}/answer", json={"key": q["key"], "text": co["say"][i]}).json()
        assert "clarify" not in r, (co["company"], q["key"], co["say"][i])
        i += 1
        q = r["question"]
    sess = A._session(sid)
    return {k: v for k, v in sess["answers"].items() if not k.startswith("_")}, sess["transcript"]


def main():
    c = TestClient(A.app)
    out = []
    for co in COMPANIES:
        ans, tr = run_company(c, co)
        out.append({"slug": co["slug"], "company": co["company"], "story": co["story"], "answers": ans, "transcript": tr})
    (OUT / "companies.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
    index = []
    for co in out:
        r = engine.build_report(co["answers"], None, {"company": co["company"], "fictional": True, "transcript": co["transcript"],
                                                      "question_count": len(co["transcript"])})
        r["engine"], r["replay"] = "离线引擎", True
        doc = render.report_html(r)
        (OUT / f"{co['slug']}.html").write_text(doc, "utf-8")
        (OUT / f"{co['slug']}.md").write_text(render.report_md(r), "utf-8")
        pdf = render.html_to_pdf(doc)
        if pdf:
            (OUT / f"{co['slug']}.pdf").write_bytes(pdf)
        index.append({"company": co["company"], "recs": [x["name"] for x in r["recs"]], "first": [r["pricing"]["first_lo"], r["pricing"]["first_hi"]],
                      "all": [r["pricing"]["all_lo"], r["pricing"]["all_hi"]], "level": r["maturity"]["level"], "red_line_hits": r["red_line"]["hits"],
                      "pdf": bool(pdf)})
        print(co["company"], "→", [x["name"] for x in r["recs"]], r["pricing"]["first_lo"], r["pricing"]["first_hi"], "pdf" if pdf else "no pdf")
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
