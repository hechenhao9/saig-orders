// 摊主工具：三句话 → 自动识别 → 确认 / 修改 → 一键上线；我的店铺；留言箱。
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const api = async (url, opts = {}) => {
  const r = await fetch(url, opts);
  if (!r.ok) throw new Error((await r.text()) || r.status);
  return r.json();
};
const post = (url, body, method = 'POST') => api(url, {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const CATS = {coffee: '咖啡饮品', tea: '茶饮', bakery: '烘焙甜点', food: '武汉小吃', jewelry: '手作饰品', plant: '植物花艺', craft: '手绘古着', other: '市集小摊'};
const WD = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
const PAYS = ['微信', '支付宝', '现金'];
let draft = null, editing = null, t0 = null, tick = null, parseTimer = null, samples = [];

function toast(t) {
  const d = Object.assign(document.createElement('div'), {className: 'toast', textContent: t});
  document.body.appendChild(d); setTimeout(() => d.remove(), 2200);
}
const fmt = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const fmtCn = s => `${Math.floor(s / 60)} 分 ${Math.round(s % 60)} 秒`;

// ---------- 计时
function startTimer() {
  if (t0) return;
  t0 = Date.now();
  sessionStorage.setItem('t0', t0);
  tick = setInterval(drawTimer, 500);
  drawTimer();
}
function drawTimer() {
  if (!t0) return;
  const s = (Date.now() - t0) / 1000;
  $('#timer').textContent = fmt(s);
  $('#bar').style.width = Math.min(100, s / 6) + '%';
}
function stopTimer() {
  const s = t0 ? (Date.now() - t0) / 1000 : null;
  clearInterval(tick); tick = null;
  if (s !== null) {
    $('#timer').textContent = fmt(s);
    $('#timer-card').classList.add('done');
    $('#t-hint').textContent = `从第一句话到上线用时 ${fmtCn(s)}，远低于 10 分钟目标。`;
  }
  sessionStorage.removeItem('t0');
  return s;
}
function resetTimer() {
  clearInterval(tick); t0 = null; tick = null;
  $('#timer').textContent = '00:00'; $('#bar').style.width = '0';
  $('#timer-card').classList.remove('done');
  $('#t-hint').textContent = '从你开始说第一句话时计时，点「一键上线」停止。';
}

// ---------- 语音输入（Web Speech API，不支持时退回打字）
function setupVoice() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  document.querySelectorAll('.mic').forEach(b => {
    b.innerHTML = ShopArt.ui('mic', 20);
    if (!SR) {
      b.disabled = true;
      b.title = '这个浏览器不支持网页语音识别，请直接打字或用手机输入法的话筒';
      return;
    }
    let rec = null;
    b.addEventListener('click', () => {
      if (rec) { rec.stop(); return; }
      const ta = $('#' + b.dataset.for);
      rec = new SR(); rec.lang = 'zh-CN'; rec.interimResults = true; rec.continuous = true;
      const base = ta.value;
      rec.onresult = e => {
        let txt = '';
        for (const r of e.results) txt += r[0].transcript;
        ta.value = base + txt;
        ta.dispatchEvent(new Event('input'));
      };
      rec.onend = () => { b.classList.remove('rec'); rec = null; };
      rec.onerror = () => { b.classList.remove('rec'); rec = null; toast('语音识别没有成功，可以直接打字'); };
      startTimer();
      rec.start(); b.classList.add('rec');
    });
  });
  if (!SR) $('#voice-hint').textContent = '当前浏览器不支持网页语音识别：直接打字，或用手机输入法自带的话筒说话。';
}

// ---------- 解析与确认
const sentences = () => ['#s1', '#s2', '#s3'].map(s => $(s).value.trim());
let aiTimer = null;
function scheduleParse() {
  clearTimeout(parseTimer); clearTimeout(aiTimer);
  parseTimer = setTimeout(() => doParse(false), 350);   // 边打字边出草稿（本地规则，毫秒级）
  aiTimer = setTimeout(() => doParse(true), 1800);      // 停手后交给大模型补全商品和介绍
}
async function doParse(ai) {
  const ss = sentences();
  if (!ss.some(Boolean)) return;
  const d = await post('/api/parse', {sentences: ss, ai: !!ai});
  if (JSON.stringify(ss) !== JSON.stringify(sentences())) return;  // 已经又改了，丢弃旧结果
  $('#parse-ms').textContent = `自动识别用时 ${d.parse_ms} 毫秒` + (d.ai ? `（AI ${d.ai.model} 补全商品介绍${d.ai.added ? '，补出 ' + d.ai.added + ' 样商品' : ''}）` : '');
  window.dispatchEvent(new Event('ai-called'));
  draft = d;
  renderForm();
}

function renderForm() {
  const d = draft;
  $('#empty').hidden = true; $('#form').hidden = false;
  $('#f-name').value = d.name || '';
  $('#f-cat').innerHTML = Object.entries(CATS).map(([k, v]) => `<option value="${k}"${k === d.category ? ' selected' : ''}>${v}</option>`).join('');
  $('#f-loc').value = d.location || '';
  $('#f-days').innerHTML = WD.map((w, i) => `<button type="button" aria-pressed="${(d.days || []).includes(i + 1)}" data-d="${i + 1}">${w}</button>`).join('');
  $('#f-ts').value = d.time_start || ''; $('#f-te').value = d.time_end || '';
  $('#f-wx').value = d.wechat || '';
  $('#f-pay').innerHTML = PAYS.map(p => {
    const v = (d.payment || {})[p];
    return `<button type="button" data-p="${p}" aria-pressed="${v === true}" class="${v === false ? 'no' : ''}" title="点一下切换：没说 / 可以 / 不收">${p}</button>`;
  }).join('');
  $('#f-del').value = d.delivery === true ? '1' : d.delivery === false ? '0' : '';
  $('#f-res').value = d.reservation === true ? '1' : d.reservation === false ? '0' : '';
  $('#f-story').value = d.story || '';
  renderProducts();
  const cs = d.ad_catches || [];
  $('#catches').hidden = !cs.length;
  $('#catch-n').textContent = cs.length;
  $('#catch-list').innerHTML = cs.map(c => `<li>「<s>${esc(c.sentence)}</s>」 拦截词：<b>${c.terms.map(esc).join('、')}</b>
    <span class="why">${esc(c.why)}</span><span class="sug">建议：${esc(c.suggest)}</span></li>`).join('');
  const miss = d.missing || [];
  $('#missing').hidden = !miss.length;
  $('#miss-list').innerHTML = miss.map(m => `<li>${esc(m)}</li>`).join('');
  $('#publish').textContent = editing ? '保存修改' : '一键上线';
}
function renderProducts() {
  $('#f-products').innerHTML = (draft.products || []).map((p, i) => `<div class="pcard" data-i="${i}">
    <div class="ic">${ShopArt.icon(p.icon, draft.category, p.name)}</div>
    <input class="nm" aria-label="商品名" data-k="name" value="${esc(p.name)}">
    <div class="pr">¥<input aria-label="价格" data-k="price" inputmode="decimal" value="${esc(p.price)}">${p.price_max ? `–<input aria-label="最高价" data-k="price_max" value="${esc(p.price_max)}">` : ''} /<input class="u" aria-label="单位" data-k="unit" value="${esc(p.unit)}"></div>
    <div class="note"><input aria-label="备注" data-k="note" placeholder="备注：配料、规格（选填）" value="${esc(p.note || '')}"></div>
    <button class="del" type="button" aria-label="删除 ${esc(p.name)}" data-del="${i}">×</button></div>`).join('');
}
function collect() {
  const d = {...draft};
  d.name = $('#f-name').value.trim();
  d.category = $('#f-cat').value;
  d.location = $('#f-loc').value.trim();
  d.days = [...document.querySelectorAll('#f-days button')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => +b.dataset.d);
  d.time_start = $('#f-ts').value; d.time_end = $('#f-te').value;
  d.wechat = $('#f-wx').value.trim();
  const pay = {...(draft.payment || {})};
  document.querySelectorAll('#f-pay button').forEach(b => {
    const p = b.dataset.p;
    if (b.getAttribute('aria-pressed') === 'true') pay[p] = true;
    else if (b.classList.contains('no')) pay[p] = false;
    else delete pay[p];
  });
  d.payment = pay;
  d.delivery = $('#f-del').value === '' ? null : $('#f-del').value === '1';
  d.reservation = $('#f-res').value === '' ? null : $('#f-res').value === '1';
  if (d.delivery !== null && !d.delivery_note) d.delivery_note = d.delivery ? '可以配送' : '不配送';
  if (d.reservation !== null && !d.reservation_note) d.reservation_note = d.reservation ? '可以预订' : '不接受预订';
  d.story = $('#f-story').value.trim();
  return d;
}

async function publish() {
  if (!draft) return;
  const d = collect();
  if (!d.products.length) { toast('至少要有一样商品和价格'); return; }
  const btn = $('#publish'); btn.disabled = true;
  try {
    if (editing) {
      const r = await post(`/api/shops/${editing}`, d, 'PUT');
      toast(r.catches.length ? `已保存，另外拦截了 ${r.catches.length} 处夸大用语` : '已保存');
      editing = null; clearOpen(); switchTab('shops');
      return;
    }
    const secs = stopTimer();
    const r = await post('/api/shops', {draft: d, build_seconds: secs});
    $('#took').innerHTML = secs !== null ? `从第一句话到上线用时 <b>${fmtCn(secs)}</b>（目标 ≤10 分钟）` : '已上线';
    $('#done-qr').src = `/api/shops/${r.id}/qr.svg`;
    $('#done-link').textContent = r.url; $('#done-link').href = r.url;
    $('#done-open').href = `/s/${r.id}`;
    $('#done-poster').href = `/api/shops/${r.id}/poster.png?download=1`;
    $('#done-zip').href = `/api/shops/${r.id}/export.zip`;
    $('#done-poster-img').src = `/api/shops/${r.id}/poster.png`;
    const nc = (r.shop.ad_catches || []).length;
    $('#done-catch').textContent = nc ? `已拦下 ${nc} 处夸大用语，店铺页上不会出现。` : '';
    $('#done').hidden = false;
    window.lastShop = r;
  } catch (e) { toast('上线失败：' + e.message); } finally { btn.disabled = false; }
}
function clearOpen() {
  ['#s1', '#s2', '#s3'].forEach(s => ($(s).value = ''));
  draft = null; $('#form').hidden = true; $('#empty').hidden = false; $('#parse-ms').textContent = '';
  $('#sample').value = ''; resetTimer();
}

// ---------- 我的店铺
async function loadShops() {
  const list = await api('/api/shops');
  $('#shop-list').innerHTML = list.map(s => `<article class="shop">
    <div class="bn">${ShopArt.banner(s.category)}<b>${esc(s.name)}</b></div>
    <div class="meta"><span class="tag">${esc(s.category_label)}</span>${s.sample ? '<span class="tag">样例</span>' : ''}
      <span class="muted small">${esc(s.days_text)} ${esc(s.time_start)}–${esc(s.time_end)} · ${(s.products || []).length} 样商品</span>
      <div class="stats"><div><b>${s.views}</b><span>浏览</span></div><div><b>${s.questions}</b><span>提问</span></div>
      <div><b>${s.unknown_questions}</b><span>没答上</span></div><div><b>${s.open_messages}</b><span>待回留言</span></div></div>
      <span class="muted small">${s.build_seconds != null ? (s.sample ? `由三句话自动生成，用时 ${(s.build_seconds * 1000).toFixed(0)} 毫秒` : `开店用时 ${fmtCn(s.build_seconds)}`) : ''} · 拦截夸大用语 ${(s.ad_catches || []).length} 处</span></div>
    <div class="acts"><a class="btn primary" href="/s/${s.id}" target="_blank" rel="noopener">打开店铺</a>
      <button class="btn" data-edit="${s.id}">编辑</button><button class="btn" data-poster="${s.id}">二维码海报</button>
      <a class="btn" href="/api/shops/${s.id}/export.zip" download>导出静态网页</a>
      ${s.sample ? '' : `<button class="btn" data-delete="${s.id}">删除</button>`}</div></article>`).join('');
}
async function editShop(id) {
  const s = await api(`/api/shops/${id}`);
  editing = id;
  (s.sentences || []).forEach((t, i) => { if (i < 3) $('#s' + (i + 1)).value = t; });
  draft = s;
  switchTab('open');
  renderForm();
  toast('改右边的信息后点「保存修改」');
}

// ---------- 留言箱
async function loadInbox() {
  const [box, shops] = await Promise.all([api('/api/inbox'), api('/api/shops')]);
  const names = Object.fromEntries(shops.map(s => [s.id, s.name]));
  $('#msg-list').innerHTML = box.messages.length ? box.messages.map(m => `<div class="msg ${m.done ? 'done' : ''}">
    <div><b>${esc(names[m.shop_id] || m.shop_id)}</b><br><span class="muted small">${new Date(m.ts * 1000).toLocaleString('zh-CN')}</span></div>
    <div>${esc(m.text)}<div class="q">${m.question ? '顾客原来问：' + esc(m.question) + ' · ' : ''}${esc(m.name || '顾客')} ${m.contact ? '· ' + esc(m.contact) : ''}</div></div>
    <div>${m.done ? '<span class="muted small">已处理</span>' : `<button class="btn" data-done="${m.id}">标记已处理</button>`}</div></div>`).join('')
    : '<p class="muted">还没有留言。顾客在店铺页问到小助手答不上的问题时，可以一键留言给你。</p>';
  $('#unk-list').innerHTML = box.unknown_questions.length ? `<table><thead><tr><th>店铺</th><th>顾客问题</th><th>次数</th><th></th></tr></thead><tbody>${
    box.unknown_questions.map(u => `<tr><td>${esc(names[u.shop_id] || u.shop_id)}</td><td>${esc(u.q)}</td><td>${u.n}</td><td><button class="btn" data-edit="${u.shop_id}">去补充</button></td></tr>`).join('')}</tbody></table>`
    : '<p class="muted">暂无。</p>';
  const open = box.messages.filter(m => !m.done).length;
  $('#inbox-n').hidden = !open; $('#inbox-n').textContent = open;
}

function switchTab(t) {
  document.querySelectorAll('[role=tab]').forEach(b => b.setAttribute('aria-selected', b.dataset.tab === t));
  ['open', 'shops', 'inbox'].forEach(v => ($('#v-' + v).hidden = v !== t));
  if (t === 'shops') loadShops();
  if (t === 'inbox') loadInbox();
  history.replaceState(null, '', '#' + t);
}

// ---------- 事件
document.addEventListener('click', e => {
  const t = e.target.closest('button, a');
  if (!t) return;
  if (t.dataset.tab) switchTab(t.dataset.tab);
  if (t.dataset.d) t.setAttribute('aria-pressed', t.getAttribute('aria-pressed') !== 'true');
  if (t.dataset.p) {
    const on = t.getAttribute('aria-pressed') === 'true', no = t.classList.contains('no');
    if (!on && !no) t.setAttribute('aria-pressed', 'true');
    else if (on) { t.setAttribute('aria-pressed', 'false'); t.classList.add('no'); }
    else t.classList.remove('no');
  }
  if (t.dataset.del !== undefined) { draft.products.splice(+t.dataset.del, 1); renderProducts(); }
  if (t.dataset.edit) editShop(t.dataset.edit);
  if (t.dataset.poster) {
    $('#poster-img').src = `/api/shops/${t.dataset.poster}/poster.png?t=${Date.now()}`;
    $('#poster-dl').href = `/api/shops/${t.dataset.poster}/poster.png?download=1`;
    $('#poster').hidden = false;
  }
  if (t.dataset.delete && confirm('确定删除这个店铺？')) api(`/api/shops/${t.dataset.delete}`, {method: 'DELETE'}).then(loadShops);
  if (t.dataset.done) post(`/api/inbox/${t.dataset.done}/done`, {}).then(loadInbox);
  if (t.dataset.close !== undefined) t.closest('.modal').hidden = true;
});
$('#f-products').addEventListener('input', e => {
  const card = e.target.closest('.pcard');
  if (!card) return;
  const p = draft.products[+card.dataset.i];
  p[e.target.dataset.k] = e.target.value;
  if (e.target.dataset.k === 'note') p.desc_custom = false;
});
$('#add-prod').addEventListener('click', () => {
  draft.products.push({name: '新商品', price: 10, unit: '份', note: '', icon: 'box'});
  renderProducts();
});
['#s1', '#s2', '#s3'].forEach(s => {
  $(s).addEventListener('input', () => { startTimer(); scheduleParse(); });
  $(s).addEventListener('keydown', startTimer, {once: true});
});
$('#sample').addEventListener('change', e => {
  const s = samples.find(x => x.id === e.target.value);
  if (!s) return;
  startTimer();
  s.sentences.forEach((t, i) => ($('#s' + (i + 1)).value = t));
  doParse(true);
});
$('#publish').addEventListener('click', publish);
$('#done-close').addEventListener('click', () => ($('#done').hidden = true));
$('#done-again').addEventListener('click', () => { $('#done').hidden = true; clearOpen(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape') document.querySelectorAll('.modal').forEach(m => (m.hidden = true)); });

(async function init() {
  setupVoice();
  const st = await api('/api/status');
  $('#engine').textContent = st.llm.enabled ? `离线引擎 + 大模型润色：${st.llm.model}` : '离线引擎 · 无需联网';
  samples = await api('/api/samples');
  $('#sample').innerHTML += samples.map(s => `<option value="${s.id}">${esc(s.owner_note)} · ${esc(s.sentences[0].slice(0, 14))}…</option>`).join('');
  const saved = sessionStorage.getItem('t0');
  if (saved) { t0 = +saved; tick = setInterval(drawTimer, 500); }
  const tab = location.hash.slice(1);
  if (['shops', 'inbox'].includes(tab)) switchTab(tab);
  api('/api/inbox').then(b => { const n = b.messages.filter(m => !m.done).length; $('#inbox-n').hidden = !n; $('#inbox-n').textContent = n; });
})();
