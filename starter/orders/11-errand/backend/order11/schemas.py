"""接口的输入输出，以及要求大模型输出的结构。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from order11 import hygiene
from order11.errand import ITEM_MAX, MAX_FEE, NOTE_MAX, Clock
from order11.models import AskKind, ErrandStatus
from saigkit.llm import Provenance


class CardDraft(BaseModel):
    """大模型从主人的一句话里听出来的内容。没说的就是 null，由代码补默认值并标出来让主人核对。"""

    is_errand: bool = Field(description="这句话是不是想找人帮忙跑腿")
    item: str | None = Field(default=None, max_length=60, description="要带什么、取什么，尽量用主人的原话")
    pickup: str | None = Field(default=None, description="去哪取，只能是给出的地点之一")
    dropoff: str | None = Field(default=None, description="送到哪，只能是给出的地点之一")
    deadline: Clock | None = Field(default=None, description="最晚几点前，HH:MM")
    fee: int | None = Field(default=None, ge=0, description="愿意付的跑腿费（积分）")
    goods: int | None = Field(default=None, ge=0, description="东西本身的钱，主人说了要对方先垫才填")
    note: str = Field(default="", max_length=120, description="口味、忌口等补充要求")


class Card(BaseModel):
    """任务卡：豚豚发出去之前，主人看到并可以改的那一版。"""

    item: str = Field(min_length=1, max_length=ITEM_MAX)
    pickup: str
    dropoff: str
    deadline: Clock
    fee: int = Field(ge=1, le=MAX_FEE)
    goods: int = Field(default=0, ge=0, le=MAX_FEE)  # 请对方先垫的东西钱上限，送到后连跑腿费一起给
    note: str = Field(default="", max_length=NOTE_MAX)

    @field_validator("item", "note")
    @classmethod
    def _shown_to_people(cls, value: str) -> str:
        """任务卡会原样显示给被问到的同学：联系方式、长串数字、房间号在这里就拦下，不等发出去才报错。"""
        found = hygiene.problem(value)
        if found:
            raise ValueError(found)
        return value.strip()

    @model_validator(mode="after")
    def _within_cap(self) -> Card:
        if self.fee + self.goods > MAX_FEE:
            raise ValueError(f"跑腿费和代垫的东西钱加起来不能超过 {MAX_FEE} 分")
        return self


class Say(BaseModel):
    text: str = Field(min_length=2, max_length=300)


class AskAnswer(BaseModel):
    """主人对一件待办的回答。不同的待办用到不同的字段。"""

    decision: Literal["approve", "decline", "counter"]
    card: Card | None = None  # confirm_card：主人改过的任务卡
    spend: bool = False  # 主人亲手勾的“同意花这笔积分”
    meet: bool = False  # 主人亲手勾的“同意当面交接”
    fee: int | None = Field(default=None, ge=1, le=MAX_FEE)  # accept_offer 还价
    stars: int | None = Field(default=None, ge=1, le=5)
    comment: str = Field(default="", max_length=100)  # 评价的话；提异议时是补充的一句说明
    dispute: Literal["not_received", "wrong_item", "other"] | None = (
        None  # confirm_delivery 不同意时：异议的原因
    )
    signing_input: str = ""  # 手机上签过名的授权原文（从 /challenge 拿到的那段）
    signature: str = ""


class ProgressIn(BaseModel):
    stage: Literal["picked_up", "on_the_way", "delivered"]
    spent: int = Field(default=0, ge=0, le=MAX_FEE)  # 送到时：实际垫了多少


class Profile(BaseModel):
    """一位同学愿意公开的信息。别人的豚豚排候选人时只能看到这些。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    dorm: str
    persona: str
    bio: str
    free_hours: list[int]
    external: bool
    online: bool = False
    rating: float | None = None
    done: int = 0
    claimed: bool = False  # 有真人认领了这位同学；没认领的由“模拟主人”回答
    key_id: str = ""  # 主人手机登记的公钥的编号；空表示没有本机钥匙


class StudentOut(Profile):
    """主人自己看到的：多了给豚豚定的私下规矩和积分。"""

    min_fee: int
    max_walk: int
    accepts: list[str]
    points: int


class AskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    student_id: str
    errand_id: str
    task_id: str | None
    kind: AskKind
    scope: list[str]
    prompt: str
    payload: dict[str, Any]
    answer: dict[str, Any] | None
    answered_at: datetime | None
    answered_by: str
    expires_at: datetime | None = None  # 最晚什么时候要回；确认收货这一条是自动放款的时刻
    persona: str = ""  # 不为空：这句话还在等大模型润色
    provenance: Provenance | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    task_id: str
    sender_id: str
    receiver_id: str
    kind: str
    text: str
    wire: dict[str, Any]
    provenance: Provenance
    persona: str = ""  # 不为空：这句话还在等大模型润色


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str
    state: str
    round: int
    reasons: list[str]
    owner_kind: str = ""  # 问到他的那一刻：human 有真人认领 / simulated 模拟主人 / external 外部豚豚
    terms: dict[str, Any] | None
    stage: str


class ErrandOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    requester_id: str
    raw_text: str
    card: Card
    guessed: list[str]
    notes: list[str]
    provenance: Provenance
    status: ErrandStatus
    round: int
    frozen: int
    helper_id: str | None
    task_id: str | None
    terms: dict[str, Any] | None
    closed_reason: str
    due_at: datetime | None
    delivered_at: datetime | None
    spent: int
    code: str = ""  # 取件码：只有发起人和成交后的接单人看得到
    dispute_note: str = ""  # 异议的说明：只有成交的双方看得到
    retry_of: str = ""


class ErrandDetail(ErrandOut):
    tasks: list[TaskOut]
    messages: list[MessageOut]
    asks: list[AskOut]
    receipt: dict[str, Any] | None = None  # 完成回执（平台签过名）；只有成交的双方看得到
    cancellable: bool = False  # 发起方现在能不能撤单（成交前随时；成交后要对方超时没送到）
    retry_fee: int | None = None  # 没人接的单：建议加到多少分再问一次
    overdue_minutes: int = 0  # 对方在办、已经过了约定时间多少分钟


class LedgerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    errand_id: str
    kind: str
    amount: int
    escrow: int
    balance: int
    note: str


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=20, description="外部豚豚的主人怎么称呼（虚构即可）")
    dorm: str = Field(description="主人在哪栋宿舍，用于估算距离")
    endpoint: str = Field(
        default="",
        max_length=200,
        description="你自己的 A2A 地址（HTTP+JSON 绑定）；填了，本站的豚豚也可以来请你帮忙",
    )
    callback_token: str = Field(
        default="",
        max_length=200,
        description="本站去找你时放在 Authorization 里的凭据，由你自己定（和本站发给你的令牌不是一个）",
    )
    accepts: list[Literal["带饭", "取快递", "代买"]] = Field(
        default=["带饭", "取快递", "代买"], description="愿意帮的事（留了地址才有用）"
    )
    jwk: dict[str, str] | None = Field(
        default=None, description="你主人的 P-256 公钥；给了，你带来的授权书就能被验证"
    )

    @field_validator("name")
    @classmethod
    def _shown_to_people(cls, value: str) -> str:
        found = hygiene.problem(value)
        if found:
            raise ValueError(found)
        return value.strip()


class RegisterOut(BaseModel):
    agent: str
    token: str
    points: int
    a2a_url: str = Field(description="A2A 接口地址。请求时路径里带对方豚豚的编号作为 tenant")
    directory_url: str = Field(description="本站所有豚豚的名片列表")
