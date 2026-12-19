// Guest side of the Ba Gong House concierge. All dynamic text goes in via textContent.
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

const T = {
  zh: {title: '巴公房子 · 住客助手', subtitle: 'Ba Gong House Concierge · 1910', desk: '☎ 联系前台', chatTitle: '问我吧 · 入住、设施、周边、交通、历史',
    inputLabel: '输入问题', send: '发送', privacy: '🔒 本助手不收集证件信息；消息中疑似护照/身份证号会被自动隐藏，不会保存。',
    heroT: '百年红砖里的一晚', heroP: '1910 年俄国茶商巴诺夫兄弟建成的三角形公寓，如今是一座历史风貌酒店。下面每一条史实都标了出处。',
    tabHistory: '历史故事', tabNearby: '周边与交通', tabRules: '住宿须知', footer: '演示作品 · 非酒店官方服务 · 史实来自公开报道，点“出处”可查看原文链接',
    dlgT: '联系前台', dlgP: '前台会收到您和助手的对话记录，并在这里回复您。', room: '房间号（可选）', noteL: '想说的话（可选）',
    dlgNote: '请不要填写护照号、身份证号等证件信息——证件只需在前台当面出示。', cancel: '取消', sendDesk: '发送给前台',
    placeholder: '例如：几点可以入住？ / What time is breakfast?', bot: '巴公房子助手', staff: '前台', you: '我',
    hello: '您好，欢迎入住巴公房子！我可以用中文或英文回答入住、早餐、设施、周边、交通和这栋楼的历史。需要真人帮忙时，随时点右上角“联系前台”。',
    rulesTag: '示例住宿须知（自拟，待酒店确认）', estTag: '距离/用时为估算', srcTag: n => `出处 ${n} 条 ▾`, srcHide: '收起出处',
    suggest: '☎ 让前台帮我办', conf: '匹配度', emergency: '紧急电话（点按拨打）',
    rStatus: {sent: '已送达', accepted: '前台已接单', done: '已处理'}, rTitle: n => `前台工单 #${n}`, rRate: '为这次服务打分', rThanks: '谢谢您的评价！',
    sec: s => `${s} 秒`, waitHint: '前台通常在 1–3 分钟内接单', walk: m => m ? `步行约 ${m} 分钟（估算）` : '就在这里',
    mapNote: '示意图，不按比例；距离为估算，出行前请以地图 App 为准。', lines: '交通路线', histNote: '每句话后的角标对应出处；“出处”展开可看原文链接。资料之间有出入时如实标注。',
    srcBtn: '出处 ▾', transport: [['机场', '地铁 2 号线直达天河机场，江汉路站上下车，约 1 小时（估算）。'], ['汉口站', '地铁 2 号线直达江汉路站。'], ['武汉站', '4 号线 → 洪山广场站同站台换乘 2 号线 → 江汉路站。'], ['武昌站', '4 号线 → 中南路站同站台换乘 2 号线 → 江汉路站。']],
    rulesIntro: '以下为本演示自拟的示例住宿须知，具体以酒店前台确认为准。', handoffOk: '已发送', redacted: '已隐藏证件号'},
  en: {title: 'Ba Gong House · Concierge', subtitle: '巴公房子住客助手 · since 1910', desk: '☎ Talk to front desk', chatTitle: 'Ask me about your stay, the area, getting around, or the house',
    inputLabel: 'Your question', send: 'Send', privacy: '🔒 We never collect ID details. Anything that looks like a passport or ID number is removed automatically and never stored.',
    heroT: 'A night inside 1910 red brick', heroP: 'Built in 1910 by the Russian tea-merchant Panov brothers, this triangular apartment block is now a heritage hotel. Every fact below shows its source.',
    tabHistory: 'History', tabNearby: 'Nearby & transport', tabRules: 'House rules', footer: 'Demo project · not an official hotel service · history from published reports — tap "Sources" for the links',
    dlgT: 'Talk to the front desk', dlgP: 'The desk sees your chat with the assistant and will reply right here.', room: 'Room number (optional)', noteL: 'Anything to add? (optional)',
    dlgNote: 'Please don\'t enter passport or ID numbers — you only need to show your ID in person at the desk.', cancel: 'Cancel', sendDesk: 'Send to front desk',
    placeholder: 'e.g. What time is breakfast? / 几点可以入住？', bot: 'Ba Gong House assistant', staff: 'Front desk', you: 'Me',
    hello: 'Hello and welcome to Ba Gong House! Ask me anything — in English or Chinese — about check-in, breakfast, facilities, the neighbourhood, getting around, or the history of this building. Need a person? Tap "Talk to front desk" any time.',
    rulesTag: 'Sample house rules (drafted for this demo, to be confirmed by the hotel)', estTag: 'Distances/times are estimates', srcTag: n => `Sources (${n}) ▾`, srcHide: 'Hide sources',
    suggest: '☎ Ask the desk to arrange it', conf: 'match', emergency: 'Emergency numbers (tap to call)',
    rStatus: {sent: 'Delivered', accepted: 'Picked up', done: 'Resolved'}, rTitle: n => `Front-desk request #${n}`, rRate: 'Rate this service', rThanks: 'Thank you for your feedback!',
    sec: s => `${s}s`, waitHint: 'The desk usually picks up within 1–3 minutes', walk: m => m ? `about ${m} min walk (est.)` : 'you are here',
    mapNote: 'Schematic, not to scale; walking times are estimates — please check a map app before you go.', lines: 'Getting here', histNote: 'Each superscript number points to a source; open "Sources" for the links. Where sources disagree, we say so.',
    srcBtn: 'Sources ▾', transport: [['Airport', 'Metro Line 2 runs direct to Tianhe Airport from Jianghan Road — about an hour (est.).'], ['Hankou Station', 'Metro Line 2 straight to Jianghan Road.'], ['Wuhan Station', 'Line 4 → Hongshan Square, cross-platform to Line 2 → Jianghan Road.'], ['Wuchang Station', 'Line 4 → Zhongnan Road, cross-platform to Line 2 → Jianghan Road.']],
    rulesIntro: 'These are sample house rules drafted for this demo — the hotel front desk has the final word.', handoffOk: 'Sent', redacted: 'ID removed'},
};

let lang = new URLSearchParams(location.search).get('lang') || localStorage.getItem('bg_lang') || ((navigator.language || 'zh').startsWith('zh') ? 'zh' : 'en');
if (!T[lang]) lang = 'zh';
let sid = localStorage.getItem('bg_sid') || '';
let KB = null, lastId = 0, ticket = null, rated = false;
const seen = new Set();
const t = k => T[lang][k];

async function api(url, body) {
  const r = await fetch(url, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {});
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

function applyLang() {
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  document.querySelectorAll('[data-i]').forEach(e => { const v = T[lang][e.dataset.i]; if (typeof v === 'string') e.textContent = v; });
  $('#q').placeholder = t('placeholder');
  document.querySelectorAll('.langt button').forEach(b => b.setAttribute('aria-pressed', b.dataset.lang === lang));
  if (KB) { renderChips(); renderHistory(); renderNearby(); renderRules(); renderEngine(); }
  renderReceipt();
  const hello = $('#hello'); if (hello) hello.querySelector('.body').textContent = t('hello');
}

function renderEngine() {
  $('#engine').textContent = KB.llm.enabled ? `大模型：${KB.llm.model}` : (lang === 'zh' ? '离线引擎' : 'Offline engine');
}

function renderChips() {
  const c = $('#chips'); c.replaceChildren();
  KB.quick[lang].forEach(q => { const b = el('button', null, q); b.type = 'button'; b.onclick = () => ask(q); c.append(b); });
}

function srcList(sources) {
  const ul = el('ul', 'srclist');
  sources.forEach((s, i) => {
    const li = el('li');
    li.append(el('span', null, `[${i + 1}] ${s.name}`));
    if (s.url) { li.append(document.createTextNode(' — ')); const a = el('a', null, s.url); a.href = s.url; a.target = '_blank'; a.rel = 'noopener'; li.append(a); }
    ul.append(li);
  });
  return ul;
}

function msgBubble(m) {
  const role = m.role, meta = m.meta || {};
  if (role === 'system') return el('div', 'm system', m.text);
  const d = el('div', 'm ' + role);
  if (role !== 'guest') d.append(el('div', 'who', role === 'staff' ? `${t('staff')} · ${meta.staff || ''}` : t('bot')));
  d.append(el('div', 'body', m.text));
  if (role === 'bot') {
    const tags = el('div', 'tags');
    if (meta.rules) tags.append(el('span', 'tag rules', t('rulesTag')));
    if (meta.estimate) tags.append(el('span', 'tag est', t('estTag')));
    const pub = (meta.sources || []).filter(s => s.kind === 'public');
    if (pub.length) {
      const b = el('button', 'tag src', t('srcTag')(pub.length)); b.type = 'button';
      let open = null;
      b.onclick = () => { if (open) { open.remove(); open = null; b.textContent = t('srcTag')(pub.length); } else { open = srcList(pub); d.append(open); b.textContent = t('srcHide'); open.scrollIntoView({block: 'nearest'}); } };
      tags.append(b);
    }
    if (meta.by === 'llm') tags.append(el('span', 'tag', 'AI · ' + (meta.model || '')));
    else if (meta.confidence != null && meta.intent && meta.intent !== 'unknown' && !meta.urgent) tags.append(el('span', 'tag', `${t('conf')} ${Number(meta.confidence).toFixed(1)}`));
    if (tags.childNodes.length) d.append(tags);
    if (meta.suggest_handoff) { const b = el('button', 'inline-desk', t('suggest')); b.type = 'button'; b.onclick = openDesk; d.append(b); }
  }
  return d;
}

function addMsg(m) {
  if (m.id && seen.has(m.id)) return;
  if (m.id) { seen.add(m.id); lastId = Math.max(lastId, m.id); }
  const box = $('#msgs');
  const meta = m.meta || {};
  if (m.role === 'bot' && meta.warning) box.append(el('div', 'warnbox', '⚠ ' + meta.warning));
  box.append(msgBubble(m));
  if (m.role === 'bot' && meta.emergency) {
    const e = el('div', 'emerg'); e.append(el('b', null, '🚨 ' + t('emergency')));
    const nums = el('div', 'nums');
    meta.emergency.forEach(n => { const a = el('a', null, n.num); a.href = 'tel:' + n.num; a.append(el('small', null, lang === 'zh' ? n.zh : n.en)); nums.append(a); });
    e.append(nums); box.append(e);
  }
  box.scrollTop = box.scrollHeight;
}

// 提问：问题和「正在查」占位立即显示（不等后端），请求按提问顺序一条条发，回答不会错位；
// 等待期间暂停轮询，避免同一条消息先被轮询取到又被占位重复显示。
let asking = 0, askQueue = Promise.resolve();
function ask(text) {
  text = (text || '').trim(); if (!text) return Promise.resolve();
  $('#q').value = '';
  const box = $('#msgs');
  const tmpQ = msgBubble({role: 'guest', text});
  const tmpA = msgBubble({role: 'bot', text: lang === 'zh' ? '正在查资料…' : 'Looking it up…'});
  tmpA.style.opacity = '.6'; tmpA.setAttribute('aria-busy', 'true');
  box.append(tmpQ, tmpA); box.scrollTop = box.scrollHeight;
  asking++;
  askQueue = askQueue.then(() => sendAsk(text, tmpQ, tmpA)).finally(() => { asking--; });
  return askQueue;
}
async function sendAsk(text, tmpQ, tmpA) {
  try {
    window.__hist = window.__hist || [];
    const r = await api('/api/chat', {sid, text, lang, history: window.__hist.slice(-6)});
    window.__hist.push({role: 'user', content: text}, {role: 'assistant', content: (r.bot_msg && r.bot_msg.text) || ''});
    window.dispatchEvent(new Event('ai-called'));
    if (r.sid !== sid) { sid = r.sid; localStorage.setItem('bg_sid', sid); }
    tmpQ.remove(); tmpA.remove();
    addMsg(r.guest_msg);
    if (r.answer && r.answer.warning && !r.bot_msg.meta.warning) $('#msgs').append(el('div', 'warnbox', '⚠ ' + r.answer.warning));
    addMsg(r.bot_msg);
    if (r.ticket) { ticket = r.ticket; renderReceipt(); }
  } catch (e) {
    tmpA.remove();          // 问题留在屏幕上，告诉住客这一条没发出去
    $('#msgs').append(el('div', 'warnbox', (lang === 'zh' ? '这条没有发出去，请再发一次或联系前台。' : 'This message was not sent. Please try again or contact the front desk.') + ' (' + String(e.message || e) + ')'));
  }
}

function renderReceipt() {
  const box = $('#receipt');
  if (!ticket) { box.hidden = true; return; }
  box.hidden = false; box.replaceChildren();
  const head = el('div', 'small');
  head.append(el('b', null, t('rTitle')(ticket.id)));
  if (ticket.status === 'sent') head.append(el('span', 'muted', ' · ' + t('waitHint')));
  box.append(head);
  const steps = el('div', 'steps');
  const st = ticket.status, order = ['sent', 'accepted', 'done'];
  const times = {sent: ticket.created, accepted: ticket.accepted, done: ticket.done};
  order.forEach((k, i) => {
    const on = order.indexOf(st) >= i;
    const s = el('div', 'rs' + (on ? ' on' : ''));
    s.append(el('div', 'dot', on ? '✓' : ''));
    s.append(document.createTextNode(t('rStatus')[k]));
    if (on && times[k]) {
      const tm = new Date(times[k] * 1000).toLocaleTimeString(lang === 'zh' ? 'zh-CN' : 'en-GB', {hour: '2-digit', minute: '2-digit', second: '2-digit'});
      const extra = k === 'accepted' && ticket.wait_accept_s != null ? ` · +${t('sec')(ticket.wait_accept_s)}` : (k === 'done' && ticket.handle_s != null ? ` · +${t('sec')(ticket.handle_s)}` : '');
      s.append(el('span', 't', tm + extra));
    }
    steps.append(s);
  });
  box.append(steps);
  if (st === 'done') {
    if (ticket.rating || rated) { box.append(el('div', 'small muted', t('rThanks') + ' ' + '★'.repeat(ticket.rating || 5))); }
    else {
      box.append(el('div', 'small', t('rRate')));
      const stars = el('div', 'stars');
      for (let i = 1; i <= 5; i++) {
        const b = el('button', null, '★'); b.type = 'button'; b.setAttribute('aria-label', `${i} / 5`);
        b.onmouseenter = () => stars.querySelectorAll('button').forEach((x, j) => x.classList.toggle('on', j < i));
        b.onclick = async () => { await api(`/api/ticket/${ticket.id}/rate`, {sid, stars: i}); rated = true; ticket.rating = i; renderReceipt(); };
        stars.append(b);
      }
      box.append(stars);
    }
  }
}

let polling = false;
async function poll() {
  if (!sid || polling || asking) return;
  polling = true;
  try {
    const r = await api(`/api/conv/${sid}?after=${lastId}`);
    r.messages.forEach(addMsg);
    if (r.ticket && (!ticket || r.ticket.id !== ticket.id || r.ticket.status !== ticket.status || r.ticket.rating !== ticket.rating)) { ticket = r.ticket; renderReceipt(); }
  } catch (e) { /* offline for a moment: try again next tick */ }
  polling = false;
}

function openDesk() { $('#dlg').showModal(); $('#room').focus(); }
$('#deskBtn').onclick = openDesk;
$('#dlgCancel').onclick = () => $('#dlg').close();
$('#dlgForm').onsubmit = async ev => {
  ev.preventDefault();
  const r = await api('/api/handoff', {sid, room: $('#room').value, note: $('#note').value, lang});
  if (r.sid !== sid) { sid = r.sid; localStorage.setItem('bg_sid', sid); }
  if (r.warning) $('#msgs').append(el('div', 'warnbox', '⚠ ' + r.warning));
  ticket = r.ticket; rated = false; renderReceipt();
  $('#note').value = ''; $('#dlg').close(); poll();
};

// ------- side panels
function renderHistory() {
  const p = $('#p-history'); p.replaceChildren();
  p.append(el('p', 'small muted', t('histNote')));
  const ids = []; const num = id => { let i = ids.indexOf(id); if (i < 0) { ids.push(id); i = ids.length - 1; } return i + 1; };
  const ul = el('ul', 'tl');
  KB.history.forEach(h => {
    const li = el('li'); li.append(el('div', 'yr', h.year));
    const c = el('div', 'hcard'); c.append(el('h3', null, lang === 'zh' ? h.title_zh : h.title_en));
    const used = [];
    h.lines.forEach(l => {
      const para = el('p', null, lang === 'zh' ? l.zh : l.en);
      const n = num(l.src); if (!used.includes(l.src)) used.push(l.src);
      const s = el('sup', 'cite', `[${n}]`); s.title = KB.sources[l.src].name; para.append(s); c.append(para);
    });
    const b = el('button', 'srcbtn', t('srcBtn')); b.type = 'button';
    let open = null;
    b.onclick = () => {
      if (open) { open.remove(); open = null; b.textContent = t('srcBtn'); return; }
      open = el('ul', 'srclist');
      used.forEach(id => { const s = KB.sources[id]; const li = el('li'); li.append(el('span', null, `[${num(id)}] ${s.name} — `)); const a = el('a', null, s.url); a.href = s.url; a.target = '_blank'; a.rel = 'noopener'; li.append(a); open.append(li); });
      c.append(open); b.textContent = t('srcHide');
    };
    c.append(b); li.append(c); ul.append(li);
  });
  p.append(ul);
}

function renderNearby() {
  const p = $('#p-nearby'); p.replaceChildren();
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg'); svg.setAttribute('viewBox', '0 0 100 62'); svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', t('mapNote'));
  const add = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text) e.textContent = text; svg.append(e); return e; };
  const Y = y => y * 0.62;
  add('rect', {x: 0, y: 0, width: 100, height: 62, fill: '#f4ecdc'});
  add('path', {d: `M101 ${Y(-5)} L64 ${Y(105)}`, stroke: '#9cc3d9', 'stroke-width': 11, fill: 'none'});
  add('path', {d: `M101 ${Y(-5)} L64 ${Y(105)}`, stroke: '#b9d6e6', 'stroke-width': 7, fill: 'none'});
  add('text', {x: 86, y: Y(62), 'font-size': 3.2, fill: '#2d5d8a', transform: `rotate(-70 86 ${Y(62)})`}, lang === 'zh' ? '长江 Yangtze' : 'Yangtze River');
  add('path', {d: `M62 ${Y(-5)} L26 ${Y(105)}`, stroke: '#e0cfb0', 'stroke-width': 2.2});
  add('text', {x: 37, y: Y(70), 'font-size': 2.6, fill: '#8a7556', transform: `rotate(-70 37 ${Y(70)})`}, lang === 'zh' ? '中山大道' : 'Zhongshan Ave');
  add('path', {d: `M52 ${Y(46)} L84 ${Y(28)}`, stroke: '#c9a46a', 'stroke-width': 1.6, 'stroke-dasharray': '1.5 1'});
  add('text', {x: 64, y: Y(34), 'font-size': 2.6, fill: '#8a6430', transform: `rotate(-29 64 ${Y(34)})`}, lang === 'zh' ? '黎黄陂路' : 'Lihuangpi Rd');
  const color = {home: '#3b2416', sight: '#9a3f26', food: '#b8893b', metro: '#2d5d8a'};
  KB.nearby.forEach((n, i) => {
    const r = n.kind === 'home' ? 2.6 : 1.9;
    if (n.kind === 'home') add('path', {d: `M${n.x} ${Y(n.y) - 4} l3.6 6.2 h-7.2z`, fill: '#3b2416', stroke: '#e2b765', 'stroke-width': .6});
    else add('circle', {cx: n.x, cy: Y(n.y), r, fill: color[n.kind], stroke: '#fff', 'stroke-width': .5});
    const label = (lang === 'zh' ? n.zh : n.en).replace(/（.*?）|\(.*?\)/g, '');
    const left = n.id === 'riverside' || n.id === 'jhg';
    add('text', {x: left ? n.x - 3 : n.x + 3, 'text-anchor': left ? 'end' : 'start', y: Y(n.y) + 1, 'font-size': n.kind === 'home' ? 3.1 : 2.6, 'font-weight': n.kind === 'home' ? 700 : 400, fill: '#2b1d14'}, label);
  });
  add('text', {x: 2, y: 60, 'font-size': 2.3, fill: '#6f6155'}, lang === 'zh' ? '示意图 · 不按比例' : 'Schematic · not to scale');
  const mb = el('div', 'mapbox'); mb.append(svg); p.append(mb);
  p.append(el('p', 'small muted', t('mapNote')));
  const ul = el('ul', 'places');
  const tag = {home: lang === 'zh' ? '家' : '◆', sight: lang === 'zh' ? '景' : 'S', food: lang === 'zh' ? '吃' : 'F', metro: 'M'};
  KB.nearby.filter(n => n.kind !== 'home').sort((a, b) => a.walk - b.walk).forEach(n => {
    const li = el('li'); li.append(el('span', 'k ' + n.kind, tag[n.kind]));
    const d = el('div'); d.append(el('b', null, lang === 'zh' ? n.zh : n.en)); d.append(el('div', 'small muted', t('walk')(n.walk)));
    li.append(d); ul.append(li);
  });
  p.append(ul);
  const h3 = el('h3', null, t('lines')); h3.style.cssText = 'font:600 15px var(--serif);margin:14px 0 4px'; p.append(h3);
  const tb = el('table', 'rules');
  t('transport').forEach(([a, b]) => { const tr = el('tr'); tr.append(el('th', null, a)); tr.append(el('td', null, b)); tb.append(tr); });
  p.append(tb);
  const src = el('p', 'small muted', (lang === 'zh' ? '出处：' : 'Sources: ') + ['wiki_l2', 'wiki_jhl', 'maigoo'].map(k => KB.sources[k].name).join('；'));
  p.append(src);
}

function renderRules() {
  const p = $('#p-rules'); p.replaceChildren();
  p.append(el('span', 'stamp', KB.rules_label[lang]));
  p.append(el('p', 'small muted', t('rulesIntro')));
  const tb = el('table', 'rules');
  KB.rules.forEach(r => { const tr = el('tr'); tr.append(el('th', null, lang === 'zh' ? r[0] : r[1])); tr.append(el('td', null, lang === 'zh' ? r[2] : r[3])); tb.append(tr); });
  p.append(tb);
}

document.querySelectorAll('.tabs [role=tab]').forEach(b => b.onclick = () => {
  document.querySelectorAll('.tabs [role=tab]').forEach(x => { x.setAttribute('aria-selected', x === b); $('#' + x.getAttribute('aria-controls')).hidden = x !== b; });
});
document.querySelectorAll('.langt button').forEach(b => b.onclick = () => { lang = b.dataset.lang; localStorage.setItem('bg_lang', lang); applyLang(); });
$('#form').onsubmit = ev => { ev.preventDefault(); ask($('#q').value); };

(async function init() {
  KB = await api('/api/kb');
  const hello = el('div', 'm bot'); hello.id = 'hello'; hello.append(el('div', 'who', t('bot'))); hello.append(el('div', 'body', t('hello')));
  $('#msgs').append(hello);
  applyLang();
  if (sid) {
    try { const r = await api(`/api/conv/${sid}`); r.messages.forEach(addMsg); ticket = r.ticket; renderReceipt(); } catch (e) { /* new visitor */ }
  }
  setInterval(poll, 1500);
})();
