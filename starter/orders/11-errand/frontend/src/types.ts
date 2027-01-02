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
  signing: "device" | "custodial";
};

export type Me = Profile & { min_fee: number; max_walk: number; accepts: string[]; points: number };

export type Card = { item: string; pickup: string; dropoff: string; deadline: string; fee: number; note: string };

export type Terms = {
  version: number;
  item: string;
  pickup: string;
  handoff: string;
  deadline: string;
  fee: number;
  hash: string;
};

/** 主人的授权书。字段名有两种写法：存在待办里的是下划线，消息里的是小驼峰。 */
export type Mandate = {
  owner: string;
  scope: string[];
  custody: "device" | "custodial" | "declared";
  signing_input?: string;
  signingInput?: string;
  signature: string;
  jwk: JsonWebKey | null;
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
  payload: { offer?: Card & { requester: string }; detour?: number; terms?: Terms; helper?: string; extra?: number; to?: string };
  answer: { decision: string; mandate?: Mandate } | null;
  answered_by: string;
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
};

export type ErrandStatus =
  | "awaiting_owner"
  | "dispatching"
  | "negotiating"
  | "in_progress"
  | "delivered"
  | "completed"
  | "failed"
  | "cancelled";

export type Errand = {
  id: string;
  created_at: string;
  requester_id: string;
  raw_text: string;
  card: Card;
  guessed: string[];
  provenance: Provenance;
  status: ErrandStatus;
  round: number;
  frozen: number;
  helper_id: string | null;
  task_id: string | null;
  terms: Terms | null;
  closed_reason: string;
};

export type ErrandDetail = Errand & { tasks: Task[]; messages: Message[]; asks: Ask[] };

export type LedgerRow = { id: number; at: string; errand_id: string; kind: string; amount: number; balance: number };

export type Home = { me: Me; clock: string; demo_clock: boolean; asks: Ask[]; errands: ErrandDetail[]; ledger: LedgerRow[] };

export type Place = { name: string; x: number; y: number; kind: string };

export type World = { clock: string; demo_clock: boolean; walk_speed: number; places: Place[]; students: Profile[] };

export type Board = {
  errands: Errand[];
  stats: {
    completed: number;
    failed: number;
    open: number;
    messages: number;
    points_in_wallets: number;
    points_frozen: number;
    points_minted: number;
    ledger_balanced: boolean;
    mandates: { device: number; custodial: number };
  };
};

export const STATUS_TEXT: Record<ErrandStatus, string> = {
  awaiting_owner: "等你确认任务卡",
  dispatching: "豚豚正在问人",
  negotiating: "有人愿意接，等确认约定",
  in_progress: "对方在办",
  delivered: "已送到，等确认收货",
  completed: "已完成",
  failed: "没办成，积分已退回",
  cancelled: "已撤回",
};

export const STATE_TEXT: Record<string, string> = {
  TASK_STATE_SUBMITTED: "已发出",
  TASK_STATE_WORKING: "在办",
  TASK_STATE_INPUT_REQUIRED: "等回复",
  TASK_STATE_COMPLETED: "完成",
  TASK_STATE_FAILED: "作废",
  TASK_STATE_CANCELED: "已撤回",
  TASK_STATE_REJECTED: "不接",
};
