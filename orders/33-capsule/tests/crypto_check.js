// node tests/crypto_check.js -> JSON report; JS fallback must match Node's WebCrypto byte for byte
const SC = require("../frontend/sealcrypto.js");
const { webcrypto } = require("crypto");
(async () => {
  const r = {};
  r.sha_empty = SC.hex(SC.sha256(new Uint8Array(0))) === "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";
  r.sha_abc = SC.hex(SC.sha256(new TextEncoder().encode("abc"))) === "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
  const pw = new TextEncoder().encode("十年后见-2036"), salt = webcrypto.getRandomValues(new Uint8Array(16));
  const base = await webcrypto.subtle.importKey("raw", pw, "PBKDF2", false, ["deriveBits"]);
  const ref = new Uint8Array(await webcrypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 3000 }, base, 512));
  r.pbkdf2_match = SC.hex(SC.pbkdf2JS(pw, salt, 3000, 64)) === SC.hex(ref);
  let gcmOK = true;
  for (const n of [0, 1, 15, 16, 17, 100, 5000]) {
    const key = webcrypto.getRandomValues(new Uint8Array(32)), iv = webcrypto.getRandomValues(new Uint8Array(12));
    const pt = webcrypto.getRandomValues(new Uint8Array(n));
    const k = await webcrypto.subtle.importKey("raw", key, "AES-GCM", false, ["encrypt"]);
    const refc = new Uint8Array(await webcrypto.subtle.encrypt({ name: "AES-GCM", iv }, k, pt));
    const mine = SC.gcmEncryptJS(key, iv, pt);
    if (SC.hex(refc) !== SC.hex(mine)) gcmOK = false;
    if (SC.hex(SC.gcmDecryptJS(key, iv, refc)) !== SC.hex(pt)) gcmOK = false;
  }
  r.gcm_match = gcmOK;
  // full seal with WebCrypto, open with pure JS (phone over LAN http) and vice versa
  const letter = { body: "我在上班，挺忙的。你还在跑步吗？" };
  const box = await SC.seal(letter, "口令abc123", 2000);
  SC.forceJS = true;
  const opened = await SC.open(box, "口令abc123");
  r.cross_open = opened.data.body === letter.body;
  let wrong = false; try { await SC.open(box, "wrong-pass"); } catch (e) { wrong = true; }
  r.wrong_pass_rejected = wrong;
  const box2 = await SC.seal(letter, "口令abc123", 2000);
  SC.forceJS = false;
  r.cross_open_back = (await SC.open(box2, "口令abc123")).data.body === letter.body;
  const aW = await SC.authFor(box2, "口令abc123"); SC.forceJS = true; const aJ = await SC.authFor(box2, "口令abc123"); SC.forceJS = false;
  r.auth_same = aW === aJ && aW.length === 64;
  const t0 = Date.now(); SC.pbkdf2JS(pw, salt, SC.ITER, 64); r.js_pbkdf2_ms = Date.now() - t0;
  r.ct_has_no_plaintext = !Buffer.from(box.ct, "base64").toString("utf8").includes("上班");
  console.log(JSON.stringify(r));
})();
