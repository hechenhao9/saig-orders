// 员工端：上岗计时、我的排班、在线培训、本周结算、语音/文字指令。
'use strict';
const Employee = (() => {
  let me = null, pay = null, modules = null, tick = null, fetchedAt = 0, rendered = false, vlog = [], lastHourAnnounced = 0;
  const DAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  const STN = {coffee: '咖啡制作', order: '点单接待', deliver: '送餐巡场'};

  async function load() {
    [me, pay] = await Promise.all([api('/api/me'), api('/api/me/pay')]);
    if (!modules) modules = await api('/api/modules');
    fetchedAt = Date.now();
  }
  function stop() { clearInterval(tick); tick = null; rendered = false; me = null; }

  async function route(h) {
    setWho();
    setNav([
      {href: '#/duty', label: '上岗计时', kbd: 'Alt+S/R/E'}, {href: '#/schedule', label: '我的排班', kbd: 'Alt+P'},
      {href: '#/training', label: '在线培训', kbd: 'Alt+T'}, {href: '#/pay', label: '本周结算', kbd: 'Alt+M'},
      {href: '#/voice', label: '语音与帮助', kbd: 'Alt+V'},
    ]);
    if (!rendered) {
      await load();
      applyOwnPrefs();
      render();
      rendered = true;
    }
    const map = {'#/schedule': '#h-sched', '#/training': '#h-train', '#/pay': '#h-pay', '#/voice': '#h-voice', '#/help': '#h-help'};
    if (h === '#/help') showHelp(false);
    focusMain(map[h] || '#main h1');
  }

  function applyOwnPrefs() {
    // first login on this device: use the display preferences the person chose for themself
    const key = 's34.applied.' + me.profile.id;
    if (localStorage.getItem(key)) return;
    const acc = me.profile.acc || [];
    if (acc.includes('large')) Prefs.set('scale', 1.5);
    if (acc.includes('contrast')) Prefs.set('contrast', true);
    if (acc.includes('voice')) Prefs.set('tts', true);
    localStorage.setItem(key, '1');
  }

  // ------------------------------------------------------------ helpers
  const todayShifts = () => me.week.filter(s => s.date === me.today);
  const fmtShift = s => `${DAYS[s.day]} ${hh(s.start_h)}–${hh(s.end_h)} ${s.station_name}`;
  function durText(sec) {
    sec = Math.max(0, Math.floor(sec));
    const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60);
    return h ? `${h} 小时 ${m} 分钟` : `${m} 分钟`;
  }
  function clock(sec) { sec = Math.max(0, Math.floor(sec)); return `${pad(Math.floor(sec / 3600))}:${pad(Math.floor(sec % 3600 / 60))}:${pad(sec % 60)}`; }
  function liveWorked() {
    const d = me.duty; const el = (Date.now() - fetchedAt) / 1000;
    return d.state === 'on' ? d.worked_sec + el : d.worked_sec;
  }
  function todayText() {
    const t = todayShifts();
    if (t.length) return `今天的班：${t.map(s => `${hh(s.start_h)}–${hh(s.end_h)} ${s.station_name}`).join('；')}。`;
    const next = [...me.week, ...me.next_week].find(s => s.date > me.today);
    return next ? `今天没有排班。下一个班是 ${next.date.slice(5).replace('-', '月')}日 ${fmtShift(next)}。` : '今天没有排班，近两周也还没有排班。';
  }

  // ------------------------------------------------------------ render
  function render() {
    document.title = `${me.profile.name} · 远程上岗`;
    const quals = me.profile.qualified.map(q => STN[q]);
    $('#main').innerHTML = `
    <h1>你好，${esc(me.profile.name)}</h1>
    <p class="today-box" id="today-line">${esc(todayText())}</p>
    <div class="grid2e" style="margin-top:1rem">
      <section class="card" aria-labelledby="h-duty" id="sec-duty">
        <h2 id="h-duty">上岗计时</h2>
        <div id="duty"></div>
      </section>
      <section class="card" aria-labelledby="h-voice" id="sec-voice">
        <h2 id="h-voice">语音操作</h2>
        <div class="voice-row">
          <button type="button" id="mic" class="mic" aria-pressed="false" aria-describedby="mic-help"><span aria-hidden="true">🎤</span><span class="t">按一下说话</span></button>
          <form class="cmdbox" id="cmd-form" role="search" aria-label="文字指令">
            <label for="cmd-input" class="sr-only">输入指令（和语音同一套指令）</label>
            <input id="cmd-input" placeholder="输入指令，例如：今天几点上班" autocomplete="off">
            <button type="submit">执行</button>
          </form>
        </div>
        <p id="mic-help" class="small muted">快捷键 <kbd>Alt</kbd>+<kbd>V</kbd> 开始说话，<kbd>Alt</kbd>+<kbd>K</kbd> 到输入框。可以说“开始上岗”“休息”“结束上岗”“今天几点上班”“本周工资”“放大字体”“高对比”“帮助”。</p>
        ${Voice.supported() ? '' : '<p class="notice" id="no-asr">这个浏览器没有语音识别功能，请用上面的输入框输入指令，效果和说话完全一样（Chrome / Edge 支持语音）。</p>'}
        <h3 id="h-vlog">最近的指令</h3>
        <ol class="vlog" id="vlog" aria-labelledby="h-vlog"></ol>
      </section>
    </div>
    <section class="card" aria-labelledby="h-help" id="sec-help" hidden>
      <h2 id="h-help">帮助：快捷键、语音指令和无障碍自检</h2>
      <div id="help-body"></div>
    </section>
    <section class="card" aria-labelledby="h-sched" id="sec-sched">
      <h2 id="h-sched">我的排班</h2>
      <div id="sched"></div>
    </section>
    <section class="card" aria-labelledby="h-train" id="sec-train">
      <h2 id="h-train">在线培训</h2>
      <p>已取得岗位资质：${quals.length ? quals.map(q => `<span class="pill ok">✓ ${esc(q)}</span>`).join('') : '暂无，完成培训后自动解锁'}</p>
      <div id="train"></div>
    </section>
    <section class="card" aria-labelledby="h-pay" id="sec-pay">
      <h2 id="h-pay">本周结算</h2>
      <div id="pay"></div>
    </section>
`;
    renderDuty(); renderSched(); renderTraining(); renderPay(); renderLog();
    $('#mic').addEventListener('click', () => Voice.toggle());
    $('#cmd-form').addEventListener('submit', e => { e.preventDefault(); const v = $('#cmd-input').value.trim(); if (v) { command(v, 'text'); $('#cmd-input').value = ''; } });
    Voice.handler = (t, src) => command(t, src);
    clearInterval(tick);
    tick = setInterval(updateTimer, 1000);
  }

  function renderDuty() {
    const d = me.duty;
    const st = {on: ['on', '正在上岗'], break: ['break', '休息中（休息不计薪）'], off: ['off', '未上岗']}[d.state];
    const since = d.since ? d.since.slice(11, 16) : '';
    const dis = (ok, why) => ok ? '' : `aria-disabled="true" data-why="${esc(why)}"`;
    $('#duty').innerHTML = `
      <p class="state ${st[0]}" id="duty-state"><span class="dot" aria-hidden="true"></span>${st[1]}${since ? `<span class="small muted">（${since} 开始）</span>` : ''}</p>
      <p class="small muted" id="timer-label">本次已上岗（不含休息）</p>
      <p class="timer" id="timer" role="timer" aria-labelledby="timer-label">${clock(liveWorked())}</p>
      <div class="bigbtns">
        <button type="button" class="bigbtn go" id="b-start" ${dis(d.state === 'off', d.state === 'break' ? '正在休息，请先结束休息' : '已经在上岗了')}>开始上岗<small>Alt+S</small></button>
        <button type="button" class="bigbtn pause" id="b-break" ${dis(d.state !== 'off', '还没有开始上岗')}>${d.state === 'break' ? '结束休息' : '休息'}<small>Alt+R</small></button>
        <button type="button" class="bigbtn stop" id="b-end" ${dis(d.state !== 'off', '还没有开始上岗')}>结束上岗<small>Alt+E</small></button>
      </div>
      <p class="small muted">提前到岗不计薪；休息不计薪；排班结束后继续上岗需店长确认。</p>`;
    $('#b-start').addEventListener('click', () => doPunch('start'));
    $('#b-break').addEventListener('click', () => doPunch(me.duty.state === 'break' ? 'resume' : 'break'));
    $('#b-end').addEventListener('click', () => doPunch('end'));
  }
  function updateTimer() {
    const t = $('#timer'); if (!t || !me) return;
    const w = liveWorked();
    t.textContent = clock(w);
    const hrs = Math.floor(w / 3600);
    if (me.duty.state === 'on' && hrs > lastHourAnnounced && hrs >= 1) { lastHourAnnounced = hrs; announce(`已上岗 ${hrs} 小时。`); }
  }

  function renderSched() {
    const table = (rows, cap, id) => `
      <div class="table-wrap"><table id="${id}"><caption>${cap}</caption>
      <thead><tr><th scope="col">日期</th><th scope="col">时间</th><th scope="col">岗位</th><th scope="col">时长</th></tr></thead>
      <tbody>${rows.length ? rows.map(s => `<tr${s.date === me.today ? ' class="sel"' : ''}><th scope="row">${s.date.slice(5)} ${DAYS[s.day]}${s.date === me.today ? '（今天）' : ''}</th>
        <td>${hh(s.start_h)}–${hh(s.end_h)}</td><td>${esc(s.station_name)}</td><td class="num">${s.end_h - s.start_h} 小时</td></tr>`).join('')
        : '<tr><td colspan="4">这一周没有排班</td></tr>'}</tbody></table></div>`;
    const hrs = me.week.reduce((a, s) => a + s.end_h - s.start_h, 0);
    $('#sched').innerHTML = `<p>本周 ${me.week.length} 个班，共 ${hrs} 小时（本人每周上限 ${me.profile.max_week} 小时）。</p>
      ${table(me.week, '本周排班', 't-week')}${table(me.next_week, '下周排班', 't-next')}
      <p class="row"><a class="btn" href="/api/me/calendar.ics?token=${encodeURIComponent(App.token)}" download>下载日历文件（.ics，可导入手机日历）</a></p>`;
  }

  function renderTraining() {
    const done = mid => me.training.find(t => t.module === mid && t.passed);
    $('#train').innerHTML = modules.map(m => {
      const d = done(m.id);
      return `<div class="module" id="mod-${m.id}">
        <h3 id="mh-${m.id}">${esc(m.title)} <span class="pill ${d ? 'ok' : 'no'}">${d ? '✓ 已完成' : '未完成'}</span></h3>
        <p class="small muted">约 ${m.minutes} 分钟 · ${m.station ? '完成后解锁岗位：' + STN[m.station] : '所有岗位必修'}${d ? ` · 打卡完成于 ${d.finished_at.slice(0, 16)}，得分 ${d.score}/${d.total}` : ''}</p>
        <button type="button" data-mod="${m.id}" aria-expanded="false" aria-controls="mb-${m.id}">${d ? '复习' : '开始学习（培训打卡）'}</button>
        <div id="mb-${m.id}" hidden></div></div>`;
    }).join('') + `
      <h3 id="h-trec">培训打卡记录</h3>
      <div class="table-wrap"><table aria-labelledby="h-trec"><caption>每次开始和完成的时间都会记录</caption>
      <thead><tr><th scope="col">模块</th><th scope="col">开始学习</th><th scope="col">完成测验</th><th scope="col">结果</th></tr></thead>
      <tbody>${me.training.slice().reverse().map(t => `<tr><th scope="row">${esc((modules.find(m => m.id === t.module) || {}).title)}</th>
        <td>${esc((t.started_at || '').slice(0, 16))}</td><td>${esc((t.finished_at || '—').slice(0, 16))}</td>
        <td>${t.finished_at ? (t.passed ? `通过 ${t.score}/${t.total}` : `未通过 ${t.score}/${t.total}，可重试`) : '学习中'}</td></tr>`).join('')}</tbody></table></div>`;
    $$('#train button[data-mod]').forEach(b => b.addEventListener('click', () => openModule(b.dataset.mod, b)));
  }

  async function openModule(mid, btn) {
    const box = $('#mb-' + mid);
    if (!box.hidden) { box.hidden = true; btn.setAttribute('aria-expanded', 'false'); return; }
    const m = modules.find(x => x.id === mid);
    const rec = await api(`/api/me/training/${mid}/start`, {method: 'POST'});
    box.hidden = false; btn.setAttribute('aria-expanded', 'true');
    box.innerHTML = `
      ${m.sections.map(([t, body], i) => `<h4 id="ms-${mid}-${i}">${i + 1}. ${esc(t)}</h4><p>${esc(body)}</p>`).join('')}
      <form class="quiz" id="q-${mid}">
        <h4>小测验（全部答对即完成打卡）</h4>
        ${m.quiz.map((q, i) => `<fieldset><legend>第 ${i + 1} 题：${esc(q.q)}</legend>
          ${q.options.map((o, j) => `<label class="check"><input type="radio" name="q${i}" value="${j}" required> ${esc(o)}</label>`).join('')}</fieldset>`).join('')}
        <button class="primary" type="submit">提交测验</button>
        <p id="qr-${mid}" role="status"></p>
      </form>`;
    announce(`已开始学习“${m.title}”，开始时间 ${rec.started_at.slice(11, 16)} 已打卡。内容共 ${m.sections.length} 段，后面有 ${m.quiz.length} 道题。`);
    const h = box.querySelector('h4'); h.setAttribute('tabindex', '-1'); h.focus();
    $('#q-' + mid).addEventListener('submit', async e => {
      e.preventDefault();
      const answers = m.quiz.map((q, i) => { const c = box.querySelector(`input[name=q${i}]:checked`); return c ? +c.value : null; });
      const r = await api(`/api/me/training/${mid}/submit`, {method: 'POST', body: {answers, id: rec.id}});
      const msg = r.passed
        ? `测验通过 ${r.score}/${r.total}，完成打卡 ${r.finished_at.slice(11, 16)}。${m.station ? `已解锁岗位：${STN[m.station]}。` : ''}`
        : `答对 ${r.score}/${r.total}，第 ${r.wrong.map(i => i + 1).join('、')} 题再看看，可以重新提交。`;
      $('#qr-' + mid).textContent = msg;
      announce(msg);
      if (r.passed) { await load(); renderTraining(); const s = $('#sec-train p'); if (s) s.innerHTML = '已取得岗位资质：' + r.qualified.map(q => `<span class="pill ok">✓ ${esc(STN[q])}</span>`).join(''); }
    });
  }

  function renderPay() {
    const p = pay;
    $('#pay').innerHTML = `
      <p>结算期 ${p.start} 至 ${p.end}，时薪 ${p.wage} 元。本周排班 ${p.scheduled_min} 分钟。</p>
      <h3 id="h-formula">计算过程</h3>
      <ol class="formula" aria-labelledby="h-formula">${p.lines.map(l => `<li>${esc(l)}</li>`).join('')}</ol>
      <div class="table-wrap"><table><caption>本周每次上岗</caption>
      <thead><tr><th scope="col">日期</th><th scope="col">排班</th><th scope="col">上岗</th><th scope="col">结束</th><th scope="col" class="num">计薪分钟</th><th scope="col">说明</th></tr></thead>
      <tbody>${p.sessions.length ? p.sessions.map(s => `<tr><th scope="row">${s.date.slice(5)}</th><td>${s.windows.join('，') || '无排班'}</td>
        <td>${s.start.slice(11, 16)}</td><td>${s.end ? s.end.slice(11, 16) : '上岗中'}</td><td class="num">${s.paid_min}</td><td>${esc(s.flags.join('；') || '正常')}</td></tr>`).join('')
        : '<tr><td colspan="6">本周还没有上岗记录</td></tr>'}</tbody></table></div>
      <details class="rules"><summary>结算规则</summary>${(App.info ? App.info.rules : []).map(r => `<p>${esc(r)}</p>`).join('')}</details>`;
  }

  function renderLog() {
    const ol = $('#vlog'); if (!ol) return;
    ol.innerHTML = vlog.length ? vlog.map(v => `<li class="${v.intent ? '' : 'miss'}">
      <div class="heard">${v.src === 'voice' ? '🎤 听到' : '⌨ 输入'}：“${esc(v.text)}”</div>
      <div><span class="intent">${v.intent ? `→ 识别为「${esc(v.label)}」` : '→ 没有对应指令'}</span> <span class="small muted">（匹配度 ${Math.round(v.conf * 100)}%${v.matched && v.intent ? `，按“${esc(v.matched)}”理解` : ''}）</span></div>
      <div class="reply">${esc(v.reply)}</div></li>`).join('') : '<li class="muted">还没有指令。试试说“今天几点上班”。</li>';
  }

  function showHelp(focus = true) {
    const sec = $('#sec-help'); if (!sec) return;
    sec.hidden = false;
    $('#help-body').innerHTML = `<p><button type="button" id="b-help-close">收起帮助</button></p><div class="grid2e"><div>
      <h3 id="h-a11y">无障碍自检</h3>
      <p class="small muted">检查本页：每个按钮和输入框都有名称、表格有标题、标题层级、文字对比度、播报区等。</p>
      <button type="button" id="b-a11y">重新自检</button><div id="a11y-out"></div>
      ${helpHTML('eh', 'keys')}</div><div>${helpHTML('eh', 'voice')}</div></div>`;
    $('#b-a11y').addEventListener('click', () => { const r = renderA11y($('#a11y-out')); announce(r.issues.length ? `发现 ${r.issues.length} 个问题。` : '自检完成：0 问题。'); });
    $('#b-help-close').addEventListener('click', () => { sec.hidden = true; announce('已收起帮助。'); focusMain('#h-voice'); });
    renderA11y($('#a11y-out'));
    if (focus) focusMain('#h-help');
  }

  // ------------------------------------------------------------ actions
  async function doPunch(action) {
    const btn = {start: '#b-start', end: '#b-end'}[action] || '#b-break';
    const b = $(btn);
    if (b && b.getAttribute('aria-disabled') === 'true') { const why = b.dataset.why; announce(why); return why; }
    try {
      const r = await api('/api/me/punch', {method: 'POST', body: {action}});
      me.duty = r.state; fetchedAt = Date.now(); lastHourAnnounced = Math.floor(me.duty.worked_sec / 3600);
      const t = r.ts.slice(11, 16);
      const text = {start: `已开始上岗，${t}。`, break_start: `已开始休息，${t}。休息时间不计薪。`, break_end: `休息结束，继续上岗，${t}。`,
        end: `已结束上岗，${t}。本次上岗 ${durText(r.state.worked_sec || 0)}。`}[r.kind];
      let msg = text + (r.hint ? ' ' + r.hint : '');
      if (r.kind === 'end') { const s = await api('/api/me/pay'); pay = s; renderPay(); msg = `已结束上岗，${t}。${r.hint || ''}本周到目前应发 ${s.amount} 元。`; }
      renderDuty();
      announce(msg);
      const nb = $(btn) && $(btn).getAttribute('aria-disabled') !== 'true' ? $(btn) : $('#b-break');
      if (document.activeElement && document.activeElement.closest('#duty')) nb && nb.focus();
      return msg;
    } catch (e) { announce(e.message); return e.message; }
  }

  async function command(text, src) {
    const p = await api('/api/voice/parse', {method: 'POST', body: {text}});
    let reply = '';
    if (!p.intent) {
      reply = p.reason === '听到否定词，没有执行' ? '听到“不要/别”，这次没有执行。' : '没有听懂。可以说“帮助”听全部指令，或者换个说法。';
      announce(reply);
    } else reply = await act(p.intent, true);
    vlog.unshift({text, src, intent: p.intent, label: p.label, conf: p.confidence, matched: p.matched, reply});
    vlog = vlog.slice(0, 8);
    renderLog();
    return reply;
  }

  async function act(intent, fromVoice) {
    const go = (hash, msg) => { history.replaceState(null, '', hash); markNav(); announce(msg); return msg; };
    switch (intent) {
      case 'start': return doPunch('start');
      case 'break': return doPunch(me.duty.state === 'break' ? 'resume' : 'break');
      case 'resume': return me.duty.state === 'break' ? doPunch('resume') : (announce('现在没有在休息。'), '现在没有在休息。');
      case 'end': return doPunch('end');
      case 'today': { const m = todayText(); announce(m); return m; }
      case 'schedule': {
        const hrs = me.week.reduce((a, s) => a + s.end_h - s.start_h, 0);
        const m = `本周 ${me.week.length} 个班，共 ${hrs} 小时：` + me.week.map(fmtShift).join('；') + '。';
        $('#sec-sched').scrollIntoView({block: 'start'});
        return go('#/schedule', m);
      }
      case 'pay': {
        pay = await api('/api/me/pay'); renderPay();
        const m = `本周到目前，正常计薪 ${pay.regular_min} 分钟${pay.ot_min ? `，加班 ${pay.ot_min} 分钟` : ''}，按时薪 ${pay.wage} 元计算，应发 ${pay.amount} 元。`;
        $('#sec-pay').scrollIntoView({block: 'start'});
        return go('#/pay', m);
      }
      case 'timer': {
        const d = me.duty;
        const m = d.state === 'off' ? '现在没有在上岗。' : `本次已上岗 ${durText(liveWorked())}${d.break_sec ? `，休息 ${durText(d.break_sec)}` : ''}。${d.state === 'break' ? '现在是休息时间。' : ''}`;
        announce(m); return m;
      }
      case 'training': {
        const todo = modules.filter(m => !me.training.find(t => t.module === m.id && t.passed));
        const m = todo.length ? `还有 ${todo.length} 个培训没完成：${todo.map(x => x.title).join('、')}。` : '全部培训都已完成。';
        $('#sec-train').scrollIntoView({block: 'start'});
        return go('#/training', m);
      }
      case 'bigger': { const m = setScale(+1); announce(m); return m; }
      case 'smaller': { const m = setScale(-1); announce(m); return m; }
      case 'contrast': { const m = toggleContrast(); announce(m); return m; }
      case 'repeat': { const m = App.lastSpoken || '还没有可以重复的内容。'; say(m); announce(m, {speak: false}); return m; }
      case 'mute': { if ('speechSynthesis' in window) speechSynthesis.cancel(); Prefs.set('tts', false); const m = '已停止朗读。'; announce(m, {speak: false}); return m; }
      case 'help': { showHelp(!fromVoice); const m = '可以说：开始上岗、休息、结束上岗、今天几点上班、我的排班、本周工资、培训、放大字体、高对比、再说一遍。全部快捷键见帮助区域。'; announce(m); return m; }
      case 'logout': logout(); return '已退出登录。';
      default: return '';
    }
  }

  shortcut('KeyS', '开始上岗', () => doPunch('start'), 'employee');
  shortcut('KeyR', '休息 / 结束休息', () => doPunch(me && me.duty.state === 'break' ? 'resume' : 'break'), 'employee');
  shortcut('KeyE', '结束上岗', () => doPunch('end'), 'employee');
  shortcut('KeyV', '语音指令：开始 / 停止听', () => Voice.toggle(), 'employee');
  shortcut('KeyK', '到文字指令输入框', () => { const i = $('#cmd-input'); if (i) i.focus(); }, 'employee');
  shortcut('KeyP', '我的排班', () => act('schedule'), 'employee');
  shortcut('KeyT', '在线培训', () => { location.hash = '#/training'; }, 'employee');
  shortcut('KeyM', '本周结算', () => act('pay'), 'employee');
  shortcut('KeyJ', '报时：本次上岗多久', () => act('timer'), 'employee');

  return {route, stop, command, showHelp, act};
})();
window.Employee = Employee;
