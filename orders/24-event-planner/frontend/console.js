/* #24 主办方控制台（只在本机使用）。 */
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (x) => Number(x).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
let INFO = null, EVENTS = [], CUR = null, TAB = "plan", DRAFT = null, TIMER = null, SCAN = null;
const KEYS = {};

async function api(path, opt = {}) {
  const headers = { ...(opt.body && !(opt.body instanceof Blob) ? { "Content-Type": "application/json" } : {}), ...(opt.headers || {}) };
  if (CUR && path.startsWith(`/api/ev/${CUR.id}`)) headers["X-Admin-Key"] = KEYS[CUR.id];
  const r = await fetch(path, { method: opt.method || (opt.body ? "POST" : "GET"), headers,
    body: opt.body instanceof Blob ? opt.body : opt.body ? JSON.stringify(opt.body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `出错了（${r.status}）`);
  return j;
}
function toast(msg, ms = 3200) {
  const t = document.createElement("div"); t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}
function fileUrl(name) { return `/api/ev/${CUR.id}/file/${name}?k=${encodeURIComponent(KEYS[CUR.id])}&t=${Date.now()}`; }
const STLAB = { confirmed: "正式", waitlist: "候补", cancelled: "已取消", sent: "已发送", pending: "待到点", queued: "待发（未配邮件）", skipped: "已跳过", failed: "失败" };
const st = (s) => `<span class="st ${s}">${STLAB[s] || s}</span>`;

async function boot() {
  INFO = await api("/api/info");
  $("#badges").innerHTML = `<span class="pill">离线运行</span>` +
    (INFO.lan_ready ? `<span class="pill">手机可扫码：${esc(INFO.base_url)}</span>` : `<span class="pill" title="设环境变量 SAIG_HOST=0.0.0.0 再启动">仅本机访问</span>`) +
    `<span class="pill">${INFO.smtp ? "邮件已配置" : "未配置邮件"}</span>`;
  $("#btn-new").onclick = () => newView();
  await loadEvents();
  const want = Number(location.hash.replace("#ev", ""));
  if (location.hash === "#new") newView(); else if (want && EVENTS.find((e) => e.id === want)) openEvent(want); else if (EVENTS.length) openEvent(EVENTS[0].id); else newView();
}
async function loadEvents() {
  EVENTS = await api("/api/events");
  EVENTS.forEach((e) => { if (e.admin_key) KEYS[e.id] = e.admin_key; });
  $("#evlist").innerHTML = EVENTS.map((e) => `<button class="evitem ${CUR && CUR.id === e.id ? "on" : ""}" data-id="${e.id}">
    <b>${esc(e.title)}</b><small>${esc(e.date)} ${esc(e.start)} · ${e.status === "purged" ? "报名数据已删除" : `${e.confirmed}/${e.capacity} 人${e.waitlist ? ` · 候补 ${e.waitlist}` : ""}`}</small></button>`).join("")
    || `<p class="muted small">还没有活动，点上方“新建活动”。</p>`;
  document.querySelectorAll(".evitem").forEach((b) => (b.onclick = () => openEvent(Number(b.dataset.id))));
}

/* ---------------------------------------------------------------- 新建：输入主题 → 策划案 */
function newView() {
  CUR = null; stopScan(); clearInterval(TIMER); loadEvents(); location.hash = "new";
  const d = INFO.defaults;
  const off = (v, lab, on) => `<label style="display:inline-flex;gap:4px;align-items:center;margin-right:12px"><input type="checkbox" name="off" value="${v}" ${on ? "checked" : ""} style="width:auto">${lab}</label>`;
  $("#main").innerHTML = `
  <div class="card">
    <h2>输入活动主题 <small>其余项都有默认值，可以先生成再改</small></h2>
    <div class="hero-in"><div style="flex:1"><label for="f-theme">主题（一句话）</label><input id="f-theme" value="${esc(d.theme)}"></div>
      <button class="primary" id="btn-gen" style="padding:12px 22px">生成策划案</button></div>
    <details style="margin-top:10px" open><summary class="muted">更多设置（标题、时间、名额、提醒、删除期限）</summary>
    <div class="grid4">
      <div style="grid-column:span 2"><label for="f-title">活动标题（“——”后为副标题）</label><input id="f-title" value="${esc(d.title)}"></div>
      <div><label for="f-kind">活动形式</label><select id="f-kind"><option value="walk">老街漫步 + 文创工坊</option><option value="salon">主题沙龙 / 讲座</option><option value="auto">按主题自动判断</option></select></div>
      <div><label for="f-cap">名额（满员自动候补）</label><input id="f-cap" type="number" min="1" max="500" value="${d.capacity}"></div>
      <div><label for="f-date">日期</label><input id="f-date" type="date" value="${d.date}"></div>
      <div><label for="f-start">开始时间（北京时间）</label><input id="f-start" type="time" value="${d.start}"></div>
      <div><label for="f-min">时长（分钟）</label><input id="f-min" type="number" min="60" max="480" step="5" value="${d.minutes}"></div>
      <div><label for="f-fee">费用（元/人，0 为免费）</label><input id="f-fee" type="number" min="0" value="${d.fee}"></div>
      <div style="grid-column:span 2"><label for="f-venue">集合 / 地点</label><input id="f-venue" value="${esc(d.venue)}"></div>
      <div><label for="f-vfee">场地费（元）</label><input id="f-vfee" type="number" min="0" value="${d.venue_fee}"></div>
      <div><label for="f-purge">活动后几天删除报名信息</label><input id="f-purge" type="number" min="0" max="90" value="${d.purge_days}"></div>
    </div>
    <label>自动提醒时点</label><div>${off(4320, "T-3天", false)}${off(1440, "T-1天", true)}${off(180, "T-3小时", false)}${off(120, "T-2小时", true)}${off(30, "T-30分钟", false)}</div>
    </details>
  </div>
  <div id="draft"></div>`;
  $("#btn-gen").onclick = genPlan;
}
function readForm() {
  return { theme: $("#f-theme").value, title: $("#f-title").value, kind: $("#f-kind").value, capacity: $("#f-cap").value, date: $("#f-date").value,
    start: $("#f-start").value, minutes: $("#f-min").value, fee: $("#f-fee").value, venue: $("#f-venue").value, venue_fee: $("#f-vfee").value,
    purge_days: $("#f-purge").value, offsets: [...document.querySelectorAll("input[name=off]:checked")].map((x) => Number(x.value)) };
}
// 策划案先出本地规则版（不到 1 秒），大模型在后台润色宣传文案；润色好以后只替换主办方没有改过的那几段，
// 已经手改的保留原样。再点一次「生成」或已经发布，迟到的结果直接丢弃。
let PLAN_SEQ = 0;
async function polishPlan(form, seq) {
  const fresh = () => seq === PLAN_SEQ && $("#ai-polish");
  const before = {}; document.querySelectorAll("textarea[data-k]").forEach((t) => (before[t.dataset.k] = t.value));
  try {
    const r = await api("/api/plan", { body: { ...form, ai: true } });
    window.dispatchEvent(new Event("ai-called"));
    if (!fresh()) return;
    if (!r.ai || !r.ai.rewritten.length) { $("#ai-polish").textContent = "大模型这次没有可用的润色结果，已保留规则稿。"; return; }
    let kept = 0;
    document.querySelectorAll("textarea[data-k]").forEach((t) => {
      const k = t.dataset.k;
      if (!r.ai.rewritten.includes(k)) return;
      if (t.value !== before[k]) { kept++; return; }          // 主办方已经改过：不覆盖
      t.value = DRAFT.copy[k] = r.copy[k]; t.dispatchEvent(new Event("input"));
    });
    DRAFT.ai = r.ai;
    $("#ai-polish").textContent = `宣传文案已由大模型 ${r.ai.model} 润色，时间地点名额等已按规则稿核对` + (kept ? `；你改过的 ${kept} 段保持原样。` : "。");
  } catch (e) { if (fresh()) $("#ai-polish").textContent = "大模型润色没有成功，已保留规则稿，不影响发布。"; }
}
async function genPlan() {
  const form = readForm(), seq = ++PLAN_SEQ;
  let aiOn = false;
  try {
    DRAFT = await api("/api/plan", { body: { ...form, ai: false } });
    aiOn = !!(await api("/api/ai/status").catch(() => ({}))).enabled;
  } catch (e) { return toast(e.message); }
  if (seq !== PLAN_SEQ) return;
  $("#draft").innerHTML = `<div class="note">以下为<b>AI 生成</b>的策划案初稿（<span class="aigc">AI生成</span>${DRAFT.ai ? "，宣传文案由大模型 " + esc(DRAFT.ai.model) + " 改写，时间地点名额等已按规则稿核对" : ""}），发布前请人工核对史实、出处与报价；文案可直接修改，修改后会重新检查广告法极限用语。</div><div class="note" id="ai-polish" aria-live="polite">${aiOn ? "大模型正在润色宣传文案…下面是规则稿，可以先看先改。" : ""}</div>
    ${planHTML(DRAFT)}${copyEditor(DRAFT.copy, true)}
    <div class="card row" style="justify-content:space-between"><div class="muted">发布后：生成带报名二维码的海报，开放报名，按设定时点自动提醒。</div>
    <button class="primary" id="btn-pub" style="padding:11px 22px">确认发布并开放报名</button></div>`;
  bindCopyEditor();
  if (aiOn) polishPlan(form, seq);
  $("#btn-pub").onclick = async () => {
    PLAN_SEQ++;                                   // 发布后不再接收迟到的润色结果
    const copy = {}; document.querySelectorAll("textarea[data-k]").forEach((t) => (copy[t.dataset.k] = t.value));
    try {
      const r = await api("/api/events", { body: { plan: DRAFT, copy } });
      KEYS[r.id] = r.admin_key; await loadEvents(); TAB = "promo"; openEvent(r.id); toast("已发布，报名已开放");
    } catch (e) { toast(e.message, 6000); }
  };
  $("#draft").scrollIntoView({ behavior: "smooth" });
}

/* ---------------------------------------------------------------- 策划案展示 */
function planHTML(P) {
  const p = P.event, b = P.budget;
  const sum = b.items.reduce((a, r) => a + r.subtotal, 0);
  const ok = Math.abs(sum - b.subtotal) < 0.005 && Math.abs(b.subtotal + b.contingency - b.total) < 0.005;
  const walk = P.stops.length ? `<h3 style="font-size:14px;margin:14px 0 6px">漫步路线与讲解要点 <span class="muted small">史实只取自带出处的知识库，方括号为出处编号</span></h3>
    <table><tr><th>#</th><th>站点</th><th class="num">讲解</th><th class="num">步行</th><th>讲解要点</th></tr>${P.stops.map((s, i) => `<tr><td>${i + 1}</td><td><b>${esc(s.name)}</b><div class="src">${esc(s.street)}</div></td>
    <td class="num">${P.walk[i].talk_min} 分</td><td class="num">${P.walk[i].walk_after_min ? P.walk[i].walk_after_min + " 分" : "—"}</td>
    <td>${s.points.map((pt) => `${esc(pt.text)} <span class="src">[${pt.src.join(",")}]</span>`).join("<br>")}</td></tr>`).join("")}</table>` : "";
  return `
  <div class="card"><h2>${esc(p.title)} <small>${esc(P.template)} · <span class="aigc">AI生成</span></small></h2>
    <div class="grid4">
      <div class="kpi"><div class="k">时间</div><div class="v" style="font-size:18px">${esc(p.date)} ${esc(P.weekday)}</div><div class="s">${p.start}–${p.end}，共 ${p.minutes} 分钟</div></div>
      <div class="kpi"><div class="k">名额 / 工作人员</div><div class="v">${p.capacity} / ${P.staff}</div><div class="s">分 ${P.groups} 组，每组 ≤12 人</div></div>
      <div class="kpi b"><div class="k">预算合计</div><div class="v">¥${money(b.total)}</div><div class="s">人均 ¥${money(b.per_capita)}</div></div>
      <div class="kpi"><div class="k">费用</div><div class="v" style="font-size:20px">${p.fee ? p.fee + " 元/人" : "免费"}</div><div class="s">${esc(p.host)}</div></div>
    </div>
    <p class="muted" style="margin:10px 0 0">主题：${esc(p.theme)}　｜　地点：${esc(p.venue)}　｜　对象：${esc(p.audience)}</p></div>
  <div class="card"><h2>当天分钟级流程 <small>灰色行为工作人员环节；伸缩段按 5 分钟取整，合计正好 ${p.minutes} 分钟</small></h2>
    <table class="timeline"><tr><th>时间</th><th class="num">分钟</th><th>环节</th><th>负责</th><th>要点</th></tr>
    ${P.run_of_show.map((r) => `<tr class="${r.staff_only ? "staff" : ""}"><td>${r.start}–${r.end}</td><td class="num">${r.minutes}</td><td><b>${esc(r.segment)}</b></td><td>${esc(r.owner)}</td><td>${esc(r.detail)}</td></tr>`).join("")}</table>${walk}</div>
  <div class="grid2">
    <div class="card"><h2>筹备排期</h2><table><tr><th>节点</th><th>日期</th><th>事项</th><th>负责</th></tr>
      ${P.prep.map((r) => `<tr><td>${r.day}</td><td style="white-space:nowrap">${r.date.slice(5)} ${r.weekday}</td><td>${esc(r.task)}</td><td>${esc(r.owner)}</td></tr>`).join("")}</table></div>
    <div class="card"><h2>人员分工 <small>共 ${P.staff} 人</small></h2><table><tr><th>岗位</th><th class="num">人数</th><th>职责</th></tr>
      ${P.roles.map((r) => `<tr><td>${esc(r.role)}</td><td class="num">${r.count}</td><td>${esc(r.duties)}</td></tr>`).join("")}</table>
      <h2 style="margin-top:14px">物料清单</h2><table><tr><th>类别</th><th>物料</th><th>数量</th><th>负责</th></tr>
      ${P.materials.map((m) => `<tr><td>${m.cat}</td><td>${esc(m.item)}</td><td style="white-space:nowrap">${esc(m.qty)}</td><td>${esc(m.owner)}</td></tr>`).join("")}</table></div>
  </div>
  <div class="card"><h2>预算表 <small>小计 = 单价 × 数量；合计 = Σ小计 + 10% 不可预见费</small>
    <span class="pill ${ok ? "ok" : "bad"}" style="float:right">${ok ? "✓ 合计校验通过" : "✗ 合计不符"}</span></h2>
    <table><tr><th>类别</th><th>项目</th><th class="num">单价（元）</th><th class="num">数量</th><th class="num">小计（元）</th></tr>
    ${b.items.map((r) => `<tr><td>${r.cat}</td><td>${esc(r.item)}</td><td class="num">${money(r.unit_price)}</td><td class="num">${r.qty} ${r.unit}</td><td class="num">${money(r.subtotal)}</td></tr>`).join("")}
    <tr class="tot"><td></td><td>小计</td><td></td><td></td><td class="num">${money(b.subtotal)}</td></tr>
    <tr><td></td><td>不可预见费（10%）</td><td></td><td></td><td class="num">${money(b.contingency)}</td></tr>
    <tr class="tot"><td></td><td>合计</td><td></td><td></td><td class="num">¥${money(b.total)}</td></tr></table>
    <p class="muted small">${esc(b.note)}${b.income_full != null ? ` 报满收入 ¥${money(b.income_full)}，结余 ¥${money(b.balance_full)}。` : ""}</p></div>
  <div class="card"><h2>应急预案（雨天 / 安全）</h2><table><tr><th>风险</th><th>触发条件</th><th>处置</th><th>负责</th></tr>
    ${P.risks.map((r) => `<tr><td><b>${esc(r.risk)}</b></td><td>${esc(r.trigger)}</td><td>${esc(r.action)}</td><td>${esc(r.owner)}</td></tr>`).join("")}</table></div>
  <div class="grid2">
    <div class="card"><h2>无障碍安排</h2><ul style="margin:0;padding-left:20px">${P.accessibility.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
    <div class="card"><h2>报名信息保护</h2><ul style="margin:0;padding-left:20px">${P.privacy.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>
  </div>
  ${P.sources.length ? `<div class="card"><h2>出处</h2>${P.sources.map((s) => `<div class="src">[${s.id}] ${esc(s.publisher)}：《${esc(s.title)}》（${esc(s.date)}） <a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.url)}</a></div>`).join("")}</div>` : ""}`;
}

/* ---------------------------------------------------------------- 文案 + 极限词检查 */
const COPYK = [["wechat", "公众号推文", "wechat_title"], ["moments", "朋友圈"], ["xhs", "小红书", "xhs_title"], ["notice", "社区群通知"]];
function copyEditor(c, editable) {
  return `<div class="card"><h2>宣传文案 <small>三端 + 社区通知 · 已带“AI 辅助生成”标注 · 实时检查广告法极限用语</small></h2><div class="grid2">
  ${COPYK.map(([k, lab, tk]) => `<div class="copybox"><label for="cp-${k}"><b style="color:var(--ink)">${lab}</b>${tk ? `　标题：${esc(c[tk])}` : ""}</label>
    <textarea id="cp-${k}" data-k="${k}" ${editable ? "" : "readonly"}>${esc(c[k])}</textarea>
    <div class="hits" id="hit-${k}">${hitsHTML(c.check[k] || [])}</div>
    ${editable ? "" : `<button class="small" data-copy="${k}">复制</button>`}</div>`).join("")}</div>
  <p class="muted small" style="margin-bottom:0">试试在任一文案里输入“最好”“第一”“国家级”，下方会标红并给出替换建议；有命中时不能发布。</p></div>`;
}
function hitsHTML(h) {
  if (!h.length) return `<span class="okline">✓ 未发现广告法极限用语</span>`;
  return `<span class="badline">✗ ${h.length} 处极限用语：</span>` + h.map((x) => `<span class="hit">${esc(x.word)}</span>（…${esc(x.context)}…）→ ${esc(x.suggest)}`).join("；");
}
function bindCopyEditor() {
  document.querySelectorAll("textarea[data-k]").forEach((t) => {
    let tm; t.oninput = () => { clearTimeout(tm); tm = setTimeout(async () => {
      const r = await api("/api/check", { body: { text: t.value } }); $(`#hit-${t.dataset.k}`).innerHTML = hitsHTML(r.hits);
      const pub = $("#btn-pub"); if (pub) pub.disabled = !!document.querySelector(".badline");
    }, 250); };
  });
  document.querySelectorAll("[data-copy]").forEach((b) => (b.onclick = () => { navigator.clipboard?.writeText($(`#cp-${b.dataset.copy}`).value); toast("已复制"); }));
}

/* ---------------------------------------------------------------- 单个活动 */
async function openEvent(id) {
  stopScan(); clearInterval(TIMER);
  if (!KEYS[id]) return toast("没有该活动的管理密钥（只能在主办方电脑上管理）");
  CUR = { id }; location.hash = "ev" + id;
  await loadEvents();
  await refreshEvent();
}
async function refreshEvent() {
  CUR.data = await api(`/api/ev/${CUR.id}`);
  loadEvents();
  const E = CUR.data, p = E.plan.event;
  const tabs = [["plan", "策划案"], ["promo", "宣传与海报"], ["regs", "报名与提醒"], ["checkin", "现场签到"], ["summary", "活动小结"], ["privacy", "数据与隐私"]];
  $("#main").innerHTML = `<div class="row" style="justify-content:space-between"><div><h2 style="margin:0;font-size:20px">${esc(p.title)}</h2>
    <div class="muted">${esc(E.start)}–${esc(E.end.slice(11))} · ${esc(p.venue)}</div></div>
    <div>${E.status === "purged" ? `<span class="pill bad">报名数据已于 ${esc(E.purged_at)} 删除</span>` : E.status === "closed" ? `<span class="pill warn">已停止报名</span>` : `<span class="pill ok">报名中</span>`}</div></div>
    <nav class="tabs">${tabs.map(([k, l]) => `<button data-t="${k}" class="${TAB === k ? "on" : ""}">${l}</button>`).join("")}</nav><div id="tab"></div>`;
  document.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => { TAB = b.dataset.t; stopScan(); clearInterval(TIMER); refreshEvent(); }));
  ({ plan: tabPlan, promo: tabPromo, regs: tabRegs, checkin: tabCheckin, summary: tabSummary, privacy: tabPrivacy }[TAB] || tabPlan)();
}
function tabPlan() {
  $("#tab").innerHTML = `<div class="card dl"><b>下载：</b><a href="${fileUrl("plan.pdf")}" target="_blank">策划案 PDF</a><a href="${fileUrl("plan.md")}" target="_blank">策划案 Markdown</a>
    <a href="${fileUrl("budget.xlsx")}">预算表 Excel（公式自动合计）</a></div>` + planHTML(CUR.data.plan);
}
function tabPromo() {
  const E = CUR.data;
  $("#tab").innerHTML = `<div class="posterwrap"><div><img src="${fileUrl("poster.png")}" alt="活动海报，右侧二维码扫码即可报名"></div>
    <div><div class="card"><h2>海报 <small>A4 300dpi · 二维码直达报名页 · 右下角“AI生成”显式标识 + 文件内隐式标识</small></h2>
      <div class="dl"><a href="${fileUrl("poster_A4.pdf")}" target="_blank">A4 打印 PDF</a><a href="${fileUrl("poster_A3.pdf")}" target="_blank">A3 打印 PDF</a>
      <a href="${fileUrl("poster.png")}" target="_blank">高清 PNG</a><a href="${fileUrl("poster_phone.png")}" target="_blank">手机转发版 PNG</a></div>
      <p style="margin:12px 0 4px">报名链接：<a href="${esc(E.signup_url)}" target="_blank">${esc(E.signup_url)}</a></p>
      ${INFO.lan_ready ? `<div class="note ok">手机和本机连同一个 Wi-Fi 即可扫码报名。</div>` :
        `<div class="note">现在只有本机能打开报名页。要让手机扫码：关掉程序，设置 <code>SAIG_HOST=0.0.0.0</code> 后重新启动（Windows：<code>set SAIG_HOST=0.0.0.0</code> 再 <code>python run.py 24</code>），海报二维码会自动换成局域网地址。</div>`}
      <button id="btn-repo">重新生成海报</button></div></div></div>` + copyEditor(E.plan.copy, false);
  bindCopyEditor();
  $("#btn-repo").onclick = async () => { await api(`/api/ev/${CUR.id}/poster`, { body: {} }); refreshEvent(); toast("海报已重新生成"); };
}

async function tabRegs() {
  const E = CUR.data, c = E.counts;
  if (E.status === "purged") { $("#tab").innerHTML = `<div class="card empty">本活动的报名个人信息已删除。统计数字见“活动小结”。</div>`; return; }
  const [regs, ob] = await Promise.all([api(`/api/ev/${CUR.id}/regs`), api(`/api/ev/${CUR.id}/outbox`)]);
  const pend = ob.rows.filter((o) => o.status === "pending");
  const nextLab = pend.length ? [...pend].sort((a, b) => a.due_ts - b.due_ts)[0] : null;
  $("#tab").innerHTML = `
  <div class="grid4" style="grid-template-columns:repeat(5,1fr);margin-bottom:14px">
    <div class="kpi"><div class="k">正式名额</div><div class="v">${c.confirmed} / ${E.capacity}</div><div class="s">剩余 ${Math.max(0, E.capacity - c.confirmed)}</div></div>
    <div class="kpi b"><div class="k">候补</div><div class="v">${c.waitlist}</div><div class="s">有人取消自动递补</div></div>
    <div class="kpi"><div class="k">已取消</div><div class="v">${c.cancelled}</div><div class="s">个人页一键取消</div></div>
    <div class="kpi"><div class="k">已签到</div><div class="v">${c.checked_in}</div><div class="s">扫码或输码</div></div>
    <div class="kpi"><div class="k">下一批提醒</div><div class="v" style="font-size:18px">${nextLab ? esc(nextLab.label) : "—"}</div><div class="s">${nextLab ? esc(nextLab.due) : "暂无待发"}</div></div>
  </div>
  <div class="grid2" style="grid-template-columns:1.25fr 1fr">
  <div class="card"><h2>报名名单 <small>手机号打码显示；仅本活动可见</small></h2>
    <div class="row" style="margin-bottom:8px"><a href="${esc(E.signup_url)}" target="_blank">打开报名页</a>
      <button id="btn-close" class="small">${E.status === "closed" ? "重新开放报名" : "停止报名"}</button></div>
    <div style="max-height:520px;overflow:auto"><table><tr><th>签到码</th><th>称呼</th><th>手机</th><th>状态</th><th>协助需求</th><th>报名时间</th><th></th></tr>
    ${regs.map((r) => `<tr><td style="font-family:monospace">${r.code}</td><td>${esc(r.name)}</td><td>${r.phone_masked}</td>
      <td>${st(r.status)}${r.status === "waitlist" ? ` 第${r.wait_pos}位` : ""}${r.promoted_ts ? ` <span class="small muted">候补转正</span>` : ""}${r.checkin_ts ? ` <span class="small" style="color:var(--ok)">✓签到</span>` : ""}</td>
      <td>${esc(r.needs || "")}</td><td class="small">${r.created_ts}</td>
      <td>${r.status !== "cancelled" ? `<button class="small danger" data-cx="${r.code}">代取消</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">还没有人报名。把海报发出去，或打开报名页试一下。</td></tr>`}</table></div></div>
  <div class="card"><h2>提醒发件箱 <small>站内信进个人页 · 邮件${ob.smtp ? "已配置 SMTP" : "未配置（生成待发）"} · 日历 .ics</small></h2>
    <div class="note small">后台定时器每 ${ob.scheduler.interval} 秒检查一次到点通知（最近一次 ${esc(ob.scheduler.last_run)}，已运行 ${ob.scheduler.runs} 次）。
      提醒时点：${E.offset_labels.join("、")}，活动结束 1 小时后发反馈邀请。取消或仍在候补的人不会收到提醒。</div>
    <div class="row"><button class="tea" id="btn-sim" ${pend.length ? "" : "disabled"}>立即模拟到点${nextLab ? `（${esc(nextLab.label)}）` : ""}</button>
      <button id="btn-bc">群发通知（如雨天改场）</button></div>
    <div id="simres" class="muted small" style="margin:6px 0"></div>
    <div style="max-height:430px;overflow:auto"><table><tr><th>时间</th><th>类型</th><th>对象</th><th>渠道</th><th>状态</th></tr>
    ${ob.rows.map((o) => `<tr><td class="small" style="white-space:nowrap">${o.status === "pending" ? "计划 " + o.due : o.sent || o.due}${o.simulated ? ` <span class="pill gray">模拟到点</span>` : ""}</td>
      <td>${esc(o.label)}</td><td>${esc(o.name || "")} <span class="small muted">${o.code || ""}</span></td><td>${o.channel}</td>
      <td>${st(o.status)}${o.note ? `<div class="small muted">${esc(o.note)}</div>` : ""}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">暂无</td></tr>`}</table></div></div></div>`;
  $("#btn-close").onclick = async () => { await api(`/api/ev/${CUR.id}/close`, { body: { closed: E.status !== "closed" } }); refreshEvent(); };
  $("#btn-sim").onclick = async () => { const r = await api(`/api/ev/${CUR.id}/simulate`, { body: {} }); toast(r.msg, 5000); await refreshEvent(); };
  $("#btn-bc").onclick = () => broadcastDlg();
  document.querySelectorAll("[data-cx]").forEach((b) => (b.onclick = () => confirmDlg(`代 ${b.dataset.cx} 取消报名？`, "用于报名者电话告知不能来。若其占正式名额，候补第 1 位会自动转正并收到通知。", "确认取消", async () => {
    try { const r = await api(`/api/ev/${CUR.id}/cancel/${b.dataset.cx}`, { body: {} }); toast(r.promoted ? `已取消；候补 ${r.promoted} 自动转正` : "已取消"); refreshEvent(); } catch (e) { toast(e.message); }
  })));
  TIMER = setInterval(async () => { if (TAB === "regs" && !document.querySelector("dialog[open]")) { const n = await api(`/api/ev/${CUR.id}`); if (JSON.stringify(n.counts) !== JSON.stringify(CUR.data.counts)) refreshEvent(); } }, 5000);
}
function confirmDlg(title, text, okLabel, fn, input) {
  const d = $("#dlg");
  d.innerHTML = `<h3 style="margin-top:0">${esc(title)}</h3><p>${esc(text)}</p>${input ? `<input id="dlg-in" placeholder="${esc(input)}">` : ""}
    <div class="row" style="justify-content:flex-end;margin-top:14px"><button id="dlg-no">算了</button><button class="danger solid" id="dlg-ok">${esc(okLabel)}</button></div>`;
  d.showModal(); $("#dlg-no").onclick = () => d.close(); $("#dlg-ok").onclick = async () => { const v = input ? $("#dlg-in").value : null; d.close(); await fn(v); };
}
function broadcastDlg() {
  const d = $("#dlg"), p = CUR.data.plan.event;
  d.innerHTML = `<h3 style="margin-top:0">群发通知给全部正式报名者</h3><label>标题</label><input id="bc-s" value="雨天方案启用：${esc(p.title.slice(0, 12))}">
    <label>内容</label><textarea id="bc-b" rows="4">明天预报有雨，活动照常举行：漫步改为工坊内图片讲解，集合地点改为工坊。时间不变。</textarea>
    <div class="row" style="justify-content:flex-end;margin-top:14px"><button id="dlg-no">算了</button><button class="tea" id="dlg-ok">发送</button></div>`;
  d.showModal(); $("#dlg-no").onclick = () => d.close();
  $("#dlg-ok").onclick = async () => { const r = await api(`/api/ev/${CUR.id}/broadcast`, { body: { subject: $("#bc-s").value, body: $("#bc-b").value } }); d.close(); toast(`已发给 ${r.n} 人`); refreshEvent(); };
}

/* ---------------------------------------------------------------- 签到：摄像头扫码（本机 OpenCV 解码）或输入签到码 */
function tabCheckin() {
  const E = CUR.data;
  if (E.status === "purged") { $("#tab").innerHTML = `<div class="card empty">报名数据已删除，无法签到。</div>`; return; }
  $("#tab").innerHTML = `<div class="scan"><div class="card"><h2>扫参与者个人页上的签到二维码</h2>
    <video id="cam" playsinline muted></video><canvas id="cv" hidden></canvas>
    <div class="row" style="margin-top:8px"><button class="tea" id="btn-cam">打开摄像头</button><span class="muted small" id="camst">画面只在本机解码，不保存</span></div>
    <label for="code-in">或输入 6 位签到码</label><div class="row"><input id="code-in" maxlength="20" style="flex:1;font-size:20px;letter-spacing:4px;text-transform:uppercase" placeholder="例如 K7M2QX">
    <button class="primary" id="btn-code">签到</button></div></div>
    <div><div id="res" class="big-result idle">等待扫码…</div>
    <div class="card" style="margin-top:14px"><h2>签到进度 <small id="ciprog"></small></h2><div id="cilist"></div>
    <div class="row" style="margin-top:8px"><button id="btn-walk">名额内有人未到：候补现场递补 1 位</button></div></div></div></div>`;
  $("#btn-code").onclick = () => doCheckin($("#code-in").value);
  $("#code-in").onkeydown = (e) => { if (e.key === "Enter") doCheckin($("#code-in").value); };
  $("#btn-cam").onclick = startScan;
  $("#btn-walk").onclick = async () => { const r = await api(`/api/ev/${CUR.id}/walkin`, { body: {} }); toast(r.ok ? `候补 ${r.name}（${r.code}）已递补，请其出示签到码` : r.msg); ciList(); };
  ciList();
}
async function ciList() {
  const regs = await api(`/api/ev/${CUR.id}/regs`);
  const conf = regs.filter((r) => r.status === "confirmed"), done = conf.filter((r) => r.checkin_ts);
  $("#ciprog").textContent = `${done.length} / ${conf.length} 人，到场率 ${conf.length ? Math.round((done.length / conf.length) * 1000) / 10 : 0}%`;
  $("#cilist").innerHTML = `<div style="max-height:330px;overflow:auto"><table><tr><th>签到码</th><th>称呼</th><th>协助需求</th><th>签到</th></tr>${conf.map((r) => `<tr><td style="font-family:monospace">${r.code}</td><td>${esc(r.name)}</td><td>${esc(r.needs)}</td><td>${r.checkin_ts ? `<span style="color:var(--ok)">✓ ${r.checkin_ts.slice(6)}</span>` : "—"}</td></tr>`).join("")}</table></div>`;
}
function showRes(r) {
  const el = $("#res");
  el.className = "big-result " + (r.ok ? "ok" : "bad");
  el.innerHTML = `${r.ok ? (r.already ? "⚠ " : "✓ ") : "✗ "}${esc(r.msg)}${r.name ? `<div style="font-size:16px;font-weight:400;margin-top:4px">${esc(r.name)} · ${esc(r.code)}${r.needs ? ` · 需要协助：${esc(r.needs)}` : ""}</div>` : ""}`;
}
async function doCheckin(code) {
  if (!code.trim()) return;
  const r = await api(`/api/ev/${CUR.id}/checkin`, { body: { code } }); showRes(r); $("#code-in").value = ""; ciList();
}
let lastTxt = "", lastAt = 0;
async function startScan() {
  try {
    const s = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: 960 } });
    const v = $("#cam"); v.srcObject = s; await v.play(); SCAN = { s, busy: false };
    $("#camst").textContent = "摄像头已打开：把二维码对准画面";
    const det = "BarcodeDetector" in window ? new BarcodeDetector({ formats: ["qr_code"] }) : null;
    SCAN.iv = setInterval(async () => {
      if (!SCAN || SCAN.busy || !v.videoWidth) return; SCAN.busy = true;
      try {
        let txt = null;
        if (det) { const c = await det.detect(v).catch(() => []); if (c.length) txt = c[0].rawValue; }
        if (txt) { if (txt !== lastTxt || Date.now() - lastAt > 4000) { lastTxt = txt; lastAt = Date.now(); await doCheckin(txt); } }
        else if (!det) {
          const cv = $("#cv"); cv.width = v.videoWidth; cv.height = v.videoHeight; cv.getContext("2d").drawImage(v, 0, 0);
          const blob = await new Promise((res) => cv.toBlob(res, "image/jpeg", 0.8));
          const r = await api(`/api/ev/${CUR.id}/scan`, { body: blob, headers: { "Content-Type": "image/jpeg" } });
          if (r.found && (r.raw !== lastTxt || Date.now() - lastAt > 4000)) { lastTxt = r.raw; lastAt = Date.now(); showRes(r); ciList(); }
        }
      } finally { if (SCAN) SCAN.busy = false; }
    }, 600);
  } catch (e) { $("#camst").textContent = "打不开摄像头（没有摄像头或未授权）：请用下方输入签到码"; }
}
function stopScan() { if (SCAN) { clearInterval(SCAN.iv); SCAN.s.getTracks().forEach((t) => t.stop()); SCAN = null; } }

/* ---------------------------------------------------------------- 小结 */
async function tabSummary() {
  const s = await api(`/api/ev/${CUR.id}/summary`);
  $("#tab").innerHTML = `<div class="posterwrap" style="grid-template-columns:minmax(280px,440px) 1fr"><div><img src="${fileUrl("summary.png")}" alt="活动一页小结"></div>
    <div><div class="card"><h2>活动后一页小结 <small>报名 / 候补 / 到场率 / 取消 / 反馈评分 / 建议；不含个人信息</small></h2>
      <div class="dl"><a href="${fileUrl("summary.pdf")}" target="_blank">下载 PDF</a><a href="${fileUrl("summary.png")}" target="_blank">下载 PNG</a></div>
      <div class="grid3" style="margin-top:10px">
        <div class="kpi"><div class="k">报名</div><div class="v">${s.total_signups}</div><div class="s">正式 ${s.confirmed} / 名额 ${s.capacity}</div></div>
        <div class="kpi b"><div class="k">到场率</div><div class="v">${s.attendance_rate}%</div><div class="s">签到 ${s.checked_in} 人</div></div>
        <div class="kpi"><div class="k">满意度</div><div class="v">${s.rating_avg ?? "—"}</div><div class="s">${s.feedback_n} 份匿名反馈</div></div>
        <div class="kpi"><div class="k">进过候补 / 转正</div><div class="v">${s.ever_waitlisted} / ${s.promoted}</div></div>
        <div class="kpi"><div class="k">取消</div><div class="v">${s.cancelled}</div></div>
        <div class="kpi"><div class="k">提醒已发 / 待发</div><div class="v">${s.msgs_sent} / ${s.msgs_queued}</div></div></div>
      <h2 style="margin-top:14px">下次怎么做</h2><ol style="margin:0;padding-left:20px">${s.suggestions.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>
      <p class="muted small">反馈由报名者在个人页匿名填写（活动结束后或收到反馈邀请后开放），与报名记录不关联。</p></div></div></div>`;
}

/* ---------------------------------------------------------------- 数据与隐私 */
async function tabPrivacy() {
  const E = CUR.data, au = await api(`/api/ev/${CUR.id}/audit`);
  $("#tab").innerHTML = `<div class="grid2"><div class="card"><h2>报名信息只用于本活动</h2>
    <ul style="padding-left:20px;margin-top:0">${E.plan.privacy.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${E.status === "purged" ? `<div class="note ok">已于 ${esc(E.purged_at)} 删除全部报名个人信息与通知内容，只保留统计数字和匿名反馈。</div>` :
      `<div class="note">自动删除时间：<b>${esc(E.purge_at)}</b>（活动结束 ${E.purge_days} 天后，由后台定时器执行）。</div>
      <div class="row"><a class="small" href="/api/ev/${CUR.id}/export.csv?k=${encodeURIComponent(KEYS[CUR.id])}">导出本活动签到名单 CSV（打码，记入审计）</a></div>
      <div class="row" style="margin-top:12px"><button class="danger solid" id="btn-purge">立即删除本活动全部报名信息…</button></div>`}
    <p class="muted small">系统没有“导出全部活动”或“合并名单”的接口；每个活动有自己的管理密钥，A 活动的密钥打不开 B 活动。</p></div>
    <div class="card"><h2>审计日志 <small>谁在什么时候做了什么（不记录手机号）</small></h2><div style="max-height:520px;overflow:auto"><table><tr><th>时间</th><th>操作者</th><th>操作</th><th>详情</th></tr>
    ${au.map((a) => `<tr><td class="small" style="white-space:nowrap">${a.time}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td><td class="small">${esc(a.detail)}</td></tr>`).join("")}</table></div></div></div>`;
  const b = $("#btn-purge");
  if (b) b.onclick = () => confirmDlg("删除本活动全部报名信息？", `将删除 ${E.counts.confirmed + E.counts.waitlist + E.counts.cancelled} 条报名及全部通知内容，不能恢复。删除前自动生成一页小结（只含统计数字）。请输入活动标题前 6 个字「${E.plan.event.title.slice(0, 6)}」确认。`, "确认删除", async (v) => {
    try { const r = await api(`/api/ev/${CUR.id}/purge`, { body: { confirm: v } }); toast(`已删除 ${r.deleted} 条报名`); await loadEvents(); refreshEvent(); } catch (e) { toast(e.message); }
  }, "活动标题前 6 个字");
}

boot();
