"""“互助单”扩展：豚豚之间为了带饭、取快递这类事互相发的结构化内容。

A2A 只规定信封（Message、Task），信里装什么由扩展定。每条消息有两个 Part：
一段给人看的话（text），和一份给程序看的载荷（data，就是下面这些结构，用 type 区分）。
钱、时间、地点只认 data 里的数字；text 是大模型按性格写的，改不了任何约定。

协议文档和 JSON Schema 由这个文件生成（scripts 见 orders/11-errand/tools/gen_protocol.py）。
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator
from pydantic.alias_generators import to_camel

from order11 import hygiene

# 扩展的标识。带版本号：以后有不兼容的改动就换成 v2，老的豚豚不会被悄悄改坏。
# 文档由本站自己提供：{本站地址}/protocol/errand/v1
EXTENSION_URI = "urn:tuntun:a2a:errand:v1"
ERROR_DOMAIN = "errand.tuntun"  # 这个扩展自己的错误（授权书无效、约定对不上）用这个域，不占 A2A 的
MAX_FEE = 50  # 单笔上限（虚拟积分）：跑腿费和代垫的东西钱加起来不超过它
MANDATE_TYPE = "tuntun.errand.mandate"


Scope = Literal["spend", "meet"]  # 主人点头的两件事：花钱、见面
# 签名的钥匙是谁的：
Custody = Literal[
    "device",  # 主人自己手机里的钥匙，不可导出
    "witnessed",  # 平台见证：这位主人在自己的会话里点了同意，但设备不支持本机签名，由平台的钥匙记下这件事
    "simulated",  # 没有真人认领的虚构同学，由“模拟主人”按他的规矩回答，平台的钥匙如实标注
    "external",  # 外部豚豚的主人，用它登记在本站的那把钥匙签的
    "declared",  # 外部豚豚自己声明、没有签名
]
MandateKind = Literal["offer", "accept", "confirm", "receipt"]  # 这份授权书是为哪一步签的
# 不接只有两种说法。对方为什么不接（规矩不允许、主人说不、主人没回）一律不说：
# 分开说等于告诉来问的人“你的出价离我主人的底线还差多少”，多问几次就能把底线试出来。
DeclineReason = Literal["unavailable", "taken"]
ERRAND_ID = r"^[A-Za-z0-9_-]{4,40}$"  # 互助单编号的写法：外部豚豚自己起，字母数字加横线下划线，4 到 40 位
AUTO_RELEASE_MINUTES = 30  # 送到后多久不确认也不提异议就自动放款。本站只认这个数，对方写短了不收
Stage = Literal["picked_up", "on_the_way", "delivered"]


class Payload(BaseModel):
    # strict：数字必须真的是数字，"4" 这样的字符串不收，免得两边对同一条消息理解不一样
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", strict=True)


Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="24 小时制，如 12:30")]
Fee = Annotated[int, Field(ge=1, le=MAX_FEE, description="跑腿费，虚拟积分，1 到 50")]
Goods = Annotated[
    int,
    Field(
        ge=0, le=MAX_FEE, description="代垫的东西钱上限（虚拟积分）。0 表示不用代垫；和跑腿费加起来不超过 50"
    ),
]
ITEM_MAX, NOTE_MAX, SAID_MAX = 60, 120, 300
CARD_FIELDS = (
    ("item", ""),
    ("pickup", ""),
    ("dropoff", ""),
    ("deadline", ""),
    ("fee", 0),
    ("goods", 0),
    ("note", ""),
)


class OwnerConsent(Payload):
    """主人点头的凭据（授权书）：哪位主人、对哪件事、同意了什么，并且带着主人的数字签名。

    涉及花钱和见面的消息必须带。被签名的原文（signingInput）是一段规范 JSON，字段固定：
    ``typ``、``v``、``owner``（谁签的）、``errandId``（哪一单）、``kind``（为哪一步签的：offer / accept /
    confirm / receipt）、``scope``、``amount``、``subject``（任务卡或约定的指纹）、``at``（签名时间，UTC）。
    一份授权书只能用在它写明的那一单、那一步，只能用一次，签出来超过五分钟就不收。
    custody 如实说明签名的钥匙是谁的，见 ``Custody``。平台的钥匙签的两种（witnessed、simulated）
    带 ``kid``，公钥在 ``/.well-known/jwks.json``。
    """

    owner: str = Field(description="主人的编号")
    scope: list[Scope] = Field(min_length=1, description="确认了什么：花钱、见面")
    ask_id: int | None = Field(default=None, description="本站待办的编号")
    custody: Custody = "declared"
    signing_input: str = Field(default="", description="被签名的原文（JSON 字符串）")
    signature: str = Field(default="", description="ES256 签名，base64url（r||s 共 64 字节）")
    jwk: dict[str, str] | None = Field(
        default=None, description="签名用的公钥（P-256）。它是不是这位主人的，要对照平台签过名的名片"
    )
    kid: str = Field(default="", description="平台钥匙签的授权书：是哪一把")


class Offer(Payload):
    """发起方 → 候选人的豚豚：有一单想请你主人帮忙。开启一个新任务。"""

    type: Literal["errand.offer"] = "errand.offer"
    errand_id: str = Field(
        pattern=ERRAND_ID, description="互助单编号。外部豚豚自己起，同一个编号就是同一张单"
    )
    item: str = Field(min_length=1, max_length=ITEM_MAX, description="要带什么")
    pickup: str = Field(description="去哪取")
    dropoff: str = Field(description="送到哪")
    deadline: Clock
    fee: Fee
    goods: Goods = 0
    note: str = Field(default="", max_length=NOTE_MAX)
    requester: str = Field(max_length=20, description="发起人的称呼。本站只认登记的名字，写别的会被拒绝")
    consent: OwnerConsent = Field(description="发起方主人已确认愿意为这单冻结积分")

    @field_validator("item", "note", "requester")
    @classmethod
    def _shown_to_people(cls, value: str) -> str:
        """这些字会原样显示给对方主人：不收联系方式和长串数字，见 ``hygiene``。"""
        found = hygiene.problem(value)
        if found:
            raise ValueError(found)
        return value


def card_fingerprint(errand_id: str, requester: str, card: dict[str, object]) -> str:
    """任务卡的指纹：发起方主人发单时签的就是它。算进了单号和发起人，换一张单、换一个人都对不上。"""
    body = {"errandId": errand_id, "requester": requester, **{k: card.get(k, d) for k, d in CARD_FIELDS}}
    return digest(body)


def digest(value: object) -> str:
    """规范 JSON（键按字母排序、没有空格、UTF-8）的 SHA-256，完整 64 位十六进制。"""
    text = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


class Terms(Payload):
    """一版约定：谁帮谁、带什么、在哪交接、几点前、多少钱。

    任何一项变了版本号就加一；双方确认的必须是同一个 hash。

    约定里写明了单号和双方，所以一份为它签的授权书挪不到别的单、别的人身上。
    ``auto_release_minutes`` 是双方都签了字的一条：送到之后发起方一直不确认也不提异议，到点自动放款。
    """

    version: int = Field(ge=1)
    errand_id: str
    requester: str = Field(description="发起方的编号")
    helper: str = Field(description="接单方的编号")
    item: str = Field(max_length=ITEM_MAX)
    pickup: str
    handoff: str = Field(description="交接地点。只能是“送达的楼 + 一楼大厅”，不到房间")
    deadline: Clock
    fee: Fee
    goods: Goods = 0
    auto_release_minutes: int = Field(
        default=AUTO_RELEASE_MINUTES,
        ge=5,
        le=240,
        description=f"送到后多少分钟不确认也不提异议就自动放款。本站只认 {AUTO_RELEASE_MINUTES}，别的不采信",
    )
    hash: str = Field(
        default="",
        description="指纹：其余字段写成键按字母排序、没有空格的 UTF-8 JSON，取 SHA-256 的十六进制",
    )

    def sealed(self) -> Terms:
        """算出这一版约定的指纹。"""
        return self.model_copy(update={"hash": digest(self.model_dump(by_alias=True, exclude={"hash"}))})


class Decline(Payload):
    """候选人的豚豚 → 发起方：不接。任务结束（REJECTED）。"""

    type: Literal["errand.decline"] = "errand.decline"
    reason: DeclineReason = Field(
        description="unavailable 这位主人这次接不了（不说原因）；taken 这单已经有人接了，或者发起方撤回了"
    )


class Asking(Payload):
    """候选人的豚豚 → 发起方：收到了，正在看主人这边的情况。任务是 WORKING：这时发起方什么都不用做，等着就行。

    每一张单都会先回这一条，再过一会儿才有接或不接的结果：规矩挡下的和主人亲自回绝的，从外面看不出区别。
    """

    type: Literal["errand.asking"] = "errand.asking"


class Accept(Payload):
    """候选人的豚豚 → 发起方：主人愿意接，这是我方提出的约定（可能还了价）。

    任务进入 AUTH_REQUIRED：要往下走，需要发起方主人对这一版约定的授权书（errand.confirm）。
    """

    type: Literal["errand.accept"] = "errand.accept"
    terms: Terms
    consent: OwnerConsent = Field(description="接单方主人已确认愿意去交接点见面")


class Confirm(Payload):
    """发起方 → 接单方：我主人确认了这一版约定。hash 对不上会被拒绝。"""

    type: Literal["errand.confirm"] = "errand.confirm"
    terms_version: int
    terms_hash: str
    consent: OwnerConsent = Field(description="发起方主人已确认这一版的价格和见面安排")
    code: str = Field(
        default="", max_length=20, description="取件码一类只给接单人看的信息。成交这一刻才发，别人看不到"
    )


class Progress(Payload):
    """接单方 → 发起方：进度。送到时报实际垫了多少（不超过约定上限），任务进入 INPUT_REQUIRED 等确认收货。"""

    type: Literal["errand.progress"] = "errand.progress"
    stage: Stage
    spent: Goods = Field(default=0, description="实际代垫的东西钱，只在 delivered 时有意义")


class Receipt(Payload):
    """发起方 → 接单方：东西收到了。担保的跑腿费放款，任务完成（COMPLETED）。"""

    type: Literal["errand.receipt"] = "errand.receipt"
    terms_hash: str
    paid: int = Field(ge=1, le=MAX_FEE, description="这次放多少：跑腿费加接单方报的实际代垫")
    consent: OwnerConsent = Field(description="发起方主人确认收货并同意放款")


class Rating(Payload):
    """发起方 → 接单方：互评。成交的任务已经结束，不能再收消息，所以互评开一个新任务：

    消息不带 taskId，``contextId`` 填互助单编号，``referenceTaskIds`` 填成交的那个任务。新任务当场完成。
    """

    type: Literal["errand.rating"] = "errand.rating"
    stars: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=100)

    @field_validator("comment")
    @classmethod
    def _shown_to_people(cls, value: str) -> str:
        found = hygiene.problem(value)
        if found:
            raise ValueError(found)
        return value


class Dispute(Payload):
    """发起方 → 接单方：对方说送到了，但我主人有异议。积分继续冻结，这一单转人工处理，自动放款停止。"""

    type: Literal["errand.dispute"] = "errand.dispute"
    reason: Literal["not_received", "wrong_item", "other"]
    note: str = Field(default="", max_length=100, description="主人补的一句话，给对方和人工处理的人看")

    @field_validator("note")
    @classmethod
    def _shown_to_people(cls, value: str) -> str:
        found = hygiene.problem(value)
        if found:
            raise ValueError(found)
        return value


class Close(Payload):
    """发起方 → 任何一位被问到的豚豚：这张单我不找人了。全部没成交的询问撤回，冻结的积分退回发起方。

    两种发法：接着某个还没结束的任务发（带 taskId）；或者不带 taskId、``contextId`` 填互助单编号，
    发给这张单问过的任何一只豚豚（被问到的豚豚都回绝了、没有任务可接着说时用这种）。后一种会开一个新任务并当场完成。

    成交之后一般不能用它（要走确认收货或异议）。只有一种情况例外：过了约定时间 15 分钟对方还没报送达，
    这时发它等于“超时撤单”，积分全部退回，对方记一次没送到。
    """

    type: Literal["errand.close"] = "errand.close"


class Note(Payload):
    """成交之后，双方的主人互相捎一句话（“黄焖鸡卖完了，换成鸡排饭行吗”“我到楼下了”）。

    发起方 → 接单方：接着成交的那个任务发。接单方 → 发起方：作为任务的一条状态消息出现，任务状态不变。
    这句话是主人的原话，不经过大模型，也改不了任何约定：钱、时间、地点只认签过字的那一版。
    """

    type: Literal["errand.note"] = "errand.note"
    text: str = Field(min_length=1, max_length=80, description="主人的原话。不收联系方式和长串数字")

    @field_validator("text")
    @classmethod
    def _shown_to_people(cls, value: str) -> str:
        found = hygiene.problem(value)
        if found:
            raise ValueError(found)
        return value.strip()


AnyPayload = Annotated[
    Offer | Decline | Asking | Accept | Confirm | Progress | Receipt | Rating | Dispute | Close | Note,
    Field(discriminator="type"),
]
PAYLOAD: TypeAdapter[AnyPayload] = TypeAdapter(AnyPayload)
