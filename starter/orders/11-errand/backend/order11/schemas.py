"""接口的输入输出，以及要求大模型输出的结构。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from order11.errand import MAX_FEE, Clock
from order11.models import AskKind, ErrandStatus
from saigkit.llm import Provenance


class CardDraft(BaseModel):
    """大模型从主人的一句话里听出来的内容。没说的就是 null，由代码补默认值并标出来让主人核对。"""

    is_errand: bool = Field(description="这句话是不是想找人帮忙跑腿")
    item: str | None = Field(default=None, max_length=60, description="要带什么、取什么，尽量用主人的原话")
    pickup: str | None = Field(default=None, description="去哪取，只能是给出的地点之一")
    dropoff: str | None = Field(default=None, description="送到哪，只能是给出的地点之一")
    deadline: Clock | None = Field(default=None, description="最晚几点前，HH:MM")
    fee: int | None = Field(default=None, ge=0, le=MAX_FEE, description="愿意付的跑腿费（积分）")
    note: str = Field(default="", max_length=120, description="口味、忌口等补充要求")


class Card(BaseModel):
    """任务卡：豚豚发出去之前，主人看到并可以改的那一版。"""

    item: str = Field(min_length=1, max_length=60)
    pickup: str
    dropoff: str
    deadline: Clock
    fee: int = Field(ge=1, le=MAX_FEE)
    note: str = Field(default="", max_length=120)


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
    comment: str = Field(default="", max_length=100)
    signing_input: str = ""  # 手机上签过名的授权原文（从 /challenge 拿到的那段）
    signature: str = ""


class ProgressIn(BaseModel):
    stage: Literal["picked_up", "on_the_way", "delivered"]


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
    signing: str = "custodial"  # device：这位主人的手机登记了公钥；custodial：由本站代签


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
    provenance: Provenance
    status: ErrandStatus
    round: int
    frozen: int
    helper_id: str | None
    task_id: str | None
    terms: dict[str, Any] | None
    closed_reason: str


class ErrandDetail(ErrandOut):
    tasks: list[TaskOut]
    messages: list[MessageOut]
    asks: list[AskOut]


class LedgerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    errand_id: str
    kind: str
    amount: int
    balance: int


class RegisterIn(BaseModel):
    name: str = Field(min_length=1, max_length=20, description="外部豚豚的主人怎么称呼（虚构即可）")
    dorm: str = Field(description="主人在哪栋宿舍，用于估算距离")
    endpoint: str = Field(
        default="",
        max_length=200,
        description="你自己的 A2A 地址（HTTP+JSON 绑定）；填了，本站的豚豚也可以来请你帮忙，"
        "请求会带上本站发给你的令牌",
    )
    accepts: list[Literal["带饭", "取快递", "代买"]] = Field(
        default=["带饭", "取快递", "代买"], description="愿意帮的事（留了地址才有用）"
    )
    jwk: dict[str, str] | None = Field(
        default=None, description="你主人的 P-256 公钥；给了，你带来的授权书就能被验证"
    )


class RegisterOut(BaseModel):
    agent: str
    token: str
    points: int
    a2a_url: str = Field(description="A2A 接口地址。请求时路径里带对方豚豚的编号作为 tenant")
    directory_url: str = Field(description="本站所有豚豚的名片列表")
