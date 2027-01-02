import type { Provenance } from "@saig/ui";

export type Profile = {
  id: string;
  name: string;
  dorm: string;
  persona: string;
  bio: string;
  free_hours: number[];
  external: boolean;
  online: boolean;
  rating: number | null;
  done: number;
  /** 有真人认领了这位同学；没认领的由“模拟主人”回答 */
  claimed: boolean;
  /** 主人手机登记的公钥的编号；空表示没有本机钥匙 */
  key_id: string;
};

export type Me = Profile & { min_fee: number; max_walk: number; accepts: string[]; points: number };

export type Card = { item: string; pickup: string; dropoff: string; deadline: string; fee: number; goods: number; note: string };

/** 一版约定。待办里是下划线写法（如下），消息和回执里是小驼峰。 */
export type Terms = {
  version: number;
  errand_id: string;
  requester: string;
  helper: string;
  item: string;
  pickup: string;
  handoff: string;
  deadline: string;
  fee: number;
  goods: number;
  auto_release_minutes: number;
  hash: string;
};

export type Custody = "device" | "witnessed" | "simulated" | "external" | "declared";

/** 主人的授权书。字段名有两种写法：存在待办里的是下划线，消息里的是小驼峰。 */
export type Mandate = {
  owner: string;
  scope: string[];
  custody: Custody;
  signing_input?: string;
  signingInput?: string;
  signature: string;
  jwk?: JsonWebKey | null;
  kid?: string;
};

export type AskKind = "confirm_card" | "accept_offer" | "confirm_terms" | "confirm_delivery" | "rate";

export type Ask = {
  id: number;
  created_at: string;
  student_id: string;
  errand_id: string;
  task_id: string | null;
  kind: AskKind;
  scope: ("spend" | "meet")[];
  prompt: string;
  payload: {
    card?: Card;
    total?: number;
    offer?: Card & { requester?: string };
    requester?: string;
    detour?: number;
    terms?: Terms;
    helper?: string;
    extra?: number;
    spent?: number;
    disputed?: boolean;
    to?: string;
  };
  answer: { decision: string; mandate?: Mandate } | null;
  answered_by: string;
  /** 最晚什么时候要回（过了按“不同意”办）；确认收货这一条是自动放款的时刻 */
  expires_at: string | null;
  persona: string;
  provenance: Provenance | null;
};

export type WirePart = { text?: string; data?: Record<string, unknown> & { type?: string; consent?: Mandate } };

export type Message = {
  id: number;
  created_at: string;
  task_id: string;
  sender_id: string;
  receiver_id: string;
  kind: string;
  text: string;
  wire: { messageId: string; role: string; parts: WirePart[] };
  provenance: Provenance;
  persona: string;
};

export type Task = {
  id: string;
  agent_id: string;
  state: string;
  round: number;
  reasons: string[];
  terms: Terms | null;
  stage: string;
  /** 问到他的那一刻，替他拿主意的是谁：真人、模拟主人，还是外部豚豚 */
  owner_kind: "human" | "simulated" | "external" | "";
};

export type ErrandStatus = "awaiting_owner" | "dispatching" | "negotiating" | "in_progress" | "delivered" | "disputed" | "completed" | "failed" | "cancelled";

export type Receipt = {
  errandId: string;
  card: Card;
  terms: Record<string, unknown>;
  spent: number;
  paid: number;
  from: string;
  to: string;
  settledBy: string;
  settledAt: string;
  mandates: (Mandate & { in: string })[];
  /** 双方的认领和钥匙更换记录：验签时对的是“签名那一刻登记的是哪一把” */
  keyEvents?: Record<string, { at: string; what: string; keyId: string }[]>;
  signature?: { protected?: string; signature?: string };
};

export type Jwks = { keys: (JsonWebKey & { kid: string })[] };

export type Errand = {
  id: string;
  created_at: string;
  requester_id: string;
  raw_text: string;
  card: Card;
  guessed: string[];
  notes: string[];
  provenance: Provenance;
  status: ErrandStatus;
  round: number;
  frozen: number;
  helper_id: string | null;
  task_id: string | null;
  terms: Terms | null;
  closed_reason: string;
  due_at: string | null;
  delivered_at: string | null;
  spent: number;
  code: string;
  /** 异议的说明，只有成交的双方看得到 */
  dispute_note: string;
  /** 这张单是哪一张没成的单加价重发的 */
  retry_of: string;
};

export type ErrandDetail = Errand & {
  tasks: Task[];
  messages: Message[];
  asks: Ask[];
  receipt: Receipt | null;
  cancellable: boolean;
  /** 没人接的单：建议加到多少分再问一次；不适合重发时为 null */
  retry_fee: number | null;
  /** 对方在办、已经过了约定时间多少分钟 */
  overdue_minutes: number;
};

export type LedgerRow = { id: number; at: string; errand_id: string; kind: string; amount: number; escrow: number; balance: number; note: string };

export type Screened = { total: number; external: number; why: Record<string, number> };

export type Home = {
  me: Me;
  clock: string;
  demo_clock: boolean;
  /** 这台服务器开没开放“拨校园时间”（演示用） */
  clock_adjustable: boolean;
  /** 现在这个钟点，多数同学都不接单 */
  off_hours: boolean;
  /** 最近 24 小时，豚豚按我的规矩替我挡下了多少次询问 */
  screened: Screened;
  asks: Ask[];
  errands: ErrandDetail[];
  ledger: LedgerRow[];
};

export type Place = { name: string; x: number; y: number; kind: string };

export type World = {
  clock: string;
  demo_clock: boolean;
  walk_speed: number;
  round_size: number;
  max_rounds: number;
  reply_seconds: number;
  places: Place[];
  students: Profile[];
};

export type KeyEvent = { at: string; what: string; key_id: string };

/** 看板上的一张单：只有公开的几项，没有品名、原话和往来消息。 */
export type BoardErrand = {
  id: string;
  created_at: string;
  requester_id: string;
  helper_id: string | null;
  status: ErrandStatus;
  round: number;
  frozen: number;
  pickup: string;
  dropoff: string;
  deadline: string;
  fee: number;
};

export type Board = {
  errands: BoardErrand[];
  stats: {
    completed: number;
    failed: number;
    disputed: number;
    open: number;
    messages: number;
    points_in_wallets: number;
    points_frozen: number;
    points_minted: number;
    ledger_balanced: boolean;
    mandates: Partial<Record<Custody, number>>;
  };
};

/** 发起方看到的状态。 */
export const STATUS_TEXT: Record<ErrandStatus, string> = {
  awaiting_owner: "等你确认任务卡",
  dispatching: "豚豚正在问人",
  negotiating: "有人愿意接，等你确认约定",
  in_progress: "对方在办",
  delivered: "已送到，等你确认收货",
  disputed: "有异议，等人工处理",
  completed: "已完成",
  failed: "没办成，积分已退回",
  cancelled: "已撤回",
};

/** 被请去帮忙的人看到的状态；看板上也用它（不说“你”）。 */
export const STATUS_FOR_HELPER: Record<ErrandStatus, string> = {
  awaiting_owner: "对方还在确认",
  dispatching: "正在问人",
  negotiating: "等发起方确认约定",
  in_progress: "正在办",
  delivered: "已送到，等对方确认收货",
  disputed: "对方有异议，等人工处理",
  completed: "已完成",
  failed: "没办成",
  cancelled: "已撤回",
};

export const STATE_TEXT: Record<string, string> = {
  TASK_STATE_SUBMITTED: "已发出",
  TASK_STATE_WORKING: "在办",
  TASK_STATE_INPUT_REQUIRED: "等回复",
  TASK_STATE_AUTH_REQUIRED: "愿意接，等确认",
  TASK_STATE_COMPLETED: "完成",
  TASK_STATE_FAILED: "作废",
  TASK_STATE_CANCELED: "已撤回",
  TASK_STATE_REJECTED: "不接",
};

export const LEDGER_TEXT: Record<string, string> = {
  mint: "起始积分",
  freeze: "冻结",
  refund: "退回",
  income: "收到",
  paid: "放款给对方",
};
