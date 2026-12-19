/* 时间胶囊加密：PBKDF2-SHA256 派生密钥 + AES-256-GCM。
 * 优先用浏览器 Web Crypto；手机通过局域网 http 打开时浏览器不提供 crypto.subtle，
 * 这时自动改用下面的纯 JS 实现（同一算法、同一格式，测试里两者逐字节比对）。
 * 明文只在浏览器里出现，服务器只收到密文。 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.SealCrypto = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
  const IV = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const W = new Uint32Array(64);

  function compress(st, w) {
    for (let i = 16; i < 64; i++) {
      const x = w[i - 15], y = w[i - 2];
      const s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
      const s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
    }
    let a = st[0], b = st[1], c = st[2], d = st[3], e = st[4], f = st[5], g = st[6], h = st[7];
    for (let i = 0; i < 64; i++) {
      const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
      const t1 = (h + S1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) | 0;
      const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
      const t2 = (S0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
      h = g; g = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
    }
    st[0] += a; st[1] += b; st[2] += c; st[3] += d; st[4] += e; st[5] += f; st[6] += g; st[7] += h;
  }

  // hash `msg` continuing from `state` that already absorbed `prefixLen` bytes (multiple of 64)
  function sha256From(state, msg, prefixLen) {
    const st = new Uint32Array(state);
    const total = prefixLen + msg.length;
    const padLen = ((msg.length + 9 + 63) >> 6) << 6;
    const buf = new Uint8Array(padLen);
    buf.set(msg); buf[msg.length] = 0x80;
    const bits = total * 8;
    buf[padLen - 4] = (bits >>> 24) & 255; buf[padLen - 3] = (bits >>> 16) & 255;
    buf[padLen - 2] = (bits >>> 8) & 255; buf[padLen - 1] = bits & 255;
    buf[padLen - 5] = Math.floor(bits / 4294967296) & 255;
    for (let off = 0; off < padLen; off += 64) {
      for (let i = 0; i < 16; i++) {
        const j = off + i * 4;
        W[i] = (buf[j] << 24) | (buf[j + 1] << 16) | (buf[j + 2] << 8) | buf[j + 3];
      }
      compress(st, W);
    }
    return st;
  }
  function wordsToBytes(st) {
    const out = new Uint8Array(st.length * 4);
    for (let i = 0; i < st.length; i++) {
      out[i * 4] = st[i] >>> 24; out[i * 4 + 1] = (st[i] >>> 16) & 255; out[i * 4 + 2] = (st[i] >>> 8) & 255; out[i * 4 + 3] = st[i] & 255;
    }
    return out;
  }
  function sha256(msg) { return wordsToBytes(sha256From(IV, msg, 0)); }

  function hmacPrep(key) {
    if (key.length > 64) key = sha256(key);
    const k = new Uint8Array(64); k.set(key);
    const pad = (x) => {
      const st = new Uint32Array(IV);
      for (let i = 0; i < 16; i++) {
        W[i] = ((k[i * 4] ^ x) << 24) | ((k[i * 4 + 1] ^ x) << 16) | ((k[i * 4 + 2] ^ x) << 8) | (k[i * 4 + 3] ^ x);
      }
      compress(st, W);
      return st;
    };
    return { inner: pad(0x36), outer: pad(0x5c) };
  }
  function hmac(prep, msg) {
    const ih = wordsToBytes(sha256From(prep.inner, msg, 64));
    return wordsToBytes(sha256From(prep.outer, ih, 64));
  }

  function pbkdf2JS(password, salt, iterations, dkLen) {
    const prep = hmacPrep(password);
    const out = new Uint8Array(dkLen);
    const blocks = Math.ceil(dkLen / 32);
    const w = new Uint32Array(64);
    for (let bi = 1; bi <= blocks; bi++) {
      const s = new Uint8Array(salt.length + 4); s.set(salt);
      s[salt.length] = bi >>> 24; s[salt.length + 1] = (bi >>> 16) & 255; s[salt.length + 2] = (bi >>> 8) & 255; s[salt.length + 3] = bi & 255;
      const u1 = hmac(prep, s);
      const T = new Uint32Array(8), U = new Uint32Array(8);
      for (let i = 0; i < 8; i++) { U[i] = (u1[i * 4] << 24) | (u1[i * 4 + 1] << 16) | (u1[i * 4 + 2] << 8) | u1[i * 4 + 3]; T[i] = U[i]; }
      const st = new Uint32Array(8);
      for (let it = 1; it < iterations; it++) {
        // inner: one block = U (32 bytes) + 0x80 pad + length (64+32)*8 = 768 bits
        st.set(prep.inner);
        for (let i = 0; i < 8; i++) w[i] = U[i];
        w[8] = 0x80000000; for (let i = 9; i < 15; i++) w[i] = 0; w[15] = 768;
        compress(st, w);
        for (let i = 0; i < 8; i++) U[i] = st[i];
        st.set(prep.outer);
        for (let i = 0; i < 8; i++) w[i] = U[i];
        w[8] = 0x80000000; for (let i = 9; i < 15; i++) w[i] = 0; w[15] = 768;
        compress(st, w);
        for (let i = 0; i < 8; i++) { U[i] = st[i]; T[i] ^= st[i]; }
      }
      const tb = wordsToBytes(T);
      out.set(tb.subarray(0, Math.min(32, dkLen - (bi - 1) * 32)), (bi - 1) * 32);
    }
    return out;
  }

  // ---------- AES-256 (encrypt direction only; GCM never needs decrypt) ----------
  const SBOX = new Uint8Array(256);
  (function () {
    let p = 1, q = 1;
    do {
      p = p ^ ((p << 1) & 0xff) ^ (p & 0x80 ? 0x1b : 0);
      q ^= q << 1; q ^= q << 2; q ^= q << 4; q &= 0xff; if (q & 0x80) q ^= 0x09;
      const x = q ^ ((q << 1 | q >>> 7) & 0xff) ^ ((q << 2 | q >>> 6) & 0xff) ^ ((q << 3 | q >>> 5) & 0xff) ^ ((q << 4 | q >>> 4) & 0xff);
      SBOX[p] = (x ^ 0x63) & 0xff;
    } while (p !== 1);
    SBOX[0] = 0x63;
  })();
  const xt = (a) => ((a << 1) ^ (a & 0x80 ? 0x1b : 0)) & 0xff;

  function expandKey(key) {
    const nk = 8, nr = 14, w = new Uint8Array(16 * (nr + 1));
    w.set(key);
    let rcon = 1;
    for (let i = nk; i < 4 * (nr + 1); i++) {
      let t = [w[(i - 1) * 4], w[(i - 1) * 4 + 1], w[(i - 1) * 4 + 2], w[(i - 1) * 4 + 3]];
      if (i % nk === 0) {
        t = [SBOX[t[1]] ^ rcon, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]];
        rcon = xt(rcon);
      } else if (i % nk === 4) {
        t = t.map((b) => SBOX[b]);
      }
      for (let j = 0; j < 4; j++) w[i * 4 + j] = w[(i - nk) * 4 + j] ^ t[j];
    }
    return w;
  }
  function encryptBlock(rk, inp) {
    const s = new Uint8Array(16);
    for (let i = 0; i < 16; i++) s[i] = inp[i] ^ rk[i];
    const t = new Uint8Array(16);
    for (let r = 1; r <= 14; r++) {
      for (let i = 0; i < 16; i++) s[i] = SBOX[s[i]];
      // shift rows (column-major state)
      for (let c = 0; c < 4; c++) for (let rr = 0; rr < 4; rr++) t[c * 4 + rr] = s[((c + rr) % 4) * 4 + rr];
      if (r !== 14) {
        for (let c = 0; c < 4; c++) {
          const a0 = t[c * 4], a1 = t[c * 4 + 1], a2 = t[c * 4 + 2], a3 = t[c * 4 + 3];
          const x = a0 ^ a1 ^ a2 ^ a3;
          s[c * 4] = a0 ^ x ^ xt(a0 ^ a1); s[c * 4 + 1] = a1 ^ x ^ xt(a1 ^ a2);
          s[c * 4 + 2] = a2 ^ x ^ xt(a2 ^ a3); s[c * 4 + 3] = a3 ^ x ^ xt(a3 ^ a0);
        }
      } else s.set(t);
      for (let i = 0; i < 16; i++) s[i] ^= rk[r * 16 + i];
    }
    return s;
  }

  function gmul(X, H) { // X,H: Uint32Array(4) big-endian words
    let z0 = 0, z1 = 0, z2 = 0, z3 = 0, v0 = H[0], v1 = H[1], v2 = H[2], v3 = H[3];
    for (let i = 0; i < 128; i++) {
      if ((X[i >>> 5] >>> (31 - (i & 31))) & 1) { z0 ^= v0; z1 ^= v1; z2 ^= v2; z3 ^= v3; }
      const lsb = v3 & 1;
      v3 = (v3 >>> 1) | (v2 << 31); v2 = (v2 >>> 1) | (v1 << 31); v1 = (v1 >>> 1) | (v0 << 31); v0 = v0 >>> 1;
      if (lsb) v0 ^= 0xe1000000;
    }
    X[0] = z0; X[1] = z1; X[2] = z2; X[3] = z3;
  }
  const toWords = (b, o) => new Uint32Array([0, 1, 2, 3].map((i) => (b[o + i * 4] << 24) | (b[o + i * 4 + 1] << 16) | (b[o + i * 4 + 2] << 8) | b[o + i * 4 + 3]));

  function ghash(Hw, data) {
    const X = new Uint32Array(4);
    const blocks = Math.ceil(data.length / 16);
    const blk = new Uint8Array(16);
    for (let b = 0; b < blocks; b++) {
      blk.fill(0); blk.set(data.subarray(b * 16, Math.min(data.length, b * 16 + 16)));
      const w = toWords(blk, 0);
      for (let i = 0; i < 4; i++) X[i] ^= w[i];
      gmul(X, Hw);
    }
    const bits = data.length * 8; // AAD is empty
    X[2] ^= Math.floor(bits / 4294967296); X[3] ^= bits >>> 0;
    gmul(X, Hw);
    return wordsToBytes(X);
  }
  function ctr(rk, j0, data) {
    const out = new Uint8Array(data.length);
    const cb = new Uint8Array(j0);
    let n = ((cb[12] << 24) | (cb[13] << 16) | (cb[14] << 8) | cb[15]) >>> 0;
    for (let off = 0; off < data.length; off += 16) {
      n = (n + 1) >>> 0;
      cb[12] = n >>> 24; cb[13] = (n >>> 16) & 255; cb[14] = (n >>> 8) & 255; cb[15] = n & 255;
      const ks = encryptBlock(rk, cb);
      for (let i = 0; i < 16 && off + i < data.length; i++) out[off + i] = data[off + i] ^ ks[i];
    }
    return out;
  }
  function gcmSetup(key, iv) {
    const rk = expandKey(key);
    const Hw = toWords(encryptBlock(rk, new Uint8Array(16)), 0);
    const j0 = new Uint8Array(16); j0.set(iv); j0[15] = 1;
    return { rk, Hw, j0 };
  }
  function gcmEncryptJS(key, iv, pt) {
    const { rk, Hw, j0 } = gcmSetup(key, iv);
    const ct = ctr(rk, j0, pt);
    const s = ghash(Hw, ct), ek = encryptBlock(rk, j0);
    const out = new Uint8Array(ct.length + 16);
    out.set(ct);
    for (let i = 0; i < 16; i++) out[ct.length + i] = s[i] ^ ek[i];
    return out;
  }
  function gcmDecryptJS(key, iv, data) {
    if (data.length < 16) throw new Error("密文太短");
    const ct = data.subarray(0, data.length - 16), tag = data.subarray(data.length - 16);
    const { rk, Hw, j0 } = gcmSetup(key, iv);
    const s = ghash(Hw, ct), ek = encryptBlock(rk, j0);
    let diff = 0;
    for (let i = 0; i < 16; i++) diff |= (s[i] ^ ek[i]) ^ tag[i];
    if (diff) throw new Error("口令不对，或内容被改动过");
    return ctr(rk, j0, ct);
  }

  // ---------- public API ----------
  const subtle = () => (typeof crypto !== "undefined" && crypto.subtle && !api.forceJS ? crypto.subtle : null);
  const enc = new TextEncoder(), dec = new TextDecoder();
  const hex = (b) => Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  const b64 = (b) => {
    if (typeof Buffer !== "undefined") return Buffer.from(b).toString("base64");
    let s = ""; for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const unb64 = (s) => {
    if (typeof Buffer !== "undefined") return new Uint8Array(Buffer.from(s, "base64"));
    const bin = atob(s), out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  };
  function random(n) { const b = new Uint8Array(n); crypto.getRandomValues(b); return b; }

  // 512 bits: first 256 = AES key, last 256 = owner token (server keeps only its SHA-256)
  async function deriveKeys(passphrase, salt, iterations) {
    const pw = enc.encode(passphrase.normalize("NFC"));
    let bits;
    const s = subtle();
    if (s) {
      const base = await s.importKey("raw", pw, "PBKDF2", false, ["deriveBits"]);
      bits = new Uint8Array(await s.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, base, 512));
    } else bits = pbkdf2JS(pw, salt, iterations, 64);
    return { aes: bits.slice(0, 32), auth: hex(bits.slice(32)), engine: s ? "webcrypto" : "js" };
  }
  async function aesEncrypt(key, iv, pt) {
    const s = subtle();
    if (s) {
      const k = await s.importKey("raw", key, "AES-GCM", false, ["encrypt"]);
      return new Uint8Array(await s.encrypt({ name: "AES-GCM", iv }, k, pt));
    }
    return gcmEncryptJS(key, iv, pt);
  }
  async function aesDecrypt(key, iv, data) {
    const s = subtle();
    if (s) {
      const k = await s.importKey("raw", key, "AES-GCM", false, ["decrypt"]);
      try { return new Uint8Array(await s.decrypt({ name: "AES-GCM", iv }, k, data)); }
      catch (e) { throw new Error("口令不对，或内容被改动过"); }
    }
    return gcmDecryptJS(key, iv, data);
  }
  const ITER = 200000;
  async function seal(obj, passphrase, iterations) {
    const iter = iterations || ITER;
    const salt = random(16), iv = random(12);
    const keys = await deriveKeys(passphrase, salt, iter);
    const ct = await aesEncrypt(keys.aes, iv, enc.encode(JSON.stringify(obj)));
    return { ct: b64(ct), iv: b64(iv), salt: b64(salt), iter, auth: keys.auth, engine: keys.engine };
  }
  async function open(box, passphrase) {
    const keys = await deriveKeys(passphrase, unb64(box.salt), box.iter);
    const pt = await aesDecrypt(keys.aes, unb64(box.iv), unb64(box.ct));
    return { data: JSON.parse(dec.decode(pt)), auth: keys.auth };
  }
  async function authFor(box, passphrase) {
    return (await deriveKeys(passphrase, unb64(box.salt), box.iter)).auth;
  }
  const api = { forceJS: false, ITER, sha256, pbkdf2JS, gcmEncryptJS, gcmDecryptJS, deriveKeys, aesEncrypt, aesDecrypt, seal, open, authFor, hex, b64, unb64, available: () => !!subtle() };
  return api;
});
