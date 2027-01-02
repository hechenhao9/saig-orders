"""模拟主人：没有真人认领的虚构同学，由它按这位同学的作息和规矩回答待办。

没有随机数，同样的情形永远给同样的回答；它回答的每一条待办都标着 ``simulated``，授权书也如实写明。
真人认领了一位同学之后，模拟主人对他就永远失效：系统不会替真人点任何一次头。
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime

from order11 import matching
from order11.models import Ask, AskKind, Student
from order11.schemas import AskAnswer


def answer(ask: Ask, student: Student, now: datetime, secret: str = "") -> AskAnswer:
    if ask.kind == AskKind.accept_offer:
        if now.hour not in student.free_hours:
            return AskAnswer(decision="decline")
        offered = ask.payload["offer"]["fee"]
        if offered >= student.min_fee:
            return AskAnswer(decision="approve", meet=True)
        # 还价不会正好报出自己的底线：在底线上加一两分。加多少由平台的密钥和单号一起决定：
        # 同一单每次一样，但来问的人算不出来（单号是对方起的，只用单号的话对方能反推出底线）
        seed = hmac.new(secret.encode(), f"{ask.errand_id}:{student.id}".encode(), hashlib.sha256)
        margin = 1 + seed.digest()[0] % 2
        return AskAnswer(decision="counter", fee=min(student.min_fee + margin, 50), meet=True)
    if ask.kind == AskKind.confirm_terms:
        affordable = ask.payload["extra"] <= min(matching.NEGOTIABLE, student.points)
        return AskAnswer(decision="approve" if affordable else "decline", spend=True, meet=True)
    if ask.kind == AskKind.rate:
        return AskAnswer(decision="approve", stars=5, comment="准时，靠谱")
    return AskAnswer(decision="approve", spend=True, meet=True)
