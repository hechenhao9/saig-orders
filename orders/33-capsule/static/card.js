/* 卡片落地页：/c/<id>。默认只显示封面、开启倒计时、口令框；口令在本机解密。 */
"use strict";
const $ = (s) => document.querySelector(s);
const esc = CardArt.esc;
const id = location.pathname.split("/").filter(Boolean).pop();
const K = { cap: null, data: null, auth: null };
window.K = K;

function days(a, b) { return Math.ceil((b - a) / 86400000); }
function openAt(d) { const [y, m, dd] = d.split("-").map(Number); return new Date(y, m - 1, dd, 0, 0, 0); }
function fmtCN(d) { const [y, m, dd] = d.split("-").map(Number); return `${y} 年 ${m} 月 ${dd} 日`; }

function countdown() {
  if (!K.cap) return;
  const t = openAt(K.cap.open_date) - Date.now();
  if (t <= 0) { $("#cd").innerHTML = '<div class="ready">开启日到了，用口令打开吧</div>'; return; }
  const d = Math.floor(t / 86400000), h = Math.floor((t % 86400000) / 3600000), m = Math.floor((t % 3600000) / 60000), s = Math.floor((t % 60000) / 1000);
  $("#cd").innerHTML = [[d, "天"], [h, "时"], [m, "分"], [s, "秒"]]
    .map(([v, l]) => `<div><b>${String(v).padStart(2, "0")}</b><span>${l}</span></div>`).join("");
  $("#cd").setAttribute("aria-label", `距离开启还有 ${d} 天`);
}

async function load() {
  const r = await fetch(`/api/c/${encodeURIComponent(id)}`);
  if (!r.ok) { ["#hero", "#sealed", "#cardsec"].forEach((s) => $(s).classList.add("hide")); $("#gone").classList.remove("hide"); return; }
  K.cap = await r.json();
  $("#art").innerHTML = Cover.svg(K.cap.cover, { w: 800, h: 560, uid: "hero", labelTop: true });
  $("#od").innerHTML = `开启日 <b>${fmtCN(K.cap.open_date)}</b> · 写于 ${K.cap.created.replace(/-/g, ".")}`;
  countdown(); setInterval(countdown, 1000);
  if (K.cap.public && K.cap.public_text) {
    $("#pubtext").classList.remove("hide");
    $("#pubtext").innerHTML = `<div class="tag">本人已公开</div>${esc(K.cap.public_text).replace(/\n/g, "<br>")}`;
    $("#lockstate").textContent = "🌐 本人已公开";
  }
  $("#qr").innerHTML = `<img src="/api/c/${encodeURIComponent(id)}/qr.svg" alt="打开这个胶囊的二维码" width="150" height="150">`;
  fetch(`/api/c/${encodeURIComponent(id)}/ndef`).then((x) => x.json()).then((n) => { $("#url").textContent = n.url; $("#ndef").textContent = n.ndef_hex; K.url = n.url; });
}

$("#unlock").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#uerr").textContent = "正在本机解密…";
  $("#b-unlock").disabled = true;
  try {
    const { data, auth } = await SealCrypto.open(K.cap.box, $("#pw").value);
    K.data = data; K.auth = auth;
    $("#pw").value = ""; $("#uerr").textContent = "";
    showLetter();
  } catch (err) {
    $("#uerr").textContent = err.message || "口令不对";
  }
  $("#b-unlock").disabled = false;
});

function showLetter() {
  const d = K.data;
  $("#env").classList.add("open");
  $("#sealed").classList.add("hide");
  $("#opened").classList.remove("hide");
  $("#lockstate").textContent = "🔓 本人已解锁（仅此设备）";
  const left = days(Date.now(), openAt(K.cap.open_date));
  if (left > 0) { $("#early").classList.remove("hide"); $("#early").textContent = `还没到开启日（还有 ${left} 天）。这是你本人用口令提前打开的，别人看不到。`; }
  const art = d.photo ? `<img src="${d.photo}" alt="写信时附的照片">` : Cover.svg(K.cap.cover, { uid: "letter" });
  $("#letter").innerHTML = `<div class="lart">${art}</div><div class="ltxt"><div class="hdr">${esc(d.header)}</div>${esc(d.body).split("\n").map((p) => `<p>${p}</p>`).join("")}<div class="sign">${esc(d.sign)}</div>
    <div class="meta">原话保留率 ${(d.retention * 100).toFixed(1)}% · 封存于 ${esc(d.written.slice(0, 10))}</div></div>`;
  setSwitch(K.cap.public);
}
function setSwitch(on) {
  $("#pubsw").classList.toggle("on", on);
  $("#pubsw").setAttribute("aria-checked", String(on));
  $("#pubstate").textContent = on ? "开启：碰卡或扫码的人都能读正文（不含照片）。可随时关闭。" : "关闭：只有知道口令的你能读。";
}
$("#pubsw").addEventListener("click", async () => {
  $("#oerr").textContent = "";
  if (!K.cap.public) { $("#consent").classList.remove("hide"); $("#pubagree").checked = false; $("#pubgo").disabled = true; return; }
  const r = await fetch(`/api/c/${id}/public`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ auth: K.auth, public: false }) });
  if (r.ok) { K.cap.public = false; K.cap.public_text = null; setSwitch(false); $("#pubtext").classList.add("hide"); $("#lockstate").textContent = "🔓 本人已解锁（仅此设备）"; }
  else $("#oerr").textContent = (await r.json()).detail;
});
$("#pubagree").addEventListener("change", () => { $("#pubgo").disabled = !$("#pubagree").checked; });
$("#pubcancel").addEventListener("click", () => $("#consent").classList.add("hide"));
$("#pubgo").addEventListener("click", async () => {
  const text = `${K.data.header}\n${K.data.body}\n${K.data.sign}`;
  const r = await fetch(`/api/c/${id}/public`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ auth: K.auth, public: true, consent: true, text }) });
  if (r.ok) { K.cap.public = true; K.cap.public_text = text; setSwitch(true); $("#consent").classList.add("hide"); }
  else $("#oerr").textContent = (await r.json()).detail;
});
$("#b-lock").addEventListener("click", () => location.reload());
$("#b-del").addEventListener("click", async () => {
  if (!confirm("删除后服务器上的密文立即清除，卡片会变成空链接，无法恢复。确定删除？")) return;
  const r = await fetch(`/api/c/${id}/delete`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ auth: K.auth }) });
  if (r.ok) { ["#hero", "#opened", "#sealed", "#cardsec"].forEach((s) => $(s).classList.add("hide")); $("#gone").classList.remove("hide"); $("#gone h1").textContent = "已删除"; K.data = null; }
  else $("#oerr").textContent = (await r.json()).detail;
});
$("#b-nfc").addEventListener("click", async () => { const r = await CardArt.writeNfc(K.url || location.href); $("#nfcmsg").textContent = r.msg; });
load();
