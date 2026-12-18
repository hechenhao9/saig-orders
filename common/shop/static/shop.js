// Shared helpers for the shop's pages.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const yuan = c => { const v = (c / 100).toFixed(2).replace(/\.?0+$/, ''); return v; };
const fmtTime = ts => { const d = new Date(ts * 1000); return d.toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false}); };
const fmtDate = ts => { const d = new Date(ts * 1000); return `${d.getMonth()+1}月${d.getDate()}日 ` + d.toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit', hour12: false}); };
async function api(path, body, method) {
  const opt = {method: method || (body === undefined ? 'GET' : 'POST'), headers: {}};
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  if (r.status === 401 && !location.pathname.startsWith('/m')) { location.href = '/login?next=' + encodeURIComponent(location.pathname); throw new Error('未登录'); }
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) { const msg = (data && data.detail) ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : ('出错了 ' + r.status); const e = new Error(msg); e.status = r.status; e.data = data; throw e; }
  return data;
}
function toast(msg, ms = 2200) {
  let t = $('#toast'); if (!t) { t = document.createElement('div'); t.id = 'toast'; document.body.appendChild(t); }
  t.textContent = msg; t.style.display = 'block'; clearTimeout(t._h); t._h = setTimeout(() => t.style.display = 'none', ms);
}
// Owner pages: inject the top bar with links to every module.
async function ownerBar(active) {
  const bar = document.createElement('div'); bar.className = 'topbar noprint';
  bar.innerHTML = `<a class="brand" href="/admin">陶仙居 · 小店后台</a><nav id="mods"></nav><div class="right"><span id="clock"></span><button id="logout">退出</button></div>`;
  document.body.prepend(bar);
  $('#logout', bar).onclick = async () => { await api('/api/auth/logout', {}); location.href = '/login'; };
  const tick = () => $('#clock', bar).textContent = new Date().toLocaleString('zh-CN', {hour12: false, month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'});
  tick(); setInterval(tick, 20000);
  try {
    const o = await api('/api/admin/overview');
    // 差评即时提醒：任何店主页面开着都能收到（#19）
    if (o.modules.some(m => m.no === '19') && !window.__reviewAlert) { const sc = document.createElement('script'); sc.src = '/o/19/alert.js'; document.body.appendChild(sc); }
    $('#mods', bar).innerHTML = `<a href="/admin" class="${active==='home'?'on':''}">总览</a>` + o.modules.map(m => `<a href="${m.url}" class="${active===m.no?'on':''}">${esc(m.title)}</a>`).join('') + `<a href="/admin/menu" class="${active==='menu'?'on':''}">菜单</a>`;
    return o;
  } catch (e) { return null; }
}
// Server-sent events with auto-reconnect.
function listen(url, onmsg, onstate) {
  let es;
  const open = () => {
    es = new EventSource(url);
    es.onopen = () => onstate && onstate(true);
    es.onmessage = ev => { try { onmsg(JSON.parse(ev.data)); } catch (e) { console.error(e); } };
    es.onerror = () => { onstate && onstate(false); es.close(); setTimeout(open, 2000); };
  };
  open();
}
function beep(times = 2) {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    for (let i = 0; i < times; i++) {
      const o = ctx.createOscillator(), g = ctx.createGain(); o.connect(g); g.connect(ctx.destination);
      o.frequency.value = 880; g.gain.setValueAtTime(0.25, ctx.currentTime + i * 0.35);
      g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.35 + 0.3);
      o.start(ctx.currentTime + i * 0.35); o.stop(ctx.currentTime + i * 0.35 + 0.31);
    }
  } catch (e) {}
}
function say(text, rate = 1) {
  if (!('speechSynthesis' in window)) return false;
  const u = new SpeechSynthesisUtterance(text); u.lang = 'zh-CN'; u.rate = rate;
  speechSynthesis.cancel(); speechSynthesis.speak(u); return true;
}
