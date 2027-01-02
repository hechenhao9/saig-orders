import { digest, jwsHeader, jwsVerify, keyId, verifyHere } from "./keys";
import type { Ask, Card, Jwks, Receipt, Terms } from "./types";

/**
 * 在浏览器里核对，不问服务器。两件事：
 * 1. 签名之前：服务器给的“要签的原文”，是不是就是屏幕上这件事（谁、哪一单、哪一步、多少钱、哪份内容）。
 *    对不上就不签。这样即使服务器想骗主人签别的东西，手机也不会签。
 * 2. 成交之后：拿事先存下的平台公钥验完成回执，和命令行工具 tools/verify_receipt.py 查的是同样几项。
 */

const CARD_FIELDS: [keyof Card, string | number][] = [
  ["item", ""],
  ["pickup", ""],
  ["dropoff", ""],
  ["deadline", ""],
  ["fee", 0],
  ["goods", 0],
  ["note", ""],
];

const KIND: Record<string, string> = {
  confirm_card: "offer",
  accept_offer: "accept",
  confirm_terms: "confirm",
  confirm_delivery: "receipt",
};

export const STEP_TEXT: Record<string, string> = {
  offer: "发起方主人同意发单并冻结积分",
  accept: "接单方主人同意接单并当面交接",
  confirm: "发起方主人确认这一版约定",
  receipt: "发起方主人确认收货并放款",
};

export const CUSTODY_TEXT: Record<string, string> = {
  device: "主人手机里的钥匙",
  external: "外部主人自己的钥匙",
  witnessed: "平台见证（真人点的，设备没有本机钥匙）",
  simulated: "模拟主人（平台的钥匙，如实标注）",
  declared: "对方声明，没有签名",
};

/** 任务卡的指纹：算进了单号和发起人，换一张单、换一个人都对不上。 */
export function cardFingerprint(errandId: string, requester: string, card: Card): Promise<string> {
  const body: Record<string, unknown> = { errandId, requester };
  for (const [key, fallback] of CARD_FIELDS) body[key] = card[key] ?? fallback;
  return digest(body);
}

const camel = (key: string) => key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase());

/** 约定在待办里是下划线写法，在消息和回执里是小驼峰。统一成小驼峰再算指纹。 */
export function wireTerms(terms: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(terms).map(([key, value]) => [camel(key), value]));
}

/** 一版约定的指纹是不是它自己写的那个。 */
export async function termsSealed(terms: Record<string, unknown>): Promise<boolean> {
  const { hash, ...body } = wireTerms(terms);
  return (await digest(body)) === hash;
}

export type Shown = {
  /** 屏幕上这一步要动用的积分 */
  amount: number;
  /** 屏幕上这张任务卡（确认发单时，可能是主人改过的） */
  card?: Card;
  requester?: string;
  terms?: Terms;
};

/** 签名之前：要签的原文和屏幕上的是不是同一件事。返回对不上的地方；空数组表示可以签。 */
export async function checkBeforeSigning(ask: Ask, signingInput: string, shown: Shown): Promise<string[]> {
  let signed: Record<string, unknown>;
  try {
    signed = JSON.parse(signingInput) as Record<string, unknown>;
  } catch {
    return ["要签的原文读不出来"];
  }
  const problems: string[] = [];
  if (signed.typ !== "tuntun.errand.mandate") problems.push("这不是一份互助单授权书");
  if (signed.owner !== ask.student_id) problems.push("签名的人不是我");
  if (signed.errandId !== ask.errand_id) problems.push("不是这一单");
  if (signed.kind !== KIND[ask.kind]) problems.push("不是这一步");
  if (signed.amount !== shown.amount) problems.push(`原文写的是 ${String(signed.amount)} 分，屏幕上是 ${shown.amount} 分`);
  const scope = Array.isArray(signed.scope) ? [...(signed.scope as string[])].sort().join() : "";
  if (scope !== [...ask.scope].sort().join()) problems.push("同意的范围（花钱、见面）对不上");
  const at = Date.parse(String(signed.at));
  if (!Number.isFinite(at) || Math.abs(Date.now() - at) > 5 * 60_000) problems.push("原文上的时间不是现在");
  if (ask.kind === "confirm_card" && shown.card && shown.requester) {
    if (signed.subject !== (await cardFingerprint(ask.errand_id, shown.requester, shown.card))) problems.push("原文里的任务卡和屏幕上的不一样");
  } else if (shown.terms) {
    if (!(await termsSealed(shown.terms))) problems.push("这一版约定的指纹和内容对不上");
    else if (signed.subject !== shown.terms.hash) problems.push("原文里的约定和屏幕上的不是同一版");
  }
  return problems;
}

export type Check = { ok: boolean; label: string };

const STEP_OF: Record<string, string> = {
  "errand.offer": "offer",
  "errand.accept": "accept",
  "errand.confirm": "confirm",
  "errand.receipt": "receipt",
};

/** 验完成回执。``jwks`` 必须是事先存下的平台公钥，不能是和回执一起拿到的。 */
export async function verifyReceipt(receipt: Receipt, jwks: Jwks): Promise<Check[]> {
  const platform = new Map(jwks.keys.map((key) => [key.kid, key]));
  const { signature, ...body } = receipt;
  const signer = platform.get(jwsHeader(signature ?? {}).kid ?? "");
  const results: Check[] = [{ ok: !!signer && (await jwsVerify(signer, body, signature ?? {})), label: "回执由平台签名，内容没被改过" }];

  const { hash: claimed, ...terms } = receipt.terms as Record<string, unknown> & { hash: string };
  const fee = Number(terms.fee);
  const goods = Number(terms.goods);
  results.push({ ok: (await digest(terms)) === claimed, label: "约定的指纹和内容一致" });
  results.push({
    ok: terms.errandId === receipt.errandId && terms.requester === receipt.from && terms.helper === receipt.to,
    label: "约定写的就是这一单、这两个人",
  });
  results.push({ ok: receipt.paid === fee + receipt.spent, label: `实付 ${receipt.paid} 分 = 跑腿费 ${fee} + 实际代垫 ${receipt.spent}` });
  results.push({ ok: receipt.spent <= goods, label: `实际代垫 ${receipt.spent} 分没有超过约定的上限 ${goods} 分` });

  const cardPrint = await cardFingerprint(receipt.errandId, receipt.from, receipt.card);
  const expect: Record<string, { amount: number; subject: string; owner: string }> = {
    offer: { amount: receipt.card.fee + (receipt.card.goods ?? 0), subject: cardPrint, owner: receipt.from },
    accept: { amount: fee, subject: claimed, owner: receipt.to },
    confirm: { amount: fee + goods, subject: claimed, owner: receipt.from },
    receipt: { amount: receipt.paid, subject: claimed, owner: receipt.from },
  };
  const seen: string[] = [];
  for (const item of receipt.mandates) {
    const step = STEP_OF[item.in] ?? item.in;
    seen.push(step);
    const want = expect[step];
    const label = `${STEP_TEXT[step] ?? step}（${CUSTODY_TEXT[item.custody] ?? item.custody}）`;
    results.push({ ok: item.owner === want?.owner, label: `${label}：点头的是该点头的那位主人` });
    if (item.custody === "declared") {
      results.push({ ok: true, label: `${label}：没有签名可验，如实标注为对方声明` });
      continue;
    }
    const text = item.signingInput ?? item.signing_input ?? "";
    let key: JsonWebKey | null | undefined;
    if (item.custody === "witnessed" || item.custody === "simulated") {
      key = platform.get(item.kid ?? "");
      results.push({ ok: !!key, label: `${label}：用的是平台公布的钥匙` });
    } else {
      key = item.jwk;
      const registered = receipt.ownerKeys?.[item.owner];
      const id = key ? await keyId(key) : "";
      results.push({ ok: !!key && id === registered, label: `${label}：钥匙是登记在这位主人名下的那一把（${id.slice(0, 8)}）` });
    }
    results.push({ ok: !!key && (await verifyHere(key, text, item.signature)), label: `${label}：签名有效` });
    let signed: Record<string, unknown> = {};
    try {
      signed = JSON.parse(text) as Record<string, unknown>;
    } catch {
      // 读不出来就当全都对不上
    }
    const bound =
      signed.typ === "tuntun.errand.mandate" &&
      signed.owner === item.owner &&
      signed.errandId === receipt.errandId &&
      signed.kind === step &&
      signed.amount === want?.amount &&
      signed.subject === want?.subject;
    results.push({ ok: bound, label: `${label}：签的就是这一单、这一步、这个金额（${String(signed.amount)} 分）、这份内容` });
  }
  results.push({ ok: seen.slice(0, 3).join() === "offer,accept,confirm", label: "发单、接单、确认约定三次点头齐全，顺序对" });
  results.push({
    ok: true,
    label: seen.includes("receipt") ? "放款依据：发起方主人确认收货的授权书" : `放款依据不是主人当场确认：${receipt.settledBy}`,
  });
  return results;
}
