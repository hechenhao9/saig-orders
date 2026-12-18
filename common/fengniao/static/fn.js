// 蜂鸟活动工作台 shared front-end: nav bar, current project, fetch helpers, toast.
const FN = {};
FN.pages = [['plan', '#26 活动方案'], ['quote', '#27 报价核算'], ['site', '#28 施工打卡'], ['print', '#29 印刷文件']];
FN.$ = (s, r = document) => r.querySelector(s);
FN.esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
FN.api = async (url, opts = {}) => {
  const r = await fetch(url, opts);
  if (!r.ok) { let t = await r.text(); try { t = JSON.parse(t).detail || t; } catch (e) {} throw new Error(t); }
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r;
};
FN.post = (url, body, method = 'POST') => FN.api(url, {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
FN.yuan = fen => (fen < 0 ? '-' : '') + (Math.abs(fen) / 100).toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
FN.toast = (msg, ms = 2600) => {
  let t = FN.$('.toast'); if (!t) { t = document.createElement('div'); t.className = 'toast'; document.body.appendChild(t); }
  t.textContent = msg; t.classList.add('show'); clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove('show'), ms);
};
FN.pid = () => new URLSearchParams(location.search).get('p') || localStorage.getItem('fn_pid') || 'demo-saig-hall';
FN.setPid = pid => { localStorage.setItem('fn_pid', pid); };
// Render the shared header. onProject(pid) is called on load and whenever the project changes.
FN.header = async (active, subtitle, onProject) => {
  const h = document.createElement('header'); h.className = 'fn';
  h.innerHTML = `<span class="brand">蜂鸟活动工作台<small>${FN.esc(subtitle || '')}</small></span>
    <nav>${FN.pages.map(([k, n]) => `<a href="/${k}" class="${k === active ? 'on' : ''}">${n}</a>`).join('')}</nav>
    <span class="proj">当前项目 <select id="fn-proj"></select></span>`;
  document.body.prepend(h);
  const sel = FN.$('#fn-proj');
  const list = await FN.api('/api/projects');
  let pid = FN.pid();
  if (!list.find(p => p.id === pid) && list.length) pid = list[0].id;
  sel.innerHTML = list.map(p => `<option value="${FN.esc(p.id)}">${FN.esc(p.name)} · ${FN.esc(p.venue)}</option>`).join('');
  sel.value = pid; FN.setPid(pid);
  sel.onchange = () => { FN.setPid(sel.value); onProject && onProject(sel.value); };
  FN.refreshProjects = async (select) => {
    const l = await FN.api('/api/projects');
    sel.innerHTML = l.map(p => `<option value="${FN.esc(p.id)}">${FN.esc(p.name)} · ${FN.esc(p.venue)}</option>`).join('');
    if (select) { sel.value = select; FN.setPid(select); }
  };
  onProject && onProject(pid);
  return pid;
};
