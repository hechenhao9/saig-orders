"""生成协议文档：结构定义、字段表和一单真实的消息记录，全部从代码里来，所以永远和实现对得上。

    uv run python orders/11-errand/tools/gen_protocol.py          # 重新生成 protocol/
    uv run python orders/11-errand/tools/gen_protocol.py --check  # 只检查有没有过期（自动检查里用）

样例记录是在内存数据库里真跑一单录下来的（大模型用替身，话是固定句式），不是手写的。
"""

from __future__ import annotations

import itertools
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.update(ERRAND_MANUAL_JOBS="1", ERRAND_PACE="1")

from fastapi.testclient import TestClient  # noqa: E402
from order11 import a2a, mandate, simulated  # noqa: E402
from order11 import errand as ext  # noqa: E402
from order11.testing import LUNCH, Phone, ScriptedLLM  # noqa: E402
from order11.wiring import build  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from saigkit import Settings  # noqa: E402

OUT = ROOT / "protocol"
PAYLOADS: list[type[BaseModel]] = [
    ext.Offer, ext.Asking, ext.Decline, ext.Accept, ext.Confirm, ext.Progress, ext.Receipt, ext.Dispute,
    ext.Note, ext.Close, ext.Rating,
]  # fmt: skip
DIRECTION = {
    "errand.offer": ("发起方 → 对方", "开启任务", "SUBMITTED"),
    "errand.asking": ("对方 → 发起方", "收到了，稍等（每个 offer 都先回这一条，还没轮到你说话）", "WORKING"),
    "errand.decline": ("对方 → 发起方", "不接，或确认撤回", "REJECTED / CANCELED"),
    "errand.accept": ("对方 → 发起方", "主人愿意接，附上约定；要发起方主人的授权才往下走", "AUTH_REQUIRED"),
    "errand.confirm": ("发起方 → 对方", "确认这一版约定", "WORKING"),
    "errand.progress": ("对方 → 发起方", "取到了、在路上、送到了", "WORKING，送到后 INPUT_REQUIRED"),
    "errand.receipt": ("发起方 → 对方", "确认收货，放款", "COMPLETED"),
    "errand.dispute": ("发起方 → 对方", "送到了但没收到或不对，转人工", "INPUT_REQUIRED"),
    "errand.note": ("双向", "成交后主人之间捎一句话，原样转达，不改约定", "不变"),
    "errand.close": (
        "发起方 → 对方",
        "成交前关单，其余询问一并撤回；成交后超时没送到时撤单",
        "CANCELED；超时撤单是 FAILED",
    ),
    "errand.rating": ("发起方 → 对方", "完成后互评（新开一个任务）", "COMPLETED"),
}


def _type_of(prop: dict[str, Any]) -> str:
    if "$ref" in prop:
        return str(prop["$ref"]).rsplit("/", 1)[-1]
    if "anyOf" in prop:
        return " 或 ".join(_type_of(p) for p in prop["anyOf"])
    if "const" in prop:
        return f'固定值 "{prop["const"]}"'
    if "enum" in prop:
        return " / ".join(f'"{v}"' for v in prop["enum"])
    if prop.get("type") == "array":
        return f"{_type_of(prop.get('items', {}))} 数组"
    return str(prop.get("type", "任意"))


def _table(model: type[BaseModel]) -> str:
    schema = model.model_json_schema(by_alias=True)
    required = set(schema.get("required", []))
    rows = ["| 字段 | 类型 | 必填 | 说明 |", "|---|---|---|---|"]
    for name, prop in schema["properties"].items():
        limit = "".join(
            f"，{k} {prop[k]}" for k in ("minimum", "maximum", "maxLength", "pattern") if k in prop
        )
        must = "是" if name in required else ""
        rows.append(f"| `{name}` | {_type_of(prop)} | {must} | {prop.get('description', '')}{limit} |")
    return "\n".join(rows)


def _record() -> list[dict[str, Any]]:
    """在内存里真跑一单，录下成交那个任务的每一条消息。"""
    llm = ScriptedLLM(cards=[dict(LUNCH)])
    app = build(settings=Settings(_env_file=None), llm=llm, database_url="sqlite://")
    # 模拟主人还价多少和单号有关。单号每次随机，样例就会时而 4 分时而 5 分；这里让单号按顺序发，样例才稳定
    serial = itertools.count(1)
    ordered = mock.patch("order11.engine.secrets.token_hex", lambda n=4: f"{next(serial):0{2 * n}x}")
    # 还价多少还和平台密钥有关（外人算不出）。密钥每次启动都是新的，录样例时固定成一个值
    real = simulated.answer
    fixed = mock.patch(
        "order11.engine.simulated.answer", lambda ask, who, now, _="": real(ask, who, now, "doc")
    )
    with ordered, fixed, TestClient(app) as http:
        rt = app.state.runtime
        rt.set_clock("11:40")
        me = Phone.claim(http, "s05", with_key=True)
        errand = me.post("/api/me/errands", {"text": "帮我从二食堂带份黄焖鸡到宿舍"})
        for kind in ("confirm_card", "confirm_terms", "confirm_delivery"):
            me.approve(kind)
            rt.run_until_idle(30)
        detail = me.errand(errand["id"])
    assert detail["status"] == "completed", detail["status"]
    return [m["wire"] for m in detail["messages"] if m["task_id"] == detail["task_id"]]


def _stable(value: Any, seen: dict[str, str]) -> Any:
    """把每次运行都会变的编号、签名、时间换成占位符，文档才不会每次生成都不一样。"""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in ("messageId", "taskId", "contextId", "errandId") and isinstance(item, str):
                out[key] = seen.setdefault(item, f"<{key}-{len([k for k in seen.values() if key in k]) + 1}>")
            elif key in ("signature", "x", "y", "termsHash", "hash", "kid", "subject", "settledAt"):
                out[key] = f"<{key}>"
            elif key == "signingInput":
                out[key] = "<见下文“授权书”一节>"
            else:
                out[key] = _stable(item, seen)
        return out
    if isinstance(value, list):
        return [_stable(item, seen) for item in value]
    return value


def render() -> dict[str, str]:
    files: dict[str, str] = {}
    schema = ext.PAYLOAD.json_schema(by_alias=True)
    files["schema/errand-payload.schema.json"] = json.dumps(schema, ensure_ascii=False, indent=2) + "\n"
    card = a2a.AgentCard.model_json_schema(by_alias=True)
    files["schema/agent-card.schema.json"] = json.dumps(card, ensure_ascii=False, indent=2) + "\n"
    sample = _stable(_record(), {})
    files["sample-conversation.json"] = json.dumps(sample, ensure_ascii=False, indent=2) + "\n"

    flow = ["| 载荷 type | 方向 | 含义 | 任务状态变为 |", "|---|---|---|---|"]
    flow += [f"| `{t}` | {d} | {m} | {s} |" for t, (d, m, s) in DIRECTION.items()]
    sections = []
    for model in [*PAYLOADS, ext.Terms, ext.OwnerConsent]:
        title = model.model_fields["type"].default if "type" in model.model_fields else model.__name__
        sections.append(f"### {title}\n\n{(model.__doc__ or '').strip()}\n\n{_table(model)}")
    example = mandate.body(
        owner="x1a2b3c",
        errand_id="e7d1…",
        kind="confirm",
        scope=["meet", "spend"],
        amount=19,
        subject="9f2c…",
        at=datetime(2027, 1, 2, 3, 40, tzinfo=UTC),
    )
    template = (ROOT / "tools" / "protocol_template.md").read_text(encoding="utf-8")
    files["README.md"] = (
        template.replace("{{FLOW}}", "\n".join(flow))
        .replace("{{PAYLOADS}}", "\n\n".join(sections))
        .replace("{{MAX_FEE}}", str(ext.MAX_FEE))
        .replace("{{MANDATE_EXAMPLE}}", example)
        .replace("{{VERSION}}", a2a.PROTOCOL_VERSION)
    )
    return files


def main() -> int:
    files = render()
    stale = [
        name
        for name, text in files.items()
        if not (OUT / name).exists() or (OUT / name).read_text(encoding="utf-8") != text
    ]
    if "--check" in sys.argv:
        if stale:
            print("protocol/ 里这些文件过期了，重新运行 tools/gen_protocol.py：", "、".join(stale))
            return 1
        print("protocol/ 与代码一致")
        return 0
    for name, text in files.items():
        (OUT / name).parent.mkdir(parents=True, exist_ok=True)
        (OUT / name).write_text(text, encoding="utf-8")
    print(f"已生成 {len(files)} 个文件到 {OUT}（更新了 {len(stale)} 个）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
