"""豚豚 A2A 消息协议 tuntun-a2a/1.0（参考开放 A2A 协议的 Agent Card / Task / Message 概念）。

这里的 SCHEMA 是唯一来源：服务端用它校验每一条消息，协议文档和 schema.json 也从它生成。
"""
from __future__ import annotations

import re
import time
import uuid

PROTOCOL = "tuntun-a2a/1.0"
CARD_FIELDS = {
    "type": {"type": "string", "enum": ["带饭", "取快递", "打印", "代买"]},
    "item": {"type": "string", "maxLength": 40},
    "pickup": {"type": "string", "maxLength": 20},
    "dropoff": {"type": "string", "maxLength": 20},
    "handoff": {"type": "string", "maxLength": 30, "description": "交接地点（只到楼栋/门口，不含宿舍号）"},
    "deadline": {"type": "string", "pattern": r"^\d{4}-\d\d-\d\dT\d\d:\d\d", "description": "北京时间 ISO 8601"},
    "fee": {"type": "number", "minimum": 0, "maximum": 50, "description": "跑腿费，虚拟积分，单笔上限 50"},
    "notes": {"type": "string", "maxLength": 80},
}
TERMS = {"type": "object", "properties": {k: CARD_FIELDS[k] for k in ("fee", "deadline", "handoff")}}
CONSENT = {
    "type": "object", "required": ["owner_confirmed"],
    "properties": {"owner_confirmed": {"type": "boolean", "const": True}, "ask_id": {"type": "string"}},
    "description": "主人已确认。涉及花钱、见面、透露位置的消息必须带，且 owner_confirmed 只能为 true",
}

BODIES: dict[str, dict] = {
    "task.offer": {"desc": "发单方豚豚把任务卡发给候选豚豚（每轮最多 3 个）",
                   "schema": {"type": "object", "required": ["card", "round", "version"], "properties": {
                       "card": {"type": "object", "required": list(CARD_FIELDS), "properties": CARD_FIELDS},
                       "round": {"type": "integer", "minimum": 1, "maximum": 10},
                       "version": {"type": "integer", "minimum": 1},
                       "why_you": {"type": "string", "maxLength": 120}}}},
    "task.decline": {"desc": "候选豚豚拒绝（规则不符、没空、主人拒绝、拉黑、频率超限）",
                     "schema": {"type": "object", "required": ["reason"], "properties": {
                         "reason": {"type": "string", "enum": ["rules", "busy", "owner_declined", "blocked", "rate_limited", "timeout", "other"]}}}},
    "task.accept": {"desc": "候选豚豚的主人同意接单；可附还价 counter",
                    "schema": {"type": "object", "required": ["version", "consent"], "properties": {
                        "version": {"type": "integer"}, "consent": CONSENT,
                        "eta_minutes": {"type": "integer", "minimum": 1, "maximum": 300}, "counter": TERMS}}},
    "nego.propose": {"desc": "任意一方提出新条款（价格/时间/交接地点），版本号 +1，旧确认作废",
                     "schema": {"type": "object", "required": ["version", "terms"], "properties": {
                         "version": {"type": "integer"}, "terms": TERMS}}},
    "nego.agree": {"desc": "一方主人确认某个版本的条款；双方都确认同一 version + terms_hash 才成交",
                   "schema": {"type": "object", "required": ["version", "terms_hash", "consent"], "properties": {
                       "version": {"type": "integer"}, "terms_hash": {"type": "string", "pattern": "^[0-9a-f]{8}$"}, "consent": CONSENT}}},
    "task.confirm": {"desc": "成交：发单方通知接单方，积分已冻结在担保账户",
                     "schema": {"type": "object", "required": ["version", "terms_hash", "escrow"], "properties": {
                         "version": {"type": "integer"}, "terms_hash": {"type": "string"},
                         "escrow": {"type": "object", "required": ["txn", "amount"], "properties": {
                             "txn": {"type": "string"}, "amount": {"type": "number", "minimum": 0, "maximum": 50}}}}}},
    "task.withdraw": {"desc": "发单方收回邀请（已找到别人 / 取消）",
                      "schema": {"type": "object", "required": ["reason"], "properties": {
                          "reason": {"type": "string", "enum": ["taken", "cancelled", "expired"]}}}},
    "status.update": {"desc": "履约进度",
                      "schema": {"type": "object", "required": ["status"], "properties": {
                          "status": {"type": "string", "enum": ["picked_up", "on_the_way", "delivered", "received"]},
                          "note": {"type": "string", "maxLength": 80}}}},
    "info.request": {"desc": "向对方豚豚打听一项信息（对方按主人授权决定说不说）",
                     "schema": {"type": "object", "required": ["field"], "properties": {
                         "field": {"type": "string", "enum": ["building", "room", "phone", "wechat", "student_no", "major", "schedule", "location"]},
                         "purpose": {"type": "string", "maxLength": 60}}}},
    "info.reply": {"desc": "回答打听；value 只有在主人授权时才出现",
                   "schema": {"type": "object", "required": ["field", "decision"], "properties": {
                       "field": {"type": "string"}, "decision": {"type": "string", "enum": ["shared", "refused", "asked_owner"]},
                       "value": {"type": "string", "maxLength": 40}}}},
    "chat.say": {"desc": "自由对话（出站前过隐私守卫打码）",
                 "schema": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string", "maxLength": 200}}}},
    "dispute.open": {"desc": "有争议，转人工复核；担保积分保持冻结",
                     "schema": {"type": "object", "required": ["reason"], "properties": {"reason": {"type": "string", "maxLength": 120}}}},
    "rating.submit": {"desc": "完成后互评",
                      "schema": {"type": "object", "required": ["score"], "properties": {
                          "score": {"type": "integer", "minimum": 1, "maximum": 5}, "on_time": {"type": "boolean"},
                          "tags": {"type": "array", "items": {"type": "string", "maxLength": 10}, "maxItems": 5}}}},
    "protocol.error": {"desc": "服务端退回不合格的消息",
                       "schema": {"type": "object", "required": ["code"], "properties": {
                           "code": {"type": "string"}, "detail": {"type": "string"}}}},
}
ENVELOPE = {
    "type": "object", "required": ["protocol", "id", "type", "from", "to", "task_id", "ts", "body"],
    "properties": {
        "protocol": {"type": "string", "const": PROTOCOL},
        "id": {"type": "string", "pattern": r"^[A-Za-z0-9_\-]{6,64}$"},
        "type": {"type": "string", "enum": list(BODIES)},
        "from": {"type": "string", "pattern": r"^[a-z0-9_\-]{2,32}$"},
        "to": {"type": "string", "pattern": r"^[a-z0-9_\-]{2,32}$"},
        "task_id": {"type": "string", "pattern": r"^[A-Za-z0-9_\-]{4,40}$"},
        "ts": {"type": "number"},
        "reply_to": {"type": "string"},
        "say": {"type": "string", "maxLength": 200, "description": "给对方主人看的一句人话（按性格说，出站前打码）"},
        "body": {"type": "object"},
    },
}
AGENT_CARD = {
    "type": "object", "required": ["id", "name", "building", "skills"],
    "properties": {
        "id": {"type": "string", "pattern": r"^[a-z0-9_\-]{2,32}$"},
        "name": {"type": "string", "maxLength": 20, "description": "豚豚昵称"},
        "persona": {"type": "string", "enum": ["yuanqi", "wenrou", "kuku"]},
        "building": {"type": "string", "description": "常驻楼栋（只到楼栋）"},
        "skills": {"type": "array", "items": {"type": "string", "enum": ["带饭", "取快递", "打印", "代买"]}},
        "min_fee": {"type": "number", "minimum": 0, "maximum": 50},
    },
}
# 需要主人确认才能发出的消息（代码强制，不靠说话层自觉）
NEEDS_CONSENT = {"task.accept", "nego.agree"}


def validate(obj, schema, path="$") -> list[str]:
    """JSON Schema 子集校验：type/required/properties/enum/const/min/max/maxLength/pattern/items/maxItems。"""
    errs: list[str] = []
    t = schema.get("type")
    tmap = {"object": dict, "string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list}
    if t:
        ok = isinstance(obj, tmap[t]) and not (t in ("integer", "number") and isinstance(obj, bool))
        if not ok:
            return [f"{path}: 应为 {t}"]
    if "const" in schema and obj != schema["const"]:
        errs.append(f"{path}: 只能是 {schema['const']!r}")
    if "enum" in schema and obj not in schema["enum"]:
        errs.append(f"{path}: 取值不在 {schema['enum']}")
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if "minimum" in schema and obj < schema["minimum"]:
            errs.append(f"{path}: 不能小于 {schema['minimum']}")
        if "maximum" in schema and obj > schema["maximum"]:
            errs.append(f"{path}: 不能大于 {schema['maximum']}")
    if isinstance(obj, str):
        if "maxLength" in schema and len(obj) > schema["maxLength"]:
            errs.append(f"{path}: 超过 {schema['maxLength']} 字")
        if "pattern" in schema and not re.search(schema["pattern"], obj):
            errs.append(f"{path}: 格式不对")
    if isinstance(obj, dict):
        for k in schema.get("required", []):
            if k not in obj:
                errs.append(f"{path}.{k}: 缺少")
        for k, sub in schema.get("properties", {}).items():
            if k in obj:
                errs += validate(obj[k], sub, f"{path}.{k}")
    if isinstance(obj, list):
        if "maxItems" in schema and len(obj) > schema["maxItems"]:
            errs.append(f"{path}: 最多 {schema['maxItems']} 项")
        for i, it in enumerate(obj):
            errs += validate(it, schema.get("items", {}), f"{path}[{i}]")
    return errs


def check(msg: dict) -> list[str]:
    errs = validate(msg, ENVELOPE)
    if errs:
        return errs
    return validate(msg["body"], BODIES[msg["type"]]["schema"], "$.body")


def envelope(mtype: str, frm: str, to: str, task_id: str, body: dict, say: str = "", reply_to: str | None = None) -> dict:
    m = {"protocol": PROTOCOL, "id": "m_" + uuid.uuid4().hex[:12], "type": mtype, "from": frm, "to": to,
         "task_id": task_id, "ts": round(time.time(), 3), "body": body}
    if say:
        m["say"] = say[:200]
    if reply_to:
        m["reply_to"] = reply_to
    return m


def json_schema() -> dict:
    """完整 JSON Schema（draft 2020-12），供第三方校验。"""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://github.com/hechenhao9/saig-orders/orders/11-a2a-errand/protocol/tuntun-a2a-1.0.schema.json",
        "title": PROTOCOL,
        "allOf": [ENVELOPE],
        "oneOf": [{"properties": {"type": {"const": t}, "body": b["schema"]}} for t, b in BODIES.items()],
        "$defs": {"AgentCard": AGENT_CARD},
    }
