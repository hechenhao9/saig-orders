// Core: API, announcements (aria-live + speech), display prefs, keyboard shortcuts, router, voice input.
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const pad = n => String(n).padStart(2, '0');
const hh = h => `${pad(h)}:00`;

const App = {
  token: localStorage.getItem('s34.token'), role: localStorage.getItem('s34.role'),
  emp: +localStorage.getItem('s34.emp') || null, name: localStorage.getItem('s34.name') || '',
  info: null, lastSpoken: '', shortcuts: [], views: {},
};

async function api(url, opts = {}) {
  const headers = Object.assign({'Content-Type': 'application/json'}, opts.headers || {});
  if (App.token) headers['X-Token'] = App.token;
  const r = await fetch(url, Object.assign({}, opts, {headers, body: opts.body && typeof opts.body !== 'string' ? JSON.stringify(opts.body) : opts.body}));
  if (r.status === 401 && App.token) { logout(true); throw new Error('登录已过期，请重新登录'); }
  const ct = r.headers.get('content-type') || '';
  const data = ct.includes('json') ? await r.json() : await r.text();
  if (!r.ok) throw new Error((data && data.detail) || data || r.statusText);
  return data;
}

// ---------------------------------------------------------------- announce + speak
function nowHM() { const d = new Date(); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; }
function announce(text, {speak = true, title = '播报'} = {}) {
  const box = $('#announcer');
  box.innerHTML = '';                       // clear first so screen readers re-read identical text
  setTimeout(() => {
    box.innerHTML = `<p class="msg"><b>${esc(title)}</b><span>${esc(text)}</span></p>`;
  }, 30);
  App.lastSpoken = text;
  if (speak) say(text);
}
function alertMsg(text) { $('#alerter').textContent = ''; setTimeout(() => { $('#alerter').textContent = text; }, 30); announce(text, {title: '提示'}); }
function say(text) {
  if (!Prefs.get('tts') || !('speechSynthesis' in window)) return;
  try {
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = 'zh-CN'; u.rate = 0.95;
    speechSynthesis.speak(u);
  } catch (e) { /* speech is optional */ }
}

// ---------------------------------------------------------------- display prefs (persisted)
const Prefs = {
  get(k) { return JSON.parse(localStorage.getItem('s34.pref.' + k) || 'null'); },
  set(k, v) { localStorage.setItem('s34.pref.' + k, JSON.stringify(v)); applyPrefs(); },
};
const SCALES = [1, 1.5, 1.75, 2];
function applyPrefs() {
  const sc = Prefs.get('scale') || 1;
  const html = document.documentElement;
  html.classList.toggle('large', sc === 1.5); html.classList.toggle('large2', sc === 1.75); html.classList.toggle('large3', sc === 2);
  document.body.classList.toggle('hc', !!Prefs.get('contrast'));
  $('#btn-large').setAttribute('aria-pressed', sc > 1 ? 'true' : 'false');
  $('#btn-large').textContent = sc > 1 ? `大字 ${Math.round(sc * 100)}%` : '大字';
  $('#btn-contrast').setAttribute('aria-pressed', Prefs.get('contrast') ? 'true' : 'false');
  $('#btn-tts').setAttribute('aria-pressed', Prefs.get('tts') ? 'true' : 'false');
  if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) html.classList.add('reduce-motion');
}
function setScale(dir) {
  const cur = Prefs.get('scale') || 1;
  let i = SCALES.indexOf(cur); if (i < 0) i = 0;
  const nxt = dir === 0 ? (cur > 1 ? 1 : 1.5) : SCALES[Math.max(0, Math.min(SCALES.length - 1, i + dir))];
  Prefs.set('scale', nxt);
  return nxt > 1 ? `已切换到大字，${Math.round(nxt * 100)}%。` : '已恢复正常字号。';
}
function toggleContrast() { Prefs.set('contrast', !Prefs.get('contrast')); return Prefs.get('contrast') ? '已打开高对比。' : '已关闭高对比。'; }
function toggleTTS() { Prefs.set('tts', !Prefs.get('tts')); return Prefs.get('tts') ? '已打开朗读回复。' : '已关闭朗读回复。'; }

// ---------------------------------------------------------------- shortcuts
function shortcut(key, label, fn, scope = 'all') { App.shortcuts.push({key, label, fn, scope}); }
const KEYNAME = {Equal: '+', Minus: '-', Slash: '/'};
function keyLabel(code) { return 'Alt+' + (KEYNAME[code] || code.replace('Key', '').replace('Digit', '')); }
document.addEventListener('keydown', e => {
  if (!e.altKey || e.ctrlKey || e.metaKey) return;
  const sc = App.shortcuts.find(s => s.key === e.code && (s.scope === 'all' || s.scope === App.role));
  if (sc) { e.preventDefault(); sc.fn(); }
});
shortcut('Equal', '放大字体', () => announce(setScale(+1)));
shortcut('Minus', '缩小字体', () => announce(setScale(-1)));
shortcut('KeyC', '高对比 开/关', () => announce(toggleContrast()));
shortcut('KeyN', '朗读回复 开/关', () => announce(toggleTTS(), {speak: true}));
shortcut('KeyH', '帮助：快捷键和语音指令', () => openHelp());

// ---------------------------------------------------------------- router
function setNav(items) {
  const nav = $('#nav');
  if (!items.length) { nav.innerHTML = ''; return; }
  nav.innerHTML = `<ul>${items.map(i => `<li><a href="${i.href}" data-key="${i.key || ''}">${esc(i.label)}${i.kbd ? `<span class="kbd-hint">（${i.kbd}）</span>` : ''}</a></li>`).join('')}</ul>`;
  markNav();
}
function markNav() {
  $$('#nav a').forEach(a => {
    const cur = location.hash === a.getAttribute('href') || (!location.hash && a === $('#nav a'));
    if (cur) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
}
function focusMain(sel) {
  const t = sel ? $(sel) : $('#main h1') || $('#main');
  if (!t) return;
  if (!t.hasAttribute('tabindex')) t.setAttribute('tabindex', '-1');
  t.focus({preventScroll: false});
}
async function route() {
  markNav();
  const h = location.hash || '';
  try {
    if (!App.token) return renderLogin();
    if (App.role === 'manager') return await Manager.route(h);
    return await Employee.route(h);
  } catch (e) { alertMsg('出错了：' + e.message); }
}
window.addEventListener('hashchange', () => { $('#announcer').innerHTML = ''; route(); });

// ---------------------------------------------------------------- login / logout
async function renderLogin() {
  setNav([]);
  document.title = '登录 · 机器人咖啡厅远程上岗';
  $('#who').textContent = ''; $('#btn-logout').hidden = true;
  const people = await api('/api/people');
  $('#main').innerHTML = `
  <div class="login">
    <h1>欢迎回来</h1>
    <p class="muted">请选择身份登录。演示数据中的伙伴均为虚构人物。</p>
    <div class="grid2e">
      <section class="card" aria-labelledby="h-emp">
        <h2 id="h-emp">伙伴登录（员工端）</h2>
        <form id="f-emp">
          <div class="field"><label for="l-who">我的名字</label>
            <select id="l-who" required>${people.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select></div>
          <div class="field"><label for="l-pin">4 位数字 PIN</label>
            <input id="l-pin" class="pin" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{4}" maxlength="4" required aria-describedby="l-hint">
            <small id="l-hint">演示 PIN 均为 1234</small></div>
          <button class="primary" type="submit">登录</button>
        </form>
      </section>
      <section class="card" aria-labelledby="h-mgr">
        <h2 id="h-mgr">店长 / 排班员登录</h2>
        <form id="f-mgr">
          <div class="field"><label for="m-pin">店长 PIN</label>
            <input id="m-pin" class="pin" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" required aria-describedby="m-hint">
            <small id="m-hint">演示 PIN 为 8888</small></div>
          <button class="primary" type="submit">登录管理端</button>
        </form>
      </section>
    </div>
  </div>`;
  const go = async (who, pin) => {
    try {
      const r = await api('/api/login', {method: 'POST', body: {who, pin}});
      Object.assign(App, {token: r.token, role: r.role, emp: r.emp, name: r.name || '店长'});
      localStorage.setItem('s34.token', r.token); localStorage.setItem('s34.role', r.role);
      localStorage.setItem('s34.emp', r.emp || ''); localStorage.setItem('s34.name', App.name);
      location.hash = r.role === 'manager' ? '#/schedule' : '#/duty';
      await route();
      setTimeout(() => announce(`${App.name}，登录成功。`), 150);
    } catch (e) { alertMsg(e.message); }
  };
  $('#f-emp').addEventListener('submit', e => { e.preventDefault(); go($('#l-who').value, $('#l-pin').value); });
  $('#f-mgr').addEventListener('submit', e => { e.preventDefault(); go('manager', $('#m-pin').value); });
  focusMain('#main h1');
}
function logout(silent) {
  ['token', 'role', 'emp', 'name'].forEach(k => localStorage.removeItem('s34.' + k));
  Object.assign(App, {token: null, role: null, emp: null, name: ''});
  if (window.Employee) Employee.stop();
  location.hash = '';
  if (!silent) announce('已退出登录。');
  route();
}
function setWho() {
  $('#who').textContent = App.role === 'manager' ? '店长（演示）' : `${App.name}`;
  $('#btn-logout').hidden = false;
}

// ---------------------------------------------------------------- dialog helper
function openDialog(html, onReady) {
  const d = $('#dlg');
  const back = document.activeElement;
  d.innerHTML = html;
  d.showModal();
  d.addEventListener('close', () => { if (back && back.focus) back.focus(); }, {once: true});
  if (onReady) onReady(d);
  const f = d.querySelector('[autofocus], input, select, button'); if (f) f.focus();
  return d;
}

// ---------------------------------------------------------------- voice input (Web Speech API) + parser via server
const Voice = {
  Rec: window.SpeechRecognition || window.webkitSpeechRecognition || null,
  rec: null, listening: false, handler: null,
  supported() { return !!this.Rec; },
  toggle() {
    if (!this.Rec) { announce('这个浏览器不支持语音识别，请在“输入指令”框里输入，效果相同。'); const i = $('#cmd-input'); if (i) i.focus(); return; }
    if (this.listening) { this.rec.stop(); return; }
    const r = new this.Rec();
    r.lang = 'zh-CN'; r.interimResults = false; r.maxAlternatives = 3;
    r.onstart = () => { this.listening = true; this.ui(); announce('正在听，请说指令。', {speak: false}); };
    r.onend = () => { this.listening = false; this.ui(); };
    r.onerror = e => { this.listening = false; this.ui(); if (e.error !== 'no-speech' && e.error !== 'aborted') announce('没有听清（' + e.error + '），可以再试一次或输入文字。'); };
    r.onresult = e => {
      const alts = [...e.results[0]].map(a => a.transcript);
      if (this.handler) this.handler(alts[0], 'voice', alts);
    };
    this.rec = r; r.start();
  },
  ui() { const b = $('#mic'); if (b) { b.setAttribute('aria-pressed', this.listening ? 'true' : 'false'); b.querySelector('.t').textContent = this.listening ? '正在听…再按一次停止' : '按一下说话'; } },
};

// ---------------------------------------------------------------- help + self check
function shortcutRows() {
  return App.shortcuts.filter(s => s.scope === 'all' || s.scope === App.role)
    .map(s => `<tr><th scope="row"><kbd>${esc(keyLabel(s.key))}</kbd></th><td>${esc(s.label)}</td></tr>`).join('');
}
function helpHTML(idp = 'help', part = 'all') {
  const voice = (App.info && App.info.voice) || [];
  const keys = `
  <h3 id="${idp}-keys">键盘快捷键</h3>
  <div class="table-wrap"><table aria-labelledby="${idp}-keys"><caption>全部快捷键（也可只用 Tab / Shift+Tab / 回车 / 空格操作）</caption>
  <thead><tr><th scope="col">按键</th><th scope="col">作用</th></tr></thead><tbody>${shortcutRows()}
  <tr><th scope="row"><kbd>Tab</kbd></th><td>移到下一个按钮或输入框（焦点有明显蓝框）</td></tr>
  <tr><th scope="row"><kbd>Esc</kbd></th><td>关闭弹窗</td></tr></tbody></table></div>`;
  const vc = `${App.role === 'employee' ? `<h3 id="${idp}-voice">语音 / 文字指令</h3>
  <div class="table-wrap"><table aria-labelledby="${idp}-voice"><caption>说出或输入下面任意一句（相近说法也能听懂）</caption>
  <thead><tr><th scope="col">指令</th><th scope="col">可以这样说</th></tr></thead><tbody>
  ${voice.map(v => `<tr><th scope="row">${esc(v.label)}</th><td>${v.examples.map(esc).join(' / ')}</td></tr>`).join('')}</tbody></table></div>` : ''}`;
  return part === 'keys' ? keys : part === 'voice' ? vc : keys + vc;
}
function openHelp() {
  if (App.role === 'employee' && window.Employee) { Employee.showHelp(); return; }
  openDialog(`<h2 id="dlg-title">帮助：快捷键</h2>${helpHTML('dh')}<div class="row"><button type="button" class="primary" id="dlg-close">关闭</button></div>`,
    d => $('#dlg-close', d).addEventListener('click', () => d.close()));
  announce('已打开帮助。', {speak: false});
}
function renderA11y(target) {
  const r = A11yCheck.run(document);
  window.__a11y = r;
  target.innerHTML = `<p><strong>${r.issues.length === 0 ? '✓ 0 问题' : '✗ ' + r.issues.length + ' 个问题'}</strong>（本页检查 ${r.checked} 个元素，${r.rules.length} 条规则）</p>
  <ul class="a11y-res">${r.rules.map(x => `<li class="${x.issues ? 'fail' : 'pass'}">${esc(x.name)}：${x.issues ? x.issues + ' 处' : '通过'}（${x.count}）</li>`).join('')}</ul>
  ${r.issues.length ? `<ul class="problems">${r.issues.slice(0, 12).map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : ''}`;
  return r;
}

// ---------------------------------------------------------------- boot
async function boot() {
  applyPrefs();
  $('#btn-large').addEventListener('click', () => announce(setScale(0)));
  $('#btn-contrast').addEventListener('click', () => announce(toggleContrast()));
  $('#btn-tts').addEventListener('click', () => announce(toggleTTS()));
  $('#btn-logout').addEventListener('click', () => logout());
  try { App.info = await api('/api/info'); $('#engine-badge').textContent = App.info.engine; } catch (e) { /* offline */ }
  route();
}
document.addEventListener('DOMContentLoaded', boot);
