/* #24 手机端：报名页 /s/<活动号>、个人页 /me/<活动号>/<令牌>、一键取消 /c/<活动号>/<令牌>。 */
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
async function api(path, body) {
  const r = await fetch(path, { method: body ? "POST" : "GET", headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `出错了（${r.status}）`);
  return j;
}
const parts = location.pathname.split("/").filter(Boolean);
const EID = Number(parts[1]);

function banner(e) {
  const [t1, t2] = e.title.split(/—+/);
  const d = e.date.split("-");
  return `<div class="banner"><div class="host">${esc(e.host)} · 在地文化活动</div><h1>${esc(t1)}</h1>${t2 ? `<div class="sub2">${esc(t2)}</div>` : ""}</div>
    <div class="facts"><span>${+d[1]}月${+d[2]}日 ${esc(e.weekday)} ${esc(e.start)}–${esc(e.end)}</span><span>${e.fee ? e.fee + " 元/人" : "免费"} · 限 ${e.capacity} 人</span></div>`;
}

async function signupPage() {
  let e;
  try { e = await api(`/api/pub/${EID}`); } catch (x) { $("#app").innerHTML = `<div class="sec">${esc(x.message)}</div>`; return; }
  document.title = `报名 · ${e.title}`;
  const saved = localStorage.getItem(`saig24-me-${EID}`);
  const full = e.left <= 0;
  const closed = e.status !== "open" || e.ended;
  $("#app").innerHTML = banner(e) + `
  <div class="sec"><div class="seats"><span>已报 ${e.confirmed}/${e.capacity}</span><div class="bar"><i style="width:${Math.min(100, (e.confirmed / e.capacity) * 100)}%"></i></div>
    <span>${full ? `<b style="color:var(--brick)">已满 · 可候补${e.waitlist ? `（前面 ${e.waitlist} 人）` : ""}</b>` : `剩 ${e.left} 个`}</span></div>
    <p style="margin:10px 0 4px">${esc(e.theme)}</p>
    <p class="muted small" style="margin:0">📍 ${esc(e.venue)}</p>
    ${e.stops.length ? `<p class="muted small" style="margin:6px 0 0">路线：${e.stops.map((s) => esc(s.split("（")[0])).join(" → ")} → 工坊拓印</p>` : ""}
    ${saved ? `<div class="msg" style="margin-top:12px">你在这台手机上报过名了：<a href="${esc(saved)}">打开我的报名</a></div>` : ""}</div>
  ${closed ? `<div class="sec"><div class="status cancelled" style="margin:0"><b>报名已结束</b></div></div>` : `
  <form class="sec" id="f" novalidate>
    <h2>${full ? "登记候补" : "填写报名"}</h2>
    <label for="n">称呼 *</label><input id="n" maxlength="20" autocomplete="name" placeholder="如：王女士">
    <label for="p">手机号 *（仅用于本活动改期、改场紧急通知）</label><input id="p" inputmode="numeric" maxlength="13" autocomplete="tel" placeholder="11 位手机号">
    <label for="em">邮箱（选填，用于收提醒邮件）</label><input id="em" type="email" maxlength="80" autocomplete="email">
    <label for="nd">需要的协助（选填）</label><select id="nd"><option value="">不需要</option><option>轮椅 / 行动不便</option><option>视力不便（需要大字折页）</option><option>听力不便（需要文字讲稿）</option><option>带婴幼儿推车</option><option>其他（现场告知）</option></select>
    <div class="consent"><input type="checkbox" id="ok"><label for="ok" style="margin:0;color:var(--ink);font-size:13.5px"><b>报名信息只用于本次活动。</b>${esc(e.consent_text.replace(/^我同意/, "我同意"))}活动结束 ${e.purge_days} 天后自动删除。</label></div>
    <button class="primary" type="submit">${full ? "登记候补" : "提交报名"}</button>
    <div class="err" id="err" role="alert"></div>
  </form>`}
  <div class="foot">报名后会得到个人页：签到二维码、提醒消息、加入日历、一键取消都在里面。<br>
    <span class="aigc" style="font-size:11px">AI生成</span> 活动介绍由主办方用 AI 辅助生成并人工核对。${e.sources.length ? `讲解史实出处：${e.sources.map((s) => `[${s.id}] ${esc(s.publisher)}《${esc(s.title)}》`).join("；")}` : ""}</div>`;
  const f = $("#f");
  if (f) f.onsubmit = async (ev) => {
    ev.preventDefault(); $("#err").textContent = "";
    if (!$("#ok").checked) { $("#err").textContent = "请先勾选同意说明（报名信息只用于本次活动）"; return; }
    const btn = f.querySelector("button"); btn.disabled = true;
    try {
      const r = await api(`/api/pub/${EID}/register`, { name: $("#n").value, phone: $("#p").value, email: $("#em").value, needs: $("#nd").value, consent: true });
      localStorage.setItem(`saig24-me-${EID}`, r.me);
      location.href = r.me + "?new=1";
    } catch (x) { $("#err").textContent = x.message; btn.disabled = false; }
  };
}

let FB = { rating: 0, tags: new Set() };
const TAGS = ["讲解精彩", "想多听历史", "讲解太短", "手作好玩", "路线太长", "站太久累", "组织有序", "时间合适"];

async function mePage() {
  const tok = parts[2];
  let d;
  try { d = await api(`/api/me/${EID}/${tok}`); } catch (x) {
    $("#app").innerHTML = `<div class="sec"><h2>找不到这条报名</h2><p>可能链接不完整，或活动结束后报名信息已按期删除。</p></div>`; return;
  }
  const e = d.event;
  document.title = `我的报名 · ${e.title}`;
  const fresh = new URLSearchParams(location.search).get("new");
  const STL = { confirmed: ["报名成功", "到场出示下方二维码签到"], waitlist: [`候补第 ${d.wait_pos} 位`, "有人取消时自动转正，并在这里通知你"], cancelled: ["已取消报名", "之后不会再收到本活动提醒"] };
  const unread = d.inbox.filter((m) => !m.read_ts).length;
  $("#app").innerHTML = banner(e) + `
  <div class="status ${d.status}"><b>${STL[d.status][0]}</b>${STL[d.status][1]}${fresh && d.status !== "cancelled" ? "<br><small>请收藏本页（或加入日历），提醒都会发到这里</small>" : ""}</div>
  ${d.status !== "cancelled" ? `<div class="sec" style="text-align:center;padding-top:0">
    ${d.status === "confirmed" ? `<img class="myqr" src="/api/me/${EID}/${tok}/qr.png" alt="我的签到二维码">` : ""}
    <div class="muted small">签到码</div><div class="code">${esc(d.code)}</div>
    ${d.checked_in ? `<div style="color:var(--ok);font-weight:600">✓ 已于 ${esc(d.checked_in)} 签到</div>` : ""}</div>` : ""}
  <div class="sec"><div class="btnrow"><a href="/api/me/${EID}/${tok}/event.ics">📅 加入日历</a>${d.status !== "cancelled" && !e.ended ? `<button id="btn-cx">取消报名</button>` : ""}</div></div>
  ${d.feedback_open ? `<div class="sec" id="fb"><h2>给这次活动打个分</h2><div class="stars" role="radiogroup" aria-label="评分">${[1, 2, 3, 4, 5].map((k) => `<button type="button" data-r="${k}" aria-label="${k} 分">★</button>`).join("")}</div>
    <div class="chips" style="margin-top:10px">${TAGS.map((t) => `<label><input type="checkbox" value="${t}">${t}</label>`).join("")}</div>
    <label for="fbt">想说的话（选填）</label><textarea id="fbt" rows="3" maxlength="200"></textarea>
    <button class="primary" id="btn-fb">提交（匿名）</button><div class="err" id="fberr"></div></div>` : d.feedback_done ? `<div class="sec"><div class="msg">✓ 已提交反馈，谢谢！</div></div>` : ""}
  <div class="sec"><h2>消息 ${unread ? `<span class="pill" style="background:var(--brick);color:#fff">${unread} 条新</span>` : ""}</h2>
    ${d.inbox.map((m) => `<div class="msg ${m.read_ts ? "" : "new"}"><div class="h"><span>${esc(m.subject)}</span><small>${esc(m.time)}</small></div><div>${esc(m.body)}</div></div>`).join("") || `<p class="muted">暂无消息</p>`}
    ${d.upcoming.length ? `<p class="muted small">接下来：${d.upcoming.map((u) => `${esc(u.label)}（${esc(u.time)}）`).join("、")} 会自动发到这里${d.email ? "和你的邮箱" : ""}。</p>` : ""}</div>
  <div class="sec small muted">报名信息：${esc(d.name)} · ${esc(d.phone)}${d.email ? " · " + esc(d.email) : ""}${d.needs ? " · 协助：" + esc(d.needs) : ""}<br>
    只用于本次活动；活动结束 ${e.purge_days} 天后自动删除。</div>
  <dialog id="dlg"></dialog>`;
  if (unread) api(`/api/me/${EID}/${tok}/read`, {});
  const cx = $("#btn-cx");
  const askCancel = () => {
    const dl = $("#dlg");
    dl.innerHTML = `<h3 style="margin-top:0">确定取消报名？</h3><p>${d.status === "confirmed" ? "你的名额会自动让给候补第 1 位。" : "你会退出候补队列。"}取消后不能恢复，需要重新报名。</p>
      <div class="btnrow"><button id="no">再想想</button><button id="yes" style="background:var(--bad);color:#fff;border-color:var(--bad)">确定取消</button></div>`;
    dl.showModal(); $("#no").onclick = () => { dl.close(); history.replaceState(null, "", `/me/${EID}/${tok}`); };
    $("#yes").onclick = async () => { try { await api(`/api/me/${EID}/${tok}/cancel`, {}); } catch (x) { alert(x.message); } dl.close(); location.href = `/me/${EID}/${tok}`; };
  };
  if (cx) cx.onclick = askCancel;
  if (parts[0] === "c" && cx) askCancel();
  document.querySelectorAll(".stars button").forEach((b) => (b.onclick = () => {
    FB.rating = +b.dataset.r; document.querySelectorAll(".stars button").forEach((x) => x.classList.toggle("on", +x.dataset.r <= FB.rating));
  }));
  const fb = $("#btn-fb");
  if (fb) fb.onclick = async () => {
    if (!FB.rating) { $("#fberr").textContent = "请先点星星打分"; return; }
    const tags = [...document.querySelectorAll(".chips input:checked")].map((x) => x.value);
    try { await api(`/api/me/${EID}/${tok}/feedback`, { rating: FB.rating, tags, text: $("#fbt").value }); mePage(); } catch (x) { $("#fberr").textContent = x.message; }
  };
}
