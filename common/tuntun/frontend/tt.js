// 共用小工具：接口、事件流、豚豚头像（自绘示意形象，仅用于本题，不得商用）
const $ = (s, el = document) => el.querySelector(s), $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
async function api(path, body, method) {
  const r = await fetch(path, body === undefined ? {method: method || 'GET'} : {method: method || 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const t = await r.text(); let j; try { j = JSON.parse(t) } catch { j = t }
  if (!r.ok) { const m = (j && j.detail) || t; toast('⚠ ' + m); throw new Error(m) }
  return j;
}
function toast(m) { let t = $('.toast'); if (!t) { t = document.createElement('div'); t.className = 'toast'; document.body.appendChild(t) } t.textContent = m; t.classList.add('on'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('on'), 2600) }
function stream(as, onEvent) {
  let es, alive = true, last = 0;
  const open = () => { es = new EventSource(`/api/stream?as=${encodeURIComponent(as)}&after=${last}`); es.onmessage = e => { const d = JSON.parse(e.data); last = d.seq; onEvent(d) }; es.onerror = () => { es.close(); if (alive) setTimeout(open, 1500) } };
  open(); return () => { alive = false; es && es.close() };
}
const PCOL = {yuanqi: '#ff8a3d', wenrou: '#e46fa1', kuku: '#3d7bff'}, PNAME = {yuanqi: '元气豚', wenrou: '温柔豚', kuku: '酷酷豚'};
function ttAvatar(p = 'yuanqi', size = 40) {
  const c = PCOL[p] || '#999';
  const eyes = p === 'kuku'
    ? `<rect x="27" y="40" width="20" height="11" rx="4" fill="#222"/><rect x="53" y="40" width="20" height="11" rx="4" fill="#222"/><rect x="46" y="43" width="8" height="3" fill="#222"/><rect x="30" y="42" width="6" height="3" rx="1" fill="#fff" opacity=".6"/>`
    : p === 'wenrou'
      ? `<path d="M30 46 q6 -6 12 0" stroke="#3a2a2a" stroke-width="3" fill="none" stroke-linecap="round"/><path d="M58 46 q6 -6 12 0" stroke="#3a2a2a" stroke-width="3" fill="none" stroke-linecap="round"/><ellipse cx="28" cy="57" rx="6" ry="3.5" fill="#ff9fbf" opacity=".8"/><ellipse cx="72" cy="57" rx="6" ry="3.5" fill="#ff9fbf" opacity=".8"/>`
      : `<circle cx="36" cy="45" r="5.5" fill="#2b1d1d"/><circle cx="64" cy="45" r="5.5" fill="#2b1d1d"/><circle cx="38" cy="43" r="2" fill="#fff"/><circle cx="66" cy="43" r="2" fill="#fff"/><path d="M80 18 l3 6 6 1 -5 4 1 6 -5 -3 -5 3 1 -6 -5 -4 6 -1z" fill="#ffc83d"/>`;
  const mouth = p === 'kuku' ? `<path d="M44 74 h12" stroke="#3a2a2a" stroke-width="2.5" stroke-linecap="round"/>` : `<path d="M42 72 q8 7 16 0" stroke="#3a2a2a" stroke-width="2.5" fill="none" stroke-linecap="round"/>`;
  return `<svg width="${size}" height="${size}" viewBox="0 0 100 100" aria-label="${PNAME[p]}"><path d="M18 30 L14 8 L36 20z" fill="#ffb3c7" stroke="#e98aa6" stroke-width="2"/><path d="M82 30 L86 8 L64 20z" fill="#ffb3c7" stroke="#e98aa6" stroke-width="2"/>
  <circle cx="50" cy="52" r="38" fill="#ffc9d6" stroke="#e98aa6" stroke-width="2.5"/>${eyes}<ellipse cx="50" cy="61" rx="13" ry="9" fill="#ff9fb6" stroke="#e98aa6" stroke-width="2"/><ellipse cx="45" cy="61" rx="2.4" ry="3.2" fill="#c0607a"/><ellipse cx="55" cy="61" rx="2.4" ry="3.2" fill="#c0607a"/>${mouth}
  <path d="M22 84 q28 14 56 0 l-4 8 q-24 10 -48 0z" fill="${c}"/></svg>`;
}
function topNav(active) {
  const items = [['/', '首页'], ['/demo', '#11 三机演示'], ['/protocol', '#11 协议'], ['/privacy', '#12 授权与隐私'], ['/escrow', '#13 担保结算'], ['/credit', '#14 信用'], ['/match', '#15 匹配'], ['/diary', '#16 性格与日记']];
  return `<div class="top"><div class="brand">${ttAvatar('yuanqi', 30)}豚豚互助 <span class="pill">虚构校园 · 虚拟积分</span></div><nav>${items.map(([h, t]) => `<a href="${h}" class="${h === active ? 'on' : ''}">${t}</a>`).join('')}</nav></div>`;
}
let TT_OFF = 0; fetch('/api/info').then(r => r.json()).then(j => { TT_OFF = j.clock_offset || 0 }).catch(() => {});
const hm = ts => new Date((ts + TT_OFF) * 1000).toLocaleTimeString('zh-CN', {timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', hour12: false});
const STATE_CN = {draft: '待主人确认', matching: '找人中', negotiating: '商量中', assigned: '已接单', picked_up: '已取到', on_the_way: '在路上', delivered: '已送达', completed: '已完成', expired: '已过期退回', cancelled: '已取消', disputed: '争议中', resolved: '已裁定'};
const STATE_PILL = s => `<span class="pill ${['completed', 'resolved'].includes(s) ? 'ok' : ['expired', 'cancelled'].includes(s) ? '' : s === 'disputed' ? 'bad' : 'pri'}">${STATE_CN[s] || s}</span>`;
const TYPE_CN = {'task.offer': '发邀请', 'task.decline': '婉拒', 'task.accept': '接单', 'nego.propose': '提条件', 'nego.agree': '确认条款', 'task.confirm': '成交', 'task.withdraw': '撤回', 'status.update': '进度', 'info.request': '打听', 'info.reply': '回答', 'chat.say': '对话', 'dispute.open': '争议', 'rating.submit': '互评', 'protocol.error': '错误'};
