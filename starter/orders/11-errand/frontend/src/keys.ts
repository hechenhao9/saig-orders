/**
 * 主人的钥匙：在这台设备的浏览器里生成，私钥不可导出，存在 IndexedDB。
 * 服务器只拿到公钥，所以它没法替主人“点头”：每次同意花钱、见面，都由这里签名。
 * 不支持的环境（非 https 的局域网地址、很旧的浏览器）没有本机钥匙，同意由平台见证并在页面上如实标注。
 */

const DB = "tuntun-keys";
const STORE = "keys";
const ALG = { name: "ECDSA", namedCurve: "P-256" } as const;
const HASH = { name: "ECDSA", hash: "SHA-256" } as const;

export const canSignHere = typeof crypto !== "undefined" && !!crypto.subtle && typeof indexedDB !== "undefined";

export type PublicJwk = { kty: string; crv: string; x: string; y: string };

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("打不开本机钥匙库"));
  });
}

async function load(studentId: string): Promise<CryptoKeyPair | undefined> {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const request = db.transaction(STORE).objectStore(STORE).get(studentId);
    request.onsuccess = () => resolve(request.result as CryptoKeyPair | undefined);
    request.onerror = () => reject(request.error ?? new Error("读不到本机钥匙"));
  });
}

async function save(studentId: string, pair: CryptoKeyPair | null): Promise<void> {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE, "readwrite");
    if (pair) tx.objectStore(STORE).put(pair, studentId);
    else tx.objectStore(STORE).delete(studentId);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error("存不了本机钥匙"));
  });
}

async function publicJwk(pair: CryptoKeyPair): Promise<PublicJwk> {
  const jwk = await crypto.subtle.exportKey("jwk", pair.publicKey);
  return { kty: jwk.kty!, crv: jwk.crv!, x: jwk.x!, y: jwk.y! };
}

/** 这台设备上这位同学的公钥。只看，不生成。 */
export async function knownPublicKey(studentId: string): Promise<PublicJwk | null> {
  if (!canSignHere) return null;
  try {
    const pair = await load(studentId);
    return pair ? await publicJwk(pair) : null;
  } catch {
    return null; // 隐私模式等环境不让用钥匙库
  }
}

/** 新生成一把钥匙（还没存）。私钥不可导出。 */
export async function newKeyPair(): Promise<{ pair: CryptoKeyPair; jwk: PublicJwk } | null> {
  if (!canSignHere) return null;
  try {
    const pair = await crypto.subtle.generateKey(ALG, false, ["sign", "verify"]);
    return { pair, jwk: await publicJwk(pair) };
  } catch {
    return null;
  }
}

export async function storeKeyPair(studentId: string, pair: CryptoKeyPair | null): Promise<void> {
  await save(studentId, pair);
}

export function b64url(bytes: ArrayBuffer | Uint8Array): string {
  let text = "";
  for (const byte of bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)) text += String.fromCharCode(byte);
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromB64url(text: string): Uint8Array<ArrayBuffer> {
  const raw = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

const utf8 = (text: string) => new TextEncoder().encode(text);

/** 用本机私钥给一段原文签名。没有本机钥匙返回 null。 */
export async function signHere(studentId: string, signingInput: string): Promise<string | null> {
  const pair = canSignHere ? await load(studentId).catch(() => undefined) : undefined;
  if (!pair) return null;
  return b64url(await crypto.subtle.sign(HASH, pair.privateKey, utf8(signingInput)));
}

/** 验证一个 ES256 签名，不经过服务器。 */
export async function verifyHere(jwk: JsonWebKey, signingInput: string, signature: string): Promise<boolean> {
  if (typeof crypto === "undefined" || !crypto.subtle) return false;
  try {
    const key = await crypto.subtle.importKey("jwk", { kty: jwk.kty, crv: jwk.crv, x: jwk.x, y: jwk.y, ext: true }, ALG, false, ["verify"]);
    return await crypto.subtle.verify(HASH, key, fromB64url(signature), utf8(signingInput));
  } catch {
    return false;
  }
}

/**
 * 规范 JSON：每一层的键都按字母排序、没有空格。签名原文、任务卡和约定的指纹、平台的签名都用这一种写法，
 * 和后端 mandate.canonical 逐字节一致（有测试拿后端生成的回执来对）。
 */
export function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const record = value as Record<string, unknown>;
    return `{${Object.keys(record)
      .sort()
      .map((key) => `${JSON.stringify(key)}:${canonical(record[key])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value);
}

export async function sha256(text: string): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", utf8(text)));
}

/** 指纹：规范 JSON 的 SHA-256，64 位十六进制。 */
export async function digest(value: unknown): Promise<string> {
  return Array.from(await sha256(canonical(value)), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** 一把公钥的编号：RFC 7638 的 JWK 指纹。页面上显示前 8 位，两个人当面对一下就知道是不是对方手机里那一把。 */
export async function keyId(jwk: JsonWebKey): Promise<string> {
  return b64url(await sha256(canonical({ crv: jwk.crv, kty: jwk.kty, x: jwk.x, y: jwk.y })));
}

/** 验证平台的分离式签名（JWS，RFC 7515 附录 F）。 */
export async function jwsVerify(jwk: JsonWebKey, payload: unknown, signature: { protected?: string; signature?: string }): Promise<boolean> {
  const input = `${signature.protected ?? ""}.${b64url(utf8(canonical(payload)))}`;
  return verifyHere(jwk, input, signature.signature ?? "");
}

export function jwsHeader(signature: { protected?: string }): Record<string, string> {
  try {
    return JSON.parse(new TextDecoder().decode(fromB64url(signature.protected ?? ""))) as Record<string, string>;
  } catch {
    return {};
  }
}
