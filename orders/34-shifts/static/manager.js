// 店长 / 排班员端：自动排班周视图、员工与可用时段、门店需求、计时结算。
'use strict';
const Manager = (() => {
  const DAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  const STN = {coffee: '咖啡制作', order: '点单接待', deliver: '送餐巡场'};
  const SHORT = {coffee: '咖啡', order: '点单', deliver: '送餐'};
  const SYM = {coffee: '☕', order: '🗒', deliver: '🛒'};
  const ACC_ICON = {voice: '语音', large: '大字', contrast: '高对比', long_rest: '长休息', short_block: '短时段', screen_reader: '读屏'};
  let week = null, rep = null, emps = null, selEmp = 1, covStation = 'deliver', payPeriod = null, paySel = null;

  const addDays = (iso, n) => { const d = new Date(iso + 'T00:00:00'); d.setDate(d.getDate() + n); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };

  async function route(h) {
    setWho();
    setNav([
      {href: '#/schedule', label: '排班周视图', kbd: 'Alt+1'}, {href: '#/staff', label: '员工与可用时段', kbd: 'Alt+2'},
      {href: '#/demand', label: '门店需求', kbd: 'Alt+3'}, {href: '#/payroll', label: '计时结算', kbd: 'Alt+4'},
      {href: '#/help', label: '帮助与自检', kbd: 'Alt+5'},
    ]);
    if (!week) week = App.info ? App.info.week : null;
    if (h.startsWith('#/staff')) return staffView();
    if (h.startsWith('#/demand')) return demandView();
    if (h.startsWith('#/payroll')) return payrollView();
    if (h.startsWith('#/help')) return helpView();
    return scheduleView();
  }

  // ============================================================ schedule
  async function scheduleView(fresh) {
    document.title = '排班周视图 · 店长';
    rep = fresh || await api('/api/m/schedule?week=' + week);
    if (!emps) emps = await api('/api/m/employees');
    const s = rep.stats;
    const ok = rep.violations.length === 0;
    const hours = rep.coverage.hours;
    const byEmpDay = {};
    rep.shifts.forEach(x => { (byEmpDay[`${x.emp}|${x.day}`] = byEmpDay[`${x.emp}|${x.day}`] || []).push(x); });
    $('#main').innerHTML = `
    <h1>排班周视图</h1>
    <div class="row no-print" role="group" aria-label="选择周和操作">
      <button type="button" id="w-prev">← 上一周</button>
      <strong id="w-label" aria-live="polite">${week} 至 ${addDays(week, 6)}</strong>
      <button type="button" id="w-next">下一周 →</button>
      <span class="spacer"></span>
      <button type="button" class="primary" id="b-solve">自动排班（Alt+A）</button>
      <button type="button" id="b-add">新增班次</button>
      <a class="btn" href="/api/m/schedule.csv?week=${week}&token=${encodeURIComponent(App.token)}" download>导出 CSV</a>
      <button type="button" id="b-print">打印</button>
    </div>
    <div class="verify ${ok ? 'ok' : 'bad'}" id="verify" role="status">
      <span class="icon" aria-hidden="true">${ok ? '✔' : '✘'}</span>
      <div><strong>${ok ? '满足每人时段：0 违反' : `发现 ${rep.violations.length} 处违反`}</strong>
      <p>独立校验器逐小时复核 ${s.shift_count} 个班次、${rep.hours_checked} 个上岗小时：可工作时段、培训资质、不重叠、日/周上限、连续上岗上限、休息间隔、跨天休息、机器人台数、最短 2 小时。</p>
      ${ok ? '' : `<ul class="problems">${rep.violations.map(v => `<li>${esc(v.msg)}</li>`).join('')}</ul>`}</div>
    </div>
    <div class="kpis" role="list" aria-label="本周排班指标">
      <div class="kpi" role="listitem"><div class="v">${s.need_hours}</div><div class="l">需求人时</div></div>
      <div class="kpi" role="listitem"><div class="v">${s.covered_hours}（${s.coverage_pct}%）</div><div class="l">已覆盖人时</div></div>
      <div class="kpi" role="listitem"><div class="v">${s.gaps} 处</div><div class="l">缺口（原因见右侧）</div></div>
      <div class="kpi" role="listitem"><div class="v">${s.load_mean_pct}%</div><div class="l">工时占本人上限 平均（${s.load_min_pct}%–${s.load_max_pct}%）</div></div>
      <div class="kpi" role="listitem"><div class="v">${s.pref_pct}%</div><div class="l">排在本人偏好岗位的工时</div></div>
    </div>
    <div class="grid-sched">
      <section class="card" aria-labelledby="h-week">
        <h2 id="h-week">按伙伴看（点班次可手动调整）</h2>
        <p class="legend"><span>☕ 咖啡制作</span><span>🗒 点单接待</span><span>🛒 送餐巡场</span><span>✎ 手动调整过</span></p>
        <div class="table-wrap"><table class="sched" id="t-sched">
          <caption>${week} 这一周，20 位伙伴（虚构）的班次。行标题是姓名和本周已排/上限小时。</caption>
          <thead><tr><th scope="col">伙伴</th>${DAYS.map((d, i) => `<th scope="col">${d}<br><span class="small muted">${addDays(week, i).slice(5)}</span></th>`).join('')}</tr></thead>
          <tbody>${emps.map(e => `<tr><th scope="row">${esc(e.name)}<br><span class="small muted">${hours[e.id] || 0}/${e.max_week} 小时</span></th>
            ${DAYS.map((_, d) => `<td>${(byEmpDay[`${e.id}|${d}`] || []).map(x => `<button type="button" class="chip ${x.station}${x.source === 'manual' ? ' manual' : ''}" data-sid="${x.id}"
              aria-label="${esc(e.name)} ${DAYS[d]} ${hh(x.start_h)} 到 ${hh(x.end_h)} ${STN[x.station]}${x.source === 'manual' ? '，手动调整' : ''}。按回车调整"><span class="sym" aria-hidden="true">${SYM[x.station]}</span>${pad(x.start_h)}–${pad(x.end_h)} ${SHORT[x.station]}</button>`).join('') || '<span class="muted" aria-label="无班次">—</span>'}</td>`).join('')}</tr>`).join('')}
          </tbody></table></div>
      </section>
      <div>
        <section class="card" aria-labelledby="h-gaps">
          <h2 id="h-gaps">缺口与原因（${rep.coverage.gaps.length} 处）</h2>
          ${rep.coverage.gaps.length ? `<ul class="gaps">${rep.coverage.gaps.slice().sort((a, b) => a.day - b.day || a.start - b.start).map(g => `<li>${esc(g.text).replace(/^(.*?缺 \d+ 人)/, '<b>$1</b>')}</li>`).join('')}</ul>`
            : '<p class="okline">✔ 所有时段都已排满。</p>'}
        </section>
        <section class="card" aria-labelledby="h-cov">
          <h2 id="h-cov">岗位覆盖（在岗 / 需求）</h2>
          <div class="row" role="radiogroup" aria-label="选择岗位">${Object.entries(STN).map(([k, v]) => `<label class="check"><input type="radio" name="covst" value="${k}" ${k === covStation ? 'checked' : ''}> ${v}（机器人 ${rep.robots[k]} 台）</label>`).join('')}</div>
          <div id="cov"></div>
        </section>
      </div>
    </div>`;
    renderCoverage();
    $('#w-prev').addEventListener('click', () => { week = addDays(week, -7); scheduleView().then(() => announce(`已切换到 ${week} 这一周。`)); });
    $('#w-next').addEventListener('click', () => { week = addDays(week, 7); scheduleView().then(() => announce(`已切换到 ${week} 这一周。`)); });
    $('#b-solve').addEventListener('click', solve);
    $('#b-add').addEventListener('click', () => editShift(null));
    $('#b-print').addEventListener('click', () => window.print());
    $$('#t-sched .chip').forEach(b => b.addEventListener('click', () => editShift(+b.dataset.sid)));
    $$('input[name=covst]').forEach(r => r.addEventListener('change', () => { covStation = r.value; renderCoverage(); }));
  }

  function renderCoverage() {
    const need = rep.coverage; const cov = need.cov; const st = covStation;
    const gapsAt = {};
    need.gaps.filter(g => g.station === st).forEach(g => { for (let h = g.start; h < g.end; h++) gapsAt[`${g.day}|${h}`] = g.missing; });
    const hours = []; for (let h = App.info.open; h < App.info.close; h++) hours.push(h);
    $('#cov').innerHTML = `<div class="table-wrap"><table class="cov"><caption>${STN[st]}：每小时在岗人数 / 需求人数（“缺”表示人手不足）</caption>
      <thead><tr><th scope="col">时段</th>${DAYS.map(d => `<th scope="col">${d}</th>`).join('')}</tr></thead>
      <tbody>${hours.map(h => `<tr><th scope="row">${hh(h)}</th>${DAYS.map((_, d) => {
        const c = cov[`${d}|${st}|${h}`]; const miss = gapsAt[`${d}|${h}`];
        const n = c + (miss || 0);
        return miss ? `<td class="gap">${c}/${n} 缺${miss}</td>` : `<td class="${c ? 'full' : ''}">${c}/${c}</td>`;
      }).join('')}</tr>`).join('')}</tbody></table></div>`;
  }

  async function solve() {
    announce('正在自动排班…', {speak: false});
    const r = await api('/api/m/schedule/solve', {method: 'POST', body: {week}});
    await scheduleView(r);
    announce(`自动排班完成，用时 ${r.solve_ms} 毫秒：${r.stats.shift_count} 个班次，覆盖 ${r.stats.coverage_pct}%，${r.violations.length} 处违反，${r.coverage.gaps.length} 处缺口已列出原因。`);
    focusMain('#verify');
  }

  async function editShift(sid) {
    const cur = sid ? rep.shifts.find(x => x.id === sid) : {emp: emps[0].id, day: 0, station: 'coffee', start_h: 8, end_h: 10};
    const cands = sid ? await api(`/api/m/shifts/${sid}/candidates?week=${week}`) : emps.map(e => ({id: e.id, name: e.name, ok: true, why: ''}));
    const opts = (arr, v) => arr.map(([k, t]) => `<option value="${k}" ${String(k) === String(v) ? 'selected' : ''}>${esc(t)}</option>`).join('');
    const hrs = []; for (let h = App.info.open; h <= App.info.close; h++) hrs.push([h, hh(h)]);
    const d = openDialog(`
      <h2 id="dlg-title">${sid ? '调整班次' : '新增班次'}</h2>
      <form id="f-shift">
        <div class="fields">
          <div class="field"><label for="s-emp">伙伴</label><select id="s-emp">${opts(cands.map(c => [c.id, c.name + (sid ? (c.ok ? '（可排）' : '（冲突）') : '')]), cur.emp)}</select></div>
          <div class="field"><label for="s-day">星期</label><select id="s-day">${opts(DAYS.map((x, i) => [i, x]), cur.day)}</select></div>
          <div class="field"><label for="s-st">岗位</label><select id="s-st">${opts(Object.entries(STN), cur.station)}</select></div>
          <div class="field"><label for="s-a">开始</label><select id="s-a">${opts(hrs.slice(0, -1), cur.start_h)}</select></div>
          <div class="field"><label for="s-b">结束</label><select id="s-b">${opts(hrs.slice(1), cur.end_h)}</select></div>
        </div>
        <div id="s-check" role="status" aria-live="polite"></div>
        <div class="row">
          <button type="submit" class="primary" id="s-save">保存</button>
          ${sid ? '<button type="button" class="danger" id="s-del">删除这个班次</button>' : ''}
          <button type="button" id="s-cancel">取消</button>
        </div>
      </form>`);
    const val = () => ({emp: +$('#s-emp', d).value, day: +$('#s-day', d).value, station: $('#s-st', d).value, start: +$('#s-a', d).value, end: +$('#s-b', d).value});
    const check = async () => {
      const r = await api('/api/m/shifts/check', {method: 'POST', body: {week, shift: val(), exclude_id: sid}});
      $('#s-check', d).innerHTML = r.problems.length ? `<ul class="problems">${r.problems.map(p => `<li>${esc(p)}</li>`).join('')}</ul>` : '<p class="okline">✔ 无冲突，可以保存</p>';
      $('#s-save', d).disabled = r.problems.length > 0;
    };
    $$('select', d).forEach(s => s.addEventListener('change', check));
    check();
    $('#s-cancel', d).addEventListener('click', () => d.close());
    if (sid) $('#s-del', d).addEventListener('click', async () => { await api('/api/m/shifts/' + sid, {method: 'DELETE'}); d.close(); await scheduleView(); announce('已删除班次。'); });
    $('#f-shift', d).addEventListener('submit', async e => {
      e.preventDefault();
      try {
        await api('/api/m/shifts', {method: 'POST', body: {week, shift: val(), id: sid}});
        d.close(); await scheduleView(); announce('班次已保存，校验 ' + rep.violations.length + ' 处违反。');
      } catch (err) { $('#s-check', d).innerHTML = `<p class="err">${esc(err.message)}</p>`; }
    });
  }

  // ============================================================ staff & availability
  async function staffView() {
    document.title = '员工与可用时段 · 店长';
    emps = await api('/api/m/employees');
    const e = emps.find(x => x.id === selEmp) || emps[0];
    const acc = App.info.accommodations;
    const hrs = []; for (let h = App.info.open; h < App.info.close; h++) hrs.push(h);
    const on = (d, h) => (e.avail[d] || []).some(([a, b]) => a <= h && h < b);
    const spanText = d => (e.avail[d] || []).map(([a, b]) => `${hh(a)}–${hh(b)}`).join('，') || '不可工作';
    $('#main').innerHTML = `
    <h1>员工与可用时段</h1>
    <p class="muted">20 位伙伴均为虚构。可工作时段由伙伴本人填写；便利选项由本人自愿选择，只用于调整排班和界面，不记录任何医疗信息。</p>
    <div class="grid-staff">
      <section class="card" aria-labelledby="h-list"><h2 id="h-list">伙伴（${emps.length}）</h2>
        <ul class="staff-list">${emps.map(x => `<li><button type="button" data-eid="${x.id}" aria-current="${x.id === e.id}">
          <span>${esc(x.name)}</span><span class="small muted">${x.week_hours}/${x.max_week} 时</span></button></li>`).join('')}</ul></section>
      <section class="card" aria-labelledby="h-edit">
        <h2 id="h-edit">编辑：${esc(e.name)}</h2>
        <form id="f-emp">
          <div class="fields">
            <div class="field"><label for="e-name">称呼</label><input id="e-name" value="${esc(e.name)}" maxlength="20"></div>
            <div class="field"><label for="e-wage">时薪（元）</label><input id="e-wage" type="number" min="10" max="200" step="0.01" value="${(e.wage_cents / 100).toFixed(2)}"></div>
            <div class="field"><label for="e-mw">每周最多（小时）</label><input id="e-mw" type="number" min="0" max="44" value="${e.max_week}"></div>
            <div class="field"><label for="e-md">每天最多（小时）</label><input id="e-md" type="number" min="0" max="8" value="${e.max_day}"></div>
          </div>
          <p class="small">已取得岗位资质（来自在线培训打卡）：${Object.entries(STN).map(([k, v]) => e.qualified.includes(k) ? `<span class="pill ok">✓ ${v}</span>` : `<span class="pill no">✗ ${v} 未培训</span>`).join('')}
           · 连续上岗上限 ${e.max_cont} 小时 · 两段班间隔 ≥ ${e.rest} 小时</p>
          <div class="grid2e"><fieldset><legend>偏好岗位</legend>${Object.entries(STN).map(([k, v]) => `<label class="check"><input type="checkbox" name="prefer" value="${k}" ${e.prefer.includes(k) ? 'checked' : ''}> ${v}</label>`).join('')}</fieldset>
          <fieldset><legend>本人选择的便利选项</legend>${Object.entries(acc).map(([k, v]) => `<label class="check"><input type="checkbox" name="acc" value="${k}" ${e.acc.includes(k) ? 'checked' : ''}> ${esc(v)}</label>`).join('')}</fieldset></div>
          <h3 id="h-avail">每周可工作时段</h3>
          <p class="small muted" id="avail-help">每格是 1 小时，“✓” 表示可工作。用方向键在格子间移动，空格或回车切换。</p>
          <div class="table-wrap"><table class="avail" id="avail" aria-describedby="avail-help">
            <caption class="sr-only">${esc(e.name)} 的可工作时段</caption>
            <thead><tr><th scope="col">星期</th>${hrs.map(h => `<th scope="col">${pad(h)}</th>`).join('')}<th scope="col">合计</th></tr></thead>
            <tbody>${DAYS.map((dn, d) => `<tr><th scope="row">${dn}</th>${hrs.map(h => `<td><button type="button" class="slot" data-d="${d}" data-h="${h}" tabindex="${d === 0 && h === hrs[0] ? 0 : -1}"
              aria-pressed="${on(d, h)}" aria-label="${dn} ${hh(h)} 到 ${hh(h + 1)}">${on(d, h) ? '✓' : ''}</button></td>`).join('')}<td class="sum" id="sum-${d}">${spanText(d)}</td></tr>`).join('')}</tbody>
          </table></div>
          <div class="row"><button type="submit" class="primary">保存</button><button type="button" id="b-resolve">保存并重新自动排班本周</button>
          <a class="btn" href="/api/me/calendar.ics?token=${encodeURIComponent(App.token)}&emp=${e.id}" download>导出 ${esc(e.name)} 的日历 .ics</a></div>
          <p id="e-msg" role="status"></p>
        </form>
      </section>
    </div>`;
    $$('.staff-list button').forEach(b => b.addEventListener('click', () => { selEmp = +b.dataset.eid; staffView().then(() => focusMain('#h-edit')); }));
    const slots = $$('#avail .slot');
    const at = (d, h) => slots.find(s => +s.dataset.d === d && +s.dataset.h === h);
    const sum = d => {
      const hs = slots.filter(s => +s.dataset.d === d && s.getAttribute('aria-pressed') === 'true').map(s => +s.dataset.h);
      const runs = []; hs.forEach(h => { const r = runs[runs.length - 1]; if (r && r[1] === h) r[1] = h + 1; else runs.push([h, h + 1]); });
      $('#sum-' + d).textContent = runs.map(([a, b]) => `${hh(a)}–${hh(b)}`).join('，') || '不可工作';
      return runs;
    };
    slots.forEach(s => {
      s.addEventListener('click', () => {
        const v = s.getAttribute('aria-pressed') !== 'true';
        s.setAttribute('aria-pressed', v); s.textContent = v ? '✓' : '';
        sum(+s.dataset.d);
      });
      s.addEventListener('keydown', ev => {
        const d = +s.dataset.d, h = +s.dataset.h;
        const mv = {ArrowRight: [0, 1], ArrowLeft: [0, -1], ArrowDown: [1, 0], ArrowUp: [-1, 0]}[ev.key];
        if (!mv) return;
        ev.preventDefault();
        const t = at(d + mv[0], h + mv[1]);
        if (t) { slots.forEach(x => x.tabIndex = -1); t.tabIndex = 0; t.focus(); }
      });
    });
    const save = async () => {
      const avail = {}; DAYS.forEach((_, d) => { avail[d] = sum(d); });
      const body = {name: $('#e-name').value, wage_cents: Math.round(parseFloat($('#e-wage').value) * 100), max_week: +$('#e-mw').value, max_day: +$('#e-md').value,
        prefer: $$('input[name=prefer]:checked').map(x => x.value), acc: $$('input[name=acc]:checked').map(x => x.value), avail};
      await api('/api/m/employees/' + e.id, {method: 'PUT', body});
    };
    $('#f-emp').addEventListener('submit', async ev => {
      ev.preventDefault();
      try { await save(); emps = null; $('#e-msg').textContent = '已保存。新的时段会在下次自动排班时生效。'; announce(`${e.name} 的信息已保存。`); }
      catch (err) { $('#e-msg').innerHTML = `<span class="err">${esc(err.message)}</span>`; alertMsg(err.message); }
    });
    $('#b-resolve').addEventListener('click', async () => {
      try {
        await save(); emps = null;
        const r = await api('/api/m/schedule/solve', {method: 'POST', body: {week}});
        const msg = `已保存并重新排班：覆盖 ${r.stats.coverage_pct}%，${r.violations.length} 处违反，${r.coverage.gaps.length} 处缺口。`;
        $('#e-msg').textContent = msg; announce(msg);
      } catch (err) { alertMsg(err.message); }
    });
  }

  // ============================================================ demand
  async function demandView() {
    document.title = '门店需求 · 店长';
    const dm = await api('/api/m/demand');
    const hrs = []; for (let h = App.info.open; h < App.info.close; h++) hrs.push(h);
    const st = covStation;
    $('#main').innerHTML = `
    <h1>门店需求</h1>
    <p class="muted">营业时间 ${hh(App.info.open)}–${hh(App.info.close)}，按整点时段设置每个岗位需要几位伙伴同时远程上岗。同时在岗人数不能超过机器人台数。</p>
    <form id="f-dm" class="card">
      <fieldset><legend>机器人台数</legend><div class="fields">${Object.entries(STN).map(([k, v]) => `<div class="field"><label for="r-${k}">${v}</label><input id="r-${k}" type="number" min="0" max="10" value="${dm.robots[k]}"></div>`).join('')}</div></fieldset>
      <div class="row" role="radiogroup" aria-label="选择岗位">${Object.entries(STN).map(([k, v]) => `<label class="check"><input type="radio" name="dmst" value="${k}" ${k === st ? 'checked' : ''}> ${v}</label>`).join('')}</div>
      <div class="table-wrap"><table><caption>${STN[st]}：每小时需要的人数</caption>
        <thead><tr><th scope="col">时段</th>${DAYS.map(d => `<th scope="col">${d}</th>`).join('')}</tr></thead>
        <tbody>${hrs.map(h => `<tr><th scope="row">${hh(h)}–${hh(h + 1)}</th>${DAYS.map((dn, d) => `<td><input type="number" min="0" max="10" style="width:4.2rem" data-d="${d}" data-h="${h}" value="${dm.need[d][st][h]}" aria-label="${dn} ${hh(h)} ${STN[st]} 需要人数"></td>`).join('')}</tr>`).join('')}</tbody></table></div>
      <div class="row"><button class="primary" type="submit">保存需求</button><button type="button" id="dm-solve">保存并重新自动排班本周</button></div>
      <p id="dm-msg" role="status"></p>
    </form>`;
    $$('input[name=dmst]').forEach(r => r.addEventListener('change', () => { covStation = r.value; demandView(); }));
    const save = async () => {
      const need = {}; DAYS.forEach((_, d) => { need[d] = {[st]: {}}; });
      $$('#f-dm input[data-d]').forEach(i => { need[i.dataset.d][st][i.dataset.h] = +i.value; });
      const robots = {}; Object.keys(STN).forEach(k => { robots[k] = +$('#r-' + k).value; });
      await api('/api/m/demand', {method: 'PUT', body: {need, robots}});
    };
    $('#f-dm').addEventListener('submit', async e => { e.preventDefault(); await save(); $('#dm-msg').textContent = '需求已保存。'; announce('需求已保存。'); });
    $('#dm-solve').addEventListener('click', async () => {
      await save();
      const r = await api('/api/m/schedule/solve', {method: 'POST', body: {week}});
      const m = `已保存并重新排班：覆盖 ${r.stats.coverage_pct}%，${r.violations.length} 处违反。`;
      $('#dm-msg').textContent = m; announce(m);
    });
  }

  // ============================================================ payroll
  async function payrollView() {
    document.title = '计时结算 · 店长';
    if (!payPeriod) { const s = addDays(App.info.week, -7); payPeriod = [s, addDays(s, 6)]; }
    const res = await api(`/api/m/payroll?start=${payPeriod[0]}&end=${payPeriod[1]}`);
    if (!paySel) paySel = res.rows.slice().sort((a, b) => (b.ot_min > 0) * 2 + (b.ot_pending_min > 0) + (b.training_min > 0) * 2 - ((a.ot_min > 0) * 2 + (a.ot_pending_min > 0) + (a.training_min > 0) * 2))[0].emp;
    const totMin = res.rows.reduce((a, r) => a + r.regular_min, 0), totOt = res.rows.reduce((a, r) => a + r.ot_min, 0);
    $('#main').innerHTML = `
    <h1>计时结算</h1>
    <form class="row no-print" id="f-period" aria-label="结算期">
      <button type="button" id="p-last">上周</button><button type="button" id="p-this">本周</button>
      <label for="p-a">从</label><input type="date" id="p-a" value="${payPeriod[0]}">
      <label for="p-b">到</label><input type="date" id="p-b" value="${payPeriod[1]}">
      <button type="submit">查询</button><span class="spacer"></span>
      <a class="btn" href="/api/m/payroll.csv?start=${payPeriod[0]}&end=${payPeriod[1]}&token=${encodeURIComponent(App.token)}" download>导出结算 CSV</a>
      <button type="button" id="p-print">打印</button>
    </form>
    <details class="rules" open><summary><strong>结算规则（全部用整数“分”和分数精确计算，只在最后四舍五入一次）</strong></summary>${res.rules.map(r => `<p>${esc(r)}</p>`).join('')}</details>
    <div class="grid2">
      <section class="card" aria-labelledby="h-pt">
        <h2 id="h-pt">${res.start} 至 ${res.end} 结算表</h2>
        <div class="table-wrap"><table id="t-pay"><caption>每位伙伴的计薪分钟和应发金额（点“明细”看逐行计算过程）</caption>
        <thead><tr><th scope="col">伙伴</th><th scope="col" class="num">时薪</th><th scope="col" class="num">排班分钟</th><th scope="col" class="num">计薪分钟<br><span class="small">（含培训）</span></th>
          <th scope="col" class="num">加班<br><span class="small">已确认</span></th><th scope="col" class="num">待确认</th><th scope="col">提示</th><th scope="col" class="num">应发（元）</th><th scope="col">操作</th></tr></thead>
        <tbody>${res.rows.map(r => `<tr class="${r.emp === paySel ? 'sel' : ''}"><th scope="row">${esc(r.name)}</th><td class="num">${r.wage}</td><td class="num">${r.scheduled_min}</td>
          <td class="num">${r.regular_min}${r.training_min ? `<br><span class="small muted">培训 ${r.training_min}</span>` : ''}</td><td class="num">${r.ot_min}</td><td class="num">${r.ot_pending_min || ''}</td>
          <td class="small">${[r.late_count ? `迟到 ${r.late_count}` : '', r.early_leave_count ? `早退 ${r.early_leave_count}` : '', r.missing.length ? `未打卡 ${r.missing.length}` : ''].filter(Boolean).join('，')}</td>
          <td class="num"><strong>${r.amount}</strong></td><td><button type="button" data-emp="${r.emp}" aria-label="${esc(r.name)} 的结算明细">明细</button></td></tr>`).join('')}</tbody>
        <tfoot><tr><th scope="row">合计</th><td></td><td></td><td class="num">${totMin}</td><td class="num">${totOt}</td><td></td><td></td><td class="num">${res.total}</td><td></td></tr></tfoot></table></div>
      </section>
      <section class="card" aria-labelledby="h-pd" id="pay-detail"><h2 id="h-pd">明细</h2><div id="pd"></div></section>
    </div>`;
    $('#p-last').addEventListener('click', () => { const s = addDays(App.info.week, -7); payPeriod = [s, addDays(s, 6)]; payrollView(); });
    $('#p-this').addEventListener('click', () => { payPeriod = [App.info.week, addDays(App.info.week, 6)]; payrollView(); });
    $('#p-print').addEventListener('click', () => window.print());
    $('#f-period').addEventListener('submit', e => { e.preventDefault(); payPeriod = [$('#p-a').value, $('#p-b').value]; payrollView(); });
    $$('#t-pay button[data-emp]').forEach(b => b.addEventListener('click', async () => {
      paySel = +b.dataset.emp;
      $$('#t-pay tr').forEach(tr => tr.classList.toggle('sel', tr.contains(b)));
      await payDetail(); focusMain('#h-pd');
    }));
    await payDetail();
  }

  async function payDetail() {
    const r = await api(`/api/m/punches/${paySel}?start=${payPeriod[0]}&end=${payPeriod[1]}`);
    const s = r.settlement;
    const KIND = {start: '开始上岗', break_start: '开始休息', break_end: '结束休息', end: '结束上岗'};
    $('#h-pd').textContent = `明细：${s.name}（时薪 ${s.wage} 元）`;
    const pending = s.sessions.filter(x => x.ot_pending_min > 0);
    $('#pd').innerHTML = `
      <h3 id="h-f">计算过程</h3>
      <ol class="formula" aria-labelledby="h-f">${s.lines.map(l => `<li>${esc(l)}</li>`).join('')}</ol>
      <p class="small muted">精确值 ${esc(s.amount_exact)} 分（分数表示，无浮点误差）</p>
      ${s.missing.length || s.anomalies.length ? `<p class="notice">${[...s.missing, ...s.anomalies].map(esc).join('<br>')}</p>` : ''}
      <div class="table-wrap"><table><caption>每次上岗</caption>
        <thead><tr><th scope="col">日期</th><th scope="col">排班</th><th scope="col">上岗–结束</th><th scope="col" class="num">休息</th><th scope="col" class="num">计薪</th><th scope="col">说明</th></tr></thead>
        <tbody>${s.sessions.map(x => `<tr><th scope="row">${x.date.slice(5)}</th><td>${x.windows.join('，') || '无'}</td><td>${x.start.slice(11, 16)}–${x.end ? x.end.slice(11, 16) : '上岗中'}</td>
          <td class="num">${Math.floor(x.break_sec / 60)} 分</td><td class="num">${x.paid_min} 分</td><td class="small">${esc(x.flags.join('；') || '正常')}</td></tr>`).join('')}</tbody></table></div>
      ${s.training.length ? `<p class="small">培训计薪：${s.training.map(t => `${esc(t.title)} 用时 ${t.used_min} 分，计 ${t.paid_min} 分（上限 ${t.cap_min}）`).join('；')}</p>` : ''}
      ${pending.length ? `<div class="row">${pending.map(x => `<button type="button" class="primary" data-ot="${x.date}">确认 ${x.date.slice(5)} 排班外 ${x.ot_pending_min} 分钟</button>`).join('')}</div>` : ''}
      <h3 id="h-pu">打卡记录（可更正，留痕）</h3>
      <div class="table-wrap"><table aria-labelledby="h-pu"><caption class="sr-only">打卡记录</caption>
        <thead><tr><th scope="col">时间</th><th scope="col">类型</th><th scope="col">来源</th><th scope="col">操作</th></tr></thead>
        <tbody>${r.punches.map(p => `<tr><th scope="row">${p.ts.slice(5, 16)}</th><td>${KIND[p.kind]}</td><td>${esc(p.created_by)}</td>
          <td><button type="button" data-pid="${p.id}" data-ts="${p.ts}" aria-label="更正 ${p.ts.slice(5, 16)} ${KIND[p.kind]}">更正</button></td></tr>`).join('')}</tbody></table></div>
      <button type="button" id="b-addp">补录一条打卡</button>
      <h3 id="h-au">更正留痕</h3>
      ${r.audit.length ? `<div class="table-wrap"><table aria-labelledby="h-au"><caption class="sr-only">更正留痕</caption><thead><tr><th scope="col">操作时间</th><th scope="col">操作人</th><th scope="col">动作</th><th scope="col">原值 → 新值</th><th scope="col">原因</th></tr></thead>
        <tbody>${r.audit.map(a => `<tr><th scope="row">${a.at.slice(5, 16)}</th><td>${esc(a.by)}</td><td>${esc(a.action)}</td><td>${esc((a.old || '—').slice(5, 16))} → ${esc((a.new || '—').slice(5, 16))}</td><td>${esc(a.reason)}</td></tr>`).join('')}</tbody></table></div>`
        : '<p class="muted">暂无更正记录。</p>'}`;
    $$('#pd button[data-ot]').forEach(b => b.addEventListener('click', async () => {
      await api('/api/m/approve', {method: 'POST', body: {emp: paySel, day: b.dataset.ot, ok: true, note: '店长确认排班外时长'}});
      await payrollView(); announce('已确认排班外时长，结算已更新。');
    }));
    $$('#pd button[data-pid]').forEach(b => b.addEventListener('click', () => punchDialog(+b.dataset.pid, b.dataset.ts)));
    $('#b-addp').addEventListener('click', () => punchDialog(null, `${payPeriod[0]} 09:00:00`));
  }

  function punchDialog(pid, ts) {
    const d = openDialog(`
      <h2 id="dlg-title">${pid ? '更正打卡时间' : '补录打卡'}</h2>
      <form id="f-p">
        ${pid ? `<p>原时间：${esc(ts)}</p>` : `<div class="field"><label for="p-kind">类型</label><select id="p-kind"><option value="start">开始上岗</option><option value="break_start">开始休息</option><option value="break_end">结束休息</option><option value="end">结束上岗</option></select></div>`}
        <div class="field"><label for="p-ts">${pid ? '新时间' : '时间'}</label><input id="p-ts" type="datetime-local" step="1" value="${ts.replace(' ', 'T')}" required></div>
        <div class="field"><label for="p-why">原因（必填，会写入留痕）</label><textarea id="p-why" rows="2" required minlength="2"></textarea></div>
        <p id="p-err" role="status"></p>
        <div class="row"><button class="primary" type="submit">保存</button><button type="button" id="p-cancel">取消</button>
        ${pid ? '<button type="button" class="danger" id="p-del">作废这条打卡</button>' : ''}</div>
      </form>`);
    const tsv = () => { let v = $('#p-ts', d).value.replace('T', ' '); if (v.length === 16) v += ':00'; return v; };
    $('#p-cancel', d).addEventListener('click', () => d.close());
    if (pid) $('#p-del', d).addEventListener('click', async () => {
      try { await api(`/api/m/punches/${pid}?reason=${encodeURIComponent($('#p-why', d).value)}`, {method: 'DELETE'}); d.close(); await payrollView(); announce('已作废，并记录留痕。'); }
      catch (e) { $('#p-err', d).innerHTML = `<span class="err">${esc(e.message)}</span>`; }
    });
    $('#f-p', d).addEventListener('submit', async e => {
      e.preventDefault();
      try {
        if (pid) await api(`/api/m/punches/${pid}/correct`, {method: 'POST', body: {ts: tsv(), reason: $('#p-why', d).value}});
        else await api('/api/m/punches', {method: 'POST', body: {emp: paySel, ts: tsv(), kind: $('#p-kind', d).value, reason: $('#p-why', d).value}});
        d.close(); await payrollView(); announce('已保存，并记录留痕，结算已重新计算。');
      } catch (err) { $('#p-err', d).innerHTML = `<span class="err">${esc(err.message)}</span>`; }
    });
  }

  // ============================================================ help
  function helpView() {
    document.title = '帮助与自检 · 店长';
    $('#main').innerHTML = `<h1>帮助与无障碍自检</h1>
      <section class="card" aria-labelledby="h-k"><h2 id="h-k">快捷键</h2>${helpHTML('mh')}</section>
      <section class="card" aria-labelledby="h-a"><h2 id="h-a">无障碍自检</h2><button type="button" id="b-a11y">重新自检</button><div id="a11y-out"></div></section>`;
    $('#b-a11y').addEventListener('click', () => { const r = renderA11y($('#a11y-out')); announce(r.issues.length ? `发现 ${r.issues.length} 个问题。` : '自检完成：0 问题。'); });
    renderA11y($('#a11y-out'));
  }

  const nav = n => () => { location.hash = ['#/schedule', '#/staff', '#/demand', '#/payroll', '#/help'][n]; };
  shortcut('Digit1', '排班周视图', nav(0), 'manager');
  shortcut('Digit2', '员工与可用时段', nav(1), 'manager');
  shortcut('Digit3', '门店需求', nav(2), 'manager');
  shortcut('Digit4', '计时结算', nav(3), 'manager');
  shortcut('Digit5', '帮助与自检', nav(4), 'manager');
  shortcut('KeyA', '自动排班本周', () => { if (location.hash.startsWith('#/schedule') || !location.hash) solve(); }, 'manager');
  return {route};
})();
