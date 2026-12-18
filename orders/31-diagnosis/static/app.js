// #31 企业 AI 转型快速诊断 — front end (vanilla JS, no CDN).
const $ = s => document.querySelector(s);
const api = async (url, opts = {}) => {
  const r = await fetch(url, opts);
  if (!r.ok) { let m = await r.text(); try { m = JSON.parse(m).detail || m; } catch (e) {} throw new Error(m); }
  return r.json();
};
const post = (url, body) => api(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const money = x => '¥' + Math.round(x).toLocaleString('en-US');
const wan = x => x >= 10000 ? (x / 10000).toFixed(1) + ' 万' : Math.round(x) + ' 元';
const mmss = s => { s = Math.max(0, Math.floor(s)); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };

const FACT_NAMES = {industry: '行业', size: '规模', flows: '环节', pains: '耗时事项', data: '数据', it: 'IT', owner: '牵头人', compliance: '敏感信息', budget: '预算', timeline: '节奏'};
let S = {sid: null, t0: null, q: null, sel: [], facts: {}, timer: null, done: false, busy: false};

// ---------------- tabs
document.querySelectorAll('.tabs button').forEach(b => b.addEventListener('click', () => showTab(b.dataset.tab)));
function showTab(name) {
  document.querySelectorAll('.tabs button').forEach(b => b.setAttribute('aria-selected', b.dataset.tab === name));
  document.querySelectorAll('.panel').forEach(p => p.hidden = p.id !== 'p-' + name);
  if (name === 'history') loadReports();
  if (name === 'settings') loadSettings();
  location.hash = name;
}

// ---------------- chat
function add(who, html, cls = '') {
  const d = document.createElement('div');
  d.className = 'msg ' + who;
  d.innerHTML = `<span class="av" aria-hidden="true">${who === 'bot' ? '顾问' : '客户'}</span><div class="bubble ${cls}">${html}</div>`;
  $('#log').appendChild(d);
  $('#log').scrollTop = $('#log').scrollHeight;
  return d;
}

function tick() {
  if (!S.t0) return;
  const s = (Date.now() - S.t0) / 1000;
  $('#timer').textContent = mmss(s);
  $('#timer').classList.toggle('late', s > 15 * 60);
  if (s > 15 * 60 && !S.done) $('#timer-note').textContent = '已超过 15 分钟：可点「直接出报告」，未答问题按保守假设处理。';
}

function showQuestion(q, ack) {
  S.q = q; S.sel = [...(q.preselect || [])];
  $('#qno').textContent = `第 ${q.n}/${q.total} 问`;
  $('#bar').style.width = ((q.n - 1) / q.total * 100) + '%';
  $('#bar-wrap').setAttribute('aria-valuenow', q.n - 1); $('#bar-wrap').setAttribute('aria-valuemax', q.total);
  add('bot', (ack ? `<span class="ack">${esc(ack)}</span>` : '') + `<span class="qn">${q.n}/${q.total}</span>${esc(q.text)}`);
  const box = $('#chips'); box.innerHTML = '';
  q.options.forEach(o => {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'chip'; b.textContent = o.label; b.dataset.v = o.value;
    b.setAttribute('aria-pressed', S.sel.includes(o.value));
    b.addEventListener('click', () => pick(o.value, b));
    box.appendChild(b);
  });
  if (q.multi > 1) {
    const ok = document.createElement('button');
    ok.type = 'button'; ok.className = 'chip ok'; ok.id = 'b-ok'; ok.textContent = q.multi >= 9 ? '确定（可多选）' : `确定（最多 ${q.multi} 项）`;
    ok.addEventListener('click', () => { if (S.sel.length) answer({values: S.sel}); });
    box.appendChild(ok);
  }
  $('#b-finish').disabled = !q.can_finish;
  $('#b-back').disabled = q.n <= 1;
  $('#txt').focus({preventScroll: true});
}

function pick(v, btn) {
  if (S.busy) return;
  if (S.q.multi === 1) return answer({values: [v]});
  if (S.sel.includes(v)) S.sel = S.sel.filter(x => x !== v);
  else if (S.sel.length < S.q.multi) S.sel.push(v);
  document.querySelectorAll('#chips .chip[data-v]').forEach(b => b.setAttribute('aria-pressed', S.sel.includes(b.dataset.v)));
}

async function answer(body) {
  if (S.busy || !S.q) return;
  S.busy = true;
  const labels = (body.values || []).map(v => (S.q.options.find(o => o.value === v) || {}).label).filter(Boolean);
  add('user', esc(body.text || labels.join('、')));
  try {
    const r = await post(`/api/session/${S.sid}/answer`, {key: S.q.key, values: body.values || [], text: body.text || ''});
    if (r.clarify) { add('bot', esc(r.clarify), 'warn'); S.busy = false; return; }
    S.facts[S.q.key] = r.understood;
    renderFacts();
    if (body.text) add('bot', `我理解为：<b>${esc(r.understood)}</b>`);
    S.busy = false;
    if (r.done) { $('#bar').style.width = '100%'; await finish(r.ack); }
    else showQuestion(r.question, r.ack);
  } catch (e) { add('bot', '出错了：' + esc(e.message), 'warn'); S.busy = false; }
}

function renderFacts() {
  const keys = Object.keys(FACT_NAMES).filter(k => S.facts[k]);
  $('#facts').innerHTML = keys.length ? keys.map(k => `<dt>${FACT_NAMES[k]}</dt><dd>${esc(S.facts[k])}</dd>`).join('') : '<dd class="muted">回答后会显示在这里</dd>';
}

async function finish(ack) {
  if (S.done) return;
  S.busy = true;
  $('#composer').hidden = true;
  add('bot', (ack ? `<span class="ack">${esc(ack)}</span>` : '') + '正在生成诊断报告…');
  try {
    const r = await post(`/api/session/${S.sid}/finish`);
    S.done = true; clearInterval(S.timer); tick();
    const rep = await api(`/api/reports/${r.report_id}`);
    const rec = rep.recs.map(x => `<li>试点 ${x.rank}：${esc(x.name)}（${money(x.price.total_lo)}–${money(x.price.total_hi)}）</li>`).join('');
    add('bot', `<b>诊断报告已生成。</b>从开始到出报告用时 <b>${Math.floor(r.duration_sec / 60)} 分 ${String(Math.round(r.duration_sec % 60)).padStart(2, '0')} 秒</b>，共 ${rep.question_count} 问，引擎计算 ${r.engine_ms} 毫秒。<br>
      成熟度：<b>${esc(rep.maturity.level)}（${rep.maturity.avg}/5）</b>。建议的 3 个智能体：<ol style="margin:4px 0 0;padding-left:20px">${rec}</ol>
      <div class="acts"><a href="/report/${r.report_id}">查看完整报告</a><a class="sec" href="/api/reports/${r.report_id}/download.pdf">下载 PDF</a>
      <a class="sec" href="/api/reports/${r.report_id}/download.html">下载 HTML</a><a class="sec" href="/api/reports/${r.report_id}/download.docx">下载 Word</a>
      <a class="sec" href="#" id="again">再诊断一家</a></div>`, 'done');
    $('#again').addEventListener('click', e => { e.preventDefault(); location.reload(); });
    $('#qno').textContent = '已出报告';
    $('#b-finish').disabled = true; $('#b-back').disabled = true;
  } catch (e) { add('bot', '生成失败：' + esc(e.message), 'warn'); $('#composer').hidden = false; }
  S.busy = false;
}

$('#b-start').addEventListener('click', start);
$('#company').addEventListener('keydown', e => { if (e.key === 'Enter') start(); });
async function start() {
  const r = await post('/api/session', {company: $('#company').value.trim()});
  S.sid = r.id; S.t0 = Date.now();
  S.timer = setInterval(tick, 500);
  $('#start').hidden = true; $('#composer').hidden = false;
  if ($('#company').value.trim()) S.facts._c = 1;
  showQuestion(r.question);
}

$('#f-text').addEventListener('submit', e => {
  e.preventDefault();
  const t = $('#txt').value.trim();
  if (!t) { if (S.sel.length) answer({values: S.sel}); return; }
  $('#txt').value = '';
  answer({text: t, values: S.q && S.q.multi > 1 ? S.sel : []});
});
$('#b-finish').addEventListener('click', () => finish('好的，剩下的问题按保守假设处理，我直接出报告。'));
$('#b-back').addEventListener('click', async () => {
  if (S.busy) return;
  const r = await post(`/api/session/${S.sid}/back`);
  const keep = r.answers || {};
  Object.keys(S.facts).forEach(k => { if (!(k in keep)) delete S.facts[k]; });
  renderFacts();
  add('bot', '好的，回到上一个问题。', '');
  showQuestion(r.question);
});

// ---------------- history
async function loadReports() {
  const rows = await api('/api/reports');
  $('#t-reports tbody').innerHTML = rows.map(r => `<tr>
    <td>${r.id}</td><td>${esc(r.company)}${r.sample ? '<span class="tagf">虚构样例</span>' : ''}</td><td>${esc(r.industry)}</td>
    <td>${r.sample ? '脚本回放' : (r.duration != null ? mmss(r.duration) : '—')}</td>
    <td class="num">${wan(r.first_lo)}–${wan(r.first_hi)}</td><td class="num">${wan(r.total_lo)}–${wan(r.total_hi)}</td>
    <td class="links"><a href="/api/reports/${r.id}/download.pdf">PDF</a><a href="/api/reports/${r.id}/download.html">HTML</a><a href="/api/reports/${r.id}/download.docx">Word</a><a href="/api/reports/${r.id}/download.md">MD</a></td>
    <td class="links"><a href="/report/${r.id}">查看</a><a href="#" data-regen="${r.id}">按当前单价重算</a>${r.sample ? '' : `<a href="#" data-del="${r.id}">删除</a>`}</td></tr>`).join('');
  document.querySelectorAll('[data-regen]').forEach(a => a.addEventListener('click', async e => { e.preventDefault(); await post(`/api/reports/${a.dataset.regen}/regenerate`); loadReports(); }));
  document.querySelectorAll('[data-del]').forEach(a => a.addEventListener('click', async e => {
    e.preventDefault(); if (!confirm('删除这份报告？')) return;
    await api(`/api/reports/${a.dataset.del}`, {method: 'DELETE'}); loadReports();
  }));
}
$('#b-refresh').addEventListener('click', loadReports);

// ---------------- settings
let SET = null;
async function loadSettings() {
  SET = await api('/api/settings');
  $('#rate-label').textContent = SET.rate_label;
  $('#rate-rows').innerHTML = Object.entries(SET.role_labels).map(([k, lab]) => `<tr><td>${esc(lab)}</td>
    <td><label class="sr" for="r-${k}-0">${esc(lab)} 下限</label><input type="number" min="1" step="50" id="r-${k}-0" value="${SET.rates[k][0]}"></td>
    <td><label class="sr" for="r-${k}-1">${esc(lab)} 上限</label><input type="number" min="1" step="50" id="r-${k}-1" value="${SET.rates[k][1]}"></td></tr>`).join('');
  [['tp', 'token_price'], ['ocr', 'ocr_price'], ['h', 'hosting']].forEach(([id, k]) => { $('#' + id + '0').value = SET[k][0]; $('#' + id + '1').value = SET[k][1]; });
  $('#rsv').value = SET.reserve_pct; $('#wd').value = SET.workdays;
}
$('#f-settings').addEventListener('submit', async e => {
  e.preventDefault();
  const rates = {};
  Object.keys(SET.role_labels).forEach(k => rates[k] = [+$(`#r-${k}-0`).value, +$(`#r-${k}-1`).value]);
  const body = {rates, token_price: [+$('#tp0').value, +$('#tp1').value], ocr_price: [+$('#ocr0').value, +$('#ocr1').value],
    hosting: [+$('#h0').value, +$('#h1').value], reserve_pct: +$('#rsv').value, workdays: +$('#wd').value};
  try { await post('/api/settings', body); $('#s-msg').textContent = '已保存，新报告将使用这套单价。'; }
  catch (err) { $('#s-msg').textContent = '未保存：' + err.message; }
});
$('#b-reset').addEventListener('click', async () => { await post('/api/settings/reset'); await loadSettings(); $('#s-msg').textContent = '已恢复默认单价。'; });

// ---------------- init
api('/api/status').then(s => { $('#engine').textContent = s.engine + ` · 方案库 ${s.templates} 个`; });
const h = location.hash.slice(1);
if (['history', 'settings'].includes(h)) showTab(h);
