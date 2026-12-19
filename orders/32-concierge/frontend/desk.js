// Front-desk console: PIN login, live queue (polling), accept / reply / done.
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const ST = {sent: '待接单', accepted: '处理中', done: '已处理'};
const LANG = {zh: '中文', en: 'English'};
let sel = null, data = null, known = new Set(), first = true;
const TPL = {
  zh: ['您好，我是前台，马上为您处理。', '同事 5 分钟内到您房间。', '已为您确认，可以办理。', '抱歉，这个时段已满，可以为您安排其他时间吗？'],
  en: ['Hi, this is the front desk — I\'m on it.', 'A colleague will be at your room within 5 minutes.', 'All confirmed — you\'re set.', 'Sorry, that slot is full. Could another time work for you?'],
};

async function api(url, body) {
  const r = await fetch(url, body !== undefined ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {});
  if (r.status === 401) { showLogin(); throw new Error('401'); }
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

function showLogin() { $('#loginBox').hidden = false; $('#app').hidden = true; $('#pin').focus(); }
$('#loginForm').onsubmit = async ev => {
  ev.preventDefault();
  const r = await fetch('/api/desk/login', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pin: $('#pin').value, staff: $('#staff').value})});
  if (!r.ok) { $('#loginErr').textContent = 'PIN 不正确'; return; }
  $('#loginBox').hidden = true; $('#app').hidden = false; refresh(); qr();
};

const ago = s => s < 60 ? `${Math.round(s)} 秒` : s < 3600 ? `${Math.round(s / 60)} 分钟` : `${Math.round(s / 3600)} 小时`;
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit', second: '2-digit'});

function renderQueue() {
  const q = $('#queue'); q.replaceChildren();
  if (!data.tickets.length) q.append(el('div', 'empty', '暂无工单。住客点“联系前台”或助手无法回答时，工单会出现在这里。'));
  data.tickets.forEach(tk => {
    const b = el('button', `tk ${tk.status}` + (tk.urgent && tk.status !== 'done' ? ' urgent' : '')); b.type = 'button';
    if (sel === tk.id) b.setAttribute('aria-current', 'true');
    if (!first && !known.has(tk.id)) b.classList.add('flash');
    const r1 = el('div', 'r1'); r1.append(el('b', null, `#${tk.id}`));
    r1.append(el('span', 'pill ' + (tk.urgent && tk.status !== 'done' ? 'urgent' : tk.status), tk.urgent && tk.status !== 'done' ? '紧急' : ST[tk.status]));
    r1.append(el('span', null, tk.room ? `房间 ${tk.room}` : '未填房号'));
    r1.append(el('span', 'muted', LANG[tk.lang] || ''));
    b.append(r1);
    b.append(el('div', 'sum', `${tk.reason}：${tk.summary || ''}`));
    const r3 = el('div', 'r3');
    r3.append(el('span', null, `创建 ${hhmm(tk.created)}`));
    if (tk.status === 'sent') r3.append(el('span', null, `已等待 ${ago(data.now - tk.created)}`));
    if (tk.wait_accept_s != null) r3.append(el('span', null, `接单 ${tk.wait_accept_s} 秒`));
    if (tk.handle_s != null) r3.append(el('span', null, `办结 ${ago(tk.handle_s)}`));
    if (tk.rating) r3.append(el('span', null, '★'.repeat(tk.rating)));
    b.append(r3);
    b.onclick = () => { sel = tk.id; renderQueue(); renderDetail(); };
    q.append(b);
    known.add(tk.id);
  });
  first = false;
}

// 详情区当前显示的工单：编号、状态、是否紧急、对话条数。用来判断只换对话区够不够。
let shown = null;

function buildContext(tk) {
  const ctx = el('div', 'ctx');
  tk.context.forEach(m => {
    const d = el('div', 'm ' + m.role);
    const who = {guest: '住客', bot: '助手', staff: '前台', system: '系统'}[m.role];
    if (m.role !== 'system') d.append(el('div', 'who', who + (m.meta && m.meta.intent ? ` · 意图 ${m.meta.intent}` : '')));
    d.append(el('div', null, m.text));
    if (m.meta && m.meta.redacted) d.append(el('div', 'ts', `🔒 已自动隐藏 ${m.meta.redacted} 处疑似证件号`));
    d.append(el('div', 'ts', hhmm(m.ts)));
    ctx.append(d);
  });
  return ctx;
}

// 前台正在回复框里打字时只换对话区：回复框不重建，草稿、光标和输入法的候选词都不受影响，
// 刚发出的回复和住客新发来的消息照常出现。工单换了、状态变了或转为紧急时仍整块重画。
function renderContext() {
  const tk = data.tickets.find(x => x.id === sel), old = $('#detail .ctx');
  if (!tk || !old || !shown || shown.id !== tk.id || shown.status !== tk.status || shown.urgent !== !!tk.urgent) return renderDetail();
  if (shown.n === tk.context.length) return;
  const ctx = buildContext(tk);
  old.replaceWith(ctx);
  ctx.scrollTop = ctx.scrollHeight;
  shown.n = tk.context.length;
}

function renderDetail() {
  const box = $('#detail');
  const tk = data.tickets.find(x => x.id === sel);
  if (!tk) { shown = null; box.replaceChildren(el('div', 'empty', '← 选择一张工单')); return; }
  const keepDraft = $('#rtext') ? $('#rtext').value : '';
  const hadFocus = document.activeElement && document.activeElement.id === 'rtext';
  box.replaceChildren();
  const h = el('div', 'dhead');
  h.append(el('h2', null, `#${tk.id} · ${tk.reason}`));
  h.append(el('span', 'pill ' + tk.status, ST[tk.status]));
  h.append(el('span', 'small', tk.room ? `房间 ${tk.room}` : '未填房号'));
  h.append(el('span', 'small muted', `语言：${LANG[tk.lang] || '—'}${tk.staff ? ' · 接单：' + tk.staff : ''}`));
  if (tk.status === 'sent') { const a = el('button', 'primary', '接单'); a.type = 'button'; a.onclick = () => act(`/api/desk/tickets/${tk.id}/accept`); h.append(a); }
  if (tk.status !== 'done') { const d = el('button', null, '✓ 标记已处理'); d.type = 'button'; d.onclick = () => act(`/api/desk/tickets/${tk.id}/done`); h.append(d); }
  box.append(h);
  if (tk.urgent && tk.status !== 'done') {
    const w = el('div', 'emerg'); w.style.margin = '10px 16px 0';
    w.append(el('b', null, `🚨 紧急工单（${tk.reason}）：住客端已显示 120 / 119 / 110。请立即电话联系或到场，必要时代为报警/呼叫急救。`));
    box.append(w);
  }
  const ctx = buildContext(tk);
  box.append(ctx);
  if (tk.status !== 'done') {
    const tpl = el('div', 'tpl');
    (TPL[tk.lang] || TPL.zh).forEach(s => { const b = el('button', null, s); b.type = 'button'; b.onclick = () => { $('#rtext').value = s; $('#rtext').focus(); }; tpl.append(b); });
    box.append(tpl);
    const f = el('form', 'reply');
    const lab = el('label', 'sr', '回复住客'); lab.htmlFor = 'rtext';
    const inp = el('input'); inp.id = 'rtext'; inp.maxLength = 600; inp.placeholder = tk.lang === 'en' ? '用英文回复住客（住客端即时显示）' : '回复住客（住客端即时显示）';
    inp.value = keepDraft;
    const s = el('button', 'primary', '发送'); s.type = 'submit';
    f.append(lab, inp, s);
    f.onsubmit = async ev => { ev.preventDefault(); const v = inp.value.trim(); if (!v) return; inp.value = ''; await act(`/api/desk/tickets/${tk.id}/reply`, {text: v}); };
    box.append(f);
    if (hadFocus) inp.focus();
  }
  ctx.scrollTop = ctx.scrollHeight;
  shown = {id: tk.id, status: tk.status, urgent: !!tk.urgent, n: tk.context.length};
}

async function act(url, body) { await api(url, body || {}); await refresh(); }

function renderKpis() {
  const s = data.stats;
  $('#k-new').textContent = data.tickets.filter(t => t.status === 'sent').length;
  $('#k-doing').textContent = data.tickets.filter(t => t.status === 'accepted').length;
  $('#k-acc').textContent = s.avg_accept_s != null ? `${s.avg_accept_s} 秒` : '—';
  $('#k-rate').textContent = `${s.done} / ${s.avg_rating != null ? s.avg_rating + '★' : '—'}`;
  $('#who').textContent = data.staff;
  const n = data.tickets.filter(t => t.status === 'sent').length;
  document.title = (n ? `(${n}) ` : '') + '前台工作台 · 巴公房子';
}

let busy = false;
async function refresh() {
  if (busy) return; busy = true;
  try {
    const typing = document.activeElement && document.activeElement.id === 'rtext';
    data = await api('/api/desk/tickets');
    $('#loginBox').hidden = true; $('#app').hidden = false;
    if (sel == null && data.tickets.length) sel = data.tickets[0].id;
    renderKpis(); renderQueue();
    if (typing) renderContext(); else renderDetail();
    $('#live').textContent = '● 实时 ' + new Date().toLocaleTimeString('zh-CN');
  } catch (e) { /* 401 handled */ }
  busy = false;
}

async function qr() {
  for (const [k, id] of [['desk', 'qrDesk'], ['guest', 'qrGuest']]) {
    const r = await api(`/api/qr?target=${k}`);
    const holder = $('#' + id);
    holder.innerHTML = r.svg;            // svg generated server-side by segno from our own URL
    $('#' + id + 'U').textContent = r.url;
    if (k === 'desk') $('#qrHint').textContent = r.lan_open ? '手机连同一 Wi-Fi 扫码即可。' : '提示：用 SAIG_HOST=0.0.0.0 启动后，手机连同一 Wi-Fi 扫码可用。';
  }
}

(async function init() {
  try { await api('/api/desk/tickets'); $('#app').hidden = false; refresh(); qr(); } catch (e) { showLogin(); }
  setInterval(refresh, 1500);
})();
