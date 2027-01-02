/**
 * 主人的钥匙：在这台设备的浏览器里生成，私钥不可导出，存在 IndexedDB。
 * 服务器只拿到公钥，所以它没法替主人“点头”：每次同意花钱、见面，都由这里签名。
 * 不支持的环境（非 https 的局域网地址、很旧的浏览器）返回 null，由服务器代签并在页面上如实标注。
 */

const DB = "tuntun-keys";
const STORE = "keys";
const ALG = { name: "ECDSA", namedCurve: "P-256" } as const;

export const canSignHere = typeof crypto !== "undefined" && !!crypto.subtle && typeof indexedDB !== "undefined";

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("打不开本机钥匙库"));
  });
}

async function load(studentId: string): Promise<CryptoKeyPair | undefined> {
  const db = await open();
  return new Promise((resolve, reject) => {
    const request = db.transaction(STORE).objectStore(STORE).get(studentId);
    request.onsuccess = () => resolve(request.result as CryptoKeyPair | undefined);
    request.onerror = () => reject(request.error ?? new Error("读不到本机钥匙"));
  });
}

async function save(studentId: string, pair: CryptoKeyPair): Promise<void> {
  const db = await open();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).put(pair, studentId);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error("存不了本机钥匙"));
  });
}

export type PublicJwk = { kty: string; crv: string; x: string; y: string };

async function publicJwk(pair: CryptoKeyPair): Promise<PublicJwk> {
  const jwk = await crypto.subtle.exportKey("jwk", pair.publicKey);
  return { kty: jwk.kty!, crv: jwk.crv!, x: jwk.x!, y: jwk.y! };
}

/** 取这位同学在本机的公钥；没有就新生成一把。 */
export async function devicePublicKey(studentId: string): Promise<PublicJwk | null> {
  if (!canSignHere) return null;
  try {
    let pair = await load(studentId);
    if (!pair) {
      pair = await crypto.subtle.generateKey(ALG, false, ["sign", "verify"]); // false：私钥不可导出
      await save(studentId, pair);
    }
    return await publicJwk(pair);
  } catch {
    return null; // 隐私模式等环境不让用钥匙库：退回服务器代签
  }
}

/** 这台设备上有没有这位同学的钥匙。只看，不生成。 */
async function knownPublicKey(studentId: string): Promise<PublicJwk | null> {
  if (!canSignHere) return null;
  try {
    const pair = await load(studentId);
    return pair ? await publicJwk(pair) : null;
  } catch {
    return null;
  }
}

function b64url(bytes: ArrayBuffer): string {
  let text = "";
  for (const byte of new Uint8Array(bytes)) text += String.fromCharCode(byte);
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromB64url(text: string): Uint8Array<ArrayBuffer> {
  const raw = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

const HASH = { name: "ECDSA", hash: "SHA-256" } as const;

/** 用本机私钥给一段原文签名。 */
export async function signHere(studentId: string, signingInput: string): Promise<string | null> {
  const pair = canSignHere ? await load(studentId).catch(() => undefined) : undefined;
  if (!pair) return null;
  return b64url(await crypto.subtle.sign(HASH, pair.privateKey, new TextEncoder().encode(signingInput)));
}

/** 在浏览器里验证一份授权书的签名，不经过服务器。 */
export async function verifyHere(jwk: JsonWebKey, signingInput: string, signature: string): Promise<boolean> {
  if (!canSignHere) return false;
  try {
    const key = await crypto.subtle.importKey("jwk", { ...jwk, ext: true }, ALG, false, ["verify"]);
    return await crypto.subtle.verify(HASH, key, fromB64url(signature), new TextEncoder().encode(signingInput));
  } catch {
    return false;
  }
}

/** 规范 JSON：键按字母排序、没有空格。授权书的签名原文、任务卡和约定的指纹都用这一种写法。 */
export function canonical(value: Record<string, unknown>): string {
  const sorted: Record<string, unknown> = {};
  for (const key of Object.keys(value).sort()) sorted[key] = value[key];
  return JSON.stringify(sorted);
}

async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** 任务卡或约定的指纹：规范 JSON 的 SHA-256 前 16 位。 */
export async function fingerprint(value: Record<string, unknown>): Promise<string> {
  return (await sha256Hex(canonical(value))).slice(0, 16);
}

/** 一把公钥的短指纹。两个人当面对一下这 8 位，就知道页面上的钥匙是不是对方手机里那一把。 */
export async function keyId(jwk: JsonWebKey): Promise<string> {
  return (await sha256Hex(`${jwk.x}.${jwk.y}`)).slice(0, 8);
}

export type MandateCheck = {
  /** true 全部对得上；false 有一项对不上；null 没有签名可验 */
  ok: boolean | null;
  /** 对不上时，是哪一项 */
  problem: string;
  keyId: string;
  /** 签名用的就是这台设备里的钥匙 */
  mine: boolean;
};

/**
 * 在浏览器里验证一份授权书，不问服务器。查四样：签名本身；签的人是不是这条消息的主人；
 * 签的金额是不是成交的金额；签的指纹是不是这张任务卡或这一版约定。
 */
export async function checkMandate(
  consent: {
    owner: string;
    custody: string;
    signingInput?: string;
    signature?: string;
    jwk?: JsonWebKey | null;
  },
  expect: { owner: string; fee: number; subject: string },
): Promise<MandateCheck> {
  const none = { problem: "", keyId: "", mine: false };
  if (consent.custody === "declared" || !consent.jwk || !consent.signature) return { ok: null, ...none };
  const id = await keyId(consent.jwk);
  const own = await knownPublicKey(expect.owner);
  const result = {
    keyId: id,
    mine: own !== null && own.x === consent.jwk.x && own.y === consent.jwk.y,
  };
  const input = consent.signingInput ?? "";
  if (!(await verifyHere(consent.jwk, input, consent.signature))) return { ok: false, problem: "签名无效", ...result };
  let signed: Record<string, unknown>;
  try {
    signed = JSON.parse(input) as Record<string, unknown>;
  } catch {
    return { ok: false, problem: "签名原文读不出来", ...result };
  }
  if (signed.owner !== expect.owner || consent.owner !== expect.owner) return { ok: false, problem: "签的人不是这条消息的主人", ...result };
  if (signed.fee !== expect.fee)
    return {
      ok: false,
      problem: `签的是 ${String(signed.fee)} 分，成交的是 ${expect.fee} 分`,
      ...result,
    };
  if (signed.subject !== expect.subject) return { ok: false, problem: "签的不是这张任务卡或这一版约定", ...result };
  return { ok: true, problem: "", ...result };
}
