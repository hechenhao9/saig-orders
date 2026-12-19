// #23 江岸老街故事讲解 — front end. All text that came from the user is inserted with textContent.
const $ = s => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const T = {
  zh: {title: '江岸老街故事讲解', sub: '十栋老建筑 · 每句史实标出处 · 没把握就说“暂无确切资料”', pick: '选择建筑（或扫楼前二维码）',
    none: '请先选择一栋建筑', tour: '▶ 到点讲解（朗读）', stop: '停止朗读', ph: '例如：这栋楼哪年建成的？', go: '提问',
    ask: '问答', src: '出处清单', plate: '二维码牌', gap: '资料缺口', addr: '地址', facts: '条已核实史实',
    ok: '已核实', okn: n => `${n} 条史实，逐句标注出处`, tourTag: '到点讲解', no: '暂无确切资料', noTag: '未找到可靠记载',
    srcT: '出处', checkOk: '史实核对：以上每句原样摘自所列公开资料，系统不改写、不推测；资料之间记载不一时并列给出。',
    checked: '已核对的资料：', related: '可确认的相关史实：', logged: '此问题已记入“资料缺口”清单，供工作人员补充核实。',
    read: '朗读', ctx: b => `（按当前选择的「${b}」回答）`, mic: '语音提问', micNo: '此浏览器不支持语音输入，请直接打字（推荐 Chrome / Edge）。',
    micOn: '正在听……请说出问题', foot: '史实均摘自政府公布名录、政府网站、地方文史资料和官方媒体，出处见每句后的编号；系统不生成、不推测史实。',
    ovTip: '已到达。点下面按钮，开始收听经过核实的简短讲解。', ovGo: '▶ 开始讲解',
    chips: [['哪年建成的？'], ['谁建的？'], ['原来是做什么的？'], ['是什么级别的文物？'], ['现在做什么用？'], ['讲讲它的故事'],
      ['谁设计的？', 1], ['这里闹过鬼吗？', 1], ['1850年谁住在这里？', 1]], lv: {n: '全国重点', p: '省级', c: '市级'}},
  en: {title: "Jiang'an Old Streets Storyteller", sub: '10 historic buildings · every fact cited · "No reliable record" when unsure', pick: 'Pick a building (or scan its QR plate)',
    none: 'Pick a building first', tour: '▶ Guided intro (read aloud)', stop: 'Stop', ph: 'e.g. When was this building built?', go: 'Ask',
    ask: 'Q&A', src: 'Sources', plate: 'QR plates', gap: 'Gaps', addr: 'Address', facts: 'verified facts',
    ok: 'Verified', okn: n => `${n} fact(s), each cited`, tourTag: 'Guided intro', no: 'No reliable record available', noTag: 'No reliable record',
    srcT: 'Sources', checkOk: 'Fact check: every sentence is taken as-is from the listed public sources; nothing is generated or inferred. Conflicting records are shown side by side.',
    checked: 'Sources checked: ', related: 'What can be confirmed: ', logged: 'This question has been logged as a gap for staff to research.',
    read: 'Read aloud', ctx: b => `(answering about the selected building: ${b})`, mic: 'Ask by voice', micNo: 'Voice input is not supported in this browser; please type (Chrome / Edge recommended).',
    micOn: 'Listening… ask your question', foot: 'Facts come from government heritage lists, government websites, local historical materials and official media; source numbers follow each sentence. Nothing is generated.',
    ovTip: 'You have arrived. Tap below to hear a short verified introduction.', ovGo: '▶ Start',
    chips: [['When was it built?'], ['Who built it?'], ['What was it originally used for?'], ['What is its protection level?'], ['What is it now?'],
      ['Tell me about it'], ['Who designed it?', 1], ['Is it haunted?', 1], ['Who lived here in 1850?', 1]], lv: {n: 'National', p: 'Provincial', c: 'Municipal'}},
};
const S = {lang: localStorage.getItem('saig23_lang') || 'zh', b: null, kb: null, speakingNode: null};
const t = k => T[S.lang][k];
const lvClass = lv => lv.startsWith('全国') ? 'n' : lv.startsWith('湖北') ? 'p' : 'c';

async function api(url, body) {
  const r = await fetch(url, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {});
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

function applyLang() {
  document.documentElement.lang = S.lang === 'zh' ? 'zh-CN' : 'en';
  for (const [id, k] of [['t-title', 'title'], ['t-sub', 'sub'], ['t-pick', 'pick'], ['b-tour', 'tour'], ['b-stop', 'stop'], ['go', 'go'],
    ['n-ask', 'ask'], ['n-src', 'src'], ['n-plate', 'plate'], ['n-gap', 'gap'], ['foot', 'foot'], ['ov-tip', 'ovTip'], ['ov-go', 'ovGo']]) $('#' + id).textContent = t(k);
  $('#q').placeholder = t('ph');
  $('#mic').title = t('mic');
  document.querySelectorAll('.lang button').forEach(b => b.classList.toggle('on', b.dataset.l === S.lang));
  const chips = $('#chips'); chips.innerHTML = '';
  for (const [c, trick] of t('chips')) {
    const b = el('button', 'btn' + (trick ? ' trick' : ''), c);
    if (trick) b.title = S.lang === 'zh' ? '陷阱题：应回答“暂无确切资料”' : 'Trick question: should be refused';
    b.onclick = () => ask(c); chips.appendChild(b);
  }
  renderList(); renderHero();
  if (!SR) $('#hint').textContent = t('micNo');
}

function renderList() {
  const box = $('#blist'); box.innerHTML = '';
  S.kb.buildings.forEach((b, i) => {
    const c = el('button', 'bcard' + (S.b && S.b.id === b.id ? ' sel' : ''));
    c.appendChild(el('span', 'no', String(i + 1)));
    const nm = el('span', 'nm serif', S.lang === 'zh' ? b.name : b.name_en);
    nm.appendChild(el('span', 'lv lv-' + lvClass(b.level), t('lv')[lvClass(b.level)]));
    c.appendChild(nm);
    c.appendChild(el('span', 'st', b.street));
    c.onclick = () => select(b.id, true);
    box.appendChild(c);
  });
}

function renderHero() {
  const b = S.b;
  $('#h-name').textContent = b ? (S.lang === 'zh' ? b.name : b.name_en) : t('none');
  $('#h-en').textContent = b ? (S.lang === 'zh' ? b.name_en : b.name) : '';
  $('#h-meta').textContent = b ? `${t('addr')}${S.lang === 'zh' ? '：' : ': '}${b.street} · ${S.lang === 'zh' ? b.level : t('lv')[lvClass(b.level)] + ' heritage site'} · ${b.n_facts} ${t('facts')}` : '';
  $('#b-tour').disabled = !b;
}

function select(id, tour) {
  S.b = S.kb.buildings.find(b => b.id === id) || null;
  if (!S.b) return;
  localStorage.setItem('saig23_b', id);
  renderList(); renderHero();
  if (tour) startTour();
}

function sentenceNode(s, sources) {
  const p = el('div', 'sent');
  p.appendChild(document.createTextNode(s.text));
  const sup = el('sup');
  for (const sid of s.src) {
    const src = sources.find(x => x.id === sid) || {};
    const a = el('a', null, sid); a.href = '/sources#' + sid; a.target = '_blank';
    a.title = `${src.publisher || ''}《${src.title || ''}》`;
    sup.appendChild(a);
  }
  p.appendChild(sup);
  return p;
}

function sourceList(list) {
  const ol = el('ol');
  for (const s of list) {
    const li = el('li');
    li.appendChild(el('span', 'sid', s.id));
    li.appendChild(document.createTextNode(`${s.publisher}《${s.title}》${s.date} `));
    const a = el('a', null, S.lang === 'zh' ? '原文链接' : 'link'); a.href = s.url; a.target = '_blank'; a.rel = 'noopener';
    li.appendChild(a); ol.appendChild(li);
  }
  return ol;
}

function renderAnswer(r, tag) {
  const box = el('div', 'a' + (r.refusal ? ' refuse' : ''));
  const lead = el('div', 'lead');
  if (r.refusal) {
    lead.appendChild(el('span', 'tag', t('noTag')));
    box.appendChild(lead);
    box.appendChild(el('div', 'no serif', r.text));
    if (r.reason) box.appendChild(el('div', 'why', (S.lang === 'zh' ? '原因：' : 'Why: ') + r.reason + (S.lang === 'zh' ? '。' : '.')));
    if (r.related && r.related.length) {
      const rel = el('div', 'related'); rel.appendChild(el('b', null, t('related')));
      r.related.forEach(s => rel.appendChild(sentenceNode(s, r.sources)));
      box.appendChild(rel);
    }
    if (r.checked && r.checked.length) {
      const src = el('div', 'src'); src.appendChild(el('b', null, t('checked'))); src.appendChild(sourceList(r.checked)); box.appendChild(src);
    }
    if (r.status !== 'need_building') box.appendChild(el('div', 'check', t('logged')));
  } else {
    lead.appendChild(el('span', 'tag', tag || t('ok')));
    lead.appendChild(el('span', null, t('okn')(r.sentences.length) + (r.used_context && S.b ? ' ' + t('ctx')(S.lang === 'zh' ? S.b.name : S.b.name_en) : '')));
    box.appendChild(lead);
    if (r.narration) {
      box.appendChild(el('div', 'no serif', r.narration));
      box.appendChild(el('div', 'why', (S.lang === 'zh' ? 'AI 讲解（' : 'AI guide (') + (r.model || '') + (S.lang === 'zh' ? '），依据以下已核实史实：' : '), based on these verified facts:')));
    }
    r.sentences.forEach(s => box.appendChild(sentenceNode(s, r.sources)));
    if (r.note) box.appendChild(el('div', 'why', r.note));
    const src = el('div', 'src'); src.appendChild(el('b', null, t('srcT'))); src.appendChild(sourceList(r.sources)); box.appendChild(src);
    box.appendChild(el('div', 'check', t('checkOk')));
  }
  const tools = el('div', 'tools');
  const rb = el('button', 'btn', t('read'));
  rb.onclick = () => speak(r, box);
  tools.appendChild(rb); box.appendChild(tools);
  $('#chat').appendChild(box);
  box.scrollIntoView({behavior: 'smooth', block: 'start'});
  return box;
}

async function ask(q) {
  q = (q || $('#q').value).trim();
  if (!q) return;
  $('#q').value = '';
  $('#chat').appendChild(el('div', 'q', q));
  // 先占位：上一问还没回来就问下一问时，每个回答填回自己那一问的下面，顺序不会错位
  const ph = el('div', 'a pending', S.lang === 'zh' ? '正在查资料…' : 'Looking it up…');
  ph.setAttribute('aria-busy', 'true');
  $('#chat').appendChild(ph);
  ph.scrollIntoView({block: 'nearest'});
  const place = box => { if (box && ph.parentNode) ph.replaceWith(box); else ph.remove(); return box; };
  try {
    S.hist = S.hist || [];
    const r = await api('/api/ask', {q, building: S.b ? S.b.id : null, lang: S.lang, history: S.hist.slice(-6)});
    S.hist.push({role: 'user', content: q}, {role: 'assistant', content: r.narration || r.text});
    window.dispatchEvent(new Event('ai-called'));
    const box = place(renderAnswer(r));
    if (S.autoSpeak) speak(r, box);
  } catch (e) { place(renderAnswer({refusal: true, status: 'need_building', text: String(e.message || e), sentences: []})); }
}

async function startTour() {
  if (!S.b) return;
  const r = await api(`/api/intro/${S.b.id}?lang=${S.lang}`);
  const box = renderAnswer(r, t('tourTag'));
  speak(r, box);
  return box;
}

// ---------- read aloud (speechSynthesis works offline with the system's voices) ----------
function speak(r, node) {
  if (!('speechSynthesis' in window)) return false;
  speechSynthesis.cancel();
  const parts = r.refusal ? [r.text + (S.lang === 'zh' ? '。' : '. ') + (r.reason || '')] : (r.narration ? [r.narration] : r.sentences.map(s => s.text));
  const lang = S.lang === 'zh' ? 'zh-CN' : 'en-US';
  const voice = speechSynthesis.getVoices().find(v => v.lang.replace('_', '-').toLowerCase().startsWith(lang.slice(0, 2).toLowerCase()));
  if (S.speakingNode) S.speakingNode.classList.remove('speaking');
  S.speakingNode = node; node && node.classList.add('speaking');
  parts.forEach((p, i) => {
    const u = new SpeechSynthesisUtterance(p);
    u.lang = lang; if (voice) u.voice = voice; u.rate = S.lang === 'zh' ? 0.95 : 0.95;
    if (i === parts.length - 1) u.onend = () => node && node.classList.remove('speaking');
    speechSynthesis.speak(u);
  });
  return true;
}
$('#b-stop').onclick = () => { if ('speechSynthesis' in window) speechSynthesis.cancel(); if (S.speakingNode) S.speakingNode.classList.remove('speaking'); };
$('#b-tour').onclick = () => startTour();

// ---------- voice input (Web Speech API; falls back to typing) ----------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null;
$('#mic').onclick = () => {
  if (!SR) { $('#hint').textContent = t('micNo'); $('#q').focus(); return; }
  if (rec) { rec.stop(); return; }
  rec = new SR(); rec.lang = S.lang === 'zh' ? 'zh-CN' : 'en-US'; rec.interimResults = true; rec.maxAlternatives = 1;
  $('#mic').classList.add('rec'); $('#hint').textContent = t('micOn');
  rec.onresult = e => {
    const res = e.results[e.results.length - 1];
    $('#q').value = res[0].transcript;
    if (res.isFinal) { S.autoSpeak = true; ask(); }
  };
  rec.onerror = e => { $('#hint').textContent = (S.lang === 'zh' ? '语音识别不可用（' : 'Voice input unavailable (') + e.error + (S.lang === 'zh' ? '），请直接打字。' : '); please type.'); };
  rec.onend = () => { $('#mic').classList.remove('rec'); rec = null; };
  rec.start();
};
$('#go').onclick = () => { S.autoSpeak = false; ask(); };
$('#q').addEventListener('keydown', e => { if (e.key === 'Enter') { S.autoSpeak = false; ask(); } });
document.querySelectorAll('.lang button').forEach(b => b.onclick = () => { S.lang = b.dataset.l; localStorage.setItem('saig23_lang', S.lang); applyLang(); });

(async function init() {
  S.kb = await api('/api/kb');
  const qs = new URLSearchParams(location.search);
  if (qs.get('lang') === 'en' || qs.get('lang') === 'zh') S.lang = qs.get('lang');
  applyLang();
  const m = location.pathname.match(/^\/b\/([a-z0-9]+)/);
  if (m) {
    select(m[1], false);
    const box = await startTour();          // "到点讲解": show the verified intro and try to read it at once
    setTimeout(() => {
      if (!('speechSynthesis' in window) || !speechSynthesis.speaking) {   // autoplay blocked: one tap starts it
        $('#ov-name').textContent = S.lang === 'zh' ? S.b.name : S.b.name_en;
        $('#ov').hidden = false;
        $('#ov-go').onclick = () => { $('#ov').hidden = true; speak({sentences: [...box.querySelectorAll('.sent')].map(n => ({text: n.firstChild.textContent}))}, box); };
      }
    }, 700);
  } else {
    const last = localStorage.getItem('saig23_b');
    if (last) select(last, false);
  }
})();
