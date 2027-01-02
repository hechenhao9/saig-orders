import { api, ApiError } from "@saig/ui";
import { devicePublicKey, signHere } from "./keys";
import type { Ask, ErrandDetail, Me } from "./types";

export type Answer = {
  decision: "approve" | "decline" | "counter";
  spend?: boolean;
  meet?: boolean;
  fee?: number;
  stars?: number;
  comment?: string;
  card?: ErrandDetail["card"];
};

/** 把这台设备登记为这位同学的“主人手机”。不支持本机签名的环境什么都不做。 */
export async function enroll(studentId: string): Promise<Me | null> {
  const jwk = await devicePublicKey(studentId);
  return jwk ? api.put<Me>(`api/students/${studentId}/key`, { jwk }) : null;
}

/**
 * 回答一条待办。同意花钱、见面时：先向服务器要授权书原文，在本机签名，再连同回答一起交回。
 * 服务器说签名对不上（比如这位同学刚在另一台设备上登记过），就重新登记本机钥匙再签一次。
 */
export async function answer(ask: Ask, body: Answer, retry = true): Promise<void> {
  let signed: { signing_input?: string; signature?: string } = {};
  if (body.decision !== "decline" && ask.kind !== "rate") {
    const { signing_input } = await api.post<{ signing_input: string }>(`api/asks/${ask.id}/challenge`, body);
    const signature = await signHere(ask.student_id, signing_input);
    if (signature) signed = { signing_input, signature };
  }
  try {
    await api.post(`api/asks/${ask.id}/answer`, { ...body, ...signed });
  } catch (err) {
    if (retry && err instanceof ApiError && err.status === 403) {
      await enroll(ask.student_id);
      return answer(ask, body, false);
    }
    throw err;
  }
}
