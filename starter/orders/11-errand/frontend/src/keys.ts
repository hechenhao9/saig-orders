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

/** 取这位同学在本机的公钥；没有就新生成一把。 */
export async function devicePublicKey(studentId: string): Promise<PublicJwk | null> {
  if (!canSignHere) return null;
  try {
    let pair = await load(studentId);
    if (!pair) {
      pair = await crypto.subtle.generateKey(ALG, false, ["sign", "verify"]); // false：私钥不可导出
      await save(studentId, pair);
    }
    const jwk = await crypto.subtle.exportKey("jwk", pair.publicKey);
    return { kty: jwk.kty!, crv: jwk.crv!, x: jwk.x!, y: jwk.y! };
  } catch {
    return null; // 隐私模式等环境不让用钥匙库：退回服务器代签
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
