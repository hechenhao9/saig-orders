import type { Provenance } from "@saig/ui";

/** 与后端 order00/schemas.py 的 TicketOut、AnswerOut 一一对应。 */
export type Urgency = "low" | "normal" | "high";
export type Status = "open" | "doing" | "done";

export type Ticket = {
  id: number;
  created_at: string;
  raw_text: string;
  title: string;
  category: string;
  urgency: Urgency;
  summary: string;
  steps: string[];
  status: Status;
  provenance: Provenance;
  has_photo: boolean;
};

export type Answer = {
  id: number;
  created_at: string;
  question: string;
  text: string;
  provenance: Provenance;
};

export const URGENCY_LABEL: Record<Urgency, string> = { low: "不急", normal: "一般", high: "紧急" };
export const STATUS_LABEL: Record<Status, string> = { open: "待处理", doing: "处理中", done: "已完成" };
