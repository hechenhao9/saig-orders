"""“互助单”扩展：豚豚之间为了带饭、取快递这类事互相发的结构化内容。

A2A 只规定信封（Message、Task），信里装什么由扩展定。每条消息有两个 Part：
一段给人看的话（text），和一份给程序看的载荷（data，就是下面这些结构，用 type 区分）。
钱、时间、地点只认 data 里的数字；text 是大模型按性格写的，改不了任何约定。

协议文档和 JSON Schema 由这个文件生成（scripts 见 orders/11-errand/tools/gen_protocol.py）。
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator
from pydantic.alias_generators import to_camel

EXTENSION_URI = (
    "https://github.com/hechenhao9/saig-orders/blob/main/starter/orders/11-errand/protocol/README.md"
)
CONTACT_WORDS = ("微信", "电话", "手机号", "QQ", "qq", "学号", "寝室号", "房间号", "@")
MAX_FEE = 50  # 单笔跑腿费上限（虚拟积分）


Scope = Literal["spend", "meet"]  # 主人点头的两件事：花钱、见面
Custody = Literal["device", "custodial", "declared"]  # 签名钥匙在谁手里
DeclineReason = Literal["rule", "owner", "timeout", "taken"]
Stage = Literal["picked_up", "on_the_way", "delivered"]


class Payload(BaseModel):
    # strict：数字必须真的是数字，"4" 这样的字符串不收，免得两边对同一条消息理解不一样
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", strict=True)


Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="24 小时制，如 12:30")]
Fee = Annotated[int, Field(ge=0, le=MAX_FEE, description="跑腿费，虚拟积分，单笔不超过 50")]


class OwnerConsent(Payload):
    """主人点头的凭据（授权书）：哪位主人、对哪件事、同意了什么，并且带着主人的数字签名。

    涉及花钱和见面的消息必须带。被签名的原文（signingInput）是一段 JSON，写明待办编号、互助单、
    决定、金额、约定指纹和时间；任何人拿公钥（jwk）都能离线验证，服务器事后改不了，也伪造不出。
    custody 如实说明私钥在谁手里：
    - device：在主人自己手机的浏览器里生成，不可导出，签名在手机上完成；
    - custodial：由本站代管并代签（没人登录的模拟主人，或主人的设备不支持本机签名）；
    - declared：外部豚豚自己声明、没有可验证的签名。
    """

    owner: str = Field(description="主人的编号")
    scope: list[Scope] = Field(min_length=1, description="确认了什么：花钱、见面")
    ask_id: int | None = Field(default=None, description="本站待办的编号")
    custody: Custody = "declared"
    signing_input: str = Field(default="", description="被签名的原文（JSON 字符串）")
    signature: str = Field(default="", description="ES256 签名，base64url（r||s 共 64 字节）")
    jwk: dict[str, str] | None = Field(default=None, description="验证签名用的公钥（P-256）")


class Offer(Payload):
    """发起方 → 候选人的豚豚：有一单想请你主人帮忙。开启一个新任务。"""

    type: Literal["errand.offer"] = "errand.offer"
    errand_id: str
    item: str = Field(min_length=1, max_length=60, description="要带什么")
    pickup: str = Field(description="去哪取")
    dropoff: str = Field(description="送到哪")
    deadline: Clock
    fee: Fee
    note: str = Field(default="", max_length=120)
    requester: str = Field(description="发起人的称呼（不含学号、电话等任何隐私）")
    consent: OwnerConsent = Field(description="发起方主人已确认愿意为这单冻结跑腿费")

    @field_validator("item", "note", "requester")
    @classmethod
    def _no_contact(cls, value: str) -> str:
        """互助单里不收联系方式和长串数字：这些字会原样显示给对方主人，不能被用来绕开平台私下联系。"""
        if any(word in value for word in CONTACT_WORDS) or re.search(r"[0-9]{5,}", value):
            raise ValueError("不能包含联系方式（微信、电话、学号等）或 5 位以上的数字")
        return value


class Terms(Payload):
    """一版约定。任何一项变了版本号就加一；双方确认的必须是同一个 hash。"""

    version: int = Field(ge=1)
    item: str
    pickup: str
    handoff: str = Field(description="交接地点")
    deadline: Clock
    fee: Fee
    hash: str = Field(
        default="",
        description="指纹：其余六个字段写成键按字母排序、没有空格的 UTF-8 JSON，取 SHA-256 前 16 位十六进制",
    )

    def sealed(self) -> Terms:
        """算出这一版约定的指纹。写法和授权书的签名原文一样：键按字母排序、没有空格的 UTF-8 JSON。"""
        body = self.model_dump(exclude={"hash"})
        text = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return self.model_copy(update={"hash": hashlib.sha256(text.encode()).hexdigest()[:16]})


class Decline(Payload):
    """候选人的豚豚 → 发起方：不接。任务结束（REJECTED）。"""

    type: Literal["errand.decline"] = "errand.decline"
    reason: DeclineReason = Field(
        description="rule 主人预设的规则不允许；owner 主人说不接；timeout 主人没回；taken 这单已经有人接了"
    )
    detail: str = ""


class Asking(Payload):
    """候选人的豚豚 → 发起方：规则允许，正在问主人。任务进入 INPUT_REQUIRED。"""

    type: Literal["errand.asking"] = "errand.asking"


class Accept(Payload):
    """候选人的豚豚 → 发起方：主人愿意接，这是我方提出的约定（可能还了价）。等发起方确认。"""

    type: Literal["errand.accept"] = "errand.accept"
    terms: Terms
    consent: OwnerConsent = Field(description="接单方主人已确认愿意去交接点见面")


class Confirm(Payload):
    """发起方 → 接单方：我主人确认了这一版约定。hash 对不上会被拒绝。"""

    type: Literal["errand.confirm"] = "errand.confirm"
    terms_version: int
    terms_hash: str
    consent: OwnerConsent = Field(description="发起方主人已确认这一版的价格和见面安排")


class Progress(Payload):
    """接单方 → 发起方：进度。"""

    type: Literal["errand.progress"] = "errand.progress"
    stage: Stage


class Receipt(Payload):
    """发起方 → 接单方：东西收到了。担保的跑腿费放款，任务完成（COMPLETED）。"""

    type: Literal["errand.receipt"] = "errand.receipt"
    terms_hash: str
    consent: OwnerConsent = Field(description="发起方主人确认收货并同意放款")


class Rating(Payload):
    """任一方 → 对方：互评。任务完成后发。"""

    type: Literal["errand.rating"] = "errand.rating"
    stars: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=100)


AnyPayload = Annotated[
    Offer | Decline | Asking | Accept | Confirm | Progress | Receipt | Rating, Field(discriminator="type")
]
PAYLOAD: TypeAdapter[AnyPayload] = TypeAdapter(AnyPayload)
