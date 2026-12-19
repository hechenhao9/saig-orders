/* #33 主流程：聊天 → 成文（原话对照）→ 配图 → 本人确认并在浏览器里加密 → 写卡。
 * 本人确认之前，没有任何内容离开这个网页（例外只有一个：本人主动点「大模型润色」）。 */
"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const LIMIT = 180;

const S = {
  step: 1, qi: 0, answers: {}, follow: {}, awaitFollow: null, started: null, finishedAt: null,
  composed: null, segs: null, editing: false, cover: null, coverAuto: null, photo: null, capsule: null, info: null,
};
window.S = S; // for screenshots / debugging

// ---------------- header / info ----------------
fetch("/api/info").then((r) => r.json()).then((d) => {
  S.info = d;
  $("#engine").textContent = d.llm.enabled ? "大模型：" + d.llm.model : "离线引擎";
  if (d.llm.enabled) $("#b-polish").classList.remove("hide");
});

function setPriv(saved) {
  const p = $("#priv");
  p.textContent = saved ? "已加密封存 · 服务器只存密文" : "未保存 · 只在本页内存";
  p.classList.toggle("ok", !!saved);
}

// ---------------- steps ----------------
function go(step) {
  S.step = step;
  [1, 2, 3, 5].forEach((i) => $("#p" + i).classList.toggle("hide", i !== step));
  document.querySelectorAll(".steps li").forEach((li) => {
    const s = +li.dataset.s;
    li.classList.toggle("on", s === step);
    li.classList.toggle("done", s < step);
  });
  renderProg();
  window.scrollTo(0, 0);
}

// ---------------- timer ----------------
function startTimer() { if (!S.started) S.started = Date.now(); }
function elapsed() { return S.started ? ((S.finishedAt || Date.now()) - S.started) / 1000 : 0; }
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
function tick() {
  const e = elapsed(), left = LIMIT - e;
  const fg = $("#ringfg"), C = 2 * Math.PI * 52;
  fg.style.strokeDasharray = C;
  fg.style.strokeDashoffset = C * Math.min(1, e / LIMIT);
  fg.classList.toggle("late", left < 30);
  if (S.finishedAt) { $("#tleft").textContent = mmss(e); $("#tlabel").textContent = e <= LIMIT ? "用时，已在 3 分钟内完成" : "用时"; }
  else { $("#tleft").textContent = left >= 0 ? mmss(left) : "+" + mmss(-left); $("#tlabel").textContent = left >= 0 ? "剩余 · 3 分钟内完成" : "超时也没关系，慢慢来"; }
  if (!S.finishedAt) setTimeout(tick, 250);
}
function renderProg() {
  const items = [
    ["聊 5 个小问题", S.qi >= Composer.QUESTIONS.length ? "done" : S.step === 1 ? "now" : ""],
    ["排成一封信", S.composed ? "done" : ""],
    ["配一张图", S.step > 3 || S.capsule ? "done" : S.step === 3 ? "now" : ""],
    ["本人确认 · 加密封存", S.capsule ? "done" : ""],
    ["写进 NFC 卡", S.step === 5 ? "now" : ""],
  ];
  $("#prog").innerHTML = items.map(([t, c]) => `<li class="${c}">${t}</li>`).join("");
  if (S.step === 1) $("#prog").children[0].textContent = `聊 5 个小问题（${Math.min(S.qi + (S.awaitFollow ? 1 : 0), 5)}/5）`;
}

// ---------------- chat ----------------
const ACK = ["好，记下了。", "嗯，收到。", "记下了，谢谢你说这些。", "好，就剩一个了。", "好的。"];
function bubble(who, html) {
  const d = document.createElement("div");
  d.className = "msg " + who;
  d.innerHTML = (who === "bot" ? '<span class="av" aria-hidden="true">印</span>' : "") + `<div class="b">${html}</div>`;
  $("#chat").appendChild(d);
  $("#chat").scrollTop = $("#chat").scrollHeight;
}
function showChips(list, withSkip) {
  $("#chips").innerHTML = list.map((c) => `<button type="button" class="chip">${esc(c)}</button>`).join("") +
    (withSkip ? '<button type="button" class="chip skip">跳过</button>' : "");
}
function askNext() {
  renderProg();
  const qs = Composer.QUESTIONS;
  if (S.qi >= qs.length) {
    $("#chips").innerHTML = "";
    $("#askform").classList.add("hide");
    bubble("bot", "好了！我只用你自己的话，把它们排成了一封信。看看哪里想改？");
    setTimeout(() => { doCompose(); go(2); }, 900);
    return;
  }
  const q = qs[S.qi];
  bubble("bot", `<small>${S.qi + 1}/5</small> ${esc(q.ask)}`);
  showChips(q.chips, true);
  $("#ans").placeholder = q.ph;
  $("#ans").focus();
}
function submitAnswer(text, skipped) {
  startTimer();
  const q = Composer.QUESTIONS[S.qi];
  if (S.awaitFollow) {
    bubble("me", skipped ? "<i>跳过</i>" : esc(text));
    if (!skipped) S.follow[q.key] = text;
    S.awaitFollow = null; S.qi++;
    bubble("bot", ACK[Math.min(S.qi - 1, 4)]);
    return askNext();
  }
  bubble("me", skipped ? "<i>跳过</i>" : esc(text));
  S.answers[q.key] = skipped ? "" : text;
  if (!skipped && Composer.countContent(text) < 4) {
    S.awaitFollow = q.key;
    bubble("bot", esc(q.follow) + " <small>（不想说就点跳过）</small>");
    showChips([], true);
    renderProg();
    return;
  }
  S.qi++;
  bubble("bot", ACK[Math.min(S.qi - 1, 4)]);
  askNext();
}
$("#askform").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = $("#ans").value.trim();
  if (!t) return;
  $("#ans").value = "";
  submitAnswer(t, false);
});
$("#ans").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#askform").requestSubmit(); } });
$("#ans").addEventListener("input", startTimer);
$("#chips").addEventListener("click", (e) => {
  const b = e.target.closest(".chip");
  if (!b) return;
  if (b.classList.contains("skip")) submitAnswer("", true);
  else submitAnswer(b.textContent, false);
});

// voice (Web Speech API, zh-CN) — opt-in, because the browser may send audio to its vendor's recogniser
let rec = null, micOK = false;
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!SR) { $("#mic").disabled = true; $("#mic").title = "此浏览器不支持语音输入，可用输入法自带的语音键"; }
$("#mic").addEventListener("click", () => {
  if (!SR) return;
  if (!micOK) {
    $("#micnote").innerHTML = '语音识别由浏览器提供（例如 Chrome 会把声音交给它的识别服务）。介意的话请打字或用输入法语音。 <button type="button" id="micgo">知道了，用语音</button>';
    $("#micgo").onclick = () => { micOK = true; $("#micnote").textContent = ""; $("#mic").click(); };
    return;
  }
  if (rec) { rec.stop(); return; }
  startTimer();
  rec = new SR(); rec.lang = "zh-CN"; rec.interimResults = true; rec.continuous = false;
  const base = $("#ans").value;
  rec.onresult = (ev) => { let t = ""; for (const r of ev.results) t += r[0].transcript; $("#ans").value = base + t; };
  rec.onend = () => { rec = null; $("#mic").classList.remove("rec"); };
  rec.onerror = () => { $("#micnote").textContent = "没听清，或没有麦克风权限，可以直接打字。"; };
  $("#mic").classList.add("rec");
  rec.start();
});

// ---------------- letter ----------------
function doCompose() {
  S.composed = Composer.compose(S.answers, S.follow);
  S.segs = S.composed.segs;
  S.editing = false;
  const txt = Object.values(S.answers).concat(Object.values(S.follow)).join(" ");
  S.coverAuto = Cover.pick(txt, new Date().getMonth());
  if (!S.cover) S.cover = Object.assign({}, S.coverAuto);
  renderLetter();
}
function segHTML(segs, interactive) {
  return segs.map((s) => {
    if (s.src === "br") return "</p><p>";
    const cls = "s-" + s.src;
    const tip = s.src === "glue" ? "衔接词，不是你的原话" : s.src === "adj" ? "原话是「" + s.orig + "」，改成对十年后的你说" : s.src === "edit" ? "你后来改的" : s.src === "llm" ? "大模型调整" : "";
    return `<span class="${cls}"${s.sec && interactive ? ` data-sec="${s.sec}"` : ""}${tip ? ` title="${tip}"` : ""}>${esc(s.t)}</span>`;
  }).join("");
}
function bodyText() { return S.segs.map((s) => s.t).join(""); }
function renderLetter() {
  const c = S.composed;
  const st = Composer.stats(S.segs);
  const pct = st.totalChars ? (st.retention * 100).toFixed(1) : "0";
  $("#retv").textContent = pct + "%";
  $("#retbox").classList.toggle("low", st.retention < 0.85);
  $("#retbox").title = `你的字 ${st.userChars} / 全部 ${st.totalChars}（衔接 ${st.glueChars}，人称 ${st.adjChars}${st.otherChars ? "，大模型 " + st.otherChars : ""}）`;
  const extra = st.retention < 0.85 && st.totalChars ? '<div class="note">回答很短时，衔接词占比会变高。可以「自己改改」多写一句，保留率会上升。</div>' : "";
  const coverHTML = S.cover ? `<div class="paper-art">${S.photo ? `<img src="${S.photo}" alt="你的照片（只在本机）">` : Cover.svg(S.cover, { uid: "paper" })}</div>` : "";
  const body = S.editing
    ? `<label class="vh" for="edit">修改正文</label><textarea id="edit" rows="12">${esc(bodyText())}</textarea>`
    : `<div class="body"><p>${segHTML(S.segs, true)}</p></div>`;
  $("#paper").innerHTML = coverHTML + `<div class="lines"><div class="hdr">${esc(c.header)}</div>${body}<div class="sign">${esc(c.sign)}</div>
    <div class="meta">${st.userChars} 个字出自你的原话 · 衔接词 ${st.glueChars} 字 · 人称调整 ${st.adjChars} 字${c.removedFillers ? ` · 去掉口头语 ${c.removedFillers} 字` : ""}</div>${extra}</div>`;
  $("#paper").classList.toggle("nohl", !$("#hl").checked);
  if (S.editing) {
    const ta = $("#edit");
    ta.addEventListener("input", () => {
      S.segs = Composer.rediff(S.composed.segs, ta.value, "edit");
      const st2 = Composer.stats(S.segs);
      $("#retv").textContent = (st2.retention * 100).toFixed(1) + "%";
      $("#retbox").classList.toggle("low", st2.retention < 0.85);
    });
  }
  renderMap();
  $("#b-edit").textContent = S.editing ? "改好了" : "自己改改";
  $("#b-reset").classList.toggle("hide", bodyText() === c.body);
}
function renderMap() {
  const c = S.composed;
  const edited = bodyText() !== c.body;
  $("#map").innerHTML = (edited ? '<div class="note warnline">你改过正文：右侧仍显示原始成文，信纸上的标色已按你的修改更新。</div>' : "") +
    (c.sections.length ? "" : '<p class="note">还没有回答。</p>') +
    c.sections.map((s) => {
      const orig = s.orig.map((o) => o.kind === "removed" ? `<del title="口头语，已去掉">${esc(o.t)}</del>` : o.kind === "sep" ? '<span class="sepx"> ／追问：</span>' : esc(o.t)).join("");
      const segs = s.tiers[s.tier] ? [{ t: s.tiers[s.tier], src: "glue" }] : [];
      s.core.forEach((x) => segs.push(x));
      segs.push({ t: s.end, src: "punct" });
      const n = segs.reduce((k, x) => k + (x.src === "user" ? Composer.countContent(x.t) : 0), 0);
      const all = segs.reduce((k, x) => k + (x.src !== "punct" ? Composer.countContent(x.t) : 0), 0);
      return `<div class="pair" data-sec="${s.key}" tabindex="0"><div class="q">${esc(s.label)}<span>${all ? Math.round((n / all) * 100) : 0}%</span></div>
        <div class="o"><b>你说</b>${orig}</div><div class="l"><b>信里</b>${segHTML(segs, false)}</div></div>`;
    }).join("");
}
$("#map").addEventListener("click", (e) => {
  const p = e.target.closest(".pair");
  if (!p) return;
  document.querySelectorAll("#paper [data-sec]").forEach((x) => x.classList.toggle("flash", x.dataset.sec === p.dataset.sec));
  document.querySelectorAll(".pair").forEach((x) => x.classList.toggle("sel", x === p));
});
$("#hl").addEventListener("change", () => $("#paper").classList.toggle("nohl", !$("#hl").checked));
$("#b-edit").addEventListener("click", () => { S.editing = !S.editing; renderLetter(); if (S.editing) $("#edit").focus(); });
$("#b-reset").addEventListener("click", () => { S.segs = S.composed.segs; S.editing = false; renderLetter(); });
$("#b-polish").addEventListener("click", async () => {
  if (!confirm("润色会把正文发给你配置的大模型服务。只调整语序和标点；如果它加了你没说过的字，会被自动拒绝。继续吗？")) return;
  $("#polishnote").textContent = "润色中…";
  const r = await fetch("/api/polish", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: bodyText() }) }).then((x) => x.json());
  if (r.ok) { S.segs = Composer.rediff(S.segs, r.text, "llm"); S.editing = false; renderLetter(); $("#polishnote").textContent = "已润色（橙色是大模型调整的字，不算你的原话）。"; }
  else $("#polishnote").textContent = r.reason;
});
$("#b-to3").addEventListener("click", () => {
  if (S.editing) { S.editing = false; renderLetter(); }
  if (!Composer.countContent(bodyText())) { $("#polishnote").textContent = "信还是空的，先回答至少一个问题，或自己写几句。"; return; }
  renderCover(); go(3);
});

// ---------------- cover ----------------
function segBtns(el, list, names, key) {
  el.innerHTML = list.map((v) => `<button type="button" data-v="${v}" class="${S.cover[key] === v ? "on" : ""}" aria-pressed="${S.cover[key] === v}">${names[v]}</button>`).join("");
  el.onclick = (e) => { const b = e.target.closest("button"); if (!b) return; S.cover[key] = b.dataset.v; renderCover(); };
}
function renderCover() {
  $("#coverbig").innerHTML = (S.photo ? `<img src="${S.photo}" alt="你的照片（只在本机）"><figcaption>你的照片 · 只在本机，确认后加密</figcaption>`
    : Cover.svg(S.cover, { uid: "big" }) + `<figcaption>程序生成插画 · ${Cover.describe(S.cover)}</figcaption>`);
  const a = S.coverAuto;
  $("#coverwhy").textContent = `按你话里的线索自动选了「${Cover.describe(a)}」，可以随意换。`;
  segBtns($("#sc"), Cover.SCENES, Cover.SCENE_CN, "scene");
  segBtns($("#se"), Cover.SEASONS, Cover.SEASON_CN, "season");
  segBtns($("#mo"), Cover.MOODS, Cover.MOOD_CN, "mood");
  $("#b-nophoto").classList.toggle("hide", !S.photo);
}
$("#b-reroll").addEventListener("click", () => { S.cover.seed = Math.floor(Math.random() * 100000); renderCover(); });
$("#photo").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  const img = new Image();
  img.src = URL.createObjectURL(f);
  await img.decode();
  const k = Math.min(1, 1024 / Math.max(img.width, img.height));
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  S.photo = c.toDataURL("image/jpeg", 0.82);
  URL.revokeObjectURL(img.src);
  renderCover();
});
$("#b-aicover").addEventListener("click", async (e) => {
  const b = e.currentTarget, old = b.textContent;
  b.disabled = true; b.textContent = "AI 作画中…";
  try {
    const r = await fetch("/api/cover/ai", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scene: S.cover.scene, season: S.cover.season, mood: S.cover.mood }) }).then((x) => x.json());
    window.dispatchEvent(new Event("ai-called"));
    if (r.ok) { S.photo = r.data_url; $("#b-nophoto").classList.remove("hide"); renderCover(); $("#coverwhy").textContent = `AI 画图模型 ${r.model} 按你选的场景、季节、光线画的，右下角带「AI生成」标识；确认后与信一起加密。`; }
    else $("#coverwhy").textContent = r.reason;
  } finally { b.disabled = false; b.textContent = old; }
});
$("#b-nophoto").addEventListener("click", () => { S.photo = null; $("#photo").value = ""; renderCover(); });

// ---------------- confirm & seal ----------------
function plusYears(n) { const d = new Date(); d.setFullYear(d.getFullYear() + n); return d.toISOString().slice(0, 10); }
function letterText() { return `${S.composed.header}\n${bodyText()}\n${S.composed.sign}`; }
$("#b-to4").addEventListener("click", async () => {
  $("#minipaper").innerHTML = `<div class="mart">${S.photo ? `<img src="${S.photo}" alt="">` : Cover.svg(S.cover, { uid: "mini" })}</div><div class="mtxt"><b>${esc(S.composed.header)}</b>${esc(bodyText()).replace(/\n/g, "<br>")}<div class="sign">${esc(S.composed.sign)}</div></div>`;
  if (!$("#opendate").value) $("#opendate").value = plusYears(10);
  $("#opendate").min = plusYears(0);
  $("#sealerr").textContent = "";
  go(4);
  $("#dlg").showModal();
});
$("#b-back").addEventListener("click", () => { $("#dlg").close(); go(2); });
$("#dlg").addEventListener("cancel", () => go(3));
$("#agree").addEventListener("change", () => { $("#b-seal").disabled = !$("#agree").checked; });
$("#sealform").addEventListener("submit", async (e) => {
  e.preventDefault();
  const p1 = $("#pw1").value, p2 = $("#pw2").value, od = $("#opendate").value;
  if (!$("#agree").checked) return;
  if (p1.length < 6) { $("#sealerr").textContent = "口令至少 6 位。"; return; }
  if (p1 !== p2) { $("#sealerr").textContent = "两次口令不一样。"; return; }
  if (!od || od <= new Date().toISOString().slice(0, 10)) { $("#sealerr").textContent = "开启日要在今天之后。"; return; }
  $("#b-seal").disabled = true;
  $("#sealerr").textContent = "正在你的浏览器里加密（PBKDF2 20 万次 + AES-256-GCM）…";
  try {
    const payload = {
      v: 1, header: S.composed.header, body: bodyText(), sign: S.composed.sign, letter: letterText(),
      segs: S.segs, answers: S.answers, follow: S.follow, photo: S.photo, cover: S.cover, open_date: od,
      retention: Composer.stats(S.segs).retention, written: new Date().toISOString(),
    };
    const box = await SealCrypto.seal(payload, p1);
    const res = await fetch("/api/capsules", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirmed_by_owner: true, ct: box.ct, iv: box.iv, salt: box.salt, iter: box.iter, auth: box.auth, open_date: od, cover: S.cover, has_photo: !!S.photo }),
    });
    const r = await res.json();
    if (!res.ok) throw new Error(r.detail || "保存失败");
    S.capsule = { id: r.id, url: r.url, warning: r.warning, open_date: od, engine: box.engine };
    S.finishedAt = Date.now();
    tick();
    $("#pw1").value = ""; $("#pw2").value = "";
    $("#dlg").close();
    setPriv(true);
    showDone();
  } catch (err) {
    $("#sealerr").textContent = "没保存成功：" + err.message;
    $("#b-seal").disabled = false;
  }
});

// ---------------- done / NFC ----------------
async function showDone() {
  const c = S.capsule;
  const st = Composer.stats(S.segs);
  $("#donemeta").textContent = `用时 ${mmss(elapsed())}（${elapsed() <= LIMIT ? "3 分钟内" : "超过 3 分钟"}）· 原话保留率 ${(st.retention * 100).toFixed(1)}% · 开启日 ${c.open_date} · 服务器只存密文`;
  $("#curl").textContent = c.url;
  $("#b-open").href = c.url.replace(/^https?:\/\/[^/]+/, location.origin);
  $("#basewarn").classList.toggle("hide", !c.warning);
  $("#basewarn").textContent = c.warning || "";
  const qr = await fetch(`/api/c/${c.id}/qr.svg`).then((r) => r.text());
  S.cardSvg = { front: CardArt.front(S.cover, c.open_date), back: CardArt.back(qr, c.url, c.open_date, c.id) };
  $("#cardFront").innerHTML = S.cardSvg.front;
  $("#cardBack").innerHTML = S.cardSvg.back;
  const nd = await fetch(`/api/c/${c.id}/ndef`).then((r) => r.json());
  $("#ndef").textContent = nd.ndef_hex;
  $("#tlv").textContent = `${nd.tlv_hex}（共 ${nd.bytes} 字节）`;
  go(5);
}
$("#b-copy").addEventListener("click", () => navigator.clipboard && navigator.clipboard.writeText(S.capsule.url).then(() => { $("#b-copy").textContent = "已复制"; }));
$("#b-nfc").addEventListener("click", async () => { const r = await CardArt.writeNfc(S.capsule.url); $("#nfcmsg").textContent = r.msg; });
$("#dl-svg").addEventListener("click", () => {
  const both = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 856 1120" width="856" height="1120"><image href="data:image/svg+xml;base64,${CardArt.u8b64(S.cardSvg.front)}" width="856" height="540"/><image href="data:image/svg+xml;base64,${CardArt.u8b64(S.cardSvg.back)}" y="580" width="856" height="540"/></svg>`;
  CardArt.download(new Blob([both], { type: "image/svg+xml" }), `Mark印卡面_${S.capsule.id}.svg`);
});
$("#dl-png").addEventListener("click", async () => {
  CardArt.download(await CardArt.toPng(S.cardSvg.front, 2), `Mark印卡面_正面_${S.capsule.id}.png`);
  CardArt.download(await CardArt.toPng(S.cardSvg.back, 2), `Mark印卡面_背面_${S.capsule.id}.png`);
});
$("#b-again").addEventListener("click", () => location.reload());

window.addEventListener("beforeunload", (e) => { if (S.started && !S.capsule) { e.preventDefault(); e.returnValue = ""; } });

// ---------------- start ----------------
bubble("bot", "你好，我是小印。接下来问你 5 个小问题，每个说一两句就行，<b>不想答可以跳过</b>。我只用你自己的话帮你排成一封给十年后自己的信 —— 不会替你编内容。");
askNext();
tick();
renderProg();
