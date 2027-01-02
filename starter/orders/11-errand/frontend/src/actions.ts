import { canonical, keyId, knownPublicKey, newKeyPair, signHere, storeKeyPair } from "./keys";
import { release, type Phone } from "./session";
import type { Ask, Card, Me } from "./types";
import { checkBeforeSigning, type Shown } from "./verify";

export type Answer = {
  decision: "approve" | "decline" | "counter";
  spend?: boolean;
  meet?: boolean;
  fee?: number;
  stars?: number;
  comment?: string;
  card?: Card;
  dispute?: "not_received" | "wrong_item" | "other";
};

export type KeyState =
  | "device" // 这台手机里有钥匙，服务器登记的就是它
  | "none" // 这个环境做不了本机签名：同意由平台见证
  | "lost"; // 服务器登记着一把钥匙，但这台设备里没有：只能交还后重新认领

/**
 * 认领之后把这台设备的钥匙登记上去。已经登记过同一把就什么都不做。
 * 服务器不会接受没有旧钥匙签字的更换，所以这里也不会悄悄顶掉别人的钥匙。
 */
export async function enroll(phone: Phone, me: Me): Promise<KeyState> {
  const mine = await knownPublicKey(phone.studentId);
  if (me.key_id) return mine && (await keyId(mine)) === me.key_id ? "device" : "lost";
  const fresh = mine ? null : await newKeyPair();
  const jwk = mine ?? fresh?.jwk;
  if (!jwk) return "none";
  if (fresh) await storeKeyPair(phone.studentId, fresh.pair);
  await phone.put("api/me/key", { jwk });
  return "device";
}

/** 换一把钥匙：新钥匙在本机生成，换钥匙的声明用旧钥匙签字，服务器验过才换。 */
export async function rotateKey(phone: Phone): Promise<void> {
  const fresh = await newKeyPair();
  if (!fresh) throw new Error("这台设备做不了本机签名");
  const at = new Date().toISOString().slice(0, 19) + "Z";
  const text = canonical({ typ: "tuntun.key.rotate", student: phone.studentId, newKey: await keyId(fresh.jwk), at });
  const signature = await signHere(phone.studentId, text);
  if (!signature) throw new Error("这台设备里没有旧钥匙，换不了。只能交还这位同学后重新认领");
  await phone.put("api/me/key", { jwk: fresh.jwk, signing_input: text, signature });
  await storeKeyPair(phone.studentId, fresh.pair);
}

/** 交还身份。登记过本机钥匙的，交还声明要用这把钥匙签字：光有会话凭据的人（比如拿到你没锁屏的手机）交还不了。 */
export async function releaseSeat(phone: Phone, me: Me): Promise<void> {
  if (!me.key_id) return release(phone.studentId);
  const at = new Date().toISOString().slice(0, 19) + "Z";
  const text = canonical({ typ: "tuntun.seat.release", student: phone.studentId, at });
  const signature = await signHere(phone.studentId, text);
  if (!signature) throw new Error("这台设备里没有登记的那把钥匙，交还不了。用恢复码在原来的设备或新设备上接回这个身份");
  await release(phone.studentId, { signing_input: text, signature });
}

export class WontSign extends Error {
  constructor(readonly problems: string[]) {
    super(`没有签名：服务器给的授权原文和屏幕上的内容对不上（${problems.join("；")}）`);
    this.name = "WontSign";
  }
}

/**
 * 回答一条待办。要同意时：向服务器要授权原文，先在本机核对它说的就是屏幕上这件事，对得上才用本机钥匙签名，
 * 再连同回答一起交回。``shown`` 是屏幕上显示给主人的金额和内容。没有本机钥匙时不签，由平台见证。
 */
export async function answer(phone: Phone, ask: Ask, body: Answer, shown: Shown | null): Promise<void> {
  let signed: { signing_input?: string; signature?: string } = {};
  if (body.decision !== "decline" && ask.kind !== "rate" && (await knownPublicKey(phone.studentId))) {
    const { signing_input } = await phone.post<{ signing_input: string }>(`api/asks/${ask.id}/challenge`, body);
    if (shown) {
      const problems = await checkBeforeSigning(ask, signing_input, shown);
      if (problems.length > 0) throw new WontSign(problems);
    }
    const signature = await signHere(phone.studentId, signing_input);
    if (signature) signed = { signing_input, signature };
  }
  await phone.post(`api/asks/${ask.id}/answer`, { ...body, ...signed });
}
