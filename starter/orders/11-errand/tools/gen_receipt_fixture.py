"""生成页面测试用的样本：后端真跑一单出的完成回执和当时的平台公钥。

    uv run python orders/11-errand/tools/gen_receipt_fixture.py

页面里验回执的代码（frontend/src/verify.ts）是另一种语言重写的一遍。拿后端真实签出来的回执去喂它，
才能证明两边对“规范 JSON、指纹、签名”的理解逐字节一致。后端改了回执的格式就重新生成一次。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(ERRAND_MANUAL_JOBS="1", ERRAND_PACE="1")

from fastapi.testclient import TestClient  # noqa: E402
from order11.testing import LUNCH, Phone, ScriptedLLM  # noqa: E402
from order11.wiring import build  # noqa: E402

from saigkit import Settings  # noqa: E402

OUT = ROOT / "frontend" / "src" / "fixtures" / "receipt.json"


def main() -> int:
    card = {**LUNCH, "item": "黄焖鸡米饭（微辣）", "goods": 15, "note": "不要香菜 “多加饭”"}
    app = build(settings=Settings(_env_file=None), llm=ScriptedLLM(cards=[card]), database_url="sqlite://")
    with TestClient(app) as http:
        rt = app.state.runtime
        rt.set_clock("11:40")
        me = Phone.claim(http, "s05", with_key=True)
        errand = me.post(
            "/api/me/errands", {"text": "帮我从二食堂带份黄焖鸡到宿舍，十二点半前，饭钱 15 分先垫一下"}
        )
        for kind in ("confirm_card", "confirm_terms", "confirm_delivery"):
            me.approve(kind)
            rt.run_until_idle(30)
        detail = me.errand(errand["id"])
        jwks = http.get("/.well-known/jwks.json").json()
    assert detail["status"] == "completed", detail["status"]
    OUT.parent.mkdir(exist_ok=True)
    sample = {"receipt": detail["receipt"], "jwks": jwks}
    OUT.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"写到了 {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
