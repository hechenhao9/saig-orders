// #18 语音记账和备料建议 — owner page
const CATS_EXP = ['食材', '包材', '房租', '水电燃气', '人工', '平台费', '杂项'];
const CATS_INC = ['菜品销售', '其他收入'];
const WEATHERS = ['晴', '多云', '阴', '小雨', '大雨', '雪'];
let ST = null, PARSED = null, LAST_TEXT = '', LAST_SOURCE = '文字';
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const sign = v => v > 0 ? '+' : '';

function delta(p, money = true) {
  if (!p) return '';
  if (p.pct === null) return `<span class="d muted">比${money ? '' : ''}前期 —</span>`;
  const cls = p.diff >= 0 ? 'up' : 'down';
  return `<span class="d ${cls}">${sign(p.diff)}${p.pct}%</span>`;
}

async function init() {
  await ownerBar('18');
  ST = await api('/api/admin/ledger/status');
  $('#day').value = ST.today;
  $('#examples').innerHTML = ST.examples.map(e => `<button>${esc(e)}</button>`).join('');
  $$('#examples button').forEach(b => b.onclick = () => { $('#text').value = b.textContent; doParse(); });
  if (ST.asr.ok) $('#micstate').textContent = `本机离线识别（${ST.asr.name}），录音不上传。`;
  if (!ST.asr.ok) $('#micstate').innerHTML = '<span style="color:var(--bad)">语音识别模型没装好</span>，先打字也能记。';
  if (!window.isSecureContext || !navigator.mediaDevices) {
    $('#micstate').innerHTML = '这个地址浏览器不让用麦克风（只有本机 127.0.0.1 或 https 可以）。<b>手机上请点输入框，用输入法自带的语音键说</b>，再点「解析」。';
    $('#mic').disabled = true;
  }
  $('#mic').onclick = toggleRec;
  $('#parse').onclick = doParse;
  $('#text').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) doParse(); });
  $('#file').onchange = e => e.target.files[0] && sendAudio(e.target.files[0], e.target.files[0].name, '录音文件');
  $$('#tabs button').forEach(b => b.onclick = () => showTab(b.dataset.t));
  await refreshAll();
  showTab(new URLSearchParams(location.search).get('tab') || 'day');
}

async function refreshAll() {
  await Promise.all([loadKpis(), loadRecent()]);
  const t = $('#tabs button.on').dataset.t;
  if (t === 'day' || t === 'week') loadReport(t);
}

async function loadKpis() {
  const r = await api('/api/admin/ledger/report?kind=day&day=' + ST.latest);
  const w = await api('/api/admin/ledger/report?kind=week&day=' + ST.latest);
  $('#kpis').innerHTML = `
    <div class="kpi"><div class="l">${esc(r.title.replace('日报', ''))} 收入</div><div class="v money">¥${yuan(r.income)}</div>${delta(r.vs_last_week.income)} <span class="note">比上周同一天</span></div>
    <div class="kpi"><div class="l">当天支出</div><div class="v money">¥${yuan(r.expense)}</div><span class="note">${r.expense_by_cat.map(c => c.category).join('、') || '—'}</span></div>
    <div class="kpi"><div class="l">当天毛利</div><div class="v money">¥${yuan(r.profit)}</div><span class="note">收入 − 支出</span></div>
    <div class="kpi"><div class="l">本周累计收入</div><div class="v money">¥${yuan(w.income)}</div>${delta(w.vs_prev.income)} <span class="note">比${esc(w.prev_label)}</span></div>
    <div class="kpi"><div class="l">本周毛利</div><div class="v money">¥${yuan(w.profit)}</div><span class="note">毛利率 ${w.margin ?? '—'}%</span></div>`;
}

// ---------------------------------------------------------------- recording (16 kHz mono WAV, no ffmpeg needed)
let REC = null;
async function toggleRec() {
  if (REC) return stopRec();
  try {
    const stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true}});
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const src = ctx.createMediaStreamSource(stream);
    const proc = ctx.createScriptProcessor(4096, 1, 1);
    const chunks = [];
    proc.onaudioprocess = e => {
      const d = e.inputBuffer.getChannelData(0); chunks.push(new Float32Array(d));
      let s = 0; for (let i = 0; i < d.length; i += 16) s = Math.max(s, Math.abs(d[i]));
      $('#lvl').style.width = Math.min(100, s * 140) + '%';
    };
    src.connect(proc); proc.connect(ctx.destination);
    REC = {stream, ctx, proc, src, chunks, t0: Date.now()};
    $('#mic').classList.add('rec'); $('#micl').textContent = '说完点我';
    $('#micstate').textContent = '正在听…（最长 2 分钟）';
    REC.timer = setTimeout(stopRec, 120000);
  } catch (e) {
    toast('打不开麦克风：' + e.message);
  }
}
async function stopRec() {
  const r = REC; REC = null; clearTimeout(r.timer);
  r.proc.disconnect(); r.src.disconnect(); r.stream.getTracks().forEach(t => t.stop());
  const sr = r.ctx.sampleRate; await r.ctx.close();
  $('#mic').classList.remove('rec'); $('#lvl').style.width = '0';
  const n = r.chunks.reduce((a, c) => a + c.length, 0); const all = new Float32Array(n); let o = 0;
  for (const c of r.chunks) { all.set(c, o); o += c.length; }
  const wav = encodeWav(downsample(all, sr, 16000), 16000);
  sendAudio(wav, 'voice.wav', '语音');
}
function downsample(buf, from, to) {
  if (from === to) return buf;
  const ratio = from / to, len = Math.floor(buf.length / ratio), out = new Float32Array(len);
  for (let i = 0; i < len; i++) {
    const a = Math.floor(i * ratio), b = Math.min(buf.length, Math.floor((i + 1) * ratio)); let s = 0;
    for (let j = a; j < b; j++) s += buf[j]; out[i] = s / Math.max(1, b - a);
  }
  return out;
}
function encodeWav(samples, sr) {
  const b = new ArrayBuffer(44 + samples.length * 2), v = new DataView(b);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, 'RIFF'); v.setUint32(4, 36 + samples.length * 2, true); w(8, 'WAVE'); w(12, 'fmt ');
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, sr, true);
  v.setUint32(28, sr * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, 'data');
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) { const s = Math.max(-1, Math.min(1, samples[i])); v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true); }
  return new Blob([b], {type: 'audio/wav'});
}
async function sendAudio(blob, name, source) {
  $('#mic').classList.add('busy'); $('#micl').textContent = '识别中…'; $('#micstate').textContent = '正在本机识别…';
  const fd = new FormData(); fd.append('audio', blob, name); fd.append('today', $('#day').value);
  try {
    const r = await api('/api/admin/ledger/voice', fd);
    $('#text').value = r.asr.text; LAST_SOURCE = source;
    $('#micstate').textContent = `识别用了 ${r.asr.seconds} 秒（录音 ${r.asr.audio_seconds} 秒）。`;
    showParsed(r);
  } catch (e) { $('#micstate').innerHTML = `<span style="color:var(--bad)">${esc(e.message)}</span>`; }
  finally { $('#mic').classList.remove('busy'); $('#micl').textContent = '点我开始说'; $('#file').value = ''; }
}

// ---------------------------------------------------------------- parse & confirm
async function doParse() {
  const text = $('#text').value.trim(); if (!text) return toast('先说一句或者打几个字');
  LAST_SOURCE = LAST_SOURCE === '语音' && text === LAST_TEXT ? '语音' : '文字';
  try { showParsed(await api('/api/admin/ledger/parse', {text, today: $('#day').value})); }
  catch (e) { toast(e.message); }
}
function showParsed(r) {
  PARSED = r; LAST_TEXT = $('#text').value.trim();
  $('#engine').textContent = `${r.engine} · ${r.ms} 毫秒`;
  if (!r.entries.length) { $('#confirm').innerHTML = `<div class="heard">听到：<b>${esc(r.text)}</b><br><span style="color:var(--bad)">没找出账目。试试这样说：“卖了三十碗鱼籽炸酱面”“进了二十斤面条花了六十”。</span></div>`; return; }
  const d = new Date(r.date + 'T00:00');
  $('#confirm').innerHTML = `<div class="heard">${r.asr ? `听到（本机识别 ${r.asr.seconds} 秒，录音 ${r.asr.audio_seconds} 秒）` : '内容'}：<b>${esc(r.asr ? r.asr.text : r.text)}</b><br>记到 <b>${d.getMonth() + 1}月${d.getDate()}日</b>，共 ${r.entries.length} 笔，请核对后入账：</div>` +
    r.entries.map((e, i) => entryHtml(e, i)).join('') +
    `<div class="row"><button class="ok" id="save">确认入账（${r.entries.length} 笔）</button><button id="addrow">＋ 再加一笔</button><button class="ghost" id="cancel">不记了</button><span class="note" id="sum"></span></div>`;
  $('#save').onclick = doSave; $('#cancel').onclick = () => { $('#confirm').innerHTML = ''; PARSED = null; };
  $('#addrow').onclick = () => { PARSED.entries.push({kind: '支出', item: '', qty: null, unit: '', unit_price: null, amount: null, category: '食材'}); rerender(); };
  bindEntries();
}
function rerender() { collect(); const keep = PARSED; showParsed(keep); }
function entryHtml(e, i) {
  const cats = e.kind === '收入' ? CATS_INC : CATS_EXP;
  return `<div class="ent ${e.kind === '收入' ? 'inc' : 'exp'}" data-i="${i}">
    <div class="g">
      <select data-k="kind"><option ${e.kind === '收入' ? 'selected' : ''}>收入</option><option ${e.kind === '支出' ? 'selected' : ''}>支出</option></select>
      <input data-k="item" value="${esc(e.item || '')}" placeholder="品名">
      <input data-k="qty" value="${e.qty ?? ''}" placeholder="数量" inputmode="decimal">
      <input data-k="unit" value="${esc(e.unit || '')}" placeholder="单位">
    </div>
    <div class="g2">
      <div><label>单价（元）</label><input data-k="unit_price" value="${e.unit_price != null ? yuan(e.unit_price) : ''}" inputmode="decimal"></div>
      <div><label>金额（元）</label><input data-k="amount" value="${e.amount != null ? yuan(e.amount) : ''}" inputmode="decimal" style="font-weight:700"></div>
      <div><label>分类</label><select data-k="category">${[...new Set([e.category, ...cats].filter(Boolean))].map(c => `<option ${c === e.category ? 'selected' : ''}>${c}</option>`).join('')}</select></div>
      <button class="x" title="删掉这一笔">×</button>
    </div>
    ${e.flags && e.flags.length ? `<div class="flags">⚠ ${e.flags.map(esc).join('；')}</div>` : ''}
  </div>`;
}
function bindEntries() {
  $$('#confirm .ent').forEach(div => {
    const i = +div.dataset.i;
    $('.x', div).onclick = () => { collect(); PARSED.entries.splice(i, 1); showParsed(PARSED); };
    const recalc = k => {
      const q = parseFloat($('[data-k=qty]', div).value), up = parseFloat($('[data-k=unit_price]', div).value), am = $('[data-k=amount]', div);
      if (k !== 'amount' && q && up) am.value = +(q * up).toFixed(2);
      if (k === 'amount' && q && parseFloat(am.value)) $('[data-k=unit_price]', div).value = +(parseFloat(am.value) / q).toFixed(2);
      sum();
    };
    ['qty', 'unit_price', 'amount'].forEach(k => $(`[data-k=${k}]`, div).addEventListener('input', () => recalc(k)));
    $('[data-k=kind]', div).onchange = () => { collect(); PARSED.entries[i].category = PARSED.entries[i].kind === '收入' ? '其他收入' : '食材'; showParsed(PARSED); };
  });
  sum();
}
function sum() {
  let inc = 0, exp = 0;
  $$('#confirm .ent').forEach(div => { const a = parseFloat($('[data-k=amount]', div).value) || 0; ($('[data-k=kind]', div).value === '收入') ? inc += a : exp += a; });
  $('#sum').textContent = `收入 ¥${+inc.toFixed(2)} · 支出 ¥${+exp.toFixed(2)}`;
}
function collect() {
  $$('#confirm .ent').forEach(div => {
    const e = PARSED.entries[+div.dataset.i]; const v = k => $(`[data-k=${k}]`, div).value.trim();
    e.kind = v('kind'); e.item = v('item'); e.unit = v('unit'); e.category = v('category');
    e.qty = v('qty') === '' ? null : parseFloat(v('qty'));
    e.unit_price = v('unit_price') === '' ? null : Math.round(parseFloat(v('unit_price')) * 100);
    e.amount = v('amount') === '' ? null : Math.round(parseFloat(v('amount')) * 100);
  });
}
async function doSave() {
  collect();
  const bad = PARSED.entries.find(e => !e.item || !e.amount);
  if (bad) return toast('每一笔都要有品名和金额');
  try {
    await api('/api/admin/ledger/entries', {date: PARSED.date, entries: PARSED.entries, source: LAST_SOURCE, raw: LAST_TEXT});
    toast(`已入账 ${PARSED.entries.length} 笔`);
    $('#confirm').innerHTML = ''; $('#text').value = ''; PARSED = null;
    ST.latest = (await api('/api/admin/ledger/status')).latest;
    refreshAll();
  } catch (e) { toast(e.message); }
}

async function loadRecent() {
  const rows = (await api('/api/admin/ledger/entries?limit=120&end=' + (ST.latest > ST.today ? ST.latest : ST.today))).filter(r => r.source !== '模拟' || true);
  if (!rows.length) { $('#recent').innerHTML = '<div class="empty">还没有记账。点上面的红色按钮说一句试试。</div>'; return; }
  let html = '', cur = '';
  for (const r of rows) {
    if (r.date !== cur) { cur = r.date; const d = new Date(r.date + 'T00:00'); html += `<div class="day">${d.getMonth() + 1}月${d.getDate()}日 周${'日一二三四五六'[d.getDay()]}</div>`; }
    const inc = r.kind === '收入';
    html += `<div class="r" title="${esc(r.raw || '')}"><span class="tag ${r.source === '语音' ? 'blue' : r.source === '模拟' ? '' : 'amber'}">${esc(r.source)}</span>
      <span>${esc(r.item)}${r.qty ? ` <span class="muted">${+r.qty}${esc(r.unit || '')}</span>` : ''}</span>
      <span class="amt money ${inc ? 'inc' : 'exp'}">${inc ? '+' : '−'}${yuan(r.amount)}</span>
      <button class="x" data-id="${r.id}" title="删掉这一笔">×</button></div>`;
  }
  $('#recent').innerHTML = html;
  $$('#recent .x').forEach(b => b.onclick = async () => {
    if (!confirmInline(b)) return;
    await api('/api/admin/ledger/entries/' + b.dataset.id, undefined, 'DELETE'); toast('已删除'); refreshAll();
  });
}
function confirmInline(b) { // two taps to delete, no browser dialog
  if (b.dataset.armed) return true;
  b.dataset.armed = 1; b.textContent = '删?'; b.style.color = 'var(--bad)';
  setTimeout(() => { delete b.dataset.armed; b.textContent = '×'; b.style.color = ''; }, 2500);
  return false;
}

// ---------------------------------------------------------------- tabs
function showTab(t) {
  $$('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.t === t));
  $$('.panel').forEach(p => p.hidden = p.id !== 'panel-' + t);
  if (t === 'day' || t === 'week') loadReport(t);
  if (t === 'prep') loadPrep();
  if (t === 'stock') loadStock();
  if (t === 'test') loadTest();
}

function loadTest() {
  const p = $('#panel-test');
  if (p.dataset.done) return;
  p.innerHTML = `<p>用自带的 30 条测试录音（语音合成生成，30 种不同人声、语速快慢不同、带轻微底噪）走一遍 <b>录音 → 本机识别 → 拆账</b>，逐句和标准答案比对。一句算对 = 每一笔的收支、品名、数量、金额和日期都对。</p>
    <div class="row"><button class="primary" id="runtest">开始自测</button><span class="note">约 5–20 秒。现场请导师直接对着麦克风说，结果在左边当场可见。</span></div><div id="testout"></div>`;
  $('#runtest').onclick = async () => {
    $('#runtest').disabled = true; $('#testout').innerHTML = '<div class="empty">正在逐条识别…</div>';
    try {
      const r = await api('/api/admin/ledger/selftest'); p.dataset.done = 1;
      $('#testout').innerHTML = `<div class="rk">
        <div class="kpi"><div class="l">整句全对</div><div class="v">${r.sentences_ok}/${r.sentences}</div><span class="note">${r.sentence_accuracy}%</span></div>
        <div class="kpi"><div class="l">前 10 句</div><div class="v">${r.first10_ok}/10</div><span class="note">验收要求 ≥ 9</span></div>
        <div class="kpi"><div class="l">逐笔正确</div><div class="v">${r.entries_ok}/${r.entries}</div><span class="note">${r.entry_accuracy}%</span></div>
        <div class="kpi"><div class="l">每句识别耗时</div><div class="v">${r.asr_seconds_avg}<span style="font-size:14px"> 秒</span></div><span class="note">${esc(r.model)}，最长 ${r.asr_seconds_max} 秒</span></div></div>
        <table><tr><th>#</th><th>念的是</th><th>识别成</th><th>拆出来的账</th><th></th></tr>
        ${r.rows.map((x, i) => `<tr><td>${i + 1}</td><td>${esc(x.say)}</td><td class="note">${esc(x.heard)}</td><td class="note">${x.parsed.map(e => `${e.kind} ${esc(e.item || '?')} ${e.qty ?? ''}${esc(e.unit || '')} ¥${e.amount != null ? yuan(e.amount) : '?'}`).join('<br>')}</td><td>${x.ok ? '<span class="tag green">对</span>' : '<span class="tag red">错</span>'}</td></tr>`).join('')}</table>`;
    } catch (e) { $('#testout').innerHTML = `<div class="tip">${esc(e.message)}</div>`; }
    $('#runtest').disabled = false;
  };
}

async function loadReport(kind, day) {
  const panel = $('#panel-' + kind);
  day = day || panel.dataset.day || ST.latest;
  panel.dataset.day = day;
  const r = await api(`/api/admin/ledger/report?kind=${kind}&day=${day}`);
  const vs = r.vs_prev;
  const w = r.weather ? `<span class="tag">${esc(r.weather.kind)} ${r.weather.tmax != null ? r.weather.tmax + '°' : ''}</span>` : '';
  panel.innerHTML = `
    <div class="row"><b style="font-size:17px">${esc(r.title)}</b>${w}
      <input type="date" id="${kind}-d" value="${day}" style="margin-left:auto">
      <a class="btn" href="/api/admin/ledger/report.xlsx?kind=${kind}&day=${day}">导出 Excel</a>
      <button onclick="window.print()">打印</button></div>
    <div class="rk">
      <div class="kpi"><div class="l">收入</div><div class="v money">¥${yuan(r.income)}</div>${delta(vs.income)} <span class="note">比${esc(r.prev_label)}</span></div>
      <div class="kpi"><div class="l">支出</div><div class="v money">¥${yuan(r.expense)}</div>${delta(vs.expense)}</div>
      <div class="kpi"><div class="l">毛利（收入−支出）</div><div class="v money">¥${yuan(r.profit)}</div>${delta(vs.profit)}</div>
      <div class="kpi"><div class="l">扫码订单 / 客单价</div><div class="v">${r.orders} <span style="font-size:14px">单</span></div><span class="note">客单价 ¥${yuan(r.avg_ticket)}</span></div>
    </div>
    ${kind === 'day' && r.vs_last_week ? `<p class="note">比上周同一天：收入 ${delta(r.vs_last_week.income)}，订单 ${delta(r.vs_last_week.orders, false)}。</p>` : ''}
    ${kind === 'week' ? bars(r.days) : ''}
    <div class="cols">
      <div><h3>收入从哪来</h3><table>
        <tr><th>来源</th><th class="num">金额</th></tr>
        <tr><td>扫码点单（自动进账）${r.scan_discount ? `<span class="note">已减优惠 ¥${yuan(r.scan_discount)}</span>` : ''}</td><td class="num">¥${yuan(r.income_scan)}</td></tr>
        ${r.voice_income.map(v => `<tr><td>口述/手记：${esc(v.item)}${v.qty ? ` <span class="note">${+v.qty.toFixed(2)}</span>` : ''}</td><td class="num">¥${yuan(v.amount)}</td></tr>`).join('')}
        <tr><th>合计</th><th class="num">¥${yuan(r.income)}</th></tr></table>
        <h3>卖得最多的菜</h3><table><tr><th>菜品</th><th class="num">数量</th><th class="num">金额</th></tr>
        ${r.top.map(t => `<tr><td>${esc(t.item)}</td><td class="num">${+t.qty.toFixed(1)}</td><td class="num">¥${yuan(t.amount)}</td></tr>`).join('') || '<tr><td colspan=3 class="empty">没有销售记录</td></tr>'}</table>
      </div>
      <div><h3>钱花在哪</h3><table><tr><th>分类</th><th class="num">笔数</th><th class="num">金额</th></tr>
        ${r.expense_by_cat.map(c => `<tr><td>${esc(c.category)}</td><td class="num">${c.n}</td><td class="num">¥${yuan(c.amount)}</td></tr>`).join('') || '<tr><td colspan=3 class="empty">没有支出</td></tr>'}
        <tr><th>合计</th><th></th><th class="num">¥${yuan(r.expense)}</th></tr></table>
        <h3>支出明细</h3><table><tr><th>品名</th><th class="num">数量</th><th class="num">金额</th></tr>
        ${r.expense_items.slice(0, 12).map(c => `<tr><td>${esc(c.item)}</td><td class="num">${c.qty ? +c.qty.toFixed(2) + esc(c.unit) : ''}</td><td class="num">¥${yuan(c.amount)}</td></tr>`).join('')}</table>
      </div>
    </div>
    <p class="note">算法：收入 = 扫码点单实收 + 口述/手记收入；支出 = 口述/手记支出；毛利 = 收入 − 支出（进货按进货当天记，所以单日毛利会随进货起伏，看周报更准）。</p>`;
  $(`#${kind}-d`).onchange = e => loadReport(kind, e.target.value);
}
function bars(days) {
  if (!days || !days.length) return '';
  const W = 760, H = 170, pad = 30, bw = (W - pad * 2) / days.length;
  const mx = Math.max(1, ...days.map(d => Math.max(d.income, d.expense)));
  let s = `<svg class="bars" viewBox="0 0 ${W} ${H + 34}">`;
  days.forEach((d, i) => {
    const x = pad + i * bw, hi = d.income / mx * H, he = d.expense / mx * H;
    s += `<rect x="${x + bw * .14}" y="${H - hi + 4}" width="${bw * .34}" height="${hi}" fill="#2f8a4c" rx="3"><title>收入 ¥${yuan(d.income)}</title></rect>`;
    s += `<rect x="${x + bw * .52}" y="${H - he + 4}" width="${bw * .34}" height="${he}" fill="#c8462b" rx="3"><title>支出 ¥${yuan(d.expense)}</title></rect>`;
    s += `<text x="${x + bw / 2}" y="${H + 20}" font-size="12" text-anchor="middle" fill="#7a6d62">周${d.weekday} ${d.date.slice(8)}日</text>`;
    s += `<text x="${x + bw / 2}" y="${H + 33}" font-size="11" text-anchor="middle" fill="#a3968a">${esc(d.weather)}</text>`;
    if (d.income) s += `<text x="${x + bw * .31}" y="${H - hi}" font-size="11" text-anchor="middle" fill="#2f8a4c">${Math.round(d.income / 100)}</text>`;
  });
  return s + `<text x="${W - pad}" y="12" font-size="12" text-anchor="end" fill="#7a6d62"><tspan fill="#2f8a4c">■</tspan> 收入　<tspan fill="#c8462b">■</tspan> 支出（元）</text></svg>`;
}

async function loadPrep(weather) {
  const p = $('#panel-prep');
  const day = p.dataset.day || iso(new Date(Date.now() + 86400000));
  p.dataset.day = day;
  const w = weather !== undefined ? weather : (p.dataset.w || '');
  p.dataset.w = w;
  p.innerHTML = '<div class="empty">正在算…</div>';
  const r = await api(`/api/admin/ledger/prep?day=${day}&weather=${encodeURIComponent(w)}&margin=${p.dataset.m || 0.1}`);
  const d = new Date(r.target + 'T00:00');
  const f = r.factors;
  p.innerHTML = `
    <div class="row"><b style="font-size:17px">${d.getMonth() + 1}月${d.getDate()}日（周${'日一二三四五六'[d.getDay()]}）备料建议</b>
      <input type="date" id="prep-d" value="${day}" style="margin-left:auto"><button onclick="window.print()">打印进货单</button></div>
    <div class="wx">天气：<select id="prep-w"><option value="">${w ? '自动（天气预报）' : (r.weather ? '预报：' + esc(r.weather) : '取不到预报，请手选')}</option>${WEATHERS.map(x => `<option ${x === w ? 'selected' : ''}>${x}</option>`).join('')}</select>
      <span class="note">${esc(r.weather_source)}</span>
      余量 <select id="prep-m">${[0, 0.05, 0.1, 0.15, 0.2].map(m => `<option value="${m}" ${Math.abs(m - r.margin) < 1e-6 ? 'selected' : ''}>${m * 100}%</option>`).join('')}</select></div>
    <p class="note">本店历史 ${r.history_days} 天学到的天气影响：${['不下雨', '小雨', '大雨'].map(k => `<span class="factor">${k} ×${f[k].factor}（${f[k].days} 天）</span>`).join(' ')}</p>
    ${!r.weather ? '<div class="tip">没有天气信息，下面按“不下雨”算。选一下天气会更准。</div>' : ''}
    <table><tr><th style="width:90px">原料</th><th style="width:110px">建议进货</th><th>为什么</th></tr>
    ${r.ingredients.map(l => `<tr><td><b>${esc(l.name)}</b></td><td class="${l.buy ? 'buy' : 'buy zero'}">${l.buy ? l.buy + esc(l.unit) : '不用进'}${l.buy && l.cost ? `<div class="note">约 ¥${Math.round(l.cost / 100)}</div>` : ''}</td><td class="why">${esc(l.reason)}</td></tr>`).join('')}
    <tr><th>合计</th><th colspan="2">预计进货花费约 ¥${Math.round(r.total_cost / 100)}（按原料常用价，可在「盘点和配方」里改）</th></tr></table>
    <details open><summary>每道菜明天预计卖多少（点开看算法）</summary>
    <table><tr><th>菜品</th><th class="num">预计</th><th>依据</th></tr>
    ${r.items.filter(i => i.forecast).map(i => `<tr><td>${esc(i.name)}</td><td class="num"><b>${i.forecast}</b>${esc(i.unit)}</td><td class="why">${esc(i.reason)}</td></tr>`).join('')}</table></details>`;
  $('#prep-d').onchange = e => { p.dataset.day = e.target.value; loadPrep(); };
  $('#prep-w').onchange = e => loadPrep(e.target.value);
  $('#prep-m').onchange = e => { p.dataset.m = e.target.value; loadPrep(); };
}

async function loadStock() {
  const p = $('#panel-stock');
  const r = await api('/api/admin/ledger/stock');
  const ings = r.ingredients;
  p.innerHTML = `
    <h3>收工盘点 <span class="note">数一下剩多少，填进去保存；明天的备料按这个算。没盘点时按“上次盘点 + 进货 − 卖掉用掉的”估算。</span></h3>
    <table class="stock"><tr><th>原料</th><th class="num">估算现有</th><th>今天盘点</th><th>上次盘点</th><th class="num">常用价（元/单位）</th><th class="num">进货取整</th></tr>
    ${ings.map(i => `<tr><td>${esc(i.name)}</td><td class="num">${+(i.estimate ?? i.stock).toFixed(2)}${esc(i.unit)}</td>
      <td><input data-n="${esc(i.name)}" inputmode="decimal" placeholder="${+(i.estimate ?? i.stock).toFixed(1)}"> ${esc(i.unit)}</td>
      <td class="note">${i.counted_date || '还没盘点'}</td><td class="num">${yuan(i.price)}</td><td class="num">${+i.step}${esc(i.unit)}</td></tr>`).join('')}</table>
    <div class="row"><button class="primary" id="savecount">保存盘点</button></div>
    <h3>配方（每份用料）<span class="note">改了以后备料建议马上按新配方算</span></h3>
    <div class="row"><select id="rm">${r.recipes.map(x => `<option>${esc(x.menu)}</option>`).join('')}</select><span class="note">套餐里写“@菜名”表示含一份那道菜</span></div>
    <div id="rp"></div>`;
  $('#savecount').onclick = async () => {
    const counts = {}; $$('#panel-stock input[data-n]').forEach(i => { if (i.value.trim() !== '') counts[i.dataset.n] = parseFloat(i.value); });
    if (!Object.keys(counts).length) return toast('先填上数到的数量');
    await api('/api/admin/ledger/stock', {counts}); toast('盘点已保存'); loadStock();
  };
  const showRecipe = () => {
    const m = $('#rm').value, parts = (r.recipes.find(x => x.menu === m) || {}).parts || {};
    const names = [...new Set([...Object.keys(parts), ...ings.map(i => i.name)])];
    $('#rp').innerHTML = `<table><tr><th>原料</th><th>每份用量</th></tr>${names.map(n => {
      const ing = ings.find(i => i.name === n); return `<tr><td>${esc(n)}</td><td><input data-r="${esc(n)}" value="${parts[n] ?? ''}" inputmode="decimal" style="width:90px"> ${ing ? esc(ing.unit) : '份'}</td></tr>`; }).join('')}</table>
      <div class="row"><button class="primary" id="saverecipe">保存「${esc(m)}」的配方</button></div>`;
    $('#saverecipe').onclick = async () => {
      const parts = {}; $$('#rp input[data-r]').forEach(i => { if (i.value.trim()) parts[i.dataset.r] = parseFloat(i.value); });
      await api('/api/admin/ledger/recipe', {menu: m, parts}); toast('配方已保存'); const s = await api('/api/admin/ledger/stock'); r.recipes = s.recipes;
    };
  };
  $('#rm').onchange = showRecipe; showRecipe();
}

init();
