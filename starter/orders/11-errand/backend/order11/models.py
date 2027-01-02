"""数据表。"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from saigkit.db import TYPE_ANNOTATIONS, utcnow


class Base(DeclarativeBase):
    """这道题自己的表都继承它。每题一个独立的基类，和别的题互不影响。"""

    type_annotation_map = TYPE_ANNOTATIONS


class Student(Base):
    """一位同学和他的豚豚。全部是虚构人物；外部接入的豚豚也在这张表里（external=True）。"""

    __tablename__ = "students"
    __table_args__ = (CheckConstraint("points >= 0", name="points_not_negative"),)

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    dorm: Mapped[str]
    persona: Mapped[str]  # 豚豚说话的性格，见 prompts.PERSONAS
    bio: Mapped[str]
    # 主人给豚豚预设的规则：豚豚先按这些筛，过了才来问主人
    free_hours: Mapped[list[int]] = mapped_column(JSON)  # 哪些整点有空
    min_fee: Mapped[int]  # 低于这个数不接
    max_walk: Mapped[int]  # 最多愿意走几分钟
    accepts: Mapped[list[str]] = mapped_column(JSON)  # 愿意帮的事：带饭、取快递、代买
    points: Mapped[int] = mapped_column(default=0)  # 虚拟积分。只能通过 Engine.move 变动，每一笔都有流水
    external: Mapped[bool] = mapped_column(default=False)
    # 外部豚豚调本站接口用的令牌，只存 SHA-256；原文只在登记那一刻给它看一次
    token_hash: Mapped[str | None] = mapped_column(default=None, unique=True)
    endpoint: Mapped[str] = mapped_column(default="")  # 外部豚豚自己的 A2A 地址；填了就可以被请去帮忙
    callback_token: Mapped[str] = mapped_column(default="")  # 本站去找它时出示的凭据，由它登记时给
    trusted_text: Mapped[bool] = mapped_column(
        default=False
    )  # 协议自检豚豚：它说的话不显示给任何人，不用过文字检查
    device_jwk: Mapped[dict[str, str] | None] = mapped_column(JSON, default=None)  # 主人手机登记的公钥
    # 认领：真人在某台设备上“当”了这位同学。存的是会话凭据的 SHA-256，原文只在那台设备上。
    # 没被认领的虚构同学由“模拟主人”回答；认领之后，只有拿着凭据的人能替他点头，系统一次也不代答。
    claim_hash: Mapped[str | None] = mapped_column(default=None, unique=True)
    # 恢复码的 SHA-256。认领时只给主人看一次：换了手机、清了浏览器，凭它马上回到自己的身份；
    # 有单在办的时候，没有它谁也接不了手。
    recovery_hash: Mapped[str | None] = mapped_column(default=None)


class KeyEvent(Base):
    """钥匙更换记录。谁在什么时候认领了哪位同学、登记或换了哪把钥匙，公开可查。"""

    __tablename__ = "key_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    # claimed 认领 / enrolled 登记钥匙 / rotated 换钥匙（旧钥匙签过字）/ removed 停用钥匙 /
    # released 交还 / lapsed 很久没动静被收回 / recovered 主人用恢复码在另一台设备上回来（旧钥匙作废）
    what: Mapped[str]
    key_id: Mapped[str] = mapped_column(default="")


class UsedMandate(Base):
    """用过的授权书。同一份原文第二次出现就拒收，所以一份授权书只能用一次。

    记的是被签名的原文的 SHA-256，不是签名：同一份原文可以有不止一个有效的 ECDSA 签名写法，按签名记会被绕过。
    """

    __tablename__ = "used_mandates"

    signature_hash: Mapped[str] = mapped_column(primary_key=True)  # 列名是早先留下的，存的是原文的指纹
    at: Mapped[datetime] = mapped_column(default=utcnow)
    errand_id: Mapped[str]
    kind: Mapped[str]


class Job(Base):
    """过一会儿要做的事（模拟主人想一会儿、待办超时、自动放款、给外部豚豚送消息……）。

    和业务改动写在同一个事务里，所以不会出现“单子变了但后面的事忘了排”；进程重启后从这张表接着做。
    """

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_at: Mapped[datetime] = mapped_column(index=True)  # 真实时间，不受演示时钟影响
    kind: Mapped[str]
    args: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    attempts: Mapped[int] = mapped_column(default=0)  # 做过几次没做成
    error: Mapped[str] = mapped_column(default="")  # 最近一次为什么没做成（只记异常的类型，不记参数）
    dead: Mapped[bool] = mapped_column(default=False)  # 重试够了还不行：留在表里等人看，不再自动做


class Setting(Base):
    """要跨重启记住的几个全站设置（目前只有演示时钟拨了多少）。"""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON)


class ErrandStatus(StrEnum):
    awaiting_owner = "awaiting_owner"  # 任务卡整理好了，等主人确认花钱和见面
    dispatching = "dispatching"  # 正在一轮一轮地问
    negotiating = "negotiating"  # 有人愿意接，等主人确认约定
    in_progress = "in_progress"  # 双方确认了同一版约定，对方在办
    delivered = "delivered"  # 对方说送到了，等主人确认收货（到点不提异议自动放款）
    disputed = "disputed"  # 主人对送达有异议：积分继续冻结，等人工处理
    completed = "completed"
    failed = "failed"  # 问了几轮没人接，积分已退回
    cancelled = "cancelled"

    @property
    def closed(self) -> bool:
        return self in (ErrandStatus.completed, ErrandStatus.failed, ErrandStatus.cancelled)


class Errand(Base):
    """一张互助单。"""

    __tablename__ = "errands"

    id: Mapped[str] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    requester_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    raw_text: Mapped[str]  # 主人的原话
    card: Mapped[dict[str, Any]] = mapped_column(JSON)  # 任务卡，见 schemas.Card
    guessed: Mapped[list[str]] = mapped_column(JSON, default=list)  # 主人没说、豚豚补上的字段
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)  # 整理时改动了什么，逐条写给主人看
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)  # 任务卡是哪个模型整理的
    status: Mapped[ErrandStatus] = mapped_column(default=ErrandStatus.awaiting_owner)
    round: Mapped[int] = mapped_column(default=0)
    frozen: Mapped[int] = mapped_column(default=0)  # 现在为这单冻结着多少积分
    helper_id: Mapped[str | None] = mapped_column(ForeignKey("students.id"), default=None)
    task_id: Mapped[str | None] = mapped_column(default=None)  # 成交的那个 A2A 任务
    terms: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)
    closed_reason: Mapped[str] = mapped_column(default="")
    # 截止时间，带日期（校园时间线上的一个时刻）。任务卡上的 12:30 指的是发单之后的下一个 12:30
    due_at: Mapped[datetime | None] = mapped_column(default=None)
    delivered_at: Mapped[datetime | None] = mapped_column(
        default=None
    )  # 对方报送达的真实时间，自动放款从这里算
    spent: Mapped[int] = mapped_column(default=0)  # 接单方实际代垫的东西钱
    code: Mapped[str] = mapped_column(default="")  # 取件码等只给接单人看的信息，成交后才发给对方
    dispute_note: Mapped[str] = mapped_column(default="")  # 主人提异议时写的一句话（给人工处理的人看）
    retry_of: Mapped[str] = mapped_column(default="")  # 这张单是哪一张没成的单加价重发的


class TaskRow(Base):
    """一个 A2A 任务：发起方的豚豚请某一只豚豚帮这一单。一张互助单会有好几个（每问一个人一个）。"""

    __tablename__ = "a2a_tasks"

    id: Mapped[str] = mapped_column(primary_key=True)
    # A2A 的 contextId。互助的任务填互助单编号；协议自检豚豚的任务不属于任何互助单，所以这里不设外键
    context_id: Mapped[str] = mapped_column(index=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("students.id"))  # 谁发起的
    agent_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)  # 请的是谁的豚豚
    state: Mapped[str]
    status_message_id: Mapped[int | None] = mapped_column(default=None)  # 当前状态附带的那条消息
    round: Mapped[int] = mapped_column(default=1)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)  # 为什么问这个人
    # 问到这位同学的那一刻，替他拿主意的是谁：human 有真人认领 / simulated 模拟主人 / external 外部豚豚。
    # 记的是当时，不随后来的认领变化。
    owner_kind: Mapped[str] = mapped_column(default="")
    # 这次询问是怎么了结的（只给本人和统计用，不给发起方）：rule 规矩挡下 / owner 主人说不 / timeout 主人没回
    verdict: Mapped[str] = mapped_column(default="")
    terms: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)  # 接单方提出的约定
    stage: Mapped[str] = mapped_column(default="")  # 取到了 / 在路上 / 送到了
    artifacts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # 请的是外部豚豚时：这个任务在对方服务器上的编号，以及我方已经送到对方手里的最后一条消息
    remote_id: Mapped[str] = mapped_column(default="")
    relayed: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)


class MessageRow(Base):
    """豚豚之间发过的每一条消息，原样保存。页面上“看原始消息”和协议文档里的样例都来自这里。"""

    __tablename__ = "a2a_messages"
    # 同一条消息重发给同一只豚豚不会记两次
    __table_args__ = (UniqueConstraint("sender_id", "receiver_id", "message_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    message_id: Mapped[str]
    task_id: Mapped[str] = mapped_column(ForeignKey("a2a_tasks.id"), index=True)
    context_id: Mapped[str] = mapped_column(index=True)
    sender_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    receiver_id: Mapped[str] = mapped_column(ForeignKey("students.id"))
    role: Mapped[str]
    kind: Mapped[str]  # 载荷的 type，如 errand.offer
    text: Mapped[str]  # 给人看的那句话
    # 等着润色的句子：对方填的文字换成了记号（见 engine.ITEM），大模型看到的是这一版；slots 是记号对应的原文
    template: Mapped[str] = mapped_column(default="")
    slots: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    wire: Mapped[dict[str, Any]] = mapped_column(JSON)  # 完整的 A2A Message
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)  # 那句话是谁写的
    persona: Mapped[str] = mapped_column(default="")  # 还没润色时：等着按哪种性格说；润色完清空


class AskKind(StrEnum):
    confirm_card = "confirm_card"  # 发起方主人：任务卡对不对，愿不愿意冻结积分、当面交接
    accept_offer = "accept_offer"  # 候选人主人：接不接（可以还价），愿不愿意去见面
    confirm_terms = "confirm_terms"  # 发起方主人：确认这一版价格和对象
    confirm_delivery = "confirm_delivery"  # 发起方主人：收到了，放款
    rate = "rate"


class Ask(Base):
    """豚豚拿不了主意、必须问主人的事。每一步花钱、见面都会在这里留下一条，带着是谁、什么时候点的。"""

    __tablename__ = "asks"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    student_id: Mapped[str] = mapped_column(ForeignKey("students.id"), index=True)
    errand_id: Mapped[str] = mapped_column(ForeignKey("errands.id"), index=True)
    task_id: Mapped[str | None] = mapped_column(default=None)
    kind: Mapped[AskKind]
    scope: Mapped[list[str]] = mapped_column(JSON, default=list)  # 这一步涉及：spend 花钱、meet 见面
    prompt: Mapped[str]  # 豚豚问主人的那句话
    template: Mapped[str] = mapped_column(default="")  # 同 MessageRow.template
    slots: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    persona: Mapped[str] = mapped_column(default="")  # 同 MessageRow.persona
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    answer: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)
    answered_at: Mapped[datetime | None] = mapped_column(default=None)
    answered_by: Mapped[str] = mapped_column(default="")  # human 真人点的；simulated 模拟主人；timeout 没人回
    # 真人主人最晚什么时候要回（真实时间）。过了按“不同意”办；确认收货这一条是自动放款的时刻。
    # 页面拿它显示倒计时
    expires_at: Mapped[datetime | None] = mapped_column(default=None)


class Ledger(Base):
    """积分流水。只增不改；每一笔记下变动后的余额，随时可以对账。"""

    __tablename__ = "ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(default=utcnow)
    errand_id: Mapped[str] = mapped_column(index=True)
    student_id: Mapped[str] = mapped_column(index=True)
    # mint 发放 / freeze 冻结 / refund 退回 / income 收到 / paid 付出（说明行，金额已在冻结时扣过）
    kind: Mapped[str]
    amount: Mapped[int]  # 这位同学的钱包变了多少：正数进账，负数出账
    escrow: Mapped[int] = mapped_column(default=0)  # 这一单的担保账户同时变了多少。钱包和担保一出一进
    balance: Mapped[int]
    note: Mapped[str] = mapped_column(default="")


class RatingRow(Base):
    __tablename__ = "ratings"
    __table_args__ = (UniqueConstraint("errand_id", "from_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    errand_id: Mapped[str] = mapped_column(index=True)
    from_id: Mapped[str]
    to_id: Mapped[str] = mapped_column(index=True)
    stars: Mapped[int]
    comment: Mapped[str] = mapped_column(default="")
